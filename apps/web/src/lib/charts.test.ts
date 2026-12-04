import { describe, expect, it } from "vitest";
import { readChart } from "./charts";

const histogram = { kind: "histogram", title: "Half are 12 or less", x_label: "fare", edges: [0, 10, 20], counts: [5, 10], median: 12 };
const scatter = { kind: "scatter", title: "t", x_label: "x", y_label: "y", points: [[0, 1], [1, 3]], line: { slope: 2, intercept: 1 } };
const confusion = { kind: "confusion", title: "t", labels: ["no", "yes"], matrix: [[8, 2], [1, 9]] };

describe("a chart a run asks for", () => {
  it("is drawn when it is well formed", () => {
    expect(readChart(histogram)).toEqual(histogram);
    expect(readChart(scatter)).toEqual(scatter);
    expect(readChart({ ...scatter, line: null })).not.toBeNull();
    expect(readChart(confusion)).toEqual(confusion);
  });
  it("is refused when it is not one the page draws, or does not hang together", () => {
    for (const bad of [
      null,
      "chart",
      { ...histogram, kind: "pie" },
      { ...histogram, edges: [0, 10] }, // one edge more than counts is required
      { ...histogram, median: Number.NaN },
      { ...scatter, points: [[0, "1"]] },
      { ...confusion, matrix: [[1, 2]] }, // not one row per label
      { ...confusion, labels: ["a", 3] },
      { ...scatter, points: [] }, // no points: nothing to draw a line across
      { ...histogram, edges: [0, 20, 10] }, // bins out of order
    ]) {
      expect(readChart(bad), JSON.stringify(bad)).toBeNull();
    }
  });
  it("is refused when it is too big to be a chart, or its text too long to be a title", () => {
    const many = Array.from({ length: 5001 }, (_, i) => [i, i]);
    expect(readChart({ ...scatter, points: many })).toBeNull();
    expect(readChart({ ...histogram, title: "x".repeat(301) })).toBeNull();
  });
});
