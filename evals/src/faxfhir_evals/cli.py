"""``faxfhir-eval`` command line. Phase 0: commands exist, bodies arrive in Phase 1 and 2."""

from __future__ import annotations

import argparse
import sys

from faxfhir_evals.splits import Split, assert_split_allowed


def _not_ready(what: str) -> int:
    sys.stdout.write(f"[faxfhir-eval] {what}: not implemented yet (see docs/PLAN.md).\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="faxfhir-eval")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the pipeline over a dataset split")
    run.add_argument("--split", type=Split, choices=list(Split), default=Split.SMOKE)
    run.add_argument("--release", action="store_true", help="required to read the held-out split")
    run.add_argument("--replay", action="store_true", help="use recorded model and OCR responses")

    sub.add_parser("generate", help="generate the synthetic dataset and ground truth")

    args = parser.parse_args(argv)
    if args.command == "run":
        assert_split_allowed(args.split, release=args.release)
        return _not_ready(f"eval run on split '{args.split}'")
    return _not_ready("dataset generation")


if __name__ == "__main__":
    raise SystemExit(main())
