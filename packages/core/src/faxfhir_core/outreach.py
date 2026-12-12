"""Missing-information outreach (PRD F13): what is missing, the fax-back draft, the FHIR write.

Pure and deterministic, like the rest of the core.

* :func:`detect_missing` applies versioned intake rules (:data:`RULES`) to a
  referral's reviewed values. A value a validator marked invalid (an NPI with a
  bad check digit, a birth date in the future) counts as missing: the office
  has to send it again.
* :func:`draft_letter` writes the fax-back letter from a fixed template. No
  model writes outreach text: the request is a checklist, and a template cannot
  invent a request the rules did not make (ADR 0018). Staff may edit the draft
  before approving it; nothing is sent by the system.
* :func:`build_outreach_bundle` turns an approved request into one FHIR
  transaction: a CommunicationRequest (status ``active``, medium fax) about the
  faxed DocumentReference, addressed to the referring Practitioner when the NPI
  is valid, and a Provenance naming the staff member who approved it. Every
  entry is a conditional create, so a replay creates nothing new.

Values, letters and bundles hold PHI. Nothing in this module logs.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from faxfhir_core.fhir_bundle import (
    DOCUMENT_SYSTEM,
    LOINC_SYSTEM,
    NPI_SYSTEM,
    StaffReferences,
    _full_url,
    _if_none_exist,
    _text,
    staff_reference,
)
from faxfhir_core.review import ICD10_PATH, FinalValue
from faxfhir_core.schemas import DocType

RULES_VERSION = "1"
"""Bump on any change to :data:`RULES` or the letter template."""
OUTREACH_BUNDLE_VERSION = "1"

OUTREACH_SYSTEM = "urn:faxfhir:outreach"
OUTREACH_TAG_SYSTEM = "urn:faxfhir:outreach"
MISSING_ITEM_SYSTEM = "urn:faxfhir:missing-item"
CATEGORY_SYSTEM = "urn:faxfhir:communication-category"
PARTICIPATION_MODE_SYSTEM = "http://terminology.hl7.org/CodeSystem/v3-ParticipationMode"
MAX_LETTER_LENGTH = 4000


class MissingItem(StrEnum):
    PATIENT_IDENTITY = "patient_identity"
    INSURANCE = "insurance"
    REASON = "reason"
    REQUESTED_SERVICE = "requested_service"
    REFERRER_NPI = "referrer_npi"
    CLINICAL_NOTES = "clinical_notes"


@dataclass(frozen=True, slots=True)
class Rule:
    item: MissingItem
    request: str
    """What the letter asks the referring office for."""
    rule: str
    """Why the clinic needs it (shown to staff)."""
    all_of: tuple[str, ...] = ()
    """Every path must have a valid value."""
    any_of: tuple[str, ...] = ()
    """At least one path must have a valid value."""


RULES: tuple[Rule, ...] = (
    Rule(
        MissingItem.PATIENT_IDENTITY,
        request="Patient's full legal name and date of birth",
        rule="A new patient record needs a name and a date of birth",
        all_of=("patient.given_name", "patient.family_name", "patient.birth_date"),
    ),
    Rule(
        MissingItem.INSURANCE,
        request="Insurance details: payer name and member ID"
        " (a copy of the front and back of the insurance card)",
        rule="Eligibility and authorization need the payer and member ID",
        all_of=("coverage.payer_name", "coverage.member_id"),
    ),
    Rule(
        MissingItem.REASON,
        request="Reason for the referral, with the diagnosis or ICD-10-CM code",
        rule="Scheduling and authorization need the clinical reason",
        any_of=("referral.reason_text", ICD10_PATH),
    ),
    Rule(
        MissingItem.REQUESTED_SERVICE,
        request="Requested specialty or service",
        rule="The referral must say which service is requested",
        any_of=("referral.specialty", "referral.service"),
    ),
    Rule(
        MissingItem.REFERRER_NPI,
        request="Referring provider's NPI",
        rule="Claims and authorizations name the referring provider by a valid NPI",
        all_of=("referrer.npi",),
    ),
)
"""Field rules, in letter order. The clinical notes rule depends on attachments."""

CLINICAL_NOTES_RULE = Rule(
    MissingItem.CLINICAL_NOTES,
    request="Recent clinical notes that support the referral",
    rule="Specialists triage referrals on the clinical notes",
)

RULE_BY_ITEM: Mapping[MissingItem, Rule] = {r.item: r for r in (*RULES, CLINICAL_NOTES_RULE)}


def _present(values: Mapping[str, FinalValue], invalid: Collection[str], path: str) -> bool:
    return bool(values.get(path)) and path not in invalid


def detect_missing(
    values: Mapping[str, FinalValue],
    *,
    invalid_paths: Collection[str] = (),
    attachments: Collection[DocType] | None = None,
) -> tuple[MissingItem, ...]:
    """Items the referring office must send, in letter order.

    ``invalid_paths`` are fields whose current value failed validation.
    ``attachments`` are the document types found in the referral's pages; when
    unknown (None) the clinical notes rule is skipped.
    """
    missing: list[MissingItem] = []
    for rule in RULES:
        ok_all = all(_present(values, invalid_paths, p) for p in rule.all_of)
        ok_any = not rule.any_of or any(_present(values, invalid_paths, p) for p in rule.any_of)
        if not (ok_all and ok_any):
            missing.append(rule.item)
    if attachments is not None and DocType.CLINICAL_NOTES not in attachments:
        missing.append(MissingItem.CLINICAL_NOTES)
    return tuple(missing)


def parse_items(raw: object) -> tuple[MissingItem, ...]:
    """Staff's chosen items: known codes, no duplicates, in letter order."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("items_required")
    chosen = set()
    for item in raw:
        try:
            chosen.add(MissingItem(item))
        except ValueError:
            raise ValueError("unknown_item") from None
    order = [r.item for r in (*RULES, CLINICAL_NOTES_RULE)]
    return tuple(i for i in order if i in chosen)


