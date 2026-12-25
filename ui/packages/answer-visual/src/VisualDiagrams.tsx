import React, { useId, type ReactNode } from "react";
import type { FlowNode, FlowGraphBlock, LayersBlock, ScaleBlock, MatrixBlock, DecisionBlock } from "@focus/reader-contracts";

/** Measure visual character width (CJK = 2, ASCII = 1) and wrap cleanly into <=2 lines. */
function wrapText(text: string, maxUnits: number): string[] {
  const unit = (ch: string) => (ch.codePointAt(0)! > 255 ? 2 : 1);
  const lines: string[] = [];
  let cur = "";
  let curW = 0;
  for (const ch of Array.from(text)) {
    const w = unit(ch);
    if (cur && curW + w > maxUnits) {
      lines.push(cur.trim());
      cur = ch;
      curW = w;
    } else {
      cur += ch;
      curW += w;
    }
  }
  if (cur.trim()) lines.push(cur.trim());
  if (lines.length > 2) {
    return [lines[0], lines.slice(1).join("").slice(0, Math.max(4, Math.floor(maxUnits * 0.7))) + "…"];
  }
  return lines;
}

interface NodeBox {
  x: number; y: number; w: number; h: number; cx: number; cy: number; node: FlowNode;
}

/** Route in layer coordinates; swapping axes gives LR and TB the same clearance. */
function routeEdge(a: NodeBox, b: NodeBox, boxes: NodeBox[], direction: "TB" | "LR") {
  const horizontal = (direction === "LR" && a.x !== b.x) || a.y === b.y;
  const axis = (box: NodeBox) => horizontal ? box.x : box.y;
  const size = (box: NodeBox) => horizontal ? box.w : box.h;
  const side = (box: NodeBox) => horizontal ? box.y : box.x;
  const breadth = (box: NodeBox) => horizontal ? box.h : box.w;
  const point = (u: number, v: number) => horizontal ? `${u} ${v}` : `${v} ${u}`;
  const forward = axis(b) > axis(a);
  const start = axis(a) + (forward ? size(a) : 0);
  const end = axis(b) + (forward ? -2 : size(b) + 2);
  const from = side(a) + breadth(a) / 2, to = side(b) + breadth(b) / 2;
  const between = boxes.filter(n => n !== a && n !== b &&
    axis(n) > Math.min(start, end) && axis(n) + size(n) < Math.max(start, end));
  const blocked = between.some(n => {
    const cross = from + (to - from) * (axis(n) + size(n) / 2 - start) / (end - start);
    return cross >= side(n) - 10 && cross <= side(n) + breadth(n) + 10;
  });
  const mid = (start + end) / 2;
  let label = (from + to) / 2;
  let path: string;
  if (blocked) {
    const low = Math.min(...between.map(side)) - 12;
    const high = Math.max(...between.map(n => side(n) + breadth(n))) + 12;
    label = Math.abs(from - low) < Math.abs(from - high) ? low : high;
    const bend = forward ? 12 : -12;
    path = `Q ${point(start + bend, from)} ${point(start + bend, label)} L ${point(end - bend, label)}
            Q ${point(end - bend, to)} ${point(end, to)}`;
  } else {
    path = `C ${point(mid, from)} ${point(mid, to)} ${point(end, to)}`;
  }
  return { d: `M ${point(start, from)} ${path}`, mx: horizontal ? mid : label, my: horizontal ? label : mid };
}

