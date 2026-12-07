import type { LibrarySource } from "@focus/reader-contracts";
import type { LibraryPageProps } from "./LibraryPage";

export function SourceMenu({ source: s, page, moveSource }: { source: LibrarySource; page: LibraryPageProps; moveSource: LibraryPageProps["moveSource"] }) {
  const { moreSource, setMoreSource, managementBusy, sortingReason, host, openManagement, selectedTopic } = page;
  const close = () => { setMoreSource(null); document.getElementById(`source-more-trigger-${s.sourceId}`)?.focus(); };
  return <div className="library-source-more" data-more-source={s.sourceId} onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()} onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); close(); } }}>
    <button id={`source-more-trigger-${s.sourceId}`} aria-label="更多" title="更多操作" aria-expanded={moreSource === s.sourceId} aria-controls={`source-more-${s.sourceId}`} onClick={() => setMoreSource(moreSource === s.sourceId ? null : s.sourceId)}>⋯</button>
    <div data-open={moreSource === s.sourceId} aria-hidden={moreSource !== s.sourceId} inert={moreSource !== s.sourceId} className="library-more-menu" id={`source-more-${s.sourceId}`} role="group" aria-label="更多操作" onClick={event => { if ((event.target as HTMLElement).closest("button")) close(); }}>
      <button disabled={managementBusy || !host.saveSourceDetails} onClick={() => openManagement("source", s.sourceId, s.title)}>管理来源</button>
      {selectedTopic && <button aria-label={`${s.title} 上移`} title={sortingReason || undefined} disabled={!!sortingReason || selectedTopic.sourceIds.indexOf(s.sourceId) === 0} onClick={() => moveSource(s.sourceId, -1)}>上移</button>}
      {selectedTopic && <button aria-label={`${s.title} 下移`} title={sortingReason || undefined} disabled={!!sortingReason || selectedTopic.sourceIds.indexOf(s.sourceId) === selectedTopic.sourceIds.length - 1} onClick={() => moveSource(s.sourceId, 1)}>下移</button>}
      <button disabled={!!page.busy || page.active || !host.resetSourceReading || s.parseStatus !== "ready" || page.view?.clearBusySources?.includes(s.sourceId)}
        onClick={event => page.requestReadingReset(s.sourceId, document.getElementById(`source-more-trigger-${s.sourceId}`) ?? event.currentTarget)}>重新阅读</button>
      <hr />
      <button className="library-more-danger" disabled={managementBusy || !host.deleteSource || !host.deletionImpact} onClick={() => void page.confirmDelete(s)}>删除…</button>
    </div>
  </div>;
}
