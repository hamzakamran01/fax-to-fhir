"""Plan every generated document of the dataset as a :class:`DocumentSpec`.

Cases are drawn in order from one pool, so each case appears in at most one
document and the plan is a pure function of ``(cases, seed)``:

========================  =====  ==========================================
tier                      docs   how
========================  =====  ==========================================
clean                     80     6 layouts, vector PDF
degraded                  120    6 layouts, fax and scan profiles
handwritten (generated)   30     form layouts, handwriting fonts, scan/fax
handwritten (real ink)    30     form layouts, real characters from NIST SD19
real_world_capture        40     6 layouts on photographed sheets of paper (UVDoc)
packets_edge_cases        40     packets, missing fields, non-referrals, junk
========================  =====  ==========================================
"""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from faxfhir_core.schemas import DocType
from faxfhir_evals.ground_truth import CoverageTruth, ReferralCase
from faxfhir_evals.render.handwriting import HANDWRITTEN_LAYOUTS, pick_handwriting
from faxfhir_evals.render.ink import INK_DIR, fill_text, pick_ink
from faxfhir_evals.render.layouts import Layout
from faxfhir_evals.render.photo import SHEETS_DIR
from faxfhir_evals.render.photo import load_index as load_sheet_index
from faxfhir_evals.render.specs import (
    CaptureStyle,
    DocumentSpec,
    Part,
    Profile,
    layout_part,
    single_layout_spec,
)
from faxfhir_evals.splits import Tier

GENERATED_COUNTS: dict[Tier, int] = {
    Tier.CLEAN: 80,
    Tier.DEGRADED: 120,
    Tier.HANDWRITTEN: 30,
    Tier.PACKETS_EDGE_CASES: 40,
}
INK_COUNT = 30
"""Forms filled in with real handwriting (:mod:`faxfhir_evals.render.ink`)."""
INK_LAYOUT = "handwritten:nist_ink"
CAPTURE_COUNTS: dict[Profile, int] = {Profile.PHOTO: 20, Profile.PHOTO_SCAN: 20}
"""Pages on real sheets of paper (:mod:`faxfhir_evals.render.photo`)."""

DEGRADED_PROFILES: dict[Profile, int] = {
    Profile.FAX_FINE: 50,
    Profile.FAX_STANDARD: 30,
    Profile.FAX_HEAVY: 20,
    Profile.SCAN: 20,
}
HANDWRITTEN_PROFILES: dict[Profile, int] = {Profile.SCAN: 15, Profile.FAX_FINE: 15}

FORM_LAYOUTS: tuple[Layout, ...] = (
    Layout.BOXED_FORM,
    Layout.CHECKBOX_FORM,
    Layout.TWO_COLUMN,
    Layout.EHR_PRINTOUT,
)
"""Single-page layouts with a labelled slot per field (blank slots read as blank)."""


class EdgeKind(StrEnum):
    TWO_REFERRALS = "two_referrals"
    """Two patients' referrals in one fax from the same practice."""
    WITH_ATTACHMENTS = "with_attachments"
    """Referral plus insurance card and lab result pages."""
    MISSING_INSURANCE = "missing_insurance"
    """Insured patient, insurance section left blank."""
    MISSING_CRITICAL = "missing_critical"
    """One critical field left blank (DOB, referrer NPI or reason)."""
    WRONG_TYPE = "wrong_type"
    """Not a referral: records request, refill request, prior auth decision, lab result."""
    JUNK = "junk"
    """Fax advertising."""


EDGE_COUNTS: dict[EdgeKind, int] = {
    EdgeKind.TWO_REFERRALS: 8,
    EdgeKind.WITH_ATTACHMENTS: 6,
    EdgeKind.MISSING_INSURANCE: 6,
    EdgeKind.MISSING_CRITICAL: 8,
    EdgeKind.WRONG_TYPE: 8,
    EdgeKind.JUNK: 4,
}
EDGE_PROFILES: tuple[Profile, ...] = (Profile.FAX_FINE, Profile.FAX_FINE, Profile.FAX_STANDARD)

