"""PHI masking of spans and the per-stage usage meter (PRD F12)."""

from __future__ import annotations

from decimal import Decimal

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.trace import Status, StatusCode

from faxfhir_core.providers import OCRPage
from faxfhir_platform.ocr.cache import CachedOCR
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_platform.telemetry import (
    mask_attributes,
    mask_name,
    mask_span,
    metered,
    record_model_usage,
    record_ocr_page,
    tracing_enabled,
)

CANARY = "Quillfeather"


def test_attributes_are_allow_listed_and_scalar() -> None:
    masked = mask_attributes(
        {
            "faxfhir.document_id": "d1",
            "faxfhir.attempt": 2,
            "http.route": "/v1/documents/{document_id}",
            "http.response.status_code": 200,
            "url.query": f"family={CANARY}",
            "url.path": f"/v1/search/{CANARY}",
            "url.full": f"http://api/v1?name={CANARY}",
            "exception.message": CANARY,
            "faxfhir.patient_name": CANARY,  # our prefix, but not on the list
            "faxfhir.stage": ["not", "scalar"],
        }
    )
    assert masked == {
        "faxfhir.document_id": "d1",
        "faxfhir.attempt": 2,
        "http.route": "/v1/documents/{document_id}",
        "http.response.status_code": 200,
    }


def test_span_names_keep_only_known_shapes() -> None:
    route = {"http.route": "/v1/documents/{document_id}"}
    assert mask_name("stage", {}) == "stage"
    assert mask_name("fhir.write", {}) == "fhir.write"
    assert mask_name("GET /v1/documents/{document_id}", route) == "GET /v1/documents/{document_id}"
    assert mask_name(f"GET /v1/documents/{CANARY}", route) == "GET"
    assert mask_name(f"GET /v1/{CANARY}", {}) == "GET"
    assert mask_name(f"patient {CANARY}", {}) == "span"


def test_exception_events_keep_the_type_only_and_status_loses_its_description() -> None:
    span = ReadableSpan(
        name="stage",
        attributes={"faxfhir.stage": "extract"},
        events=[
            Event(
                "exception",
                {
                    "exception.type": "ValueError",
                    "exception.message": f"bad value {CANARY}",
                    "exception.stacktrace": f"Traceback ... {CANARY}",
                },
            ),
            Event("log", {"message": CANARY}),
        ],
        status=Status(StatusCode.ERROR, f"ValueError: {CANARY}"),
    )
    masked = mask_span(span)
    assert [(e.name, dict(e.attributes or {})) for e in masked.events] == [
        ("exception", {"exception.type": "ValueError"})
    ]
    assert masked.status.status_code is StatusCode.ERROR
    assert masked.status.description is None
    assert CANARY not in repr(masked.to_json())


def test_tracing_needs_an_endpoint_and_can_be_disabled() -> None:
    assert not tracing_enabled({})
    assert not tracing_enabled({"OTEL_EXPORTER_OTLP_ENDPOINT": ""})
    assert tracing_enabled({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://jaeger:4318"})
    assert tracing_enabled({"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://x/v1/traces"})
    assert not tracing_enabled(
        {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://jaeger:4318", "OTEL_SDK_DISABLED": "true"}
    )


def test_meter_collects_usage_only_inside_a_block() -> None:
    record_model_usage(input_tokens=1, output_tokens=1, cost_usd=1.0)  # no block: ignored
    with metered() as usage:
        record_model_usage(input_tokens=1200, output_tokens=300, cost_usd=0.0042)
        record_model_usage(input_tokens=800, output_tokens=200, cost_usd=Decimal("0.0021"))
        record_ocr_page(cost_usd=0.0015)
    assert (usage.model_calls, usage.input_tokens, usage.output_tokens) == (2, 2000, 500)
    assert usage.model_cost_usd == Decimal("0.0063")
    assert (usage.ocr_pages, usage.ocr_cost_usd) == (1, Decimal("0.0015"))
    assert usage.cost_usd == Decimal("0.0078")


class _Engine:
    name = "fake-ocr"
    version = "1"

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        return OCRPage(page=page, words=[], engine=self.name, engine_version=self.version)


def test_ocr_cost_is_metered_on_engine_runs_not_cache_hits() -> None:
    ocr = CachedOCR(_Engine(), InMemoryObjectStore(), price_per_page=0.0015)
    with metered() as usage:
        ocr.recognize(page=1, png=b"page one")
        ocr.recognize(page=1, png=b"page one")  # cache hit
        ocr.recognize(page=2, png=b"page two")
    assert (usage.ocr_pages, usage.ocr_cost_usd) == (2, Decimal("0.0030"))
