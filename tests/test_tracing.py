"""Traces show where time goes, and never what was asked, written or found."""

import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from schemalab import tracing
from schemalab.api.main import create_app, get_gateway
from schemalab.tracing import attributes
from tests.agent.scripted import ScriptedGateway
from tests.conftest import register

QUESTION = "How many customers live in Ypsilanti?"
SQL = "SELECT count(*) AS n FROM customers"

ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"
_EXPORTER = InMemorySpanExporter()
# Built the way setup() builds the real one, through the same export filter, so these tests
# see what Jaeger would.
_PROVIDER = tracing.provider(_EXPORTER, "schemalab-api", SimpleSpanProcessor)


@pytest.fixture(autouse=True)  # before `app`, which reads the endpoint when it is built
def spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    # The global provider can be set once per process; every test here shares it.
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(_PROVIDER)
    monkeypatch.setenv(ENDPOINT, "http://jaeger:4318")
    _EXPORTER.clear()
    yield _EXPORTER


def test_only_known_keys_with_plain_values_become_attributes() -> None:
    got = attributes(
        node="plan",
        model="ollama_chat/llama3.1",
        rows=10,
        question=QUESTION,
        sql=SQL,
        prompt="system prompt",
        attempt=1,
    )
    assert got == {
        "schemalab.node": "plan",
        "schemalab.model": "ollama_chat/llama3.1",
        "schemalab.rows": 10,
        "schemalab.attempt": 1,
    }


def test_a_free_text_value_is_dropped_even_under_a_known_key() -> None:
    # A label key only takes short labels; anything that looks like text or SQL is dropped.
    assert attributes(outcome=SQL, node="x" * 200) == {}


def _ask(app: FastAPI, client: TestClient) -> None:
    gw = ScriptedGateway("Count customers.", SQL, '{"ok": true}')
    app.dependency_overrides[get_gateway] = lambda: gw
    with client.stream(
        "POST", "/ask", json={"question": QUESTION}, headers=register(client)
    ) as resp:
        assert resp.status_code == 200
        "".join(resp.iter_text())


def _by_name(found: tuple[ReadableSpan, ...], name: str) -> ReadableSpan:
    [span] = [s for s in found if s.name == name]
    return span


def test_an_ask_is_traced_step_by_step_down_to_model_calls_and_queries(
    app: FastAPI, client: TestClient, spans: InMemorySpanExporter
) -> None:
    _ask(app, client)
    found = spans.get_finished_spans()
    names = [s.name for s in found]
    for name in ["agent.ask", "agent.schema", "agent.plan", "agent.write_sql", "agent.run"]:
        assert name in names
    assert names.count("llm.complete") == 3  # plan, SQL, critic
    assert "sql.run" in names
    ask = _by_name(found, "agent.ask")
    plan = _by_name(found, "agent.plan")
    assert plan.parent is not None and plan.parent.span_id == ask.context.span_id
    llm = [s for s in found if s.name == "llm.complete"]
    assert all(s.parent is not None for s in llm)
    assert {s.parent.span_id for s in llm if s.parent} <= {s.context.span_id for s in found}
    sql = _by_name(found, "sql.run")
    assert sql.attributes is not None and sql.attributes["schemalab.rows"] == 1
    # The whole ask is one trace, from the HTTP request down (signing up is another).
    ours = [s for s in found if s.name.startswith(("agent.", "llm.", "sql.", "POST /ask"))]
    assert any(s.name == "POST /ask" for s in ours)
    assert len({s.context.trace_id for s in ours}) == 1


def test_no_span_carries_the_question_the_sql_or_a_value(
    app: FastAPI, client: TestClient, spans: InMemorySpanExporter
) -> None:
    _ask(app, client)
    text = json.dumps([dict(s.attributes or {}) for s in spans.get_finished_spans()], default=str)
    assert "Ypsilanti" not in text
    assert "count(*)" not in text.lower()
    assert "Count customers" not in text


def test_a_refused_or_failing_query_leaves_no_sql_in_events_or_status(
    app: FastAPI, client: TestClient, spans: InMemorySpanExporter
) -> None:
    # Two bad tries, then a good one: the guard's refusal and DuckDB's binder error both quote
    # the SQL, and neither message may reach a trace.
    gw = ScriptedGateway(
        "Count.",
        "DROP TABLE zebulon_secret",
        "SELECT zebulon_secret FROM customers",
        SQL,
        '{"ok": true}',
    )
    app.dependency_overrides[get_gateway] = lambda: gw
    with client.stream(
        "POST", "/ask", json={"question": QUESTION}, headers=register(client)
    ) as resp:
        "".join(resp.iter_text())
    found = spans.get_finished_spans()
    failed = [s for s in found if s.name == "sql.run" and not s.status.is_ok]
    assert len(failed) == 2
    dump = json.dumps(
        [
            {
                "attributes": dict(s.attributes or {}),
                "events": [(e.name, dict(e.attributes or {})) for e in s.events],
                "status": s.status.description,
            }
            for s in found
        ],
        default=str,
    )
    assert "zebulon" not in dump.lower()
    assert "Ypsilanti" not in dump


def test_the_request_layer_exports_the_route_not_the_url_the_caller_or_the_error(
    app: FastAPI, spans: InMemorySpanExporter
) -> None:
    @app.get("/boom/{who}")
    def boom(who: str, sql: str = "") -> None:
        raise RuntimeError(f"bad SQL for {who}: {sql}")

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get(
        "/boom/zebulon@example.com?sql=SELECT+zebulon", headers={"user-agent": "zebulon-agent"}
    )
    assert resp.status_code == 500
    found = spans.get_finished_spans()
    server = [s for s in found if s.attributes and s.attributes.get("http.route") == "/boom/{who}"]
    assert server, [s.name for s in found]
    dump = json.dumps(
        [
            {
                "name": s.name,
                "attributes": dict(s.attributes or {}),
                "events": [(e.name, dict(e.attributes or {})) for e in s.events],
                "status": s.status.description,
            }
            for s in found
        ],
        default=str,
    )
    assert "zebulon" not in dump.lower()
    assert "testclient" not in dump.lower()  # the client address


def test_without_an_endpoint_no_request_is_traced(
    spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ENDPOINT)
    assert TestClient(create_app()).get("/health").status_code == 200
    assert not [s for s in spans.get_finished_spans() if s.name.startswith("GET /health")]


def test_a_provider_someone_else_set_is_never_traced_through() -> None:
    # Theirs has no export filter: tracing requests through it would send URLs and messages.
    theirs = InMemorySpanExporter()
    foreign = TracerProvider()
    foreign.add_span_processor(SimpleSpanProcessor(theirs))
    app = FastAPI(telemetry=tracing.through(foreign))

    @app.get("/x/{who}")
    def x(who: str) -> None:
        raise RuntimeError(who)

    assert TestClient(app, raise_server_exceptions=False).get("/x/zebulon").status_code == 500
    assert theirs.get_finished_spans() == ()
