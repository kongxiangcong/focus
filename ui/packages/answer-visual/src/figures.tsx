import { useId } from "react";
import type { Block } from "./contract";
import { useDisplayed } from "./VisualBlocks";

type FigureProps<T extends Block["type"]> = {
  block: Extract<Block, { type: T }>;
  language: string;
  evidenceNumbers?: Readonly<Record<string, number>>;
  onEvidence?: (id: string) => void;
};
const colors = ["var(--reader-series-1, LinkText)", "var(--reader-series-2, CanvasText)",
  "var(--reader-series-3, Highlight)", "var(--reader-series-4, VisitedText)"];
function Citation({
  id,
  evidenceNumbers,
  onEvidence,
}: {
  id: string;
  evidenceNumbers?: Readonly<Record<string, number>>;
  onEvidence?: (id: string) => void;
}) {
  return onEvidence ? (
    <button className="visual-citation" type="button" onClick={() => onEvidence(id)}>
      [{evidenceNumbers?.[id] ?? id}]
    </button>
  ) : (
    <span>[{evidenceNumbers?.[id] ?? id}]</span>
  );
}
export function ChartFigure({
  block,
  language,
  evidenceNumbers,
  onEvidence,
}: FigureProps<"chart">) {
  const zh = language.startsWith("zh");
  const first = block.series[0].points[0];
  const points = block.series.flatMap((s) => s.points);
  const labels = [...new Set(points.map((p) => p.method))];
  const values = points.flatMap((p) =>
    p.value === null ? [] : [Number(p.value)],
  );
  const low = Math.min(0, ...values),
    high = Math.max(0, ...values);
  const range = high - low || 1;
  const graph =
    labels.length <= 8 &&
    block.series.length <= colors.length &&
    Number.isFinite(range) &&
    values.every(Number.isFinite);
  useDisplayed(block.id, graph ? "chart" : "table");
  const y = (n: number) => 104 - 88 * ((n - low) / range);
  const ticks = [...new Set([low, 0, high])];
  const tickLabel = (v: number) => Math.abs(v) >= 10000 || (v !== 0 && Math.abs(v) < 0.01) ? v.toExponential(1) : String(Number(v.toPrecision(4)));
  const slot = 246 / labels.length;
  const x = (i: number) => 60 + slot * (i + 0.5);
  return (
    <figure>
      <figcaption>{block.title}</figcaption>
      <p>
        {block.condition} · {first.metric} ({first.unit})
      </p>
      {graph && (
        <>
          <ul className="visual-legend">
            {block.series.map((s, i) => (
              <li key={s.name}>
                <i style={{ background: colors[i] }} />
                {s.name}
              </li>
            ))}
          </ul>
          <svg
            className="visual-chart"
            viewBox="0 0 320 130"
            aria-hidden="true"
          >
            {ticks.map(tick => <g key={tick}>
              <line x1="60" y1={y(tick)} x2="306" y2={y(tick)} stroke="currentColor" opacity={tick === 0 ? 0.65 : 0.25} />
              <text x="55" y={y(tick) + 4} textAnchor="end">{tickLabel(tick)}</text>
            </g>)}
            {block.series.map((series, j) => {
              let previous: { x: number; y: number } | null = null;
              return labels.map((label, i) => {
                const point = series.points.find((p) => p.method === label);
                if (point?.value == null) {
                  previous = null;
                  return null;
                }
                const cy = y(Number(point.value)),
                  cx = x(i);
                if (block.chartType === "bar") {
                  const width = (slot * 0.76) / block.series.length;
                  return (
                    <rect
                      key={j + ":" + i}
                      x={cx - slot * 0.38 + width * j}
                      width={width * 0.94}
                      y={Math.min(cy, y(0))}
                      height={Math.abs(cy - y(0))}
                      fill={colors[j]}
                    />
                  );
                }
                const from = previous;
                previous = { x: cx, y: cy };
                return (
                  <g key={j + ":" + i}>
                    {from && (
                      <line
                        x1={from.x}
                        y1={from.y}
                        x2={cx}
                        y2={cy}
                        stroke={colors[j]}
                        strokeWidth="2"
                      />
                    )}
                    <circle cx={cx} cy={cy} r="3" fill={colors[j]} />
                  </g>
                );
              });
            })}
            {labels.map((label, i) => (
              <text key={label} x={x(i)} y="121" textAnchor="middle">
                {i + 1}
              </text>
            ))}
          </svg>
        </>
      )}
      <table aria-label={block.title}>
        <thead>
          <tr>
            {[
              zh ? "方法" : "Method",
              zh ? "系列" : "Series",
              first.metric + " (" + first.unit + ")",
              zh ? "依据" : "Evidence",
            ].map((h, i) => (
              <th key={i} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {block.series.flatMap((series) =>
            series.points.map((point) => (
              <tr key={JSON.stringify([series.name, point.method])}>
                <th scope="row">
                  {graph && labels.indexOf(point.method) + 1 + ". "}
                  {point.method}
                </th>
                <td>{series.name}</td>
                <td>{point.value ?? "—"}</td>
                <td>
                  <Citation id={point.evidenceId} evidenceNumbers={evidenceNumbers} onEvidence={onEvidence} />
                </td>
              </tr>
            )),
          )}
        </tbody>
      </table>
      {points.some((p) => p.value === null) && (
        <small>{zh ? "— 表示缺测" : "— means missing"}</small>
      )}
    </figure>
  );
}
// Wrap at word boundaries, including labels with no spaces. Leave room for wide glyphs.
function wrapNodeLabel(label: string) {
  const lines: string[] = [];
  const width = (s: string) => Array.from(s).reduce((n, c) => n + (c.codePointAt(0)! > 255 ? 2 : 1), 0);
  let line = "";
  for (const word of label.split(/\s+/)) {
    if (line && width(line + " " + word) > 22) { lines.push(line); line = ""; }
    if (line) line += " ";
    for (const char of word) {
      if (width(line + char) > 22) { lines.push(line); line = ""; }
      line += char;
    }
  }
  if (line) lines.push(line);
  return lines;
}

export function FlowFigure({
  block,
  language,
  evidenceNumbers,
  onEvidence,
}: FigureProps<"flow">) {
  const arrow = useId();
  const zh = language.startsWith("zh");
  const graph =
    block.nodes.length <= 6 &&
    block.edges.length <= 8 &&
    block.edges.every((e) => e.from !== e.to);
  useDisplayed(block.id, graph ? "flow" : "edges");
  let height = 8;
  const boxes = block.nodes.map(node => {
    const lines = wrapNodeLabel(node.label);
    const top = height;
    const bottom = top + 20 + lines.length * 17;
    height = bottom + 28;
    return { lines, top, bottom, center: (top + bottom) / 2 };
  });
  const index = new Map(block.nodes.map((node, i) => [node.id, i]));
  return (
    <figure>
      <figcaption>{block.title}</figcaption>
      <p>{block.arrowMeaning}</p>
      {graph && (
        <svg className="visual-flow" viewBox={`0 0 300 ${height - 20}`} aria-hidden="true">
          <defs>
            <marker
              id={arrow}
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto"
            >
              <path d="M0 0 L10 5 L0 10 Z" fill="currentColor" />
            </marker>
          </defs>
          {block.edges.map((edge, i) => {
            const from = index.get(edge.from)!;
            const to = index.get(edge.to)!;
            const a = boxes[from], b = boxes[to];
            const side = to > from ? 244 : 56;
            const lane = side + (to > from ? 1 : -1) * (10 + 5 * i);
            const path = to === from + 1
              ? `M150 ${a.bottom} V${b.top - 2}`
              : `M${side} ${a.center} H${lane} V${b.center} H${side + (to > from ? 2 : -2)}`;
            return <path key={i} d={path} fill="none" stroke="currentColor" markerEnd={`url(#${arrow})`} />;
          })}
          {boxes.map(({ lines, top, bottom }, i) => (
            <g key={block.nodes[i].id}>
              <rect x="56" y={top} width="188" height={bottom - top} rx="6" fill="none" stroke="currentColor" />
              <text x="150" textAnchor="middle">{lines.map((line, j) =>
                <tspan key={j} x="150" y={top + 22 + 17 * j}>{line}</tspan>)}</text>
            </g>
          ))}
        </svg>
      )}
      <ol aria-label={zh ? "节点" : "Nodes"}>
        {block.nodes.map((node) => (
          <li key={node.id}>{node.label}</li>
        ))}
      </ol>
      <ul aria-label={zh ? "有向边" : "Directed edges"}>
        {block.edges.map((edge, i) => (
          <li key={i}>
            {block.nodes[index.get(edge.from)!].label} →{" "}
            {block.nodes[index.get(edge.to)!].label} · {edge.relation}{" "}
            <Citation id={edge.evidenceId} evidenceNumbers={evidenceNumbers} onEvidence={onEvidence} />
          </li>
        ))}
      </ul>
    </figure>
  );
}
