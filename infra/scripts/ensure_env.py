"""Create infra/.env from infra/.env.example if it does not exist. Never overwrites."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "infra" / ".env.example"
TARGET = ROOT / "infra" / ".env"


def main() -> int:
    if TARGET.exists():
        sys.stdout.write("infra/.env exists, leaving it unchanged\n")
        return 0
    shutil.copyfile(EXAMPLE, TARGET)
    sys.stdout.write("created infra/.env from the example; change the local passwords\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
