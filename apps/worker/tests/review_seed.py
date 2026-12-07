"""Seeding for review and write tests: one synthetic document ready for review."""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from typing import Any

from sqlalchemy.orm import Session

from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.schemas.extraction import BoundingBox, Evidence, Extracted
from faxfhir_platform.db.models import Extraction, InboundDocument, Page, PatientMatch
from faxfhir_platform.storage import InMemoryObjectStore

ORIGINAL = b"%PDF-1.7\n% synthetic referral for the write flow\n"
PNG = b"\x89PNG\r\n\x1a\nsynthetic"


def ev(text: str, page: int = 1, y: float = 0.1) -> Evidence:
    return Evidence(page=page, bbox=BoundingBox(x0=0.1, y0=y, x1=0.4, y1=y + 0.03), raw_text=text)


def x(value: Any, text: str | None = None, y: float = 0.1) -> Extracted[Any]:
    return Extracted(value=value, confidence=0.93, evidence=ev(text or str(value), y=y))


def result_json(**overrides: Any) -> dict[str, Any]:
    result = ExtractionResult.model_validate(
        {
            "patient": {
                "given_name": x("Aurelia", y=0.10),
                "family_name": x("Quillfeather", y=0.14),
                "birth_date": x(dt.date(1961, 4, 2), "04/02/1961", y=0.18),
                "sex": x("female", "F", y=0.22),
            },
            "coverage": {"payer_name": x("Aetna", y=0.3), "member_id": x("XQZ123456789", y=0.34)},
            "referrer": {"name": x("Dr. Synthetic Example", y=0.4), "npi": x("1234567893", y=0.44)},
            "referral": {
                "specialty": x("Cardiology", y=0.5),
                "reason_text": x("Palpitations", y=0.54),
                "reason_icd10": (x("R00.2", y=0.58),),
                "priority": x("urgent", "URGENT", y=0.62),
            },
            **overrides,
        }
    )
    return result.model_dump(mode="json")


def seed(
    session: Session,
    store: InMemoryObjectStore,
    *,
    decision: str = "new",
    state: str = "READY_FOR_REVIEW",
    result: dict[str, Any] | None = None,
) -> uuid.UUID:
    doc_id = uuid.uuid4()
    sha = hashlib.sha256(ORIGINAL + doc_id.bytes).hexdigest()
    key = f"originals/{doc_id}.pdf"
    store.put(key=key, data=ORIGINAL, content_type="application/pdf")
    store.put(key=f"pages/{doc_id}-1.png", data=PNG, content_type="image/png")
    session.add(
        InboundDocument(
            id=doc_id,
            source="webhook",
            sha256=sha,
            storage_key=key,
            content_type="application/pdf",
            size_bytes=len(ORIGINAL),
            page_count=1,
            state=state,
            priority="urgent",
            sla_due_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=4),
            routing={
                "format": "1",
                "reasons": [],
                "segments": [
                    {
                        "segment_no": 1,
                        "fields": [
                            {
                                "path": "patient.birth_date",
                                "confidence": 0.71,
                                "critical": True,
                                "highlight": True,
                                "reason": "low_confidence",
                            }
                        ],
                    }
                ],
            },
        )
    )
    session.flush()
    session.add(
        Page(
            document_id=doc_id,
            page_no=1,
            sha256=hashlib.sha256(PNG + doc_id.bytes).hexdigest(),
            image_key=f"pages/{doc_id}-1.png",
            doc_type="referral_form",
            segment_no=1,
        )
    )
    session.add(
        Extraction(
            document_id=doc_id,
            segment_no=1,
            schema_version="0.1.0",
            prompt_id="extract",
            prompt_version="1",
            provider="fake",
            model="fake-1",
            input_tokens=1,
            output_tokens=1,
            cost_usd=0,
            latency_ms=1,
            result=result or result_json(),
            checks={},
        )
    )
    session.flush()
    candidates = [{"fhir_id": "pat-1", "score": 0.97, "features": {}}]
    if decision == "possible_duplicate":
        candidates.append({"fhir_id": "pat-2", "score": 0.95, "features": {}})
    session.add(
        PatientMatch(
            document_id=doc_id,
            segment_no=1,
            matcher_version="1",
            fhir_server="fake",
            decision=decision,
            best_fhir_id="pat-1" if decision in ("existing", "possible_duplicate") else None,
            best_score=0.97 if decision != "new" else None,
            candidates=candidates if decision != "new" else [],
            candidate_count=len(candidates) if decision != "new" else 0,
            query_count=4,
            search_truncated=False,
        )
    )
    return doc_id
