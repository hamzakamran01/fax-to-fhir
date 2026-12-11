"""Pipeline latency and cost per referral (PRD F12), from ``stage_runs`` and ``fhir_writes``.

Every stage attempt is recorded with its duration, model tokens, model cost and
OCR pages, including failed attempts, because a failed model call still costs
money. Aggregates are computed in Postgres (``percentile_cont``) and hold no PHI:
stage names, counts, milliseconds and dollars.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import Float, cast, func, select
from sqlalchemy.orm import Session

from faxfhir_platform.db.models import FhirWrite, StageRun
from faxfhir_platform.queue import ClaimedJob
from faxfhir_platform.telemetry import StageUsage


def record_stage_run(
    session: Session,
    job: ClaimedJob,
    *,
    outcome: str,
    started_at: dt.datetime,
    duration_ms: int,
    usage: StageUsage,
    error_class: str | None = None,
) -> None:
    session.add(
        StageRun(
            document_id=job.document_id,
            job_id=job.id,
            stage=job.stage,
            stage_version=job.stage_version,
            attempt=job.attempt,
            outcome=outcome,
            error_class=error_class[:64] if error_class else None,
            started_at=started_at,
            duration_ms=max(0, duration_ms),
            model_calls=usage.model_calls,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            model_cost_usd=usage.model_cost_usd,
            ocr_pages=usage.ocr_pages,
            ocr_cost_usd=usage.ocr_cost_usd,
        )
    )


@dataclass(frozen=True, slots=True)
class Percentiles:
    count: int
    p50_ms: int | None
    p95_ms: int | None


def _ms(value: Any) -> int | None:
    return None if value is None else round(float(value))


def _money(value: Any) -> str:
    return str((Decimal(value) if value is not None else Decimal(0)).quantize(Decimal("0.000001")))


def pipeline_metrics(session: Session, *, since: dt.datetime) -> dict[str, Any]:
    """Per-stage latency, cost per referral and approval-to-write latency since ``since``."""
    p50 = func.percentile_cont(0.5).within_group(StageRun.duration_ms)
    p95 = func.percentile_cont(0.95).within_group(StageRun.duration_ms)
    stages = [
        {
            "stage": row.stage,
            "runs": row.runs,
            "failed_runs": row.failed,
            "p50_ms": _ms(row.p50),
            "p95_ms": _ms(row.p95),
            "cost_usd": _money(row.cost),
        }
        for row in session.execute(
            select(
                StageRun.stage,
                func.count().label("runs"),
                func.count().filter(StageRun.outcome != "succeeded").label("failed"),
                p50.label("p50"),
                p95.label("p95"),
                func.sum(StageRun.model_cost_usd + StageRun.ocr_cost_usd).label("cost"),
            )
            .where(StageRun.started_at >= since)
            .group_by(StageRun.stage)
            .order_by(StageRun.stage)
        )
    ]

    per_document = (
        select(
            StageRun.document_id,
            func.sum(StageRun.model_cost_usd + StageRun.ocr_cost_usd).label("cost"),
            func.sum(StageRun.input_tokens + StageRun.output_tokens).label("tokens"),
            func.sum(StageRun.ocr_pages).label("ocr_pages"),
        )
        .where(StageRun.started_at >= since)
        .group_by(StageRun.document_id)
        .subquery()
    )
    cost = session.execute(
        select(
            func.count().label("referrals"),
            func.sum(per_document.c.cost).label("total"),
            func.avg(per_document.c.cost).label("mean"),
            func.percentile_cont(0.5).within_group(cast(per_document.c.cost, Float)).label("p50"),
            func.percentile_cont(0.95).within_group(cast(per_document.c.cost, Float)).label("p95"),
            func.coalesce(func.sum(per_document.c.tokens), 0).label("tokens"),
            func.coalesce(func.sum(per_document.c.ocr_pages), 0).label("ocr_pages"),
        )
    ).one()

    # Both ends from the database clock: ``created_at`` is stamped in the approval
    # transaction, ``written_at`` by the relay. ``approved_at`` comes from the API
    # host's clock, which can drift from the database by seconds.
    write_ms = func.extract("epoch", FhirWrite.written_at - FhirWrite.created_at) * 1000
    writes = session.execute(
        select(
            func.count().label("written"),
            func.percentile_cont(0.5).within_group(write_ms).label("p50"),
            func.percentile_cont(0.95).within_group(write_ms).label("p95"),
        ).where(FhirWrite.state == "written", FhirWrite.created_at >= since)
    ).one()

    return {
        "since": since.isoformat(),
        "stages": stages,
        "cost": {
            "documents": cost.referrals,
            "total_usd": _money(cost.total),
            "per_document_mean_usd": _money(cost.mean),
            "per_document_p50_usd": _money(cost.p50),
            "per_document_p95_usd": _money(cost.p95),
            "model_tokens": int(cost.tokens),
            "ocr_pages": int(cost.ocr_pages),
        },
        "writes": {
            "written": writes.written,
            "approval_to_written_p50_ms": _ms(writes.p50),
            "approval_to_written_p95_ms": _ms(writes.p95),
        },
    }
