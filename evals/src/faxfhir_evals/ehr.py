"""A synthetic clinic EHR for end-to-end patient-matching evals.

Built deterministically from the ground truth of the documents in a run:

* every distinct Synthea patient becomes a FHIR ``Patient`` (with a ``Coverage``
  carrying the member id when the case is insured), except a fixed share that is
  withheld so that ``new`` is sometimes the right answer;
* a patient can appear in several documents, each with its own phone and insurance.
  The chart then holds all of them, like a chart that is kept up to date;
* each patient also gets lookalikes (a relative at the same address, a namesake
  born another year, a near-miss name), the cases that make precision hard.

:class:`InMemoryEHR` answers the same search parameters the match stage sends,
with Medplum's semantics (checked live in ``test_fhir_medplum_live.py``): exact
``birthdate``, case-insensitive prefix ``family`` and ``given``, ``_count`` and
``_revinclude=Coverage:beneficiary``.
"""

from __future__ import annotations

import hashlib
import random
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from faxfhir_core.matching import PatientFacts
from faxfhir_core.patient_search import SEARCH_PAGE_SIZE
from faxfhir_core.providers import FHIRWriteResult
from faxfhir_evals.ground_truth import ReferralCase
from faxfhir_evals.matching_eval import lookalike

WITHHELD_PERCENT = 20
LOOKALIKES_PER_PATIENT = 2


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return decomposed.encode("ascii", "ignore").decode().lower()


def is_withheld(patient_id: str) -> bool:
    """Stable choice of the patients the EHR does not know (about 20%)."""
    return int(hashlib.sha256(patient_id.encode()).hexdigest()[:8], 16) % 100 < WITHHELD_PERCENT


def _patient_resource(fhir_id: str, facts: PatientFacts, phones: Sequence[str]) -> dict[str, Any]:
    resource: dict[str, Any] = {
        "resourceType": "Patient",
        "id": fhir_id,
        "name": [
            {
                "use": "official",
                "given": [facts.given_name] if facts.given_name else [],
                "family": facts.family_name,
            }
        ],
    }
    if facts.birth_date:
        resource["birthDate"] = facts.birth_date.isoformat()
    if facts.sex:
        resource["gender"] = facts.sex
    if phones:
        resource["telecom"] = [{"system": "phone", "value": phone} for phone in phones]
    if facts.postal_code:
        resource["address"] = [{"postalCode": facts.postal_code}]
    return resource


def _coverage_resource(patient_id: str, member_id: str, number: int) -> dict[str, Any]:
    return {
        "resourceType": "Coverage",
        "id": f"cov-{patient_id}-{number}",
        "status": "active",
        "beneficiary": {"reference": f"Patient/{patient_id}"},
        "subscriberId": member_id,
    }


def facts_from_case(case: ReferralCase) -> PatientFacts:
    p = case.patient
    phone_digits = "".join(c for c in p.phone or "" if c.isdigit())[-10:]
    return PatientFacts(
        given_name=p.given_name,
        family_name=p.family_name,
        birth_date=p.birth_date,
        sex=p.sex.value if p.sex else None,
        phone_e164=f"+1{phone_digits}" if len(phone_digits) == 10 else None,
        postal_code=(p.postal_code or "")[:5] or None,
        member_id=case.coverage.member_id,
    )


@dataclass(frozen=True, slots=True)
class SyntheticEHR:
    resources: tuple[dict[str, Any], ...]
    known_patient_ids: frozenset[str]
    """Synthea ids present in the EHR (the scorer's notion of ``existing``)."""


def _first_with_birth_date(facts: Sequence[PatientFacts]) -> PatientFacts:
    """One document may leave the birth date out on purpose; the chart still has it."""
    return next((f for f in facts if f.birth_date), facts[0])


def build_ehr(cases: Iterable[ReferralCase], *, seed: int = 42) -> SyntheticEHR:
    referrals: dict[str, list[PatientFacts]] = {}
    for case in cases:
        if case.synthea_patient_id:
            referrals.setdefault(case.synthea_patient_id, []).append(facts_from_case(case))
    ordered = sorted(referrals.items())
    all_facts = [_first_with_birth_date(facts) for _, facts in ordered]

    resources: list[dict[str, Any]] = []
    known: set[str] = set()
    for (patient_id, seen), facts in zip(ordered, all_facts, strict=True):
        if not is_withheld(patient_id):
            known.add(patient_id)
            phones = list(dict.fromkeys(f.phone_e164 for f in seen if f.phone_e164))
            resources.append(_patient_resource(patient_id, facts, phones))
            member_ids = dict.fromkeys(f.member_id for f in seen if f.member_id)
            resources.extend(
                _coverage_resource(patient_id, member_id, n)
                for n, member_id in enumerate(member_ids, start=1)
            )
        if facts.birth_date is None:
            continue
        rng = random.Random(f"{seed}:{patient_id}")  # noqa: S311  reproducible synthetic data
        for n in range(LOOKALIKES_PER_PATIENT):
            other = lookalike(rng, facts, all_facts)
            phones = [other.phone_e164] if other.phone_e164 else []
            resources.append(_patient_resource(f"lookalike-{patient_id}-{n}", other, phones))
    return SyntheticEHR(resources=tuple(resources), known_patient_ids=frozenset(known))


class InMemoryEHR:
    """Read-only FHIR adapter over :class:`SyntheticEHR`. Counts queries for the report."""

    name = "synthetic-ehr"

    def __init__(self, ehr: SyntheticEHR) -> None:
        self._patients = [r for r in ehr.resources if r["resourceType"] == "Patient"]
        self._coverages: dict[str, list[dict[str, Any]]] = {}
        for res in ehr.resources:
            if res["resourceType"] == "Coverage":
                ref = res["beneficiary"]["reference"].removeprefix("Patient/")
                self._coverages.setdefault(ref, []).append(res)
        self.queries = 0

    @staticmethod
    def _matches(patient: Mapping[str, Any], params: Mapping[str, str]) -> bool:
        if "birthdate" in params and patient.get("birthDate") != params["birthdate"]:
            return False
        name = (patient.get("name") or [{}])[0]
        if "family" in params and not _fold(name.get("family") or "").startswith(
            _fold(params["family"])
        ):
            return False
        if "given" in params:
            wanted = _fold(params["given"])
            if not any(_fold(g).startswith(wanted) for g in name.get("given") or []):
                return False
        return True

    def search(self, resource_type: str, params: Mapping[str, str]) -> Sequence[dict[str, Any]]:
        if resource_type != "Patient":
            raise ValueError("the synthetic EHR only answers Patient searches")
        self.queries += 1
        limit = int(params.get("_count", SEARCH_PAGE_SIZE))
        found = [p for p in self._patients if self._matches(p, params)][:limit]
        if params.get("_revinclude") == "Coverage:beneficiary":
            found += [c for p in list(found) for c in self._coverages.get(p["id"], [])]
        return found

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult:
        raise NotImplementedError("the eval EHR is read-only")
