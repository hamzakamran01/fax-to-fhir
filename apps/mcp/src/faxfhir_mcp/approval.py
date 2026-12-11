"""Approval tokens for MCP write tools (F14). Pure functions, no I/O.

A write tool runs in two calls. The first returns a draft and an approval token;
the second must present that token. The token is an HMAC over everything the
human was shown and the identity they were shown it as:

    v1 . subject . document . segment . items . sha256(letter) . request id . expiry

So a token cannot be replayed by another user, cannot carry a different letter or
item list than the one previewed, and dies after a few minutes. The request id
it binds is the write's idempotency key, so presenting the same token twice
records one request.

The token proves *what* was approved, not *that a person approved it*: the MCP
server also asks the person to confirm (elicitation) when the client supports
it, and the API still checks the caller's role on the write.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass

VERSION = "v1"
MIN_SECRET_BYTES = 32


class ApprovalError(ValueError):
    """A malformed, forged, expired or mismatched token. ``code`` is safe to show."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Approval:
    subject: str
    document_id: uuid.UUID
    segment_no: int
    items: tuple[str, ...]
    letter_sha256: str
    request_id: uuid.UUID
    expires_at: int
    """Unix seconds."""


def letter_digest(letter: str) -> str:
    return hashlib.sha256(letter.encode()).hexdigest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _check_secret(secret: bytes) -> None:
    if len(secret) < MIN_SECRET_BYTES:
        raise ValueError(f"approval secret must be at least {MIN_SECRET_BYTES} bytes")


def mint(approval: Approval, secret: bytes) -> str:
    _check_secret(secret)
    body = json.dumps(
        [
            VERSION,
            approval.subject,
            str(approval.document_id),
            approval.segment_no,
            list(approval.items),
            approval.letter_sha256,
            str(approval.request_id),
            approval.expires_at,
        ],
        separators=(",", ":"),
    ).encode()
    signature = hmac.new(secret, body, hashlib.sha256).digest()
    return f"{_b64(body)}.{_b64(signature)}"


def verify(token: str, secret: bytes, *, now: int) -> Approval:
    """Return the approval if ``token`` is authentic and unexpired; raise :class:`ApprovalError`."""
    _check_secret(secret)
    body_part, dot, signature_part = token.strip().partition(".")
    if not dot or not body_part or not signature_part:
        raise ApprovalError("malformed_approval")
    try:
        body = _unb64(body_part)
        signature = _unb64(signature_part)
    except ValueError:
        raise ApprovalError("malformed_approval") from None
    expected = hmac.new(secret, body, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise ApprovalError("invalid_approval")
    try:
        version, subject, document, segment, items, digest, request, expires = json.loads(body)
        approval = Approval(
            subject=str(subject),
            document_id=uuid.UUID(document),
            segment_no=int(segment),
            items=tuple(str(i) for i in items),
            letter_sha256=str(digest),
            request_id=uuid.UUID(request),
            expires_at=int(expires),
        )
    except (ValueError, TypeError):
        raise ApprovalError("malformed_approval") from None
    if version != VERSION:
        raise ApprovalError("malformed_approval")
    if approval.expires_at < now:
        raise ApprovalError("approval_expired")
    return approval
