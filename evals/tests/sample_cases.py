"""Shared synthetic referral cases for eval tests. Invented values only."""

from __future__ import annotations

import datetime as dt

from faxfhir_core.schemas import Priority, Sex
from faxfhir_evals.ground_truth import (
    CoverageTruth,
    PatientTruth,
    ReferralCase,
    ReferralTruth,
    ReferrerTruth,
)

# Invented values only (555-01xx phones, fictional names and places).
INSURED = ReferralCase(
    case_id="case-t-0001",
    patient=PatientTruth(
        given_name="Aurelia",
        family_name="Quillfeather",
        birth_date=dt.date(1961, 4, 2),
        sex=Sex.FEMALE,
        phone="(413) 555-0142",
        address_line="12 Test Lane Apt 4",
        city="Springfield",
        state="MA",
        postal_code="01103",
    ),
    coverage=CoverageTruth(
        payer_name="Blue Cross",
        payer_id="payer:bcbs",
        member_id="XQZ123456789",
        group_number="11223-344",
    ),
    referrer=ReferrerTruth(
        name="Tobin Marlow, MD",
        npi="1234567893",
        practice="Example Valley Medicine",
        phone="(617) 555-0123",
        fax="(617) 555-0199",
    ),
    referral=ReferralTruth(
        specialty="Cardiology",
        service="Consult",
        reason_text="New onset atrial fibrillation, please evaluate",
        reason_icd10=("I48.91",),
        priority=Priority.URGENT,
    ),
)

UNINSURED = INSURED.model_copy(
    update={
        "case_id": "case-t-0002",
        "coverage": CoverageTruth(
            payer_name=None, payer_id=None, member_id=None, group_number=None
        ),
        "referral": INSURED.referral.model_copy(update={"priority": None}),
    }
)
