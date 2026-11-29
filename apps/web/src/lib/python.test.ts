import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { clamp, clampReply, contentType, MAX_OUTPUT, PYODIDE_VERSION, PYTHON_PACKAGES, pyodideBase, pyodideFiles, runRequest, SETUP, workerUrl } from "./python";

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
      base: pyodideBase(), files: null, packages: PYTHON_PACKAGES, setup: SETUP, code: "df.shape", columns: ["a"], rows: [[1]], maxOutput: MAX_OUTPUT,
    });
    expect(workerUrl()).toBe(`${pyodideBase()}worker.mjs`);
  });
  it("comes back with every part clamped", () => {
    const long = "y".repeat(MAX_OUTPUT + 1);
    const reply = clampReply({ output: long, value: null, error: long });
    expect(reply.output.length).toBeLessThan(long.length + 60);
    expect(reply.value).toBeNull();
    expect(reply.error).toMatch(/1 more characters not shown/);
  });
});

describe("the files the page hands the worker", () => {
  const lock = JSON.parse(readFileSync("node_modules/pyodide/pyodide-lock.json", "utf8"));
  it("are Pyodide's core files and every wheel the loaded packages need", () => {
    const files = pyodideFiles(lock);
    expect(files).toEqual(expect.arrayContaining(["pyodide-lock.json", "python_stdlib.zip", "pyodide.asm.wasm"]));
    expect(files.some((f) => f.startsWith("pandas-"))).toBe(true);
    expect(files.some((f) => f.startsWith("numpy-"))).toBe(true);
    expect(files.some((f) => f.startsWith("scipy-"))).toBe(false); // not asked for
  });
  it("carry the type the browser needs to compile WebAssembly from them", () => {
    expect(contentType("pyodide.asm.wasm")).toBe("application/wasm");
    expect(contentType("pyodide-lock.json")).toBe("application/json");
    expect(contentType("pandas-3.0.2-cp314.whl")).toBe("application/zip");
  });
});
