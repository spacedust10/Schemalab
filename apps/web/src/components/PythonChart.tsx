"use client";

import * as Plot from "@observablehq/plot";
import { useEffect, useRef } from "react";
import type { Chart, Confusion, Histogram, Scatter } from "@/lib/charts";
import { fmt } from "@/lib/format";
import { useTokens, useWidth } from "./ResultChart";

type Tokens = ReturnType<typeof useTokens>;

/**
 * A chart a Python run drew with chart(). The title is Python's takeaway sentence; marks are
 * muted except the one the takeaway is about (the median, the fitted line), and labels sit on
 * the marks rather than in a legend (docs/design_principles.md).
 */
export function PythonChart({ chart }: { chart: Chart }) {
  const ref = useRef<HTMLDivElement>(null);
  const width = useWidth(ref);
  const colors = useTokens();

  useEffect(() => {
    const el = ref.current;
    if (!el || !width) return;
    const drawn =
      chart.kind === "histogram" ? histogram(chart, width, colors) : chart.kind === "scatter" ? scatter(chart, width, colors) : confusion(chart, width, colors);
    el.replaceChildren(drawn);
    return () => drawn.remove();
  }, [chart, width, colors]);

  return (
    <figure className="figure">
      <h3 className="card-takeaway">{chart.title}</h3>
      <div ref={ref} role="img" aria-label={describe(chart)} />
      <figcaption>{caption(chart)}</figcaption>
    </figure>
  );
}

const style = (c: Tokens) => ({ fontFamily: "var(--sans)", fontSize: "12px", color: c.ink, background: "transparent" });

function histogram(h: Histogram, width: number, c: Tokens) {
  const bars = h.counts.map((n, i) => ({ x1: h.edges[i], x2: h.edges[i + 1], n }));
  return Plot.plot({
    width,
    height: 240,
    marginTop: 28,
    style: style(c),
    x: { label: h.x_label },
    y: { label: "Rows", grid: true },
    marks: [
      Plot.rectY(bars, { x1: "x1", x2: "x2", y: "n", fill: c.muted, insetLeft: 1, insetRight: 1 }),
      Plot.ruleY([0], { stroke: c.ink }),
      Plot.ruleX([h.median], { stroke: c.mark, strokeWidth: 2 }),
      Plot.text([h.median], { x: (d: number) => d, frameAnchor: "top", dy: -14, text: (d: number) => `median ${fmt(d)}`, fill: c.ink }),
    ],
  });
}

function scatter(s: Scatter, width: number, c: Tokens) {
  const xs = s.points.map((p) => p[0]);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const fit = s.line ? [x0, x1].map((x) => ({ x, y: s.line!.intercept + s.line!.slope * x })) : [];
  return Plot.plot({
    width,
    height: 280,
    marginRight: 72,
    style: style(c),
    x: { label: s.x_label },
    y: { label: s.y_label, grid: true },
    marks: [
      Plot.dot(s.points, { x: "0", y: "1", r: 2, fill: c.muted, fillOpacity: 0.6 }),
      Plot.line(fit, { x: "x", y: "y", stroke: c.mark, strokeWidth: 2 }),
      Plot.text(fit.slice(-1), { x: "x", y: "y", text: () => "fitted line", textAnchor: "start", dx: 6, fill: c.ink }),
    ],
  });
}

function confusion(m: Confusion, width: number, c: Tokens) {
  const cells = m.matrix.flatMap((row, r) => {
    const total = row.reduce((a, b) => a + b, 0) || 1;
    return row.map((n, k) => ({ actual: m.labels[r], predicted: m.labels[k], n, share: n / total }));
  });
  return Plot.plot({
    width: Math.min(width, 120 + m.labels.length * 110),
    height: 60 + m.labels.length * 70,
    marginLeft: 90,
    style: style(c),
    x: { label: "Predicted", domain: m.labels, axis: "top" },
    y: { label: "Actual", domain: m.labels },
    // Shares in the muted scale; the right answers (the diagonal) carry the one strong mark.
    color: { type: "linear", domain: [0, 1], range: [c.rule, c.muted] },
    marks: [
      Plot.cell(cells, { x: "predicted", y: "actual", fill: "share", inset: 1 }),
      Plot.cell(
        cells.filter((d) => d.actual === d.predicted),
        { x: "predicted", y: "actual", fill: "none", stroke: c.mark, strokeWidth: 2, inset: 2 },
      ),
      Plot.text(cells, { x: "predicted", y: "actual", text: (d: { n: number }) => fmt(d.n), fill: c.ink }),
    ],
  });
}

function describe(chart: Chart): string {
  if (chart.kind === "histogram") return `${chart.title}. Histogram of ${chart.x_label}, median ${fmt(chart.median)}.`;
  if (chart.kind === "scatter") return `${chart.title}. ${chart.points.length} points of ${chart.y_label} against ${chart.x_label}.`;
  return `${chart.title}. Confusion matrix, actual against predicted: ${chart.labels.join(", ")}.`;
}

function caption(chart: Chart): string {
  if (chart.kind === "histogram") return `${chart.x_label} in ${chart.counts.length} bins; the line marks the median.`;
  if (chart.kind === "scatter") return `${chart.points.length.toLocaleString("en-US")} points shown${chart.line ? ", with the least-squares line" : ""}.`;
  return "Counts of actual against predicted. The stronger a cell's shade, the larger its share of that actual class; the outlined cells are right answers.";
}
