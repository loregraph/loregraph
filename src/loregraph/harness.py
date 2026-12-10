"""Launch Codex with one repository's memory without editing its checkout."""

import json
import shlex
import subprocess
import sys
from pathlib import Path


def codex_command(
    repo_root: Path,
    env_file: Path,
    *,
    capture: bool = False,
    arguments: list[str] | None = None,
) -> list[str]:
    repo_root, env_file = repo_root.resolve(), env_file.resolve()
    hook = [
        sys.executable,
        "-m",
        "loregraph",
        "hook",
        "--env-file",
        str(env_file),
        "--repo-root",
        str(repo_root),
    ]
    if capture:
        hook.append("--capture")
    handler = {
        "type": "command",
        "command": shlex.join(hook),
        "timeout": 15,
        "additionalContextLimit": 4000,
    }
    hooks = {
        "UserPromptSubmit": [{"hooks": [handler]}],
        "PostToolUse": [
            {"matcher": "Bash|apply_patch|Read|read_file", "hooks": [handler]}
        ],
    }

    # JSON strings are valid TOML basic strings; structures are rendered separately.
    def toml(value: object) -> str:
        if isinstance(value, dict):
            return (
                "{"
                + ",".join(f"{json.dumps(k)}={toml(v)}" for k, v in value.items())
                + "}"
            )
        if isinstance(value, list):
            return "[" + ",".join(toml(v) for v in value) + "]"
        return json.dumps(value)

    overrides = {
        "mcp_servers.loregraph.command": sys.executable,
        "mcp_servers.loregraph.args": ["-m", "loregraph.server"],
        "mcp_servers.loregraph.env": {"LOREGRAPH_ENV_FILE": str(env_file)},
        "mcp_servers.loregraph.startup_timeout_sec": 30,
        "mcp_servers.loregraph.tool_timeout_sec": 120,
        "hooks": hooks,
    }
    command = ["codex", "-C", str(repo_root)]
    for key, value in overrides.items():
        command.extend(["-c", f"{key}={toml(value)}"])
    command.extend(arguments or [])
    return command


def launch(
    repo_root: Path, env_file: Path, *, capture: bool, arguments: list[str]
) -> int:
    return subprocess.call(
        codex_command(repo_root, env_file, capture=capture, arguments=arguments)
    )
