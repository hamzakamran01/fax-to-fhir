"""FHIR R4 transaction bundle for one approval (PRD F9, docs/DATA_MODEL.md section 2).

Pure and deterministic: the same approval always produces the same bundle,
byte for byte, so a retried write is a replay rather than a new request.

* Every entry is a conditional create (``request.ifNoneExist``) on a stable
  business identifier, so a replay after a lost response creates nothing new.
  Provenance has no identifier in R4; it is made conditional on a meta tag
  carrying the approval key (``_tag=urn:faxfhir:approval|<key>``).
* ``fullUrl`` values are UUIDv5 names derived from the approval key and the
  entry's role, so references inside the bundle are stable too.
* One Provenance targets every written resource and names two agents: the AI
  pipeline as a Device (with its versions) and the approving Practitioner.
* Staff are referenced literally (``Practitioner/<id>``) when the target server is
  also the staff identity provider (Medplum); on any other server (HAPI FHIR) the
  reference is logical, by identifier, since that Practitioner does not exist
  there (ADR 0020). The default is literal, so Medplum bundles are unchanged.
* A matched patient is referenced, never rewritten. A new patient gets an id
  minted once at approval (``urn:faxfhir:patient|<uuid>``), never name plus DOB.
* The original fax is not uploaded as a FHIR Binary (a server-assigned id with
  no search cannot be made exactly-once). DocumentReference points at the
  original in FaxToFHIR's own content-addressed store, with its size and SHA-1,
  so the whole write is one atomic, replayable transaction (ADR 0015).

The bundle holds PHI. It is built in memory, sent, and never logged.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from faxfhir_core.reference.payers import normalize_payer, normalize_text
from faxfhir_core.review import ICD10_PATH, FinalValue, PatientChoice

BUNDLE_VERSION = "2"
"""Bump when the mapping changes; recorded with every write."""

NPI_SYSTEM = "http://hl7.org/fhir/sid/us-npi"
ICD10_SYSTEM = "http://hl7.org/fhir/sid/icd-10-cm"
SNOMED_SYSTEM = "http://snomed.info/sct"
LOINC_SYSTEM = "http://loinc.org"
PATIENT_SYSTEM = "urn:faxfhir:patient"
PAYER_SYSTEM = "urn:faxfhir:payer"
PRACTICE_SYSTEM = "urn:faxfhir:practice"
REFERRER_SYSTEM = "urn:faxfhir:referrer"
ROLE_SYSTEM = "urn:faxfhir:practitioner-role"
REFERRAL_SYSTEM = "urn:faxfhir:referral"
DOCUMENT_SYSTEM = "urn:faxfhir:document-sha256"
PIPELINE_SYSTEM = "urn:faxfhir:pipeline"
APPROVAL_TAG_SYSTEM = "urn:faxfhir:approval"
MEMBER_ID_SYSTEM_PREFIX = "urn:faxfhir:member-id:"
STAFF_SYSTEM = "urn:faxfhir:staff-practitioner"
"""Identifier system for staff in logical references (the identity provider's Practitioner id)."""

_NAMESPACE = uuid.UUID("6f1d3c2e-8a4b-5c7d-9e0f-1a2b3c4d5e6f")
_SLUG = re.compile(r"[^a-z0-9]+")
_NPI = re.compile(r"^\d{10}$")
_DIGITS = re.compile(r"\D+")


class StaffReferences(StrEnum):
    """How bundles point at the staff member who approved them."""

    LITERAL = "literal"
    """``Practitioner/<id>``: the target server holds staff Practitioners (Medplum)."""
    IDENTIFIER = "identifier"
    """Logical reference by :data:`STAFF_SYSTEM` identifier: any other server."""


def staff_references_for(fhir: object) -> StaffReferences:
    """Reference style for a FHIR adapter: literal only if it declares it hosts staff.

    Adapters set ``hosts_staff_identity``; one that does not say is assumed to be
    the identity provider (Medplum and its test fakes), which keeps bundles as before.
    """
    hosts = getattr(fhir, "hosts_staff_identity", True)
    return StaffReferences.LITERAL if hosts else StaffReferences.IDENTIFIER


def staff_reference(practitioner_id: str, style: StaffReferences) -> dict[str, Any]:
    """A FHIR Reference to a staff Practitioner in the given style."""
    if style is StaffReferences.LITERAL:
        return {"reference": f"Practitioner/{practitioner_id}"}
    return {
        "type": "Practitioner",
        "identifier": {"system": STAFF_SYSTEM, "value": practitioner_id},
    }


@dataclass(frozen=True, slots=True)
class SegmentWrite:
    """One approved referral (a segment of the fax packet) and its reviewed values."""

    segment_no: int
    values: Mapping[str, FinalValue]
    patient: PatientChoice
    new_patient_uuid: uuid.UUID
    """Minted once at approval and stored with it; used only when ``patient.is_new``."""


@dataclass(frozen=True, slots=True)
class ApprovalWrite:
    idempotency_key: uuid.UUID
    approver_practitioner_id: str
    approved_at: dt.datetime
    received_at: dt.datetime
    document_sha256: str
    content_type: str
    size_bytes: int
    original_url: str
    """Where staff fetch the original fax (FaxToFHIR's authenticated API, ADR 0015)."""
    original_sha1_b64: str
    """``Attachment.hash`` is SHA-1 (base64) in R4."""
    pipeline_version: str
    segments: Sequence[SegmentWrite]
    pipeline_detail: Mapping[str, str] = field(default_factory=dict)
    """Versions shown on the Device (schema, prompt, matcher). Not PHI."""
    staff_references: StaffReferences = StaffReferences.LITERAL


def original_document_url(public_base_url: str, document_id: uuid.UUID) -> str:
    """Stable URL of the original fax behind the staff web app's API proxy."""
    return f"{public_base_url.rstrip('/')}/api/v1/documents/{document_id}/original"


def _full_url(key: uuid.UUID, role: str) -> str:
    return f"urn:uuid:{uuid.uuid5(_NAMESPACE, f'{key}:{role}')}"


def _slug(text: str) -> str:
    return _SLUG.sub("-", normalize_text(text)).strip("-")[:64]


def _if_none_exist(system: str, value: str) -> str:
    return f"identifier={quote(system, safe=':/')}|{quote(value, safe=':-.')}"


def _text(values: Mapping[str, FinalValue], path: str) -> str | None:
    value = values.get(path)
    return value if isinstance(value, str) and value else None


def _phone(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = _DIGITS.sub("", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return f"+1{digits}" if len(digits) == 10 else raw


class _Builder:
    def __init__(self, approval: ApprovalWrite) -> None:
        self.approval = approval
        self.key = approval.idempotency_key
        self.entries: list[dict[str, Any]] = []
        self.targets: list[str] = []
        self._seen: set[str] = set()

    @property
    def tag(self) -> dict[str, str]:
        return {"system": APPROVAL_TAG_SYSTEM, "code": str(self.key)}

    def add(
        self, role: str, resource: dict[str, Any], *, if_none_exist: str, target: bool = True
    ) -> str:
        full_url = _full_url(self.key, role)
        if full_url in self._seen:
            return full_url
        self._seen.add(full_url)
        resource = {**resource, "meta": {"tag": [self.tag]}}
        self.entries.append(
            {
                "fullUrl": full_url,
                "resource": resource,
                "request": {
                    "method": "POST",
                    "url": resource["resourceType"],
                    "ifNoneExist": if_none_exist,
                },
            }
        )
        if target:
            self.targets.append(full_url)
        return full_url

    # ------------------------------------------------------------------ resources

    def device(self) -> str:
        version = self.approval.pipeline_version
        return self.add(
            "device",
            {
                "resourceType": "Device",
                "identifier": [{"system": PIPELINE_SYSTEM, "value": f"faxfhir-{version}"}],
                "deviceName": [{"name": "FaxToFHIR referral pipeline", "type": "model-name"}],
                "version": [{"value": version}]
                + [
                    {"type": {"text": name}, "value": value}
                    for name, value in sorted(self.approval.pipeline_detail.items())
                ],
            },
            if_none_exist=_if_none_exist(PIPELINE_SYSTEM, f"faxfhir-{version}"),
            target=False,
        )

    def document(self, subject: str | None) -> str:
        a = self.approval
        resource: dict[str, Any] = {
            "resourceType": "DocumentReference",
            "identifier": [{"system": DOCUMENT_SYSTEM, "value": a.document_sha256}],
            "status": "current",
            "type": {
                "coding": [{"system": LOINC_SYSTEM, "code": "57133-1", "display": "Referral note"}]
            },
            "date": a.received_at.isoformat(),
            "description": "Faxed referral packet",
            "content": [
                {
                    "attachment": {
                        "contentType": a.content_type,
                        "url": a.original_url,
                        "size": a.size_bytes,
                        "hash": a.original_sha1_b64,
                        "title": "Faxed referral",
                    }
                }
            ],
        }
        if subject:
            resource["subject"] = {"reference": subject}
        return self.add(
            "document",
            resource,
            if_none_exist=_if_none_exist(DOCUMENT_SYSTEM, a.document_sha256),
        )

    def patient(self, seg: SegmentWrite) -> str:
        if seg.patient.existing_id is not None:
            return f"Patient/{seg.patient.existing_id}"
        v = seg.values
        ident = str(seg.new_patient_uuid)
        resource: dict[str, Any] = {
            "resourceType": "Patient",
            "identifier": [{"system": PATIENT_SYSTEM, "value": ident}],
            "name": [
                {
                    "use": "official",
                    "family": _text(v, "patient.family_name"),
                    "given": [g] if (g := _text(v, "patient.given_name")) else [],
                }
            ],
        }
        if birth := _text(v, "patient.birth_date"):
            resource["birthDate"] = birth
        if sex := _text(v, "patient.sex"):
            resource["gender"] = sex
        if phone := _phone(_text(v, "patient.phone")):
            resource["telecom"] = [{"system": "phone", "value": phone, "use": "home"}]
        address = {
            "line": [line] if (line := _text(v, "patient.address.line")) else None,
            "city": _text(v, "patient.address.city"),
            "state": _text(v, "patient.address.state"),
            "postalCode": _text(v, "patient.address.postal_code"),
        }
        if any(address.values()):
            resource["address"] = [{k: x for k, x in address.items() if x}]
        return self.add(
            f"patient:{seg.segment_no}",
            resource,
            if_none_exist=_if_none_exist(PATIENT_SYSTEM, ident),
        )

    def coverage(self, seg: SegmentWrite, patient: str) -> str | None:
        v = seg.values
        member_id = _text(v, "coverage.member_id")
        payer_text = _text(v, "coverage.payer_name")
        if not member_id or not payer_text:
            return None
        payer = normalize_payer(payer_text)
        payer_key = payer.id if payer else f"unlisted:{_slug(payer_text)}"
        payer_url = self.add(
            f"payer:{payer_key}",
            {
                "resourceType": "Organization",
                "identifier": [{"system": PAYER_SYSTEM, "value": payer_key}],
                "type": [
                    {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                                "code": "pay",
                            }
                        ]
                    }
                ],
                "name": payer.name if payer else payer_text,
            },
            if_none_exist=_if_none_exist(PAYER_SYSTEM, payer_key),
        )
        system = MEMBER_ID_SYSTEM_PREFIX + payer_key
        resource: dict[str, Any] = {
            "resourceType": "Coverage",
            "identifier": [{"system": system, "value": member_id}],
            "status": "active",
            "subscriberId": member_id,
            "beneficiary": {"reference": patient},
            "payor": [{"reference": payer_url}],
        }
        if group := _text(v, "coverage.group_number"):
            resource["class"] = [
                {
                    "type": {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/coverage-class",
                                "code": "group",
                            }
                        ]
                    },
                    "value": group,
                }
            ]
        return self.add(
            f"coverage:{seg.segment_no}",
            resource,
            if_none_exist=_if_none_exist(system, member_id),
        )

    def requester(self, seg: SegmentWrite) -> str | None:
        v = seg.values
        name = _text(v, "referrer.name")
        npi = _text(v, "referrer.npi")
        practice = _text(v, "referrer.practice")
        if not name and not npi:
            return None
        if npi and _NPI.fullmatch(npi):
            system, ident = NPI_SYSTEM, npi
        else:
            system, ident = REFERRER_SYSTEM, f"{self.key}:{seg.segment_no}"
        practitioner: dict[str, Any] = {
            "resourceType": "Practitioner",
            "identifier": [{"system": system, "value": ident}],
        }
        if name:
            practitioner["name"] = [{"text": name}]
        practitioner_url = self.add(
            f"practitioner:{system}:{ident}",
            practitioner,
            if_none_exist=_if_none_exist(system, ident),
        )
        if not practice:
            return practitioner_url
        practice_key = _slug(practice)
        org_url = self.add(
            f"practice:{practice_key}",
            {
                "resourceType": "Organization",
                "identifier": [{"system": PRACTICE_SYSTEM, "value": practice_key}],
                "type": [
                    {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                                "code": "prov",
                            }
                        ]
                    }
                ],
                "name": practice,
            },
            if_none_exist=_if_none_exist(PRACTICE_SYSTEM, practice_key),
        )
        role_key = f"{ident}:{practice_key}"
        telecom = [
            {"system": kind, "value": value, "use": "work"}
            for kind, path in (("phone", "referrer.phone"), ("fax", "referrer.fax"))
            if (value := _phone(_text(v, path)))
        ]
        role: dict[str, Any] = {
            "resourceType": "PractitionerRole",
            "identifier": [{"system": ROLE_SYSTEM, "value": role_key}],
            "active": True,
            "practitioner": {"reference": practitioner_url},
            "organization": {"reference": org_url},
        }
        if telecom:
            role["telecom"] = telecom
        return self.add(
            f"role:{role_key}",
            role,
            if_none_exist=_if_none_exist(ROLE_SYSTEM, role_key),
        )

    def service_request(
        self,
        seg: SegmentWrite,
        *,
        patient: str,
        requester: str | None,
        coverage: str | None,
        document: str,
    ) -> str:
        v = seg.values
        business_id = f"{self.key}:{seg.segment_no}"
        code_text = " - ".join(
            x for x in (_text(v, "referral.specialty"), _text(v, "referral.service")) if x
        )
        resource: dict[str, Any] = {
            "resourceType": "ServiceRequest",
            "identifier": [{"system": REFERRAL_SYSTEM, "value": business_id}],
            "status": "active",
            "intent": "order",
            "category": [
                {
                    "coding": [
                        {"system": SNOMED_SYSTEM, "code": "3457005", "display": "Patient referral"}
                    ]
                }
            ],
            "priority": _text(v, "referral.priority") or "routine",
            "subject": {"reference": patient},
            "authoredOn": self.approval.received_at.isoformat(),
            "supportingInfo": [{"reference": document}],
        }
        if code_text:
            resource["code"] = {"text": code_text}
        codes = v.get(ICD10_PATH)
        reason_text = _text(v, "referral.reason_text")
        if codes or reason_text:
            reason: dict[str, Any] = {}
            if isinstance(codes, list) and codes:
                reason["coding"] = [{"system": ICD10_SYSTEM, "code": c} for c in codes]
            if reason_text:
                reason["text"] = reason_text
            resource["reasonCode"] = [reason]
        if requester:
            resource["requester"] = {"reference": requester}
        if coverage:
            resource["insurance"] = [{"reference": coverage}]
        return self.add(
            f"service-request:{seg.segment_no}",
            resource,
            if_none_exist=_if_none_exist(REFERRAL_SYSTEM, business_id),
        )

    def task(self, seg: SegmentWrite, *, service_request: str, patient: str) -> str:
        business_id = f"{self.key}:{seg.segment_no}:task"
        return self.add(
            f"task:{seg.segment_no}",
            {
                "resourceType": "Task",
                "identifier": [{"system": REFERRAL_SYSTEM, "value": business_id}],
                "status": "requested",
                "intent": "order",
                "priority": _text(seg.values, "referral.priority") or "routine",
                "description": "Schedule the referred patient",
                "focus": {"reference": service_request},
                "for": {"reference": patient},
                "authoredOn": self.approval.approved_at.isoformat(),
                "owner": {"display": "Referral intake team"},
            },
            if_none_exist=_if_none_exist(REFERRAL_SYSTEM, business_id),
        )

    def provenance(self, device: str, document: str) -> None:
        a = self.approval
        self.add(
            "provenance",
            {
                "resourceType": "Provenance",
                "target": [{"reference": t} for t in self.targets],
                "recorded": a.approved_at.isoformat(),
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
                                    "code": "assembler",
                                }
                            ]
                        },
                        "who": {"reference": device},
                    },
                    {
                        "type": {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/provenance-participant-type",
                                    "code": "verifier",
                                }
                            ]
                        },
                        "who": staff_reference(a.approver_practitioner_id, a.staff_references),
                    },
                ],
                "entity": [{"role": "source", "what": {"reference": document}}],
            },
            if_none_exist=f"_tag={quote(APPROVAL_TAG_SYSTEM, safe=':')}|{self.key}",
            target=False,
        )


