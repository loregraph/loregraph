"""Configuration for the database belonging to one repository."""

import os
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Self
from uuid import UUID

from cronsim import CronSim, CronSimError
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from loregraph.actors import Actor, ActorKind, ActorName

ENV_CONFIG = SettingsConfigDict(
    env_prefix="LOREGRAPH_",
    env_file=".env",
    env_file_encoding="utf-8",
    extra="ignore",
)


class AnalysisProvider(StrEnum):
    CODEX = "codex"
    OPENAI = "openai"


class Settings(BaseSettings):
    model_config = ENV_CONFIG

    neo4j_uri: str = "bolt://127.0.0.1:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: SecretStr = Field(min_length=1)
    neo4j_database: str = "neo4j"
    embedding_cache: Path = Path(".local/models")
    analysis_provider: AnalysisProvider = AnalysisProvider.CODEX
    openai_api_key: SecretStr | None = Field(default=None, repr=False)
    openai_model: str = Field(default="gpt-6.2-sol", min_length=1)
    consolidation_schedule: str | None = None

    local_actor_id: UUID | None = None
    local_actor_name: ActorName | None = None

    @field_validator("consolidation_schedule")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value.split()) != 5:
            raise ValueError("Use a five-field UTC cron expression.")
        try:
            next(CronSim(value, datetime.now(UTC)))
        except (CronSimError, StopIteration) as exc:
            raise ValueError(
                "Use a UTC cron expression with a future run time."
            ) from exc
        return value

    @model_validator(mode="after")
    def require_actor_settings_together(self) -> Self:
        if (self.local_actor_id is None) != (self.local_actor_name is None):
            raise ValueError(
                "Set both LOREGRAPH_LOCAL_ACTOR_ID and LOREGRAPH_LOCAL_ACTOR_NAME."
            )
        return self

    @model_validator(mode="after")
    def require_provider_credentials(self) -> Self:
        if self.analysis_provider == AnalysisProvider.OPENAI and not (
            self.openai_api_key and self.openai_api_key.get_secret_value().strip()
        ):
            raise ValueError("Set LOREGRAPH_OPENAI_API_KEY for the OpenAI workers.")
        return self

    @property
    def local_actor(self) -> Actor | None:
        if self.local_actor_id is None or self.local_actor_name is None:
            return None
        return Actor(
            id=self.local_actor_id, kind=ActorKind.LOCAL, name=self.local_actor_name
        )

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        return cls(_env_file=env_file or os.environ.get("LOREGRAPH_ENV_FILE", ".env"))
