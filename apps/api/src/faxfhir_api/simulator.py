"""Fax simulator: sends a local PDF or TIFF to the signed fax webhook, like a provider would.

    uv run faxfhir-fax-sim path/to/synthetic.pdf
    uv run faxfhir-fax-sim a.pdf b.tiff --url http://127.0.0.1:8000 --repeat 2

The HMAC secret comes from ``FAXFHIR_WEBHOOK_SECRETS`` (the first entry), the
same variable the api reads, so a local stack works without extra setup. Use
synthetic files only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from faxfhir_core.ingest import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign


def send(url: str, secret: str, body: bytes, *, timeout: float = 30.0) -> tuple[int, str]:
    stamp = int(time.time())
    request = urllib.request.Request(  # noqa: S310  (URL is operator-supplied, http or https)
        url.rstrip("/") + "/v1/webhooks/fax",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/octet-stream",
            TIMESTAMP_HEADER: str(stamp),
            SIGNATURE_HEADER: sign(secret, stamp, body),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return int(response.status), response.read().decode()
    except urllib.error.HTTPError as exc:
        with exc:
            return int(exc.code), exc.read().decode()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="faxfhir-fax-sim", description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--url", default=os.environ.get("FAXFHIR_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--repeat", type=int, default=1, help="send each file N times (dedupe)")
    args = parser.parse_args(argv)

    secrets = [s.strip() for s in os.environ.get("FAXFHIR_WEBHOOK_SECRETS", "").split(",")]
    secret = next((s for s in secrets if s), "")
    if not secret:
        sys.stderr.write("FAXFHIR_WEBHOOK_SECRETS is not set\n")
        return 2

    failures = 0
    for path in args.files:
        body = path.read_bytes()
        for _ in range(max(1, args.repeat)):
            status, text = send(args.url, secret, body)
            try:
                summary = json.loads(text)
            except json.JSONDecodeError:
                summary = {"raw": text[:200]}
            sys.stdout.write(f"{path.name}: {status} {json.dumps(summary)}\n")
            failures += status >= 400
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
