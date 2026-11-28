import { type Lineage, lineageLayout } from "@/lib/lakehouse";

/** Which tables each model reads, as boxes and arrows, and where each model column comes from. */
export function LineageGraph({ lineage }: { lineage: Lineage }) {
  const models = Object.entries(lineage.columns);
  return (
    <>
      {lineage.loop ? (
        <p className="alert" role="alert">
          <strong>No graph</strong>
          {lineage.loop}. A run refuses them too, so change one of them to read a table instead.
        </p>
      ) : (
        lineage.edges.length > 0 && <Graph lineage={lineage} />
      )}
      {models.map(([model, columns]) => (
        <details key={model} className="lake-lineage">
          <summary>Where the columns of {model} come from</summary>
          {columns === null ? (
            <p className="hint">Not traced: {lineage.untraced[model] ?? "it could not be read"}.</p>
          ) : (
            <ul>
              {Object.entries(columns).map(([column, from]) => (
                <li key={column}>
                  <code>{column}</code> ←{" "}
                  {from === null ? "unknown: no table it reads is known to have it" : from.length ? from.map((s) => `${s.table}.${s.column}`).join(", ") : "no column (a count or a constant)"}
                </li>
              ))}
            </ul>
          )}
        </details>
      ))}
    </>
  );
}

function Graph({ lineage }: { lineage: Lineage }) {
  const l = lineageLayout(lineage.edges);
  return (
    <figure className="figure">
      <div className="diagram graph-box">
        <svg width={l.width} height={l.height} viewBox={`0 0 ${l.width} ${l.height}`} role="img" aria-label={`Lineage: ${lineage.edges.map((e) => `${e.from} to ${e.to}`).join(", ")}`} className="er">
          <defs>
            <marker id="lineage-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" className="graph-head" />
            </marker>
          </defs>
          {l.edges.map((e) => {
            const [[x1, y1], [x2, y2]] = e.points;
            const bend = (x2 - x1) / 2;
            const d = e.points.length === 2 ? `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}` : `M${e.points.map(([x, y]) => `${x},${y}`).join(" L")}`;
            return <path key={`${e.from}-${e.to}`} d={d} fill="none" className="graph-edge" markerEnd="url(#lineage-arrow)" />;
          })}
          {l.nodes.map((n) => (
            <g key={n.id}>
              <rect x={n.x} y={n.y} width={l.w} height={l.h} rx={4} className="er-box" />
              <text x={n.x + l.w / 2} y={n.y + l.h / 2 + 5} textAnchor="middle" className="er-title">
                {n.id}
              </text>
            </g>
          ))}
        </svg>
      </div>
      <figcaption>An arrow runs from a table to each model that reads it, so data flows left to right.</figcaption>
    </figure>
  );
}
