"""Candidate search for patient matching (PRD F7): what to ask the EHR, and how to read the answer.

Pure functions, no I/O. The worker's match stage runs the queries through a FHIR
adapter; this module decides which queries to send (blocking) and turns FHIR
``Patient`` and ``Coverage`` resources into :class:`~faxfhir_core.matching.Candidate`.

Blocking strategy (each query is cheap and indexed in any FHIR server):

* exact birth date, which survives OCR errors in the name;
* birth date with day and month swapped (a common transcription error);
* family name prefix plus given initial, which survives an OCR error in the birth date;
* the same with given and family swapped.

A candidate that only shares a misspelled name prefix *and* a wrong birth date is
missed. That is a deliberate precision-first trade: such a record scores far below
the ``possible`` threshold anyway, so finding it would not change the decision.

Only the patient's own name prefix and birth date leave the process, and only to
the clinic's own FHIR server.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from faxfhir_core.matching import Candidate, PatientFacts
from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.validators.fields import check_us_phone, check_zip

SEARCH_PAGE_SIZE = 50
"""``_count`` per query. A full page is reported as truncated."""

NAME_PREFIX_LENGTH = 3
_LEADING_LETTERS = re.compile(r"^[^\W\d_]+", re.UNICODE)


# --------------------------------------------------------------------------- query facts


def facts_from_extraction(result: ExtractionResult) -> PatientFacts:
    """The fax side of the comparison, with phone and ZIP normalized like the validators do."""
    patient = result.patient
    phone = check_us_phone(patient.phone.value).normalized if patient.phone.value else None
    postal = (
        check_zip(patient.address.postal_code.value).normalized
        if patient.address.postal_code.value
        else None
    )
    member_id = result.coverage.member_id.value
    return PatientFacts(
        given_name=_clean(patient.given_name.value),
        family_name=_clean(patient.family_name.value),
        birth_date=patient.birth_date.value,
        sex=patient.sex.value.value if patient.sex.value else None,
        phone_e164=phone,
        postal_code=postal,
        member_id=re.sub(r"[\s-]", "", member_id).upper() if member_id else None,
    )


def is_searchable(facts: PatientFacts) -> bool:
    """Enough to search on: a birth date, or a family name with a usable prefix."""
    return facts.birth_date is not None or _prefix(facts.family_name) is not None


# --------------------------------------------------------------------------- queries


def _clean(value: str | None) -> str | None:
    stripped = (value or "").strip()
    return stripped or None


def _prefix(name: str | None, length: int = NAME_PREFIX_LENGTH) -> str | None:
    """Leading letters of a name (``O'Marlow`` -> ``O``), or None if shorter than ``length``.

    FHIR string search is case- and accent-insensitive prefix matching, so the
    raw letters are sent; punctuation would make the server match literally.
    """
    found = _LEADING_LETTERS.match((name or "").strip())
    if found is None or len(found.group()) < length:
        return None
    return found.group()[:length]


def swapped_day_month(day: dt.date) -> dt.date | None:
    """``2024-03-07`` -> ``2024-07-03``; None when invalid or unchanged."""
    if day.day > 12 or day.day == day.month:
        return None
    return dt.date(day.year, day.day, day.month)


def candidate_queries(facts: PatientFacts) -> list[dict[str, str]]:
    """FHIR ``Patient`` search parameters for every blocking key the facts allow.

    Each query asks for coverages too (``_revinclude``), so member ids can be compared.
    """
    common = {"_count": str(SEARCH_PAGE_SIZE), "_revinclude": "Coverage:beneficiary"}
    queries: list[dict[str, str]] = []
    if facts.birth_date is not None:
        queries.append({"birthdate": facts.birth_date.isoformat(), **common})
        swapped = swapped_day_month(facts.birth_date)
        if swapped is not None:
            queries.append({"birthdate": swapped.isoformat(), **common})
    family, given = _prefix(facts.family_name), _prefix(facts.given_name, 1)
    if family is not None and given is not None:
        queries.append({"family": family, "given": given, **common})
    swapped_family, swapped_given = _prefix(facts.given_name), _prefix(facts.family_name, 1)
    if swapped_family is not None and swapped_given is not None:
        queries.append({"family": swapped_family, "given": swapped_given, **common})
    return queries


# --------------------------------------------------------------------------- reading results


def _phones(patient: Mapping[str, Any]) -> list[str]:
    """Every valid phone number of the chart (home, mobile, work), in its order."""
    numbers = (
        check_us_phone(str(item["value"])).normalized
        for item in patient.get("telecom") or ()
        if item.get("system") == "phone" and item.get("value")
    )
    return [n for n in numbers if n]


def _official_name(patient: Mapping[str, Any]) -> tuple[str | None, str | None]:
    names = patient.get("name") or ()
    chosen = next((n for n in names if n.get("use") == "official"), names[0] if names else None)
    if chosen is None:
        return None, None
    given = " ".join(str(g) for g in chosen.get("given") or ()) or None
    return given, chosen.get("family")


def _birth_date(patient: Mapping[str, Any]) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(patient.get("birthDate", "")))
    except ValueError:
        return None  # missing, or a partial date like "1980" or "1980-04"


def _postal_code(patient: Mapping[str, Any]) -> str | None:
    for address in patient.get("address") or ():
        if address.get("postalCode"):
            return str(address["postalCode"])[:5]
    return None


def _member_ids_by_patient(resources: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for res in resources:
        if res.get("resourceType") != "Coverage":
            continue
        reference = str((res.get("beneficiary") or {}).get("reference", ""))
        if not reference.startswith("Patient/"):
            continue
        ids = {str(i["value"]) for i in res.get("identifier") or () if i.get("value")}
        if res.get("subscriberId"):
            ids.add(str(res["subscriberId"]))
        normalized = {re.sub(r"[\s-]", "", i).upper() for i in ids}
        found.setdefault(reference.removeprefix("Patient/"), set()).update(normalized)
    return found


def candidates_from_resources(
    resources: Iterable[Mapping[str, Any]],
    *,
    query_member_id: str | None,
    query_phone: str | None = None,
) -> list[Candidate]:
    """Patients (deduplicated by id, in first-seen order) with their coverage member ids.

    The matcher compares one member id and one phone per side. A patient can hold
    several coverages and phones, so the candidate carries the query's value when the
    chart has it, otherwise the first one, which then counts as a mismatch.
    """
    items = list(resources)
    member_ids = _member_ids_by_patient(items)
    seen: dict[str, Candidate] = {}
    for res in items:
        if res.get("resourceType") != "Patient" or not res.get("id"):
            continue
        fhir_id = str(res["id"])
        if fhir_id in seen or res.get("active") is False:
            continue
        given, family = _official_name(res)
        ids = member_ids.get(fhir_id, set())
        member = query_member_id if query_member_id in ids else min(ids, default=None)
        phones = _phones(res)
        phone = query_phone if query_phone in phones else next(iter(phones), None)
        seen[fhir_id] = Candidate(
            fhir_id=fhir_id,
            facts=PatientFacts(
                given_name=given,
                family_name=family,
                birth_date=_birth_date(res),
                sex=res.get("gender"),
                phone_e164=phone,
                postal_code=_postal_code(res),
                member_id=member,
            ),
        )
    return list(seen.values())


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    candidates: tuple[Candidate, ...]
    queries: int
    truncated: bool
    """Some query filled a whole page: candidates beyond it were not seen."""


def merge_search_pages(
    pages: Sequence[Sequence[Mapping[str, Any]]],
    *,
    query_member_id: str | None,
    query_phone: str | None = None,
) -> SearchOutcome:
    """Combine the results of :func:`candidate_queries` into one candidate list."""
    truncated = any(
        sum(1 for r in page if r.get("resourceType") == "Patient") >= SEARCH_PAGE_SIZE
        for page in pages
    )
    flat = [res for page in pages for res in page]
    return SearchOutcome(
        candidates=tuple(
            candidates_from_resources(
                flat, query_member_id=query_member_id, query_phone=query_phone
            )
        ),
        queries=len(pages),
        truncated=truncated,
    )
