"""Wait until a URL answers 200, for services without a container healthcheck.

    python infra/scripts/wait_for.py <url> [timeout-seconds]

Exit 0 when the URL answers 200, 1 on timeout. Used by `just hapi-up` (the HAPI
FHIR image is distroless, so it has no shell for a healthcheck).
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request


def ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310  (local URL from the justfile)
            return bool(resp.status == 200)
    except (urllib.error.URLError, OSError):
        return False


def main(argv: list[str]) -> int:
    if not argv:
        sys.stderr.write("usage: wait_for.py <url> [timeout-seconds]\n")
        return 2
    url, timeout = argv[0], float(argv[1]) if len(argv) > 1 else 180.0
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready(url):
            sys.stdout.write(f"ready: {url}\n")
            return 0
        time.sleep(3)
    sys.stderr.write(f"timed out after {timeout:.0f} s: {url}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
