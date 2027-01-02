"""Run Loom's memory search on the known-file coding workload."""

import json
from collections import Counter
from pathlib import Path, PurePosixPath
from time import monotonic, sleep
from uuid import uuid4

import httpx
import typer

from benchmarks.common import sha256
from benchmarks.scoped_recall import (
    BUDGET,
    FOLLOWUP,
    LIMIT,
    WORKLOAD,
    Arm,
    requests,
    topic_hints,
)
from loregraph.embeddings import search_text

REFERENCE = Path(__file__).parent / "results" / "scoped-after.jsonl"


def post(client: httpx.Client, op: str, body: dict) -> dict:
    deadline = monotonic() + 120
    response = client.post(f"/v1/{op}", json=body)
    while response.status_code == 429:
        details = response.json().get("detail", {})
        if not isinstance(details, dict) or not details.get("retryable"):
            break
        wait = max(1, float(details.get("retry_after_s") or 1))
        if monotonic() + wait > deadline:
            break
        sleep(wait)
        response = client.post(f"/v1/{op}", json=body)
    if response.is_error:
        raise RuntimeError(f"{op}: {response.status_code} {response.text[:800]}")
    return response.json()


def seed(
    client: httpx.Client, identity: dict, rules: list[dict]
) -> tuple[dict, Counter]:
    # The per-system comparison starts with the same current snapshot. Opaque
    # keys keep benchmark names such as "quota-preview" out of the search text.
    keys = {r["id"]: f"r{i:04}" for i, r in enumerate(rules)}
    superseded = {old for r in rules for old in r.get("supersedes", [])}
    aliases = {}
    verdicts = Counter()
    for rule in rules:
        if rule.get("retired") or rule["id"] in superseded:
            continue
        content = rule["input"]
        value = search_text(
            content["guidance"],
            content.get("rationale"),
            content.get("applicability"),
            content.get("limitation"),
        )
        scope = content["scope"]
        tags = [
            *(f"file:{p}" for p in scope.get("files", [])),
            *(f"module:{m}" for m in scope.get("modules", [])),
            *(f"topic:{t}" for t in topic_hints(value)),
            *(f"exception-to:{keys[k]}" for k in rule.get("exception_to", [])),
            *(f"supersedes:{keys[k]}" for k in rule.get("supersedes", [])),
        ]
        if scope.get("repository_wide"):
            tags.append("repository-wide")
        key = keys[rule["id"]]
        result = post(
            client,
            "memory.set",
            {
                **identity,
                "memory_key": key,
                "value": value,
                "memory_type": "semantic",
                "tags": tags,
                "source_resource_id": content["evidence"]["source_id"],
            },
        )
        if result["memory_key"] != key or result.get("merged_into_key"):
            raise ValueError(
                f"The corpus changed on write for {key}: {result.get('conflict_verdict')}"
            )
        aliases[key] = rule["id"]
        verdicts[result["conflict_verdict"]] += 1
    return aliases, verdicts


def search_inputs(
    query: str, files: tuple[str, ...], modules: list[dict]
) -> dict[str, dict]:
    native = requests(query, files)
    hints = native[Arm.TEXT_FILES_TOPICS].topic_names
    scopes = ["repository-wide", *(f"file:{p}" for p in files)]
    for module in modules:
        if any(
            PurePosixPath(p).full_match(pattern, case_sensitive=True)
            for p in files
            for pattern in module["patterns"]
        ):
            scopes.append(f"module:{module['name']}")
    # Loom's tags are OR-filters. Filter by the known scopes, and keep subjects
    # as hints in the text so a missing topic cannot exclude an eligible rule.
    scoped = {
        "query": query + ("\nTopics: " + ", ".join(hints) if hints else ""),
        "tags": scopes,
    }
    return {
        "context_as_text": {
            "query": native[Arm.CONTEXT_AS_TEXT].query,
            "search_mode": "semantic",
        },
        "scoped_semantic": {**scoped, "search_mode": "semantic"},
        "scoped_code": {**scoped, "recipe": "code"},
    }


def search(client: httpx.Client, identity: dict, query: dict, aliases: dict) -> dict:
    for limit in range(LIMIT, 0, -1):
        result = post(
            client,
            "memory.search",
            {
                **identity,
                **query,
                "top_k": limit,
                "auto_touch": False,
                "explain": False,
                "include_tags": True,
                "bodies": "full",
                "render": "reader",
            },
        )
        hits = [h["memory_key"] for h in result["results"]]
        block = result["reader_block"]
        # Count the evidence a caller passes to an agent, including scope and
        # exception tags. Loom also returns a standing prompt for its own reader.
        tags = {h["memory_key"]: h["tags"] for h in result["results"]}
        chars = (
            len(block)
            + 1
            + len(json.dumps(tags, ensure_ascii=False, separators=(",", ":")))
        )
        if chars <= BUDGET:
            return {
                "raw_rules": [aliases[key] for key in hits],
                "rules": []
                if result["abstain"]
                else [aliases[key] for key in hits if f"[{key}]" in block],
                "abstain": result["abstain"],
                "abstain_code": result["abstain_code"],
                "reader_chars": chars,
                "reader_instruction_chars": len(result["reader_instructions"]),
                "envelope_chars": len(
                    json.dumps(result, ensure_ascii=False, separators=(",", ":"))
                ),
                "limit": limit,
                "embedding_model": result["embedding_model"],
                "degraded": result.get("degraded", []),
                "llm_calls": result.get("retrieval_work", {}).get("llm_calls_total"),
            }
    raise ValueError("Loom's reader context exceeds the budget even with a single hit.")


