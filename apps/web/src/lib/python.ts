/** The browser's Python: Pyodide served from this site (scripts/copy-pyodide.mjs puts it
 * there), run in a worker so a long or endless run never blocks the page. The worker may not
 * use the network (csp.ts pythonWorkerPolicy): the page hands it Pyodide's core files with the
 * first run, then answers its requests for package files, only for names on the list below. */
import { type Lock, wheelsFor } from "../../scripts/pyodide-deps.mjs";
import extra from "../../scripts/pyodide-extra-wheels.json";
import packages from "../../scripts/pyodide-packages.json";

export const PYODIDE_VERSION = "314.0.8";
/** The Pyodide packages this site self-hosts; a run loads the ones its code imports. */
export const PYTHON_PACKAGES: string[] = packages;
/** Wheels Pyodide does not distribute, by the name code imports them as, with the Pyodide
 * packages each needs (unpacking a wheel installs no dependencies). */
export const EXTRA_WHEELS: Record<string, { file: string; depends: string[] }> = Object.fromEntries(
  extra.map((w) => [w.import, { file: w.file_name, depends: w.depends }]),
);
export const MAX_OUTPUT = 20_000; // characters of printed output kept per run
// ponytail: ten charts per run, checked by the worker and again here; a gallery could page them.
export const MAX_CHARTS = 10;
export const CORE_FILES = ["pyodide-lock.json", "python_stdlib.zip", "pyodide.asm.wasm"];

export const pyodideBase = () => `/pyodide/${PYODIDE_VERSION}/`;
/** A plain module worker, not bundled: Pyodide refuses the classic workers a bundler makes. */
export const workerUrl = () => `${pyodideBase()}worker.mjs`;

/** Every file the worker may be given: the core files and every self-hosted wheel. */
export function servable(lock: Lock): Set<string> {
  const wheels = wheelsFor(lock, PYTHON_PACKAGES).map((w) => w.file_name);
  return new Set([...CORE_FILES, ...wheels, ...Object.values(EXTRA_WHEELS).map((w) => w.file)]);
}

/** Where the page fetches a file the worker asked for, or null if it may not have it. */
export function fileUrl(name: string, allowed: Set<string>): string | null {
  return allowed.has(name) && /^[A-Za-z0-9._+-]+$/.test(name) ? `${pyodideBase()}${name}` : null;
}

/** What the browser needs to be told a handed-over file is (WebAssembly must say so). */
export function contentType(name: string): string {
  if (name.endsWith(".wasm")) return "application/wasm";
  if (name.endsWith(".json")) return "application/json";
  return "application/zip"; // the stdlib and the wheels
}

export type PyodideFile = { bytes: ArrayBuffer; type: string };
export type PyodideFiles = Record<string, PyodideFile>;

/** The marker that starts a chart line in printed output; the worker moves those lines out. */
export const CHART_MARK = "\u001eschemalab-chart ";

/** Page to worker: a run (with the core files the first time), or a file it asked for. */
export type RunRequest = {
  kind: "run";
  base: string;
  files: PyodideFiles | null;
  extraWheels: Record<string, { file: string; depends: string[] }>;
  setup: string;
  code: string;
  columns: string[];
  rows: unknown[][];
  maxOutput: number;
  chartMark: string;
  maxCharts: number;
};
export type FileReply = { kind: "file"; name: string; file: PyodideFile | null };

/** What a run gives back: printed output, the last expression's value, Python's error, and
 * the specs it passed to chart(), unchecked until charts.ts readChart has looked at them. */
export type RunReply = { output: string; value: string | null; error: string | null; charts: unknown[] };

/** Builds `df` from the query result, and defines chart(), before the user's code runs. */
export const SETUP = `import json as _json
import pandas as pd
df = pd.DataFrame(_rows.to_py(), columns=_columns.to_py())
del _rows, _columns

def chart(kind, **spec):
    """Draw a chart on the page: histogram, scatter or confusion. See the templates."""
    print(${JSON.stringify(CHART_MARK)} + _json.dumps({"kind": kind, **spec}, default=float))`;

export function runRequest(
  code: string,
  columns: string[],
  rows: unknown[][],
  files: PyodideFiles | null,
): RunRequest {
  return {
    kind: "run",
    base: pyodideBase(),
    files,
    extraWheels: EXTRA_WHEELS,
    setup: SETUP,
    code,
    columns,
    rows,
    maxOutput: MAX_OUTPUT,
    chartMark: CHART_MARK,
    maxCharts: MAX_CHARTS,
  };
}

/**
 * A message from the worker, read as a run's reply only if it has a reply's shape. Code run
 * in the worker can post messages of its own, so nothing about one is taken on trust.
 */
export function readReply(message: unknown): RunReply | null {
  if (typeof message !== "object" || message === null) return null;
  const m = message as Record<string, unknown>;
  const textOrNull = (v: unknown) => v === null || typeof v === "string";
  if (m.kind !== "reply" || typeof m.output !== "string" || !textOrNull(m.value) || !textOrNull(m.error)) return null;
  if (!Array.isArray(m.charts)) return null;
  return {
    output: m.output,
    value: m.value as string | null,
    error: m.error as string | null,
    charts: m.charts.slice(0, MAX_CHARTS),
  };
}

/**
 * Whether to answer a worker's request for a file: once per worker and name, so code in the
 * worker cannot make the page copy the same wheel over and over. Whether the name is on the
 * list is fileUrl's job; a name off it is answered once too, with null, so the wait ends.
 */
export function shouldAnswer(name: string, answered: Set<string>): boolean {
  if (answered.has(name)) return false;
  answered.add(name);
  return true;
}

/** `text`, cut to MAX_OUTPUT characters with a note saying how much was left out. */
export function clamp(text: string): string {
  if (text.length <= MAX_OUTPUT) return text;
  const more = text.length - MAX_OUTPUT;
  return `${text.slice(0, MAX_OUTPUT)}\n… ${more.toLocaleString("en-US")} more characters not shown`;
}

/** A worker's reply with each text part cut to MAX_OUTPUT characters. */
export function clampReply(reply: RunReply): RunReply {
  const cut = (text: string | null) => (text === null ? null : clamp(text));
  return { output: clamp(reply.output), value: cut(reply.value), error: cut(reply.error), charts: reply.charts };
}
