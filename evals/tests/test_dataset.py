"""Generator part 3: dataset plan, edge cases, build pipeline, splits, manifest, attach."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import tempfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image

from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, DocType
from faxfhir_evals.cli import main
from faxfhir_evals.dataset import (
    AttachError,
    DatasetDriftError,
    ManifestEntry,
    SplitMismatchError,
    Status,
    assign_splits,
    attach_capture,
    check_checksums,
    check_splits,
    read_manifest,
    select,
    summary,
    write_checksums,
    write_manifest,
    write_splits,
)
from faxfhir_evals.ground_truth import ReferralCase
from faxfhir_evals.render import specs
from faxfhir_evals.render.assemble import write_dataset
from faxfhir_evals.render.build import build_document, to_fax_resolution
from faxfhir_evals.render.ink import Hand
from faxfhir_evals.render.layouts import Layout
from faxfhir_evals.render.raster import images_to_pdf
from faxfhir_evals.render.specs import DocumentSpec, Profile, single_layout_spec
from faxfhir_evals.render.tiers import (
    EDGE_COUNTS,
    GENERATED_COUNTS,
    INK_COUNT,
    INK_LAYOUT,
    OWNER_COUNTS,
    CasePool,
    DatasetPlan,
    EdgeKind,
    blank_field,
    cases_needed,
    plan_dataset,
)
from faxfhir_evals.splits import (
    SPLIT_TARGET_COUNTS,
    TIER_TARGET_COUNTS,
    HeldOutAccessError,
    Split,
    Tier,
)

from .sample_cases import INSURED, UNINSURED
from .test_render import visible_text

SEED = 42


def make_cases(count: int = 360) -> list[ReferralCase]:
    """``count`` distinct cases; two per patient, every fifth uninsured."""
    cases: list[ReferralCase] = []
    for index in range(count):
        base = UNINSURED if index % 5 == 4 else INSURED
        cases.append(
            base.model_copy(
                update={"case_id": f"case-t-{index:04d}", "synthea_patient_id": f"p-{index // 2}"}
            )
        )
    return cases


@pytest.fixture(scope="module")
def plan() -> DatasetPlan:
    return plan_dataset(make_cases(), SEED)


@pytest.fixture
def workdir() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as name:
        yield Path(name)


@pytest.fixture(scope="module", autouse=True)
def drawn_hand() -> Iterator[None]:
    """Every writer's characters are plain bars, so tests never download NIST data."""
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    bar = Image.new("L", (12, 30), 255)
    hand = Hand(dict.fromkeys(letters, (bar,)), cap_height=30, x_height=20, stroke=3)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(specs, "load_hand", lambda *_: hand)
        yield


def fake_pdf(html: str, pages: int) -> bytes:
    """Stand-in for WeasyPrint: ``pages`` blank letter pages at 72 dpi."""
    return images_to_pdf([Image.new("L", (612, 792), 255)] * pages, 72)


def tiny_pdf(html: str, pages: int) -> bytes:
    """Like ``fake_pdf`` with thumbnail pages: for tests that only need the files to exist."""
    return images_to_pdf([Image.new("L", (61, 79), 255)] * pages, 72)


def identity(image: Image.Image, profile: Profile, seed: int) -> Image.Image:
    return image


# ------------------------------------------------------------------ plan


def test_plan_counts_match_tier_targets(plan: DatasetPlan) -> None:
    counts = Counter(spec.tier for spec in plan.documents)
    counts.update(item.tier for item in plan.owner_items)
    assert dict(counts) == TIER_TARGET_COUNTS
    assert len(plan.documents) == sum(GENERATED_COUNTS.values()) + INK_COUNT
    assert len(plan.owner_items) == sum(OWNER_COUNTS.values())


def test_every_case_is_used_at_most_once(plan: DatasetPlan) -> None:
    used = [case.case_id for spec in plan.documents for part in spec.parts for case in [part.case]]
    used += [item.case.case_id for item in plan.owner_items]
    distinct_per_doc = {
        (spec.document_id, part.case.case_id) for spec in plan.documents for part in spec.parts
    }
    per_case = Counter(case_id for _, case_id in distinct_per_doc)
    per_case.update(item.case.case_id for item in plan.owner_items)
    assert max(per_case.values()) == 1
    assert len(set(used)) <= cases_needed()


