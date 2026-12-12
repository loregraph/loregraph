import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel

from loregraph.codex_runner import _exit_error, codex_json
from loregraph.consolidation.store import ConsolidationStore
from loregraph.errors import ProviderError
from loregraph.learnings.models import EvidenceInput, RememberInput
from loregraph.proposals.store import ProposalStore
from loregraph.worker import run_worker


class Reply(BaseModel):
    answer: int


def fake_cli(tmp_path: Path, script: str) -> str:
    path = tmp_path / "codex"
    path.write_text(f"#!{sys.executable}\n" + script)
    path.chmod(0o700)
    return str(path)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Invalid schema for response_format 'reply'", "output schema"),
        ("unexpected status 401 Unauthorized", "codex login status"),
        ("unexpected status 403 Forbidden", "permissions"),
        ("unexpected status 408 Request Timeout", "provider request timed out"),
        ("exceeded retry limit, last status: 429 Too Many Requests", "usage limit"),
        ("unexpected status 503 Service Unavailable", "provider service"),
        ("error sending request for url", "network connection"),
        ("unexpected status 400 Bad Request", "exited with status 1"),
    ],
)
def test_only_the_final_cli_error_determines_the_diagnosis(message, expected):
    sensitive = "PRIVATE_REVIEW_AND_TOKEN"
    events = [
        {"type": "error", "message": "unexpected status 401 Unauthorized"},
        {"type": "turn.failed", "error": {"message": f"{message}: {sensitive}"}},
        {"type": "item.completed", "item": {"text": "invalid_json_schema"}},
    ]
    stdout = b"\n".join(json.dumps(event).encode() for event in events)
    error = str(
        _exit_error(stdout, b"Error: not logged in: PRIVATE_REVIEW_AND_TOKEN", 1)
    )
    assert expected in error and sensitive not in error


def test_startup_diagnostic_ignores_model_output_and_unstructured_logs():
    stdout = b'{"type":"item.completed","item":{"text":"401 Unauthorized"}}'
    assert "exited with status 2" in str(
        _exit_error(stdout, b"logged evidence: not logged in", 2)
    )
    assert "codex login status" in str(_exit_error(stdout, b"Error: not logged in", 2))


def test_output_validation_and_a_successful_retry(tmp_path, run):
    command = fake_cli(
        tmp_path,
        """
import pathlib, sys
assert '--json' in sys.argv
value = sys.stdin.read()
if value:
    pathlib.Path(sys.argv[sys.argv.index('--output-last-message') + 1]).write_text(value)
""",
    )
    with pytest.raises(ProviderError, match="without a result"):
        run(codex_json("", Reply, command=command))
    with pytest.raises(ProviderError, match="expected JSON format") as error:
        run(codex_json('{"answer":"PRIVATE_RESULT"}', Reply, command=command))
    assert "PRIVATE_RESULT" not in str(error.value)
    assert run(codex_json('{"answer":42}', Reply, command=command)) == Reply(answer=42)
    with pytest.raises(ProviderError, match="worker’s PATH"):
        run(codex_json("hello", Reply, command=str(tmp_path / "missing")))


def test_deadline_and_external_cancellation_reap_the_process(
    tmp_path, monkeypatch, run
):
    command = fake_cli(
        tmp_path,
        """
import sys, time
sys.stdout.write("x" * 200000)
sys.stderr.write("x" * 200000)
time.sleep(60)
""",
    )
    launch = asyncio.create_subprocess_exec

    async def scenario():
        started = asyncio.get_running_loop().create_future()

        async def capture_process(*args, **kwargs):
            child = await launch(*args, **kwargs)
            started.set_result(child)
            return child

        monkeypatch.setattr(asyncio, "create_subprocess_exec", capture_process)
        with pytest.raises(ProviderError, match="timed out after 1s"):
            await codex_json("hello", Reply, command=command, timeout_seconds=1)
        assert started.result().returncode is not None

        started = asyncio.get_running_loop().create_future()
        task = asyncio.create_task(codex_json("hello", Reply, command=command))
        child = await asyncio.wait_for(started, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert child.returncode is not None

    run(scenario())


def test_both_workers_report_and_persist_the_same_safe_provider_diagnosis(
    tmp_path, monkeypatch, store, run, capsys
):
    fake_cli(
        tmp_path,
        """
import json, sys
assert '--json' in sys.argv
prompt = sys.stdin.read()
print(json.dumps({'type':'item.completed','item':{'text':prompt}}))
print(json.dumps({'type':'turn.failed','error':{'message':'invalid_json_schema PRIVATE_PROVIDER_DETAIL'}}))
print('PRIVATE_STDERR', file=sys.stderr)
sys.exit(1)
""",
    )
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])

    async def scenario():
        extraction = ProposalStore(store.database, embedder=store.embedder)
        evidence = EvidenceInput(source_id="test:first", text="PRIVATE_REVIEW")
        job = await extraction.enqueue(evidence, actor=None)
        await run_worker(extraction, once=True)
        failed = await extraction.job(job.id)
        assert failed.evidence.text == evidence.text
        for source in (
            evidence,
            EvidenceInput(source_id="test:second", text="Other feedback"),
        ):
            await store.remember(
                RememberInput(guidance="Use jobs for database work.", evidence=source),
                actor=None,
            )
        consolidation = ConsolidationStore(store.database, embedder=store.embedder)
        [identifier] = await consolidation.scan()
        await run_worker(consolidation, once=True)
        comparison = await consolidation.inspect(identifier)
        assert failed.status == comparison.status == "failed"
        assert failed.error == comparison.error and failed.error
        assert "output schema" in failed.error
        assert "codex login status" not in failed.error
        console = capsys.readouterr()
        assert failed.error in console.err
        assert f"job inspect {job.id}" in console.err
        assert f"consolidation inspect {identifier}" in console.err
        assert "PRIVATE_" not in failed.error + console.out + console.err

    run(scenario())
