"""Ingest's request spans leave with the route, never the lake, table or error text."""

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ingest.tracing import safe, through


def test_a_failing_request_exports_its_route_and_nothing_it_carried() -> None:
    exported = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(safe(exported)))
    provider._schemalab_safe = True  # what telemetry() marks its own provider with
    app = FastAPI(telemetry=through(provider))

    @app.get("/lakes/{name}/tables/{table}")
    def table(name: str, table: str) -> None:
        raise RuntimeError(f"Binder Error: no column zebulon in {table}")

    resp = TestClient(app, raise_server_exceptions=False).get("/lakes/u7/tables/zebulon_orders?v=1")
    assert resp.status_code == 500
    spans = exported.get_finished_spans()
    assert any(
        (s.attributes or {}).get("http.route") == "/lakes/{name}/tables/{table}" for s in spans
    )
    dump = json.dumps(
        [(s.name, dict(s.attributes or {}), list(s.events), s.status.description) for s in spans],
        default=str,
    )
    assert "zebulon" not in dump and "u7" not in dump


def test_a_provider_someone_else_set_is_never_traced_through() -> None:
    theirs = InMemorySpanExporter()
    foreign = TracerProvider()
    foreign.add_span_processor(SimpleSpanProcessor(theirs))
    app = FastAPI(telemetry=through(foreign))

    @app.get("/lakes/{name}")
    def lake(name: str) -> None:
        raise RuntimeError(name)

    assert TestClient(app, raise_server_exceptions=False).get("/lakes/u7").status_code == 500
    assert theirs.get_finished_spans() == ()