def counts(rows: list[dict], arm: str) -> dict[str, int]:
    positives = [r for r in rows if r["expected"]]
    negatives = [r for r in rows if not r["expected"]]
    return {
        "positive": len(positives),
        "all_rules": sum(
            r["expected"].keys() <= set(r["loom"][arm]["rules"]) for r in positives
        ),
        "unrelated": len(negatives),
        "unrelated_with_output": sum(bool(r["loom"][arm]["rules"]) for r in negatives),
    }


def main(base_url: str, output: Path, reference: Path = REFERENCE) -> None:
    """Use a disposable Loom server and compare with the saved LoreGraph run."""
    if output.resolve() in {p.resolve() for p in (WORKLOAD, FOLLOWUP, reference)}:
        raise ValueError("Choose an output path separate from the benchmark inputs.")
    header, *previous = map(json.loads, reference.read_text().splitlines())
    for path in (WORKLOAD, FOLLOWUP):
        if header["sha256"][path.name] != sha256(path):
            raise ValueError(f"Fixture differs from the LoreGraph run: {path}")
    workload = json.loads(WORKLOAD.read_text())
    tasks = [t for t in workload["tasks"] if t["split"] == "holdout"]
    tasks.extend({**t, "split": "followup"} for t in json.loads(FOLLOWUP.read_text()))
    identity = {
        "org": "dev",
        "namespace": f"lg-bench-{uuid4().hex[:12]}",
        "agent": "benchmark",
        "user_id": "-",
    }
    rows = []
    with httpx.Client(base_url=base_url, timeout=120, trust_env=False) as client:
        health = client.get("/v1/health")
        health.raise_for_status()
        info = health.json()
        if info.get("fake_embedding") is not False:
            raise ValueError("The benchmark needs a real embedding model.")
        post(
            client,
            "namespace.register",
            {
                "org": identity["org"],
                "namespace": identity["namespace"],
                "owner_email": "benchmark@example.invalid",
                "kind": "bench",
                "traffic_class": "bench",
                "description": "Disposable scoped coding retrieval benchmark",
            },
        )
        aliases, writes = seed(client, identity, workload["rules"])
        typer.echo(f"Seeded {len(aliases)} active rules.", err=True)
        for t, prev in zip(tasks, previous, strict=True):
            if (t["id"], t["query"], t["files"], t["expected"]) != (
                prev["id"],
                prev["query"],
                prev["known_files"],
                prev["expected"],
            ):
                raise ValueError(f"Task differs from the LoreGraph run: {t['id']}")
            inputs = search_inputs(t["query"], tuple(t["files"]), workload["modules"])
            outputs = {
                arm: search(client, identity, req, aliases)
                for arm, req in inputs.items()
            }
            rows.append(
                {
                    "id": t["id"],
                    "split": t["split"],
                    "expected": t["expected"],
                    "loom": outputs,
                    "loregraph": {
                        arm: [h["rule"] for h in prev["results"][arm]]
                        for arm in (Arm.CONTEXT_AS_TEXT, Arm.TEXT_FILES_TOPICS)
                    },
                }
            )
            if len(rows) % 20 == 0:
                typer.echo(f"Scored {len(rows)}/{len(tasks)} tasks.", err=True)
    summary = {
        split: {
            arm: counts([r for r in rows if r["split"] == split], arm)
            for arm in rows[0]["loom"]
        }
        for split in ("holdout", "followup")
    }
    manifest = {
        "loom_version": info.get("version"),
        "loom_build_commit": info.get("build_commit"),
        "embedding_model": info["embedding_model"],
        "embedding_dimensions": info.get("embedding_dim_probed"),
        "storage_authority": info.get("storage_authority"),
        "adaptive_thresholds": info.get("adaptive_thresholds"),
        "fake_llm": info.get("fake_llm"),
        "namespace": identity["namespace"],
        "write_verdicts": dict(writes),
        "rules_seeded": len(aliases),
        "limit": LIMIT,
        "max_reader_chars": BUDGET,
        "sha256": {
            p.name: sha256(p) for p in (Path(__file__), WORKLOAD, FOLLOWUP, reference)
        },
        "summary": summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(json.dumps(r) for r in (manifest, *rows)) + "\n")
    typer.echo(json.dumps(summary, indent=2))


if __name__ == "__main__":
    typer.run(main)
