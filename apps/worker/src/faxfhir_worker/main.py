"""Worker process entrypoint. Phase 0: health server plus an idle loop."""

from __future__ import annotations

import logging
import os
import signal
import threading

from faxfhir_worker.health import start_health_server

log = logging.getLogger("faxfhir.worker")


def run() -> None:
    logging.basicConfig(level=os.environ.get("FAXFHIR_LOG_LEVEL", "INFO"))
    host = os.environ.get("FAXFHIR_WORKER_HEALTH_HOST", "0.0.0.0")  # noqa: S104
    port = int(os.environ.get("FAXFHIR_WORKER_HEALTH_PORT", "8001"))

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    server = start_health_server(host, port)
    log.info("worker started", extra={"health_port": port})
    while not stop.wait(timeout=5.0):
        pass  # Phase 1+: claim jobs with SELECT ... FOR UPDATE SKIP LOCKED
    server.shutdown()
    log.info("worker stopped")


if __name__ == "__main__":
    run()
