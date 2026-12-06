"""Pipeline stage handlers, keyed by stage name.

Each handler is idempotent and runs inside the transaction that marks its job
succeeded (see :mod:`faxfhir_worker.runner`). Stages are added task by task
(PLAN.md Phase 1 and 2); a document waits in the queue until its stage exists.
"""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_core.providers import ObjectStore
from faxfhir_worker.runner import Handler
from faxfhir_worker.stages.prepare import STAGE as PREPARE
from faxfhir_worker.stages.prepare import PrepareStage


def build_handlers(store: ObjectStore) -> Mapping[str, Handler]:
    """Wire every implemented stage to its dependencies."""
    return {PREPARE: PrepareStage(store)}
