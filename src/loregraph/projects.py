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
    def load_settings(cls, path: Path) -> dict[str, Settings]:
        try:
            with path.open("rb") as file:
                manifest = cls.model_validate(tomllib.load(file))
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise LearningError(f"Cannot read the project manifest at {path}.") from exc
        settings = {}
        for name, filename in manifest.projects.items():
            env_file = path.parent / filename
            if not env_file.is_file():
                raise LearningError(f"Missing environment file for {name}: {env_file}")
            settings[name] = Settings.load(env_file)
        return settings
