"""Pipeline stage handlers, keyed by stage name.

Each handler is idempotent and runs inside the transaction that marks its job
succeeded (see :mod:`faxfhir_worker.runner`). Stages are added task by task
(PLAN.md Phase 1 and 2); a document waits in the queue until its stage exists.
"""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_core.providers import LLMProvider, ObjectStore
from faxfhir_platform.ocr import CachedOCR
from faxfhir_worker.runner import Handler
from faxfhir_worker.stages.classify import STAGE as CLASSIFY
from faxfhir_worker.stages.classify import ClassifyStage
from faxfhir_worker.stages.extract import STAGE as EXTRACT
from faxfhir_worker.stages.extract import ExtractStage
from faxfhir_worker.stages.prepare import STAGE as PREPARE
from faxfhir_worker.stages.prepare import PrepareStage


def build_handlers(
    store: ObjectStore,
    *,
    ocr: CachedOCR | None = None,
    llm: LLMProvider | None = None,
) -> Mapping[str, Handler]:
    """Wire every implemented stage to its dependencies.

    Model stages are registered only when OCR and a model provider are configured;
    without them documents wait in the queue at that stage.
    """
    handlers: dict[str, Handler] = {PREPARE: PrepareStage(store)}
    if ocr is not None and llm is not None:
        handlers[CLASSIFY] = ClassifyStage(store, ocr, llm)
        handlers[EXTRACT] = ExtractStage(store, llm)
    return handlers
