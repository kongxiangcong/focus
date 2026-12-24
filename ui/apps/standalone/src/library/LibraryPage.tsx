import { ArticleOverviewPanel } from "@focus/reader-ui";
import { createPortal, flushSync } from "react-dom";
import { useEffect, useLayoutEffect, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from "react";
import type { BlogArtifactName, BlogArtifactStatus, BlogRegenerationTarget, BlogStatus, LibrarySource, LibraryTopic, ProcessingBatch, ReaderHost, ReadingWindow } from "@focus/reader-contracts";
import { matchesStatus, primaryAction, statusFilters, type SourceStatus, type StatusFilter } from "./source-status";
import { LibraryEmpty, type EmptyKind } from "./LibraryEmpty";
import { IngestionRows, type IngestionRowsProps } from "./IngestionRows";
import { useLibraryMotion } from "./use-library-motion";
import { TopicHead } from "./TopicHead";
import { SourceRow } from "./SourceRow";
import { SourceCard } from "./SourceCard";
import { SourceInspector } from "./SourceInspector";
import { SourceMenu } from "./SourceMenu";
import type { SourceViewProps } from "./SourceParts";

export type LibraryPageProps = Pick<IngestionRowsProps, "taskInbox" | "taskBatches" | "statusText" | "itemStatusText" | "continueInbox" | "controlBatch" | "onTasks"> & {
  scoped: readonly LibrarySource[]; statusFilter: StatusFilter; setStatusFilter: (filter: StatusFilter) => void; sourcesFailed: boolean; refresh: () => Promise<void>;
  sources: readonly LibrarySource[]; statusFor: (source: LibrarySource) => SourceStatus; unfiledCount: number; sortingReason: string; reorderTopic: (topicId: string, sourceIds: readonly string[]) => Promise<boolean>;
  dragging: boolean; setDragging: (value: boolean) => void; uploadDisabled: boolean; uploadOpen?: boolean; chooseUpload: (files?: readonly File[]) => void;
  selectedTopic: LibraryTopic | undefined; managementBusy: boolean; host: ReaderHost;
  openManagement: (kind: "create" | "rename" | "delete" | "source", id?: string, title?: string) => void;
  topics: readonly LibraryTopic[]; topic: string; filtered: readonly LibrarySource[]; libraryView: "cards" | "list";
  setLibraryView: (value: "cards" | "list") => void; query: string; setQuery: (value: string) => void; setTopic: (value: string) => void; loading: boolean;
  view: ReadingWindow | null;
  batches: readonly ProcessingBatch[];
  preparationHidden: (id: string) => boolean; blogs: Readonly<Record<string, BlogStatus>>; setBlogViewer: (id: string) => void;
  busy: string; active: boolean; enterReading: (id: string) => Promise<void>; preparationFailed: (id: string) => boolean; retryPreparation: (id: string) => Promise<void>;
  refreshBlog: (id: string) => Promise<void>; moreSource: string | null; setMoreSource: (id: string | null) => void;
  moveSource: (id: string, offset: number) => void; requestReadingReset: (id: string, opener: HTMLElement) => void;
  confirmDelete: (source: LibrarySource) => Promise<void>; preparationNotice: (id: string, showFindings?: boolean) => ReactNode; activateCandidate: (id: string) => Promise<void>;
  blogArtifacts: readonly [BlogArtifactName, string][]; blogStatusText: Record<BlogArtifactStatus, string>; blogRetryLabel: Record<BlogArtifactName, string>;
  generateBlog: (id: string) => Promise<void>; cancelBlog: (id: string) => Promise<void>; regenerateBlog: (id: string, target: BlogRegenerationTarget) => Promise<void>;
};

const batchSize = 32;

export function LibraryPage(page: LibraryPageProps) {
  const { sources, statusFor, unfiledCount, sortingReason, reorderTopic, dragging, setDragging, uploadDisabled, chooseUpload, selectedTopic, managementBusy, host, openManagement, topics, topic, filtered, libraryView, setLibraryView, query, setQuery, setTopic, loading, busy, active, view, preparationHidden, blogs, enterReading, refreshBlog, setMoreSource } = page;
  const [overviewId, setOverviewId] = useState<string | null>(null);
  const overviewDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!overviewId) return;
    const trigger = document.activeElement as HTMLElement | null;
    const scroller = root.current?.querySelector<HTMLElement>(".library-sources");
    const top = scroller?.scrollTop ?? 0;
    overviewDialog.current?.showModal();
    return () => { trigger?.focus({ preventScroll: true }); if (scroller) scroller.scrollTop = top; };
  }, [overviewId]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [docked, setDocked] = useState(true);
  const root = useRef<HTMLElement>(null);
  const [preview, setPreview] = useState<readonly string[] | null>(null);
  const drag = useRef<{ id: string; over?: string; topicId: string; original: readonly string[]; order: readonly string[] } | null>(null);
  const submitting = useRef(false);
  const previewTopic = useRef<string | null>(null);
  const rows = preview && selectedTopic?.topicId === previewTopic.current ? [...filtered].sort((a, b) => preview.indexOf(a.sourceId) - preview.indexOf(b.sourceId)) : filtered;
  useEffect(() => { if (!submitting.current) { drag.current = null; setPreview(null); } }, [topic, query, libraryView, sortingReason, selectedTopic]);
  const context = JSON.stringify([topic, query, page.statusFilter, libraryView]);
  const [batch, setBatch] = useState({ context, limit: batchSize });
  if (batch.context !== context) setBatch({ context, limit: batchSize });
  const visibleRows = rows.slice(0, batch.limit);
  function showMore() {
    setBatch(current => ({ context, limit: current.limit + batchSize }));
  }
  function revealNextBatch() {
    const firstNewRow = rows[visibleRows.length];
    flushSync(showMore);
    document.getElementById(`source-title-${firstNewRow.sourceId}`)?.focus();
  }
  function moveSource(id: string, offset: number) {
    if (offset > 0 && id === visibleRows.at(-1)?.sourceId && rows.length > visibleRows.length) showMore();
    page.moveSource(id, offset);
  }
  function startDrag(event: DragEvent, id: string) {
    event.stopPropagation();
    if (!selectedTopic || sortingReason || submitting.current) { event.preventDefault(); return; }
    event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", id);
    drag.current = { id, topicId: selectedTopic.topicId, original: selectedTopic.sourceIds, order: [...selectedTopic.sourceIds] };
    previewTopic.current = selectedTopic.topicId; setPreview(drag.current.order);
  }
  function previewDrag(event: DragEvent, id: string) {
    const current = drag.current;
    if (!current || sortingReason || submitting.current) return;
    event.preventDefault(); event.stopPropagation(); event.dataTransfer.dropEffect = "move";
    if (current.over === id) return;
    current.over = id;
    if (current.id === id) return;
    const order = [...current.order], from = order.indexOf(current.id), to = order.indexOf(id);
    if (from < 0 || to < 0) return;
    order.splice(from, 1); order.splice(to, 0, current.id); current.order = order; setPreview(order);
  }
  async function dropDrag(event: DragEvent) {
    const current = drag.current;
    if (!current) return;
    event.preventDefault(); event.stopPropagation(); drag.current = null;
    if (sortingReason || current.topicId !== selectedTopic?.topicId || current.order.every((id, i) => id === current.original[i])) { setPreview(null); return; }
    submitting.current = true;
    try { await reorderTopic(current.topicId, current.order); }
    finally { submitting.current = false; setPreview(null); }
  }
  function endDrag() { drag.current = null; if (!submitting.current) setPreview(null); }
  useLibraryMotion(root, visibleRows, sources, loading, context, !!selectedTopic && libraryView === "list");
  const selected = filtered.find(source => source.sourceId === selectedId);
  useEffect(() => {
    if (!root.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(entries => setDocked(entries[0].contentRect.width >= 1040));
    observer.observe(root.current); return () => observer.disconnect();
  }, []);
  function select(id: string, open = true) {
    setSelectedId(id); setMoreSource(null);
    document.getElementById(`source-title-${id}`)?.focus();
    if (open) { setInspectorOpen(true); if (!blogs[id]) void refreshBlog(id); }
  }
  function closeInspector() { setInspectorOpen(false); }
  useLayoutEffect(() => { if (!inspectorOpen && selectedId) document.getElementById(`source-title-${selectedId}`)?.focus(); }, [inspectorOpen, selectedId]);
  useEffect(() => {
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing || event.keyCode === 229 || document.querySelector("dialog[open]")) return;
      if (page.moreSource) { event.preventDefault(); setMoreSource(null); document.getElementById(`source-more-trigger-${page.moreSource}`)?.focus(); }
      else if (inspectorOpen) { event.preventDefault(); setInspectorOpen(false); }
    };
    document.addEventListener("keydown", escape); return () => document.removeEventListener("keydown", escape);
  }, [page.moreSource, inspectorOpen, setMoreSource]);
  function keyboard(event: KeyboardEvent<HTMLElement>) {
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, select, [contenteditable=true], .library-source-more, .library-inspector")) return;
    if (event.altKey && !event.ctrlKey && !event.metaKey && ["ArrowUp", "ArrowDown"].includes(event.key) && target.matches(".library-source-title")) {
      event.preventDefault();
      const id = target.closest<HTMLElement>("[data-source-id]")?.dataset.sourceId;
      if (id && selectedTopic && !sortingReason) { moveSource(id, event.key === "ArrowUp" ? -1 : 1); target.focus(); }
      return;
    }
    if (event.altKey || event.ctrlKey || event.metaKey || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
    const id = target.closest<HTMLElement>("[data-source-id]")?.dataset.sourceId;
    if (!id) return;
    event.preventDefault();
    const index = rows.findIndex(source => source.sourceId === id), next = rows[Math.max(0, Math.min(rows.length - 1, index + (event.key === "ArrowDown" ? 1 : -1)))];
    if (next && index + 1 === visibleRows.length && event.key === "ArrowDown" && visibleRows.length < rows.length) flushSync(showMore);
    if (next) { select(next.sourceId, inspectorOpen); document.getElementById(`source-title-${next.sourceId}`)?.focus(); }
  }
  const uploadItems = new Map(page.batches.flatMap(batch => batch.items)
    .filter(item => item.sourceId && !item.dismissed && item.status !== "deleted")
    .map(item => [item.sourceId, item]));
  for (const batch of page.taskBatches) {
    for (const item of batch.items) if (item.sourceId) uploadItems.set(item.sourceId, item);
  }
  const actionOptions = { busy, active, canOpen: !!host.openSource, direct: !!host.getSourceDocument,
    unifiedPreparation: !view || view.unifiedPreparation };
  function presentation(source: LibrarySource): SourceViewProps {
    const preparation = view?.preparations?.[source.sourceId], action = primaryAction(source, preparation, preparationHidden(source.sourceId), actionOptions);
    return { source, uploadItem: uploadItems.get(source.sourceId), unified: !!host.getSourceDocument, onOverview: host.getArticleOverview && !host.getSourceDocument ? () => setOverviewId(source.sourceId) : undefined, onBlog: () => { if (blogs[source.sourceId]?.artifacts.html.status === "completed") page.setBlogViewer(source.sourceId); else { select(source.sourceId); void refreshBlog(source.sourceId); } }, status: statusFor(source), action, blog: blogs[source.sourceId], topics, selected: selectedId === source.sourceId, expanded: inspectorOpen && selectedId === source.sourceId, candidate: !!(preparation?.candidate && preparation.ready), onSelect: () => select(source.sourceId), onTopic: setTopic, onPrimary: () => { if (!action.disabled) { if (action.kind === "inspect") select(source.sourceId); else void enterReading(source.sourceId); } }, menu: <SourceMenu source={source} page={page} moveSource={moveSource} /> };
  }
  const current = !topic && !query && page.statusFilter === "all" ? sources.find(source => source.sourceId === view?.source.sourceId && statusFor(source).phase === "reading") : undefined;
  const cursor = view?.navigationCurrent ?? view?.current;
  const continuation = current && cursor && cursor.sourceId === current.sourceId && cursor.sectionPath.at(-1)?.trim() && Number.isInteger(cursor.index) && cursor.index > 0 && Number.isInteger(cursor.total) && cursor.total >= cursor.index ? { source: current, cursor, action: primaryAction(current, view?.preparations?.[current.sourceId], preparationHidden(current.sourceId), actionOptions) } : undefined;
  const emptyKind: EmptyKind | null = sources.length === 0 && page.sourcesFailed ? "offline" : sources.length === 0 ? "library" : filtered.length ? null : query ? "search" : page.statusFilter !== "all" ? "filter" : "topic";
  const pendingReplacesEmpty = emptyKind === "library" || emptyKind === "topic";
  const emptyPanel = emptyKind && <LibraryEmpty kind={emptyKind} disabled={emptyKind === "library" && uploadDisabled} onAction={emptyAction} />;
  function emptyAction() { if (emptyKind === "offline") void page.refresh(); else if (emptyKind === "library") chooseUpload(); else if (emptyKind === "search") setQuery(""); else if (emptyKind === "filter") page.setStatusFilter("all"); else setTopic(""); }
  return <main ref={root} className="library-page" data-dragging={dragging} onKeyDown={keyboard} onKeyDownCapture={event => { if (event.key === "Escape" && (event.nativeEvent.isComposing || event.keyCode === 229 || document.querySelector("dialog[open]"))) { event.stopPropagation(); return; } if (event.key === "Escape" && page.moreSource) { event.stopPropagation(); setMoreSource(null); document.getElementById(`source-more-trigger-${page.moreSource}`)?.focus(); } }}
    onDragOver={event => { if (!event.dataTransfer.types?.includes("Files") && !event.dataTransfer.files?.length) return; event.preventDefault(); if (!uploadDisabled) setDragging(true); }}
    onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
    onDrop={event => { if (!event.dataTransfer.types?.includes("Files") && !event.dataTransfer.files?.length) return; event.preventDefault(); setDragging(false); if (!uploadDisabled) chooseUpload(Array.from(event.dataTransfer.files)); }}>
    <div className="library-layout">
      <section className="library-sources" aria-label="材料列表">

        {loading ? <p role="status" className="library-empty">读取中…</p> : <>
          {selectedTopic && <TopicHead topic={selectedTopic} sources={sources} statusFor={statusFor} disabled={managementBusy || !host.manageTopic} reason={sortingReason} onRename={() => openManagement("rename", selectedTopic.topicId, selectedTopic.title)} onDelete={() => openManagement("delete", selectedTopic.topicId, selectedTopic.title)} />}
          {continuation && <section className="library-continue" aria-label="继续阅读"><button className="library-continue-text" aria-label={`查看 ${continuation.source.displayTitle || continuation.source.title} 详情`} onClick={() => select(continuation.source.sourceId)}><small>继续阅读</small><strong>{continuation.source.displayTitle || continuation.source.title}</strong><span>{continuation.cursor.sectionPath.at(-1)} · 第 {continuation.cursor.index} 段 / 共 {continuation.cursor.total} 段</span></button><button className="workspace-primary" disabled={continuation.action.disabled} title={continuation.action.title} onClick={() => void enterReading(continuation.source.sourceId)}>继续阅读</button></section>}
          <div className="library-filters" role="group" aria-label="按状态筛选">{statusFilters.map(([filter, label]) => { const count = page.scoped.filter(source => matchesStatus(statusFor(source), filter, blogs[source.sourceId])).length; return <button key={filter} aria-pressed={page.statusFilter === filter} disabled={count === 0 && page.statusFilter !== filter} onClick={() => page.setStatusFilter(filter)}>{label}<span>{count}</span></button>; })}</div>
          <IngestionRows {...page} fallback={pendingReplacesEmpty && emptyPanel} canContinue={!!host.continueIngestion} canControl={!!host.controlBatch} />
          {emptyKind ? !pendingReplacesEmpty && emptyPanel : <div className="library-source-list" data-view={libraryView} role="list" aria-label="来源">{visibleRows.map(source => libraryView === "list" ? <SourceRow key={source.sourceId} {...presentation(source)} ordinal={selectedTopic ? selectedTopic.sourceIds.indexOf(source.sourceId) + 1 : undefined} sortingReason={sortingReason} onDragStart={event => startDrag(event, source.sourceId)} onDragOver={event => previewDrag(event, source.sourceId)} onDrop={event => void dropDrag(event)} onDragEnd={endDrag} /> : <SourceCard key={source.sourceId} {...presentation(source)} />)}</div>}
          {visibleRows.length < rows.length && <button type="button" onClick={revealNextBatch}>显示更多材料（{visibleRows.length} / {rows.length}）</button>}
        </>}
        {busy && !page.uploadOpen && <p role="status">{busy}中…</p>}
      </section>
      {selected && <SourceInspector source={selected} page={page} presentation={presentation(selected)} open={inspectorOpen} docked={docked} onClose={closeInspector} />}
    </div>
    {overviewId && <dialog ref={overviewDialog} className="article-overview-dialog" aria-label="文章结构预览" onCancel={event => { event.preventDefault(); setOverviewId(null); }}>
      <header><span>文章结构</span><button aria-label="关闭文章结构" onClick={() => setOverviewId(null)}>关闭</button></header>
      <ArticleOverviewPanel key={overviewId} host={host} sourceId={overviewId} title={sources.find(s => s.sourceId === overviewId)?.title ?? "文章结构"} />
    </dialog>}
    {createPortal(<div className="library-drop" data-open={dragging} aria-hidden={!dragging} inert={!dragging} role="status"><div><strong>松开即可上传</strong><span>支持 PDF、SingleFile HTML 和 Markdown{selectedTopic ? ` · 默认加入 #${selectedTopic.title}` : ""}</span></div></div>, document.body)}
  </main>;
}
