"use client";

import { useEffect, useRef, useState } from "react";
import { errorText } from "@/lib/post";
import {
  CORE_FILES,
  clampReply,
  contentType,
  EXTRA_WHEELS,
  fileUrl,
  PYTHON_PACKAGES,
  type PyodideFile,
  type PyodideFiles,
  pyodideBase,
  readReply,
  type RunReply,
  runRequest,
  servable,
  shouldAnswer,
  workerUrl,
} from "@/lib/python";
import type { Result } from "@/lib/trace";
import { readChart } from "@/lib/charts";
import { TEMPLATES } from "@/lib/templates";
import { PythonChart } from "./PythonChart";
import { ResultTable } from "./ResultTable";

type Dataset = "sample" | "mine" | "lake";
const DATASETS: Record<Dataset, string> = { sample: "Sample data", mine: "Your tables", lake: "Your lakehouse" };

/** A query fills `df`; Python runs on it in this browser, in a worker that Stop can end. */
export function PythonView() {
  const worker = useRef<Worker | null>(null);
  // Pyodide's files, fetched by the page because the worker has no network of its own: kept
  // here so a new worker (after Stop) gets them without another download.
  const fetched = useRef(new Map<string, Promise<PyodideFile>>());
  const allowed = useRef<Set<string> | null>(null);
  const answered = useRef(new Set<string>()); // file names this worker was given, once each
  const [dataset, setDataset] = useState<Dataset>("sample");
  const [sql, setSql] = useState("SELECT * FROM taxi_zones");
  const [data, setData] = useState<Result | null>(null);
  const [code, setCode] = useState("df.describe(include='all')");
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [pythonReady, setPythonReady] = useState(false);
  const [reply, setReply] = useState<RunReply | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => () => worker.current?.terminate(), []);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/python/data", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ sql, dataset }),
      });
      if (!res.ok) throw new Error(await errorText(res, "The query could not run."));
      setData((await res.json()) as Result);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  /** A file from this site's /pyodide folder, fetched once; `url` comes from fileUrl. */
  function fetchFile(name: string, url: string): Promise<PyodideFile> {
    let got = fetched.current.get(name);
    if (!got) {
      got = fetch(url).then(async (res) => {
        if (!res.ok) throw new Error(`${name} could not be loaded (${res.status}).`);
        return { bytes: await res.arrayBuffer(), type: contentType(name) };
      });
      got.catch(() => fetched.current.delete(name)); // a failed download is tried again next time
      fetched.current.set(name, got);
    }
    return got;
  }

  /** The core files a new worker starts with; also learns which files it may ask for. */
  async function core(): Promise<PyodideFiles> {
    const entries = await Promise.all(CORE_FILES.map(async (name) => [name, await fetchFile(name, `${pyodideBase()}${name}`)] as const));
    const files: PyodideFiles = Object.fromEntries(entries);
    allowed.current ??= servable(JSON.parse(new TextDecoder().decode(files["pyodide-lock.json"].bytes)));
    return files;
  }

  /** Hand the worker a file it asked for, if it is one this site hosts for it; else refuse. */
  async function answer(w: Worker, name: string) {
    if (!shouldAnswer(name, answered.current)) return;
    const url = allowed.current && fileUrl(name, allowed.current);
    let file: PyodideFile | null = null;
    if (url) {
      try {
        file = await fetchFile(name, url);
      } catch {
        file = null; // the worker reports it as not available
      }
    }
    w.postMessage({ kind: "file", name, file });
  }

  function restart(message: string) {
    worker.current?.terminate();
    worker.current = null;
    setRunning(false);
    setPythonReady(false);
    setReply({ output: "", value: null, error: message, charts: [] });
  }

  async function run() {
    setRunning(true);
    setReply(null);
    let handover: PyodideFiles | null = null;
    if (!worker.current) {
      try {
        handover = await core();
      } catch (e) {
        restart(`Python could not be downloaded: ${(e as Error).message} Check your connection and press Run again.`);
        return;
      }
      worker.current = new Worker(workerUrl(), { type: "module" });
      answered.current = new Set();
    }
    const w = worker.current;
    w.onmessage = (event: MessageEvent<unknown>) => {
      const message = event.data as { kind?: unknown; name?: unknown };
      if (message?.kind === "need") {
        if (typeof message.name === "string") void answer(w, message.name);
        return;
      }
      const reply = readReply(event.data); // code in the worker can post too: check the shape
      if (!reply) return;
      setReply(clampReply(reply));
      setRunning(false);
      setPythonReady(true);
    };
    w.onerror = (event) =>
      restart(`Python stopped unexpectedly${event.message ? `: ${event.message}` : ""}. Press Run to start it again.`);
    w.postMessage(runRequest(code, data?.columns ?? [], data?.rows ?? [], handover));
  }

  function stop() {
    // ponytail: Python cannot be interrupted in place without cross-origin isolation, so Stop
    // ends the worker and loses its variables. COOP/COEP headers on every page plus Pyodide's
    // setInterruptBuffer would let Stop raise KeyboardInterrupt instead.
    restart("Stopped. The next run starts Python afresh, so earlier variables are gone.");
  }

  return (
    <main id="main" className="er-page">
      <header className="data-head">
        <h1>Python</h1>
        <p className="lede">
          Load a query&apos;s result as a pandas DataFrame named <code>df</code>, then run Python on it. Python runs in
          your browser, not on the server; the query goes through the same safety checks as everywhere else.
        </p>
      </header>

      <div className="field">
        <label htmlFor="py-template">Start from an analysis</label>
        <select
          id="py-template"
          className="nf-select"
          defaultValue=""
          aria-describedby="py-template-hint"
          onChange={(e) => {
            const t = TEMPLATES.find((x) => x.label === e.currentTarget.value);
            if (!t) return;
            setDataset("sample");
            setSql(t.sql);
            setCode(t.code);
            setData(null);
            setReply(null);
          }}
        >
          <option value="" disabled>
            Pick one to fill in the query and the code
          </option>
          {TEMPLATES.map((t) => (
            <option key={t.label}>{t.label}</option>
          ))}
        </select>
        <p id="py-template-hint" className="hint">
          Each works on the sample taxi data: load the data, then run. The first run of one downloads the packages it uses.
        </p>
      </div>

      <section className="er-input" aria-labelledby="py-data">
        <h2 id="py-data">1. Data</h2>
        <div className="field">
          <label htmlFor="py-sql">Query</label>
          <textarea id="py-sql" className="mono" rows={3} value={sql} onChange={(e) => setSql(e.target.value)} spellCheck={false} aria-describedby="py-sql-hint" />
          <p id="py-sql-hint" className="hint">One SELECT. Up to 5,000 rows come back.</p>
        </div>
        <div className="er-bar">
          <fieldset className="source">
            <legend>From</legend>
            {(Object.keys(DATASETS) as Dataset[]).map((d) => (
              <label key={d}>
                <input type="radio" name="py-dataset" checked={dataset === d} onChange={() => setDataset(d)} />
                {DATASETS[d]}
              </label>
            ))}
          </fieldset>
          <button className="button" type="button" disabled={loading || !sql.trim()} onClick={() => void load()}>
            {loading ? "Loading…" : "Load into df"}
          </button>
        </div>
        {data ? <ResultTable result={data} /> : <p className="hint">No data loaded yet, so <code>df</code> is an empty table.</p>}
      </section>

      <section className="er-input" aria-labelledby="py-code">
        <h2 id="py-code">2. Python</h2>
        <div className="field">
          <label htmlFor="py-source">Code</label>
          <textarea id="py-source" className="mono" rows={8} value={code} onChange={(e) => setCode(e.target.value)} spellCheck={false} aria-describedby="py-source-hint" />
          <p id="py-source-hint" className="hint">
            You can import {[...PYTHON_PACKAGES.map(importName), ...Object.keys(EXTRA_WHEELS)].join(", ")}, numpy and Python&apos;s standard
            library; each downloads the first time your code imports it. Nothing else can be installed: Python here has
            no network. The last line&apos;s value is shown, and anything you print.
          </p>
        </div>
        <div className="er-bar">
          <button className="button" type="button" disabled={running || !code.trim()} onClick={() => void run()}>
            {running ? (pythonReady ? "Running…" : "Starting Python…") : "Run"}
          </button>
          {running && (
            <button className="button quiet" type="button" onClick={stop}>
              Stop
            </button>
          )}
        </div>
      </section>

      {error && (
        <p className="alert" role="alert">
          <strong>Error</strong>
          {error}
        </p>
      )}
      {reply && (
        <section aria-labelledby="py-out" aria-live="polite">
          <h2 id="py-out">Output</h2>
          {charts(reply.charts)}
          {reply.output && <pre className="sql">{reply.output}</pre>}
          {reply.value && <pre className="sql">{reply.value}</pre>}
          {reply.error && (
            <pre className="sql" role="alert">
              {reply.error}
            </pre>
          )}
          {!reply.output && !reply.value && !reply.error && reply.charts.length === 0 && (
            <p className="hint">The run finished with nothing to show.</p>
          )}
        </section>
      )}
    </main>
  );
}

/** The charts a run drew; any that do not hang together are left out, and said so. */
function charts(specs: unknown[]) {
  const drawn = specs.map(readChart);
  const refused = drawn.filter((c) => c === null).length;
  return (
    <>
      {drawn.map((c, i) => c && <PythonChart key={i} chart={c} />)}
      {refused > 0 && (
        <p className="hint">
          {refused === 1 ? "One chart was" : `${refused} charts were`} left out: chart() was given data the page cannot draw.
        </p>
      )}
    </>
  );
}

/** The name code imports a package as, where it differs from the package's own name. */
function importName(pkg: string): string {
  return pkg === "scikit-learn" ? "sklearn" : pkg;
}
