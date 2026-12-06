"""Ingest rules: accepted file types, size limit, webhook signatures (PRD F1).

Webhook signature scheme (provider-neutral; a real eFax provider gets a thin
adapter that maps its own scheme onto this one):

    X-FaxFHIR-Timestamp: <unix seconds>
    X-FaxFHIR-Signature: v1=<hex hmac_sha256(secret, f"{timestamp}.".encode() + body)>

* The timestamp is signed together with the body, so a captured request cannot
  be replayed outside the tolerance window (default 5 minutes).
* Several secrets may be valid at once (rotation): a signature matching any of
  them is accepted. Comparison is constant time.
* Duplicate deliveries inside the window are harmless: ingest dedupes by the
  file's SHA-256 (docs/adr/0007, layer 1).
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Sequence
from enum import StrEnum

PDF_MAGIC = b"%PDF-"
TIFF_MAGICS = (b"II*\x00", b"MM\x00*")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
"""25 MiB. A 30-page fax at 200 dpi is a few MiB; anything larger is suspect."""
MAX_PAGES = 30
"""Checked by the prepare stage, which parses the file; ingest never parses untrusted input."""

SIGNATURE_HEADER = "X-FaxFHIR-Signature"
TIMESTAMP_HEADER = "X-FaxFHIR-Timestamp"
SIGNATURE_VERSION = "v1"
DEFAULT_TOLERANCE_SECONDS = 300


def sniff_content_type(data: bytes) -> str | None:
    """Return the media type from magic bytes, or None if the file is not accepted.

    The sender's declared content type and file name are never trusted.
    """
    if data.startswith(PDF_MAGIC):
        return "application/pdf"
    if data.startswith(TIFF_MAGICS):
        return "image/tiff"
    return None


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SignatureError(StrEnum):
    """Why a webhook was rejected. Safe to log and to return to the caller."""

    MISSING_HEADERS = "missing_headers"
    BAD_TIMESTAMP = "bad_timestamp"
    EXPIRED = "expired"
    BAD_SIGNATURE = "bad_signature"
    NO_SECRET_CONFIGURED = "no_secret_configured"  # noqa: S105  (reason code, not a secret)


class WebhookAuthError(Exception):
    def __init__(self, reason: SignatureError) -> None:
        super().__init__(reason.value)
        self.reason = reason


def sign(secret: str, timestamp: int, body: bytes) -> str:
    """Signature header value for ``body`` sent at ``timestamp``."""
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"{SIGNATURE_VERSION}={mac.hexdigest()}"


def verify(
    *,
    secrets: Sequence[str],
    timestamp_header: str | None,
    signature_header: str | None,
    body: bytes,
    now: float,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> None:
    """Raise :class:`WebhookAuthError` unless the request is authentic and fresh."""
    usable = [s for s in secrets if s]
    if not usable:
        raise WebhookAuthError(SignatureError.NO_SECRET_CONFIGURED)
    if not timestamp_header or not signature_header:
        raise WebhookAuthError(SignatureError.MISSING_HEADERS)
    try:
        timestamp = int(timestamp_header)
    except ValueError:
        raise WebhookAuthError(SignatureError.BAD_TIMESTAMP) from None
    if abs(now - timestamp) > tolerance_seconds:
        raise WebhookAuthError(SignatureError.EXPIRED)

    # A header may carry several comma-separated signatures (sender-side rotation).
    offered = [part.strip() for part in signature_header.split(",") if part.strip()]
    for secret in usable:
        expected = sign(secret, timestamp, body)
        if any(hmac.compare_digest(expected, candidate) for candidate in offered):
            return
    raise WebhookAuthError(SignatureError.BAD_SIGNATURE)
