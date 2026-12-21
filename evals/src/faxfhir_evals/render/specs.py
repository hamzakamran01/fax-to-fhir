"""What a generated document is made of, before any rendering.

A :class:`DocumentSpec` lists template parts (each one or more pages), the
referral cases the document really contains (its ground truth), the fields that
are deliberately missing, and how it is finished: handwriting, degradation
profile and output format. Everything here is pure and testable without
WeasyPrint; ``build`` turns a spec into bytes.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from faxfhir_core.schemas import DocType
from faxfhir_evals.ground_truth import DocumentTruth, PageTruth, ReferralCase
from faxfhir_evals.render.handwriting import HandwritingStyle, handwriting_css
from faxfhir_evals.render.ink import InkStyle, ink_html, load_hand
from faxfhir_evals.render.layouts import (
    PAGE_TYPES,
    UNLINKED_PAGE_TYPES,
    Layout,
    PrintStyle,
    build_context,
    pick_style,
    render_template,
)
from faxfhir_evals.splits import Tier


class Profile(StrEnum):
    """How a document is finished after rendering (see ``degrade``)."""

    NONE = "none"
    """Vector PDF straight from the renderer (clean tier)."""
    SCAN = "scan"
    """Light office scan: grayscale image PDF, slight tilt and noise."""
    FAX_FINE = "fax_fine"
    """Fax in fine mode: bilevel G4 TIFF at 204 x 196 dpi with fax artefacts."""
    FAX_STANDARD = "fax_standard"
    """Fax in standard mode: bilevel G4 TIFF at 204 x 98 dpi (half vertical resolution)."""
    FAX_HEAVY = "fax_heavy"
    """Worst case fax: heavy noise, streaks, toner loss, larger skew."""
    PHOTO = "photo"
    """Phone photograph of the printed page with the table around it (see ``photo``)."""
    PHOTO_SCAN = "photo_scan"
    """The same after a phone scanning app: cut out, straightened, light evened out."""


class OutputFormat(StrEnum):
    PDF = "pdf"
    TIFF = "tiff"


PROFILE_FORMAT: dict[Profile, OutputFormat] = {
    Profile.NONE: OutputFormat.PDF,
    Profile.SCAN: OutputFormat.PDF,
    Profile.FAX_FINE: OutputFormat.TIFF,
    Profile.FAX_STANDARD: OutputFormat.TIFF,
    Profile.FAX_HEAVY: OutputFormat.TIFF,
    Profile.PHOTO: OutputFormat.PDF,
    Profile.PHOTO_SCAN: OutputFormat.PDF,
}
CAPTURE_PROFILES = (Profile.PHOTO, Profile.PHOTO_SCAN)


@dataclass(frozen=True)
class CaptureStyle:
    """The real sheets of paper a document is photographed on, one per page."""

    sheets: tuple[str, ...]
    sheets_dir: str


@dataclass(frozen=True)
class Part:
    """One template rendered once; contributes ``len(doc_types)`` pages."""

    template: str
    case: ReferralCase
    """Source of the printed values."""
    doc_types: tuple[DocType, ...]
    linked: bool = True
    """Pages belong to ``case`` in the ground truth (False for non-referral documents)."""
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DocumentSpec:
    document_id: str
    tier: Tier
    layout: str
    """Layout name, or ``packet:<kind>`` / ``edge:<kind>`` for composed documents."""
    seed: int
    parts: tuple[Part, ...]
    cases: tuple[ReferralCase, ...]
    """Referral cases in the ground truth (empty for junk and non-referral faxes)."""
    expected_missing: tuple[str, ...] = ()
    profile: Profile = Profile.NONE
    handwriting: HandwritingStyle | None = None
    """Values in a handwriting font."""
    ink: InkStyle | None = None
    """Values in a real person's handwriting."""
    capture: CaptureStyle | None = None
    """Sheets of paper, for the capture profiles only."""

    @property
    def page_count(self) -> int:
        return sum(len(part.doc_types) for part in self.parts)

    @property
    def output_format(self) -> OutputFormat:
        return PROFILE_FORMAT[self.profile]

    def rng(self, purpose: str) -> random.Random:
        """Independent seeded stream per purpose, so adding one never shifts another."""
        return random.Random(f"{self.seed}:{self.document_id}:{purpose}")

    def style(self) -> PrintStyle:
        try:
            layout = Layout(self.parts[0].template)
        except ValueError:
            layout = Layout.BOXED_FORM
        return pick_style(self.rng("style"), layout)

    def truth(self) -> DocumentTruth:
        truth_ids = {case.case_id for case in self.cases}
        pages: list[PageTruth] = []
        for part in self.parts:
            for doc_type in part.doc_types:
                linked = (
                    part.linked
                    and doc_type not in UNLINKED_PAGE_TYPES
                    and part.case.case_id in truth_ids
                )
                pages.append(
                    PageTruth(
                        page_no=len(pages) + 1,
                        doc_type=doc_type,
                        case_id=part.case.case_id if linked else None,
                    )
                )
        return DocumentTruth(
            document_id=self.document_id,
            tier=self.tier.value,
            layout=self.layout,
            seed=self.seed,
            pages=tuple(pages),
            cases=self.cases,
            expected_missing=self.expected_missing,
        )

    def html_parts(self) -> list[tuple[str, int]]:
        """``(html, page_count)`` per part, with continuous fax page numbering."""
        style = self.style()
        css = handwriting_css(self.handwriting) if self.handwriting else ""
        sender = self.parts[0].case.referrer
        rendered: list[tuple[str, int]] = []
        offset = 0
        for part in self.parts:
            context = build_context(
                part.case,
                style,
                page_offset=offset,
                page_total=self.page_count,
                extra_css=css,
                sender_name=part.extras.get("sender_name", sender.practice),
                sender_fax=part.extras.get("sender_fax", sender.fax),
                extras=part.extras,
            )
            page = render_template(part.template, context)
            if self.ink is not None:
                hand = load_hand(Path(self.ink.ink_dir), self.ink.writer)
                page = ink_html(page, self.ink, hand, self.rng(f"ink-{offset}"))
            rendered.append((page, len(part.doc_types)))
            offset += len(part.doc_types)
        return rendered


def layout_part(case: ReferralCase, layout: Layout) -> Part:
    return Part(template=layout.value, case=case, doc_types=PAGE_TYPES[layout])


def single_layout_spec(
    case: ReferralCase,
    *,
    document_id: str,
    tier: Tier,
    layout: Layout,
    seed: int,
    profile: Profile = Profile.NONE,
    handwriting: HandwritingStyle | None = None,
    expected_missing: tuple[str, ...] = (),
) -> DocumentSpec:
    return DocumentSpec(
        document_id=document_id,
        tier=tier,
        layout=layout.value,
        seed=seed,
        parts=(layout_part(case, layout),),
        cases=(case,),
        expected_missing=expected_missing,
        profile=profile,
        handwriting=handwriting,
    )