def test_document_ids_are_unique_and_tier_numbered(plan: DatasetPlan) -> None:
    ids = [spec.document_id for spec in plan.documents] + [i.document_id for i in plan.owner_items]
    assert len(ids) == len(set(ids))
    assert "doc-42-handwritten-0030" in ids  # real handwriting follows the handwriting fonts


def test_every_real_handwriting_document_has_its_own_writer(plan: DatasetPlan) -> None:
    inked = [spec for spec in plan.documents if spec.ink]
    assert len(inked) == INK_COUNT
    assert len({spec.ink.writer for spec in inked if spec.ink}) == INK_COUNT
    assert all(spec.layout == INK_LAYOUT and spec.handwriting is None for spec in inked)


def test_plan_is_deterministic() -> None:
    first, second = plan_dataset(make_cases(), SEED), plan_dataset(make_cases(), SEED)
    assert [s.truth() for s in first.documents] == [s.truth() for s in second.documents]
    assert [s.html_parts() for s in first.documents[:10]] == [
        s.html_parts() for s in second.documents[:10]
    ]


def test_plan_needs_enough_cases() -> None:
    with pytest.raises(ValueError, match="needs"):
        plan_dataset(make_cases(cases_needed() - 1), SEED)


def test_profiles_per_tier(plan: DatasetPlan) -> None:
    by_tier: dict[Tier, Counter[Profile]] = {}
    for spec in plan.documents:
        by_tier.setdefault(spec.tier, Counter())[spec.profile] += 1
    assert by_tier[Tier.CLEAN] == Counter({Profile.NONE: 80})
    assert sum(by_tier[Tier.DEGRADED].values()) == 120
    assert Profile.NONE not in by_tier[Tier.DEGRADED]
    assert by_tier[Tier.DEGRADED][Profile.FAX_STANDARD] == 30
    handwritten = [s for s in plan.documents if s.tier is Tier.HANDWRITTEN]
    assert all((s.handwriting is None) != (s.ink is None) for s in handwritten)
    assert all(s.handwriting is None for s in plan.documents if s.tier is not Tier.HANDWRITTEN)


def test_every_planned_document_renders_without_placeholders(plan: DatasetPlan) -> None:
    for spec in plan.documents:
        parts = spec.html_parts()
        assert sum(pages for _, pages in parts) == spec.page_count == len(spec.truth().pages)
        for html, _ in parts:
            assert "None" not in visible_text(html), spec.document_id


# ------------------------------------------------------------------ edge cases


def edge_specs(plan: DatasetPlan, kind: EdgeKind) -> list[DocumentSpec]:
    return [s for s in plan.documents if s.layout == f"edge:{kind.value}"]


def test_edge_kind_counts(plan: DatasetPlan) -> None:
    for kind, count in EDGE_COUNTS.items():
        assert len(edge_specs(plan, kind)) == count


def test_two_referral_packets(plan: DatasetPlan) -> None:
    for spec in edge_specs(plan, EdgeKind.TWO_REFERRALS):
        truth = spec.truth()
        first, second = truth.cases
        assert first.synthea_patient_id != second.synthea_patient_id
        assert first.referrer == second.referrer
        assert truth.pages[0].doc_type is DocType.COVER_SHEET
        assert truth.pages[0].case_id is None
        assert {p.case_id for p in truth.pages[1:]} == {first.case_id, second.case_id}
        text = visible_text("".join(html for html, _ in spec.html_parts()))
        assert f"P.1/{spec.page_count}" in text
        assert f"P.{spec.page_count}/{spec.page_count}" in text


def test_attachments_are_linked_to_the_case(plan: DatasetPlan) -> None:
    for spec in edge_specs(plan, EdgeKind.WITH_ATTACHMENTS):
        truth = spec.truth()
        types = [p.doc_type for p in truth.pages]
        assert types[-2:] == [DocType.INSURANCE_CARD, DocType.LAB_RESULT]
        assert {p.case_id for p in truth.pages} == {truth.cases[0].case_id}


def test_missing_fields_are_absent_from_truth_and_page(plan: DatasetPlan) -> None:
    specs = edge_specs(plan, EdgeKind.MISSING_INSURANCE) + edge_specs(
        plan, EdgeKind.MISSING_CRITICAL
    )
    paths = set()
    for spec in specs:
        truth = spec.truth()
        assert len(truth.expected_missing) == 1
        (path,) = truth.expected_missing
        assert path in CRITICAL_FIELD_PATHS
        paths.add(path)
        assert truth.cases[0].field_values()[path] is None
    assert paths == {
        "coverage.member_id",
        "patient.birth_date",
        "referrer.npi",
        "referral.reason_text",
    }


