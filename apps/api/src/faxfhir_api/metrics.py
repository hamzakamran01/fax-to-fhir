"""Pipeline (PRD F12) and operations (PRD F16) metrics.

    GET /v1/metrics/pipeline?days=7      per-stage latency, cost per referral,
                                         approval to write (metrics:view)
    GET /v1/metrics/operations?days=7    volume, turnaround, auto-draft and edit
                                         rates, urgent backlog (metrics:view)

Stage names, counts, milliseconds and dollars only; no document content.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import Principal, require
from faxfhir_core.rbac import Permission
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.metrics import pipeline_metrics
from faxfhir_platform.ops_metrics import operations_metrics

router = APIRouter(prefix="/v1/metrics", tags=["metrics"])

CanViewMetrics = Annotated[Principal, Depends(require(Permission.METRICS_VIEW))]


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise HTTPException(status_code=503, detail={"reason": "database_unavailable"})
    return factory


@router.get("/pipeline")
def get_pipeline_metrics(
    request: Request,
    principal: CanViewMetrics,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> dict[str, Any]:
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=days)
    with session_scope(_factory(request)) as session:
        return pipeline_metrics(session, since=since)


@router.get("/operations")
def get_operations_metrics(
    request: Request,
    principal: CanViewMetrics,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> dict[str, Any]:
    now = dt.datetime.now(dt.UTC)
    since = now - dt.timedelta(days=days)
    with session_scope(_factory(request)) as session:
        body = operations_metrics(session, since=since, now=now)
        body["cost"] = pipeline_metrics(session, since=since)["cost"]
        return body
