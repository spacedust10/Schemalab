# Decision log

Technical choices and why they were made. When a decision changes, add a new row rather than editing the old one.

| Date | Decision | Reason |
|---|---|---|
| 2026-11-07 | Clean-room build; no code taken from earlier text-to-SQL demos | Those projects had no license and ran model SQL unchecked |
| 2026-11-07 | Free and local models only (Ollama, plus free tiers of Groq and Google AI Studio) | Runs with no paid keys; data can stay on the machine |
| 2026-11-07 | DuckDB plus a sqlglot guard at the core | Fast local analytics; safety checked on the parse tree, not with string matching |
| 2026-11-07 | LangGraph for the agent | Stateful retries and human-in-the-loop steps |
| 2026-11-07 | Normalization and serializability checks are algorithmic; the LLM only explains them | Exact answers for teaching; no invented grades |
| 2026-11-07 | Apache-2.0 license | Explicit patent grant |
| 2026-11-07 | Next.js, not Streamlit | The transaction lab and the custom views need full control of the UI |
| 2026-11-07 | DuckLake, not Iceberg | Same ACID and time-travel features on MinIO with much less setup |
| 2026-11-07 | Pandera for data quality | Fails a load on bad data with less config than Great Expectations |
| 2026-11-07 | OpenLineage events written to a file and drawn in the UI | Same lineage data without running Marquez |
| 2026-11-07 | LanceDB, StatsForecast, FLAML | Embedded or lightweight options with the needed features |
| 2026-11-07 | gVisor sandbox in Linux CI; locked-down Docker on macOS | gVisor does not run on macOS Docker Desktop |
| 2026-11-07 | One `src/schemalab` package | A top-level `platform` package would shadow the stdlib module |
| 2026-11-08 | Two-layer SQL safety: parser guard, then a locked read-only DuckDB connection | Either layer alone has gaps; each layer has tests that run without the other |
| 2026-11-08 | Run the guard's normalized SQL, never the raw model text | What was checked is exactly what runs |
| 2026-11-08 | Sample data is downloaded and checksummed, never committed | Keeps the repo small and respects each dataset's license |
| 2026-11-08 | Test-first development for every change, config included | The first review found problems no check had caught |
| 2026-11-15 | Garage, not MinIO, for the lake's object storage | MinIO's community edition is archived and ships no images; Garage has a single-node mode, versioned images and per-bucket keys |
| 2026-11-15 | dlt runs in its own `ingest` service on DuckDB 1.5; the API stays on 2.0 | dlt pins `duckdb<2`. The DuckLake catalog stays at format 1.0, which both read |
| 2026-11-15 | The API never holds lake credentials | Ingest publishes silver and gold to a DuckDB file that Ask opens with the locked engine; only ingest has the S3 key and the catalog password |
| 2026-11-15 | Lake models are checked twice: the sqlglot guard in the API, then DuckDB's own parse in ingest | DuckLake's catalog is reachable through `postgres_query` even after lockdown; both checks refuse table functions and other catalogs |
| 2026-11-15 | Lake secrets have no defaults in Compose | `scripts/lake-env.sh` writes random ones to `.env`; a committed default would be a working key |
| 2026-11-15 | Ingest reaches the internet only through a Squid proxy that allows HTTPS CONNECT to the USGS and Google Sheets hosts | The code's fixed hosts are one wall; the network is a second, against a bug or a compromised dependency. Ingest sits on internal networks only, and dlt's telemetry is off |
| _open_ | MetricFlow or Cube for the semantic layer | Decide when the data platform is built |
| 2026-11-15 | Neither, for now: a declared join graph that the guard checks every analyst query against | MetricFlow needs a dbt project, Cube a Node service, and the Ibis-based options do not run on DuckDB 2.0 yet. Wrong joins were the eval's worst failures, and a graph from upload keys and the sample registry stops them with no new service |
| 2026-11-15 | Joins go unchecked, and answers say so, when the data declares no keys | Guessing keys from column names would certify the very joins the guard exists to stop |
| 2026-11-18 | Lake models are ordered dbt-style, without dbt: each runs after the silver models it reads, found by sqlglot and sorted with `graphlib` | dbt-duckdb installs next to dlt (54 to 86 packages), but it renders models through Jinja, where a user's model could read the lake's S3 key with `env_var` and the SQL guard cannot see; it also builds each model on its own, which breaks one snapshot per run |
| 2026-11-18 | Quality gates are not-null and unique checks per model, run in ingest before the run commits | They catch the two failures that silently corrupt joins and totals; a check outside the transaction could only report bad data after it was published. Accepted values and row-count drift wait until someone needs them |
| 2026-11-28 | Lineage is computed from the saved model SQL with `sqlglot.lineage`, not recorded from runs, and drawn with the page's own SVG | It needs no new service or library, shows before the first run, and traces through unbuilt silver models via `sources`. A column it cannot trace is shown as not traced, never guessed |
| 2026-11-28 | Tracing with the OpenTelemetry SDK and FastAPI instrumentation, our own spans, and Jaeger all-in-one as an opt-in Compose profile; no LLM auto-instrumentation | OpenInference and OpenLLMetry record prompts and outputs by default, which breaks the schema-only rule. Our spans take attributes only through an allow-list of keys, with labels limited to short identifiers. Jaeger is one Apache-2.0 container; Phoenix is ELv2 and Langfuse needs ClickHouse, Redis and S3. Every span is also filtered at export, because FastAPI's instrumentation records full URLs, the caller and exception messages |
| 2026-11-28 | Data quality and lineage were built without Pandera or OpenLineage (supersedes the 2026-11-07 rows "Pandera for data quality" and "OpenLineage events written to a file and drawn in the UI") | Quality checks run as SQL inside ingest's transform transaction (Day 22), and lineage is computed from the model SQL with sqlglot (Day 23); both needed no new dependency and fit the DuckLake runs |
| 2026-11-28 | Request spans come from FastAPI's native telemetry, given our filtered provider explicitly; tracing fails closed (replaces the opentelemetry-instrumentation-fastapi part of the tracing row above) | FastAPI 0.16x emits its own spans through the global provider, so a provider set by anything else would have received them unfiltered. Now FastAPI traces only through a provider Schemalab built, with its metrics and logs signals off (logs carry exception messages and stack traces); with no endpoint, or another provider set, all of it is off. One dependency fewer |
| 2026-11-28 | Jaeger's UI is published from a network only Jaeger joins, which can route out | Docker publishes no port from an internal network (checked). A separate UI container would need shared storage, which the in-memory store cannot give. Jaeger is opt-in, pinned, holds only filtered spans and no secrets, and nothing else shares that network |
| 2026-11-28 | Personal data in users' tables is found with rules, not Microsoft Presidio | Presidio without a spaCy model is about 127 MB of dependencies and finds the same kinds of value as about 50 lines of rules (email, phone, card, IP, SSN), and no names; with a model it is about 400 MB more. Column-name rules catch name, address and birth-date columns that value patterns cannot. The guard applies to uploads and the lakehouse, never to the public sample data, whose `name` column holds county names |
| 2026-11-29 | MCP server over stdio only, with the official `mcp` SDK, read-only tools and the sample data only | The current spec's HTTP transport needs an OAuth 2.1 resource server with audience checks, which v1.0 does not need for a local client. Stdio has no user identity, so uploads, which belong to accounts, stay out. Every tool goes through the same guard as the web app, so a client's model gets no wider access than the analyst |
