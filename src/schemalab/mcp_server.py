"""An MCP server for Schemalab's sample data: `schemalab-mcp`, over stdio only.

An MCP client (Claude Desktop, an IDE) gets four read-only tools that go through the same
safety layer as the web app: the schema without values, guarded SQL with a row cap and time
limit, and the analyst. Only the public sample data: users' uploads stay behind accounts, and
stdio has no user to check. No network transport, so nothing here listens on a port.

ponytail: stdio and the sample data only. For remote clients or users' own tables, add the
streamable HTTP transport behind an OAuth 2.1 resource server (the current spec requires one)
and resolve each token to a user's uploads.
"""

import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import litellm
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from schemalab.agent.graph import json_value, run_agent
from schemalab.agent.schema import describe_schema as schema_text
from schemalab.config import Settings
from schemalab.datasets import REGISTRY
from schemalab.guards.engine import open_readonly
from schemalab.guards.run import QueryTimeoutError, run_query
from schemalab.guards.sql import UnsafeSQLError
from schemalab.llm import Gateway, NoModelsError, gateway_from_settings

MAX_ROWS = 200  # enough to read; a client's model should aggregate rather than page through rows
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
# ask sends the question to a model provider: open world, and not idempotent, so a client can
# ask the user before calling it.
ASKS_A_MODEL = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=False, open_world_hint=True
)
logger = logging.getLogger(__name__)
SAMPLE_TABLES = frozenset(s.table for d in REGISTRY.values() for s in d.sources)
BUILD = "Build the sample data with: uv run python -m schemalab.datasets"


def _loaded(db: Path) -> set[str]:
    """The tables in the database file, or none if it is missing or unreadable."""
    if not db.exists():
        return set()
    try:
        with open_readonly(db) as con:
            return {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    except duckdb.Error:
        return set()


def list_datasets(db: Path) -> list[dict[str, Any]]:
    """Each sample dataset: its name, what it holds, its licence, its tables, and if it is here."""
    loaded = _loaded(db)
    return [
        {
            "name": d.name,
            "description": d.description,
            "license": d.license,
            "tables": [s.table for s in d.sources],
            "loaded": all(s.table in loaded for s in d.sources),
        }
        for d in REGISTRY.values()
    ]


def describe_schema(db: Path, dataset: str) -> str:
    """The dataset's tables, row counts and columns with types: structure, never values."""
    if dataset not in REGISTRY:
        raise ToolError(f"No dataset {dataset!r}. There are: {', '.join(REGISTRY)}.")
    tables = [s.table for s in REGISTRY[dataset].sources]
    if not set(tables) <= _loaded(db):
        raise ToolError(f"{dataset} is not loaded here. {BUILD}")
    return schema_text(db, tables)


def run_sql(db: Path, sql: str) -> dict[str, Any]:
    """One read-only SELECT over the sample tables only, through the SQL guard, joins
    checked, at most MAX_ROWS rows."""
    allowed = sorted(SAMPLE_TABLES & _loaded(db))
    if not allowed:
        raise ToolError(f"No sample data here. {BUILD}")
    try:
        result = run_query(db, sql, allowed, max_rows=MAX_ROWS, check_joins=True)
    except (UnsafeSQLError, QueryTimeoutError, duckdb.Error) as e:
        raise ToolError(str(e)) from None
    return {
        "columns": result.columns,
        "rows": [[json_value(v) for v in row] for row in result.rows],
        "truncated": result.truncated,
        "joins": result.joins,
    }


def ask(db: Path, gateway: Gateway, question: str, categories: bool = True) -> dict[str, Any]:
    """The analyst's answer to a question about the sample data, with the SQL and rows.

    The analyst reads every table in the file, so it runs only on a file that holds nothing
    but sample tables (public=True is right for those and nothing else). Result rows are not
    shared with the model: the client already gets them.
    """
    loaded = _loaded(db)  # empty for a file that cannot be read: refused, never assumed fine
    if not loaded or not loaded <= SAMPLE_TABLES:
        raise ToolError(f"ask runs only on the sample database. {BUILD}")
    events = list(
        run_agent(question, db, gateway, categories=categories, public=True, tables=sorted(loaded))
    )
    final = events[-1] if events else {}
    if final.get("step") != "answer":
        stage = final.get("stage", "the analyst")
        if stage == "model":
            failed = _models_and_errors(final.get("message", ""), gateway.models)
            logger.warning("no model answered: %s", failed)
            raise ToolError(
                "No model answered. Check that Ollama is running, or set GROQ_API_KEY or "
                "GEMINI_API_KEY."
            )
        raise ToolError(f"No answer ({stage} step): {final.get('message', 'it gave up')}")
    result = next(e for e in reversed(events) if e["step"] == "result")
    return {
        "answer": final["text"],
        "sql": final["provenance"]["sql"],
        "tables": final["provenance"]["tables"],
        "confidence": final["confidence"]["label"],
        "columns": result["columns"],
        "rows": result["rows"][:MAX_ROWS],
        "truncated": result["truncated"] or len(result["rows"]) > MAX_ROWS,
    }


def _models_and_errors(message: str, models: Sequence[str]) -> str:
    """Each failed model and its error class, from the gateway's message, without the error
    text: providers' messages can carry a base URL with credentials or a key. Only lines that
    start with one of the gateway's own models count; a provider's text can span lines."""
    found = []
    for line in message.splitlines():
        for model in models:
            rest = line.removeprefix(f"{model}: ")
            if rest != line and (error := re.match(r"\w+(?=:)", rest)):
                found.append(f"{model}: {error.group()}")
    return "; ".join(found) or "no details"


def build_server(settings: Settings) -> MCPServer:
    """The server, with each tool bound to the configured sample database and models."""
    db = Path(settings.db_path)
    server = MCPServer(
        "schemalab",
        instructions="Read-only access to Schemalab's public sample datasets. Start with "
        "list_datasets and describe_schema; run_sql takes one SELECT; ask runs the analyst.",
    )

    @server.tool(name="list_datasets", annotations=READ_ONLY)
    def _list() -> list[dict[str, Any]]:
        """List the sample datasets: descriptions, licences, tables and whether each is loaded."""
        return list_datasets(db)

    @server.tool(name="describe_schema", annotations=READ_ONLY)
    def _describe(dataset: str) -> str:
        """Tables, row counts, columns and types of one sample dataset. No row values."""
        return describe_schema(db, dataset)

    @server.tool(
        name="run_sql",
        annotations=READ_ONLY,
        description=f"Run one read-only DuckDB SELECT over the sample data (at most {MAX_ROWS} "
        "rows).",
    )
    def _run(sql: str) -> dict[str, Any]:
        return run_sql(db, sql)

    @server.tool(name="ask", annotations=ASKS_A_MODEL)
    def _ask(question: str) -> dict[str, Any]:
        """Ask Schemalab's analyst a question in English; it plans, writes and checks SQL.
        The question and the schema are sent to the configured model provider."""
        try:
            gateway = gateway_from_settings(settings)
        except NoModelsError as e:
            raise ToolError(f"No model is configured for the analyst: {e}") from None
        return ask(db, gateway, question, settings.share_sample_categories)

    return server


def main() -> None:
    # stdout carries the JSON-RPC stream; LiteLLM prints a feedback banner there on failures.
    litellm.suppress_debug_info = True
    build_server(Settings()).run()  # stdio


if __name__ == "__main__":
    main()