def test_non_referrals_carry_no_cases(plan: DatasetPlan) -> None:
    specs = edge_specs(plan, EdgeKind.WRONG_TYPE) + edge_specs(plan, EdgeKind.JUNK)
    seen: set[DocType] = set()
    for spec in specs:
        truth = spec.truth()
        assert truth.cases == ()
        assert all(p.case_id is None for p in truth.pages)
        seen.update(p.doc_type for p in truth.pages)
    assert seen == {
        DocType.RECORDS_REQUEST,
        DocType.REFILL_REQUEST,
        DocType.PRIOR_AUTH_DECISION,
        DocType.LAB_RESULT,
        DocType.JUNK,
    }


def test_blank_field_clears_reason_codes_with_reason() -> None:
    case = blank_field(INSURED, "referral.reason_text")
    assert case.referral.reason_text is None
    assert case.referral.reason_icd10 == ()
    assert blank_field(INSURED, "referrer.npi").referrer.npi is None


def test_case_pool_skips_but_never_drops() -> None:
    pool = CasePool([UNINSURED, INSURED])
    assert pool.take(lambda c: c.coverage.member_id is not None) is INSURED
    assert pool.take() is UNINSURED
    with pytest.raises(ValueError, match="not enough"):
        pool.take()


# ------------------------------------------------------------------ build


def test_clean_document_is_the_vector_pdf() -> None:
    spec = single_layout_spec(
        INSURED, document_id="d", tier=Tier.CLEAN, layout=Layout.LETTER, seed=1
    )
    built = build_document(spec, to_pdf=lambda html, pages: b"%PDF-vector", degrade=identity)
    assert (built.body, built.extension) == (b"%PDF-vector", "pdf")


@pytest.mark.parametrize(
    ("profile", "extension", "dpi"),
    [
        (Profile.SCAN, "pdf", None),
        (Profile.FAX_FINE, "tiff", (204, 196)),
        (Profile.FAX_STANDARD, "tiff", (204, 98)),
        (Profile.FAX_HEAVY, "tiff", (204, 196)),
    ],
)
def test_degraded_profiles_write_the_right_format(
    profile: Profile, extension: str, dpi: tuple[int, int] | None
) -> None:
    spec = single_layout_spec(
        INSURED, document_id="d", tier=Tier.DEGRADED, layout=Layout.COVER_FORM_NOTES, seed=1,
        profile=profile,
    )  # fmt: skip
    seeds: list[int] = []

    def record(image: Image.Image, prof: Profile, seed: int) -> Image.Image:
        assert prof is profile
        seeds.append(seed)
        return image

    built = build_document(spec, to_pdf=fake_pdf, degrade=record)
    assert built.extension == extension
    assert len(set(seeds)) == 3  # one independent seed per page
    if dpi is None:
        assert built.body.startswith(b"%PDF")
        return
    tiff = Image.open(io.BytesIO(built.body))
    assert getattr(tiff, "n_frames", 1) == 3
    assert tiff.mode == "1"
    assert tuple(round(v) for v in tiff.info["dpi"]) == dpi
    assert tiff.info["compression"] == "group4"


def test_fax_conversion_thresholds_instead_of_dithering() -> None:
    from faxfhir_evals.render.raster import to_bilevel

    paper = to_bilevel(Image.new("L", (64, 64), 200))  # light paper texture
    ink = to_bilevel(Image.new("L", (64, 64), 90))  # dark toner
    assert paper.mode == "1"
    assert paper.convert("L").getextrema() == (255, 255)
    assert ink.convert("L").getextrema() == (0, 0)


def test_standard_mode_halves_vertical_resolution() -> None:
    page = Image.new("L", (1700, 2200), 255)
    fine = to_fax_resolution(page, Profile.FAX_FINE)
    standard = to_fax_resolution(page, Profile.FAX_STANDARD)
    assert fine.size == (1734, 2156)
    assert standard.size == (1734, 1078)


