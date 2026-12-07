"""Tracing with PHI masked at the only exit, and a usage meter per pipeline stage (PRD F12).

Tracing is off unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` or
``OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`` is set (``OTEL_SDK_DISABLED=true`` turns it
off again). Spans then go to any OTLP collector: Jaeger (the ``tracing`` compose
profile), Grafana Tempo, or Langfuse's OTLP endpoint.

Masking does not trust the code that made a span. Every span passes
:class:`MaskingSpanExporter` before any exporter sees it:

* **Attributes are allow-listed** (:data:`ALLOWED_ATTRIBUTES`): ids, counts,
  durations, versions, status codes and money. Anything else is dropped, so a
  URL query, a FHIR search parameter or an exception message never leaves.
* **Span names** are kept only when they are one of ours or ``METHOD /route/{template}``
  matching the span's ``http.route``; anything else becomes the method alone.
* **Events**: only ``exception`` events survive, with ``exception.type`` alone.
* **Status descriptions** are dropped (they repeat exception messages).

The usage meter collects model tokens, model cost and OCR pages of one stage
run through a context variable, so providers and stages report without every
handler signature changing. The runner persists it with the job (``stage_runs``).
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status, Tracer

TRACER_NAME = "faxfhir"

ALLOWED_ATTRIBUTES: frozenset[str] = frozenset(
    {
        # ours: ids, counts, durations, versions, money
        "faxfhir.document_id",
        "faxfhir.job_id",
        "faxfhir.stage",
        "faxfhir.stage_version",
        "faxfhir.attempt",
        "faxfhir.outcome",
        "faxfhir.idempotency_key",
        "faxfhir.resource_type",
        "faxfhir.count",
        "faxfhir.created_count",
        "faxfhir.existing_count",
        "faxfhir.pages",
        "faxfhir.ocr_pages",
        "faxfhir.cost_usd",
        "faxfhir.fhir_server",
        "faxfhir.bundle_version",
        "gen_ai.request.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        # HTTP semantic conventions that hold no request data
        "http.request.method",
        "http.response.status_code",
        "http.route",
        "url.scheme",
        "server.address",
        "server.port",
        "network.protocol.version",
        "error.type",
    }
)
"""Attribute keys allowed out of the process. Values must be scalars."""

SPAN_NAMES: frozenset[str] = frozenset({"stage", "fhir.write", "fhir.search", "fhir.transaction"})
"""Names of spans this code base makes (stage spans carry the stage as an attribute)."""

_HTTP_NAME = re.compile(r"^(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS)(?: (/\S*))?$")


# --------------------------------------------------------------------------- masking


def _scalar(value: Any) -> bool:
    return isinstance(value, (str, bool, int, float))


def mask_attributes(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    return {
        key: value
        for key, value in (attributes or {}).items()
        if key in ALLOWED_ATTRIBUTES and _scalar(value)
    }


def mask_name(name: str, attributes: Mapping[str, Any] | None) -> str:
    if name in SPAN_NAMES:
        return name
    match = _HTTP_NAME.match(name)
    if match is None:
        return "span"
    method, path = match.group(1), match.group(2)
    route = (attributes or {}).get("http.route")
    if path is not None and path == route:
        return name
    return method


def _mask_events(events: Sequence[Event]) -> list[Event]:
    kept = []
    for event in events:
        if event.name != "exception":
            continue
        error_type = (event.attributes or {}).get("exception.type")
        attributes = {"exception.type": error_type} if isinstance(error_type, str) else {}
        kept.append(Event("exception", attributes, event.timestamp))
    return kept


def mask_span(span: ReadableSpan) -> ReadableSpan:
    """A copy of ``span`` holding only what may leave the process."""
    return ReadableSpan(
        name=mask_name(span.name, span.attributes),
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=mask_attributes(span.attributes),
        events=_mask_events(span.events),
        links=span.links,
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class MaskingSpanExporter(SpanExporter):
    """Wraps an exporter; spans are masked before it ever sees them."""

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([mask_span(span) for span in spans])

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)


# --------------------------------------------------------------------------- setup


def tracing_enabled(env: Mapping[str, str]) -> bool:
    if env.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
        return False
    return bool(
        env.get("OTEL_EXPORTER_OTLP_ENDPOINT") or env.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    )


def build_tracer_provider(
    service: str, env_name: str, exporter: SpanExporter, *, batch: bool = True
) -> TracerProvider:
    """A provider whose only exit is ``exporter`` behind the mask."""
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": f"faxfhir-{service}", "deployment.environment.name": env_name}
        )
    )
    masked = MaskingSpanExporter(exporter)
    provider.add_span_processor(
        BatchSpanProcessor(masked) if batch else SimpleSpanProcessor(masked)
    )
    return provider


def configure_tracing(service: str, env: Mapping[str, str]) -> TracerProvider | None:
    """Install the global tracer provider when an OTLP endpoint is configured."""
    if not tracing_enabled(env):
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    provider = build_tracer_provider(service, env.get("FAXFHIR_ENV", "local"), OTLPSpanExporter())
    trace.set_tracer_provider(provider)
    return provider


def tracer() -> Tracer:
    return trace.get_tracer(TRACER_NAME)


# --------------------------------------------------------------------------- usage meter


@dataclass
class StageUsage:
    """Model and OCR usage of one stage run. Counts and money only."""

    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    model_cost_usd: Decimal = Decimal(0)
    ocr_pages: int = 0
    """Pages the OCR engine actually ran on (cache hits are free)."""
    ocr_cost_usd: Decimal = Decimal(0)

    @property
    def cost_usd(self) -> Decimal:
        return self.model_cost_usd + self.ocr_cost_usd


_current: contextvars.ContextVar[StageUsage | None] = contextvars.ContextVar(
    "faxfhir_stage_usage", default=None
)


@contextlib.contextmanager
def metered() -> Iterator[StageUsage]:
    """Collect usage reported inside this block (one stage run)."""
    usage = StageUsage()
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def record_model_usage(*, input_tokens: int, output_tokens: int, cost_usd: float | Decimal) -> None:
    usage = _current.get()
    if usage is None:
        return
    usage.model_calls += 1
    usage.input_tokens += input_tokens
    usage.output_tokens += output_tokens
    usage.model_cost_usd += Decimal(str(cost_usd))


def record_ocr_page(*, cost_usd: float | Decimal) -> None:
    usage = _current.get()
    if usage is None:
        return
    usage.ocr_pages += 1
    usage.ocr_cost_usd += Decimal(str(cost_usd))
