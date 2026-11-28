"""OpenTelemetry for ingest: request timings only, off unless an OTLP endpoint is set.

Every span goes out through `safe()`, a copy of the API's filter in schemalab.tracing (the
services share no package; keep the two in step): only the route template, method and status
code leave, never the URL, path parameters such as table names, the caller, or exception
messages, which quote model SQL. ponytail: request spans only; add load and transform spans
with the API's attribute allow-list if request timings stop being enough.
"""

import os
import re
from collections.abc import Sequence

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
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


def setup(app: FastAPI) -> None:
    """Trace the app's requests; export, through `safe()`, only when an endpoint is set."""
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") and not isinstance(
        trace.get_tracer_provider(), TracerProvider
    ):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "schemalab-ingest"}))
        provider.add_span_processor(BatchSpanProcessor(safe(OTLPSpanExporter())))
        trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)
