# Changelog

## Unreleased

- Stats and ML on the Python page: five worked analyses fill in a query on the sample data and the code to run on it: describe a column (histogram, median marked), compare two groups (Welch's t-test, chi-square), fit a line (statsmodels, scatter with the fitted line), classify (scikit-learn, confusion matrix) and five-second AutoML (FLAML with LightGBM). Python writes each chart's takeaway title; the page draws it in the site's chart style, and refuses a chart spec that does not hang together. Packages now download only when code imports them: scipy, statsmodels, scikit-learn, LightGBM, XGBoost and FLAML are self-hosted and hash-checked like pandas, and the worker still has no network of its own.

- Python: a new page loads a query's result (sample data, your tables or your lakehouse; up to 5,000 rows, through the SQL guard) as a pandas DataFrame `df`, then runs your Python on it in the browser with Pyodide. Stop ends a run that will not finish. Python there has no network, so code you paste cannot call this site's API as you. Python, pandas and numpy are served from this site; the build downloads the package wheels once and checks each against the SHA-256 in Pyodide's lock file.

- MCP server: `schemalab-mcp` lets a local MCP client (Claude Desktop, an IDE) use the sample data over stdio, through four read-only tools: list_datasets (with whether each is loaded), describe_schema (no values), run_sql (sample tables only, through the SQL guard, join check, 200-row cap and time limit; a refusal is a tool error) and ask (the analyst's answer, SQL, confidence and up to 200 rows; marked as reaching a model provider, so a client can ask first, and held to the sample tables down to each query). Users' uploads are not reachable from it, it opens no port, and stdout carries only the protocol.

- Personal data guard: when you let the model see category values for your own tables, columns that look like personal data are left out and the schema says "values withheld" with the reason. A column is flagged by its name (name, email, phone, address, birth date and similar) or its values (emails, phone numbers, Luhn-valid card numbers, IP addresses, US Social Security numbers). The column profile marks flagged columns. People's names in a column named otherwise are not caught, and the page says so. The public sample data is unchanged.
- Fewer values reach the model by other routes: a database error sent back for a retry keeps only its first line, with values that are not table or column names, and anything shaped like personal data, masked (DuckDB quotes and echoes cell values in some errors). When result rows are shared with the model, columns that look personal are left out; you still see them.

- Tracing: with the Compose `tracing` profile, every question is one OpenTelemetry trace in Jaeger, from the request through each agent step to each model call (model, tokens, latency, fallbacks) and each guarded query (rows, outcome), plus ingest's requests. Spans never carry the question, a prompt, the answer, SQL text or a row value. Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set.

## 0.3.1 (2026-11-28)

A fix: lineage no longer costs minutes of CPU on every lakehouse page load.

- Lineage is bounded: it traces through the silver models a model reads directly (one hop), reports models wider than 100 columns as not traced, and is worked out once per change to the models or tables. Twenty chained wide models took minutes on every lakehouse page load; now at most a few seconds once.

## 0.3.0 (2026-11-28)

The data platform: teach, ingest, model, check and trace.

- Lineage: the lakehouse page draws which tables each saved model reads, and lists where each of a model's columns comes from (total ← bronze.orders.amount), traced through other silver models' SQL even before they are built. A model whose SQL does not parse, or that selects * from a table not yet built, says it is not traced.
- Data quality gates: each lakehouse model can name columns that must never be empty and columns that must be unique. The checks run on the new table inside the run's transaction; if one fails, the run stops, nothing is published, and the error says how many rows or values broke it.
- Lakehouse models run in the order their tables need: a model runs after every silver model it reads, however they are listed, and models that read each other in a loop are refused with the loop named. All still run in one snapshot.
- Join guard: the analyst may join tables only on declared keys, from the sample-dataset registry or the foreign keys in a .sql upload, and never across datasets. Cross joins, joins on computed or compared values, NATURAL JOIN and OR'd conditions are refused, and the retry is told which joins exist. The model sees the allowed joins, and each answer lists the joins it used and whether they were checked. Data that declares no keys (CSV uploads, the lakehouse) is not checked, and the answer says so. On the eval, every query the guard refused was rightly refused, and a join that only happened to give the right number now ends without an answer instead; see evals/RESULTS.md.
- Lakehouse: load the USGS earthquake feed or a public Google Sheet into a bronze layer with dlt, build silver and gold from checked SELECT models, and browse each run's snapshot with time travel. The lake runs on Garage object storage with a DuckLake catalog, in a separate ingest service that alone holds the lake credentials and reaches the internet only through an allow-list proxy. Ask, pins and exports work on silver and gold.
- Assignments: build SQL exercises from tables, sample data, a reference query and hidden test databases; the builder refuses setup that does anything but create tables and insert constants, and warns about weak hidden tests. Answers are graded on the sample and every hidden database with partial credit, in tutor mode (hints and example rows) or exam mode (limited attempts, best score kept, hidden rows never shown). Three ready-made assignments each catch a typical mistake only in their hidden tests.
- SQL errors are explained in plain English with a fix, including the closest name for a misspelled table, column or function.
- Data pipelines: four experiments in your lab compare the naive way with the right one. Change data capture (polling updated_at misses deletes and late commits; a trigger-written change log replays exactly), partitioning (one table reads all 120,000 rows to total a month and DELETE frees no space; monthly partitions read 10,000 and dropping one frees it), SCD Type 2 (overwriting a customer's state moves past sales; versioned rows keep them where they happened), and OLTP to star schema (the same answer from four tables instead of six).
- Transaction patterns: five experiments run real concurrent PostgreSQL connections in your lab, the naive way beside the safe one, with checks an outsider would notice. Ledger transfers (read-then-write creates or destroys money; FOR UPDATE in id order and UPDATE in place do not), idempotency keys (a retried payment charges once), optimistic locking with a version column (no lost edits), the transactional outbox with FOR UPDATE SKIP LOCKED relays (no lost or doubled events), and TPC-C New-Order (unique order numbers, exact stock).
- Tested Days 1-14 against real files and hostile inputs, and fixed what broke:
  - Ask: a model reply with an unclosed quote no longer ends the answer with nothing; parse errors read as plain text; a question over empty tables is answered once, saying they are empty.
  - SQL guard: table functions behind LATERAL are refused.
  - Uploads: Windows-1252 and UTF-16 CSV files load; ragged rows keep their columns; only reserved words get a leading underscore; errors no longer show server paths; MySQL integer types, SQL Server scripts and tables dropped and created again load correctly.
  - Design: quoted names with spaces, reserved table names (user, order) and tables created twice are read.
  - Normalize: decomposition no longer hangs on 14-16 attributes, each request has one work limit, and 2NF violations are reported once each.
  - Algebra: deeply nested expressions are refused with a message instead of a server error.
  - Lab: a slow statement is shown as running, not as waiting for a lock.
- Design: weak entities, identifying relationships and specialization (ISA) are read from SQL, written in the design text (weak entity, identifying relationship, isa Super: A, B disjoint total on kind) and mapped back to tables. Chen diagrams use Elmasri and Navathe's notation; crow's-foot diagrams use IDEF1X conventions. A foreign key covering a table's key is now 1:1 or a subtype, not 1:N, and relationship names no longer come from the first key column.
- Diagrams are laid out in layers (owners and supertypes above), with relationship names kept clear of boxes and of each other, and long rows wrapped.
- .sql files: tables nested in CREATE SCHEMA, CREATE DOMAIN types, schema-qualified names, columns added by ALTER TABLE and psql meta-commands are handled, so the AdventureWorks for Postgres script loads. When a file's rows live in CSV files it loads with \copy, the upload says the tables are empty and why.
- Up to 100 uploaded tables and design entities (was 50 and 40).

## 0.2.0 (2026-11-12)

The database lab: design, normalize, query, transact and measure.

- Benchmarks: generate TPC-H or TPC-DS data, load the same data into DuckDB and PostgreSQL, and run the standard queries on both. Each query is timed (median of three) and both engines' answers are checked against each other; at scale 0.01 all 121 queries agree. The page shows the speed ratio per query and the times. Scale 0.01 is open to everyone; larger scales need an operator account (SCHEMALAB_BENCH_OPERATORS).
- Plans: run EXPLAIN ANALYZE on your lab tables and see where the time goes (own time per node, actual vs estimated rows, misestimates flagged). An index advisor suggests CREATE INDEX statements with the evidence, and one click creates the index and compares the timings. Step-through B+ tree and extendible hashing animations.
- Design: one input takes design text, CREATE TABLE statements or a .sql file, including whole pg_dump and mysqldump files.
- Schedules and recovery: check a schedule's precedence graph, conflict and view serializability, recoverability classes, and whether basic, strict or rigorous 2PL could produce it (with locks written in); replay a write-ahead log through ARIES analysis, redo and undo with CLRs.
- Transaction lab: two real PostgreSQL sessions per user in a sandbox database, with live transaction states, who waits for whom, the lock table and row versions (xmin, xmax). Nine guided scenarios: non-repeatable read, REPEATABLE READ's snapshot, phantom read, lost update, SELECT ... FOR UPDATE, serialization failure, write skew, SERIALIZABLE and deadlock.
- Algebra: write relational algebra (σ π ρ γ τ ⋈ × ∪ − ∩, or words) or SQL, get the other form and the query tree, and run it on the sample data or your tables through the SQL guard.
- Constraint coach: on Your data, each table can list the constraints its data already satisfies (keys, foreign keys, NOT NULL, UNIQUE, CHECKs), with the evidence and ALTER TABLE statements.
- Normalize: give a relation and its functional dependencies, or start from an uploaded table, and get its keys, highest normal form with each violation explained, a BCNF decomposition with its steps, a 3NF synthesis, and chase proofs that both joins are lossless.
- Design: write an ER design as text, draft one from an English description, or read it from CREATE TABLE statements or your uploaded tables. See it in Chen or crow's-foot notation and get the tables in PostgreSQL, MySQL, SQLite, SQL Server or Oracle.
- The model now sees the values of short category columns ('Under 65 years', 'Airports') for the sample data, and for uploaded tables when the user ticks a box. Accuracy on the eval rose from 64.8% to 75.9%; see evals/RESULTS.md.
- The category scan is bounded in memory and time, so a large upload cannot stall questions.

## 0.1.0 (2026-11-09)

The first release: a safe core and an AI data analyst on free, local models.

### Ask questions in plain English
- An analyst plans a query, writes DuckDB SQL and runs it through a two-layer safety guard, retrying up to three times when a query is rejected, fails or returns nothing. A critic then reviews the answer against the question and sets its confidence. Every step streams to the page as it happens.
- Answers lead with a computed one-line finding and a chart (bars from zero, largest first), followed by the full table, a confidence label with its reasons, and provenance: tables read, attempts, models and the final SQL.
- The model sees table and column names, types and keys, never rows, unless results sharing is switched on.
- Models run on Ollama (llama3.1) by default, with Groq and Gemini free tiers as fallbacks when their keys are set. Sampling is at temperature 0.
- Users can teach the analyst facts ("fiscal year starts in July"), which go into their own prompts.

### Keep SQL safe
- A sqlglot guard allows one read-only SELECT over known tables, with no table functions, files, extensions or settings, and correct CTE scoping.
- The DuckDB connection is read-only with external access off, no extension loading and a locked configuration, plus a row cap and a timeout.

### Use your own data
- Upload .csv and .xlsx files (one table per sheet) or a .sql dump from pg_dump, mysqldump or SQLite. Dumps keep their tables, rows and primary and foreign keys, and nothing in them is run.
- Every table gets a column profile; dumps get an overview of their relationships. Tables are private to their owner.

### Take answers further
- Export any answer as a Jupyter or marimo notebook that re-runs its SQL.
- Pin answers to a dashboard that re-runs each query through the guard when it opens.

### Accounts and security
- Accounts with Argon2id passwords, httpOnly session cookies and login throttling per email and address.
- Cross-site requests are refused on every state-changing route.
- Compose publishes ports on 127.0.0.1 only, and Postgres not at all.

### Measured
- An eval harness scores the analyst on 54 questions with reference queries (execution accuracy) and reports accuracy per confidence label. Its first use settled how the critic works: its rewrites fixed no answer and broke two, while its verdict separated right from wrong answers well, so it now judges and does not rewrite. Results are in evals/RESULTS.md.
