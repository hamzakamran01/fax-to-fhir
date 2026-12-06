"""Page classification output and packet splitting (PRD F3).

The model labels every page in one call (it sees the whole packet) and marks
where a new logical document starts. Grouping pages into documents is then a
deterministic function, :func:`split_packet`, so the rules are testable and the
model never decides structure on its own.

Grouping rules:

* A referral form page opens a new referral segment when the model says it
  starts a new document, or when no referral is open.
* Attachments (clinical notes, insurance card, lab result) join the open
  referral. Attachments before any referral wait and join the next referral; if
  none follows, they form their own segment.
* Standalone types (prior auth decision, refill request, records request,
  other) open a segment when they start a new document or the type changes.
* Cover sheets and junk belong to no segment.

Bump :data:`CLASSIFICATION_SCHEMA_VERSION` on any change to the output schema.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from faxfhir_core.schemas import DocType

CLASSIFICATION_SCHEMA_VERSION = "1.0.0"
PROMPT_ID = "classify_page"
PROMPT_VERSION = "v1"

ATTACHMENT_TYPES = frozenset({DocType.CLINICAL_NOTES, DocType.INSURANCE_CARD, DocType.LAB_RESULT})
UNGROUPED_TYPES = frozenset({DocType.COVER_SHEET, DocType.JUNK})


class PageLabel(BaseModel):
    """The model's answer for one page."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    doc_type: DocType
    confidence: float = Field(ge=0.0, le=1.0)
    starts_new_document: bool = Field(
        description="True when this page is the first page of a new logical document"
    )


class PacketClassification(BaseModel):
    """The model's answer for a whole inbound document, one label per page in order."""

    model_config = ConfigDict(extra="forbid")

    pages: list[PageLabel]

    @model_validator(mode="after")
    def _pages_in_order(self) -> Self:
        if [p.page for p in self.pages] != list(range(1, len(self.pages) + 1)):
            raise ValueError("pages must be labeled 1..n in order")
        return self

    def check_page_count(self, expected: int) -> None:
        if len(self.pages) != expected:
            raise ValueError("label count does not match page count")


@dataclass(frozen=True, slots=True)
class Segment:
    """One logical document inside a packet. ``pages`` are 1-based page numbers."""

    number: int
    kind: DocType
    pages: tuple[int, ...]

    @property
    def is_referral(self) -> bool:
        return self.kind is DocType.REFERRAL_FORM


def split_packet(labels: list[PageLabel]) -> tuple[list[Segment], dict[int, int | None]]:
    """Group labeled pages into segments.

    Returns the segments in page order and a map of page number to segment
    number (``None`` for cover sheets and junk).
    """
    groups: list[tuple[DocType, list[int]]] = []
    open_referral: int | None = None  # index into groups
    pending: list[int] = []  # attachment pages waiting for a referral
    last_standalone: int | None = None

    for label in labels:
        kind = label.doc_type
        if kind in UNGROUPED_TYPES:
            continue
        if kind is DocType.REFERRAL_FORM:
            if open_referral is None or label.starts_new_document:
                groups.append((kind, [*pending, label.page]))
                pending = []
                open_referral = len(groups) - 1
            else:
                groups[open_referral][1].append(label.page)
            last_standalone = None
        elif kind in ATTACHMENT_TYPES:
            if open_referral is not None:
                groups[open_referral][1].append(label.page)
            else:
                pending.append(label.page)
        else:
            same = (
                last_standalone is not None
                and groups[last_standalone][0] is kind
                and not label.starts_new_document
            )
            if same and last_standalone is not None:
                groups[last_standalone][1].append(label.page)
            else:
                groups.append((kind, [label.page]))
                last_standalone = len(groups) - 1
            open_referral = None

    if pending:
        groups.append((_attachment_kind(labels, pending), pending))

    ordered = sorted(groups, key=lambda g: min(g[1]))
    segments = [
        Segment(number=i, kind=kind, pages=tuple(sorted(pages)))
        for i, (kind, pages) in enumerate(ordered, start=1)
    ]
    page_map: dict[int, int | None] = {label.page: None for label in labels}
    for seg in segments:
        for page in seg.pages:
            page_map[page] = seg.number
    return segments, page_map


def _attachment_kind(labels: list[PageLabel], pages: list[int]) -> DocType:
    by_page = {label.page: label.doc_type for label in labels}
    return by_page[pages[0]]
