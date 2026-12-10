import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_proposals import ControlledExtractor

from loregraph.errors import LearningConflict
from loregraph.hooks import (
    CONTEXT_BUDGET,
    conversation_context,
    event_files,
    handle_event,
)
from loregraph.learnings.models import (
    EvidenceInput,
    LearningScope,
    RecallInput,
    RememberInput,
    ScopeAnnotation,
)
from loregraph.learnings.store import LearningStore
from loregraph.operations import open_operations
from loregraph.proposals.models import ExtractionResult, ProposalContent
from loregraph.proposals.store import ProposalStore, _finish
from loregraph.worker import run_worker


def test_capture_keeps_authored_context_before_the_correction(tmp_path: Path) -> None:
    path = tmp_path / "session.jsonl"
    messages = [
        ("user", "# AGENTS.md injected instructions"),
        ("user", "Build a lightweight assistant."),
        ("assistant", "I added mandatory runtime enforcement hooks."),
        ("user", "That is too much for this feature."),
        ("assistant", "Later response must not become prior context."),
    ]
    path.write_text(
        "\n".join(
            json.dumps(
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "id": str(i),
                        "role": role,
                        "content": [{"type": "input_text", "text": text}],
                    },
                }
            )
            for i, (role, text) in enumerate(messages)
        )
    )
    context = conversation_context(
        {"session_id": "session", "transcript_path": str(path)}, messages[3][1]
    )
    assert [(item.role, item.text) for item in context] == messages[1:3]
    assert context[1].source_id == "codex:session:2"


def test_hooks_capture_idempotently_and_recall_only_for_the_selected_repository(
    store: LearningStore, run, tmp_path: Path
) -> None:
    root = tmp_path / "repo"
    other = tmp_path / "unrelated"
    for path in (root, other):
        subprocess.run(["git", "init", "-q", str(path)], check=True)

    async def scenario() -> None:
        async with open_operations(graph=store) as operations:
            proposals = ProposalStore(store.database, embedder=store.embedder)
            event = {
                "hook_event_name": "UserPromptSubmit",
                "session_id": "session-1",
                "turn_id": "turn-1",
                "cwd": str(root),
                "prompt": "For src/export.py, always use the CSV writer.",
            }
            first = await handle_event(event, operations, root, capture=True)
            assert first == await handle_event(event, operations, root, capture=True)
            assert len(await proposals.jobs()) == 1
            assert (await proposals.jobs())[0].evidence.text == event["prompt"]
            assert await store.list_active() == []
            assert (
                len(first["hookSpecificOutput"]["additionalContext"]) <= CONTEXT_BUDGET
            )
            assert (
                await handle_event(
                    {**event, "cwd": str(other)},
                    operations,
                    root,
                    capture=True,
                )
                == {}
            )
            assert len(await proposals.jobs()) == 1
            await store.remember(
                RememberInput(
                    guidance="Use a CSV writer.",
                    evidence=EvidenceInput(
                        source_id="hook:rule", text="Use a CSV writer."
                    ),
                    scope=LearningScope(files=("src/export.py",)),
                ),
                actor=None,
            )
            tool_event = {
                "hook_event_name": "PostToolUse",
                "cwd": str(root),
                "tool_name": "Bash",
                "tool_input": {"command": "cat src/export.py"},
            }
            context = await handle_event(tool_event, operations, root)
            assert (
                "Use a CSV writer."
                in context["hookSpecificOutput"]["additionalContext"]
            )
            assert (
                await handle_event(
                    {**tool_event, "tool_name": "mcp__loregraph__recall"},
                    operations,
                    root,
                )
                == {}
            )
            assert (
                await handle_event(
                    {**tool_event, "tool_input": {"command": "cat src/unrelated.py"}},
                    operations,
                    root,
                )
                == {}
            )

    run(scenario())