def test_build_rejects_page_count_drift() -> None:
    spec = single_layout_spec(
        INSURED, document_id="d", tier=Tier.DEGRADED, layout=Layout.LETTER, seed=1,
        profile=Profile.SCAN,
    )  # fmt: skip
    with pytest.raises(ValueError, match="rasterized 2 pages"):
        build_document(spec, to_pdf=lambda html, pages: fake_pdf(html, 2), degrade=identity)


# ------------------------------------------------------------------ splits and manifest


def entry(
    doc: str, tier: str, patients: tuple[str, ...], source: str = "generated"
) -> ManifestEntry:
    return ManifestEntry(
        document_id=doc, tier=tier, split="", smoke=False, source=source,
        status=Status.READY.value, layout="x", profile="none", pages=1, case_ids=(),
        patient_ids=patients, file=f"{tier}/{doc}.pdf", sha256="0" * 64,
    )  # fmt: skip


def synthetic_entries() -> list[ManifestEntry]:
    entries: list[ManifestEntry] = []
    for tier, count in TIER_TARGET_COUNTS.items():
        for index in range(count):
            source = "generated" if tier is not Tier.REAL_WORLD_CAPTURE else "owner_capture"
            patient = f"p-{(len(entries) * 7) % 170}"
            entries.append(entry(f"doc-{tier.value}-{index:04d}", tier.value, (patient,), source))
    return entries


def test_splits_hit_targets_and_keep_patients_together() -> None:
    result = assign_splits(synthetic_entries(), SEED)
    counts = Counter(e.split for e in result)
    assert abs(counts[Split.HELD_OUT.value] - SPLIT_TARGET_COUNTS[Split.HELD_OUT]) <= 4
    assert counts[Split.DEV.value] + counts[Split.HELD_OUT.value] == 340
    split_of: dict[str, set[str]] = {}
    for e in result:
        for patient in e.patient_ids:
            split_of.setdefault(patient, set()).add(e.split)
    assert all(len(splits) == 1 for splits in split_of.values())
    for tier in TIER_TARGET_COUNTS:
        held = sum(e.split == "held_out" for e in result if e.tier == tier.value)
        assert held > 0, tier


def test_smoke_is_forty_generated_dev_documents_across_tiers() -> None:
    result = assign_splits(synthetic_entries(), SEED)
    smoke = [e for e in result if e.smoke]
    assert len(smoke) == SPLIT_TARGET_COUNTS[Split.SMOKE]
    assert all(e.split == "dev" and e.source == "generated" for e in smoke)
    assert {e.tier for e in smoke} == {
        t.value for t in TIER_TARGET_COUNTS if t is not Tier.REAL_WORLD_CAPTURE
    }
    assert assign_splits(synthetic_entries(), SEED) == result


def test_select_guards_held_out_and_skips_pending() -> None:
    result = assign_splits(synthetic_entries(), SEED)
    with pytest.raises(HeldOutAccessError):
        select(result, Split.HELD_OUT, release=False)
    assert len(select(result, Split.SMOKE, release=False)) == 40
    pending = [
        dataclasses.replace(e, status=Status.PENDING_OWNER.value) if e.tier == "clean" else e
        for e in result
    ]
    assert all(e.tier != "clean" for e in select(pending, Split.DEV, release=False))


def test_select_by_source_splits_font_from_real_handwriting(built_dataset: Path) -> None:
    entries = read_manifest(built_dataset)
    everything = select(entries, Split.HELD_OUT, release=True)
    ink = select(entries, Split.HELD_OUT, release=True, source="nist_ink")
    fonts = select(entries, Split.HELD_OUT, release=True, source="generated")
    assert ink == [e for e in everything if e.layout == INK_LAYOUT]
    assert {e.source for e in fonts} == {"generated"}
    assert ink
    assert len(fonts) == sum(e.source == "generated" for e in everything)
    with pytest.raises(HeldOutAccessError):
        select(entries, Split.HELD_OUT, release=False, source="nist_ink")


def test_split_check_catches_drift(workdir: Path) -> None:
    result = assign_splits(synthetic_entries(), SEED)
    committed = write_splits(workdir / "splits.json", result)
    check_splits(result, committed)
    moved = [
        dataclasses.replace(e, split="held_out" if e.split == "dev" else "dev") if i == 0 else e
        for i, e in enumerate(result)
    ]
    with pytest.raises(SplitMismatchError, match=result[0].document_id):
        check_splits(moved, committed)
    text = committed.read_text(encoding="utf-8")
    assert "p-" not in text  # ids, tiers and splits only; no patient data


