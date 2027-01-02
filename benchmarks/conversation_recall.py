"""Measure LoreGraph and a local Loom server on identical conversation passages."""

import asyncio
import hashlib
import json
import logging
import random
from collections import Counter
from importlib.metadata import version
from itertools import batched
from pathlib import Path
from uuid import uuid4

import httpx
import typer

from benchmarks import conversation_data
from benchmarks.common import MAX_CHARS, ROOT, sha256
from benchmarks.conversation_data import (
    DATA_SHA256,
    SEED,
    History,
    load_histories,
)
from benchmarks.loom_scoped import post
from loregraph.db import Database, initialize_schema
from loregraph.embeddings import MODEL
from loregraph.learnings.models import EvidenceInput, RecallInput, RememberInput
from loregraph.learnings.store import LearningStore
from tooling.neo4j import DisposableNeo4j, disposable_neo4j


def store_loom(client: httpx.Client, texts: list[str]) -> dict:
    namespace = f"conversation-bench-{uuid4().hex}"
    post(
        client,
        "namespace.register",
        {
            "org": "dev",
            "namespace": namespace,
            "owner_email": "benchmark@example.invalid",
            "kind": "bench",
            "traffic_class": "bench",
        },
    )
    identity = {
        "org": "dev",
        "agent": "benchmark",
        "namespace": namespace,
        "user_id": "-",
    }
    entries = [
        {"memory_key": f"p{i:06}", "memory_type": "semantic", "value": text}
        for i, text in enumerate(texts)
    ]
    for batch in batched(entries, 64, strict=False):
        result = post(
            client,
            "memory.bulk_set",
            {
                **identity,
                "entries": batch,
                "detect_updates": False,
                "contextualize": False,
            },
        )
        accepted = [r["memory_key"] for r in result["written"] if r["version"] > 0]
        if accepted != [entry["memory_key"] for entry in batch] or result.get(
            "duplicates"
        ):
            raise ValueError(
                f"Loom changed the input corpus: {result['written'][:2]}, "
                f"duplicates={result.get('duplicates')}, merged={result.get('merged')}"
            )
    return identity


async def measure_history(
    graph: DisposableNeo4j, client: httpx.Client, history: History, limit: int
) -> dict:
    passages = list(dict.fromkeys(history.passages))
    labels = [label for label, _ in passages]
    texts = [text for _, text in passages]
    if len(set(texts)) != len(texts):
        raise ValueError(
            f"Identical text attributed to different sources in {history.id}"
        )
    loom = store_loom(client, texts)
    loom_indices = {f"p{i:06}": i for i in range(len(labels))}
    rows = []
    async with Database(graph.settings) as db:
        store = LearningStore(db)
        ids = {}
        for i, text in enumerate(texts):
            learning = await store.remember(
                RememberInput(
                    guidance=text,
                    evidence=EvidenceInput(source_id=f"transcript:p{i:06}", text=text),
                ),
                actor=None,
            )
            ids[learning.id] = i
        for question in history.questions:
            recalled = await store.recall(
                RecallInput(query=question.text, limit=limit, max_chars=MAX_CHARS)
            )
            result = post(
                client,
                "memory.search",
                {
                    **loom,
                    "query": question.text,
                    "top_k": limit,
                    "namespace_scope": "this",
                    "search_mode": "rrf",
                    "auto_touch": False,
                    "bodies": "none",
                },
            )
            if result["retrieval_work"]["llm_calls_total"] != 0 or result.get(
                "degraded"
            ):
                raise ValueError(
                    f"Unexpected search configuration: {result.get('degraded')}, "
                    f"{result['retrieval_work']}"
                )
            lg_indices = [ids[r.id] for r in recalled.learnings]
            lm_indices = [loom_indices[h["memory_key"]] for h in result["results"]]
            rows.append(
                {
                    "id": question.id,
                    "history": history.id,
                    "category": question.category,
                    "gold": question.gold,
                    "loregraph": [labels[i] for i in lg_indices],
                    "loom": [labels[i] for i in lm_indices],
                    "loregraph_passages": lg_indices,
                    "loom_passages": lm_indices,
                    "loom_abstain": result["abstain"],
                }
            )
    return {
        "history": history.id,
        "passages": len(texts),
        "evidence_units": len(set(labels)),
        "corpus_sha256": hashlib.sha256(
            json.dumps(passages, ensure_ascii=False).encode()
        ).hexdigest(),
        "excluded": history.excluded,
        "rows": rows,
    }


def scored(row: dict, system: str, k: int, *, all_required: bool) -> bool:
    hits = set(row[system][:k])
    gold = set(row["gold"])
    return gold <= hits if all_required else bool(gold & hits)


def summarize(rows: list[dict], depths: tuple[int, ...]) -> dict:
    summary = {}
    for k in depths:
        for metric in ("any", "all"):
            pairs = Counter(
                (
                    scored(r, "loregraph", k, all_required=metric == "all"),
                    scored(r, "loom", k, all_required=metric == "all"),
                )
                for r in rows
            )
            summary[f"{metric}@{k}"] = {
                "loregraph": pairs[True, True] + pairs[True, False],
                "loom": pairs[True, True] + pairs[False, True],
                "loregraph_only": pairs[True, False],
                "loom_only": pairs[False, True],
            }
    return summary


