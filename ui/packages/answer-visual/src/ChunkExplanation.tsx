import { useMemo, useState, type ReactNode } from "react";
import { validExplanationBlock } from "@focus/reader-contracts";
import type { ExplanationBlock, ExplanationEvidenceEntry, ChunkExplanationRecord } from "@focus/reader-contracts";
import { StaticFigure } from "./StaticFigure";
import { FlowGraphSvg, LayersFigure, ScaleFigure, MatrixFigure, DecisionFigure } from "./VisualDiagrams";
import "./explanation.css";

const ROLE_LABEL: Record<ExplanationEvidenceEntry["role"], string> = {
  current: "当前段",
  neighbor_prev: "前文衔接",
  neighbor_next: "后文衔接",
};

function normalizeDisplayMath(markdown: string): string {
  const parts = markdown.split(/(```[\s\S]*?```)/g);
  return parts
    .map((part, idx) => {
      if (idx % 2 === 1) return part;
      return part.replace(
        /(^|\n)[ \t]*\$\$[ \t]*([\s\S]+?)[ \t]*\$\$[ \t]*(?=\n|$)/g,
        (_m, lead: string, inner: string) =>
          `${lead ? "\n\n" : ""}$$\n${inner.trim()}\n$$\n\n`,
      );
    })
    .join("")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function EvidenceChips({
  ids,
  index,
  selected,
  onSelect,
}: {
  ids: readonly string[];
  index: Record<string, ExplanationEvidenceEntry>;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const unique = [...new Set(ids)];
  if (!unique.length) return null;
  return (
    <span className="ce-ev-list" aria-label="原文依据">
      {unique.map((id) => {
        const entry = index[id];
        const lineText = entry
          ? entry.lines[0] === entry.lines[1]
            ? `L${entry.lines[0]}`
            : `L${entry.lines[0]}–${entry.lines[1]}`
          : id;
        const active = selected === id;
        return (
          <button
            key={id}
            type="button"
            className={`ce-ev-btn${active ? " is-active" : ""}`}
            aria-pressed={active}
            title={entry ? `${ROLE_LABEL[entry.role]} · ${lineText}` : id}
            onClick={() => onSelect(id)}
          >
            {entry && entry.role !== "current"
              ? `${ROLE_LABEL[entry.role]}·`
              : ""}
            {lineText}
          </button>
        );
      })}
    </span>
  );
}

function EvidenceQuote({
  id,
  entry,
  onClose,
}: {
  id: string;
  entry: ExplanationEvidenceEntry;
  onClose: () => void;
}) {
  const lineText =
    entry.lines[0] === entry.lines[1]
      ? `L${entry.lines[0]}`
      : `L${entry.lines[0]}–${entry.lines[1]}`;
  return (
    <blockquote className="ce-quote" aria-live="polite">
      <header>
        <cite>
          {ROLE_LABEL[entry.role]} · {lineText}（{id}）
        </cite>
        <button type="button" onClick={onClose} aria-label="收起引文">
          收起
        </button>
      </header>
      <p>{entry.quote}</p>
    </blockquote>
  );
}

function IllustrativeNotice({
  illustrative,
  assumptions,
}: {
  illustrative?: boolean;
  assumptions?: string[];
}) {
  if (!illustrative) return null;
  return (
    <div className="ce-illustrative" role="note">
      <strong>机制示意 · 非实测</strong>
      {assumptions && assumptions.length > 0 && (
        <span>{assumptions.join("；")}</span>
      )}
    </div>
  );
}


type Props = { inline?: boolean } & Pick<ChunkExplanationRecord, "blocks" | "evidenceIndex"> & { renderMarkdown: (markdown: string) => ReactNode };

function Block({ block, evidenceIndex, renderMarkdown, inline }: Omit<Props, "blocks"> & { block: ExplanationBlock }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [activeNode, setActiveNode] = useState<string | null>(null);
  const toggle = (id: string) => setSelected(current => current === id ? null : id);
  const chips = (ids: string[]) => inline ? null : <EvidenceChips ids={ids} index={evidenceIndex} selected={selected} onSelect={toggle} />;
  function content() {
    switch (block.type) {
      case "timeline": case "formula": case "sourceTable": case "sourceFigure":
        return <StaticFigure block={block} index={evidenceIndex} markdown={renderMarkdown} chips={chips} />;
      case "text": return <>{renderMarkdown(normalizeDisplayMath(block.markdown))}{chips(block.evidence)}</>;
      case "flowgraph": return <>
        <FlowGraphSvg block={block} activeNodeId={activeNode} onSelectNode={node => {
          setSelected(node.evidence[0]); setActiveNode(node.id);
        }} />
        {chips([...block.nodes.flatMap(n => n.evidence), ...block.edges.flatMap(e => e.evidence ?? [])])}
      </>;
      case "layers": return <LayersFigure block={block} chips={chips} />;
      case "scale": return <ScaleFigure block={block} chips={chips} />;
      case "matrix": return <MatrixFigure block={block} chips={chips} />;
      case "decision": return <DecisionFigure block={block} chips={chips} />;
    }
  }
  return <section className={block.type === "text" ? "ce-block ce-prose" : "ce-block ce-visual-card"} data-block-id={block.id}>
    {"title" in block && <h4>{block.title}</h4>}
    {"caption" in block && block.caption && <p className="ce-card-caption">{block.caption}</p>}
    <IllustrativeNotice illustrative={block.illustrative} assumptions={block.assumptions} />
    {content()}
    {"caveat" in block && block.caveat && <p className="ce-caveat">{block.caveat}</p>}
    {!inline && selected && evidenceIndex[selected] && <EvidenceQuote id={selected} entry={evidenceIndex[selected]} onClose={() => {
      setSelected(null); setActiveNode(null);
    }} />}
  </section>;
}
export function ChunkExplanation({ blocks, ...props }: Props) {
  const accepted = useMemo(() => {
    const seen = new Set<string>();
    return blocks.filter(block => validExplanationBlock(block, props.evidenceIndex, seen));
  }, [blocks, props.evidenceIndex]);
  return <div className="ce-stack">{accepted.map(block => <Block key={block.id} block={block} {...props} />)}</div>;
}