MISSING_CRITICAL_PATHS: tuple[str, ...] = (
    "patient.birth_date",
    "referrer.npi",
    "referral.reason_text",
)
WRONG_TYPE_TEMPLATES: tuple[tuple[str, DocType], ...] = (
    ("records_request", DocType.RECORDS_REQUEST),
    ("refill_request", DocType.REFILL_REQUEST),
    ("prior_auth_decision", DocType.PRIOR_AUTH_DECISION),
    ("lab_result", DocType.LAB_RESULT),
)
MEDICATIONS = ("Lisinopril 10 mg", "Metformin 500 mg", "Atorvastatin 20 mg", "Sertraline 50 mg")
PHARMACIES = ("Elm Street Pharmacy", "Harbor Drug", "Maple Avenue Apothecary")
ADS = (
    ("LOWER YOUR CARD PROCESSING FEES", "Medical offices save up to 40% on merchant fees."),
    ("FREE OFFICE COFFEE TRIAL", "Premium single-serve coffee for your waiting room."),
    ("MEDICAL BILLING AUDIT", "Find missed revenue in your claims in 48 hours."),
)


def cases_needed() -> int:
    """Cases the plan consumes (a two-referral packet takes two)."""
    single = sum(GENERATED_COUNTS.values()) + INK_COUNT + sum(CAPTURE_COUNTS.values())
    return single + EDGE_COUNTS[EdgeKind.TWO_REFERRALS]


@dataclass(frozen=True)
class DatasetPlan:
    seed: int
    documents: tuple[DocumentSpec, ...]


class CasePool:
    """Hands out cases in order; ``take`` may skip ahead but never drops a case."""

    def __init__(self, cases: Iterable[ReferralCase]) -> None:
        self._queue: deque[ReferralCase] = deque(cases)

    def take(self, accept: Callable[[ReferralCase], bool] = lambda _: True) -> ReferralCase:
        for index, case in enumerate(self._queue):
            if accept(case):
                del self._queue[index]
                return case
        raise ValueError("not enough cases for the dataset plan (run generate with more cases)")

    def __len__(self) -> int:
        return len(self._queue)


def spread(counts: dict[Profile, int], rng: random.Random) -> list[Profile]:
    """Exactly ``counts`` of each profile, in seeded order."""
    items = [profile for profile, count in counts.items() for _ in range(count)]
    rng.shuffle(items)
    return items


def cycle_layouts(layouts: Sequence[Layout], count: int, rng: random.Random) -> list[Layout]:
    """Balanced over ``layouts`` (counts differ by at most one), in seeded order."""
    assigned = [layouts[index % len(layouts)] for index in range(count)]
    rng.shuffle(assigned)
    return assigned


def insured(case: ReferralCase) -> bool:
    return case.coverage.member_id is not None


def _doc_id(seed: int, tier: Tier, index: int) -> str:
    return f"doc-{seed}-{tier.value}-{index:04d}"


def blank_field(case: ReferralCase, path: str) -> ReferralCase:
    """Copy of ``case`` with one dotted field set to None."""
    section, name = path.split(".")
    if name == "reason_text":
        updated = case.referral.model_copy(update={"reason_text": None, "reason_icd10": ()})
        return case.model_copy(update={"referral": updated})
    group = getattr(case, section).model_copy(update={name: None})
    return case.model_copy(update={section: group})


def with_ink(spec: DocumentSpec, ink_dir: str, used: Sequence[str]) -> DocumentSpec:
    """``spec`` filled in by one real writer who has every character it needs."""
    text = " ".join(fill_text(page) for page, _ in spec.html_parts())
    return replace(spec, layout=INK_LAYOUT, ink=pick_ink(text, spec.rng("writer"), ink_dir, used))


