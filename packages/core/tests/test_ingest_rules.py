import pytest

from faxfhir_core.ingest import (
    SignatureError,
    WebhookAuthError,
    sign,
    sniff_content_type,
    verify,
)

BODY = b"%PDF-1.7 synthetic"
NOW = 1_800_000_000


def test_sniff_accepts_pdf_and_both_tiff_byte_orders() -> None:
    assert sniff_content_type(b"%PDF-1.4\n") == "application/pdf"
    assert sniff_content_type(b"II*\x00rest") == "image/tiff"
    assert sniff_content_type(b"MM\x00*rest") == "image/tiff"


@pytest.mark.parametrize("data", [b"", b"<html>", b"\x89PNG\r\n", b"PK\x03\x04", b" %PDF-"])
def test_sniff_rejects_everything_else(data: bytes) -> None:
    assert sniff_content_type(data) is None


def test_valid_signature_passes() -> None:
    header = sign("s3cret", NOW, BODY)
    assert header.startswith("v1=")
    verify(
        secrets=["s3cret"], timestamp_header=str(NOW), signature_header=header, body=BODY, now=NOW
    )


def test_rotation_accepts_any_configured_secret_and_multiple_offered() -> None:
    header = f"v1=deadbeef, {sign('new', NOW, BODY)}"
    verify(
        secrets=["old", "new"],
        timestamp_header=str(NOW),
        signature_header=header,
        body=BODY,
        now=NOW + 10,
    )


@pytest.mark.parametrize(
    ("secrets", "ts", "sig", "now", "reason"),
    [
        ([], str(NOW), "v1=x", NOW, SignatureError.NO_SECRET_CONFIGURED),
        ([""], str(NOW), "v1=x", NOW, SignatureError.NO_SECRET_CONFIGURED),
        (["k"], None, "v1=x", NOW, SignatureError.MISSING_HEADERS),
        (["k"], str(NOW), None, NOW, SignatureError.MISSING_HEADERS),
        (["k"], "soon", "v1=x", NOW, SignatureError.BAD_TIMESTAMP),
        (["k"], str(NOW - 301), sign("k", NOW - 301, BODY), NOW, SignatureError.EXPIRED),
        (["k"], str(NOW + 301), sign("k", NOW + 301, BODY), NOW, SignatureError.EXPIRED),
        (["k"], str(NOW), sign("other", NOW, BODY), NOW, SignatureError.BAD_SIGNATURE),
    ],
)
def test_rejections(
    secrets: list[str], ts: str | None, sig: str | None, now: int, reason: SignatureError
) -> None:
    with pytest.raises(WebhookAuthError) as info:
        verify(secrets=secrets, timestamp_header=ts, signature_header=sig, body=BODY, now=now)
    assert info.value.reason is reason


def test_tampered_body_or_timestamp_fails() -> None:
    header = sign("k", NOW, BODY)
    with pytest.raises(WebhookAuthError):
        verify(
            secrets=["k"],
            timestamp_header=str(NOW),
            signature_header=header,
            body=BODY + b"x",
            now=NOW,
        )
    with pytest.raises(WebhookAuthError):
        verify(
            secrets=["k"],
            timestamp_header=str(NOW + 1),
            signature_header=header,
            body=BODY,
            now=NOW,
        )