export function FlowGraphSvg({
  block,
  activeNodeId,
  onSelectNode,
}: {
  block: FlowGraphBlock;
  activeNodeId: string | null;
  onSelectNode: (node: FlowNode) => void;
}) {
  const uid = useId().replace(/:/g, "");
  const dir = block.direction ?? "TB";

  // Group nodes by sorted layer numbers
  const layerNums = [...new Set(block.nodes.map((n) => n.layer))].sort((a, b) => a - b);
  const byLayer = new Map<number, FlowNode[]>();
  for (const l of layerNums) {
    byLayer.set(
      l,
      block.nodes.filter((n) => n.layer === l),
    );
  }

  const pos = new Map<string, NodeBox>();

  let svgW = 680;
  let svgH = 260;

  if (dir === "LR") {
    const colGap = Math.max(44, ...block.edges.map(edge => (edge.label?.length ?? 0) * 13 + 40));
    const rowGap = 20;
    const nodeW = block.nodes.every(n => !n.sub && n.label.length <= 6) ? 106 : 156;
    const nodeH = 60;
    const maxRows = Math.max(...layerNums.map((l) => byLayer.get(l)!.length));
    const padX = 24;
    const padY = 44;
    svgW = Math.max(660, padX * 2 + layerNums.length * nodeW + (layerNums.length - 1) * colGap);
    svgH = Math.max(180, padY * 2 + maxRows * nodeH + (maxRows - 1) * rowGap);

    layerNums.forEach((l, colIdx) => {
      const list = byLayer.get(l)!;
      const totalH = list.length * nodeH + (list.length - 1) * rowGap;
      const startY = (svgH - totalH) / 2;
      const x = padX + colIdx * (nodeW + colGap);
      list.forEach((node, rowIdx) => {
        const y = startY + rowIdx * (nodeH + rowGap);
        pos.set(node.id, { x, y, w: nodeW, h: nodeH, cx: x + nodeW / 2, cy: y + nodeH / 2, node });
      });
    });
  } else {
    // TB layout (default for architecture & branching flows)
    const padX = 24;
    const padTop = 28;
    const padBottom = 26;
    const colGap = 24;
    const rowGap = 48;
    const nodeH = 56;
    const nodeW = 156;
    const pitch = nodeW + colGap;
    const rows = layerNums.map(layer => byLayer.get(layer)!);
    const groupAnchorX = new Map<string, number>();
    const grouped = block.nodes.filter(n => n.group);
    const first = Math.min(...grouped.map(n => n.layer));
    const last = Math.max(...grouped.map(n => n.layer));
    let columns = 0;
    // Reserve each group's widest row so siblings never share a column.
    for (const group of block.groups ?? []) {
      groupAnchorX.set(group.id, columns * pitch);
      columns += Math.max(...rows.map(row => row.filter(n => n.group === group.id).length));
    }
    const freeColumn = columns;
    columns += Math.max(0, ...rows.filter(row => row[0].layer >= first && row[0].layer <= last)
      .map(row => row.filter(n => !n.group).length));
    svgW = Math.max(svgW, (Math.max(columns, ...rows.map(row => row.length)) * pitch) - colGap + padX * 2);

    let curY = padTop;
    rows.forEach(row => {
      if (row.some(n => n.group && !grouped.some(other => other.group === n.group && other.layer < n.layer))) curY += 24;
      const insideGroups = row[0].layer >= first && row[0].layer <= last;
      const startX = (svgW - (insideGroups ? columns : row.length) * pitch + colGap) / 2;
      const used = new Map<string | undefined, number>();
      row.forEach((node, i) => {
        const slot = used.get(node.group) ?? 0;
        used.set(node.group, slot + 1);
        const anchor = node.group ? groupAnchorX.get(node.group)! : freeColumn * pitch;
        const x = startX + (insideGroups ? anchor + slot * pitch : i * pitch);
        pos.set(node.id, { x, y: curY, w: nodeW, h: nodeH, cx: x + nodeW / 2, cy: curY + nodeH / 2, node });
      });
      curY += nodeH + rowGap;
    });
    svgH = Math.max(180, curY - rowGap + padBottom);
  }

  // Compute group bounding boxes (tighter horizontal padding so adjacent groups never touch)
  const groupBoxes = (block.groups ?? [])
    .map((g) => {
      const members = block.nodes.filter((n) => n.group === g.id).map((n) => pos.get(n.id)!).filter(Boolean);
      if (!members.length) return null;
      const minX = Math.min(...members.map((m) => m.x)) - 9;
      const maxX = Math.max(...members.map((m) => m.x + m.w)) + 9;
      const minY = Math.min(...members.map((m) => m.y)) - 25;
      const maxY = Math.max(...members.map((m) => m.y + m.h)) + 10;
      return { group: g, x: minX, y: minY, w: maxX - minX, h: maxY - minY };
    })
    .filter((x): x is NonNullable<typeof x> => x !== null);

  return (
    <div className="vg-responsive" data-wide={svgW > 850}>
      <div className="vg-relations">
        {block.edges.map((edge,i) => <div key={i}>
          {[edge.from,edge.to].map((id,j) => {
            const n = pos.get(id)!.node;
            return <React.Fragment key={id}>{j === 1 && <small>{edge.label} {edge.dashed ? "⇢" : "→"}</small>}
              <button type="button" aria-label={n.label+"的依据"} onClick={() => onSelectNode(n)}>{n.label}{n.sub && <small>{n.sub}</small>}</button></React.Fragment>;
          })}
        </div>)}
      </div>
    <div className="vg-scroll">
      <svg
        className="vg-svg"
        style={{ minWidth: svgW * 0.8 }}
        viewBox={`0 0 ${svgW} ${svgH}`}
        role="group"
        aria-label={block.title}
      >
        <defs>
          <marker
            id={`arr-${uid}`}
            viewBox="0 0 10 10"
            refX="8.5"
            refY="5"
            markerWidth="6.5"
            markerHeight="6.5"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 9 5 L 1 8.5 z" className="vg-arrow-head" />
          </marker>
        </defs>

        {/* 1. Group containers */}
        {groupBoxes.map(({ group, x, y, w, h }) => (
          <g key={group.id} className={`vg-group vg-tone--${group.tone}`}>
            <rect x={x} y={y} width={w} height={h} rx="10" />
            <text x={x + 10} y={y + 16} className="vg-group-label">
              {group.label}
            </text>
          </g>
        ))}

        {/* 2. Edges */}
        {block.edges.map((edge, idx) => {
          const a = pos.get(edge.from);
          const b = pos.get(edge.to);
          if (!a || !b) return null;

          const { d, mx, my } = routeEdge(a, b, [...pos.values()], dir);
          const labelW = edge.label ? Math.max(36, edge.label.length * 13 + 14) : 0;
          return (
            <g key={idx} className="vg-edge">
              <path
                d={d}
                className={edge.dashed ? "vg-edge-path is-dashed" : "vg-edge-path"}
                markerEnd={`url(#arr-${uid})`}
              />
              {edge.label && (
                <g transform={`translate(${mx}, ${my})`}>
                  <rect
                    x={-labelW / 2}
                    y={-10}
                    width={labelW}
                    height={18}
                    rx={9}
                    className="vg-edge-pill"
                  />
                  <text x={0} y={3} textAnchor="middle" className="vg-edge-text">
                    {edge.label}
                  </text>
                </g>
              )}
            </g>
          );
        })}

        {/* 3. Nodes */}
        {block.nodes.map((node) => {
          const box = pos.get(node.id);
          if (!box) return null;
          const active = activeNodeId === node.id;
          const maxUnits = Math.max(12, Math.floor((box.w - 18) / 7));
          const titleLines = wrapText(node.label, maxUnits);
          const subLines = node.sub ? wrapText(node.sub, maxUnits + 2) : [];
          const titleY = box.cy - ((titleLines.length - 1) * 14 + subLines.length * 13) / 2 + 4;
          const subY = titleY + titleLines.length * 14;

          return (
            <g
              key={node.id}
              className={`vg-node vg-role--${node.role}${active ? " is-active" : ""}`}
              role="button"
              tabIndex={0}
              aria-label={`${node.label}${node.sub ? "：" + node.sub : ""}（点击查看原文依据）`}
              onClick={() => onSelectNode(node)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelectNode(node);
                }
              }}
            >
              <rect x={box.x} y={box.y} width={box.w} height={box.h} rx="8" className="vg-node-box" />
              {/* Subtle top role bar */}
              <path
                d={`M ${box.x + 8} ${box.y + 1.5} H ${box.x + box.w - 8}`}
                className="vg-node-bar"
              />
              <text x={box.cx} y={titleY} textAnchor="middle" className="vg-node-title">
                {titleLines.map((ln, i) => (
                  <tspan key={i} x={box.cx} dy={i === 0 ? 0 : 14}>
                    {ln}
                  </tspan>
                ))}
              </text>
              {subLines.length > 0 && (
                <text x={box.cx} y={subY} textAnchor="middle" className="vg-node-sub">
                  {subLines.map((line, i) => <tspan key={i} x={box.cx} dy={i === 0 ? 0 : 13}>{line}</tspan>)}
                </text>
              )}
            </g>
          );
        })}
      </svg></div>
    </div>
  );
}