def test_manifest_round_trip(workdir: Path) -> None:
    result = assign_splits(synthetic_entries(), SEED)
    write_manifest(workdir, result)
    assert read_manifest(workdir) == sorted(result, key=lambda e: e.document_id)
    assert summary(result)["documents"] == 340


# ------------------------------------------------------------------ assemble and attach


@pytest.fixture(scope="module")
def built_dataset(plan: DatasetPlan) -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as name:
        root = Path(name) / "docs" / str(SEED)
        write_dataset(plan, root, to_pdf=tiny_pdf, degrade=identity)
        yield root


def test_write_dataset_outputs(built_dataset: Path) -> None:
    entries = read_manifest(built_dataset)
    assert len(entries) == 340
    assert summary(entries)["pending_owner"] == 40
    for e in entries:
        if e.status == Status.READY.value:
            assert e.file is not None
            assert (built_dataset / e.file).is_file()
            assert (built_dataset / e.tier / f"{e.document_id}.truth.json").is_file()
    kit = built_dataset / "owner_kit"
    assert len(list((kit / "real_world_capture").glob("*.print.pdf"))) == 40
    assert len(list(kit.rglob("*.truth.json"))) == 40
    assert (built_dataset / "splits.json").is_file()


def test_attach_marks_owner_document_ready(built_dataset: Path, workdir: Path) -> None:
    capture = workdir / "scan.PDF"
    capture.write_bytes(fake_pdf("", 1))
    entry_ = attach_capture(built_dataset, "doc-42-real_world_capture-0000", capture)
    assert entry_.status == Status.READY.value
    assert entry_.file == "real_world_capture/doc-42-real_world_capture-0000.pdf"
    assert (
        built_dataset / "real_world_capture" / "doc-42-real_world_capture-0000.truth.json"
    ).is_file()
    again = attach_capture(built_dataset, "doc-42-real_world_capture-0000", capture)
    assert again.sha256 == entry_.sha256


@pytest.mark.parametrize(
    ("document_id", "name", "body", "message"),
    [
        ("doc-42-clean-0000", "a.pdf", b"%PDF-1.4", "generated"),
        ("doc-42-handwritten-0030", "a.pdf", b"%PDF-1.4", "generated"),
        ("doc-42-nope-0000", "a.pdf", b"%PDF-1.4", "unknown"),
        ("doc-42-real_world_capture-0000", "a.jpg", b"\xff\xd8", "PDF or TIFF"),
        ("doc-42-real_world_capture-0000", "a.pdf", b"not a pdf", "content"),
    ],
)
def test_attach_rejects_bad_input(
    built_dataset: Path, workdir: Path, document_id: str, name: str, body: bytes, message: str
) -> None:
    capture = workdir / name
    capture.write_bytes(body)
    with pytest.raises(AttachError, match=message):
        attach_capture(built_dataset, document_id, capture)


def test_attach_command(built_dataset: Path, workdir: Path) -> None:
    capture = workdir / "x.pdf"
    capture.write_bytes(fake_pdf("", 1))
    out = built_dataset.parent.parent  # dataset dir is <out>/docs/<seed>
    seed = built_dataset.name
    assert (
        main(["attach", "doc-42-nope-0000", str(capture), "--out", str(out), "--seed", seed]) == 1
    )
    ok = [
        "attach",
        "doc-42-real_world_capture-0001",
        str(capture),
        "--out",
        str(out),
        "--seed",
        seed,
    ]
    assert main(ok) == 0


def test_stale_renders_are_refused(workdir: Path) -> None:
    (workdir / "clean").mkdir()
    entries = []
    for entry in [e for e in synthetic_entries() if e.source == "generated"][:3]:
        body = f"%PDF {entry.document_id}".encode()
        relative = f"clean/{entry.document_id}.pdf"
        (workdir / relative).write_bytes(body)
        entries.append(
            dataclasses.replace(entry, file=relative, sha256=hashlib.sha256(body).hexdigest())
        )
    committed = write_checksums(workdir / "seed.sha256.json", entries)
    check_checksums(workdir, entries, committed)
    stale = entries[1]
    assert stale.file is not None
    (workdir / stale.file).write_bytes(b"%PDF rendered by older code")  # the manifest still agrees
    with pytest.raises(DatasetDriftError, match=stale.document_id):
        check_checksums(workdir, entries, committed)
