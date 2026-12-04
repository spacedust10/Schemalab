/** Charts a Python run asks the page to draw. Python computes the numbers and the takeaway
 * title; the page draws them in the site's style (docs/design_principles.md). A spec comes
 * from code the user ran, so it is checked before anything is drawn. */
export type Histogram = { kind: "histogram"; title: string; x_label: string; edges: number[]; counts: number[]; median: number };
export type Scatter = {
  kind: "scatter";
  title: string;
  x_label: string;
  y_label: string;
  points: [number, number][];
  line: { slope: number; intercept: number } | null;
};
export type Confusion = { kind: "confusion"; title: string; labels: string[]; matrix: number[][] };
export type Chart = Histogram | Scatter | Confusion;

// ponytail: caps sized for these templates (5,000 rows in df); raise them with the row cap.
const MAX_ITEMS = 5000; // points, bins or cells: more than a chart can show
const MAX_TEXT = 300;
const MAX_LABELS = 50;

const text = (v: unknown): v is string => typeof v === "string" && v.length <= MAX_TEXT;
const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const nums = (v: unknown): v is number[] => Array.isArray(v) && v.length <= MAX_ITEMS && v.every(num);

/** The chart if `spec` is one the page draws and hangs together; null otherwise. */
export function readChart(spec: unknown): Chart | null {
  if (typeof spec !== "object" || spec === null) return null;
  const s = spec as Record<string, unknown>;
  if (!text(s.title)) return null;
  if (s.kind === "histogram") {
    const ascending = nums(s.edges) && s.edges.every((e, i) => i === 0 || e > (s.edges as number[])[i - 1]);
    const ok = text(s.x_label) && ascending && nums(s.counts) && num(s.median) && (s.edges as number[]).length === s.counts.length + 1;
    return ok ? (s as Histogram) : null;
  }
  if (s.kind === "scatter") {
    const points = Array.isArray(s.points) && s.points.length >= 1 && s.points.length <= MAX_ITEMS && s.points.every((p) => nums(p) && p.length === 2);
    const line = s.line === null || (typeof s.line === "object" && num((s.line as Scatter["line"])?.slope) && num((s.line as Scatter["line"])?.intercept));
    return text(s.x_label) && text(s.y_label) && points && line ? (s as Scatter) : null;
  }
  if (s.kind === "confusion") {
    const labels = Array.isArray(s.labels) && s.labels.length <= MAX_LABELS && s.labels.every(text) ? s.labels : null;
    const matrix = labels && Array.isArray(s.matrix) && s.matrix.length === labels.length && s.matrix.every((row) => nums(row) && row.length === labels.length);
    return matrix ? (s as Confusion) : null;
  }
  return null;
}