def plan_dataset(
    cases: Sequence[ReferralCase],
    seed: int,
    ink_dir: str = f"data/{INK_DIR}",
    sheets_dir: str = f"data/{SHEETS_DIR}",
) -> DatasetPlan:
    if len(cases) < cases_needed():
        raise ValueError(f"dataset plan needs {cases_needed()} cases, got {len(cases)}")
    pool = CasePool(cases)
    rng = random.Random(f"{seed}:dataset")
    documents: list[DocumentSpec] = []

    def singles(tier: Tier, layouts: list[Layout], profiles: list[Profile], *, hand: bool) -> None:
        for index, (layout, profile) in enumerate(zip(layouts, profiles, strict=True)):
            document_id = _doc_id(seed, tier, index)
            handwriting = pick_handwriting(random.Random(f"{seed}:{document_id}:hand"))
            documents.append(
                single_layout_spec(
                    pool.take(),
                    document_id=document_id,
                    tier=tier,
                    layout=layout,
                    seed=seed,
                    profile=profile,
                    handwriting=handwriting if hand else None,
                )
            )

    clean = GENERATED_COUNTS[Tier.CLEAN]
    singles(Tier.CLEAN, cycle_layouts(list(Layout), clean, rng), [Profile.NONE] * clean, hand=False)
    degraded = GENERATED_COUNTS[Tier.DEGRADED]
    singles(
        Tier.DEGRADED,
        cycle_layouts(list(Layout), degraded, rng),
        spread(DEGRADED_PROFILES, rng),
        hand=False,
    )
    handwritten = GENERATED_COUNTS[Tier.HANDWRITTEN]
    singles(
        Tier.HANDWRITTEN,
        cycle_layouts(HANDWRITTEN_LAYOUTS, handwritten, rng),
        spread(HANDWRITTEN_PROFILES, rng),
        hand=True,
    )

    ink: list[DocumentSpec] = []
    ink_profiles = spread(HANDWRITTEN_PROFILES, random.Random(f"{seed}:ink"))
    ink_layouts = cycle_layouts(HANDWRITTEN_LAYOUTS, INK_COUNT, rng)
    for offset, (layout, profile) in enumerate(zip(ink_layouts, ink_profiles, strict=True)):
        spec = single_layout_spec(
            pool.take(),
            document_id=_doc_id(seed, Tier.HANDWRITTEN, handwritten + offset),
            tier=Tier.HANDWRITTEN,
            layout=layout,
            seed=seed,
            profile=profile,
        )
        ink.append(with_ink(spec, ink_dir, [s.ink.writer for s in ink if s.ink]))

    captures = plan_captures(pool, seed, sheets_dir, rng)
    documents.extend(plan_edge_cases(pool, seed, rng))
    return DatasetPlan(seed=seed, documents=tuple(documents + ink + captures))


def plan_captures(
    pool: CasePool, seed: int, sheets_dir: str, rng: random.Random
) -> list[DocumentSpec]:
    """Every layout photographed on real sheets of paper, each sheet used once."""
    tier = Tier.REAL_WORLD_CAPTURE
    own = random.Random(f"{seed}:capture")
    profiles = spread(CAPTURE_COUNTS, own)
    sheets = sorted(load_sheet_index()["sheets"])
    own.shuffle(sheets)
    captures: list[DocumentSpec] = []
    for index, layout in enumerate(cycle_layouts(list(Layout), len(profiles), rng)):
        spec = single_layout_spec(
            pool.take(),
            document_id=_doc_id(seed, tier, index),
            tier=tier,
            layout=layout,
            seed=seed,
            profile=profiles[index],
        )
        used = tuple(sheets.pop() for _ in range(spec.page_count))
        captures.append(replace(spec, capture=CaptureStyle(used, sheets_dir)))
    return captures


def plan_edge_cases(pool: CasePool, seed: int, rng: random.Random) -> list[DocumentSpec]:
    tier = Tier.PACKETS_EDGE_CASES
    kinds = [kind for kind, count in EDGE_COUNTS.items() for _ in range(count)]
    rng.shuffle(kinds)
    counters: dict[EdgeKind, int] = dict.fromkeys(EdgeKind, 0)
    specs: list[DocumentSpec] = []
    for index, kind in enumerate(kinds):
        nth = counters[kind]
        counters[kind] += 1
        specs.append(
            _edge_spec(
                kind,
                nth,
                pool=pool,
                document_id=_doc_id(seed, tier, index),
                seed=seed,
                profile=EDGE_PROFILES[index % len(EDGE_PROFILES)],
                rng=rng,
            )
        )
    return specs


