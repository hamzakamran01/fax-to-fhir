"""FastAPI application factory and entrypoint.

Routes (Phase 1):

    GET  /healthz                 liveness, touches nothing
    GET  /readyz                  database and object storage reachable
    POST /v1/webhooks/fax         signed (HMAC) fax delivery, raw PDF or TIFF body
    POST /v1/webhooks/email       signed (HMAC) raw RFC 822 message; PDF/TIFF attachments
    POST /v1/documents            direct upload by staff (permission document:upload)
    GET  /v1/me                   the signed-in staff member, role and permissions
    GET  /v1/queue, POST /v1/documents/{id}/claim|assign   review queue (faxfhir_api.review)

Staff routes take a Medplum access token (``Authorization: Bearer``); see
``faxfhir_api.auth``. They answer 503 when auth is not configured.

Ingest responses: 202 for a new document, 200 when the file was already
received (same SHA-256). Error bodies carry a reason code, never input values.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.telemetry import TelemetryConfig
from opentelemetry.sdk.trace import TracerProvider
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api import __doc__ as api_doc
from faxfhir_api.auth import JWKSKeySource, Principal, TokenVerifier, require
from faxfhir_api.confirmations import router as confirmations_router
from faxfhir_api.ingest import (
    IngestRejectedError,
    IngestResult,
    RejectReason,
    extract_email_attachments,
    ingest_bytes,
)
from faxfhir_api.metrics import router as metrics_router
from faxfhir_api.outreach import router as outreach_router
from faxfhir_api.prior_auth import router as prior_auth_router
from faxfhir_api.ratelimit import FailureLimiter, count_failure, refuse_repeat_failures
from faxfhir_api.review import router as review_router
from faxfhir_api.settings import Settings
from faxfhir_core import __version__ as core_version
from faxfhir_core.ingest import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    WebhookAuthError,
    verify,
)
from faxfhir_core.providers import ObjectStore
from faxfhir_core.rbac import Permission, permissions_for
from faxfhir_core.schemas import SCHEMA_VERSION
from faxfhir_platform.db.engine import make_engine, make_session_factory
from faxfhir_platform.db.migrate import upgrade
from faxfhir_platform.logs import configure_logging
from faxfhir_platform.storage import S3ObjectStore, S3Settings
from faxfhir_platform.telemetry import configure_tracing

log = logging.getLogger("faxfhir.api")

AnyStaff = Annotated[Principal, Depends(require(None))]
CanUpload = Annotated[Principal, Depends(require(Permission.DOCUMENT_UPLOAD))]

_REJECT_STATUS = {
    RejectReason.EMPTY: 400,
    RejectReason.TOO_LARGE: 413,
    RejectReason.UNSUPPORTED_TYPE: 415,
    RejectReason.NO_ATTACHMENTS: 422,
}


def _default_store(settings: Settings) -> ObjectStore:
    return S3ObjectStore(
        S3Settings(
            endpoint_url=settings.s3_endpoint_url,
            bucket=settings.s3_bucket,
            access_key=settings.s3_access_key.get_secret_value() or None,
            secret_key=settings.s3_secret_key.get_secret_value() or None,
            region=settings.s3_region,
        )
    )


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    store: ObjectStore | None = None,
    token_verifier: TokenVerifier | None = None,
    tracer_provider: TracerProvider | None = None,
) -> FastAPI:
    """Build the app. Tests inject ``session_factory``, ``store``, ``token_verifier``
    and ``tracer_provider``.

    FastAPI's own telemetry gives one server span per request through the global
    (or injected) provider, whose exporter masks PHI (``faxfhir_platform.telemetry``).
    Its OpenTelemetry logs are off: they carry exception messages and stack traces.
    """
    cfg = settings or Settings()
    database_url = cfg.database_url.get_secret_value()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = None
        if app.state.session_factory is None and database_url:
            if cfg.migrate_on_start:
                await run_in_threadpool(upgrade, database_url)
            engine = make_engine(database_url)
            app.state.session_factory = make_session_factory(engine)
        if app.state.store is None and database_url:
            app.state.store = _default_store(cfg)
        yield
        if engine is not None:
            engine.dispose()

    telemetry: TelemetryConfig = {"tracing": True, "metrics": False, "logs": False}
    if tracer_provider is not None:
        telemetry["tracer_provider"] = tracer_provider
    app = FastAPI(
        title="FaxToFHIR API",
        version="0.0.0",
        description=api_doc or "",
        lifespan=lifespan,
        telemetry=telemetry,
    )
    app.state.settings = cfg
    app.state.webhook_failures = FailureLimiter(cfg.webhook_failures_per_minute)
    app.state.session_factory = session_factory
    app.state.store = store
    app.state.token_verifier = token_verifier or _default_verifier(cfg)
    app.include_router(review_router)
    app.include_router(metrics_router)
    app.include_router(outreach_router)
    app.include_router(prior_auth_router)
    app.include_router(confirmations_router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        """Liveness: the process is up. Never touches dependencies."""
        return {"status": "ok"}

    @app.get("/readyz", tags=["ops"])
    def readyz(request: Request) -> JSONResponse:
        """Readiness: the database answers and the bucket is reachable (when configured)."""
        checks: dict[str, str] = {}
        factory = request.app.state.session_factory
        if factory is not None:
            try:
                with factory() as session:
                    session.execute(text("SELECT 1"))
                checks["database"] = "ok"
            except Exception as exc:  # any failure means not ready
                checks["database"] = type(exc).__name__
        current_store = request.app.state.store
        if current_store is not None:
            ping = getattr(current_store, "ping", None)
            checks["storage"] = "ok" if ping is None or ping() else "unreachable"
        ready = all(v == "ok" for v in checks.values())
        body: dict[str, Any] = {
            "status": "ok" if ready else "degraded",
            "core_version": core_version,
            "schema_version": SCHEMA_VERSION,
            "checks": checks,
        }
        return JSONResponse(body, status_code=200 if ready else 503)

    limited = [Depends(refuse_repeat_failures)]

    @app.post("/v1/webhooks/fax", tags=["ingest"], dependencies=limited)
    async def fax_webhook(request: Request) -> JSONResponse:
        body = await _read_limited(request, cfg.max_upload_bytes)
        _verify_signature(request, body, cfg)
        result = await _ingest(request, body, source="webhook", actor="system:fax-webhook")
        return _ingest_response(result)

    @app.post("/v1/webhooks/email", tags=["ingest"], dependencies=limited)
    async def email_webhook(request: Request) -> JSONResponse:
        # A MIME message is larger than its attachments (base64): allow 4/3 plus headers.
        body = await _read_limited(request, cfg.max_upload_bytes * 4 // 3 + 64 * 1024)
        _verify_signature(request, body, cfg)
        attachments = extract_email_attachments(body)
        if not attachments:
            _reject(RejectReason.NO_ATTACHMENTS)
        results = [
            await _ingest(request, data, source="email", actor="system:email-webhook")
            for data in attachments
        ]
        new = any(not r.duplicate for r in results)
        return JSONResponse(
            {"documents": [_result_body(r) for r in results]}, status_code=202 if new else 200
        )

    @app.post("/v1/documents", tags=["ingest"])
    async def upload(request: Request, principal: CanUpload) -> JSONResponse:
        body = await _read_limited(request, cfg.max_upload_bytes)
        result = await _ingest(request, body, source="upload", actor=principal.actor)
        return _ingest_response(result)

    @app.get("/v1/me", tags=["staff"])
    def me(principal: AnyStaff) -> dict[str, Any]:
        return _me_body(principal)

    return app


def _default_verifier(cfg: Settings) -> TokenVerifier | None:
    clients = cfg.auth_client_id_set()
    if not cfg.auth_issuer or not clients:
        return None
    return TokenVerifier(JWKSKeySource(cfg.jwks_url()), issuer=cfg.auth_issuer, client_ids=clients)


def _me_body(principal: Principal) -> dict[str, Any]:
    return {
        "practitioner": principal.actor,
        "role": principal.role.value,
        "permissions": sorted(p.value for p in permissions_for(principal.role)),
    }


async def _read_limited(request: Request, limit: int) -> bytes:
    """Read the body, failing fast with 413 once it exceeds ``limit`` bytes."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        _reject(RejectReason.TOO_LARGE)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            _reject(RejectReason.TOO_LARGE)
        chunks.append(chunk)
    return b"".join(chunks)


