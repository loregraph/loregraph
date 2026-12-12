import json

import httpx2
import pytest
from openai import AsyncOpenAI
from pydantic import SecretStr, ValidationError

from loregraph.config import AnalysisProvider, Settings
from loregraph.consolidation.store import ConsolidationStore
from loregraph.errors import ProviderError
from loregraph.learnings.models import EvidenceInput, RememberInput
from loregraph.model_runner import configured_runner
from loregraph.proposals.models import ExtractionResult, ProposalContent
from loregraph.proposals.store import ProposalStore
from loregraph.worker import run_worker


def mock_api(monkeypatch, respond):
    def client(**kwargs):
        return AsyncOpenAI(
            **kwargs,
            base_url="https://test.invalid/v1",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )

    monkeypatch.setattr("loregraph.openai_runner.AsyncOpenAI", client)


def response_body(part, status="completed"):
    return {
        "id": "resp_test",
        "object": "response",
        "created_at": 1,
        "model": "test-model",
        "status": status,
        "output": [
            {
                "type": "message",
                "id": "msg_test",
                "role": "assistant",
                "status": "completed",
                "content": [part],
            }
        ],
    }


def test_selecting_openai_requires_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("LOREGRAPH_ANALYSIS_PROVIDER", raising=False)
    monkeypatch.delenv("LOREGRAPH_OPENAI_API_KEY", raising=False)
    config = tmp_path / "worker.env"
    config.write_text(
        "LOREGRAPH_NEO4J_PASSWORD=test\nLOREGRAPH_OPENAI_API_KEY=test-key\n"
    )
    assert Settings.load(config).analysis_provider == AnalysisProvider.CODEX
    config.write_text(
        "LOREGRAPH_NEO4J_PASSWORD=test\nLOREGRAPH_ANALYSIS_PROVIDER=openai\n"
    )
    with pytest.raises(ValidationError, match="Set LOREGRAPH_OPENAI_API_KEY"):
        Settings.load(config)


@pytest.mark.parametrize(
    ("status", "body", "diagnosis"),
    [
        (
            401,
            {"error": {"code": "invalid_api_key", "message": "PRIVATE"}},
            "LOREGRAPH_OPENAI_API_KEY",
        ),
        (
            429,
            {"error": {"code": "rate_limit_exceeded", "message": "PRIVATE"}},
            "rate or usage limit",
        ),
        (
            400,
            {"error": {"code": "invalid_json_schema", "message": "PRIVATE"}},
            "output schema",
        ),
        (200, response_body({"type": "refusal", "refusal": "PRIVATE"}), "declined"),
        (
            200,
            response_body(
                {"type": "output_text", "text": "PRIVATE"}, status="incomplete"
            ),
            "did not complete",
        ),
        (
            200,
            response_body({"type": "output_text", "text": "PRIVATE"}),
            "expected JSON",
        ),
    ],
)
def test_openai_failures_keep_provider_content_out_of_diagnostics(
    status, body, diagnosis, monkeypatch, run
):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(status, json=body)

    mock_api(monkeypatch, respond)
    settings = Settings(
        _env_file=None,
        neo4j_password=SecretStr("test"),
        analysis_provider=AnalysisProvider.OPENAI,
        openai_api_key=SecretStr("PRIVATE_KEY"),
    )
    with pytest.raises(ProviderError, match=diagnosis) as caught:
        run(configured_runner(settings)("PRIVATE_PROMPT", ExtractionResult))
    assert len(requests) == 1
    assert "PRIVATE" not in str(caught.value)


def test_both_openai_workers_create_review_items(store, monkeypatch, run):
    settings = store.database.settings
    monkeypatch.setattr(settings, "analysis_provider", AnalysisProvider.OPENAI)
    monkeypatch.setattr(settings, "openai_api_key", SecretStr("test-worker-key"))
    monkeypatch.setattr(settings, "openai_model", "test-model")
    evidence = EvidenceInput(
        source_id="checkout:receipt", text="Send the receipt after commit."
    )
    formats = []

    def respond(request):
        assert request.method == "POST" and request.url.path == "/v1/responses"
        assert request.headers["authorization"] == "Bearer test-worker-key"
        data = json.loads(request.content)
        assert data["model"] == "test-model" and data["store"] is False
        assert not data.get("tools") and evidence.text in data["input"]
        fmt = data["text"]["format"]
        assert fmt["type"] == "json_schema" and fmt["strict"]
        schema = fmt["schema"]
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
        formats.append(fmt["name"])
        if fmt["name"] == "ExtractionResult":
            content = ExtractionResult(
                proposals=[
                    ProposalContent(
                        guidance="Send receipts after commit.", quote=evidence.text
                    )
                ]
            )
            text = content.model_dump_json()
        else:
            text = json.dumps(
                {
                    "action": "conflict",
                    "reason": "The reviews disagree about when to send.",
                }
            )
        return httpx2.Response(
            200,
            json=response_body(
                {"type": "output_text", "text": text, "annotations": []}
            ),
        )

    async def scenario():
        mock_api(monkeypatch, respond)
        proposals = ProposalStore(store.database, embedder=store.embedder)
        job = await proposals.enqueue(evidence, actor=None)
        await run_worker(proposals, once=True)
        [proposal] = await proposals.list(job_id=job.id)
        assert proposal.status == "pending" and proposal.content.quote == evidence.text
        for source in (
            evidence,
            EvidenceInput(
                source_id="checkout:shipping", text="Another checkout review."
            ),
        ):
            await store.remember(
                RememberInput(guidance="Wait for checkout to commit.", evidence=source),
                actor=None,
            )
        comparisons = ConsolidationStore(store.database, embedder=store.embedder)
        await run_worker(comparisons, once=True)
        [comparison] = await comparisons.list()
        assert (
            comparison.review_status == "pending"
            and comparison.decision is not None
            and comparison.decision.action == "conflict"
        )

    run(scenario())
    assert formats == ["ExtractionResult", "ConsolidationDecision"]
