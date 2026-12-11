import dataclasses
import uuid
from typing import Any

import pytest

from faxfhir_mcp.approval import Approval, ApprovalError, letter_digest, mint, verify

SECRET = b"s" * 32
APPROVAL = Approval(
    subject="Practitioner/p1",
    document_id=uuid.UUID("018f0000-0000-7000-8000-000000000001"),
    segment_no=1,
    items=("insurance", "clinical_notes"),
    letter_sha256=letter_digest("Synthetic letter"),
    request_id=uuid.UUID("018f0000-0000-7000-8000-000000000002"),
    expires_at=1_000,
)


def test_round_trip() -> None:
    assert verify(mint(APPROVAL, SECRET), SECRET, now=999) == APPROVAL


def test_expired() -> None:
    with pytest.raises(ApprovalError, match="approval_expired"):
        verify(mint(APPROVAL, SECRET), SECRET, now=1_001)


def test_other_secret_is_refused() -> None:
    with pytest.raises(ApprovalError, match="invalid_approval"):
        verify(mint(APPROVAL, SECRET), b"t" * 32, now=0)


@pytest.mark.parametrize("change", ["subject", "items", "letter_sha256", "request_id"])
def test_any_bound_field_changes_the_token(change: str) -> None:
    other: Any = {
        "subject": "Practitioner/p2",
        "items": ("insurance",),
        "letter_sha256": letter_digest("Another letter"),
        "request_id": uuid.uuid4(),
    }[change]
    assert mint(dataclasses.replace(APPROVAL, **{change: other}), SECRET) != mint(APPROVAL, SECRET)


def test_tampered_body_is_refused() -> None:
    token = mint(APPROVAL, SECRET)
    forged = mint(dataclasses.replace(APPROVAL, expires_at=9_999), SECRET).split(".")[0]
    with pytest.raises(ApprovalError, match="invalid_approval"):
        verify(f"{forged}.{token.split('.')[1]}", SECRET, now=0)


@pytest.mark.parametrize("token", ["", "abc", "abc.", ".abc", "!!.??", "a.b.c"])
def test_malformed(token: str) -> None:
    with pytest.raises(ApprovalError):
        verify(token, SECRET, now=0)


def test_short_secret_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="at least 32"):
        mint(APPROVAL, b"short")
