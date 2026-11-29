/** The browser's Python: Pyodide served from this site (scripts/copy-pyodide.mjs puts it
 * there), run in a worker so a long or endless run never blocks the page. The worker may not
 * use the network (csp.ts pythonWorkerPolicy), so the page fetches Pyodide's files and hands
 * them over with the first run. */
import { type Lock, wheelsFor } from "../../scripts/pyodide-deps.mjs";
import packages from "../../scripts/pyodide-packages.json";

export const PYODIDE_VERSION = "314.0.8";
/** The packages every run can import; the build self-hosts them and what they need. */
export const PYTHON_PACKAGES: string[] = packages;
export const MAX_OUTPUT = 20_000; // characters of printed output kept per run

export const pyodideBase = () => `/pyodide/${PYODIDE_VERSION}/`;
/** A plain module worker, not bundled: Pyodide refuses the classic workers a bundler makes. */
export const workerUrl = () => `${pyodideBase()}worker.mjs`;

/** The files Pyodide fetches as it starts, beside its own modules: core files and wheels. */
export function pyodideFiles(lock: Lock): string[] {
  const wheels = wheelsFor(lock, PYTHON_PACKAGES).map((w) => w.file_name);
  return ["pyodide-lock.json", "python_stdlib.zip", "pyodide.asm.wasm", ...wheels];
}

/** What the browser needs to be told a handed-over file is (WebAssembly must say so). */
export function contentType(name: string): string {
  if (name.endsWith(".wasm")) return "application/wasm";
  if (name.endsWith(".json")) return "application/json";
  return "application/zip"; // the stdlib and the wheels
}

/** File name to its bytes and type, as the worker serves them to Pyodide. */
export type PyodideFiles = Record<string, { bytes: ArrayBuffer; type: string }>;

/** What the page sends the worker (scripts/python-worker.mjs): where Pyodide is, its files
 * (with the first run only), what to load, the setup that builds `df`, the code, the query
 * result to start from, and how much output to keep. */
export type RunRequest = {
  base: string;
  files: PyodideFiles | null;
  packages: string[];
  setup: string;
  code: string;
  columns: string[];
  rows: unknown[][];
  maxOutput: number;
};
/** What comes back: printed output, the last expression's value, or Python's error. */
export type RunReply = { output: string; value: string | null; error: string | null };

/** Builds `df` from the query result before the user's code runs. */
export const SETUP = `import pandas as pd
df = pd.DataFrame(_rows.to_py(), columns=_columns.to_py())
del _rows, _columns`;

export function runRequest(
  code: string,
  columns: string[],
  rows: unknown[][],
  files: PyodideFiles | null,
): RunRequest {
  return { base: pyodideBase(), files, packages: PYTHON_PACKAGES, setup: SETUP, code, columns, rows, maxOutput: MAX_OUTPUT };
}

/** `text`, cut to MAX_OUTPUT characters with a note saying how much was left out. */
export function clamp(text: string): string {
  if (text.length <= MAX_OUTPUT) return text;
  const more = text.length - MAX_OUTPUT;
  return `${text.slice(0, MAX_OUTPUT)}\n… ${more.toLocaleString("en-US")} more characters not shown`;
}

/** A worker's reply with each part cut to MAX_OUTPUT characters. */
export function clampReply(reply: RunReply): RunReply {
  const cut = (text: string | null) => (text === null ? null : clamp(text));
  return { output: clamp(reply.output), value: cut(reply.value), error: cut(reply.error) };
}
