"""Delete caches and build output. Keeps .venv, node_modules, data and docker volumes."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".next", "htmlcov"}
SKIP = {".venv", "node_modules", ".git", "private"}


def main() -> int:
    removed = 0
    stack = [ROOT]
    while stack:
        current = stack.pop()
        for child in current.iterdir():
            if not child.is_dir() or child.name in SKIP:
                continue
            if child.name in DIR_NAMES:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
            else:
                stack.append(child)
    for f in (ROOT / ".coverage", ROOT / "coverage.xml"):
        f.unlink(missing_ok=True)
    sys.stdout.write(f"removed {removed} cache directories\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
