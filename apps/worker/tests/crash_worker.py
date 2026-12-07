"""Victim worker for the crash tests: a real process running the outbox relay.

Started by ``test_crash_writes.py`` as ``python crash_worker.py``. It imports
everything, prints ``ready``, waits for ``go`` on stdin (so a kill never depends
on import time), then runs :meth:`WriteRelay.run_once` in a loop until the test
kills it. Configuration comes from the environment:

* ``FAXFHIR_DATABASE_URL``: the test database.
* ``FAXFHIR_MEDPLUM_BASE_URL``, ``FAXFHIR_MEDPLUM_CLIENT_ID``, ``FAXFHIR_MEDPLUM_CLIENT_SECRET``:
  the chaos endpoint (and, in live runs, the Medplum client behind it).
* ``FAXFHIR_CRASH_WORKER_ID``: the worker id written on the claim.
* ``FAXFHIR_CRASH_LEASE_MS``: the relay lease, short so a later victim can take over.

Every original fax in a crash run has the same synthetic bytes, so the store
needs no shared state with the test process.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import time
from collections.abc import Mapping

from faxfhir_platform.db.engine import make_engine, make_session_factory
from faxfhir_platform.fhir import build_fhir_adapter
from faxfhir_worker.relay import RelayResult, WriteRelay

ORIGINAL = b"%PDF-1.7\n% synthetic referral for the write flow\n"


class SameBytesStore:
    """Read-only store: every key holds the synthetic original."""

    def get(self, *, key: str) -> bytes:
        return ORIGINAL

    def put(self, *, key: str, data: bytes, content_type: str) -> None:
        raise NotImplementedError

    def exists(self, *, key: str) -> bool:
        return True


def main(env: Mapping[str, str]) -> None:
    fhir = build_fhir_adapter(env)
    if fhir is None:
        raise SystemExit("FAXFHIR_MEDPLUM_CLIENT_ID and _SECRET are required")
    engine = make_engine(env["FAXFHIR_DATABASE_URL"])
    relay = WriteRelay(
        session_factory=make_session_factory(engine),
        fhir=fhir,
        store=SameBytesStore(),
        worker_id=env["FAXFHIR_CRASH_WORKER_ID"],
        lease=dt.timedelta(milliseconds=int(env.get("FAXFHIR_CRASH_LEASE_MS", "500"))),
    )
    print("ready", flush=True)  # noqa: T201  (handshake with the test process)
    if sys.stdin.readline().strip() != "go":
        return
    while True:
        if relay.run_once() in (RelayResult.IDLE, RelayResult.PAUSED):
            time.sleep(0.02)


if __name__ == "__main__":
    main(os.environ)
