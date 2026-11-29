"""The MCP tools: Schemalab's sample data through the same safety layer as the web app."""

from pathlib import Path

import duckdb
import litellm
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from schemalab import mcp_server as tools
from tests.agent.scripted import MODEL, ScriptedGateway


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "samples.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE TABLE mi_insurance (name VARCHAR, year INTEGER, value DOUBLE)")
        con.execute(
            "INSERT INTO mi_insurance SELECT 'County ' || i, 2014 + i % 9, i FROM range(500) t(i)"
        )
    return path


@pytest.fixture
def mixed(db: Path) -> Path:
    """The sample database with a table that is not sample data, as a mispointed path would."""
    with duckdb.connect(str(db)) as con:
        con.execute("CREATE TABLE secret_extra (v INTEGER); INSERT INTO secret_extra VALUES (42)")
    return db


def test_list_datasets_names_each_with_its_tables_licence_and_whether_it_is_loaded(
    db: Path,
) -> None:
    found = {d["name"]: d for d in tools.list_datasets(db)}
    assert found["michigan_insurance"]["tables"] == ["mi_insurance"]
    assert "taxi_trips" in found["nyc_taxi"]["tables"]
    assert all(d["description"] and "license" in d for d in found.values())
    assert found["michigan_insurance"]["loaded"] is True
    assert found["olist"]["loaded"] is False


def test_describe_schema_of_a_dataset_not_built_here_says_how_to_build_it(db: Path) -> None:
    with pytest.raises(ToolError, match=r"schemalab\.datasets"):
        tools.describe_schema(db, "olist")


def test_a_missing_sample_database_says_how_to_build_it(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match=r"schemalab\.datasets"):
        tools.describe_schema(tmp_path / "none.duckdb", "michigan_insurance")


def test_run_sql_reaches_only_the_sample_tables(mixed: Path) -> None:
    with pytest.raises(ToolError):
        tools.run_sql(mixed, "SELECT v FROM secret_extra")
    assert tools.run_sql(mixed, "SELECT count(*) AS n FROM mi_insurance")["rows"] == [[500]]


def test_ask_refuses_a_database_that_holds_more_than_sample_data(mixed: Path) -> None:
    with pytest.raises(ToolError, match="only on the sample database"):
        tools.ask(mixed, ScriptedGateway(), "What is in secret_extra?")


def test_describe_schema_gives_structure_and_never_values(db: Path) -> None:
    text = tools.describe_schema(db, "michigan_insurance")
    assert "mi_insurance (500 rows)" in text
    assert "year INTEGER" in text
    assert "County" not in text


def test_describe_schema_of_an_unknown_dataset_lists_the_real_ones(db: Path) -> None:
    with pytest.raises(ToolError, match="nyc_taxi"):
        tools.describe_schema(db, "secrets")


def test_run_sql_answers_through_the_guard_with_a_row_cap(db: Path) -> None:
    got = tools.run_sql(db, "SELECT year, count(*) AS n FROM mi_insurance GROUP BY year")
    assert got["columns"] == ["year", "n"] and len(got["rows"]) == 9
    wide = tools.run_sql(db, "SELECT * FROM mi_insurance")
    assert len(wide["rows"]) == tools.MAX_ROWS and wide["truncated"] is True


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE mi_insurance",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM mi_insurance; DELETE FROM mi_insurance",
        "SELECT nope FROM mi_insurance",
    ],
)
def test_a_refused_or_failing_query_is_a_tool_error(db: Path, sql: str) -> None:
    with pytest.raises(ToolError):
        tools.run_sql(db, sql)
    assert tools.run_sql(db, "SELECT count(*) AS n FROM mi_insurance")["rows"] == [[500]]


def test_ask_returns_the_answer_with_its_sql_and_confidence(db: Path) -> None:
    gw = ScriptedGateway(
        "Count the rows.", "SELECT count(*) AS n FROM mi_insurance", '{"ok": true}'
    )
    got = tools.ask(db, gw, "How many rows are there?")
    assert got["sql"].upper().startswith("SELECT COUNT(*)")  # as the guard rewrote it
    assert got["confidence"] in {"high", "medium", "low"}
    assert got["tables"] == ["mi_insurance"]
    assert "500" in got["answer"]


def test_ask_returns_its_rows_up_to_the_cap(db: Path) -> None:
    gw = ScriptedGateway("List them.", "SELECT name FROM mi_insurance", '{"ok": true}')
    got = tools.ask(db, gw, "List every county row.")
    assert got["columns"] == ["name"]
    assert len(got["rows"]) == tools.MAX_ROWS and got["truncated"] is True