def _verify_signature(request: Request, body: bytes, cfg: Settings) -> None:
    try:
        verify(
            secrets=cfg.webhook_secret_list(),
            timestamp_header=request.headers.get(TIMESTAMP_HEADER),
            signature_header=request.headers.get(SIGNATURE_HEADER),
            body=body,
            now=time.time(),
            tolerance_seconds=cfg.webhook_tolerance_seconds,
        )
    except WebhookAuthError as exc:
        count_failure(request)
        log.warning("webhook rejected", extra={"reason_code": exc.reason.value})
        raise HTTPException(status_code=401, detail={"reason": exc.reason.value}) from None


async def _ingest(request: Request, data: bytes, *, source: str, actor: str) -> IngestResult:
    factory = request.app.state.session_factory
    store = request.app.state.store
    if factory is None or store is None:
        raise HTTPException(status_code=503, detail={"reason": "storage_not_configured"})
    cfg: Settings = request.app.state.settings
    try:
        result: IngestResult = await run_in_threadpool(
            lambda: ingest_bytes(
                session_factory=factory,
                store=store,
                data=data,
                source=source,
                actor=actor,
                max_bytes=cfg.max_upload_bytes,
            )
        )
    except IngestRejectedError as exc:
        _reject(exc.reason)
    log.info(
        "document ingested",
        extra={
            "document_id": str(result.document_id),
            "duplicate": result.duplicate,
            "source": source,
            "size_bytes": len(data),
        },
    )
    return result


def _reject(reason: RejectReason) -> Any:
    log.info("ingest rejected", extra={"reason_code": reason.value})
    raise HTTPException(status_code=_REJECT_STATUS[reason], detail={"reason": reason.value})


def _result_body(result: IngestResult) -> dict[str, Any]:
    return {
        "document_id": str(result.document_id),
        "duplicate": result.duplicate,
        "sha256": result.sha256,
    }


def _ingest_response(result: IngestResult) -> JSONResponse:
    return JSONResponse(_result_body(result), status_code=200 if result.duplicate else 202)


def run() -> None:
    settings = Settings()
    configure_logging(service="api", level=settings.log_level, env=settings.env)
    configure_tracing("api", os.environ)
    uvicorn.run(
        "faxfhir_api.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        log_config=None,  # keep our redacting handler
        access_log=False,  # access logs can contain PHI in query strings; we log our own events
    )


if __name__ == "__main__":
    run()
