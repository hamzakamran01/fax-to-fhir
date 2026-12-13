"""Rule-based page classification: a :class:`PacketClassification` from OCR words.

Each page gets a score per document type from weighted key phrases (a form
title counts more than a field label). The highest score wins; a page with no
evidence at all is ``other`` with low confidence. Packet splitting stays with
:func:`faxfhir_core.classification.split_packet`; this only decides where a new
document starts: at a change of type, and at every referral page that carries
its own form (several referral labels), so two referrals in one fax become two.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from faxfhir_core.classification import PacketClassification, PageLabel
from faxfhir_core.providers import OCRPage
from faxfhir_core.schemas import DocType

_CUES: dict[DocType, tuple[tuple[str, float], ...]] = {
    DocType.REFERRAL_FORM: (
        (r"referral form", 4),
        (r"referral request", 4),
        (r"referral order", 4),
        (r"consultation request", 4),
        (r"reason for referral", 3),
        (r"i am referring", 3),
        (r"referring provider", 2),
        (r"referred to|refer to", 1),
        (r"\bnpi\b", 1),
        (r"date of birth|\bdob\b", 1),
        (r"icd-?10", 1),
        (r"member id|subscriber id", 0.5),
        (r"specialty", 1),
    ),
    DocType.COVER_SHEET: (
        (r"including cover", 4),
        (r"cover sheet|fax cover", 4),
        (r"confidentiality notice", 2),
        (r"\bpages:", 2),
    ),
    DocType.CLINICAL_NOTES: (
        (r"progress note|office note|clinic note|visit note", 4),
        (r"chief complaint", 3),
        (r"vitals", 2),
        (r"medications:", 1),
        (r"assessment|\bplan:", 1),
        (r"visit date", 1),
    ),
    DocType.INSURANCE_CARD: (
        (r"insurance card", 4),
        (r"copay", 2),
        (r"does not guarantee coverage", 3),
        (r"customer service", 1),
        (r"pharmacy help|rx ?bin", 1),
    ),
    DocType.LAB_RESULT: (
        (r"laboratory report|lab report", 4),
        (r"reference range", 3),
        (r"\bclia\b", 2),
        (r"collected", 1),
        (r"results reviewed", 1),
    ),
    DocType.PRIOR_AUTH_DECISION: (
        (r"prior authorization", 4),
        (r"determination", 3),
        (r"utilization management", 2),
        (r"reference #|reference number", 1),
        (r"medical necessity|peer-to-peer", 2),
    ),
    DocType.REFILL_REQUEST: (
        (r"refill", 4),
        (r"prescriber", 2),
        (r"\bsig:", 2),
        (r"last filled", 2),
    ),
    DocType.RECORDS_REQUEST: (
        (r"request for medical records|records request", 5),
        (r"this is not a referral", 3),
        (r"continuity of care", 1),
    ),
    DocType.JUNK: (
        (r"removed from our fax list|remove from (?:our|this) list", 5),
        (r"call today|call now", 2),
        (r"\boffer\b|special pricing|limited time", 2),
    ),
}

_COMPILED = {
    kind: tuple((re.compile(pattern, re.I), weight) for pattern, weight in cues)
    for kind, cues in _CUES.items()
}

FORM_LABELS = re.compile(r"\bnpi\b|date of birth|\bdob\b|member id|icd-?10|specialty", re.I)
NEW_FORM_LABELS = 3
"""Distinct referral labels a page needs to count as a form of its own."""


def page_scores(text: str) -> dict[DocType, float]:
    return {
        kind: sum(weight for regex, weight in cues if regex.search(text))
        for kind, cues in _COMPILED.items()
    }


def label_page(text: str) -> tuple[DocType, float]:
    scores = page_scores(text)
    kind, best = max(scores.items(), key=lambda item: item[1])
    if best <= 0:
        return DocType.OTHER, 0.3
    runner_up = max((s for k, s in scores.items() if k is not kind), default=0.0)
    margin = (best - runner_up) / best
    return kind, round(min(0.95, 0.55 + 0.4 * margin), 3)


def classify_pages(pages: Sequence[OCRPage]) -> PacketClassification:
    """One label per page, in order."""
    labels: list[PageLabel] = []
    previous: DocType | None = None
    for page in sorted(pages, key=lambda p: p.page):
        text = " ".join(w.text for w in page.words)
        kind, confidence = label_page(text)
        own_form = (
            kind is DocType.REFERRAL_FORM
            and len({m.group(0).lower() for m in FORM_LABELS.finditer(text)}) >= NEW_FORM_LABELS
        )
        starts = previous is None or kind is not previous or own_form
        labels.append(
            PageLabel(
                page=page.page, doc_type=kind, confidence=confidence, starts_new_document=starts
            )
        )
        previous = kind
    return PacketClassification(pages=labels)
