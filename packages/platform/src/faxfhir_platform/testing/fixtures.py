"""Pytest fixtures for integration tests against a real Postgres 16.

Point ``FAXFHIR_TEST_DATABASE_URL`` at a server where the user may create
databases (the compose ``app-postgres`` superuser works). Tests marked
``integration`` are skipped when it is unset.

Isolation: the migrations run once into a template database; each test gets
its own database cloned from that template (``CREATE DATABASE ... TEMPLATE``),
which takes milliseconds and needs no cleanup inside the append-only audit table.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.ids import uuid7
from faxfhir_platform.db.engine import make_engine, make_session_factory, normalize_url
from faxfhir_platform.db.migrate import upgrade
from faxfhir_platform.telemetry import MaskingSpanExporter

ENV_VAR = "FAXFHIR_TEST_DATABASE_URL"
TEMPLATE_DB = "faxfhir_test_template"


def _admin_engine(base_url: str) -> Engine:
    return create_engine(normalize_url(base_url), isolation_level="AUTOCOMMIT")


def _url_for(base_url: str, database: str) -> str:
    return (
        make_url(normalize_url(base_url))
        .set(database=database)
        .render_as_string(hide_password=False)
    )


def _recreate(admin: Engine, name: str, template: str | None = None) -> None:
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        suffix = f' TEMPLATE "{template}"' if template else ""
        conn.execute(text(f'CREATE DATABASE "{name}"{suffix}'))


@pytest.fixture(scope="session")
def pg_base_url() -> str:
    url = os.environ.get(ENV_VAR, "")
    if not url:
        pytest.skip(f"{ENV_VAR} not set (start Postgres with `just up`)")
    return url


@pytest.fixture(scope="session")
def pg_template(pg_base_url: str) -> Iterator[str]:
    admin = _admin_engine(pg_base_url)
    try:
        _recreate(admin, TEMPLATE_DB)
        upgrade(_url_for(pg_base_url, TEMPLATE_DB))
        yield TEMPLATE_DB
    finally:
        admin.dispose()


@pytest.fixture
def db_url(pg_base_url: str, pg_template: str) -> Iterator[str]:
    """URL of a fresh, fully migrated database for one test."""
    name = f"faxfhir_test_{uuid7().hex[:16]}"
    admin = _admin_engine(pg_base_url)
    try:
        _recreate(admin, name, template=pg_template)
        yield _url_for(pg_base_url, name)
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


@pytest.fixture
def db_engine(db_url: str) -> Iterator[Engine]:
    engine = make_engine(db_url, pool_size=10)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return make_session_factory(db_engine)


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = session_factory()
    yield session
    session.rollback()
    session.close()


# --------------------------------------------------------------------------- tracing


@dataclass(frozen=True)
class SpanRecorder:
    """What left the process (``masked``) next to what the code produced (``raw``)."""

    masked: InMemorySpanExporter
    raw: InMemorySpanExporter

    def clear(self) -> None:
        self.masked.clear()
        self.raw.clear()


@pytest.fixture(scope="session")
def _span_recorder() -> SpanRecorder:
    """Install one global tracer provider for the session (OpenTelemetry allows one)."""
    masked, raw = InMemorySpanExporter(), InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(MaskingSpanExporter(masked)))
    provider.add_span_processor(SimpleSpanProcessor(raw))
    trace.set_tracer_provider(provider)
    return SpanRecorder(masked=masked, raw=raw)


@pytest.fixture
def spans(_span_recorder: SpanRecorder) -> Iterator[SpanRecorder]:
    _span_recorder.clear()
    yield _span_recorder
    _span_recorder.clear()
