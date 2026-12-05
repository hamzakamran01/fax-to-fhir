"""Build referral cases (ground truth) from Synthea patients and synthetic providers.

A case is the content of one referral, before any layout or degradation. Task
1.9 renders cases into documents; 1.10 degrades them and assembles packets.
"""

from __future__ import annotations

import datetime as dt
import json
import random
from collections.abc import Sequence
from pathlib import Path

from faxfhir_evals.generator.identities import (
    Provider,
    fictional_phone,
    group_number,
    make_providers,
    member_id,
    nppes_stub_records,
)
from faxfhir_evals.generator.reasons import pick_priority, pick_reason
from faxfhir_evals.generator.synthea import SyntheaPatient
from faxfhir_evals.ground_truth import (
    CoverageTruth,
    PatientTruth,
    ReferralCase,
    ReferralTruth,
    ReferrerTruth,
)

REFERENCE_DATE = dt.date(2026, 12, 1)
"""Fixed "today" so ages, and therefore reason choices, do not drift between runs."""


def printed_payer_name(rng: random.Random, name: str, aliases: Sequence[str]) -> str:
    """How a referrer might write the payer: canonical name or a common alias."""
    choice = rng.choice([name, *aliases])
    return choice.upper() if len(choice) <= 5 else choice.title()


def plausible_zip(rng: random.Random, raw: str) -> str:
    """Synthea sometimes emits ``00000``; replace it with a Massachusetts-range ZIP."""
    if raw != "00000":
        return raw
    return f"0{rng.randrange(1001, 2792):04d}"


def build_case(
    rng: random.Random, *, case_id: str, patient: SyntheaPatient, provider: Provider
) -> ReferralCase:
    age = patient.age_on(REFERENCE_DATE)
    reason = pick_reason(rng, age)
    payer = patient.payer
    coverage = CoverageTruth(
        payer_name=printed_payer_name(rng, payer.name, payer.aliases) if payer else None,
        payer_id=payer.id if payer else None,
        member_id=member_id(rng, payer) if payer else None,
        group_number=group_number(rng) if payer and rng.random() < 0.7 else None,
    )
    return ReferralCase(
        case_id=case_id,
        synthea_patient_id=patient.id,
        patient=PatientTruth(
            given_name=patient.given_name,
            family_name=patient.family_name,
            birth_date=patient.birth_date,
            sex=patient.sex,
            phone=fictional_phone(rng),
            address_line=patient.address_line,
            city=patient.city,
            state=patient.state,
            postal_code=plausible_zip(rng, patient.postal_code),
        ),
        coverage=coverage,
        referrer=ReferrerTruth(
            name=provider.display_name,
            npi=provider.npi,
            practice=provider.practice,
            phone=provider.phone,
            fax=provider.fax,
        ),
        referral=ReferralTruth(
            specialty=reason.specialty,
            service=reason.service,
            reason_text=reason.text,
            reason_icd10=reason.icd10,
            priority=pick_priority(rng),
        ),
    )


def build_cases(
    *, seed: int, patients: Sequence[SyntheaPatient], count: int, provider_pool: int = 40
) -> tuple[list[ReferralCase], list[Provider]]:
    """``count`` cases. Patients are used once each while they last, then reused."""
    if not patients:
        raise ValueError("no patients to build cases from")
    rng = random.Random(seed)
    providers = make_providers(rng, provider_pool)
    order = list(patients)
    rng.shuffle(order)
    cases = [
        build_case(
            rng,
            case_id=f"case-{seed}-{index:04d}",
            patient=order[index % len(order)],
            provider=rng.choice(providers),
        )
        for index in range(count)
    ]
    return cases, providers


def write_cases(
    out_dir: Path, cases: Sequence[ReferralCase], providers: Sequence[Provider]
) -> None:
    """``cases.jsonl`` (one case per line) and ``nppes_stub.json`` for the NPI validator stub."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "cases.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            handle.write(case.model_dump_json() + "\n")
    stub = nppes_stub_records(list(providers))
    (out_dir / "nppes_stub.json").write_text(
        json.dumps(stub, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def read_cases(path: Path) -> list[ReferralCase]:
    with path.open(encoding="utf-8") as handle:
        return [ReferralCase.model_validate_json(line) for line in handle if line.strip()]
