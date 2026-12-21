"""Provider interfaces (ports). Implementations (adapters) live in the apps.

Each interface is a :class:`typing.Protocol` so adapters need no inheritance and
tests can use small fakes. Everything here is a declaration only.

Design notes:

* :class:`LLMProvider` has no tool or function-calling surface on purpose. Fax
  content is untrusted input, and extraction runs with no tools attached, so a
  prompt injection inside a document has nothing to act on (docs/AI_DESIGN.md).
* :class:`FHIRAdapter` only accepts whole transaction bundles plus an
  idempotency key. There is no "create one resource" method, so partial writes
  cannot happen by construction (docs/adr/0007-idempotency.md).
* No method takes or returns loggable PHI wrappers; callers must never log the
  payloads that flow through these interfaces.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

# --------------------------------------------------------------------------- LLM


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """Token usage and cost of one model call, recorded per extraction run."""

    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int


@dataclass(frozen=True, slots=True)
class PageImage:
    """One rendered page sent to a vision model. ``png`` is the raw image bytes."""

    page: int
    png: bytes


@runtime_checkable
class LLMProvider(Protocol):
    """Vision-capable model behind one interface (OpenAI or Claude on Bedrock)."""

    name: str

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        """Return a schema-valid object and usage. Raises on invalid output after retries."""
        ...


# --------------------------------------------------------------------------- OCR


@dataclass(frozen=True, slots=True)
class OCRWord:
    text: str
    confidence: float
    bbox: tuple[float, float, float, float]
    """Normalized (x0, y0, x1, y1), origin top-left."""


@dataclass(frozen=True, slots=True)
class OCRPage:
    page: int
    words: Sequence[OCRWord]
    engine: str
    engine_version: str


@runtime_checkable
class OCRProvider(Protocol):
    """Text plus coordinates per page. Textract in the main path, local engine for dev."""

    name: str

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        """OCR a single page image. Results are cached by page hash by the caller."""
        ...


# --------------------------------------------------------------------------- FHIR


@dataclass(frozen=True, slots=True)
class FHIRWriteResult:
    """Outcome of one transaction bundle. ``resource_ids`` maps bundle fullUrl to Type/id."""

    idempotency_key: str
    resource_ids: Mapping[str, str]
    created: bool
    """False when every entry already existed (a safe replay)."""
    created_count: int = 0
    existing_count: int = 0


@runtime_checkable
class FHIRAdapter(Protocol):
    """FHIR R4 server adapter. Medplum is the primary target, HAPI FHIR the second."""

    name: str

    def search(self, resource_type: str, params: Mapping[str, str]) -> Sequence[dict[str, Any]]:
        """Search resources (used by patient matching). Read-only."""
        ...

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult:
        """Submit a FHIR transaction bundle. Must be safe to call again with the same key."""
        ...


# --------------------------------------------------------------------------- SMS


class SMSError(RuntimeError):
    """A send that did not succeed. ``outcome`` says whether a retry is safe."""

    def __init__(self, outcome: str, error_class: str) -> None:
        super().__init__(error_class)
        self.outcome = outcome
        """A :class:`faxfhir_core.confirmation.SendOutcome` value."""
        self.error_class = error_class
        """A short, non-PHI code for logs and the outbox row."""


@runtime_checkable
class SMSProvider(Protocol):
    """Outbound SMS (PRD F19). Twilio in the adapter; a simulated provider for demos."""

    name: str

    def send(self, *, to_e164: str, body: str, client_reference: str) -> str:
        """Send one message; return the provider's message id or raise :class:`SMSError`."""
        ...


# --------------------------------------------------------------------------- Storage


@runtime_checkable
class ObjectStore(Protocol):
    """S3-compatible object storage for originals, page images and OCR output."""

    def put(self, *, key: str, data: bytes, content_type: str) -> None:
        """Write an object. Keys are content-addressed where possible (sha256)."""
        ...

    def get(self, *, key: str) -> bytes:
        """Read an object."""
        ...

    def exists(self, *, key: str) -> bool:
        """Return True if the key exists."""
        ...

    def delete(self, *, key: str) -> None:
        """Remove an object. A key that does not exist is not an error."""
        ...
