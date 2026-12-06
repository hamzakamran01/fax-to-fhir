"""Build a tier of documents: PDF (or HTML) plus exact ground truth per document.

Output layout, under ``<out>/<seed>/<tier>/``::

    <document_id>.pdf          the rendered fax (``.html`` with ``html_only``)
    <document_id>.truth.json   DocumentTruth
    index.jsonl                one line per document: id, layout, pages, sha256

Everything is a pure function of the cases and the seed: rendering twice gives
byte-identical HTML and identical ground truth.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from faxfhir_evals.ground_truth import DocumentTruth, ReferralCase
from faxfhir_evals.render.layouts import Layout, page_truths, pick_style, render_html
from faxfhir_evals.splits import Tier


@dataclass(frozen=True)
class RenderedDocument:
    truth: DocumentTruth
    html: str


def render_document(
    case: ReferralCase, *, document_id: str, tier: Tier, layout: Layout, seed: int
) -> RenderedDocument:
    """One single-referral document. Style choices are seeded by the document id."""
    rng = random.Random(f"{seed}:{document_id}")
    style = pick_style(rng, layout)
    truth = DocumentTruth(
        document_id=document_id,
        tier=tier.value,
        layout=layout.value,
        seed=seed,
        pages=page_truths(case, layout),
        cases=(case,),
    )
    return RenderedDocument(truth=truth, html=render_html(case, layout, style))


def assign_layouts(count: int, seed: int) -> list[Layout]:
    """Spread ``count`` documents evenly over the layouts, in a seeded order."""
    layouts = list(Layout)
    assigned = [layouts[index % len(layouts)] for index in range(count)]
    random.Random(f"{seed}:layouts").shuffle(assigned)
    return assigned


def plan_tier(cases: Sequence[ReferralCase], *, tier: Tier, seed: int) -> list[RenderedDocument]:
    layouts = assign_layouts(len(cases), seed)
    return [
        render_document(
            case,
            document_id=f"doc-{seed}-{tier.value}-{index:04d}",
            tier=tier,
            layout=layout,
            seed=seed,
        )
        for index, (case, layout) in enumerate(zip(cases, layouts, strict=True))
    ]


PdfRenderer = Callable[[str, int], bytes]


def write_tier(
    documents: Sequence[RenderedDocument],
    out_dir: Path,
    *,
    to_pdf: PdfRenderer | None,
) -> Path:
    """Write documents and truth files. ``to_pdf=None`` writes HTML only (no WeasyPrint)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    index_lines: list[str] = []
    for document in documents:
        truth = document.truth
        if to_pdf is None:
            body = document.html.encode("utf-8")
            name = f"{truth.document_id}.html"
        else:
            body = to_pdf(document.html, len(truth.pages))
            name = f"{truth.document_id}.pdf"
        (out_dir / name).write_bytes(body)
        (out_dir / f"{truth.document_id}.truth.json").write_text(
            truth.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        index_lines.append(
            json.dumps(
                {
                    "document_id": truth.document_id,
                    "file": name,
                    "tier": truth.tier,
                    "layout": truth.layout,
                    "pages": len(truth.pages),
                    "case_ids": [case.case_id for case in truth.cases],
                    "sha256": hashlib.sha256(body).hexdigest(),
                },
                sort_keys=True,
            )
        )
    index = out_dir / "index.jsonl"
    index.write_text("\n".join(index_lines) + "\n", encoding="utf-8", newline="\n")
    return index
