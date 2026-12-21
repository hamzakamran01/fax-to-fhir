"""API configuration, read from environment variables (see infra/.env.example)."""

from __future__ import annotations

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from faxfhir_core.ingest import MAX_UPLOAD_BYTES


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FAXFHIR_", extra="ignore", populate_by_name=True)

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
    webhook_failures_per_minute: int = 30
    """Rejected webhook calls one address may make before it gets 429. 0 = no limit."""
    max_upload_bytes: int = MAX_UPLOAD_BYTES

    auth_issuer: str = ""
    """Expected ``iss`` of staff tokens: Medplum's public base URL. Empty = staff routes closed."""
    auth_jwks_url: str = ""
    """Where the API fetches Medplum's signing keys (may be an internal URL)."""
    auth_client_ids: str = ""
    """Comma-separated Medplum ClientApplication ids whose staff tokens are accepted."""

    clinic_name: str = "FaxToFHIR Demo Clinic"
    """Sender on missing-information letters (F13). Defaults are synthetic."""
    clinic_phone: str = "(202) 555-0100"
    clinic_fax: str = "(202) 555-0101"

    sms_provider: str = ""
    """``simulated``, ``twilio`` or empty (F19). The worker sends; the API only shows it."""
    sms_webhook_url: str = ""
    """Public URL Twilio posts replies to, exactly as configured in Twilio (signatures cover it).
    Empty = the inbound SMS webhook is closed."""
    twilio_auth_token: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("TWILIO_AUTH_TOKEN", "FAXFHIR_TWILIO_AUTH_TOKEN"),
    )
    """Verifies inbound webhook signatures; the same variable the worker sends with."""

    def webhook_secret_list(self) -> list[str]:
        return _split(self.webhook_secrets.get_secret_value())

    def auth_client_id_set(self) -> frozenset[str]:
        return frozenset(_split(self.auth_client_ids))

    def jwks_url(self) -> str:
        return self.auth_jwks_url or f"{self.auth_issuer.rstrip('/')}/.well-known/jwks.json"


def _split(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]
