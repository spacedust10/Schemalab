import { describe, expect, it } from "vitest";
import { EXTRA_WHEELS, PYTHON_PACKAGES } from "./python";
import { TEMPLATES } from "./templates";

// Import names that differ from the package name.
const PACKAGE_OF: Record<string, string> = { sklearn: "scikit-learn" };
const HOSTED = new Set([...PYTHON_PACKAGES, ...Object.keys(EXTRA_WHEELS), "numpy"]);

describe("the templates", () => {
  it("each have a sample-data query and code", () => {
    expect(TEMPLATES.length).toBeGreaterThanOrEqual(5);
    for (const t of TEMPLATES) {
      expect(t.sql, t.label).toMatch(/^SELECT /);
      expect(t.code.trim(), t.label).not.toBe("");
    }
  });
  it("import only packages this site hosts", () => {
    for (const t of TEMPLATES) {
      for (const [, name] of t.code.matchAll(/^\s*(?:from|import)\s+([A-Za-z_]\w*)/gm)) {
        expect(HOSTED.has(PACKAGE_OF[name] ?? name), `${t.label}: ${name}`).toBe(true);
      }
    }
  });
  it("draw a chart where they promise one", () => {
    for (const t of TEMPLATES.filter((x) => x.chart)) expect(t.code, t.label).toContain(`chart("${t.chart}"`);
  });
});
