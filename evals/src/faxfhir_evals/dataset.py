"""Dataset assembly: manifest, splits, owner kits and the labeling helper.

Layout under ``data/docs/<seed>/``::

    <tier>/<document_id>.(pdf|tiff)       the document
    <tier>/<document_id>.truth.json       exact ground truth
    manifest.jsonl                        one entry per document (all 340)
    owner_kit/real_world_capture/...      print-ready pages (task 1.11)

**Splits.** All documents of one patient share a split, so a patient seen while
tuning never reappears in the held-out set. Groups are assigned greedily in a
seeded order towards :data:`SPLIT_TARGET_COUNTS`, per tier. The smoke split is
40 generated dev documents, stratified by tier.

The manifest is fixed when the dataset is planned. Owner documents start as
``pending_owner`` and become ``ready`` through :func:`attach_capture`.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path

from faxfhir_evals.ground_truth import DocumentTruth
from faxfhir_evals.splits import SPLIT_TARGET_COUNTS, Split, assert_split_allowed

MANIFEST_NAME = "manifest.jsonl"
SPLITS_NAME = "splits.json"
"""Document id to split only (no case data); committed as ``evals/splits/seed-<n>.json``."""
CHECKSUMS_NAME = "checksums.json"
"""Document id to sha256; committed as ``evals/splits/seed-<n>.sha256.json``."""
SMOKE_SIZE = SPLIT_TARGET_COUNTS[Split.SMOKE]
CAPTURE_SUFFIXES = {".pdf": "pdf", ".tif": "tiff", ".tiff": "tiff"}


class Status(StrEnum):
    READY = "ready"
    PENDING_OWNER = "pending_owner"


REBUILT_SOURCES = ("generated", "nist_ink")
"""Documents anyone can rebuild byte for byte, so their checksums are committed."""


@dataclass(frozen=True)
class ManifestEntry:
    document_id: str
    tier: str
    split: str
    """``dev`` or ``held_out``; smoke documents are a subset of dev."""
    smoke: bool
    source: str
    """``generated``, ``nist_ink`` (real handwriting) or ``owner_capture``."""
    status: str
    layout: str
    profile: str
    pages: int
    case_ids: tuple[str, ...]
    patient_ids: tuple[str, ...]
    file: str | None
    """Path relative to the dataset directory; None until an owner capture is attached."""
    sha256: str | None

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, line: str) -> ManifestEntry:
        raw = json.loads(line)
        raw["case_ids"] = tuple(raw["case_ids"])
        raw["patient_ids"] = tuple(raw["patient_ids"])
        return cls(**raw)


def patient_ids(truth: DocumentTruth) -> tuple[str, ...]:
    return tuple(sorted({c.synthea_patient_id for c in truth.cases if c.synthea_patient_id}))


# ------------------------------------------------------------------ splits


def _groups(entries: Sequence[ManifestEntry]) -> list[list[int]]:
    """Indices of entries connected through a shared patient (union-find)."""
    parent = list(range(len(entries)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_seen: dict[str, int] = {}
    for index, entry in enumerate(entries):
        for patient in entry.patient_ids:
            if patient in first_seen:
                parent[find(index)] = find(first_seen[patient])
            else:
                first_seen[patient] = index
    groups: dict[int, list[int]] = defaultdict(list)
    for index in range(len(entries)):
        groups[find(index)].append(index)
    return sorted(groups.values(), key=lambda g: entries[g[0]].document_id)


def assign_splits(entries: Sequence[ManifestEntry], seed: int) -> list[ManifestEntry]:
    """Patient-grouped dev / held-out split and a tier-stratified smoke subset."""
    total = len(entries)
    held_share = SPLIT_TARGET_COUNTS[Split.HELD_OUT] / (
        SPLIT_TARGET_COUNTS[Split.HELD_OUT] + SPLIT_TARGET_COUNTS[Split.DEV]
    )
    held_target = round(total * held_share)
    tier_totals = Counter(entry.tier for entry in entries)
    tier_targets = {tier: round(count * held_share) for tier, count in tier_totals.items()}

    groups = _groups(entries)
    random.Random(f"{seed}:splits").shuffle(groups)
    held: set[int] = set()
    held_by_tier: Counter[str] = Counter()
    for group in groups:
        if len(held) + len(group) > held_target:
            continue
        need = Counter(entries[i].tier for i in group)
        if all(held_by_tier[tier] + n <= tier_targets[tier] for tier, n in need.items()):
            held.update(group)
            held_by_tier.update(need)

    split_entries = [
        replace(entry, split=(Split.HELD_OUT if i in held else Split.DEV).value, smoke=False)
        for i, entry in enumerate(entries)
    ]
    return _pick_smoke(split_entries, seed)


def _pick_smoke(entries: list[ManifestEntry], seed: int) -> list[ManifestEntry]:
    """``SMOKE_SIZE`` generated dev documents, proportional to each tier (largest remainder)."""
    pool = [e for e in entries if e.split == Split.DEV.value and e.source == "generated"]
    by_tier: dict[str, list[ManifestEntry]] = defaultdict(list)
    for entry in pool:
        by_tier[entry.tier].append(entry)
    size = min(SMOKE_SIZE, len(pool))
    quotas = {t: size * len(items) / len(pool) for t, items in by_tier.items()} if pool else {}
    counts = {t: int(q) for t, q in quotas.items()}
    by_remainder = sorted(quotas, key=lambda t: (quotas[t] - counts[t], t), reverse=True)
    for tier in by_remainder[: size - sum(counts.values())]:
        counts[tier] += 1
    rng = random.Random(f"{seed}:smoke")
    chosen: set[str] = set()
    for tier in sorted(by_tier):
        ids = sorted(e.document_id for e in by_tier[tier])
        chosen.update(rng.sample(ids, counts[tier]))
    return [replace(e, smoke=e.document_id in chosen) for e in entries]


# ------------------------------------------------------------------ manifest io


def write_manifest(dataset_dir: Path, entries: Sequence[ManifestEntry]) -> Path:
    path = dataset_dir / MANIFEST_NAME
    ordered = sorted(entries, key=lambda e: e.document_id)
    path.write_text("".join(e.to_json() + "\n" for e in ordered), encoding="utf-8", newline="\n")
    return path


def split_map(entries: Sequence[ManifestEntry]) -> dict[str, dict[str, object]]:
    return {
        e.document_id: {"tier": e.tier, "split": e.split, "smoke": e.smoke}
        for e in sorted(entries, key=lambda e: e.document_id)
    }


def write_splits(path: Path, entries: Sequence[ManifestEntry]) -> Path:
    path.write_text(
        json.dumps(split_map(entries), indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


class SplitMismatchError(RuntimeError):
    """The dataset on disk disagrees with the committed split assignment."""


def check_splits(entries: Sequence[ManifestEntry], committed: Path) -> None:
    """Refuse to evaluate a dataset whose splits differ from the committed file."""
    expected = json.loads(committed.read_text(encoding="utf-8"))
    actual = split_map(entries)
    if actual != expected:
        ids = sorted(set(actual) | set(expected))
        differing = [i for i in ids if actual.get(i) != expected.get(i)][:5]
        raise SplitMismatchError(f"split assignment differs from {committed}: {differing}")


class DatasetDriftError(RuntimeError):
    """The documents on disk are not the ones the committed checksums describe."""


def checksums(entries: Sequence[ManifestEntry]) -> dict[str, str]:
    """Document id to sha256, generated documents only (owner captures arrive later)."""
    return {
        e.document_id: e.sha256
        for e in sorted(entries, key=lambda e: e.document_id)
        if e.source in REBUILT_SOURCES and e.sha256 is not None
    }


def write_checksums(path: Path, entries: Sequence[ManifestEntry]) -> Path:
    path.write_text(
        json.dumps(checksums(entries), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def check_checksums(dataset_dir: Path, entries: Sequence[ManifestEntry], committed: Path) -> None:
    """Hash the files themselves, so a stale render cannot hide behind a fresh manifest."""
    expected = json.loads(committed.read_text(encoding="utf-8"))
    differing = [
        e.document_id
        for e in entries
        if e.source in REBUILT_SOURCES
        and e.file is not None
        and hashlib.sha256((dataset_dir / e.file).read_bytes()).hexdigest()
        != expected.get(e.document_id)
    ]
    if differing:
        raise DatasetDriftError(
            f"{len(differing)} of {len(entries)} documents differ from {committed}: "
            f"{differing[:5]}. Rebuild the dataset (just data-build)"
        )


def read_manifest(dataset_dir: Path) -> list[ManifestEntry]:
    path = dataset_dir / MANIFEST_NAME
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ManifestEntry.from_json(line) for line in lines if line.strip()]


def select(
    entries: Sequence[ManifestEntry], split: Split, *, release: bool, source: str | None = None
) -> list[ManifestEntry]:
    """Ready documents of a split, optionally of one source. Held-out needs a release run."""
    assert_split_allowed(split, release=release)
    if split is Split.SMOKE:
        chosen = [e for e in entries if e.smoke]
    else:
        chosen = [e for e in entries if e.split == split.value]
    ready = [e for e in chosen if e.status == Status.READY.value]
    return [e for e in ready if source in (None, e.source)]


def summary(entries: Sequence[ManifestEntry]) -> dict[str, object]:
    return {
        "documents": len(entries),
        "by_tier": dict(sorted(Counter(e.tier for e in entries).items())),
        "by_split": dict(sorted(Counter(e.split for e in entries).items())),
        "smoke": sum(e.smoke for e in entries),
        "pending_owner": sum(e.status == Status.PENDING_OWNER.value for e in entries),
    }


# ------------------------------------------------------------------ labeling helper


class AttachError(ValueError):
    """The capture cannot be attached (unknown id, not an owner document, bad file)."""


def attach_capture(dataset_dir: Path, document_id: str, capture: Path) -> ManifestEntry:
    """Register an owner's scan or photo (as PDF or TIFF) for a pending document.

    Copies the file next to its ground truth, records its sha256 and marks the
    manifest entry ready. Re-attaching replaces the previous capture.
    """
    extension = CAPTURE_SUFFIXES.get(capture.suffix.lower())
    if extension is None:
        raise AttachError("capture must be a PDF or TIFF (export phone photos as PDF)")
    entries = read_manifest(dataset_dir)
    index = next((i for i, e in enumerate(entries) if e.document_id == document_id), None)
    if index is None:
        raise AttachError(f"unknown document id {document_id}")
    entry = entries[index]
    if entry.source in REBUILT_SOURCES:
        raise AttachError(f"{document_id} is generated, not an owner document")
    body = capture.read_bytes()
    if not body.startswith((b"%PDF", b"II*\x00", b"MM\x00*")):
        raise AttachError("file content is not a PDF or TIFF")
    relative = f"{entry.tier}/{document_id}.{extension}"
    target = dataset_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    for old in target.parent.glob(f"{document_id}.*"):
        if not old.name.endswith(".truth.json"):
            old.unlink()
    shutil.copyfile(capture, target)
    kit_truth = dataset_dir / "owner_kit" / entry.tier / f"{document_id}.truth.json"
    shutil.copyfile(kit_truth, target.parent / f"{document_id}.truth.json")
    entries[index] = replace(
        entry,
        status=Status.READY.value,
        file=relative,
        sha256=hashlib.sha256(body).hexdigest(),
    )
    write_manifest(dataset_dir, entries)
    return entries[index]
