"""Programmatic Alembic entry points and the ``faxfhir-db`` command.

There is no ``alembic.ini``: configuration is built in code so the api, the
worker, tests and the CLI all run migrations the same way.

    faxfhir-db upgrade            apply all migrations (FAXFHIR_DATABASE_URL)
    faxfhir-db current            print the current revision
    faxfhir-db verify-audit       recompute the audit hash chain, exit 1 on a break
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from faxfhir_platform.db.engine import normalize_url

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser interpolates %; escape it so passwords with % survive.
    config.set_main_option("sqlalchemy.url", normalize_url(url).replace("%", "%%"))
    return config


def upgrade(url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(url), revision)


def downgrade(url: str, revision: str) -> None:
    command.downgrade(alembic_config(url), revision)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    url = os.environ.get("FAXFHIR_DATABASE_URL", "")
    if not args or args[0] not in {"upgrade", "current", "verify-audit"}:
        sys.stderr.write("usage: faxfhir-db upgrade | current | verify-audit\n")
        return 2
    if not url:
        sys.stderr.write("FAXFHIR_DATABASE_URL is not set\n")
        return 2
    if args[0] == "upgrade":
        upgrade(url)
        return 0
    if args[0] == "current":
        command.current(alembic_config(url))
        return 0

    from faxfhir_platform.audit import verify_chain
    from faxfhir_platform.db.engine import make_engine, make_session_factory, session_scope

    engine = make_engine(url, pool_size=1)
    try:
        with session_scope(make_session_factory(engine)) as session:
            result = verify_chain(session)
    finally:
        engine.dispose()
    if result.ok:
        sys.stdout.write(f"audit chain intact: {result.checked} events\n")
        return 0
    assert result.broken_at is not None  # noqa: S101  (ok is False implies a break)
    sys.stdout.write(
        f"audit chain BROKEN at seq {result.broken_at.seq}: {result.broken_at.reason}\n"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
