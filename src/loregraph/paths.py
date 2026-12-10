"""Repository-relative identities shared by worktrees, without reading files."""

import subprocess
from pathlib import Path, PurePosixPath, PureWindowsPath


def normalize_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not value.strip()
        or str(path) == "."
        or path.is_absolute()
        or PureWindowsPath(value).drive
        or "\\" in value
        or "\x00" in value
        or ".." in path.parts
    ):
        raise ValueError("Use a path inside the repository, with '/' separators.")
    return str(path)


def normalize_pattern(value: str) -> str:
    pattern = normalize_path(value)
    if any("**" in part and part != "**" for part in pattern.split("/")):
        raise ValueError("A recursive '**' wildcard must occupy a whole path segment.")
    return pattern


def relative_path(value: str, repository_root: Path | None = None) -> str:
    """Accept absolute CLI paths without storing a worktree-specific prefix."""
    path = Path(value)
    if path.is_absolute():
        if repository_root is None:
            result = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                raise ValueError(
                    "Absolute paths require --repo-root or a Git worktree."
                )
            repository_root = Path(result.stdout.strip())
        try:
            value = path.relative_to(repository_root.absolute()).as_posix()
        except ValueError:
            raise ValueError("The file is outside the repository root.") from None
    return normalize_path(value)
