"""Pipeline metrics (PRD F12): per-stage latency, cost per referral, approval to write.

    GET /v1/metrics/pipeline?days=7    (metrics:view)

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
