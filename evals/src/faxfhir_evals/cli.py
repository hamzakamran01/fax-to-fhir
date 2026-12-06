"""``faxfhir-eval`` command line.

faxfhir-eval generate --seed 42 --cases 340      Synthea patients -> referral cases
faxfhir-eval generate --csv-dir data/synthea/42/csv   reuse an existing Synthea run
faxfhir-eval render --tier clean --count 80       cases -> PDFs + ground truth (generator image)
faxfhir-eval run --split smoke --replay          eval runner (task 2.8)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from faxfhir_evals.splits import Split, assert_split_allowed

DATA_DIR = Path("data")


def _not_ready(what: str) -> int:
    sys.stdout.write(f"[faxfhir-eval] {what}: not implemented yet (see docs/PLAN.md).\n")
    return 0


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


def render(args: argparse.Namespace) -> int:
    from faxfhir_evals.generator.cases import read_cases
    from faxfhir_evals.render.pdf import html_to_pdf
    from faxfhir_evals.render.tiers import plan_tier, write_tier

    cases_file: Path = args.cases_file or args.out / "cases" / str(args.seed) / "cases.jsonl"
    cases = read_cases(cases_file)[args.offset : args.offset + args.count]
    if len(cases) < args.count:
        sys.stderr.write(f"[faxfhir-eval] only {len(cases)} cases available in {cases_file}\n")
        return 1
    documents = plan_tier(cases, tier=args.tier, seed=args.seed)
    target = args.out / "docs" / str(args.seed) / args.tier.value
    to_pdf = None if args.html_only else lambda html, pages: html_to_pdf(html, expected_pages=pages)
    write_tier(documents, target, to_pdf=to_pdf)
    kind = "HTML" if args.html_only else "PDF"
    sys.stdout.write(f"[faxfhir-eval] wrote {len(documents)} {kind} documents to {target}\n")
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


def main(argv: list[str] | None = None) -> int:
    from faxfhir_evals.generator.synthea import DEFAULT_JAR
    from faxfhir_evals.splits import Tier

    parser = argparse.ArgumentParser(prog="faxfhir-eval")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the pipeline over a dataset split")
    run.add_argument("--split", type=Split, choices=list(Split), default=Split.SMOKE)
    run.add_argument("--release", action="store_true", help="required to read the held-out split")
    run.add_argument("--replay", action="store_true", help="use recorded model and OCR responses")

    gen = sub.add_parser("generate", help="generate synthetic referral cases and ground truth")
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--cases", type=int, default=340)
    gen.add_argument("--out", type=Path, default=DATA_DIR)
    gen.add_argument("--jar", type=Path, default=DEFAULT_JAR)
    gen.add_argument("--csv-dir", type=Path, default=None, help="skip Synthea, load this CSV dir")

    ren = sub.add_parser("render", help="render cases into fax documents with ground truth")
    ren.add_argument("--seed", type=int, default=42)
    ren.add_argument("--tier", type=Tier, choices=[Tier.CLEAN], default=Tier.CLEAN)
    ren.add_argument("--count", type=int, default=80)
    ren.add_argument("--offset", type=int, default=0, help="first case to use")
    ren.add_argument("--out", type=Path, default=DATA_DIR)
    ren.add_argument("--cases-file", type=Path, default=None)
    ren.add_argument("--html-only", action="store_true", help="skip WeasyPrint, write HTML")

    me = sub.add_parser("match-eval", help="patient-matching precision and recall")
    me.add_argument("cases_file", type=Path, help="cases.jsonl from `generate`")
    me.add_argument("--seed", type=int, default=1)
    me.add_argument("--existing", type=float, default=0.92)
    me.add_argument("--possible", type=float, default=0.75)
    me.add_argument("--min-precision", type=float, default=0.98)

    args = parser.parse_args(argv)
    if args.command == "render":
        return render(args)
    if args.command == "match-eval":
        return match_eval(args)
    if args.command == "run":
        assert_split_allowed(args.split, release=args.release)
        return _not_ready(f"eval run on split '{args.split}'")
    return generate(args)


if __name__ == "__main__":
    raise SystemExit(main())
