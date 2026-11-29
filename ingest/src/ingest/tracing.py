"""OpenTelemetry for ingest: request timings only, off unless an OTLP endpoint is set.

FastAPI traces only through the provider `telemetry()` builds, never another one, and every
span goes out through `safe()`, a copy of the API's filter in schemalab.tracing (the
services share no package; keep the two in step): only the route template, method and status
code leave, never the URL, path parameters such as table names, the caller, or exception
messages, which quote model SQL. ponytail: request spans only; add load and transform spans
with the API's attribute allow-list if request timings stop being enough.
"""

import logging
import os
import re
from collections.abc import Sequence
from typing import Any

from fastapi.telemetry import TelemetryConfig
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import Status

_HTTP = {
    "http.route",
    "http.method",
    "http.request.method",
    "http.status_code",
    "http.response.status_code",
}
_LABEL = re.compile(r"[A-Za-z0-9_.:/-]{1,64}")
_OURS = "_schemalab_safe"  # set on the provider telemetry() built, which filters every export
logger = logging.getLogger(__name__)


def _clean(s: ReadableSpan) -> ReadableSpan:
    why = s.status.description
    return ReadableSpan(
        name=s.name,
        context=s.context,
        parent=s.parent,
        resource=s.resource,
        attributes={k: v for k, v in (s.attributes or {}).items() if k in _HTTP},
        events=(),
        links=s.links,
        kind=s.kind,
        status=Status(s.status.status_code, why if why and _LABEL.fullmatch(why) else None),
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
    """`exporter`, sending only the request layer's route, method and status code."""
    return _Safe(exporter)


# FastAPI's native telemetry, all off. Its logs signal records exception messages and stack
# traces, which quote model SQL; metrics are not used.
_OFF: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def through(current: Any) -> TelemetryConfig:
    """FastAPI telemetry that traces through `current` only if it is ours; else all off."""
    if not getattr(current, _OURS, False):
        logger.warning("Another OpenTelemetry provider is set; requests will not be traced.")
        return TelemetryConfig(**_OFF)
    on = TelemetryConfig(**_OFF)
    on["tracing"] = on["operation_spans"] = True
    on["tracer_provider"] = current
    return on


def telemetry() -> TelemetryConfig:
    """FastAPI(telemetry=...) for ingest: off unless an OTLP endpoint is set."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return TelemetryConfig(**_OFF)
    current = trace.get_tracer_provider()
    if not isinstance(current, TracerProvider):  # still the default no-op: install ours
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        current = TracerProvider(resource=Resource.create({"service.name": "schemalab-ingest"}))
        current.add_span_processor(BatchSpanProcessor(safe(OTLPSpanExporter())))
        setattr(current, _OURS, True)
        trace.set_tracer_provider(current)
    return through(current)
