"""Generator part 2: layouts, print styles, tier planning and the render command."""

from __future__ import annotations

import datetime as dt
import hashlib
import html as html_lib
import json
import random
import re
import tempfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

from faxfhir_core.schemas import DocType, Priority, Sex
from faxfhir_evals.cli import main
from faxfhir_evals.ground_truth import (
    CoverageTruth,
    DocumentTruth,
    PatientTruth,
    ReferralCase,
    ReferralTruth,
    ReferrerTruth,
)
from faxfhir_evals.render.layouts import (
    PAGE_TYPES,
    SEX_LONG,
    SEX_SHORT,
    DateStyle,
    Layout,
    PrintStyle,
    format_date,
    page_truths,
    pick_style,
    render_html,
)
from faxfhir_evals.render.tiers import assign_layouts, plan_tier, render_document, write_tier
from faxfhir_evals.splits import Tier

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


@pytest.fixture
def workdir() -> Iterator[Path]:
    """A temporary directory (workdir is not writable on every developer machine)."""
    with tempfile.TemporaryDirectory() as name:
        yield Path(name)


def visible_text(html: str) -> str:
    """Rendered text without tags, styles or entity escapes, whitespace collapsed."""
    body = re.sub(r"<style.*?</style>", " ", html, flags=re.DOTALL)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", body))
    return re.sub(r"\s+", " ", text)


def printed_values(case: ReferralCase, style: PrintStyle) -> list[str]:
    """How each ground-truth value must appear on the page for this style."""
    p, c, r, ref = case.patient, case.coverage, case.referrer, case.referral
    assert p.birth_date is not None
    assert p.sex is not None
    sex = SEX_SHORT[p.sex] if style.short_sex else SEX_LONG[p.sex]
    values = [
        p.given_name,
        p.family_name,
        format_date(p.birth_date, style.date_style),
        sex,
        p.phone,
        p.address_line,
        p.city,
        p.state,
        p.postal_code,
        c.payer_name,
        c.member_id,
        c.group_number,
        r.name,
        r.npi,
        r.practice,
        r.phone,
        r.fax,
        ref.specialty,
        ref.reason_text,
        *ref.reason_icd10,
    ]
    return [value for value in values if value is not None]


@pytest.mark.parametrize("layout", list(Layout))
@pytest.mark.parametrize("case", [INSURED, UNINSURED], ids=["insured", "uninsured"])
def test_every_truth_value_is_printed(layout: Layout, case: ReferralCase) -> None:
    for seed in range(8):  # covers every date style, name order and sex notation
        style = pick_style(random.Random(seed), layout)
        text = visible_text(render_html(case, layout, style))
        missing = [value for value in printed_values(case, style) if value not in text]
        assert not missing, f"{layout} seed {seed} is missing {missing}"
        assert "None" not in text


@pytest.mark.parametrize("layout", list(Layout))
def test_priority_is_printed_only_when_explicit(layout: Layout) -> None:
    style = pick_style(random.Random(0), layout)
    assert "urgent" in visible_text(render_html(INSURED, layout, style)).lower()
    text = visible_text(render_html(UNINSURED, layout, style)).lower()
    if layout is Layout.CHECKBOX_FORM:
        # Options are listed but none is ticked.
        assert "☒" not in text.split("patient")[0]
    else:
        assert not {"urgent", "routine", "stat"} & set(re.findall(r"[a-z]+", text))


@pytest.mark.parametrize("layout", list(Layout))
def test_uninsured_case_prints_no_payer(layout: Layout) -> None:
    text = visible_text(render_html(UNINSURED, layout, pick_style(random.Random(1), layout)))
    assert "Blue Cross" not in text
    assert "XQZ123456789" not in text


def test_checkbox_form_ticks_only_the_requested_specialty() -> None:
    html = render_html(
        INSURED, Layout.CHECKBOX_FORM, pick_style(random.Random(0), Layout.CHECKBOX_FORM)
    )
    ticked = re.findall(r"&#9746;</span> (\w+)", html)
    assert ticked == ["Urgent", "Cardiology"]


def test_format_date_styles() -> None:
    day = dt.date(1987, 3, 7)
    assert format_date(day, DateStyle.US) == "03/07/1987"
    assert format_date(day, DateStyle.ISO) == "1987-03-07"
    assert format_date(day, DateStyle.LONG) == "Mar 7, 1987"


def test_style_is_seeded_and_never_uses_the_clock() -> None:
    first = pick_style(random.Random(5), Layout.LETTER)
    assert first == pick_style(random.Random(5), Layout.LETTER)
    assert first.sent_at.date() == dt.date(2026, 12, 1)


def test_page_truths_link_cover_pages_to_no_case() -> None:
    pages = page_truths(INSURED, Layout.COVER_FORM_NOTES)
    assert [p.doc_type for p in pages] == [
        DocType.COVER_SHEET,
        DocType.REFERRAL_FORM,
        DocType.CLINICAL_NOTES,
    ]
    assert [p.case_id for p in pages] == [None, INSURED.case_id, INSURED.case_id]


