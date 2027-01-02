"""Replay coding tasks with the context available once the edited files are known."""

import asyncio
import json
import logging
import re
import subprocess
from enum import StrEnum
from importlib.metadata import version
from pathlib import Path
from uuid import UUID

import typer

from benchmarks.common import sha256
from loregraph.db import Database, initialize_schema
from loregraph.embeddings import MODEL
from loregraph.learnings import models, search
from loregraph.learnings.models import (
    LearningRef,
    ModuleInput,
    RecallInput,
    RememberInput,
    RetireInput,
    TopicInput,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore
from tooling.neo4j import DisposableNeo4j, disposable_neo4j

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "retrieval"
WORKLOAD = FIXTURES / "operations-v2.json"
FOLLOWUP = FIXTURES / "known-file-followup.json"
LIMIT = 3
BUDGET = 4000

# The fixture predates topics. Apply the same catalog to visible rule prose and
# task wording independently. Neither file paths nor grading labels select hints.
TOPICS = {
    "Transactions": r"\b(transaction\w*|commit\w*|atomic\w*|rollback\w*|checkpoints?)\b",
    "Retries": r"\b(retr(y|ies|ied|ying)|idempoten\w*|deduplicat\w*|tim(e|es|ed) out|timeouts?|resum\w*|replay\w*|outages?)\b",
    "Event delivery": r"\b(events?|messages?|notifications?|notify|notifies|publish\w*|queues?|queued|enqueue\w*|callbacks?|webhooks?)\b",
    "Data formats": r"\b(csv|json|spreadsheet\w*|encod\w*|decod\w*|unicode|utf-?8|iso-8859-1|serializ\w*)\b",
    "Access and identity": r"\b(signature\w*|signed|signing|sign in|authenticat\w*|permissions?|identity|actor|guests?)\b",
    "Time and ordering": r"\b(time zones?|timestamps?|time range|dates?|order(ed|ing)?|sorting|sort key|pagination|paginat\w*|cursors?)\b",
    "Capacity": r"\b(capacity|quotas?|limits?|allowances?|usage|rate limit\w*)\b",
    "Presentation": r"\b(display\w*|headings?|tooltips?|labels?|locale|localiz\w*|translations?|icons?|illustrations?|badges?|css|spacing)\b",
}


class Arm(StrEnum):
    TEXT = "text"
    TEXT_TOPICS = "text_topics"
    CONTEXT_AS_TEXT = "context_as_text"
    FILES = "files"
    TEXT_FILES = "text_files"
    TEXT_FILES_TOPICS = "text_files_topics"


def topic_hints(text: str) -> tuple[str, ...]:
    return tuple(
        name for name, pattern in TOPICS.items() if re.search(pattern, text, re.I)
    )


def requests(query: str, files: tuple[str, ...]) -> dict[Arm, RecallInput]:
    hints = topic_hints(query)
    prompt = f"{query}\nFiles: {', '.join(files)}"
    if hints:
        prompt += f"\nTopics: {', '.join(hints)}"
    return {
        arm: RecallInput(
            query=text, files=paths, topic_names=topics, limit=LIMIT, max_chars=BUDGET
        )
        for arm, text, paths, topics in (
            (Arm.TEXT, query, (), ()),
            (Arm.TEXT_TOPICS, query, (), hints),
            (Arm.CONTEXT_AS_TEXT, prompt, (), ()),
            (Arm.FILES, None, files, ()),
            (Arm.TEXT_FILES, query, files, ()),
            (Arm.TEXT_FILES_TOPICS, query, files, hints),
        )
    }


async def seed(store: LearningStore, workload: dict) -> dict[UUID, str]:
    modules = ModuleStore(store.database)
    for module in workload["modules"]:
        await modules.set(ModuleInput.model_validate(module))
    catalog = TopicStore(store.database)
    for topic in TOPICS:
        await catalog.add(TopicInput(name=topic))
    refs: dict[str, LearningRef] = {}
    for rule in workload["rules"]:
        content = rule["input"]
        prose = " ".join(
            content.get(k) or ""
            for k in ("guidance", "applicability", "rationale", "limitation")
        )
        request = RememberInput.model_validate(
            {
                **content,
                "topic_names": topic_hints(prose),
                **{
                    kind: [refs[key] for key in rule.get(kind, [])]
                    for kind in ("exception_to", "supersedes")
                },
            }
        )
        learned = await store.remember(request, actor=None)
        refs[rule["id"]] = LearningRef(
            learning_id=learned.id, revision=learned.current_revision
        )
        if rule.get("retired"):
            await store.retire(
                learned.id,
                RetireInput(
                    expected_revision=learned.current_revision,
                    reason="Retired before these tasks.",
                ),
                actor=None,
            )
    return {ref.learning_id: name for name, ref in refs.items()}


async def measure(
    graph: DisposableNeo4j, workload: dict, tasks: list[dict]
) -> list[dict]:
    await initialize_schema(graph.settings)
    rows = []
    async with Database(graph.settings) as db:
        store = LearningStore(db)
        aliases = await seed(store, workload)
        for task in tasks:
            calls = requests(task["query"], tuple(task["files"]))
            outputs = {}
            chars = {}
            for arm, request in calls.items():
                response = await store.recall(request)
                chars[arm] = len(response.context_json())
                outputs[arm] = [
                    {
                        "rule": aliases[hit.id],
                        "files": sorted({m.file for m in hit.matches}),
                        "modules": sorted(
                            {m.module for m in hit.matches if m.module is not None}
                        ),
                    }
                    for hit in response.learnings
                ]
            rows.append(
                {
                    "id": task["id"],
                    "split": task["split"],
                    "query": task["query"],
                    "known_files": task["files"],
                    "topic_hints": calls[Arm.TEXT_TOPICS].topic_names,
                    "expected": task["expected"],
                    "forbidden": task.get("forbidden", {}),
                    "results": outputs,
                    "response_chars": chars,
                }
            )
    return rows


def summarize(rows: list[dict], arm: Arm) -> dict[str, int]:
    positives = complete = complete_files = unrelated_with_output = wrong = 0
    for row in rows:
        found = {hit["rule"]: set(hit["files"]) for hit in row["results"][arm]}
        expected = row["expected"]
        if expected:
            positives += 1
            complete += expected.keys() <= found.keys()
            complete_files += all(
                found.get(key) and set(paths) <= found[key]
                for key, paths in expected.items()
            )
        elif found:
            unrelated_with_output += 1
        wrong += any(
            key in found and (not paths or found[key].intersection(paths))
            for key, paths in row["forbidden"].items()
        )
    counts = {
        "positive": positives,
        "all_rules": complete,
        "unrelated": len(rows) - positives,
        "unrelated_with_output": unrelated_with_output,
    }
    if arm in (Arm.FILES, Arm.TEXT_FILES, Arm.TEXT_FILES_TOPICS):
        counts.update(
            all_rules_and_files=complete_files, tasks_with_forbidden_match=wrong
        )
    return counts


def main(output: Path, embedding_cache: Path = Path(".local/models")) -> None:
    """Write the setup, per-condition counts and ordered results as JSONL."""
    if output.resolve() in (WORKLOAD.resolve(), FOLLOWUP.resolve()):
        raise ValueError("Choose an output path separate from the input fixtures.")
    hashes = {
        p.name: sha256(p)
        for p in (
            WORKLOAD,
            FOLLOWUP,
            Path(__file__),
            Path(search.__file__),
            Path(models.__file__),
        )
    }
    workload = json.loads(WORKLOAD.read_text())
    tasks = [t for t in workload["tasks"] if t["split"] == "holdout"]
    tasks.extend({**t, "split": "followup"} for t in json.loads(FOLLOWUP.read_text()))
    with disposable_neo4j(embedding_cache=embedding_cache) as graph:
        rows = asyncio.run(measure(graph, workload, tasks))
    summary = {
        split: {
            arm: summarize([r for r in rows if r["split"] == split], arm) for arm in Arm
        }
        for split in ("holdout", "followup")
    }
    manifest = {
        "loregraph_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "sha256": hashes,
        "embedding_model": MODEL,
        "fastembed": version("fastembed"),
        "image": graph.image,
        "image_id": graph.image_id,
        "limit": LIMIT,
        "max_chars": BUDGET,
        "summary": summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "\n".join(json.dumps(record) for record in [manifest, *rows]) + "\n"
    )
    typer.echo(json.dumps(summary, indent=2))


if __name__ == "__main__":
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
    typer.run(main)
