"""What an MCP tool returns. Pure functions, no I/O.

Minimum necessary: an assistant gets what it needs to help a coordinator, not
everything the review screen shows. No OCR text, no evidence boxes, no page
images, and for patients only id, name, birth date and gender (no address,
phone or identifiers).
"""

from __future__ import annotations

from typing import Any

QUEUE_KEYS = (
    "document_id",
    "received_at",
    "state",
    "priority",
    "sla_due_at",
    "sla_status",
    "attention_reason",
    "highlight_count",
    "assigned_to",
    "segment_count",
    "patient_name",
    "specialty",
)


def review_url(web_url: str, document_id: str) -> str:
    return f"{web_url.rstrip('/')}/documents/{document_id}"


def queue_item(item: dict[str, Any], *, web_url: str) -> dict[str, Any]:
    shaped = {k: item.get(k) for k in QUEUE_KEYS}
    shaped["review_url"] = review_url(web_url, str(item.get("document_id")))
    return shaped


def _field(field: dict[str, Any]) -> dict[str, Any]:
    check = field.get("check") or {}
    return {
        "value": field.get("value"),
        "confidence": field.get("confidence"),
        "needs_check": bool(field.get("highlight")),
        "reason": field.get("reason"),
        "validation": check.get("status"),
        "edited_by_reviewer": bool(field.get("edited")),
    }


def referral_draft(
    detail: dict[str, Any], outreach: dict[str, Any] | None, *, web_url: str
) -> dict[str, Any]:
    missing = {
        s["segment_no"]: [i["item"] for i in s.get("items", [])]
        for s in (outreach or {}).get("segments", [])
    }
    segments = []
    for segment in detail.get("segments", []):
        match = segment.get("match") or {}
        segments.append(
            {
                "segment_no": segment.get("segment_no"),
                "fields": {f["path"]: _field(f) for f in segment.get("fields", []) if "path" in f},
                "missing_information": missing.get(segment.get("segment_no"), []),
                "patient_match": match.get("decision"),
            }
        )
    document_id = str(detail.get("document_id"))
    return {
        "document_id": document_id,
        "state": detail.get("state"),
        "priority": detail.get("priority"),
        "received_at": detail.get("received_at"),
        "sla_due_at": detail.get("sla_due_at"),
        "assigned_to": detail.get("assigned_to"),
        "page_count": detail.get("page_count"),
        "segments": segments,
        "review_url": review_url(web_url, document_id),
    }


def _name(resource: dict[str, Any]) -> str:
    names = resource.get("name")
    if not isinstance(names, list) or not names or not isinstance(names[0], dict):
        return ""
    first = names[0]
    raw = first.get("given")
    given: list[Any] = raw if isinstance(raw, list) else []
    parts = [str(g) for g in given] + ([str(first["family"])] if first.get("family") else [])
    return " ".join(parts)


def patient(resource: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": resource.get("id"),
        "name": _name(resource),
        "birth_date": resource.get("birthDate"),
        "gender": resource.get("gender"),
    }