def test_fax_header_numbers_every_page() -> None:
    style = pick_style(random.Random(0), Layout.COVER_FORM_NOTES)
    text = visible_text(render_html(INSURED, Layout.COVER_FORM_NOTES, style))
    assert all(f"P.{n}/3" in text for n in (1, 2, 3))


def test_render_document_builds_valid_truth() -> None:
    doc = render_document(
        INSURED, document_id="doc-1-clean-0000", tier=Tier.CLEAN, layout=Layout.LETTER, seed=1
    )
    truth = DocumentTruth.model_validate_json(doc.truth.model_dump_json())
    assert truth.tier == "clean"
    assert truth.layout == "letter"
    assert truth.cases == (INSURED,)
    assert len(truth.pages) == len(PAGE_TYPES[Layout.LETTER])


def test_assign_layouts_is_balanced_and_seeded() -> None:
    assigned = assign_layouts(80, seed=42)
    counts = Counter(assigned)
    assert set(counts) == set(Layout)
    assert max(counts.values()) - min(counts.values()) <= 1
    assert assigned == assign_layouts(80, seed=42)
    assert assigned != assign_layouts(80, seed=43)


def test_plan_tier_is_deterministic() -> None:
    cases = [INSURED.model_copy(update={"case_id": f"case-t-{i:04d}"}) for i in range(12)]
    first = plan_tier(cases, tier=Tier.CLEAN, seed=7)
    second = plan_tier(cases, tier=Tier.CLEAN, seed=7)
    assert [d.html for d in first] == [d.html for d in second]
    assert [d.truth for d in first] == [d.truth for d in second]
    assert len({d.truth.document_id for d in first}) == 12


def test_write_tier_html_only(workdir: Path) -> None:
    documents = plan_tier([INSURED, UNINSURED], tier=Tier.CLEAN, seed=3)
    index = write_tier(documents, workdir, to_pdf=None)
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
    assert [row["case_ids"] for row in rows] == [[INSURED.case_id], [UNINSURED.case_id]]
    for row in rows:
        body = (workdir / row["file"]).read_bytes()
        assert hashlib.sha256(body).hexdigest() == row["sha256"]
        truth = DocumentTruth.model_validate_json(
            (workdir / f"{row['document_id']}.truth.json").read_text(encoding="utf-8")
        )
        assert len(truth.pages) == row["pages"]


def test_write_tier_passes_expected_page_count_to_renderer(workdir: Path) -> None:
    calls: list[int] = []

    def fake_pdf(html: str, pages: int) -> bytes:
        calls.append(pages)
        return b"%PDF-fake"

    documents = [
        render_document(INSURED, document_id=f"d{i}", tier=Tier.CLEAN, layout=layout, seed=1)
        for i, layout in enumerate(Layout)
    ]
    write_tier(documents, workdir, to_pdf=fake_pdf)
    assert calls == [len(PAGE_TYPES[layout]) for layout in Layout]
    assert (workdir / "d0.pdf").read_bytes() == b"%PDF-fake"


def test_render_command_html_only(workdir: Path) -> None:
    cases_file = workdir / "cases.jsonl"
    cases_file.write_text(
        "\n".join(c.model_dump_json() for c in (INSURED, UNINSURED)) + "\n", encoding="utf-8"
    )
    code = main(
        [
            "render",
            "--seed", "9",
            "--count", "2",
            "--cases-file", str(cases_file),
            "--out", str(workdir),
            "--html-only",
        ]
    )  # fmt: skip
    assert code == 0
    produced = sorted(p.name for p in (workdir / "docs" / "9" / "clean").glob("*.html"))
    assert produced == ["doc-9-clean-0000.html", "doc-9-clean-0001.html"]


def test_render_command_fails_when_cases_run_short(workdir: Path) -> None:
    cases_file = workdir / "cases.jsonl"
    cases_file.write_text(INSURED.model_dump_json() + "\n", encoding="utf-8")
    code = main(["render", "--count", "5", "--cases-file", str(cases_file), "--out", str(workdir)])
    assert code == 1


def _weasyprint_available() -> bool:
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


@pytest.mark.skipif(not _weasyprint_available(), reason="WeasyPrint needs Pango (generator image)")
@pytest.mark.parametrize("layout", list(Layout))
def test_pdf_page_count_matches_truth(layout: Layout) -> None:
    from faxfhir_evals.render.pdf import html_to_pdf

    doc = render_document(INSURED, document_id="d", tier=Tier.CLEAN, layout=layout, seed=1)
    pdf = html_to_pdf(doc.html, expected_pages=len(doc.truth.pages))
    assert pdf.startswith(b"%PDF")