@dataclass(frozen=True, slots=True)
class ClinicContact:
    """The clinic sending the request (synthetic in the demo)."""

    name: str
    phone: str
    fax: str


def _patient_line(values: Mapping[str, FinalValue]) -> str:
    name = " ".join(
        x for x in (_text(values, "patient.given_name"), _text(values, "patient.family_name")) if x
    )
    birth = _text(values, "patient.birth_date")
    if name and birth:
        return f"{name}, date of birth {birth}"
    if name:
        return name
    return "the patient named on your referral"


def draft_letter(
    values: Mapping[str, FinalValue],
    items: Sequence[MissingItem],
    *,
    clinic: ClinicContact,
    received_on: dt.date,
    today: dt.date,
    reference: str,
) -> str:
    """The fax-back letter for ``items``. Plain text; staff may edit it before approval."""
    if not items:
        raise ValueError("items_required")
    to_name = _text(values, "referrer.name") or "Referring provider"
    practice = _text(values, "referrer.practice")
    to_fax = _text(values, "referrer.fax") or "not on the referral, please confirm"
    lines = [
        "REQUEST FOR MISSING REFERRAL INFORMATION",
        "",
        f"To: {to_name}" + (f", {practice}" if practice else ""),
        f"Fax: {to_fax}",
        f"From: {clinic.name}, referral intake",
        f"Phone: {clinic.phone}   Fax: {clinic.fax}",
        f"Date: {today.isoformat()}",
        f"Reference: {reference}",
        "",
        f"Re: referral received {received_on.isoformat()} for {_patient_line(values)}",
        "",
        "Thank you for your referral. Before we can schedule the patient, we need:",
        "",
    ]
    lines += [f"{n}. {RULE_BY_ITEM[item].request}" for n, item in enumerate(items, start=1)]
    lines += [
        "",
        f"Please fax the items to {clinic.fax} and quote reference {reference}.",
        f"Questions: call {clinic.phone}.",
        "",
        "This fax may contain protected health information. If you received it in error,"
        " please notify the sender and destroy it.",
    ]
    return "\n".join(lines)


def request_reference(request_id: uuid.UUID) -> str:
    """Short reference printed on the letter (not PHI)."""
    return f"MI-{request_id.hex[:8].upper()}"