def test_worker_reclaims_interrupted_process_and_rejects_its_late_result(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        extractor = ControlledExtractor(
            ExtractionResult(
                proposals=[ProposalContent(guidance="Use jobs.", quote="Use jobs.")]
            )
        )
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(
            EvidenceInput(source_id="hook:interrupted", text="Use jobs."), actor=None
        )
        settings = store.database.settings.model_dump(mode="json")
        settings["neo4j_password"] = (
            store.database.settings.neo4j_password.get_secret_value()
        )
        # Separate process and driver. Age its lease so recovery needs no test sleep.
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            """
import asyncio,json,os,sys
from datetime import UTC,datetime,timedelta
from loregraph.config import Settings
from loregraph.db import Database
from loregraph.proposals.store import _claim
payload=json.load(sys.stdin)
async def claim():
    async with Database(Settings(_env_file=None, **payload['settings'])) as database, database.session() as session:
        await session.execute_write(_claim,payload['id'],'abandoned',datetime.now(UTC)-timedelta(seconds=181))
asyncio.run(claim())
os._exit(0)
""",
            stdin=asyncio.subprocess.PIPE,
        )
        await process.communicate(
            json.dumps({"settings": settings, "id": str(job.id)}).encode()
        )
        assert process.returncode == 0
        assert await proposals.next_job() == job.id
        await run_worker(proposals, once=True)
        assert (await proposals.job(job.id)).attempts == 2
        assert len(await proposals.list()) == 1
        assert await proposals.next_job() is None
        assert isinstance(extractor.result, ExtractionResult)
        async with store.database.session() as session:
            with pytest.raises(LearningConflict, match="Another worker"):
                await session.execute_write(
                    _finish,
                    str(job.id),
                    "abandoned",
                    extractor.result,
                    datetime.now(UTC),
                )
        await proposals.enqueue(job.evidence, actor=None)
        await run_worker(proposals, once=True)
        assert extractor.calls == 1
        assert len(await proposals.list()) == 1
        assert not (await store.recall(RecallInput(query="jobs"))).learnings

    run(scenario())


@pytest.mark.parametrize("wrapped", [False, True])
def test_patch_headers_resolve_against_event_directory(
    tmp_path: Path, wrapped: bool
) -> None:
    patch = """*** Begin Patch
*** Update File: old.py
*** Move to: new name.py
@@
+*** Add File: fake.py
*** Add File: Makefile
*** Delete File: old.txt
*** End Patch"""
    event = {
        "hook_event_name": "PostToolUse",
        "tool_name": "apply_patch",
        "cwd": str(tmp_path / "sub"),
        "tool_input": {"patch": patch} if wrapped else patch,
    }
    assert event_files(event, tmp_path) == (
        "sub/Makefile",
        "sub/new name.py",
        "sub/old.py",
        "sub/old.txt",
    )


def test_patch_hook_delivers_warning_when_its_learning_does_not_fit(
    store: LearningStore, run, tmp_path: Path
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    async def scenario():
        scope = LearningScope(files=("jobs.py",))
        await store.remember(
            RememberInput(
                guidance="Bound expensive reads.",
                rationale="Detail. " * 650,
                scope=scope,
                evidence=EvidenceInput(source_id="cost", text="Bound expensive reads."),
                annotations=(
                    ScopeAnnotation(
                        scope=scope,
                        risk_level="high",
                        reason="Large table.",
                        applicability="Reading rows.",
                    ),
                ),
            ),
            actor=None,
        )
        async with open_operations(graph=store) as operations:
            response = await handle_event(
                {
                    "hook_event_name": "PostToolUse",
                    "tool_name": "apply_patch",
                    "tool_input": "*** Update File: jobs.py",
                    "cwd": str(tmp_path),
                },
                operations,
                tmp_path,
            )
        context = response["hookSpecificOutput"]["additionalContext"]
        payload = json.loads(context[context.index("{") :])
        assert payload["annotations"][0]["risk_level"] == "high"
        assert payload["learnings"] == [] and payload["omitted"] == 1
        assert len(context) <= CONTEXT_BUDGET

    run(scenario())
