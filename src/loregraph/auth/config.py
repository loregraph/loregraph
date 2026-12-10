"""Separate settings for the trusted host and database-free clients."""

import os
import re
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings

from loregraph.config import ENV_CONFIG
from loregraph.projects import PROJECT_NAME


class RemoteSettings(BaseSettings):
    model_config = ENV_CONFIG

    shared_url: AnyHttpUrl | None = None
    personal_token: SecretStr | None = None

    @model_validator(mode="after")
    def validate_shared_client(self) -> Self:
        if self.shared_url is None and self.personal_token is None:
            return self
        if self.shared_url is None or not (
            self.personal_token and self.personal_token.get_secret_value().strip()
        ):
            raise ValueError(
                "Set both LOREGRAPH_SHARED_URL and LOREGRAPH_PERSONAL_TOKEN."
            )
        service_url(self.shared_url, allow_project=True)
        return self

    @classmethod
    def load(cls, env_file: Path | None = None) -> Self:
        return cls(_env_file=env_file or os.environ.get("LOREGRAPH_ENV_FILE", ".env"))


def service_url(url: AnyHttpUrl, *, allow_project: bool = False) -> str:
    parsed = urlsplit(str(url))
    path = parsed.path.removesuffix("/")
    if parsed.query or parsed.fragment or parsed.username is not None:
        raise ValueError("Use a LoreGraph URL without credentials, query, or fragment.")
    if path and not (allow_project and re.fullmatch(f"/projects/{PROJECT_NAME}", path)):
        if allow_project:
            raise ValueError("Use the service origin or its /projects/<name> URL.")
        raise ValueError("Use the public service origin without a path.")
    if parsed.scheme != "https" and parsed.hostname not in (
        "localhost",
        "127.0.0.1",
        "::1",
    ):
        raise ValueError("The shared service requires HTTPS outside loopback.")
    return f"{parsed.scheme}://{parsed.netloc}{path}"


class AuthSettings(BaseSettings):
    model_config = ENV_CONFIG

    public_url: AnyHttpUrl
    oidc_issuer: str = Field(min_length=1)
    oidc_client_id: str = Field(min_length=1)
    oidc_client_secret: SecretStr = Field(min_length=1)
    session_key: SecretStr = Field(min_length=32)
    oidc_hosted_domain: str | None = None

    @field_validator("oidc_issuer")
    @classmethod
    def validate_issuer(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Configure an HTTPS OIDC issuer URL.")
        return value

    @model_validator(mode="after")
    def validate_public_url(self) -> Self:
        service_url(self.public_url)
        return self

    @property
    def public_origin(self) -> str:
        return service_url(self.public_url)

    @classmethod
    def load(cls) -> Self:
        return cls(_env_file=os.environ.get("LOREGRAPH_ENV_FILE", ".env"))
