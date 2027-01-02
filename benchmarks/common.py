import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_CHARS = 100_000


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
