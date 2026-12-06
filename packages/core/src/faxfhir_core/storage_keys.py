"""Content-addressed object keys (docs/adr/0007, layer 2).

Keys are derived from a SHA-256 of the content, so writing the same bytes twice
lands on the same key and a retried stage overwrites with identical data. A
two-level fan-out (``ab/cd/``) keeps listings small. Keys never contain sender
file names or any other value that could be PHI.
"""

from __future__ import annotations

import re

_SHA256 = re.compile(r"^[0-9a-f]{64}$")

ORIGINAL_EXTENSIONS: dict[str, str] = {
    "application/pdf": "pdf",
    "image/tiff": "tiff",
}


def _check(sha256: str) -> str:
    if not _SHA256.fullmatch(sha256):
        raise ValueError("expected a lowercase hex SHA-256 digest")
    return sha256


def _fanout(sha256: str) -> str:
    return f"{sha256[:2]}/{sha256[2:4]}/{sha256}"


def original_key(sha256: str, content_type: str) -> str:
    """Key of a received fax file."""
    ext = ORIGINAL_EXTENSIONS.get(content_type)
    if ext is None:
        raise ValueError(f"unsupported content type: {content_type}")
    return f"originals/{_fanout(_check(sha256))}.{ext}"


def page_image_key(page_sha256: str) -> str:
    """Key of one normalized page image (PNG)."""
    return f"pages/{_fanout(_check(page_sha256))}.png"


def thumbnail_key(page_sha256: str) -> str:
    """Key of a page thumbnail (PNG)."""
    return f"thumbs/{_fanout(_check(page_sha256))}.png"


def ocr_key(page_sha256: str, engine: str, engine_version: str) -> str:
    """Key of cached OCR output for a page. Cached per engine and version."""
    if not re.fullmatch(r"[a-z0-9_.-]+", engine) or not re.fullmatch(
        r"[A-Za-z0-9_.-]+", engine_version
    ):
        raise ValueError("engine and engine_version must be simple tokens")
    return f"ocr/{engine}/{engine_version}/{_fanout(_check(page_sha256))}.json"
