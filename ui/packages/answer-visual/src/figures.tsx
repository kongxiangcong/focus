import { useId } from "react";
import type { Block } from "./contract";
import { useDisplayed } from "./VisualBlocks";

type FigureProps<T extends Block["type"]> = {
  block: Extract<Block, { type: T }>;
  language: string;
  evidenceNumbers?: Readonly<Record<string, number>>;
  onEvidence?: (id: string) => void;
};
const colors = ["#3975b6", "#b35a24", "#418659", "#975aa7"];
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
    <button type="button" onClick={() => onEvidence(id)}>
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
    labels.every((v) => Array.from(v).length <= 20) &&
    block.series.length <= colors.length &&
    Number.isFinite(range) &&
    values.every(Number.isFinite);
  useDisplayed(block.id, graph ? "chart" : "table");
  const y = (n: number) => 104 - 88 * ((n - low) / range);
  const slot = 280 / labels.length;
  const x = (i: number) => 20 + slot * (i + 0.5);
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
            <line x1="14" y1={y(0)} x2="306" y2={y(0)} stroke="currentColor" />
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
    block.nodes.every((n) => Array.from(n.label).length <= 5) &&
    block.edges.every((e) => e.from !== e.to);
  useDisplayed(block.id, graph ? "flow" : "edges");
  const coordinates = block.nodes.map((_, i) => {
    const angle = (i / block.nodes.length) * Math.PI * 2 - Math.PI / 2;
    return { x: 150 + 100 * Math.cos(angle), y: 83 + 62 * Math.sin(angle) };
  });
  const index = new Map(block.nodes.map((node, i) => [node.id, i]));
  return (
    <figure>
      <figcaption>{block.title}</figcaption>
      <p>{block.arrowMeaning}</p>
      {graph && (
        <svg className="visual-flow" viewBox="0 0 300 180" aria-hidden="true">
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
            const a = coordinates[index.get(edge.from)!],
              b = coordinates[index.get(edge.to)!];
            const dx = b.x - a.x,
              dy = b.y - a.y,
              len = Math.hypot(dx, dy);
            return (
              <line
                key={i}
                x1={a.x + (15 * dx) / len}
                y1={a.y + (15 * dy) / len}
                x2={b.x - (16 * dx) / len}
                y2={b.y - (16 * dy) / len}
                stroke="currentColor"
                markerEnd={"url(#" + arrow + ")"}
              />
            );
          })}
          {coordinates.map(({ x, y }, i) => (
            <g key={i}>
              <circle cx={x} cy={y} r="13" fill="none" stroke="currentColor" />
              <text x={x} y={y + 4} textAnchor="middle">
                {i + 1}
              </text>
              <text
                x={x}
                y={y + 26}
                textAnchor="middle"
                className="visual-node-label"
              >
                {block.nodes[i].label}
              </text>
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
