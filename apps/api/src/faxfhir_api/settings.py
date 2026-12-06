"""API configuration, read from environment variables (see infra/env/api.env.example)."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FAXFHIR_", extra="ignore")

    env: str = "local"
    host: str = "0.0.0.0"  # noqa: S104  (bound inside the container; compose maps to 127.0.0.1)
    port: int = 8000
    log_level: str = "INFO"
    database_url: SecretStr = SecretStr("")
    """Postgres DSN. A secret because it embeds a password. Unused until Phase 1."""
