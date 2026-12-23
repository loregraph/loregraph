"""Operator-configured project names and their repository databases."""

import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from loregraph.config import Settings
from loregraph.errors import LearningError

PROJECT_NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
ProjectName = Annotated[str, StringConstraints(pattern=f"^{PROJECT_NAME}$")]


class ProjectManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projects: dict[ProjectName, Path] = Field(min_length=1)

    @classmethod
    def files(cls, path: Path) -> dict[str, Path]:
        try:
            with path.open("rb") as file:
                manifest = cls.model_validate(tomllib.load(file))
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise LearningError(f"Cannot read the project manifest at {path}.") from exc
        return {name: path.parent / file for name, file in manifest.projects.items()}

    @classmethod
    def load_settings(cls, path: Path) -> dict[str, Settings]:
        return {
            name: project_settings(name, file) for name, file in cls.files(path).items()
        }


def project_settings(name: str, env_file: Path) -> Settings:
    if not env_file.is_file():
        raise LearningError(f"Missing environment file for {name}: {env_file}")
    return Settings.load(env_file)
