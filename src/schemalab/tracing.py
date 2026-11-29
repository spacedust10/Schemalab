"""OpenTelemetry tracing: where the time goes, never what was asked, written or found.

Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set (the Compose `tracing` profile sets it). Two
walls keep content out of traces:
- `attributes()` and `span()`: our own spans take only known keys, a label key only a short
  identifier, and a failure is marked by exception class, never its message (which quotes
  SQL and values).
- `safe()`: every span is filtered on its way out, including FastAPI's own request spans.
  FastAPI traces only through a provider this module built (`telemetry()`), never another
  one, which would have no filter.
"""

import logging
import os
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from fastapi.telemetry import TelemetryConfig
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Span, Status, StatusCode

tracer = trace.get_tracer("schemalab")
logger = logging.getLogger(__name__)
_OURS = "_schemalab_safe"  # set on providers this module built, which filter every export

_LABELS = {"node", "model", "outcome", "service"}  # short identifiers only
_NUMBERS = {
    "rows",
    "attempt",
    "latency_ms",
    "prompt_tokens",
    "completion_tokens",
    "fallbacks",
    "truncated",
    "joins_checked",
}
# No spaces, so no sentence or SQL fits. ponytail: a one-word value still passes (a table name
# under `outcome`, say); callers pass labels they chose, and `safe()` is the second wall. Map
# label keys to fixed vocabularies if a caller ever passes data.
_LABEL = re.compile(r"[A-Za-z0-9_.:/-]{1,64}")
# What the request layer may export: the route template (/lakes/{name}), never the URL.
_HTTP = {
    "http.route",
    "http.method",
    "http.request.method",
    "http.status_code",
    "http.response.status_code",
}


def attributes(**values: Any) -> dict[str, Any]:
    """Span attributes from the known keys only, each prefixed `schemalab.`."""
    out: dict[str, Any] = {}
    for key, value in values.items():
        if (key in _NUMBERS and isinstance(value, int | float | bool)) or (
            key in _LABELS and isinstance(value, str) and _LABEL.fullmatch(value)
        ):
            out[f"schemalab.{key}"] = value
    return out


@contextmanager
def span(name: str, context: Context | None = None, **values: Any) -> Iterator[Span]:
    """A current span that marks a failure by exception class only.

    OpenTelemetry records an exception's message on the span by default, and the guard's and
    DuckDB's messages quote the SQL and its values.
    """
    with tracer.start_as_current_span(
        name,
        context=context,
        attributes=attributes(**values),
        record_exception=False,
        set_status_on_exception=False,
    ) as current:
        try:
            yield current
        except BaseException as e:
            current.set_status(Status(StatusCode.ERROR, type(e).__name__))
            raise


def _clean(s: ReadableSpan) -> ReadableSpan:
    kept = {
        k: v for k, v in (s.attributes or {}).items() if k.startswith("schemalab.") or k in _HTTP
    }
    why = s.status.description
    status = Status(s.status.status_code, why if why and _LABEL.fullmatch(why) else None)
    return ReadableSpan(
        name=s.name,
        context=s.context,
        parent=s.parent,
        resource=s.resource,
        attributes=kept,
        events=(),  # exception events carry messages and stack traces
        links=s.links,
        kind=s.kind,
        status=status,
        start_time=s.start_time,
        end_time=s.end_time,
        instrumentation_scope=s.instrumentation_scope,
    )


class _Safe(SpanExporter):
    def __init__(self, inner: SpanExporter) -> None:
        self.inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self.inner.export([_clean(s) for s in spans])

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


def safe(exporter: SpanExporter) -> SpanExporter:
    """`exporter`, sending only allow-listed attributes, no events, identifier-only statuses."""
    return _Safe(exporter)


def provider(
    exporter: SpanExporter,
    service: str,
    processor: Callable[[SpanExporter], Any] = BatchSpanProcessor,
) -> TracerProvider:
    """A provider whose every span leaves through `safe()`, marked as Schemalab's own."""
    made = TracerProvider(resource=Resource.create({"service.name": service}))
    made.add_span_processor(processor(safe(exporter)))
    setattr(made, _OURS, True)
    return made


# FastAPI's native telemetry, all off. Its logs signal records exception messages and stack
# traces; metrics are not used.
_OFF: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def through(current: Any) -> TelemetryConfig:
    """FastAPI telemetry settings that trace requests through `current` only if it is ours.

    Any other provider (set by an auto-instrumentation wrapper, say) has no export filter, and
    request spans carry URLs, the caller and exception messages: tracing stays off.
    """
    if not getattr(current, _OURS, False):
        logger.warning("Another OpenTelemetry provider is set; requests will not be traced.")
        return TelemetryConfig(**_OFF)
    on = TelemetryConfig(**_OFF)
    on["tracing"] = on["operation_spans"] = True
    on["tracer_provider"] = current
    return on


def telemetry(service: str) -> TelemetryConfig:
    """FastAPI(telemetry=...) for this service: off unless an OTLP endpoint is set."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return TelemetryConfig(**_OFF)
    current = trace.get_tracer_provider()
    if not isinstance(current, TracerProvider):  # still the default no-op: install ours
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        current = provider(OTLPSpanExporter(), service)
        trace.set_tracer_provider(current)
    return through(current)
