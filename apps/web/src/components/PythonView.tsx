"use client";

import { useEffect, useRef, useState } from "react";
import { errorText } from "@/lib/post";
import {
  clampReply,
  contentType,
  PYTHON_PACKAGES,
  type PyodideFiles,
  pyodideBase,
  pyodideFiles,
  type RunReply,
  runRequest,
  workerUrl,
} from "@/lib/python";
import type { Result } from "@/lib/trace";
import { ResultTable } from "./ResultTable";

type Dataset = "sample" | "mine" | "lake";
const DATASETS: Record<Dataset, string> = { sample: "Sample data", mine: "Your tables", lake: "Your lakehouse" };

/** A query fills `df`; Python runs on it in this browser, in a worker that Stop can end. */
export function PythonView() {
  const worker = useRef<Worker | null>(null);
  const files = useRef<PyodideFiles | null>(null); // fetched once, handed to each new worker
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

  /** Pyodide's files, fetched here because the worker has no network of its own. */
  async function pyodide(): Promise<PyodideFiles> {
    if (files.current) return files.current;
    const lock = await (await fetch(`${pyodideBase()}pyodide-lock.json`)).json();
    const entries = await Promise.all(
      pyodideFiles(lock).map(async (name) => {
        const res = await fetch(`${pyodideBase()}${name}`);
        if (!res.ok) throw new Error(`${name} could not be loaded (${res.status}).`);
        return [name, { bytes: await res.arrayBuffer(), type: contentType(name) }] as const;
      }),
    );
    files.current = Object.fromEntries(entries);
    return files.current;
  }

  function restart(message: string) {
    worker.current?.terminate();
    worker.current = null;
    setRunning(false);
    setPythonReady(false);
    setReply({ output: "", value: null, error: message });
  }

  async function run() {
    setRunning(true);
    setReply(null);
    let handover: PyodideFiles | null = null;
    if (!worker.current) {
      try {
        handover = await pyodide();
      } catch (e) {
        restart(`Python could not be downloaded: ${(e as Error).message} Check your connection and press Run again.`);
        return;
      }
      worker.current = new Worker(workerUrl(), { type: "module" });
    }
    const w = worker.current;
    w.onmessage = (event: MessageEvent<RunReply>) => {
      setReply(clampReply(event.data));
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
            Packages: {PYTHON_PACKAGES.join(", ")} (with numpy) and Python&apos;s standard library. Nothing else can be
            installed: Python here has no network. The last line&apos;s value is shown, and anything you print. The first
            run downloads Python (about 20 MB, once).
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
          {reply.output && <pre className="sql">{reply.output}</pre>}
          {reply.value && <pre className="sql">{reply.value}</pre>}
          {reply.error && (
            <pre className="sql" role="alert">
              {reply.error}
            </pre>
          )}
          {!reply.output && !reply.value && !reply.error && <p className="hint">The run finished with nothing to show.</p>}
        </section>
      )}
    </main>
  );
}
