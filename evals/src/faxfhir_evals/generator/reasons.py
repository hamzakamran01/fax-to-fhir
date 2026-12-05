"""Referral reasons: specialty, requested service, free-text reason and ICD-10-CM codes.

Synthea records conditions in SNOMED CT, while referral forms carry ICD-10-CM,
so the generator draws reasons from this curated catalog instead of mapping
codes. Every code is a billable ICD-10-CM code (current fiscal-year code set);
``tests/test_generator.py`` checks the format. Some reasons only fit certain
ages, which keeps the documents clinically plausible.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from faxfhir_core.schemas import Priority


@dataclass(frozen=True, slots=True)
class Reason:
    specialty: str
    service: str
    text: str
    icd10: tuple[str, ...]
    min_age: int = 0
    max_age: int = 120


CATALOG: tuple[Reason, ...] = (
    Reason("Cardiology", "Consult", "New onset atrial fibrillation, please evaluate", ("I48.91",), 30),
    Reason("Cardiology", "Consult", "Chest pain on exertion, rule out angina", ("R07.9",), 25),
    Reason("Cardiology", "Echocardiogram", "Heart failure follow-up, reduced exercise tolerance", ("I50.9",), 40),
    Reason("Cardiology", "Consult", "Uncontrolled hypertension despite two agents", ("I10",), 25),
    Reason("Gastroenterology", "Colonoscopy", "Screening colonoscopy, average risk", ("Z12.11",), 45, 80),
    Reason("Gastroenterology", "Consult", "Chronic reflux not responding to PPI", ("K21.9",), 18),
    Reason("Gastroenterology", "Consult", "Recurrent abdominal pain and bloating", ("R10.9", "K58.9"), 12),
    Reason("Orthopedics", "Consult", "Right knee osteoarthritis, worsening pain", ("M17.11",), 40),
    Reason("Orthopedics", "Consult", "Right shoulder pain after fall", ("M25.511",), 12),
    Reason("Orthopedics", "Physical therapy evaluation", "Low back pain for 8 weeks", ("M54.50",), 18),
    Reason("Endocrinology", "Consult", "Type 2 diabetes, A1c above goal", ("E11.9",), 18),
    Reason("Endocrinology", "Consult", "Hypothyroidism, dose adjustment", ("E03.9",), 12),
    Reason("Neurology", "Consult", "Migraine with increasing frequency", ("G43.909",), 10),
    Reason("Neurology", "Consult", "New daily headache, please evaluate", ("R51.9",), 10),
    Reason("Pulmonology", "Consult", "Asthma poorly controlled on inhaled steroid", ("J45.909",), 5),
    Reason("Pulmonology", "Consult", "COPD with frequent exacerbations", ("J44.9",), 40),
    Reason("Pulmonology", "Sleep study", "Snoring and daytime sleepiness, suspected sleep apnea", ("G47.33",), 18),
    Reason("Dermatology", "Consult", "Plaque psoriasis on elbows and knees", ("L40.0",), 10),
    Reason("Dermatology", "Biopsy", "Changing pigmented lesion on back", ("D48.5",), 18),
    Reason("Nephrology", "Consult", "CKD stage 3, rising creatinine", ("N18.30",), 40),
    Reason("Otolaryngology", "Consult", "Recurrent ear infections", ("H66.90",), 0, 12),
    Reason("Otolaryngology", "Consult", "Chronic tonsillitis, consider tonsillectomy", ("J35.01",), 3, 30),
)  # fmt: skip

PRIORITY_WEIGHTS: tuple[tuple[Priority | None, int], ...] = (
    (Priority.ROUTINE, 70),
    (Priority.URGENT, 18),
    (Priority.STAT, 2),
    (None, 10),  # no priority written on the form
)


def pick_reason(rng: random.Random, age: int) -> Reason:
    fitting = [r for r in CATALOG if r.min_age <= age <= r.max_age]
    return rng.choice(fitting or list(CATALOG))


def pick_priority(rng: random.Random) -> Priority | None:
    options: list[Priority | None] = [option for option, _ in PRIORITY_WEIGHTS]
    weights = [weight for _, weight in PRIORITY_WEIGHTS]
    return rng.choices(options, weights=weights, k=1)[0]
