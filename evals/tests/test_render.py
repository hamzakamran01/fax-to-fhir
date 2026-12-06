"""Generator part 2: layouts, print styles, tier planning and the render command."""

from __future__ import annotations

import datetime as dt
import html as html_lib
import random
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from faxfhir_core.schemas import DocType
from faxfhir_evals.ground_truth import DocumentTruth, ReferralCase
from faxfhir_evals.render.handwriting import (
    FONT_DIR,
    HANDWRITING_FONTS,
    font_uri,
    pick_handwriting,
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
from faxfhir_evals.render.specs import single_layout_spec
from faxfhir_evals.splits import Tier

from .sample_cases import INSURED, UNINSURED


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


def test_single_layout_spec_builds_valid_truth() -> None:
    spec = single_layout_spec(
        INSURED, document_id="doc-1-clean-0000", tier=Tier.CLEAN, layout=Layout.LETTER, seed=1
    )
    truth = DocumentTruth.model_validate_json(spec.truth().model_dump_json())
    assert truth.tier == "clean"
    assert truth.layout == "letter"
    assert truth.cases == (INSURED,)
    assert len(truth.pages) == len(PAGE_TYPES[Layout.LETTER])


def test_spec_html_is_deterministic() -> None:
    def make() -> list[tuple[str, int]]:
        return single_layout_spec(
            INSURED, document_id="d", tier=Tier.CLEAN, layout=Layout.TWO_COLUMN, seed=7
        ).html_parts()

    assert make() == make()


def test_handwriting_css_only_restyles_fill_fields() -> None:
    style = pick_handwriting(random.Random(3))
    spec = single_layout_spec(
        INSURED,
        document_id="d",
        tier=Tier.HANDWRITTEN,
        layout=Layout.BOXED_FORM,
        seed=1,
        handwriting=style,
    )
    ((html, _),) = spec.html_parts()
    assert f'font-family: "{style.font.family}"' in html
    assert "@font-face" in html
    assert html.count('class="value fill"') >= 15
    text = visible_text(html)
    assert all(value in text for value in ("Quillfeather", "XQZ123456789", "1234567893"))


def test_every_vendored_font_has_its_licence() -> None:
    for font in HANDWRITING_FONTS:
        path = FONT_DIR / font.path
        assert path.read_bytes()[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true")
        assert (path.parent / "OFL.txt").read_text(encoding="utf-8").startswith("Copyright")
        assert font_uri(font).startswith("file:")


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

    spec = single_layout_spec(INSURED, document_id="d", tier=Tier.CLEAN, layout=layout, seed=1)
    ((html, pages),) = spec.html_parts()
    pdf = html_to_pdf(html, expected_pages=pages)
    assert pdf.startswith(b"%PDF")
