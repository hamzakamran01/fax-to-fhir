"""Download byte ranges of public archives that an index pins by sha256.

The dataset uses real handwriting and photographs of real paper that others
published. Nothing of it is committed: an index says which bytes of which archive
to fetch, and a range that does not match its sha256 is refused.
"""

from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypedDict

ATTEMPTS = 6
LONGEST_WAIT = 60.0


class Pin(TypedDict):
    offset: int
    length: int
    sha256: str


class PinnedDownloadError(RuntimeError):
    """The server refused, or sent something other than the pinned bytes."""


def fetch_range(url: str, offset: int, length: int) -> bytes:
    """``length`` bytes at ``offset``. Waits and retries when the server is busy."""
    span = {"Range": f"bytes={offset}-{offset + length - 1}"}
    request = urllib.request.Request(url, headers=span)  # noqa: S310 - pinned https URL
    for attempt in range(ATTEMPTS):
        wait = min(5.0 * 2**attempt, LONGEST_WAIT)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
                body: bytes = response.read(length + 1)
                return body
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise PinnedDownloadError(f"{url}: HTTP {error.code}") from error
            asked = error.headers.get("Retry-After", "")
            wait = min(float(asked), LONGEST_WAIT) if asked.isdigit() else wait
        except OSError:
            pass  # a dropped connection: try again
        time.sleep(wait)
    raise PinnedDownloadError(f"{url}: no answer after {ATTEMPTS} attempts")


def ensure_pinned(url: str, pins: Mapping[Path, Pin], *, connections: int) -> int:
    """Download the files that are missing or damaged. Returns how many were fetched."""

    def present(path: Path) -> bool:
        return (
            path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == pins[path]["sha256"]
        )

    def fetch(path: Path) -> None:
        pin = pins[path]
        body = fetch_range(url, pin["offset"], pin["length"])
        if hashlib.sha256(body).hexdigest() != pin["sha256"]:
            raise PinnedDownloadError(f"{path.name}: the download does not match its sha256")
        path.write_bytes(body)

    missing = [path for path in pins if not present(path)]
    for folder in {path.parent for path in missing}:
        folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(connections) as pool:
        list(pool.map(fetch, missing))
    return len(missing)
