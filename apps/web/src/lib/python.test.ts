import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CHART_MARK, clamp, clampReply, contentType, CORE_FILES, EXTRA_WHEELS, fileUrl, MAX_CHARTS, MAX_OUTPUT, PYODIDE_VERSION, PYTHON_PACKAGES, pyodideBase, readReply, runRequest, SETUP, servable, shouldAnswer, workerUrl } from "./python";

describe("the self-hosted Python", () => {
  it("names the Pyodide version that is installed and copied", () => {
    const pkg = JSON.parse(readFileSync("node_modules/pyodide/package.json", "utf8"));
    expect(PYODIDE_VERSION).toBe(pkg.version);
    expect(pyodideBase()).toBe(`/pyodide/${pkg.version}/`);
  });
  it("loads the packages the build script self-hosts", () => {
    const listed = JSON.parse(readFileSync("scripts/pyodide-packages.json", "utf8"));
    expect(PYTHON_PACKAGES).toEqual(listed);
  });
});

describe("output", () => {
  it("is kept whole when short", () => {
    expect(clamp("hello")).toBe("hello");
  });
  it("is cut when long, saying how much was left out", () => {
    const long = "x".repeat(MAX_OUTPUT + 500);
    const cut = clamp(long);
    expect(cut.startsWith("x".repeat(MAX_OUTPUT))).toBe(true);
    expect(cut).toMatch(/500 more characters not shown/);
  });
});

describe("a run request", () => {
  it("carries what the unbundled worker needs to start Python and build df", () => {
    const request = runRequest("df.shape", ["a"], [[1]], null);
    expect(request).toEqual({
      kind: "run", base: pyodideBase(), files: null, extraWheels: EXTRA_WHEELS,
      setup: SETUP, code: "df.shape", columns: ["a"], rows: [[1]], maxOutput: MAX_OUTPUT, chartMark: CHART_MARK, maxCharts: MAX_CHARTS,
    });
    expect(workerUrl()).toBe(`${pyodideBase()}worker.mjs`);
  });
  it("comes back with every part clamped", () => {
    const long = "y".repeat(MAX_OUTPUT + 1);
    const reply = clampReply({ output: long, value: null, error: long, charts: [] });
    expect(reply.output.length).toBeLessThan(long.length + 60);
    expect(reply.value).toBeNull();
    expect(reply.error).toMatch(/1 more characters not shown/);
  });
});

describe("the files the page hands the worker", () => {
  const lock = JSON.parse(readFileSync("node_modules/pyodide/pyodide-lock.json", "utf8"));
  const allowed = servable(lock);
  it("start with Pyodide's core only; packages come when code imports them", () => {
    expect(CORE_FILES).toEqual(["pyodide-lock.json", "python_stdlib.zip", "pyodide.asm.wasm"]);
  });
  it("may be any self-hosted wheel, including the pinned FLAML", () => {
    for (const prefix of ["pandas-", "scipy-", "statsmodels-", "scikit_learn-", "lightgbm-", "flaml-"]) {
      expect([...allowed].some((f) => f.startsWith(prefix)), prefix).toBe(true);
    }
    expect(fileUrl("python_stdlib.zip", allowed)).toBe(`${pyodideBase()}python_stdlib.zip`);
  });
  it("are never a name off the list, or a path", () => {
    expect(fileUrl("torch-2.0-cp314.whl", allowed)).toBeNull(); // in no list we host
    expect(fileUrl("../../api/datasets", allowed)).toBeNull();
    expect(fileUrl("worker.mjs", allowed)).toBeNull();
  });
  it("carry the type the browser needs to compile WebAssembly from them", () => {
    expect(contentType("pyodide.asm.wasm")).toBe("application/wasm");
    expect(contentType("pyodide-lock.json")).toBe("application/json");
    expect(contentType("pandas-3.0.2-cp314.whl")).toBe("application/zip");
  });
});

describe("a message from the worker", () => {
  const ok = { kind: "reply", output: "hi", value: null, error: null, charts: [] };
  it("is a reply only when it has a reply's shape", () => {
    expect(readReply(ok)).toEqual({ output: "hi", value: null, error: null, charts: [] });
    for (const forged of [null, { ...ok, kind: "nope" }, { ...ok, output: 5 }, { ...ok, charts: {} }, { ...ok, value: 3 }]) {
      expect(readReply(forged), JSON.stringify(forged)).toBeNull();
    }
  });
  it("carries at most MAX_CHARTS charts, however many the worker sends", () => {
    const flood = readReply({ ...ok, charts: Array.from({ length: 1000 }, () => ({})) });
    expect(flood?.charts).toHaveLength(MAX_CHARTS);
  });
});

describe("a file request from the worker", () => {
  it("is answered once per worker, so code there cannot make the page copy a wheel again and again", () => {
    const answered = new Set<string>();
    expect(shouldAnswer("scipy.whl", answered)).toBe(true);
    expect(shouldAnswer("scipy.whl", answered)).toBe(false); // asked again: ignored
    expect(shouldAnswer("evil.whl", answered)).toBe(true); // refused once, with null
    expect(shouldAnswer("evil.whl", answered)).toBe(false);
  });
});

describe("a wheel Pyodide does not distribute", () => {
  it("names the packages it needs, so a plain import of it loads them", () => {
    expect(EXTRA_WHEELS.flaml.file).toMatch(/^flaml-.*\.whl$/);
    expect(EXTRA_WHEELS.flaml.depends).toEqual(expect.arrayContaining(["scikit-learn", "lightgbm", "xgboost"]));
    for (const dep of EXTRA_WHEELS.flaml.depends) expect(PYTHON_PACKAGES).toContain(dep);
  });
});