def _edge_spec(
    kind: EdgeKind,
    nth: int,
    *,
    pool: CasePool,
    document_id: str,
    seed: int,
    profile: Profile,
    rng: random.Random,
) -> DocumentSpec:
    tier = Tier.PACKETS_EDGE_CASES
    layout = FORM_LAYOUTS[nth % len(FORM_LAYOUTS)]

    def spec(
        parts: Sequence[Part],
        cases: Sequence[ReferralCase],
        expected_missing: tuple[str, ...] = (),
    ) -> DocumentSpec:
        return DocumentSpec(
            document_id=document_id,
            tier=tier,
            layout=f"edge:{kind.value}",
            seed=seed,
            parts=tuple(parts),
            cases=tuple(cases),
            expected_missing=expected_missing,
            profile=profile,
        )

    if kind is EdgeKind.TWO_REFERRALS:
        first = pool.take()
        second = pool.take(lambda c: c.synthea_patient_id != first.synthea_patient_id)
        # Same sending practice for both referrals, as when one office batches its faxes.
        second = second.model_copy(update={"referrer": first.referrer})
        other = FORM_LAYOUTS[(nth + 1) % len(FORM_LAYOUTS)]
        cover = Part(
            "cover_sheet",
            first,
            (DocType.COVER_SHEET,),
            extras={"cover_note": "Two new patient referrals"},
        )
        return spec(
            [cover, layout_part(first, layout), layout_part(second, other)], [first, second]
        )

    if kind is EdgeKind.WITH_ATTACHMENTS:
        case = pool.take(insured)
        parts = [
            layout_part(case, layout),
            Part("insurance_card", case, (DocType.INSURANCE_CARD,)),
            Part("lab_result", case, (DocType.LAB_RESULT,), extras={"labs": lab_rows(rng)}),
        ]
        return spec(parts, [case])

    if kind is EdgeKind.MISSING_INSURANCE:
        case = pool.take(insured)
        blank = CoverageTruth(payer_name=None, payer_id=None, member_id=None, group_number=None)
        case = case.model_copy(update={"coverage": blank})
        return spec([layout_part(case, layout)], [case], ("coverage.member_id",))

    if kind is EdgeKind.MISSING_CRITICAL:
        path = MISSING_CRITICAL_PATHS[nth % len(MISSING_CRITICAL_PATHS)]
        case = blank_field(pool.take(), path)
        return spec([layout_part(case, layout)], [case], (path,))

    if kind is EdgeKind.WRONG_TYPE:
        template, doc_type = WRONG_TYPE_TEMPLATES[nth % len(WRONG_TYPE_TEMPLATES)]
        case = pool.take(insured if template == "prior_auth_decision" else lambda _: True)
        extras = {
            "labs": lab_rows(rng),
            "medication": rng.choice(MEDICATIONS),
            "pharmacy": rng.choice(PHARMACIES),
            "auth_number": f"PA{rng.randrange(10**8, 10**9)}",
            "auth_decision": rng.choice(["APPROVED", "DENIED"]),
        }
        if template == "refill_request":
            extras |= {"sender_name": extras["pharmacy"], "sender_fax": "(617) 555-0178"}
        return spec([Part(template, case, (doc_type,), linked=False, extras=extras)], [])

    # Junk: the case only fills unused template slots; nothing about it is printed.
    headline, body = ADS[nth % len(ADS)]
    extras = {
        "ad_headline": headline,
        "ad_body": body,
        "sender_name": "Office Savings Network",
        "sender_fax": "(888) 555-0157",
    }
    case = pool.take()
    return spec([Part("junk_ad", case, (DocType.JUNK,), linked=False, extras=extras)], [])


LAB_PANEL = (
    ("Sodium", 136, 145, "mmol/L"),
    ("Potassium", 3.5, 5.1, "mmol/L"),
    ("Glucose", 70, 99, "mg/dL"),
    ("Creatinine", 0.6, 1.3, "mg/dL"),
    ("Hemoglobin A1c", 4.0, 5.6, "%"),
    ("TSH", 0.4, 4.0, "mIU/L"),
)


def lab_rows(rng: random.Random) -> list[dict[str, str]]:
    """Plausible synthetic lab values; filler only, never a ground-truth field."""
    rows: list[dict[str, str]] = []
    for test, low, high, units in LAB_PANEL:
        span = high - low
        value = rng.uniform(low - 0.25 * span, high + 0.25 * span)
        flag = "H" if value > high else "L" if value < low else ""
        digits = 0 if isinstance(low, int) and high > 20 else 1
        rows.append(
            {
                "test": test,
                "value": f"{value:.{digits}f}",
                "flag": flag,
                "units": units,
                "range": f"{low}-{high}",
            }
        )
    return rows
