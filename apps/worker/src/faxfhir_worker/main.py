"""Worker process entrypoint: health server plus the job loop.

Without ``FAXFHIR_DATABASE_URL`` the worker only serves its health endpoint
(useful for container smoke tests). With it, the worker claims jobs for every
registered stage. Migrations are applied by the api, not the worker.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
from collections.abc import Sequence
from typing import Protocol

from faxfhir_platform.db.engine import make_engine, make_session_factory
from faxfhir_platform.fhir import build_fhir_adapter
from faxfhir_platform.llm import build_llm_provider, second_read_enabled
from faxfhir_platform.logs import configure_logging
from faxfhir_platform.ocr import build_ocr_provider
from faxfhir_platform.retention import RetentionSweep, policy_from_env
from faxfhir_platform.sms import build_sms_provider
from faxfhir_platform.storage import S3ObjectStore, S3Settings
from faxfhir_platform.telemetry import configure_tracing
from faxfhir_worker.confirmation_relay import ConfirmationRelay
from faxfhir_worker.health import start_health_server
from faxfhir_worker.outreach_relay import OutreachRelay
from faxfhir_worker.references import build_npi_registry, load_icd10_codes
from faxfhir_worker.relay import DEFAULT_PUBLIC_BASE_URL, RelayResult, WriteRelay
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

log = logging.getLogger("faxfhir.worker")

IDLE_POLL_SECONDS = 1.0
REAP_EVERY_SECONDS = 60.0


def run() -> None:
    configure_logging(
        service="worker",
        level=os.environ.get("FAXFHIR_LOG_LEVEL", "INFO"),
        env=os.environ.get("FAXFHIR_ENV", "local"),
    )
    tracing = configure_tracing("worker", os.environ)
    host = os.environ.get("FAXFHIR_WORKER_HEALTH_HOST", "0.0.0.0")  # noqa: S104
    port = int(os.environ.get("FAXFHIR_WORKER_HEALTH_PORT", "8001"))
    database_url = os.environ.get("FAXFHIR_DATABASE_URL", "")

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    server = start_health_server(host, port)
    log.info("worker started", extra={"health_port": port})
    if not database_url:
        log.warning("FAXFHIR_DATABASE_URL not set; job loop disabled")
        stop.wait()
    else:
        engine = make_engine(database_url)
        store = store_from_env()
        model_stages = bool(os.environ.get("FAXFHIR_LLM_PROVIDER"))
        if not model_stages:
            log.warning("FAXFHIR_LLM_PROVIDER not set; model stages disabled")
        fhir = build_fhir_adapter(os.environ)
        if fhir is None:
            log.warning("FAXFHIR_MEDPLUM_CLIENT_ID not set; match stage disabled")
        factory = make_session_factory(engine)
        worker_id = f"{socket.gethostname()}:{os.getpid()}"
        relay = (
            WriteRelay(
                session_factory=factory,
                fhir=fhir,
                store=store,
                worker_id=worker_id,
                public_base_url=os.environ.get("FAXFHIR_WEB_BASE_URL", DEFAULT_PUBLIC_BASE_URL),
            )
            if fhir is not None
            else None
        )
        if relay is None:
            log.warning("FHIR writes disabled: no Medplum client configured")
        relays: list[Relay] = []
        if relay is not None and fhir is not None:
            relays = [
                relay,
                OutreachRelay(
                    session_factory=factory,
                    fhir=fhir,
                    store=store,
                    worker_id=worker_id,
                    public_base_url=relay.public_base_url,
                ),
            ]
        sms = build_sms_provider(os.environ)
        if sms is None:
            log.warning("FAXFHIR_SMS_PROVIDER not set; patient confirmations stay queued")
        else:
            relays.append(ConfirmationRelay(session_factory=factory, sms=sms, worker_id=worker_id))
        ocr = build_ocr_provider(os.environ, store) if model_stages else None
        runner = Runner(
            session_factory=factory,
            handlers=build_handlers(
                store,
                ocr=ocr,
                llm=build_llm_provider(os.environ, ocr=ocr) if model_stages else None,
                icd10_codes=load_icd10_codes(os.environ),
                npi_registry=build_npi_registry(os.environ),
                fhir=fhir,
                second_read=second_read_enabled(os.environ),
            ),
            worker_id=worker_id,
        )
        policy = policy_from_env(os.environ)
        if policy is None:
            log.warning("FAXFHIR_RETENTION_DAYS not set; finished documents are kept forever")
        sweep = RetentionSweep(factory, store, policy) if policy is not None else None
        loop(runner, stop, relays, sweep)
        if fhir is not None:
            fhir.close()
        engine.dispose()
    server.shutdown()
    if tracing is not None:
        tracing.shutdown()  # flush spans still in the batch
    log.info("worker stopped")


def store_from_env() -> S3ObjectStore:
    """Object store from the same FAXFHIR_S3_* variables the api reads."""
    return S3ObjectStore(
        S3Settings(
            endpoint_url=os.environ.get("FAXFHIR_S3_ENDPOINT_URL") or None,
            bucket=os.environ.get("FAXFHIR_S3_BUCKET", "faxfhir-documents"),
            access_key=os.environ.get("FAXFHIR_S3_ACCESS_KEY") or None,
            secret_key=os.environ.get("FAXFHIR_S3_SECRET_KEY") or None,
            region=os.environ.get("FAXFHIR_S3_REGION", "us-east-1"),
        )
    )


class Relay(Protocol):
    def run_once(self) -> RelayResult: ...


def loop(
    runner: Runner,
    stop: threading.Event,
    relays: Sequence[Relay] = (),
    sweep: RetentionSweep | None = None,
) -> None:
    """Process writes and jobs until ``stop`` is set. Sleeps only when all are idle.

    Outbox writes (approvals, outreach requests, then patient SMS) go first each round, so
    pipeline work never starves them. The retention sweep only runs when nothing waits.
    """
    since_reap = REAP_EVERY_SECONDS
    while not stop.is_set():
        if since_reap >= REAP_EVERY_SECONDS:
            runner.reap()
            since_reap = 0.0
        wrote = False
        for relay in relays:
            try:
                if relay.run_once() not in (RelayResult.IDLE, RelayResult.PAUSED):
                    wrote = True
            except Exception as exc:
                log.warning("relay loop error", extra={"error_class": type(exc).__name__})
        try:
            result = runner.run_once()
        except Exception as exc:
            log.warning("job loop error", extra={"error_class": type(exc).__name__})
            result = RunResult.IDLE
        if result is RunResult.IDLE and not wrote:
            if sweep is not None:
                try:
                    sweep.run_if_due()
                except Exception as exc:
                    log.warning("retention error", extra={"error_class": type(exc).__name__})
            stop.wait(IDLE_POLL_SECONDS)
            since_reap += IDLE_POLL_SECONDS


if __name__ == "__main__":
    run()
