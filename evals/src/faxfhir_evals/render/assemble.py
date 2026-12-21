"""Write a planned dataset to disk: documents, ground truth, owner kits, manifest."""

from __future__ import annotations

import contextlib
import functools
import hashlib
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from faxfhir_evals.dataset import (
    CHECKSUMS_NAME,
    SPLITS_NAME,
    ManifestEntry,
    Status,
    assign_splits,
    patient_ids,
    write_checksums,
    write_manifest,
    write_splits,
)
from faxfhir_evals.ground_truth import (
    DocumentTruth,
)
from faxfhir_evals.render.build import BuiltDocument, Degrade, HtmlToPdf, build_document
from faxfhir_evals.render.specs import DocumentSpec, single_layout_spec
from faxfhir_evals.render.tiers import DatasetPlan, OwnerItem

Progress = Callable[[str], None]


def write_truth(path: Path, truth: DocumentTruth) -> None:
    path.write_text(truth.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")


def write_dataset(
    plan: DatasetPlan,
    dataset_dir: Path,
    *,
    to_pdf: HtmlToPdf,
    degrade: Degrade,
    progress: Progress | None = None,
    workers: int = 1,
) -> list[ManifestEntry]:
    """Render every generated document and owner kit, then write the manifest.

    With ``workers > 1`` documents are built in worker processes (``to_pdf``
    and ``degrade`` must then be module-level functions). Output does not depend
    on the worker count: every page has its own seed.
    """
    build = functools.partial(build_document, to_pdf=to_pdf, degrade=degrade)
    entries: list[ManifestEntry] = []
    with contextlib.ExitStack() as stack:
        if workers > 1:
            pool = stack.enter_context(ProcessPoolExecutor(max_workers=workers))
            results: Iterator[BuiltDocument] = pool.map(build, plan.documents, chunksize=2)
        else:
            results = map(build, plan.documents)
        for number, (spec, built) in enumerate(zip(plan.documents, results, strict=True), 1):
            entries.append(_write_document(dataset_dir, spec, built))
            if progress and number % 20 == 0:
                progress(f"{number}/{len(plan.documents)} documents")
    for item in plan.owner_items:
        entries.append(write_owner_kit(item, dataset_dir, plan.seed, to_pdf))
    final = assign_splits(entries, plan.seed)
    write_manifest(dataset_dir, final)
    write_splits(dataset_dir / SPLITS_NAME, final)
    write_checksums(dataset_dir / CHECKSUMS_NAME, final)
    return final


def _write_document(dataset_dir: Path, spec: DocumentSpec, built: BuiltDocument) -> ManifestEntry:
    relative = f"{spec.tier.value}/{spec.document_id}.{built.extension}"
    target = dataset_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(built.body)
    truth = spec.truth()
    write_truth(target.parent / f"{spec.document_id}.truth.json", truth)
    return ManifestEntry(
        document_id=spec.document_id,
        tier=spec.tier.value,
        split="",
        smoke=False,
        source="nist_ink" if spec.ink else "generated",
        status=Status.READY.value,
        layout=spec.layout,
        profile=spec.profile.value,
        pages=len(truth.pages),
        case_ids=tuple(c.case_id for c in truth.cases),
        patient_ids=patient_ids(truth),
        file=relative,
        sha256=hashlib.sha256(built.body).hexdigest(),
    )


def write_owner_kit(
    item: OwnerItem, dataset_dir: Path, seed: int, to_pdf: HtmlToPdf
) -> ManifestEntry:
    """Print material and fixed ground truth for one owner document (task 1.11)."""
    kit = dataset_dir / "owner_kit" / item.tier.value
    kit.mkdir(parents=True, exist_ok=True)
    spec = single_layout_spec(
        item.case, document_id=item.document_id, tier=item.tier, layout=item.layout, seed=seed
    )
    truth = spec.truth()
    write_truth(kit / f"{item.document_id}.truth.json", truth)
    pages = len(truth.pages)
    html = spec.html_parts()[0][0]
    (kit / f"{item.document_id}.print.pdf").write_bytes(to_pdf(html, pages))
    return ManifestEntry(
        document_id=item.document_id,
        tier=item.tier.value,
        split="",
        smoke=False,
        source=item.source,
        status=Status.PENDING_OWNER.value,
        layout=item.layout.value,
        profile="owner",
        pages=pages,
        case_ids=(item.case.case_id,),
        patient_ids=patient_ids(truth),
        file=None,
        sha256=None,
    )
