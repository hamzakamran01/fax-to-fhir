"""FaxToFHIR evals: synthetic data generation, ground truth, runner and reports.

Subpackages (filled in Phase 1 and 2):

    generator/  Synthea patients -> Jinja2 + WeasyPrint referral layouts -> Augraphy degradation
    runner/     runs the pipeline over a dataset split and computes metrics
    report/     renders the HTML report from an eval run

See docs/EVALS.md for tiers, split rules and acceptance targets.
"""
