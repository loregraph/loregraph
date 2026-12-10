"""List local coding sessions and read authored messages for one repository."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from itertools import islice
from pathlib import Path
from typing import Any


class Harness(StrEnum):
    CODEX = "codex"
    CLAUDE = "claude"


@dataclass(frozen=True)
class Session:
    harness: Harness
    id: str
    cwd: str
    transcript: str
    started_at: str


def git_worktrees(repository: Path) -> set[Path]:
    result = subprocess.run(
        ["git", "-C", str(repository), "worktree", "list", "--porcelain", "-z"],
        capture_output=True,
        check=True,
        text=True,
    )
    return {
        Path(entry.removeprefix("worktree ")).resolve()
        for entry in result.stdout.split("\0")
        if entry.startswith("worktree ")
    }


def in_repository(directory: str, roots: set[Path]) -> bool:
    path = Path(directory)
    if not path.is_absolute():
        return False
    path = path.resolve()
    if not any(path.is_relative_to(root) for root in roots):
        return False
    for parent in (path, *path.parents):
        if parent in roots:
            return True
        if (parent / ".git").exists():
            return False
    return False


def entries(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open(encoding="utf-8", errors="replace") as stream:
        for number, line in enumerate(stream, 1):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield number, record


def describe(path: Path) -> Session | None:
    for _, record in islice(entries(path), 128):
        if record.get("type") == "session_meta":
            meta = record.get("payload")
            if not isinstance(meta, dict):
                continue
            source = meta.get("source")
            if isinstance(source, dict) and "subagent" in source:
                return None
            harness, identifier, cwd = Harness.CODEX, meta.get("id"), meta.get("cwd")
        elif record.get("sessionId") and not record.get("isSidechain"):
            harness, identifier, cwd = (
                Harness.CLAUDE,
                record["sessionId"],
                record.get("cwd"),
            )
        else:
            continue
        if isinstance(identifier, str) and isinstance(cwd, str):
            return Session(
                harness, identifier, cwd, str(path), record.get("timestamp") or ""
            )
    return None


def local_transcripts(harness: str) -> Iterator[Path]:
    if harness in {"all", Harness.CODEX}:
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
        for folder in ("sessions", "archived_sessions"):
            yield from (home / folder).rglob("rollout-*.jsonl")
    if harness in {"all", Harness.CLAUDE}:
        home = Path(
            os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")
        ).expanduser()
        yield from (home / "projects").glob("*/*.jsonl")


def day(timestamp: object) -> date | None:
    if isinstance(timestamp, str):
        try:
            return date.fromisoformat(timestamp[:10])
        except ValueError:
            pass
    return None


_TEXT_BLOCKS = {"input_text", "output_text", "text"}
_INJECTED_PREFIXES = (
    "# AGENTS.md instructions",
    "<environment_context>",
    "<skills_instructions>",
    "<permissions instructions>",
    "<system-reminder>",
    "<local-command-",
    "<command-name>",
)


def message_text(content: object) -> str:
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        parts = [
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") in _TEXT_BLOCKS
            and isinstance(part.get("text"), str)
        ]
    else:
        return ""
    return "\n".join(
        text for text in parts if not text.lstrip().startswith(_INJECTED_PREFIXES)
    )


def authored_messages(
    session: Session, roots: set[Path], since: date, until: date
) -> Iterator[dict[str, Any]]:
    current_cwd = session.cwd
    turn = None
    checked_cwds: dict[str, bool] = {}
    for number, record in entries(Path(session.transcript)):
        kind = record.get("type")
        if session.harness is Harness.CODEX:
            item = record.get("payload")
            if not isinstance(item, dict):
                continue
            if kind == "turn_context":
                current_cwd = item.get("cwd") or current_cwd
                turn = item.get("turn_id") or turn
            if kind == "event_msg" and item.get("type") == "task_started":
                turn = item.get("turn_id")
            if kind == "event_msg" and item.get("type") == "task_complete":
                turn = None
            if kind != "response_item" or item.get("type") != "message":
                continue
            cwd, message_id = current_cwd, item.get("id")
        else:
            if (
                kind not in {"user", "assistant"}
                or record.get("isMeta")
                or record.get("isSidechain")
                or record.get("isCompactSummary")
            ):
                continue
            item, cwd, message_id = (
                record.get("message", {}),
                record.get("cwd"),
                record.get("uuid"),
            )
        if not isinstance(item, dict):
            continue
        timestamp = record.get("timestamp")
        recorded_day = day(timestamp)
        role = item.get("role")
        if not (
            recorded_day
            and since <= recorded_day <= until
            and role in {"user", "assistant"}
            and isinstance(cwd, str)
        ):
            continue
        if cwd not in checked_cwds:
            checked_cwds[cwd] = in_repository(cwd, roots)
        if not checked_cwds[cwd]:
            continue
        text = message_text(item.get("content"))
        if not text.strip():
            continue
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        if session.harness is Harness.CODEX and role == "user" and turn:
            message_id = f"{turn}:{digest}"
        source_key = message_id or f"line-{number}:{digest}"
        yield {
            "source_id": f"{session.harness}:{session.id}:{source_key}",
            "role": role,
            "text": text,
            "cwd": cwd,
            "timestamp": timestamp,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("list", "read"))
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    parser.add_argument("--former-worktree", type=Path, action="append", default=[])
    parser.add_argument("--harness", choices=("all", *Harness), default="all")
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--since", type=date.fromisoformat)
    parser.add_argument("--until", type=date.fromisoformat)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()
    until = args.until or datetime.now(UTC).date()
    since = args.since or until - timedelta(days=29)
    if args.offset < 0 or args.limit < 1 or since > until:
        parser.error(
            "Use a nonnegative offset, a positive limit, and an ordered date window."
        )
    try:
        roots = git_worktrees(args.repository)
    except (OSError, subprocess.CalledProcessError):
        parser.error("--repository must point to the target Git checkout.")
    roots.update(path.expanduser().resolve() for path in args.former_worktree)
    if args.command == "read":
        if args.transcript is None:
            parser.error("read needs --transcript from the session list.")
        try:
            session = describe(args.transcript.expanduser().resolve())
        except OSError:
            parser.error("Could not read the specified transcript.")
        if session is None or not in_repository(session.cwd, roots):
            parser.error(
                "Could not verify this transcript belongs to the target repository."
            )
        messages = authored_messages(session, roots, since, until)
        for message in islice(messages, args.offset, args.offset + args.limit):
            print(json.dumps(message, ensure_ascii=False))
        return

    matches = []
    for path in local_transcripts(args.harness):
        try:
            if path.is_symlink():
                continue
            modified = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            if modified.date() < since:
                continue
            session = describe(path)
        except OSError:
            print(f"Could not read session metadata for {path}", file=sys.stderr)
            continue
        if session and in_repository(session.cwd, roots):
            started = day(session.started_at)
            if started is None or started <= until:
                matches.append((modified, session))
    matches.sort(key=lambda entry: (entry[0], entry[1].transcript), reverse=True)
    unique = {}
    for modified, session in matches:
        unique.setdefault((session.harness, session.id), (modified, session))
    matches = list(unique.values())
    print(
        json.dumps(
            {
                "matched": len(matches),
                "sessions": [
                    {**asdict(session), "modified_at": modified.isoformat()}
                    for modified, session in matches[
                        args.offset : args.offset + args.limit
                    ]
                ],
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
