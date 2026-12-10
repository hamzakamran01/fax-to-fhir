"""FHIR R4 validity of what the pipeline would write (docs/EVAL_PLAN.md section 5).

For every document the reviewed-values step is simulated with a reviewer who
changes nothing: the model's values go straight into the production bundle
builder (:func:`faxfhir_core.fhir_bundle.build_bundle`). Each resource is then
parsed with the ``fhir.resources`` R4B models, which check cardinality, types,
value formats and required codes. This is a structure check: terminology and
profile rules are a FHIR server's job.

A referral that the approval rules would block (no patient name, for example)
builds no bundle. It is counted as blocked, not as invalid.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from fhir.resources.R4B import get_fhir_model_class
from pydantic import ValidationError

from faxfhir_core.fhir_bundle import ApprovalWrite, SegmentWrite, build_bundle
from faxfhir_core.review import PatientChoice, approval_problems, final_values
from faxfhir_evals.outcomes import DocumentOutcome

_NAMESPACE = uuid.UUID("0b1f6c0e-52f4-5a53-9c43-6f2f6a0f7a11")
_AT = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)


@dataclass(slots=True)
class ValidityCounts:
    bundles: int = 0
    valid: int = 0
    blocked_referrals: int = 0
    errors: Counter[str] = field(default_factory=Counter)

    def to_json(self) -> dict[str, Any]:
        return {
            "bundles": self.bundles,
            "valid": self.valid,
            "rate": round(self.valid / self.bundles, 4) if self.bundles else None,
            "blocked_referrals": self.blocked_referrals,
            "top_errors": self.errors.most_common(5),
        }


def outcome_bundle(outcome: DocumentOutcome) -> tuple[dict[str, Any] | None, int]:
    """The bundle an unedited approval would send, and how many referrals were blocked."""
    patient = PatientChoice()
    writes: list[SegmentWrite] = []
    blocked = 0
    for segment in outcome.segments:
        values = final_values(segment.result, {})
        if approval_problems(values, patient):
            blocked += 1
            continue
        writes.append(
            SegmentWrite(
                segment_no=segment.segment_no,
                values=values,
                patient=patient,
                new_patient_uuid=uuid.uuid5(
                    _NAMESPACE, f"{outcome.document_id}:{segment.segment_no}"
                ),
            )
        )
    if not writes:
        return None, blocked
    name = outcome.document_id.encode()
    approval = ApprovalWrite(
        idempotency_key=uuid.uuid5(_NAMESPACE, outcome.document_id),
        approver_practitioner_id="eval-reviewer",
        approved_at=_AT,
        received_at=_AT,
        document_sha256=hashlib.sha256(name).hexdigest(),
        content_type="application/pdf",
        size_bytes=len(name),
        original_url=f"https://example.org/documents/{outcome.document_id}/original",
        original_sha1_b64=base64.b64encode(
            hashlib.sha1(name, usedforsecurity=False).digest()
        ).decode(),
        pipeline_version="eval",
        segments=writes,
    )
    return build_bundle(approval), blocked


def resource_errors(resource: dict[str, Any]) -> list[str]:
    """``Type.path: error type`` per problem. Never includes the offending value."""
    kind = str(resource.get("resourceType"))
    try:
        get_fhir_model_class(kind).model_validate(resource)
    except ValidationError as exc:
        return [
            f"{kind}.{'.'.join(str(p) for p in e['loc'] if not isinstance(p, int))}: {e['type']}"
            for e in exc.errors()
        ]
    return []


def add_outcome(counts: ValidityCounts, outcome: DocumentOutcome) -> None:
    bundle, blocked = outcome_bundle(outcome)
    counts.blocked_referrals += blocked
    if bundle is None:
        return
    counts.bundles += 1
    problems = [p for entry in bundle["entry"] for p in resource_errors(entry["resource"])]
    if problems:
        counts.errors.update(problems)
    else:
        counts.valid += 1
