"""Write infra/.env for the public demo VM (docs/DEPLOY.md). Standard library only.

    python3 infra/scripts/demo_env.py --domain demo.example.org --email ops@example.org

Starts from infra/.env.example, replaces every ``change-me`` placeholder with a
fresh random secret, sets ``FAXFHIR_ENV=demo`` and appends the demo settings
(domain, ACME email, VM user ids, Medplum admin password, demo staff password).
Refuses to overwrite an existing file. Prints only the demo staff password,
which visitors use to sign in to synthetic data; every other secret stays in
the file (mode 0600).
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "infra" / ".env.example"
TARGET = ROOT / "infra" / ".env"

_DOMAIN = re.compile(r"^(?=.{4,200}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PLACEHOLDER = re.compile(r"^([A-Z0-9_]+)=(change-me[^\s#]*)", re.MULTILINE)


def secret() -> str:
    return secrets.token_urlsafe(32)


def demo_password() -> str:
    """Readable shared demo password (it is shown to visitors of synthetic data)."""
    return "demo-" + secrets.token_hex(8)


def render(example: str, *, domain: str, email: str, uid: int, gid: int, demo_pw: str) -> str:
    body = _PLACEHOLDER.sub(lambda m: f"{m.group(1)}={secret()}", example)
    body = re.sub(r"^FAXFHIR_ENV=.*$", "FAXFHIR_ENV=demo", body, flags=re.MULTILINE)
    extra = {
        "DEMO_DOMAIN": domain,
        "DEMO_ACME_EMAIL": email,
        "DEMO_UID": str(uid),
        "DEMO_GID": str(gid),
        "MEDPLUM_ADMIN_PASSWORD": secret(),
        "FAXFHIR_DEMO_PASSWORD": demo_pw,
    }
    lines = "".join(f"{k}={v}\n" for k, v in extra.items())
    return body.rstrip("\n") + "\n\n# ---- written by infra/scripts/demo_env.py\n" + lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--domain", required=True, help="e.g. demo.example.org")
    parser.add_argument("--email", required=True, help="Let's Encrypt account email")
    parser.add_argument("--output", type=Path, default=TARGET)
    args = parser.parse_args(argv)

    domain = args.domain.strip().lower().rstrip(".")
    if not _DOMAIN.fullmatch(domain):
        sys.stderr.write("--domain must be a DNS name such as demo.example.org\n")
        return 2
    if not _EMAIL.fullmatch(args.email.strip()):
        sys.stderr.write("--email must be an email address\n")
        return 2
    if args.output.exists():
        sys.stderr.write(f"{args.output} exists; not overwriting\n")
        return 1

    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    uid = getuid() if getuid else 1000
    gid = getgid() if getgid else 1000
    demo_pw = demo_password()
    content = render(
        EXAMPLE.read_text(encoding="utf-8"),
        domain=domain,
        email=args.email.strip(),
        uid=uid,
        gid=gid,
        demo_pw=demo_pw,
    )
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    sys.stdout.write(
        f"wrote {args.output}\n"
        f"demo sign-in: demo.coordinator@example.com or demo.supervisor@example.com,"
        f" password {demo_pw}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
