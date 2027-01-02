"""Build isolated conversation histories and keep their answer keys out of search."""

import json
from dataclasses import dataclass, field
from pathlib import Path

from benchmarks.common import sha256

DATA_SHA256 = "79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4"
SEED = 13


@dataclass
class Question:
    id: str
    text: str
    category: str
    gold: list[str]


@dataclass
class History:
    id: str
    # Each text has a source label for scoring. Search sees only the text.
    passages: list[tuple[str, str]]
    questions: list[Question]
    excluded: dict[str, str] = field(default_factory=dict)


def locomo(items: list[dict]) -> list[History]:
    histories = []
    for item in items:
        conversation = item["conversation"]
        passages = []
        for key, turns in conversation.items():
            if not key.startswith("session_") or not key[8:].isdigit():
                continue
            date = conversation[f"{key}_date_time"]
            for turn in turns:
                text = f"{date}\n{turn['speaker']}: {turn['text']}"
                if turn.get("blip_caption"):
                    text += f"\nImage caption: {turn['blip_caption']}"
                passages.append((turn["dia_id"], text))
        labels = {label for label, _ in passages}
        if len(labels) != len(passages):
            raise ValueError(f"Duplicate dialogue ID in {item['sample_id']}")
        history = History(item["sample_id"], passages, [])
        for index, qa in enumerate(item["qa"]):
            qid = f"{history.id}/{index}"
            gold = sorted(set(qa.get("evidence", [])))
            if qa["category"] == 5:
                history.excluded[qid] = "adversarial"
            elif not gold or not set(gold) <= labels:
                history.excluded[qid] = "missing or unresolved evidence"
            else:
                history.questions.append(
                    Question(qid, qa["question"], str(qa["category"]), gold)
                )
        histories.append(history)
    return histories


def load_histories(data: Path) -> list[History]:
    if sha256(data) != DATA_SHA256:
        raise ValueError("Unexpected LoCoMo dataset checksum")
    return locomo(json.loads(data.read_bytes()))
