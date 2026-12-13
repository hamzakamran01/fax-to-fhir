"""Deterministic baseline for the two model steps: page classification and extraction.

It reads OCR words with layout rules, no model and no network, and returns the
same structured answers a model returns (:class:`PacketClassification`,
:class:`ReferralDraft`). Two jobs:

* The pipeline runs end to end with no model key (local runs, demos, CI).
* The eval has a number a model must beat to be worth its cost.

It is a baseline, not a product path: it knows common referral form labels and
nothing else. See docs/adr/0023-rules-baseline.md.
"""

from faxfhir_core.baseline.classify import classify_pages
from faxfhir_core.baseline.extract import extract_referral

BASELINE_VERSION = "rules-v1"
"""Recorded as the model name of every baseline answer; bump on any rule change."""

__all__ = ["BASELINE_VERSION", "classify_pages", "extract_referral"]
