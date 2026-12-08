# Schemalab

An open-source lab for learning relational databases, with an AI data analyst that runs on free, local models.

Students, professors and TAs use it to see what a database course usually only describes: a lost update between two real PostgreSQL sessions, a schema decomposed into BCNF step by step, a query plan with real timings. The analyst answers plain-English questions about your data, and every query it writes passes a safety guard before it touches the data.

[![CI](https://github.com/spacedust10/Schemalab/actions/workflows/ci.yml/badge.svg)](https://github.com/spacedust10/Schemalab/actions/workflows/ci.yml)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

> **Status: v0.3 released; v1.0 next.** The analyst works end to end in the browser with every step shown live, behind the SQL safety layer and a join guard. The database lab (v0.2) and the data platform (v0.3: transaction patterns, pipelines, assignments and teaching tools, a lakehouse with ordered models, quality gates and lineage) are in place; see [Roadmap](#roadmap).

## What it will do

**Learning lab**
- ER designer: describe a schema in English or draw it, then get Chen and crow's-foot diagrams and DDL for PostgreSQL, MySQL, SQL Server, Oracle and SQLite.
- Normalization: FD closure, candidate keys, 1NF to BCNF checks, and decompositions with lossless-join and dependency-preservation proofs. Computed exactly; the model only explains.
- Transaction lab: two live PostgreSQL sessions side by side. Switch the isolation level and watch lost updates, phantoms and write skew appear or disappear, with locks and row versions shown live.
- Schedule checker, recovery simulator, query-plan viewer, and benchmarks of DuckDB against PostgreSQL on TPC-H data.
- Teaching tools: assignments with hidden test databases, an auto-grader with partial credit, a hints-only tutor mode and an exam mode with AI off.

**AI data analyst**
- Ask a question in plain English and get an answer, a chart, the exact SQL, the tables used and a confidence label.
- Only the schema is sent to the model, never your rows, unless you opt in.
- Runs on Ollama locally, with free cloud tiers as a fallback. No paid API keys.

## How model-written SQL is kept safe

Model output is treated as untrusted input. A query reaches the data only through `run_query`, which applies two independent layers:

1. **Parser guard** ([`guards/sql.py`](src/schemalab/guards/sql.py)). The SQL is parsed with sqlglot and must be exactly one `SELECT` (or `UNION` and similar), with no write, DDL or session command anywhere in the tree, no table functions or file paths in `FROM`, no host-reading functions, and only allow-listed tables. CTE names count only inside the query that defines them. The guard returns normalized SQL, and that is what runs, so the text that was checked is the text that executes.
2. **Locked engine** ([`guards/engine.py`](src/schemalab/guards/engine.py)). The DuckDB connection is read-only, has external access off (no files, no network), cannot load extensions, and locks its configuration so a query cannot undo any of this.

Each query also gets a row cap and a time budget, after which it is interrupted. The tests run about 60 attack queries against the guard and run raw SQL against the engine with no guard in front, so each layer is proven on its own. Each rule was disabled in turn to confirm that a test fails without it.

## Quick start

Requirements: Docker, and [Ollama](https://ollama.com) for local models.

```bash
git clone https://github.com/spacedust10/Schemalab
cd Schemalab
cp .env.example .env
./scripts/lake-env.sh   # random secrets for the lakehouse, added to .env once
docker compose up
```

- Web UI: http://localhost:3000
- API docs: http://localhost:8000/docs

If ports 3000 or 8000 are already in use, set `WEB_PORT` or `API_PORT` in `.env`. Both are published on 127.0.0.1 only. Postgres is not published, so a local Postgres on 5432 does not clash.

### Sample data

```bash
uv run python -m schemalab.datasets
```

This downloads the sample datasets, checks each file against a pinned SHA-256, and builds `data/samples/schemalab.duckdb`. Data files are never committed to the repo.

### Try the analyst

With the stack running, Ollama up (`ollama pull llama3.1`) and the sample data built, open http://localhost:3000, create an account and ask a question. The answer leads with a one-line finding and a chart; the panel on the right shows the plan, every SQL attempt with what the guard, the database and the reviewer made of it, and where the answer came from.

From the terminal instead:

```bash
uv run python scripts/demo.py "What is the average fare by pickup borough?"
```

This signs in a local demo account and prints each step as it streams: the plan, the SQL for each attempt, the rows, the critic's verdict, and the answer with its confidence and provenance. The interactive API docs at http://localhost:8000/docs cover every endpoint; use **Authorize** with the token from `/auth/register` or `/auth/login`.

### Use your own data

Open **Your data** to upload a file of up to 50 MB:

- **.csv** becomes one table.
- **.xlsx** becomes one table per sheet.
- **.sql** loads a whole database dump from `pg_dump`, `mysqldump` or SQLite's `.dump`, keeping its tables, rows and primary and foreign keys. Nothing in the file is run: it is parsed, only `CREATE TABLE`, `INSERT ... VALUES` and `COPY` data are used, and every other statement is listed as skipped.

Each table gets a column profile (type, share empty, distinct values, range), and a dump gets an overview of its relationships. Tables are visible only to you. On the Ask page, choose **Your tables** to ask about them; the model is told column names, types and keys, not rows.

### Measure the analyst

`evals/questions.yaml` holds 54 questions over the sample data, each with a reference query. The harness scores execution accuracy (does the analyst's result match the reference result) and accuracy per confidence label:

```bash
uv run python -m schemalab.evals --critic both
```

Results so far are in [evals/RESULTS.md](evals/RESULTS.md).

### Use it from an MCP client

`schemalab-mcp` is an MCP server over stdio for a local client such as Claude Desktop. It offers four read-only tools over the public sample data, all through the same SQL guard as the web app: `list_datasets`, `describe_schema` (structure, never values), `run_sql` (one SELECT over the sample tables only, joins checked, at most 200 rows, time-limited) and `ask` (the analyst's answer with its SQL and rows; needs a configured model, Ollama by default). Your uploads are not reachable from it. Add it to the client's config, for example:

```json
{
  "mcpServers": {
    "schemalab": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/Schemalab", "schemalab-mcp"]
    }
  }
}
```

### See where the time goes

Tracing is off by default. To turn it on, add `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318` to `.env` and start the stack with the `tracing` profile:

```bash
docker compose --profile tracing up -d
```

Jaeger's UI is then at http://localhost:16686. Each question is one trace: the request, each agent step, each model call (model, tokens, latency, fallbacks) and each guarded query (rows, outcome). Spans never carry the question, a prompt, the answer, SQL text or a row value, and a test enforces that. Jaeger keeps traces in memory, so they are gone when it stops.

## Development

Python 3.12 with [uv](https://docs.astral.sh/uv/); Node 22 for the web app.

```bash
uv sync
uv run pre-commit install
uv run pytest
```

```bash
cd apps/web && npm ci && npm run dev
```

Every change is made test-first. CI runs ruff, strict mypy, pytest, `npm audit`, ESLint with zero warnings allowed, a type check, a production build, and a smoke test of the full Compose stack. CI actions are pinned to commit SHAs, and `npm audit` and the lockfiles are checked on every run.

## Project layout

```
apps/web/              Next.js UI
src/schemalab/
  api/                 FastAPI app
  guards/              SQL guard, locked engine, guarded execution
  datasets.py          sample dataset loader
  lakehouse.py         lakehouse model checks and the client for ingest
ingest/                lakehouse loader: dlt into DuckLake on Garage (its own DuckDB 1.5)
scripts/               smoke test, demo, lake-env.sh
tests/
docs/
  design_principles.md rules every chart and view follows
  decisions.md         technical decisions and their reasons
```

## Roadmap

| Release | Scope |
|---|---|
| v0.1 | SQL safety layer, model gateway, analyst agent with retries, provenance, eval harness, first UI |
| v0.2 | ER designer, normalization engine, transaction lab, schedule checker, recovery simulator, query plans, TPC-H benchmarks |
| v0.3 | Enterprise transaction patterns, teaching tools, ingestion, dbt models, data quality gates, lineage |
| v1.0 | Statistics and ML toolkit, Python sandbox, MCP server, PII masking, tracing, hosted demo |

## License

[Apache-2.0](LICENSE)
