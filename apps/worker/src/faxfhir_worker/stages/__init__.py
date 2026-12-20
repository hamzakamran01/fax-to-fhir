"""Pipeline stage handlers, keyed by stage name.

Each handler is idempotent and runs inside the transaction that marks its job
succeeded (see :mod:`faxfhir_worker.runner`). Stages are added task by task
(PLAN.md Phase 1 and 2); a document waits in the queue until its stage exists.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from faxfhir_core.providers import FHIRAdapter, LLMProvider, ObjectStore
from faxfhir_core.validation import NpiRegistryCheck
from faxfhir_platform.ocr import CachedOCR
from faxfhir_worker.runner import Handler
from faxfhir_worker.stages.classify import STAGE as CLASSIFY
from faxfhir_worker.stages.classify import ClassifyStage
from faxfhir_worker.stages.extract import STAGE as EXTRACT
from faxfhir_worker.stages.extract import ExtractStage
from faxfhir_worker.stages.match import STAGE as MATCH
from faxfhir_worker.stages.match import MatchStage
from faxfhir_worker.stages.prepare import STAGE as PREPARE
from faxfhir_worker.stages.prepare import PrepareStage
from faxfhir_worker.stages.route import STAGE as ROUTE
from faxfhir_worker.stages.route import RouteStage
from faxfhir_worker.stages.validate import STAGE as VALIDATE
from faxfhir_worker.stages.validate import ValidateStage


def build_handlers(
    store: ObjectStore,
    *,
    ocr: CachedOCR | None = None,
    llm: LLMProvider | None = None,
    icd10_codes: Collection[str] | None = None,
    npi_registry: NpiRegistryCheck | None = None,
    fhir: FHIRAdapter | None = None,
    second_read: bool = False,
) -> Mapping[str, Handler]:
    """Wire every implemented stage to its dependencies.

    Model stages are registered only when OCR and a model provider are configured,
    and the match stage only when a FHIR server is; without them documents wait
    in the queue at that stage.
    """
    handlers: dict[str, Handler] = {
        PREPARE: PrepareStage(store),
        VALIDATE: ValidateStage(store, icd10_codes=icd10_codes, npi_registry=npi_registry),
        ROUTE: RouteStage(),
    }
    if ocr is not None and llm is not None:
        handlers[CLASSIFY] = ClassifyStage(store, ocr, llm)
        handlers[EXTRACT] = ExtractStage(store, llm, second_read=second_read)
    if fhir is not None:
        handlers[MATCH] = MatchStage(fhir)
    return handlers
