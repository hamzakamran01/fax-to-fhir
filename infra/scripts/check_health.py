"""Probe every local health endpoint from the host and print a table. Exit 1 if any fail."""

from __future__ import annotations

import sys
import urllib.error
import urllib.request

CHECKS: dict[str, str] = {
    "api": "http://127.0.0.1:8000/healthz",
    "worker": "http://127.0.0.1:8001/healthz",
    "web": "http://127.0.0.1:3100/api/health",
    "mcp": "http://127.0.0.1:8010/.well-known/oauth-protected-resource/mcp",
    "medplum-server": "http://127.0.0.1:8103/healthcheck",
    "medplum-app (admin UI)": "http://127.0.0.1:3000/",
    "s3 (SeaweedFS)": "http://127.0.0.1:8333/",
}


def probe(url: str) -> str:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310  (fixed local URLs)
            return f"OK {resp.status}"
    except urllib.error.HTTPError as exc:
        # The S3 root answers 403 without credentials, which still proves it is up.
        return f"OK {exc.code}" if exc.code in (401, 403) else f"FAIL {exc.code}"
    except OSError as exc:
        return f"FAIL {type(exc).__name__}"


def main() -> int:
    failed = False
    for name, url in CHECKS.items():
        result = probe(url)
        failed |= result.startswith("FAIL")
        sys.stdout.write(f"{name:<24} {result:<10} {url}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