export function LayersFigure({ block, chips }: { block: LayersBlock; chips: (ids: string[]) => ReactNode }) {
  const isNested = block.variant === "nested";
  return (
    <div className={`vg-layers vg-layers--${block.variant}`}>
      {block.items.map((item, i) => {
        const funnelWidth = isNested ? 100 : Math.max(76, 100 - i * 6);
        const indent = isNested ? i * 16 : 0;
        return (
          <div
            key={i}
            className="vg-layer-band"
            style={
              isNested
                ? { marginLeft: `${indent}px` }
                : { width: `${funnelWidth}%`, marginInline: "auto" }
            }
          >
            <div className="vg-layer-top">
              <span className="vg-layer-idx">{i + 1}</span>
              <strong>{item.name}</strong>
              {item.tag && <span className="vg-layer-tag">{item.tag}</span>}
              <span className="vg-layer-ev">
                {chips(item.evidence)}
              </span>
            </div>
            <div className="vg-chip-row">
              {item.keeps.map((k, j) => (
                <span key={`k-${j}`} className="vg-chip vg-chip--keep">
                  {k}
                </span>
              ))}
              {(item.drops ?? []).map((d, j) => (
                <span key={`d-${j}`} className="vg-chip vg-chip--drop">
                  × {d.replace(/^[×✕]\s*/, "")}
                </span>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function ScaleFigure({ block, chips }: { block: ScaleBlock; chips: (ids: string[]) => ReactNode }) {
  return (
    <div className="vg-scale">
      {block.threshold && (
        <div className="vg-scale-thresh-row">
          <div className="vg-scale-label-spacer" />
          <div className="vg-scale-thresh-canvas">
            <span
              className="vg-thresh-pill"
              style={{ left: `clamp(25%, ${block.threshold.pos}%, 75%)` }}
            >
              {block.threshold.label}
            </span>
          </div>
        </div>
      )}
      <div className="vg-scale-body">
        {block.tracks.map((tr, i) => (
          <div key={i} className="vg-scale-row">
            <div className="vg-scale-meta">
              <strong>{tr.label}</strong>
              {tr.sub && <small>{tr.sub}</small>}
              {tr.tag && <span className="vg-bar-tag">{tr.tag}</span>}
            </div>
            <div className="vg-scale-rail">
              {block.threshold && (
                <span
                  className="vg-thresh-line"
                  style={{ left: `${block.threshold.pos}%` }}
                  aria-hidden="true"
                />
              )}
              <div
                className={`vg-scale-bar vg-bar--${tr.tone}`}
                style={{
                  left: `${tr.start}%`,
                  width: `${tr.end - tr.start}%`,
                }}
              >

              </div>
            </div>
            <div className="vg-scale-ev">
              {chips(tr.evidence)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function MatrixFigure({ block, chips }: { block: MatrixBlock; chips: (ids: string[]) => ReactNode }) {
  const shared = block.rows.every(row => row.evidence.join("|") === block.rows[0].evidence.join("|"));
  return <div className="vg-matrix-wrap">
    <table className="vg-matrix"><thead><tr><th scope="col">维度</th>
      {block.subjects.map((subject,i) => <th scope="col" key={i}>{subject}</th>)}</tr></thead>
    <tbody>{block.rows.map((row,i) => <tr key={i}>
      <th scope="row">{row.dimension}{!shared && chips(row.evidence)}</th>
      {row.cells.map((cell,j) => <td key={j} data-tone={cell.tone}>{cell.text}</td>)}
    </tr>)}</tbody></table>
    {shared && chips(block.rows[0].evidence)}
  </div>;
}

export function DecisionFigure({ block, chips }: { block: DecisionBlock; chips: (ids: string[]) => ReactNode }) {
  return (<>
    <div className="ce-decision-pivot">
      {block.context && (
        <span className="ce-decision-ctx">{block.context}</span>
      )}
      <strong className="ce-decision-q">{block.question}</strong>
    </div>
    <div className="ce-decision-branches">
      {block.branches.map((br, i) => (
        <div
          key={i}
          className={`ce-branch${br.terminal ? " is-terminal" : ""}`}
        >
          <div className="ce-branch-when">
            <span className="ce-branch-mark" aria-hidden="true">
              {br.terminal ? "⊣" : "→"}
            </span>
            <strong>{br.when}</strong>
          </div>
          <p className="ce-branch-action">{br.action}</p>
          {br.outcome && (
            <p className="ce-branch-outcome">{br.outcome}</p>
          )}
          <div className="ce-branch-ev">
            {chips(br.evidence)}
          </div>
        </div>
      ))}
    </div>
  </>);
}
