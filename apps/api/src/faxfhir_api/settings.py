"""API configuration, read from environment variables (see infra/.env.example)."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from faxfhir_core.ingest import MAX_UPLOAD_BYTES


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FAXFHIR_", extra="ignore")

    env: str = "local"
    host: str = "0.0.0.0"  # noqa: S104  (bound inside the container; compose maps to 127.0.0.1)
    port: int = 8000
    log_level: str = "INFO"

    database_url: SecretStr = SecretStr("")
    """Postgres DSN. A secret because it embeds a password."""
    migrate_on_start: bool = True
    """Apply Alembic migrations at startup (local and demo). Production runs them as a job."""

    s3_endpoint_url: str | None = None
    s3_bucket: str = "faxfhir-documents"
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    s3_region: str = "us-east-1"

    webhook_secrets: SecretStr = SecretStr("")
    """Comma-separated HMAC secrets for the fax webhook. Several allow rotation. Empty = closed."""
    webhook_tolerance_seconds: int = 300
    max_upload_bytes: int = MAX_UPLOAD_BYTES

    allow_unauthenticated_upload: bool = False
    """Enable POST /v1/documents without auth. Local development only, until RBAC (task 3.1)."""

    def webhook_secret_list(self) -> list[str]:
        raw = self.webhook_secrets.get_secret_value()
        return [part.strip() for part in raw.split(",") if part.strip()]