def parse_letter(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("letter_required")
    text = raw.replace("\r\n", "\n").strip()
    if not text:
        raise ValueError("letter_required")
    if len(text) > MAX_LETTER_LENGTH:
        raise ValueError("letter_too_long")
    return text


# ---------------------------------------------------------------------- FHIR


@dataclass(frozen=True, slots=True)
class OutreachWrite:
    """An approved missing-information request, ready to be written."""

    request_id: uuid.UUID
    requested_by: str
    """Practitioner id of the staff member who approved the request."""
    requested_at: dt.datetime
    values: Mapping[str, FinalValue]
    items: Sequence[MissingItem]
    letter: str
    document_sha256: str
    received_at: dt.datetime
    content_type: str
    size_bytes: int
    original_url: str
    original_sha1_b64: str
    staff_references: StaffReferences = StaffReferences.LITERAL


def _entry(
    key: uuid.UUID, role: str, resource: dict[str, Any], if_none_exist: str
) -> dict[str, Any]:
    tagged = {**resource, "meta": {"tag": [{"system": OUTREACH_TAG_SYSTEM, "code": str(key)}]}}
    return {
        "fullUrl": _full_url(key, f"outreach:{role}"),
        "resource": tagged,
        "request": {
            "method": "POST",
            "url": resource["resourceType"],
            "ifNoneExist": if_none_exist,
        },
    }


def build_outreach_bundle(write: OutreachWrite) -> dict[str, Any]:
    """The transaction for one approved request. Deterministic; contains PHI."""
    if not write.items:
        raise ValueError("an outreach request needs at least one item")
    key = write.request_id
    v = write.values
    entries: list[dict[str, Any]] = []

    document = _entry(
        key,
        "document",
        {
            "resourceType": "DocumentReference",
            "identifier": [{"system": DOCUMENT_SYSTEM, "value": write.document_sha256}],
            "status": "current",
            "type": {
                "coding": [{"system": LOINC_SYSTEM, "code": "57133-1", "display": "Referral note"}]
            },
            "date": write.received_at.isoformat(),
            "description": "Faxed referral packet",
            "content": [
                {
                    "attachment": {
                        "contentType": write.content_type,
                        "url": write.original_url,
                        "size": write.size_bytes,
                        "hash": write.original_sha1_b64,
                        "title": "Faxed referral",
                    }
                }
            ],
        },
        _if_none_exist(DOCUMENT_SYSTEM, write.document_sha256),
    )
    entries.append(document)

    recipient: str | None = None
    npi = _text(v, "referrer.npi")
    if npi and len(npi) == 10 and npi.isdigit():
        practitioner: dict[str, Any] = {
            "resourceType": "Practitioner",
            "identifier": [{"system": NPI_SYSTEM, "value": npi}],
        }
        if name := _text(v, "referrer.name"):
            practitioner["name"] = [{"text": name}]
        entry = _entry(key, "recipient", practitioner, _if_none_exist(NPI_SYSTEM, npi))
        entries.append(entry)
        recipient = entry["fullUrl"]

    priority = _text(v, "referral.priority")
    communication: dict[str, Any] = {
        "resourceType": "CommunicationRequest",
        "identifier": [{"system": OUTREACH_SYSTEM, "value": str(key)}],
        "status": "active",
        "category": [
            {
                "coding": [{"system": CATEGORY_SYSTEM, "code": "missing-information"}],
                "text": "Request for missing referral information",
            }
        ],
        "priority": priority if priority in {"routine", "urgent", "stat"} else "routine",
        "medium": [
            {
                "coding": [
                    {"system": PARTICIPATION_MODE_SYSTEM, "code": "FAXWRIT", "display": "telefax"}
                ]
            }
        ],
        "about": [{"reference": document["fullUrl"]}],
        "payload": [{"contentString": write.letter}],
        "authoredOn": write.requested_at.isoformat(),
        "requester": staff_reference(write.requested_by, write.staff_references),
        "reasonCode": [
            {
                "coding": [{"system": MISSING_ITEM_SYSTEM, "code": item.value}],
                "text": RULE_BY_ITEM[item].request,
            }
            for item in write.items
        ],
    }
    if recipient:
        communication["recipient"] = [{"reference": recipient}]
    request = _entry(key, "communication", communication, _if_none_exist(OUTREACH_SYSTEM, str(key)))
    entries.append(request)

    provenance = {
        "resourceType": "Provenance",
        "target": [{"reference": request["fullUrl"]}],
        "recorded": write.requested_at.isoformat(),
        "activity": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/v3-DataOperation",
                    "code": "CREATE",
                }
            ]
        },
        "agent": [
            {
                "type": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/provenance-participant-type",
                            "code": "author",
                        }
                    ]
                },
                "who": staff_reference(write.requested_by, write.staff_references),
            }
        ],
        "entity": [{"role": "source", "what": {"reference": document["fullUrl"]}}],
    }
    entries.append(
        _entry(key, "provenance", provenance, f"_tag={quote(OUTREACH_TAG_SYSTEM, safe=':')}|{key}")
    )
    return {"resourceType": "Bundle", "type": "transaction", "entry": entries}
