"""Pipeline stage handlers, keyed by stage name.

Each handler is idempotent and runs inside the transaction that marks its job
succeeded (see :mod:`faxfhir_worker.runner`). Stages are added task by task
(PLAN.md Phase 1 and 2); a document waits in the queue until its stage exists.
"""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_worker.runner import Handler

STAGE_HANDLERS: Mapping[str, Handler] = {}
