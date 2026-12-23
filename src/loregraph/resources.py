"""Find bundled files in the installed wheel or editable source tree."""

from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_BUNDLED = _PACKAGE / "_assets"
if _PACKAGE.parent.name == "src" and not _BUNDLED.is_dir():
    COMPOSE_FILE = _PACKAGE.parents[1] / "compose.yaml"
    EXPLORER_DIST = _PACKAGE.parents[1] / "web/explorer/dist"
    SKILLS_DIR = _PACKAGE.parents[1] / "skills"
else:
    COMPOSE_FILE = _BUNDLED / "compose.yaml"
    EXPLORER_DIST = _BUNDLED / "explorer"
    SKILLS_DIR = _BUNDLED / "skills"