def build_bundle(approval: ApprovalWrite) -> dict[str, Any]:
    """The transaction bundle for ``approval``. Deterministic; contains PHI."""
    if not approval.segments:
        raise ValueError("an approval needs at least one segment")
    b = _Builder(approval)
    device = b.device()
    patients = [b.patient(seg) for seg in approval.segments]
    single_subject = patients[0] if len(set(patients)) == 1 else None
    document = b.document(single_subject)
    for seg, patient in zip(approval.segments, patients, strict=True):
        coverage = b.coverage(seg, patient)
        requester = b.requester(seg)
        service_request = b.service_request(
            seg, patient=patient, requester=requester, coverage=coverage, document=document
        )
        b.task(seg, service_request=service_request, patient=patient)
    b.provenance(device, document)
    return {"resourceType": "Bundle", "type": "transaction", "entry": b.entries}


def bundle_hash(bundle: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical bundle JSON, recorded with the write (not PHI)."""
    canonical = json.dumps(bundle, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def service_request_identifier(idempotency_key: uuid.UUID, segment_no: int) -> str:
    """Search token of a segment's ServiceRequest, for read-before-retry checks."""
    return f"{REFERRAL_SYSTEM}|{idempotency_key}:{segment_no}"


def _type_and_id(location: str) -> str:
    """``Patient/123`` from ``Patient/123``, ``Patient/123/_history/1`` or a full URL."""
    parts = [p for p in location.split("/") if p]
    if "_history" in parts:
        parts = parts[: parts.index("_history")]
    return "/".join(parts[-2:])


@dataclass(frozen=True, slots=True)
class TransactionOutcome:
    resource_ids: dict[str, str]
    """fullUrl to ``Type/id``."""
    created: int
    existing: int


def parse_transaction_response(
    bundle: Mapping[str, Any], response: Mapping[str, Any]
) -> TransactionOutcome:
    """Map each request entry to the id the server gave it (entries correspond by order)."""
    requests = bundle.get("entry") or []
    replies = response.get("entry") or []
    if response.get("type") != "transaction-response" or len(requests) != len(replies):
        raise ValueError("unexpected transaction response shape")
    ids: dict[str, str] = {}
    created = existing = 0
    for request, reply in zip(requests, replies, strict=True):
        result = reply.get("response") or {}
        status = str(result.get("status", ""))
        location = str(result.get("location", ""))
        resource = reply.get("resource") or {}
        if location:
            type_and_id = _type_and_id(location)
        elif resource.get("id"):
            type_and_id = f"{resource['resourceType']}/{resource['id']}"
        else:
            raise ValueError("transaction response entry has no location")
        ids[request["fullUrl"]] = type_and_id
        if status.startswith("201"):
            created += 1
        else:
            existing += 1
    return TransactionOutcome(resource_ids=ids, created=created, existing=existing)
