"""Engine and session helpers.

Sessions are explicit: callers open one with :func:`session_scope` and every
change commits or rolls back as one unit. No module-level engine exists, so
tests and apps choose their own database URL.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def normalize_url(url: str) -> str:
    """Use the psycopg 3 driver for plain ``postgresql://`` URLs (the compose DSN form)."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def make_engine(url: str, *, pool_size: int = 5) -> Engine:
    """Create an engine. ``pool_pre_ping`` drops dead connections after a database restart."""
    if not url:
        raise ValueError("database URL is empty (set FAXFHIR_DATABASE_URL)")
    return create_engine(
        normalize_url(url),
        pool_size=pool_size,
        pool_pre_ping=True,
        # Never echo SQL: bound parameters can carry PHI.
        echo=False,
        hide_parameters=True,
    )


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """One unit of work: commit on success, roll back on any exception."""
    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
