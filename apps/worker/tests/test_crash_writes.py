"""Crash tests for the FHIR write (PLAN.md 3.7): 50 forced worker kills mid-write, zero duplicates.

Every kill is a hard process kill (``TerminateProcess`` on Windows, ``SIGKILL``
elsewhere) of a real worker process running the outbox relay, at a moment chosen
through the chaos FHIR endpoint (``chaos_fhir.py``) or a database row lock:

* ``after_claim``: the claim is committed; the worker dies before anything is sent.
* ``in_flight``: the transaction reached the server but was not applied.
* ``lost_response``: the server committed the transaction; the reply never arrives.
* ``before_record``: the reply arrived; the worker dies before recording success.
* ``random``: a random moment in the write window, the phase recorded after the fact.
* Double crashes: the worker that takes over is killed as well.

After each crash a surviving relay takes the write over once the lease expires
(no time is faked) and finishes it. The ledger at the end must show zero
duplicate resources, zero non-conditional writes, every document WRITTEN once,
one ``fhir.written`` audit event per document and an intact audit chain.

The ``medplum`` case runs the same kills against a real Medplum when
``FAXFHIR_MEDPLUM_CLIENT_ID`` and ``_SECRET`` are set (``just crash-test-live``);
duplicates are then counted on the server, per approval tag and resource type.
"""

from __future__ import annotations

import datetime as dt
import os
import random
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.fhir_bundle import APPROVAL_TAG_SYSTEM
from faxfhir_core.retry import RetryPolicy
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, FhirWrite, InboundDocument
from faxfhir_platform.fhir import MedplumClient, MedplumSettings
from faxfhir_platform.flags import WRITES_PAUSED, set_flag
from faxfhir_platform.review import approve
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.relay import RelayResult, WriteRelay

from .chaos_fhir import ChaosFHIRServer, ConditionalBackend, Hold, UpstreamBackend
from .crash_worker import SameBytesStore
from .review_seed import result_json, seed, x

pytestmark = pytest.mark.integration

WORKER_SCRIPT = Path(__file__).with_name("crash_worker.py")
SURVIVOR_LEASE = dt.timedelta(milliseconds=500)
WAIT = 30.0
LIVE_WAIT = 300.0
"""A real Medplum rate-limits this run (every entry answers 429); the relay backs off."""
LIVE_POLICY = RetryPolicy(max_attempts=8, base_seconds=1.0, cap_seconds=20.0)

# Each run is one approval; each entry is the kill point of one successive worker.
RUNS: list[tuple[str, ...]] = (
    [("after_claim",)] * 8
    + [("in_flight",)] * 8
    + [("lost_response",)] * 8
    + [("before_record",)] * 8
    + [("random",)] * 10
    + [("lost_response", "in_flight")] * 2
    + [("after_claim", "before_record")] * 2
)
KILLS = sum(len(run) for run in RUNS)
PER_APPROVAL = ("Patient", "Coverage", "DocumentReference", "ServiceRequest", "Task", "Provenance")
SHARED = {"Device": 1, "Organization": 1, "Practitioner": 1}
"""Created once, then referenced: the pipeline Device, the payer, the referrer."""


# --------------------------------------------------------------------------- processes


