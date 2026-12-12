import type { ReactNode } from "react";
import type { ExplanationEvidenceEntry, StaticBlock } from "@focus/reader-contracts";

function changes(text: string) {
  const rows = text.trim().split("\n").map(line => line.trim().slice(1,-1).split("|").map(s => s.trim()));
  if (!text.trim().split("\n").every(line=>line.trim().startsWith("|") && line.trim().endsWith("|")) || rows.length < 4 || rows.length > 14 ||
      rows.some(row => row.length !== rows[0].length) || !rows[1].every(x => /^:?-{3,}:?$/.test(x))) return;
  const col = rows[0].findIndex(x => x.includes("→"));
  if (col < 1 || rows[0].filter(x => x.includes("→")).length !== 1) return;
  const pairs = [];
  for (const cells of rows.slice(2)) {
    const m = /^(\d+(?:\.\d+)?)\s*→\s*(\d+(?:\.\d+)?)$/.exec(cells[col]);
    if (!m || !cells[0] || !(Number(m[1]) > 0) || !Number.isFinite(Number(m[1])) ||
        Number(m[2]) > Number(m[1])) return;
    pairs.push({ label: cells[0], values: cells[col], reduction: 100 * (1 - Number(m[2])/Number(m[1])) });
  }
  return <div className="vg-changes">
    <div><strong>{rows[0][0]}</strong><span>{rows[0][col]}</span><strong>降幅</strong></div>
    {pairs.map((p,i) => <div key={i}><span>{p.label}</span><span>{p.values}</span>
      <strong>{p.reduction.toFixed(1)}%</strong><div className="vg-track"><i style={{width:p.reduction+"%"}} /></div></div>)}
    <small>各行按自身前值计算降幅，满宽为 100%。其余条件见原表。</small>
  </div>;
}

export function StaticFigure({block,index,markdown,chips}: {
  block:StaticBlock; index:Record<string,ExplanationEvidenceEntry>;
  markdown:(text:string)=>ReactNode; chips:(ids:string[])=>ReactNode;
}) {
  if (block.type === "timeline") {
    const times = [...new Set(block.events.map(e=>e.when))];
    const lanes = [...new Set(block.events.map(e=>e.lane ?? ""))];
    return <div className="vg-time">
      {times.map(time => <div key={time} className="vg-event" data-stop={block.events.some(e=>e.when===time && e.boundary)}>
        <strong>{time}</strong>
        <div className="vg-lanes" style={{gridTemplateColumns:"repeat("+lanes.length+", minmax(0,1fr))"}}>
          {lanes.map(lane => <div key={lane}>{block.events.filter(e=>e.when===time && (e.lane??"")===lane).map((e,i) =>
            <div key={i}>{lane && <small>{lane}</small>}{e.action} {chips(e.evidence)}</div>)}</div>)}
        </div></div>)}
    </div>;
  }
  if (block.type === "formula") return <div className="vg-equation">
    {markdown("$$\n"+block.latex+"\n$$")}
    <dl>{block.terms.map((term,i)=><div key={i}><dt>{markdown("$"+term.symbol+"$")}</dt>
      <dd>{term.meaning} {chips(term.evidence)}</dd></div>)}</dl></div>;
  const quote = index[block.evidence[0]].quote.trim();
  if (block.type === "sourceFigure") {
    if (!/^!\[[^\]]*\]\((?:\.\/)?images\/[\p{L}\p{N}_. /-]+\)$/u.test(quote) || quote.includes("..")) return null;
    return <div className="vg-original">{markdown(quote)}<ol>{block.notes.map((n,i)=><li key={i}>{n}</li>)}</ol>{chips(block.evidence)}</div>;
  }
  return <>{changes(quote) ?? markdown(quote)}{chips(block.evidence)}</>;
}
