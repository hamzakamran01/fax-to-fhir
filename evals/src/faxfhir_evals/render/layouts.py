"""Six referral layouts rendered from one ground-truth case.

Every printed value comes from the :class:`ReferralCase`, so the ground truth
stays exact. What varies per document is presentation only: date format, name
order, sex notation and the fax header. A field that is ``None`` in the truth
is left blank on forms and omitted from prose; the literal ``None`` never
reaches the page (see ``_finalize``).
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

from faxfhir_core.schemas import DocType, Priority, Sex
from faxfhir_evals.generator.reasons import CATALOG
from faxfhir_evals.generator.synthea import REFERENCE_DATE
from faxfhir_evals.ground_truth import PageTruth, ReferralCase

TEMPLATE_DIR = Path(__file__).parent / "templates"

RECEIVING_CLINIC = "Riverbend Specialty Clinic"
RECEIVING_FAX = "(413) 555-0100"
"""Fictional intake fax (555-01xx is reserved for fiction)."""


class Layout(StrEnum):
    BOXED_FORM = "boxed_form"
    LETTER = "letter"
    EHR_PRINTOUT = "ehr_printout"
    CHECKBOX_FORM = "checkbox_form"
    TWO_COLUMN = "two_column"
    COVER_FORM_NOTES = "cover_form_notes"


PAGE_TYPES: dict[Layout, tuple[DocType, ...]] = {
    Layout.BOXED_FORM: (DocType.REFERRAL_FORM,),
    Layout.LETTER: (DocType.REFERRAL_FORM,),
    Layout.EHR_PRINTOUT: (DocType.REFERRAL_FORM,),
    Layout.CHECKBOX_FORM: (DocType.REFERRAL_FORM,),
    Layout.TWO_COLUMN: (DocType.REFERRAL_FORM,),
    Layout.COVER_FORM_NOTES: (DocType.COVER_SHEET, DocType.REFERRAL_FORM, DocType.CLINICAL_NOTES),
}

UNLINKED_PAGE_TYPES = frozenset({DocType.COVER_SHEET, DocType.JUNK})
"""Pages that belong to no referral case (``PageTruth.case_id`` is None)."""

SPECIALTIES: tuple[str, ...] = tuple(sorted({reason.specialty for reason in CATALOG}))

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class DateStyle(StrEnum):
    US = "us"
    """03/27/1987, the common US form."""
    ISO = "iso"
    """1987-03-27, typical of EHR exports."""
    LONG = "long"
    """Mar 27, 1987, typical of letters."""


def format_date(value: dt.date, style: DateStyle) -> str:
    if style is DateStyle.US:
        return f"{value.month:02d}/{value.day:02d}/{value.year}"
    if style is DateStyle.ISO:
        return value.isoformat()
    return f"{MONTHS[value.month - 1]} {value.day}, {value.year}"


SEX_SHORT = {Sex.MALE: "M", Sex.FEMALE: "F", Sex.OTHER: "X", Sex.UNKNOWN: "U"}
SEX_LONG = {Sex.MALE: "Male", Sex.FEMALE: "Female", Sex.OTHER: "Other", Sex.UNKNOWN: "Unknown"}
PRIORITY_LABEL = {Priority.ROUTINE: "Routine", Priority.URGENT: "Urgent", Priority.STAT: "STAT"}


@dataclass(frozen=True)
class PrintStyle:
    date_style: DateStyle
    family_first: bool
    """``Family, Given`` instead of ``Given Family`` in name fields."""
    short_sex: bool
    sent_at: dt.datetime
    """Timestamp printed in the fax header (fixed per document, never "now")."""
    vitals: str
    """Filler for clinical notes pages; not a ground-truth field."""


def pick_style(rng: random.Random, layout: Layout) -> PrintStyle:
    """Seeded presentation choices. Letters favour long dates, EHR exports ISO dates."""
    if layout is Layout.LETTER:
        date_style = rng.choice([DateStyle.LONG, DateStyle.LONG, DateStyle.US])
    elif layout is Layout.EHR_PRINTOUT:
        date_style = rng.choice([DateStyle.ISO, DateStyle.ISO, DateStyle.US])
    else:
        date_style = rng.choice([DateStyle.US, DateStyle.US, DateStyle.ISO])
    minutes = rng.randrange(7 * 60, 18 * 60)
    sent_at = dt.datetime.combine(REFERENCE_DATE, dt.time(minutes // 60, minutes % 60), dt.UTC)
    vitals = (
        f"BP {rng.randrange(104, 150)}/{rng.randrange(62, 94)}, "
        f"HR {rng.randrange(58, 102)}, Temp {rng.randrange(970, 994) / 10:.1f} F, "
        f"SpO2 {rng.randrange(94, 100)}%"
    )
    return PrintStyle(
        date_style=date_style,
        family_first=rng.random() < 0.5,
        short_sex=rng.random() < 0.6,
        sent_at=sent_at,
        vitals=vitals,
    )


def page_truths(case: ReferralCase, layout: Layout) -> tuple[PageTruth, ...]:
    return tuple(
        PageTruth(
            page_no=index,
            doc_type=doc_type,
            case_id=None if doc_type in UNLINKED_PAGE_TYPES else case.case_id,
        )
        for index, doc_type in enumerate(PAGE_TYPES[layout], start=1)
    )


def _finalize(value: object) -> object:
    return "" if value is None else value


def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(["html", "j2"]),
        undefined=StrictUndefined,
        finalize=_finalize,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )


_ENV = _environment()


def build_context(
    case: ReferralCase,
    style: PrintStyle,
    *,
    page_offset: int = 0,
    page_total: int = 1,
    extra_css: str = "",
    sender_name: str | None = None,
    sender_fax: str | None = None,
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Template variables. Every value is a printable string or None.

    ``page_offset`` and ``page_total`` number the fax header across a document
    built from several parts. The sender defaults to the referring practice.
    ``extras`` adds page-specific filler (lab values, an advert) that is never
    a ground-truth field.
    """
    p, c, r, ref = case.patient, case.coverage, case.referrer, case.referral

    def date(value: dt.date | None) -> str | None:
        return None if value is None else format_date(value, style.date_style)

    given, family = p.given_name or "", p.family_name or ""
    display_name: str | None
    if style.family_first and given and family:
        display_name = f"{family}, {given}"
    else:
        display_name = " ".join(part for part in (given, family) if part) or None
    sex = None
    if p.sex is not None:
        sex = SEX_SHORT[p.sex] if style.short_sex else SEX_LONG[p.sex]
    age = None
    if p.birth_date is not None:
        birthday_passed = (REFERENCE_DATE.month, REFERENCE_DATE.day) >= (
            p.birth_date.month,
            p.birth_date.day,
        )
        age = REFERENCE_DATE.year - p.birth_date.year - (0 if birthday_passed else 1)
    city_line = None
    if p.city or p.state or p.postal_code:
        city_state = ", ".join(part for part in (p.city, p.state) if part)
        city_line = " ".join(part for part in (city_state, p.postal_code) if part)
    return (extras or {}) | {
        "page_offset": page_offset,
        "page_total": page_total,
        "extra_css": Markup(extra_css),  # noqa: S704 (generator-owned CSS, never case data)
        "sender_name": sender_name if sender_name is not None else r.practice,
        "sender_fax": sender_fax if sender_fax is not None else r.fax,
        "sent_at": f"{format_date(style.sent_at.date(), DateStyle.US)} {style.sent_at:%H:%M}",
        "form_date": date(REFERENCE_DATE),
        "to_clinic": RECEIVING_CLINIC,
        "to_fax": RECEIVING_FAX,
        "specialties": SPECIALTIES,
        "vitals": style.vitals,
        "patient": {
            "display_name": display_name,
            "given_name": p.given_name,
            "family_name": p.family_name,
            "full_name": " ".join(part for part in (given, family) if part) or None,
            "birth_date": date(p.birth_date),
            "age": age,
            "sex": sex,
            "sex_long": SEX_LONG[p.sex] if p.sex is not None else None,
            "phone": p.phone,
            "address_line": p.address_line,
            "city": p.city,
            "state": p.state,
            "postal_code": p.postal_code,
            "city_line": city_line,
        },
        "coverage": {
            "payer_name": c.payer_name,
            "member_id": c.member_id,
            "group_number": c.group_number,
        },
        "referrer": {
            "name": r.name,
            "npi": r.npi,
            "practice": r.practice,
            "phone": r.phone,
            "fax": r.fax,
        },
        "referral": {
            "specialty": ref.specialty,
            "service": ref.service,
            "reason_text": ref.reason_text,
            "icd10": ", ".join(ref.reason_icd10) or None,
            "priority": PRIORITY_LABEL[ref.priority] if ref.priority is not None else None,
        },
    }


def render_template(name: str, context: dict[str, Any]) -> str:
    """Render ``templates/<name>.html.j2`` with a context from :func:`build_context`."""
    return _ENV.get_template(f"{name}.html.j2").render(context)


def render_html(
    case: ReferralCase, layout: Layout, style: PrintStyle, *, extra_css: str = ""
) -> str:
    """A whole single-referral document in one of the six layouts."""
    context = build_context(case, style, page_total=len(PAGE_TYPES[layout]), extra_css=extra_css)
    return render_template(layout.value, context)
