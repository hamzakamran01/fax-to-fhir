"""``faxfhir-eval`` command line.

faxfhir-eval generate --seed 42                   Synthea patients -> referral cases
faxfhir-eval generate --csv-dir data/synthea/42/csv   reuse an existing Synthea run
faxfhir-eval dataset --seed 42                    cases -> 340 documents + truth (generator image)
faxfhir-eval attach DOC_ID scan.pdf              register an owner capture (task 1.11)
faxfhir-eval run --split smoke --replay          CI gate: replay committed recordings
faxfhir-eval run --split smoke --mode record     live OCR and model, write recordings
faxfhir-eval compare REPORT_A REPORT_B           headline and per-field deltas
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from faxfhir_evals.splits import Split, Tier, assert_split_allowed

DATA_DIR = Path("data")


def generate(args: argparse.Namespace) -> int:
    from faxfhir_evals.generator.cases import build_cases, write_cases
    from faxfhir_evals.generator.synthea import load_patients, run_synthea

    csv_dir: Path = args.csv_dir
    if csv_dir is None:
        population = max(50, args.cases // 2)
        sys.stdout.write(
            f"[faxfhir-eval] running Synthea: {population} patients, seed {args.seed}\n"
        )
        csv_dir = run_synthea(
            jar=args.jar,
            out_dir=args.out / "synthea" / str(args.seed),
            population=population,
            seed=args.seed,
        )
    patients = load_patients(csv_dir)
    cases, providers = build_cases(seed=args.seed, patients=patients, count=args.cases)
    target = args.out / "cases" / str(args.seed)
    write_cases(target, cases, providers)
    sys.stdout.write(
        f"[faxfhir-eval] wrote {len(cases)} cases from {len(patients)} patients to {target}\n"
    )
    return 0


def dataset(args: argparse.Namespace) -> int:
    import json

    from faxfhir_evals.dataset import summary
    from faxfhir_evals.generator.cases import read_cases
    from faxfhir_evals.render.assemble import write_dataset
    from faxfhir_evals.render.degrade import degrade_page
    from faxfhir_evals.render.ink import INK_DIR, ensure_ink
    from faxfhir_evals.render.pdf import render_pdf
    from faxfhir_evals.render.tiers import plan_dataset

    def progress(message: str) -> None:
        sys.stdout.write(f"[faxfhir-eval] {message}\n")
        sys.stdout.flush()

    cases_file: Path = args.cases_file or args.out / "cases" / str(args.seed) / "cases.jsonl"
    ink_dir: Path = args.out / INK_DIR
    fetched = ensure_ink(ink_dir)
    if fetched:
        progress(f"downloaded the handwriting of {fetched} writers (NIST SD19)")
    plan = plan_dataset(read_cases(cases_file), args.seed, str(ink_dir))
    target = args.out / "docs" / str(args.seed)

    entries = write_dataset(
        plan,
        target,
        to_pdf=render_pdf,
        degrade=degrade_page,
        progress=progress,
        workers=args.workers,
    )
    sys.stdout.write(json.dumps(summary(entries), indent=2) + "\n")
    return 0


def attach(args: argparse.Namespace) -> int:
    from faxfhir_evals.dataset import AttachError, attach_capture

    try:
        entry = attach_capture(args.out / "docs" / str(args.seed), args.document_id, args.file)
    except AttachError as exc:
        sys.stderr.write(f"[faxfhir-eval] {exc}\n")
        return 1
    sys.stdout.write(f"[faxfhir-eval] {entry.document_id} ready: {entry.file}\n")
    return 0


def match_eval(args: argparse.Namespace) -> int:
    import dataclasses
    import json

    from faxfhir_core.matching import Thresholds
    from faxfhir_evals.matching_eval import evaluate, people_from_cases

    people = people_from_cases(args.cases_file)
    thresholds = Thresholds(existing=args.existing, possible=args.possible)
    metrics = evaluate(people, seed=args.seed, thresholds=thresholds)
    sys.stdout.write(json.dumps(dataclasses.asdict(metrics)) + "\n")
    return 0 if metrics.precision >= args.min_precision else 1


def run_command(args: argparse.Namespace) -> int:
    from faxfhir_evals.evaluate import RunOptions, read_env_file, run_eval
    from faxfhir_evals.runner import Mode

    mode = Mode.REPLAY if args.replay else Mode(args.mode)
    out_dir = args.out or Path("evals/reports/out") / f"{args.split.value}-{mode.value}"
    return run_eval(
        RunOptions(
            split=args.split,
            mode=mode,
            release=args.release,
            dataset_dir=args.dataset,
            recordings_dir=args.recordings,
            out_dir=out_dir,
            baseline_path=args.baseline or Path("evals/baselines") / f"{args.split.value}.json",
            update_baseline=args.update_baseline,
            tolerance=args.tolerance,
            limit=args.limit,
            env=read_env_file(args.env_file),
            tier=args.tier,
            source=args.source,
            workers=args.workers,
            max_cost_usd=args.max_cost,
            cache_dir=args.cache,
            splits_dir=args.splits_dir,
            allow_drift=args.allow_drift,
        )
    )


def compare_command(args: argparse.Namespace) -> int:
    from faxfhir_evals.compare_runs import compare_lines, load_metrics

    lines = compare_lines(load_metrics(args.run_a), load_metrics(args.run_b))
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    from faxfhir_evals.generator.synthea import DEFAULT_JAR

    parser = argparse.ArgumentParser(prog="faxfhir-eval")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the pipeline over a dataset split")
    run.add_argument("--split", type=Split, choices=list(Split), default=Split.SMOKE)
    run.add_argument("--release", action="store_true", help="required to read the held-out split")
    run.add_argument("--replay", action="store_true", help="same as --mode replay")
    run.add_argument("--mode", choices=["replay", "record", "live"], default="replay")
    run.add_argument("--dataset", type=Path, default=DATA_DIR / "docs" / "42")
    run.add_argument("--recordings", type=Path, default=Path("evals/recordings"))
    run.add_argument("--out", type=Path, default=None, help="report folder")
    run.add_argument("--baseline", type=Path, default=None)
    run.add_argument("--update-baseline", action="store_true")
    run.add_argument("--tolerance", type=float, default=0.0)
    run.add_argument("--limit", type=int, default=None, help="first N documents only")
    run.add_argument("--tier", choices=[t.value for t in Tier], default=None)
    run.add_argument(
        "--source",
        choices=["generated", "nist_ink", "owner_capture"],
        default=None,
        help="only documents made this way (live, record)",
    )
    run.add_argument("--workers", type=int, default=1, help="documents in flight (live, record)")
    run.add_argument(
        "--max-cost", type=float, default=1.0, help="stop new model calls after this many USD"
    )
    run.add_argument(
        "--cache",
        type=Path,
        default=DATA_DIR / "eval-cache",
        help="OCR and model answers already paid for (live, record)",
    )
    run.add_argument("--splits-dir", type=Path, default=Path("evals/splits"))
    run.add_argument(
        "--allow-drift", action="store_true", help="run on a dataset that is not the committed one"
    )
    run.add_argument("--env-file", type=Path, default=None, help="KEY=VALUE file (infra/.env)")

    gen = sub.add_parser("generate", help="generate synthetic referral cases and ground truth")
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--cases", type=int, default=360, help="the dataset plan uses 348")
    gen.add_argument("--out", type=Path, default=DATA_DIR)
    gen.add_argument("--jar", type=Path, default=DEFAULT_JAR)
    gen.add_argument("--csv-dir", type=Path, default=None, help="skip Synthea, load this CSV dir")

    ds = sub.add_parser("dataset", help="render all documents, ground truth and the manifest")
    ds.add_argument("--seed", type=int, default=42)
    ds.add_argument("--out", type=Path, default=DATA_DIR)
    ds.add_argument("--cases-file", type=Path, default=None)
    ds.add_argument("--workers", type=int, default=os.cpu_count() or 1)

    at = sub.add_parser("attach", help="register an owner scan or photo (PDF or TIFF)")
    at.add_argument("document_id")
    at.add_argument("file", type=Path)
    at.add_argument("--seed", type=int, default=42)
    at.add_argument("--out", type=Path, default=DATA_DIR)

    me = sub.add_parser("match-eval", help="patient-matching precision and recall")
    me.add_argument("cases_file", type=Path, help="cases.jsonl from `generate`")
    me.add_argument("--seed", type=int, default=1)
    me.add_argument("--existing", type=float, default=0.92)
    me.add_argument("--possible", type=float, default=0.75)
    me.add_argument("--min-precision", type=float, default=0.98)

    cmp = sub.add_parser("compare", help="what changed between two reports")
    cmp.add_argument("run_a", type=Path, help="report folder or metrics.json")
    cmp.add_argument("run_b", type=Path)

    args = parser.parse_args(argv)
    if args.command == "compare":
        return compare_command(args)
    if args.command == "dataset":
        return dataset(args)
    if args.command == "attach":
        return attach(args)
    if args.command == "match-eval":
        return match_eval(args)
    if args.command == "run":
        assert_split_allowed(args.split, release=args.release)
        return run_command(args)
    return generate(args)


if __name__ == "__main__":
    raise SystemExit(main())
