"""MCP server configuration, from ``FAXFHIR_MCP_*`` environment variables."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class McpSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FAXFHIR_MCP_", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8010
    env: str = "local"
    log_level: str = "INFO"

    api_url: str = "http://127.0.0.1:8000"
    """The FaxToFHIR API. Every tool call goes through it with the caller's own token."""
    fhir_url: str = "http://127.0.0.1:8103/fhir/R4"
    """Medplum's FHIR base, for patient search with the caller's own token."""
    issuer_url: str = "http://localhost:8103/"
    """The OAuth authorization server MCP clients sign in with (Medplum's public base URL)."""
    resource_url: str = "http://localhost:8010/mcp"
    """This server's public URL, advertised in its OAuth protected resource metadata."""
    web_url: str = "http://localhost:3100"
    """The review app, for links back to a document."""

    approval_secret: SecretStr = SecretStr("")
    """HMAC key for approval tokens, at least 32 bytes. Empty = write tools refuse."""
    approval_ttl_seconds: int = 600

    access_token: SecretStr = SecretStr("")
    """stdio only: a staff access token for local use. HTTP callers sign in with OAuth."""

    def approval_key(self) -> bytes | None:
        raw = self.approval_secret.get_secret_value().encode()
        return raw or None
