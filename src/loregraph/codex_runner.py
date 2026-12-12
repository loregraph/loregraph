"""Run structured Codex analysis and expose only safe, actionable diagnostics."""

import asyncio
import json
import re
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ValidationError

from loregraph.errors import ProviderError
from loregraph.model_runner import strict_schema

CODEX_TIMEOUT_SECONDS = 120
_DIAGNOSTIC_BYTES = 64 * 1024


async def _tail(stream: asyncio.StreamReader) -> bytes:
    """Drain even very long model events, retaining only the last diagnostic window."""
    tail = bytearray()
    while chunk := await stream.read(16384):
        tail.extend(chunk)
        del tail[:-_DIAGNOSTIC_BYTES]
    return bytes(tail)


def _error_message(stdout: bytes, stderr: bytes) -> str:
    """Read only CLI error events. Agent messages can contain arbitrary evidence."""
    for line in reversed(stdout.splitlines()):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "turn.failed":
            event = event.get("error")
        elif event.get("type") != "error":
            continue
        message = event.get("message") if isinstance(event, dict) else None
        if isinstance(message, str) and message not in ("", "turn failed"):
            return message.lower()
    # CLI startup failures can precede the event stream.
    for line in reversed(stderr.decode(errors="replace").lower().splitlines()):
        if line.startswith("error:"):
            return line
    return ""


def _exit_error(stdout: bytes, stderr: bytes, returncode: int) -> ProviderError:
    message = _error_message(stdout, stderr)
    status = re.search(r"\b(?:status(?: code)?|http)[\s:=]+([45]\d\d)\b", message)
    code = int(status[1]) if status else None
    if any(
        s in message
        for s in (
            "invalid_json_schema",
            "invalid schema for response_format",
            "invalid schema for response format",
        )
    ):
        return ProviderError(
            "The provider rejected LoreGraph’s output schema. Check the worker version "
            "and the provider’s structured-output support before retrying."
        )
    if code == 401 or any(
        s in message
        for s in (
            "invalid_api_key",
            "incorrect api key",
            "not logged in",
            "token_expired",
            "refresh token has expired",
            "authentication token could not be refreshed",
        )
    ):
        return ProviderError(
            "Codex authentication failed. Run `codex login status` as the worker "
            "user and check its provider credentials before retrying."
        )
    if code == 403:
        return ProviderError(
            "The provider denied access. Check the worker account’s permissions for the configured model."
        )
    if code == 429 or any(
        s in message
        for s in ("rate_limit_exceeded", "insufficient_quota", "usage limit")
    ):
        return ProviderError(
            "The provider’s rate or usage limit was reached. Check the account’s "
            "available usage and retry when capacity is available."
        )
    if code == 408 or "timed out" in message:
        return ProviderError(
            "The provider request timed out. Check connectivity and retry the saved job."
        )
    if (code is not None and code >= 500) or any(
        s in message
        for s in (
            "error sending request",
            "stream disconnected",
            "connection refused",
            "connection reset",
        )
    ):
        return ProviderError(
            "The provider service could not complete the request. Check its "
            "availability and the worker’s network connection, then retry."
        )
    return ProviderError(
        f"Codex exited with status {returncode}. Check the worker’s Codex CLI "
        "and provider configuration before retrying."
    )


async def codex_json[T: BaseModel](
    prompt: str,
    output_type: type[T],
    *,
    command: str = "codex",
    timeout_seconds: float = CODEX_TIMEOUT_SECONDS,
) -> T:
    with TemporaryDirectory(prefix="loregraph-extract-") as directory:
        root = Path(directory)
        schema = strict_schema(output_type)
        (root / "schema.json").write_text(json.dumps(schema))
        output = root / "result.json"
        try:
            async with asyncio.timeout(timeout_seconds):
                process = await asyncio.create_subprocess_exec(
                    command,
                    "exec",
                    "--json",
                    "--ignore-user-config",
                    "--ephemeral",
                    "--sandbox",
                    "read-only",
                    "--skip-git-repo-check",
                    "-c",
                    "features.shell_tool=false",
                    "-c",
                    "features.apps=false",
                    "-c",
                    'web_search="disabled"',
                    "--output-schema",
                    str(root / "schema.json"),
                    "--output-last-message",
                    str(output),
                    "-",
                    cwd=root,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                try:
                    assert process.stdin and process.stdout and process.stderr
                    process.stdin.write(prompt.encode())
                    process.stdin.close()
                    stdout, stderr = await asyncio.gather(
                        _tail(process.stdout), _tail(process.stderr)
                    )
                    status = await process.wait()
                finally:
                    if process.returncode is None:
                        with suppress(ProcessLookupError):
                            process.kill()
                        await process.communicate()
        except TimeoutError:
            raise ProviderError(
                f"Codex timed out after {timeout_seconds:g}s. Check provider availability and retry the saved job."
            ) from None
        except OSError:
            raise ProviderError(
                "The worker could not run the Codex CLI. Check that codex is installed, executable and on the worker’s PATH."
            ) from None
        if status:
            raise _exit_error(stdout, stderr, status)
        try:
            return output_type.model_validate_json(output.read_bytes())
        except FileNotFoundError:
            raise ProviderError(
                "Codex finished without a result. Check structured-output support and retry the saved job."
            ) from None
        except OSError:
            raise ProviderError(
                "The worker could not read the Codex result. Check its temporary directory and retry."
            ) from None
        except ValidationError:
            raise ProviderError(
                "The Codex result did not match LoreGraph’s expected JSON format. "
                "Retry the saved job and check provider compatibility if it repeats."
            ) from None
