"""FastAPI application factory and entrypoint."""

from __future__ import annotations

import uvicorn
from fastapi import FastAPI

from faxfhir_api import __doc__ as api_doc
from faxfhir_api.settings import Settings
from faxfhir_core import __version__ as core_version
from faxfhir_core.schemas import SCHEMA_VERSION


def create_app() -> FastAPI:
    app = FastAPI(title="FaxToFHIR API", version="0.0.0", description=api_doc or "")

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        """Liveness: the process is up. Never touches dependencies."""
        return {"status": "ok"}

    @app.get("/readyz", tags=["ops"])
    def readyz() -> dict[str, str]:
        """Readiness. Phase 1 adds database and object storage checks here."""
        return {"status": "ok", "core_version": core_version, "schema_version": SCHEMA_VERSION}

    return app


app = create_app()


def run() -> None:
    settings = Settings()
    uvicorn.run(
        "faxfhir_api.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        access_log=False,  # access logs can contain PHI in query strings; we log our own events
    )


if __name__ == "__main__":
    run()
