import { BatteryProgress } from "./BatteryProgress";
import type { ReactNode } from "react";
import type { BlogStatus, ProcessingBatch, LibrarySource, LibraryTopic } from "@focus/reader-contracts";
import { blogSummary, type SourceStatus, type primaryAction } from "./source-status";

export type SourceViewProps = {
  uploadItem?: ProcessingBatch["items"][number];
  source: LibrarySource; status: SourceStatus; action: ReturnType<typeof primaryAction>; blog: BlogStatus | undefined;
  topics: readonly LibraryTopic[]; selected: boolean; expanded: boolean; candidate: boolean; menu: ReactNode;
  unified?: boolean; onOverview?: () => void; onBlog?: () => void;
  onSelect: () => void; onPrimary: () => void; onTopic: (id: string) => void;
};
export function sourceAttributes(source: LibrarySource, status: SourceStatus) {
  return { "data-reading-status": status.phase, "data-status": source.parseStatus !== "ready" ? "failed" : status.phase === "unstarted" ? "unread" : status.phase };
}
export function SourceKind({ source }: { source: LibrarySource }) {
  return <span className="source-badge" data-kind={source.kind}>{source.format ?? (source.kind === "paper" ? "PDF" : "HTML")}</span>;
}
export function SourceTitle({ source, expanded, onSelect, onPrimary, action }: SourceViewProps) {
  return <h3><button className="library-source-title" id={`source-title-${source.sourceId}`} title={source.title} aria-expanded={expanded} aria-controls={`source-details-${source.sourceId}`}
    onClick={event => { event.stopPropagation(); onSelect(); }} onDoubleClick={event => { event.stopPropagation(); if (!action.disabled) onPrimary(); }}>{source.displayTitle || source.title}</button></h3>;
}
export function SourceMeta({ source, topics, onTopic }: Pick<SourceViewProps, "source" | "topics" | "onTopic">) {
  return <div className="library-source-meta"><span>{[source.venue, source.publishedAt].filter(Boolean).join(" · ")}</span>{source.topicIds.map(id => <a href="/library" key={id} onClick={event => { event.preventDefault(); event.stopPropagation(); onTopic(id); }} onDoubleClick={event => event.stopPropagation()}>#{topics.find(t => t.topicId === id)?.title ?? id}</a>)}{source.topicIds.length === 0 && <span>未归类</span>}</div>;
}
export function SourceState({ source, status, candidate, bar = true }: Pick<SourceViewProps, "source" | "status" | "candidate"> & { bar?: boolean }) {
  const { operation } = status;
  return <div className="library-source-status" data-tone={status.tone}>
    <span><i aria-hidden="true" />{status.label}{candidate && <small>新计划可用</small>}</span>
    {operation && <small className="library-source-operation" data-tone={operation.tone}>{operation.label}{operation.detail && ` · ${operation.detail}`}</small>}
    {operation?.kind === "preparing" && <progress aria-label={`${source.title} 阅读准备进度`} aria-valuetext={operation.detail}
      max={operation.count?.total} value={operation.count?.completed} />}
    {bar && operation?.kind !== "preparing" && <BatteryProgress label={`${source.title} 精读进度`} progress={status.progress} />}
  </div>;
}
export function SourceArtifacts({ source, blog, onOverview, onBlog, unified }: Pick<SourceViewProps, "source" | "blog" | "onOverview" | "onBlog" | "unified">) {
  const summary = blogSummary(blog);
  // A zero note count is not information; only show the counter once notes exist.
  return <div className="library-source-artifacts">{source.noteCount > 0 && <span title={`${source.noteCount} 条笔记`}>✎ {source.noteCount}</span>}{!unified && <button type="button" disabled={!onOverview} onClick={event => { event.stopPropagation(); onOverview?.(); }} onDoubleClick={event => event.stopPropagation()}>文章结构</button>}{!unified && <button type="button" onClick={event => { event.stopPropagation(); onBlog?.(); }} onDoubleClick={event => event.stopPropagation()} data-tone={summary.tone} title={summary.label} aria-label={`博客：${summary.label}`}><i aria-hidden="true" />带读博客</button>}</div>;
}
export function SourcePrimary({ action, onPrimary, solid = false }: Pick<SourceViewProps, "action" | "onPrimary"> & { solid?: boolean }) {
  return <button className={solid ? "workspace-primary" : "library-source-primary"} title={action.title} disabled={action.disabled} onClick={event => { event.stopPropagation(); onPrimary(); }} onDoubleClick={event => event.stopPropagation()}>{action.label}</button>;
}