def paired_interval(rows: list[dict], k: int) -> list[float]:
    """Paired difference in hit rate, resampling whole histories."""
    counts_by_history: dict[str, list[int]] = {}
    for r in rows:
        counts = counts_by_history.setdefault(r["history"], [0, 0])
        counts[0] += int(scored(r, "loregraph", k, all_required=False)) - int(
            scored(r, "loom", k, all_required=False)
        )
        counts[1] += 1
    histories = list(counts_by_history.values())
    rng = random.Random(SEED)
    draws = []
    for _ in range(10_000):
        sample = rng.choices(histories, k=len(histories))
        draws.append(100 * sum(p[0] for p in sample) / sum(p[1] for p in sample))
    draws.sort()
    return [draws[249], draws[9749]]


async def run(
    graph: DisposableNeo4j,
    client: httpx.Client,
    histories: list[History],
    limit: int,
    checkpoint: Path,
) -> list[dict]:
    measured = []
    await initialize_schema(graph.settings)
    for history in histories:
        path = checkpoint / f"{history.id}.json"
        if path.exists():
            measured.append(json.loads(path.read_text()))
            continue
        if measured:
            async with Database(graph.settings) as db, db.session() as session:
                for stmt in (
                    "DROP INDEX loregraph_learning_text",
                    "DROP INDEX loregraph_learning_vector",
                    "MATCH (n) DETACH DELETE n",
                ):
                    await (await session.run(stmt)).consume()
            await initialize_schema(graph.settings)
        typer.echo(
            f"{history.id}: {len(history.passages)} passages, {len(history.questions)} questions",
            err=True,
        )
        result = await measure_history(graph, client, history, limit)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result))
        tmp.replace(path)
        measured.append(result)
        typer.echo(f"Completed {len(measured)}/{len(histories)} histories.", err=True)
    return measured


def main(
    data: Path,
    loom_url: str,
    output: Path,
    work_dir: Path = Path(".local/evaluations/conversation-recall/checkpoints"),
    embedding_cache: Path = Path(".local/models"),
) -> None:
    """Run both retrieval systems on LoCoMo."""
    if data.resolve() == output.resolve():
        raise ValueError("Use a separate output file.")
    histories = load_histories(data)
    depths = (1, 5, 10)
    with httpx.Client(base_url=loom_url, timeout=180, trust_env=False) as client:
        health = client.get("/v1/health")
        health.raise_for_status()
        info = health.json()
        if (
            info.get("fake_embedding") is not False
            or info.get("embedding_model") != "local"
            or info.get("embedding_dim_probed") != 384
        ):
            raise ValueError(
                "Use Loom's local BGE-small 384-dimensional embedding model."
            )
        with disposable_neo4j(embedding_cache=embedding_cache) as graph:
            sources = [
                Path(__file__),
                Path(conversation_data.__file__),
                ROOT / "benchmarks/loom_scoped.py",
                ROOT / "benchmarks/loom-conversation.compose.yaml",
                ROOT / "src/loregraph/embeddings.py",
                ROOT / "src/loregraph/learnings/search.py",
                ROOT / "src/loregraph/learnings/models.py",
                ROOT / "uv.lock",
            ]
            config = {
                "dataset": "locomo",
                "data_sha256": DATA_SHA256,
                "seed": SEED,
                "depths": depths,
                "loregraph_max_chars": MAX_CHARS,
                "embedder": MODEL,
                "fastembed": version("fastembed"),
                "neo4j_image": graph.image,
                "neo4j_image_id": graph.image_id,
                "loom_version": info["version"],
                "loom_build": info["build_commit"],
                "loom_embedding_model": info["embedding_model"],
                "loom_search_mode": "rrf",
                "source_sha256": {str(p.relative_to(ROOT)): sha256(p) for p in sources},
            }
            signature = hashlib.sha256(
                json.dumps(config, sort_keys=True).encode()
            ).hexdigest()
            checkpoint = work_dir / signature
            checkpoint.mkdir(parents=True, exist_ok=True)
            parts = asyncio.run(run(graph, client, histories, max(depths), checkpoint))
    rows = [row for part in parts for row in part.pop("rows")]
    if len(rows) != sum(len(h.questions) for h in histories) or len(
        {r["id"] for r in rows}
    ) != len(rows):
        raise ValueError("Missing or duplicate scored questions")
    stats = summarize(rows, depths)
    manifest = {
        **config,
        "histories": parts,
        "questions": len(rows),
        "loom_abstained": sum(r["loom_abstain"] for r in rows),
        "scores": stats,
        "paired_any_95_pct_pp": paired_interval(rows, max(depths)),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp")
    tmp.write_text(
        "\n".join(json.dumps(r, separators=(",", ":")) for r in (manifest, *rows))
        + "\n"
    )
    tmp.replace(output)
    typer.echo(json.dumps(stats, indent=2))


if __name__ == "__main__":
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
    typer.run(main)