class Victim:
    """A worker process that waits for ``go`` and is then killed at a chosen moment."""

    def __init__(self, env: dict[str, str], worker_id: str, log_dir: Path) -> None:
        self.worker_id = worker_id
        self._log: IO[bytes] = (log_dir / f"{worker_id}.log").open("wb")
        self.proc = subprocess.Popen(  # noqa: S603  (fixed argv: this interpreter, a test file)
            [sys.executable, str(WORKER_SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._log,
            env={**env, "FAXFHIR_CRASH_WORKER_ID": worker_id},
            text=True,
        )

    def go(self) -> None:
        assert self.proc.stdout is not None
        assert self.proc.stdin is not None
        line = self.proc.stdout.readline()
        assert line.strip() == "ready", f"{self.worker_id} did not start"
        self.proc.stdin.write("go\n")
        self.proc.stdin.flush()

    def kill(self) -> None:
        self.proc.kill()
        self.proc.wait(timeout=WAIT)
        for pipe in (self.proc.stdin, self.proc.stdout):
            if pipe is not None:
                pipe.close()
        self._log.close()


@dataclass
class Rig:
    chaos: ChaosFHIRServer
    backend: ConditionalBackend | UpstreamBackend
    session_factory: sessionmaker[Session]
    engine: Engine
    survivor: WriteRelay
    fhir: MedplumClient
    spawn: Callable[[], Victim]
    target: str
    finish_within: float


@pytest.fixture(params=["fake", "medplum"])
def rig(
    request: pytest.FixtureRequest,
    db_url: str,
    db_engine: Engine,
    session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> Iterator[Rig]:
    if request.param == "medplum":
        client_id = os.environ.get("FAXFHIR_MEDPLUM_CLIENT_ID", "")
        secret = os.environ.get("FAXFHIR_MEDPLUM_CLIENT_SECRET", "")
        if not client_id or not secret:
            pytest.skip("Medplum client credentials not set")
        backend: ConditionalBackend | UpstreamBackend = UpstreamBackend(
            os.environ.get("FAXFHIR_MEDPLUM_BASE_URL", "http://127.0.0.1:8103/")
        )
    else:
        client_id, secret = "chaos-client", "chaos-secret"
        backend = ConditionalBackend()
    with session_scope(session_factory) as session:
        set_flag(session, WRITES_PAUSED, False, actor="test")
    with ChaosFHIRServer(backend) as chaos:
        env = {
            **os.environ,
            "FAXFHIR_DATABASE_URL": db_url,
            "FAXFHIR_MEDPLUM_BASE_URL": chaos.url,
            "FAXFHIR_MEDPLUM_CLIENT_ID": client_id,
            "FAXFHIR_MEDPLUM_CLIENT_SECRET": secret,
            "FAXFHIR_MEDPLUM_TIMEOUT_SECONDS": "60",
            "FAXFHIR_CRASH_LEASE_MS": str(int(SURVIVOR_LEASE.total_seconds() * 1000)),
        }
        counter = iter(range(1, 1000))
        fhir = MedplumClient(MedplumSettings(chaos.url, client_id, secret, timeout_seconds=30))
        survivor = WriteRelay(
            session_factory=session_factory,
            fhir=fhir,
            store=SameBytesStore(),
            worker_id="survivor",
            lease=SURVIVOR_LEASE,
            **({"policy": LIVE_POLICY} if request.param == "medplum" else {}),
        )
        yield Rig(
            chaos=chaos,
            backend=backend,
            session_factory=session_factory,
            engine=db_engine,
            survivor=survivor,
            fhir=fhir,
            spawn=lambda: Victim(env, f"victim-{next(counter)}", tmp_path),
            target=request.param,
            finish_within=LIVE_WAIT if request.param == "medplum" else WAIT,
        )
        fhir.close()
    if isinstance(backend, UpstreamBackend):
        backend.close()


# --------------------------------------------------------------------------- helpers


def _approve_one(
    factory: sessionmaker[Session], run_tag: str, n: int
) -> tuple[uuid.UUID, uuid.UUID]:
    """A synthetic document, approved: its write waits in the outbox.

    The member id is unique per run, so a live server keeps no Coverage from earlier runs.
    """
    member_id = f"XQZ{run_tag}{n:04d}"
    result = result_json(
        coverage={"payer_name": x("Aetna", y=0.3), "member_id": x(member_id, y=0.34)}
    )
    key = uuid.uuid4()
    with session_scope(factory) as session:
        doc_id = seed(session, InMemoryObjectStore(), result=result)
        session.flush()
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        approve(
            session,
            doc_id,
            idempotency_key=key,
            approver_id="rev",
            expected_version=doc.state_version,
            patient_choices={},
            now=dt.datetime.now(dt.UTC),
        )
    return doc_id, key


def _write_row(factory: sessionmaker[Session], key: uuid.UUID) -> FhirWrite:
    with session_scope(factory) as session:
        row = session.get(FhirWrite, key)
        assert row is not None
        session.expunge(row)
        return row


def _wait(condition: Callable[[], bool], what: str, timeout: float = WAIT) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.005)


def _sending_by(rig: Rig, key: uuid.UUID, worker_id: str) -> bool:
    row = _write_row(rig.session_factory, key)
    return row.state == "sending" and row.locked_by == worker_id


def _kill(rig: Rig, victim: Victim, point: str, key: uuid.UUID, rng: random.Random) -> str:
    """Start ``victim``, kill it at ``point``; return the phase it died in."""
    if point == "after_claim":
        hold = rig.chaos.arm(Hold("token", "before"))
        victim.go()
        assert hold.arrived.wait(WAIT), "no token request"
        assert _sending_by(rig, key, victim.worker_id)
        victim.kill()
        rig.chaos.disarm()
        return point
    if point == "in_flight":
        hold = rig.chaos.arm(Hold("transaction", "before"))
        victim.go()
        assert hold.arrived.wait(WAIT), "no transaction"
        victim.kill()
        rig.chaos.disarm()
        assert not hold.applied.is_set()
        return point
    if point == "lost_response":
        hold = rig.chaos.arm(Hold("transaction", "after"))
        victim.go()
        assert hold.applied.wait(WAIT), "transaction not applied"
        victim.kill()
        rig.chaos.disarm()
        return point
    if point == "before_record":
        hold = rig.chaos.arm(Hold("transaction", "after"))
        victim.go()
        assert hold.applied.wait(WAIT), "transaction not applied"
        with rig.engine.connect() as conn:
            # Hold the outbox row so the worker blocks while recording success.
            conn.execute(
                text("SELECT 1 FROM fhir_writes WHERE idempotency_key = :k FOR UPDATE"),
                {"k": key},
            )
            hold.release(drop=False)

            def blocked() -> bool:
                waiting = conn.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                        " AND datname = current_database() AND pid <> pg_backend_pid()"
                    )
                ).scalar_one()
                return int(waiting) > 0

            _wait(blocked, "the worker to block on the outbox row")
            victim.kill()
            conn.rollback()
        return point
    if point == "random":
        hold = rig.chaos.arm(
            Hold("transaction", "after", delay_before=0.15, delay_after=0.5, block=False)
        )
        victim.go()
        _wait(lambda: _sending_by(rig, key, victim.worker_id), "the claim")
        time.sleep(rng.uniform(0.0, 0.35))
        victim.kill()
        phase = (
            "random:after_apply"
            if hold.applied.is_set()
            else "random:in_flight"
            if hold.arrived.is_set()
            else "random:before_send"
        )
        rig.chaos.disarm()
        return phase
    raise ValueError(point)