def test_ask_says_what_went_wrong_when_no_model_answers(db: Path) -> None:
    down = litellm.APIConnectionError("connection refused", llm_provider="ollama", model=MODEL)
    gw = ScriptedGateway(down)
    with pytest.raises(ToolError, match="Ollama is running"):
        tools.ask(db, gw, "How many rows are there?")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_a_client_over_stdio_sees_four_read_only_tools_and_can_query(db: Path) -> None:
    import os
    import sys

    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    src = str(Path(__file__).resolve().parents[1] / "src")
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "schemalab.mcp_server"],
        env={**os.environ, "PYTHONPATH": src, "SCHEMALAB_DB_PATH": str(db)},
    )
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        listed = await session.list_tools()
        names = sorted(t.name for t in listed.tools)
        assert names == ["ask", "describe_schema", "list_datasets", "run_sql"]
        assert all(t.annotations and t.annotations.read_only_hint for t in listed.tools)
        # ask sends the question to a model provider: open world, so clients ask first.
        open_world = {
            t.name for t in listed.tools if t.annotations and t.annotations.open_world_hint
        }
        assert open_world == {"ask"}
        ok = await session.call_tool("run_sql", {"sql": "SELECT count(*) AS n FROM mi_insurance"})
        assert not ok.is_error and "500" in str(ok.content)
        refused = await session.call_tool("run_sql", {"sql": "DROP TABLE mi_insurance"})
        assert refused.is_error


def test_stdout_carries_only_protocol_messages_even_when_the_model_is_down(db: Path) -> None:
    # LiteLLM prints a "Give Feedback / Get Help" banner on failures; on stdout it would
    # corrupt the JSON-RPC stream a client reads.
    import json
    import os
    import subprocess
    import sys

    src = str(Path(__file__).resolve().parents[1] / "src")
    env = {
        **os.environ,
        "PYTHONPATH": src,
        "SCHEMALAB_DB_PATH": str(db),
        "SCHEMALAB_MODELS": '["ollama_chat/llama3.1"]',
        "SCHEMALAB_OLLAMA_API_BASE": "http://127.0.0.1:9",  # nothing listens: refused at once
    }
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "ask", "arguments": {"question": "How many rows?"}},
        },
    ]
    proc = subprocess.Popen(
        [sys.executable, "-m", "schemalab.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=env,
    )
    assert proc.stdin and proc.stdout
    for m in messages:
        proc.stdin.write(json.dumps(m) + "\n")
    proc.stdin.flush()
    replies = []
    try:
        while not any(r.get("id") == 2 for r in replies):
            line = proc.stdout.readline()
            assert line, "the server closed stdout before answering"
            if line.strip():
                replies.append(json.loads(line))  # a banner line would fail here
    finally:
        proc.kill()
        proc.wait()
        proc.stdin.close()
        proc.stdout.close()
    answer = next(r for r in replies if r.get("id") == 2)
    assert answer["result"]["isError"] is True
    assert "Ollama" in json.dumps(answer)  # says what to check


def test_ask_fails_closed_on_a_file_it_cannot_read(tmp_path: Path) -> None:
    junk = tmp_path / "junk.duckdb"
    junk.write_bytes(b"not a database")
    with pytest.raises(ToolError, match="only on the sample database"):
        tools.ask(junk, ScriptedGateway(), "Anything?")


def test_the_analyst_held_to_some_tables_cannot_see_or_query_others(mixed: Path) -> None:
    from schemalab.agent.graph import run_agent

    gw = ScriptedGateway(
        "Read it.",
        "SELECT v FROM secret_extra",
        "SELECT v FROM secret_extra",
        "SELECT v FROM secret_extra",
    )
    events = list(run_agent("What is v?", mixed, gw, tables=["mi_insurance"], public=True))
    assert "secret_extra" not in gw.prompt(0)  # not in the schema the model is shown
    assert events[-1]["step"] == "error" and events[-1]["stage"] == "guard"


def test_a_model_failure_names_what_to_check_but_not_the_providers_text(db: Path) -> None:
    down = litellm.APIConnectionError(
        "secret-ish provider detail", llm_provider="ollama", model=MODEL
    )
    with pytest.raises(ToolError) as caught:
        tools.ask(db, ScriptedGateway(down), "How many rows are there?")
    assert "secret-ish" not in str(caught.value)
    assert "Ollama is running" in str(caught.value)


def test_a_model_failure_is_logged_by_model_and_error_class_only(
    db: Path, caplog: pytest.LogCaptureFixture
) -> None:
    leaky = "auth failed for https://user:hunter2@llm.example/v1?key=sk-abc123"
    down = litellm.APIConnectionError(leaky, llm_provider="ollama", model=MODEL)
    with pytest.raises(ToolError):
        tools.ask(db, ScriptedGateway(down), "How many rows are there?")
    logged = caplog.text
    assert MODEL in logged and "APIConnectionError" in logged
    assert "hunter2" not in logged and "sk-abc123" not in logged


def test_a_failure_line_that_only_looks_like_a_model_is_never_logged(
    db: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A provider's message spanning lines can hold "name: Word:" shapes of its own.
    leaky = "refused\nuser:hunter2: Leak: rest"
    down = litellm.APIConnectionError(leaky, llm_provider="ollama", model=MODEL)
    with pytest.raises(ToolError):
        tools.ask(db, ScriptedGateway(down), "How many rows are there?")
    assert "hunter2" not in caplog.text and MODEL in caplog.text