def _finish(rig: Rig, doc_id: uuid.UUID) -> int:
    """Run the surviving relay until the document is written; return its attempts."""
    deadline = time.monotonic() + rig.finish_within
    while True:
        outcome = rig.survivor.run_once()
        if outcome in (RelayResult.FAILED, RelayResult.PAUSED):
            with session_scope(rig.session_factory) as session:
                row = session.execute(
                    select(FhirWrite).where(FhirWrite.document_id == doc_id)
                ).scalar_one()
                raise AssertionError(f"{outcome}: {row.last_error} after {row.attempts} attempts")
        if outcome is RelayResult.WRITTEN:
            break
        assert time.monotonic() < deadline, "survivor did not take the write over"
        time.sleep(0.02)
    with session_scope(rig.session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "WRITTEN"
        row = session.execute(select(FhirWrite).where(FhirWrite.document_id == doc_id)).scalar_one()
        return row.attempts


# --------------------------------------------------------------------------- the test


def test_fifty_worker_kills_mid_write_leave_zero_duplicates(rig: Rig) -> None:
    rng = random.Random(3_7)
    run_tag = uuid.uuid4().hex[:8].upper()
    phases: Counter[str] = Counter()
    approvals: list[tuple[uuid.UUID, uuid.UUID]] = []
    victim = rig.spawn()
    started = time.monotonic()
    try:
        for n, points in enumerate(RUNS, start=1):
            doc_id, key = _approve_one(rig.session_factory, run_tag, n)
            approvals.append((doc_id, key))
            for point in points:
                current, victim = victim, rig.spawn()  # the next one imports meanwhile
                phases[_kill(rig, current, point, key, rng)] += 1
                row = _write_row(rig.session_factory, key)
                assert row.state in ("pending", "sending"), f"run {n}: killed after the write"
            attempts = _finish(rig, doc_id)
            assert attempts >= len(points) + 1
    finally:
        victim.kill()
    elapsed = time.monotonic() - started

    assert sum(phases.values()) == KILLS == 50
    _assert_ledger(rig, approvals)
    print(  # noqa: T201  (summary for the progress log; ids and counts only)
        f"\ncrash test: {KILLS} kills over {len(RUNS)} approvals in {elapsed:.0f} s, "
        f"target {rig.target}, phases {dict(sorted(phases.items()))}, "
        f"transactions sent {rig.backend.transactions}, applied {rig.backend.applied}, "
        f"throttled {getattr(rig.backend, 'throttled', 0)}"
    )


def _assert_ledger(rig: Rig, approvals: list[tuple[uuid.UUID, uuid.UUID]]) -> None:
    n = len(approvals)
    assert rig.backend.violations == []
    if isinstance(rig.backend, ConditionalBackend):
        assert set(rig.backend.creates.values()) == {1}
        for resource_type in PER_APPROVAL:
            assert rig.backend.count(resource_type) == n, resource_type
        for resource_type, expected in SHARED.items():
            assert rig.backend.count(resource_type) == expected, resource_type
        server_ids = set(rig.backend.ids.values())
    else:
        _assert_no_duplicates_on_medplum(rig.fhir, [key for _, key in approvals])
        server_ids = None
    # Every resend was a replay: more transactions applied than approvals.
    assert rig.backend.applied > n

    with session_scope(rig.session_factory) as session:
        rows = session.execute(select(FhirWrite)).scalars().all()
        assert len(rows) == n
        for row in rows:
            assert row.state == "written"
            assert row.last_error is None
            assert row.resource_ids
            if server_ids is not None:
                assert set(row.resource_ids.values()) <= server_ids
        states = session.execute(select(InboundDocument.state)).scalars().all()
        assert states == ["WRITTEN"] * n
        actions = Counter(
            session.execute(
                select(AuditEvent.action).where(
                    AuditEvent.action.in_(("fhir.written", "fhir.write_failed"))
                )
            ).scalars()
        )
        assert actions == {"fhir.written": n}
        assert session.execute(select(func.count()).select_from(AuditEvent)).scalar_one() > 0
        assert verify_chain(session).ok


def _assert_no_duplicates_on_medplum(fhir: MedplumClient, keys: list[uuid.UUID]) -> None:
    """Each approval's own resources exist exactly once on the real server."""
    for key in keys:
        tag = {"_tag": f"{APPROVAL_TAG_SYSTEM}|{key}", "_count": "100"}
        for resource_type in PER_APPROVAL:
            found: list[dict[str, Any]] = list(fhir.search(resource_type, tag))
            assert len(found) == 1, (resource_type, str(key), len(found))
