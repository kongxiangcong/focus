import { useChunkExplanations } from "./use-chunk-explanations";
import { useEvidenceNavigation, type EvidenceNavigation } from "./evidence-navigation";
import type { ReadingSession } from "./reading-session";
import { preparationFailed, preparationResumable, preparationText } from "./reading-preparation";
import { MarkdownContent } from "./MarkdownContent";
import { ConversationReader } from "./ConversationReader";
import { answerEvidenceKey, evidenceBySourceBlock, messageEvidence } from "./source-evidence";
import { useLatestNotice } from "./latest-notice";
import { discussionFoldKey, useDiscussionFolds } from "./discussion-fold";
import { AnnotationRail } from "./annotations/AnnotationRail";
import { projectSourceNotes } from "./note-projection";
import { useAnnotations } from "./annotations/useAnnotations";
import { useNoteFeedback } from "./annotations/useNoteFeedback";
import { FoldedChunkNotes } from "./annotations/FoldedChunkNotes";
import { SourceNotesPanel } from "./SourceNotesPanel";
import { clearAnnotationDrafts } from "./annotation-draft-reset";
import { AssetInstanceContext } from "./asset-context";
import { PanelLeft, Pin, Expand, Collapse, ArrowRight, ArrowUp, StopSquare, ChevronDown, Widen, Close } from "./ReaderIcons";
import { createReaderId, cursorReceipt, type ReaderChunk, type ReaderAttachment, type ReaderHost, type ReadingWindow,
  type ReaderHostResult, type ReadingDocument, type ValidatedAnswerEvidence, type SendReaderMessageInput, type ContinueReadingInput, type SourceNote, type ReadingProgressEntry } from "@focus/reader-contracts";
import { type CSSProperties, type ReactNode, useMemo, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { AgentControls } from "./AgentControls";
import { ReadingChunk, ReaderConversation, chunkKey } from "./ReadingChunk";
import { readingFontSizes, readingMeasures, readingLayout, readReadingMeasure, effectiveReadingMeasure, measureWidth, drawerTranslation, type ReadingMeasure } from "./typography";
import "./reader-shell.css";
import "./mist-reader.css";
import "./reader-annotations.css";
import "./reader-figures.css";
import { FigurePanel, FigureViewer, type ViewerRequest } from "./FigurePanel";
import { useReadingScroll } from "./reading-scroll";
import { useReadingCompletion } from "./reading-completion";
import { useReadingLens } from "./reading-lens";
import { ArticleOverviewPanel } from "./ArticleOverviewPanel";
import { ArticleStructure } from "./ArticleStructure";
import { ReaderConfirmation, type ReaderConfirmationInput } from "./ReaderConfirmation";
import { canDismissReaderLayer } from "./reader-keyboard";
import "./article-structure.css";
import { chunkFigures, figureChunk, extractFigures, figureNumber, imageIdentity, mergeFigures, type Figure } from "./figures";

type DraftReference = ReaderChunk & { excerpt?: string };
type Upload = { id: string; file: File; state: "uploading" | "ready" | "failed"; attachment?: ReaderAttachment; error?: string };
type Failure = { message: string; label: string; retry: () => void };
type ReadingMode = "chunks" | "chat" | "blog";
export type { ReadingMode };
export interface FocusReaderProps { readingSession?: ReadingSession; evidenceNavigation?: EvidenceNavigation; approvalManaged?: boolean; renderModeNavigation?: (mode: ReadingMode, select: (next: ReadingMode) => void, disabled: boolean) => ReactNode; renderBlog?: (sourceId: string) => ReactNode; host: ReaderHost; appearance?: "mist" | "conversation"; fontSize?: "small" | "standard" | "large" | "extra"; visible?: boolean; fullscreen?: boolean; onFullscreenChange?: (next: boolean) => void }

// Capture entry eligibility only on mount, never on streaming updates.
function TimelineEvent({ identity, fresh, current, streaming, children }: { identity: string; fresh: boolean; current: boolean; streaming?: boolean; children: ReactNode }) {
  const [enter] = useState(fresh);
  const [entered, setEntered] = useState(false);
  return <div data-streaming={streaming ? "true" : undefined} data-event-id={identity} className="focus-output" data-current-output={current} data-fresh={enter} data-entered={entered} onAnimationEnd={() => setEntered(true)}>{children}</div>;
}

/** Presentation projection; input order defines the current session. */
export function groupReadingDiscussion<C extends { chunkId: string }>(
  entries: readonly ({ kind: "reading"; chunk: C } | { kind: "message"; messageId: string })[],
  keys: readonly string[],
) {
  const groups: { id: string; chunk: C | null; indexes: number[] }[] = [];
  entries.forEach((entry, index) => {
    if (entry.kind === "reading") {
      const group = { id: keys[index], chunk: entry.chunk, indexes: [index] };
      groups.push(group);
    } else {
      if (!groups.length) groups.push({ id: "leading-discussion", chunk: null, indexes: [] });
      groups[groups.length - 1].indexes.push(index);
    }
  });
  return groups;
}

function LegacyFocusReader({ host, appearance = "conversation", fontSize = "standard", visible = true, fullscreen = false, onFullscreenChange, readingSession, evidenceNavigation, approvalManaged }: FocusReaderProps) {
  const mist = appearance === "mist";
  const [confirmation, setConfirmation] = useState<ReaderConfirmationInput | null>(null);
  const [attachNotes, setAttachNotes] = useState(() => {
    try { localStorage.removeItem("focus.attachDiscussion"); return localStorage.getItem("focus.attachNotes") !== "false"; } catch { return true; }
  });
  const [stackedRails, setStackedRails] = useState<Record<string, boolean>>({});
  const setRailStacked = useCallback((group: string, stacked: boolean) => setStackedRails(previous =>
    !!previous[group] === stacked ? previous : { ...previous, [group]: stacked }), []);
  const [preferredMeasure, setPreferredMeasure] = useState<ReadingMeasure>(() => {
    try { return readReadingMeasure(localStorage, readingFontSizes[fontSize]); } catch { return "standard"; }
  });
  const [widthOpen, setWidthOpen] = useState(false);
  const widthControl = useRef<HTMLDivElement>(null);
  const widthPanel = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!widthOpen || !widthPanel.current || !widthControl.current) return;
    const panel = widthPanel.current;
    const position = () => {
      const box = widthControl.current!.getBoundingClientRect();
      panel.style.setProperty("--measure-bottom", `${window.innerHeight - box.top}px`);
      panel.style.setProperty("--measure-right", `${window.innerWidth - box.right}px`);
    };
    position();
    if (panel.showPopover) panel.showPopover(); else panel.removeAttribute("popover");
    window.addEventListener("resize", position); window.addEventListener("scroll", position, true);
    return () => { window.removeEventListener("resize", position); window.removeEventListener("scroll", position, true); };
  }, [widthOpen]);
  useEffect(() => {
    if (!widthOpen) return;
    const close = (event: PointerEvent) => { if (!widthControl.current?.contains(event.target as Node)) setWidthOpen(false); };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [widthOpen]);
  const [readerShift, setReaderShift] = useState(0);
  const [availableWidth, setAvailableWidth] = useState(0);
  const [readingWidth, setReadingWidth] = useState(0);
  const [readingHeight, setReadingHeight] = useState(0);
  const measure = effectiveReadingMeasure(preferredMeasure, readingFontSizes[fontSize], availableWidth);
  const columnWidth = measureWidth(measure, readingFontSizes[fontSize]);
  const measureFits = (id: ReadingMeasure) => !availableWidth || measureWidth(id, readingFontSizes[fontSize]) + readingLayout.padding <= availableWidth;
  function selectMeasure(id: ReadingMeasure) {
    if (!measureFits(id) || preferredMeasure === id) return;
    preserveReading(() => setPreferredMeasure(id));
    try { localStorage.setItem("focus.readingMeasure", id); } catch { /* In-memory preference. */ }
  }
  const [collapsed, setCollapsed] = useState(false);
  const [structureOpen, setStructureOpen] = useState(false);
  const [viewportChunk, setViewportChunk] = useState<ReaderChunk | null>(null);
  const [view, setView] = useState<ReadingWindow | null>(null);
  const explanations = useChunkExplanations(host, view?.source.sourceId ?? "", view?.readingVersion);
  const listener = readingSession?.explanationListener;
  useLayoutEffect(() => {
    if (!listener) return;
    listener.current = explanations.receive;
    return () => { listener.current = null; };
  }, [listener, explanations.receive]);
  const paintedTimingRuns = useRef(new Set<string>());
  const [draft, setDraft] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [reference, setReference] = useState<DraftReference | null | undefined>(undefined);
  const [sideMode, setSideMode] = useState<"figures" | "notes" | "progress" | "discussion" | null>(null);
  const materialsOpen = sideMode === "notes" || sideMode === "progress" || sideMode === "discussion";
  const lastSideMode = useRef(sideMode);
  useLayoutEffect(() => { if (sideMode) lastSideMode.current = sideMode; }, [sideMode]);
  const renderedSideMode = sideMode ?? lastSideMode.current;
  const materialTab = sideMode === "figures" ? null : sideMode;
  const [viewer, setViewer] = useState<ViewerRequest | null>(null);
  const [selectedFigure, setSelectedFigure] = useState<string | null>(null);
  const [figureSelectionVersion, setFigureSelectionVersion] = useState(0);
  const [figureLanguages, setFigureLanguages] = useState<Record<string, boolean>>({});
  const [textShare, setTextShare] = useState(() => {
    try { return Math.max(35, Math.min(75, Number(localStorage.getItem("focus.readerTextShare")) || 60)); } catch { return 60; }
  });
  const layout = useRef<HTMLDivElement>(null);
  const drafts = useRef<Record<string, { text: string; reference: DraftReference | null | undefined; noteId: string | null; note: string; noteRevision: number | null; progressId: string | null; progress: string; progressRevision: number | null }>>({});
  const mutationIds = useRef(new Map<string, string>());
  function mutationId(key: string) { if (!mutationIds.current.has(key)) mutationIds.current.set(key, createReaderId()); return mutationIds.current.get(key)!; }
  const draftOwner = useRef("");
  const [recoverDraft, setRecoverDraft] = useState(false);
  const [reviewChunk, setReviewChunk] = useState<ReaderChunk | null>(null);
  const [discussionFocus, setDiscussionFocus] = useState<string | null>(null);
  const [operation, setOperation] = useState("");
  const [failure, setFailure] = useState<Failure | null>(null);
  const [connection, setConnection] = useState("");
  const [panel, setPanel] = useState<"materials" | "contents" | "settings" | null>(null);
  const lastPanel = useRef(panel);
  useLayoutEffect(() => { if (panel) lastPanel.current = panel; }, [panel]);
  const renderedPanel = panel ?? lastPanel.current;
  const [largeText, setLargeText] = useState(false);
  const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState("");
  const [editBaseRevision, setEditBaseRevision] = useState<number | null>(null);
  const [noteError, setNoteError] = useState("");
  const [noteConflict, setNoteConflict] = useState<SourceNote | null>(null);
  const sentenceNoteController = useRef<{ openEditor: (note: SourceNote) => void; openNote: (note: SourceNote) => void;
    lostSentenceNoteIds?: ReadonlySet<string> } | null>(null);
  const [editingProgressId, setEditingProgressId] = useState<string | null>(null);
  const [progressDraft, setProgressDraft] = useState("");
  const [progressBaseRevision, setProgressBaseRevision] = useState<number | null>(null);
  const [progressConflict, setProgressConflict] = useState<ReadingProgressEntry | null>(null);
  const [progressError, setProgressError] = useState("");
  const stream = useRef<HTMLElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const follow = useRef(true);
  const revision = useRef(-1);
  const session = useRef<string | undefined>(undefined);
  const displayedSource = useRef<string | undefined>(undefined);
  const epoch = useRef(0);
  const locked = useRef(false);
  const alive = useRef(true);
  const draftRef = useRef(draft); draftRef.current = draft;

  function clearSessionUI() {
    epoch.current += 1;
    setDraft(""); setUploads([]); setViewer(null); setReference(undefined); setReviewChunk(null); setFailure(null); setPanel(null);
    setDiscussionFocus(null);
    setEditingNoteId(null); setEditDraft(""); setEditBaseRevision(null); setNoteError(""); setNoteConflict(null);
    setEditingProgressId(null); setProgressDraft(""); setProgressBaseRevision(null); setProgressConflict(null); setProgressError(""); follow.current = true;
  }
  const draftState = useRef({ reference, editingNoteId, editDraft, editBaseRevision, editingProgressId, progressDraft, progressBaseRevision });
  const acceptedNoteIds = useRef<{ source: string; ids: Set<string> } | null>(null);
  draftState.current = { reference, editingNoteId, editDraft, editBaseRevision, editingProgressId, progressDraft, progressBaseRevision };
  function accept(value: ReadingWindow, publish = true, allowSourceChange = false) {
    if (readingSession && publish && !readingSession.accept(value, readingSession.generation, allowSourceChange)) return;
    if (!alive.current || (value.revision !== undefined && value.revision < revision.current)) return;
    const priorNotes = acceptedNoteIds.current;
    if (priorNotes?.source === value.source.sourceId &&
      value.sourceNotes?.some(note => note.sourceId === value.source.sourceId && note.origin === "dialogue" && !note.deleted && !priorNotes.ids.has(note.noteId))) scrolling.controller.current?.hold();
    acceptedNoteIds.current = { source: value.source.sourceId, ids: new Set(value.sourceNotes?.map(note => note.noteId) ?? []) };
    const owner = `${value.source.sourceId}:${value.discussionId ?? value.sessionId}`;
    if (draftOwner.current && owner !== draftOwner.current) {
      drafts.current[draftOwner.current] = { text: draftRef.current, reference: draftState.current.reference, noteId: draftState.current.editingNoteId,
        note: draftState.current.editDraft, noteRevision: draftState.current.editBaseRevision, progressId: draftState.current.editingProgressId,
        progress: draftState.current.progressDraft, progressRevision: draftState.current.progressBaseRevision };
      try { sessionStorage.setItem("focus.drafts", JSON.stringify(drafts.current)); } catch { /* In-memory recovery remains available. */ }
      clearSessionUI();
      const prior = drafts.current[owner];
      if (prior) { setDraft(prior.text); setReference(prior.reference); setEditingNoteId(prior.noteId); setEditDraft(prior.note); setEditBaseRevision(prior.noteRevision); setEditingProgressId(prior.progressId); setProgressDraft(prior.progress); setProgressBaseRevision(prior.progressRevision); }
      setRecoverDraft(Object.values(drafts.current).some(d => !!d.text || !!d.note || !!d.progress));
    }
    draftOwner.current = owner;
    session.current = value.sessionId;
    displayedSource.current = value.source.sourceId;
    revision.current = value.revision ?? revision.current;
    if (value.reviewChunk) setReviewChunk(value.reviewChunk.chunkId === value.navigationCurrent?.chunkId ? null : value.reviewChunk);
    else if (value.readingOperation?.operation === "continue" || value.readingOperation?.operation === "open") setReviewChunk(null);
    setView(value);
    setConnection("");
  }
  // Browser-only first-response paint evidence. Client/server clocks may differ.
  useEffect(() => {
    const run = view?.agent?.run;
    const first = run?.phaseTiming?.firstOutput;
    if (!run || first === undefined || paintedTimingRuns.current.has(run.runId)) return;
    const frame = requestAnimationFrame(() => {
      paintedTimingRuns.current.add(run.runId);
      window.dispatchEvent(new CustomEvent('focus-discussion-timing', { detail: {
        runId: run.runId, serverFirstOutputAt: first,
        clientFirstPaintAt: Date.now(), clockSkewNotCalibrated: true,
      } }));
    });
    return () => cancelAnimationFrame(frame);
  }, [view?.agent?.run?.runId, view?.agent?.run?.phaseTiming?.firstOutput]);

  async function reconnect() {
    const result = await host.getReadingWindow();
    if (!alive.current || (readingSession && !readingSession.isCurrent(readingSession.generation))) return;
    if (result.ok) accept(result.value);
    else setConnection(result.error.message);
  }
  const managed = !!readingSession;
  useLayoutEffect(() => {
    if (!readingSession) return;
    if (readingSession.view) accept(readingSession.view, false);
    else setView(null);
  }, [readingSession?.view]);
  useEffect(() => {
    alive.current = true; epoch.current += 1; revision.current = -1; session.current = undefined; displayedSource.current = undefined;
    if (managed) return () => { alive.current = false; epoch.current += 1; };
    setView(null); clearSessionUI();
    const controller = new AbortController();
    void host.getReadingWindow(controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (result.ok) accept(result.value); else setConnection(result.error.message);
    });
    const unsubscribe = host.subscribe?.(result => {
      if (result.ok) accept(result.value); else setConnection(result.error.message);
    }, explanations.receive);
    return () => { alive.current = false; epoch.current += 1; controller.abort(); unsubscribe?.(); };
  }, [host, managed]);

  useEffect(() => {
    try { drafts.current = JSON.parse(sessionStorage.getItem("focus.drafts") ?? "{}"); } catch { /* malformed draft storage is ignored */ }
    setRecoverDraft(Object.values(drafts.current).some(d => !!d.text || !!d.note || !!d.progress));
  }, []);
  useEffect(() => {
    if (!draftOwner.current) return;
    drafts.current[draftOwner.current] = { text: draft, reference, noteId: editingNoteId, note: editDraft,
      noteRevision: editBaseRevision, progressId: editingProgressId, progress: progressDraft, progressRevision: progressBaseRevision };
    try { sessionStorage.setItem("focus.drafts", JSON.stringify(drafts.current)); } catch { /* memory fallback */ }
  }, [draft, reference, editingNoteId, editDraft, editingProgressId, progressDraft]);
  useEffect(() => {
    if (panel) dialog.current?.showModal(); else dialog.current?.close();
  }, [panel]);

  const resetVersions = useRef<Record<string, number>>((() => {
    try { return JSON.parse(sessionStorage.getItem("focus.draftResetVersions") ?? "{}"); } catch { return {}; }
  })());
  const noteClearVersions = useRef<Record<string, number>>((() => {
    try { return JSON.parse(sessionStorage.getItem("focus.noteClearVersions") ?? "{}"); } catch { return {}; }
  })());
  useEffect(() => {
    if (!view?.source.sourceId) return;
    const source = view.source.sourceId;
    const previous = resetVersions.current[source];
    const previousClear = noteClearVersions.current[source];
    const resetChanged = view.resetVersion !== undefined && previous !== undefined && previous !== view.resetVersion;
    const notesCleared = view.noteClearVersion !== undefined && previousClear !== undefined && previousClear !== view.noteClearVersion;
    if (view.resetVersion !== undefined) resetVersions.current[source] = view.resetVersion;
    if (view.noteClearVersion !== undefined) noteClearVersions.current[source] = view.noteClearVersion;
    try { sessionStorage.setItem("focus.draftResetVersions", JSON.stringify(resetVersions.current)); } catch { /* memory fallback */ }
    try { sessionStorage.setItem("focus.noteClearVersions", JSON.stringify(noteClearVersions.current)); } catch { /* memory fallback */ }
    if (resetChanged || notesCleared) {
      for (const key of Object.keys(drafts.current)) if (key.startsWith(`${source}:`)) delete drafts.current[key];
      clearAnnotationDrafts(source);
      clearSessionUI();
      try { sessionStorage.setItem("focus.drafts", JSON.stringify(drafts.current)); } catch { /* memory fallback */ }
    }
  }, [view?.source.sourceId, view?.resetVersion, view?.noteClearVersion]);
  const current = view?.current ?? null;
  const frontier = view?.navigationCurrent ?? current;
  useEffect(() => { setReviewChunk(null); }, [view?.source.sourceId, view?.readingRevision]);
  const agent = !view?.agent?.run?.sourceId || view.agent.run.sourceId === view.source.sourceId ? view?.agent : undefined;
  const active = !!agent?.run && ["running", "approval", "stopping"].includes(agent.run.status);
  const sharedApproval = approvalManaged && agent?.run?.status === "approval" && agent.run.approvals.some(approval => approval.status !== "expired");
  const uploading = uploads.some(u => u.state === "uploading");
  const blocked = active || !!operation;
  const chunks = useMemo(() => view ? [...view.history, ...(current ? [current] : view.readingStarted && frontier ? [frontier] : [])] : [], [view?.history, current, view?.readingStarted, frontier]);
  const displayed = reviewChunk ?? current;
  const showStructure = !!view?.structure?.length && (!!view.structureIntro || structureOpen);
  const bodyScroll = useRef(0);
  useLayoutEffect(() => {
    if (!stream.current) return;
    if (showStructure) { bodyScroll.current = stream.current.scrollTop; stream.current.scrollTop = 0; }
    else stream.current.scrollTop = bodyScroll.current;
  }, [showStructure]);
  useEffect(() => { setStructureOpen(false); }, [view?.source.sourceId, frontier?.planId, view?.resetVersion]);
  useEffect(() => { setViewportChunk(null); }, [view?.source.sourceId, view?.readingRevision, reviewChunk, view?.sessionId]);
  const sourceId = view?.source.sourceId ?? "";
  const sourceBundleVersion = view?.sourceBundleVersion;
  const sourceGeneration = view?.sourceGeneration ?? view?.resetVersion;
  const discussionId = view?.discussionId;
  const resettingDiscussion = evidenceNavigation?.isResettingDiscussion(sourceId, discussionId);
  const [evidenceDocument, setEvidenceDocument] = useState<ReadingDocument | null>(null);
  const discussionEvidence = useMemo(() => (resettingDiscussion ? [] : view?.conversation ?? []).flatMap(message =>
    message.role === "assistant" && !message.sourceDeleted ? messageEvidence(message, { sourceId }, discussionId) : [],
  ), [view?.conversation, sourceId, discussionId, resettingDiscussion]);
  const needsBlocks = visible && !!evidenceNavigation && discussionEvidence.length > 0;
  useEffect(() => {
    if (!needsBlocks || !sourceId || !host.getSourceDocument) return;
    let live = true;
    void host.getSourceDocument(sourceId).then(result => {
      if (live && result.ok && (!readingSession || readingSession.isCurrent(readingSession.generation, sourceId))) setEvidenceDocument(result.value);
    }).catch(() => {});
    return () => { live = false; };
  }, [needsBlocks, host, sourceId, sourceBundleVersion, sourceGeneration, view?.workspace?.instanceId, readingSession?.generation]);
  const currentEvidenceDocument = evidenceDocument?.sourceId === sourceId &&
    (!sourceBundleVersion || evidenceDocument.bundleVersion === sourceBundleVersion) &&
    (evidenceDocument.generation === undefined || evidenceDocument.generation === sourceGeneration) ? evidenceDocument : null;
  const byBlock = useMemo(() => currentEvidenceDocument && evidenceBySourceBlock(currentEvidenceDocument, discussionEvidence),
    [currentEvidenceDocument, discussionEvidence]);
  const chunkEvidence = (chunk: ReaderChunk) => {
    if (!byBlock || chunk.sourceId !== sourceId || (chunk.bundleVersion && chunk.bundleVersion !== currentEvidenceDocument?.bundleVersion)) return [];
    const matches = new Map<string, ValidatedAnswerEvidence>();
    for (const blockId of chunk.blockIds ?? []) {
      for (const item of byBlock.get(blockId) ?? []) {
        const key = answerEvidenceKey(item);
        if (!matches.has(key)) matches.set(key, item);
      }
    }
    return [...matches.values()];
  };
  const openEvidenceAnswer = (item: ValidatedAnswerEvidence) => {
    if (!evidenceNavigation || resettingDiscussion || !discussionId || item.discussionId !== discussionId ||
        (readingSession && !readingSession.isCurrent(readingSession.generation, sourceId))) return;
    evidenceNavigation.start({ destination: "answer", sourceId, discussionId, bundleVersion: sourceBundleVersion,
      sourceGeneration, selectionGeneration: readingSession?.generation, messageId: item.messageId, evidenceId: item.evidenceId });
  };
  const { allFigures, sourceFigures } = useMemo(() => {
    const protectedImages = new Set(chunks.flatMap(c => [...extractFigures(c.sourceMarkdown, c.sourceId).protectedIds]));
    const allFigures = mergeFigures(sourceId, (view?.figures ?? []).filter(f => !protectedImages.has(imageIdentity(f.src, sourceId))),
      ...chunks.filter(c => c.sourceId === sourceId).map(c => chunkFigures(c, figureLanguages[chunkKey(c)] ?? false)));
    // Current-language captions override the original catalogue for loaded Chunks.
    const localized = new Map(chunks.filter(c => c.sourceId === sourceId).flatMap(c => chunkFigures(c, figureLanguages[chunkKey(c)] ?? false)).map(f => [f.id, f]));
    const sourceFigures = allFigures.map(f => {
      const local = localized.get(f.id);
      return local && (local.bodyCaption || figureNumber.test(local.caption) || !f.caption) ? { ...f, caption: local.caption, label: local.label } : f;
    }).sort((a, b) => {
      const aNumber = a.label.match(figureNumber)?.[1];
      const bNumber = b.label.match(figureNumber)?.[1];
      if (!aNumber || !bNumber) return aNumber ? -1 : bNumber ? 1 : 0;
      return aNumber.localeCompare(bNumber, undefined, { numeric: true });
    });
    return { allFigures, sourceFigures };
  }, [chunks, sourceId, view?.figures, figureLanguages]);
  const ordered = view?.timeline ?? [
    ...(view?.status === "completed" && !view.sessionFresh ? view.history.map(chunk => ({ kind: "reading" as const, chunk })) : displayed ? [{ kind: "reading" as const, chunk: displayed }] : []),
    ...(view?.conversation ?? []).map(message => ({ kind: "message" as const, messageId: message.messageId })),
  ];
  const entries = [...ordered, ...(view?.timeline ? (view.conversation ?? []).filter(m => !ordered.some(e => e.kind === "message" && e.messageId === m.messageId)).map(m => ({ kind: "message" as const, messageId: m.messageId })) : [])];
  const eventKeys = entries.map((e, index) => e.kind === "reading" ? ("eventId" in e && typeof e.eventId === "string" ? e.eventId : undefined) ?? `${chunkKey(e.chunk)}:${index}` : e.messageId);
  const eventScope = JSON.stringify([view?.workspace?.workspaceId ?? "default", sourceId, view?.sessionId, view?.discussionId]);
  const notesOpen = mist && attachNotes && !showStructure;
  const notesLayout = !notesOpen ? "off" : readingWidth >= columnWidth + readingLayout.padding + readingLayout.noteGap + readingLayout.noteWidth ? "side" : "split";
  const paragraphGroups = useMemo(() => groupReadingDiscussion(entries, eventKeys), [view?.timeline, view?.history, displayed, view?.conversation.length, view?.sessionId]);
  const discussionFolds = useDiscussionFolds();
  const foldKey = (id: string) => discussionFoldKey(view?.workspace?.workspaceId ?? "default", sourceId,
    view?.sessionId ?? "", view?.discussionId ?? "", id);
  const annotations = useAnnotations({ host, view, accept: value => preserveReading(() => accept(value)), stream,
    groups: paragraphGroups, onReference: referenceChunk, attached: notesOpen, notesLayout });
  sentenceNoteController.current = annotations;
  const projectedNotes = useMemo(() => projectSourceNotes(view?.sourceNotes ?? [], paragraphGroups), [view?.sourceNotes, paragraphGroups]);
  const readingGroups = paragraphGroups.filter(group => group.chunk !== null);
  const lens = useReadingLens(eventScope, readingGroups.map(group => group.id), mist && visible && !showStructure);
  const lensIndex = Math.max(0, readingGroups.findIndex(group => group.id === lens.activeId));
  const lensChunk = readingGroups.find(group => group.id === lens.activeId)?.chunk;
  const lensReview = !!(lensChunk && frontier && lensChunk.planId === frontier.planId && lensChunk.index < frontier.index);
  const latestReading = [...(view?.timeline ?? [])].reverse().find(e => e.kind === "reading");
  const locatedChunk = (mist ? lensChunk : null) ?? viewportChunk ?? reviewChunk ?? (latestReading?.kind === "reading" ? latestReading.chunk : displayed ?? frontier);

  const structurePlanId = frontier?.planId ?? view?.history.at(-1)?.planId;
  const structureChunkId = locatedChunk?.planId === structurePlanId ? locatedChunk?.chunkId : undefined;
  const structureNode = view?.structure?.find(n => n.id === view.outline?.find(c => c.chunkId === structureChunkId)?.nodeId);
  const structureParent = view?.structure?.find(n => n.id === structureNode?.parentId);
  const structureTitle = structureNode ? [structureParent?.title, structureNode.title].filter(Boolean).join(" › ") : locatedChunk?.sectionPath.slice(-2).join(" › ");
  const committedEvents = useRef<{ scope: string; ids: Set<string> } | null>(null);
  useLayoutEffect(() => {
    if (view) committedEvents.current = { scope: eventScope, ids: new Set(eventKeys) };
  });
  useEffect(() => { setFigureLanguages({}); setSelectedFigure(null); setSideMode(null); }, [sourceId]);
  useLayoutEffect(() => {
    const root = layout.current, column = lens.document.current;
    if (!root || !column) return;
    const measure = () => {
      const width = column.offsetWidth, area = root.clientWidth;
      const drawer = root.querySelector<HTMLElement>(".reader-left-drawer");
      const gap = parseFloat(getComputedStyle(root).getPropertyValue("--reader-gap-sm")) || 0;
      const shift = sideMode && mist && drawer ? drawerTranslation(area, width, drawer.offsetLeft + drawer.offsetWidth, gap) : 0;
      setReaderShift(shift);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(root); observer?.observe(column);
    return () => observer?.disconnect();
  }, [sideMode, mist, columnWidth, notesLayout]);
  function preserveReading(change: () => void) {
    scrolling.controller.current?.hold();
    change();
  }
  function showFigure(figure: Figure) {
    if (figure.sourceId !== sourceId) return;
    preserveReading(() => {
      setSelectedFigure(figure.id); setFigureSelectionVersion(old => old + 1); setSideMode("figures");
    });
  }
  function resizeColumns(share: number) {
    const available = (layout.current?.clientWidth ?? 1100) - (stream.current?.offsetLeft ?? 0) - 8;
    const bounded = Math.max(35, 340 / available * 100, Math.min(75, 100 - 280 / available * 100, share));
    preserveReading(() => setTextShare(bounded));
    try { localStorage.setItem("focus.readerTextShare", String(bounded)); } catch { /* UI still resizes */ }
  }
  const visibleChunks = entries.flatMap(e => e.kind === "reading" ? [e.chunk] : []);
  function locateVisibleChunk() {
    if (mist || showStructure || !stream.current) return;
    const bounds = stream.current.getBoundingClientRect();
    const cards = Array.from(stream.current.querySelectorAll<HTMLElement>("[data-chunk-key]"))
      .map(el => ({ el, box: el.getBoundingClientRect() }))
      .filter(({ box }) => box.height > 0 && box.bottom > bounds.top + 50 && box.top < bounds.bottom)
      .sort((a, b) => Math.abs(a.box.top - bounds.top - 60) - Math.abs(b.box.top - bounds.top - 60));
    const key = cards[0]?.el.dataset.chunkKey;
    const chunk = visibleChunks.find(c => chunkKey(c) === key);
    if (chunk) setViewportChunk(old => old && chunkKey(old) === key ? old : chunk);
  }
  const focusedIndex = view?.timeline ? entries.length - 1 : displayed && !active && discussionFocus !== chunkKey(displayed) ? 0 : entries.length - 1;
  const displayEmpty = entries.length === 0;
  const contentVersion = `${view?.sessionId}:${displayed?.chunkId}:${entries.length}:${view?.conversation.map(m => m.content).join('\n')}:${displayed?.translation?.length}`;
  const positioned = useRef<string | undefined>(undefined);
  const reviewLanding = useRef(false);
  const pendingQuestion = useRef<string | null | undefined>(undefined);
  const scrolling = useReadingScroll(stream, follow, eventScope, active, visible && !showStructure);
  const finishGroup = visible && !showStructure && !reviewChunk && view?.status === "reading" && view.readingStarted &&
    current && frontier && frontier.index === frontier.total && chunkKey(current) === chunkKey(frontier) && host.finishReading
    ? [...readingGroups].reverse().find(group => group.chunk && chunkKey(group.chunk) === chunkKey(frontier))
    : undefined;
  const finishScope = finishGroup && JSON.stringify([eventScope, finishGroup.id, view?.readingRevision, sourceGeneration]);
  const finishPaused = blocked || !!panel || !!viewer || !!confirmation;
  const completion = useReadingCompletion(stream, scrolling.controller, finishScope, fullscreen, finishPaused, finish);
  const noteFeedback = useNoteFeedback({ view, groups: paragraphGroups, projected: projectedNotes, stream,
    onToast: annotations.showToast, onJump: element => scrolling.controller.current?.jump(element) });
  useLayoutEffect(() => {
    const pane = stream.current;
    if (!pane || !mist) return;
    let previousWidth = 0;
    const measure = () => {
      setReadingHeight(pane.clientHeight);
      setAvailableWidth((layout.current?.clientWidth ?? pane.offsetWidth) - (pane.offsetWidth - pane.clientWidth));
      if (pane.clientWidth === previousWidth) return;
      scrolling.controller.current?.hold();
      previousWidth = pane.clientWidth; setReadingWidth(previousWidth);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(pane);
    if (layout.current) observer?.observe(layout.current);
    return () => observer?.disconnect();
  }, [mist]);
  useLayoutEffect(() => {
    scrolling.controller.current?.sizeSpacer();
    scrolling.controller.current?.restore();
  }, [notesLayout]);
  useLayoutEffect(() => {
    const control = scrolling.controller.current;
    const target = stream.current?.querySelector<HTMLElement>('[data-current-output="true"]');
    if (!control || !target) return;
    const question = Array.from(stream.current?.querySelectorAll<HTMLElement>('[data-role="user"]') ?? []).at(-1);
    if (pendingQuestion.current !== undefined && question && question.dataset.messageId !== pendingQuestion.current) {
      pendingQuestion.current = undefined; control.reveal(question);
    }
    if (!follow.current && !reviewLanding.current) { control.contentChanged(); return; }
    const identity = target.dataset.eventId;
    if (positioned.current !== identity) {
      positioned.current = identity;
      if (target.querySelector('.focus-reading')) {
        const group = target.closest<HTMLElement>('[data-reading-group]') ?? target;
        if (reviewLanding.current) { control.jump(group); reviewLanding.current = false; }
        else control.land(group);
      }
      else {
        const question = target.querySelector<HTMLElement>('[data-role="user"]');
        if (question) control.reveal(question);
      }
    }
  }, [contentVersion, focusedIndex, visible, showStructure]);
  function pauseFollow() { scrolling.controller.current?.userIntent(true); }
  async function perform(label: string, task: () => Promise<ReaderHostResult<ReadingWindow>>, success?: () => void, selectedSourceId?: string) {
    if (locked.current) return;
    locked.current = true; setOperation(label); setFailure(null);
    const started = epoch.current;
    const current = () => alive.current && started === epoch.current && (!readingSession || readingSession.isCurrent(readingSession.generation));
    try {
      const result = await task();
      if (!current()) return;
      if (result.ok) { accept(result.value, true, !!selectedSourceId && result.value.source.sourceId === selectedSourceId); success?.(); }
      else if (result.error.code === "cursor-changed") setFailure({ message: result.error.message, label: "更新阅读位置", retry: () => { setFailure(null); void reconnect(); } });
      else setFailure({ message: result.error.message, label: `重试${label}`, retry: () => void perform(label, task, success, selectedSourceId) });
    } catch (error) {
      if (current()) setFailure({ message: String(error), label: `重试${label}`, retry: () => void perform(label, task, success, selectedSourceId) });
    } finally { locked.current = false; if (alive.current) setOperation(""); }
  }
  function send(content = draft, clear = true, includeAttachments = true, explicitReference?: ReaderChunk | null) {
    if (!view || blocked || uploading || !content.trim()) return;
    const receivingGroup = paragraphGroups.at(-1);
    if (receivingGroup) discussionFolds.setCollapsed(foldKey(receivingGroup.id), false);
    pendingQuestion.current = view.conversation.filter(m => m.role === "user").at(-1)?.messageId ?? null;
    setDiscussionFocus(displayed ? chunkKey(displayed) : null);
    follow.current = true;
    // undefined uses the reading context; null is an explicitly removed reference.
    const selected = explicitReference !== undefined ? explicitReference : (reference === null ? null : reference ?? reviewChunk ?? displayed);
    const attachmentIds = (includeAttachments ? uploads : []).flatMap(u => u.attachment ? [u.attachment.attachmentId] : []);
    const sentUploads = (includeAttachments ? uploads : []).filter(u => u.state === "ready").map(u => u.id);
    const input: SendReaderMessageInput = {
      sessionId: view.sessionId, discussionId: view.discussionId,
      ...(view.readingVersion == null ? {} : { readingVersion: view.readingVersion }),
      receipt: selected ? { sourceId: selected.sourceId, planId: selected.planId, chunkId: selected.chunkId } : selected === null ? null : visibleChunks.some(c => current && chunkKey(c) === chunkKey(current)) ? cursorReceipt(view) : null,
      content: clear && reference?.excerpt ? `> ${reference.excerpt.replace(/\n/g, "\n> ")}\n\n${content.trim()}` : content.trim(), attachmentIds,
      sourceId: selected?.sourceId ?? (view.source.sourceId || undefined),
    };
    void perform("发送", () => {
      input.requestId ??= createReaderId();
      return host.sendMessage(input);
    }, () => {
      if (clear && draftRef.current === content) setDraft("");
      setUploads(old => old.filter(u => !sentUploads.includes(u.id)));
      if (clear) setReference(undefined); setPanel(null);
    });
  }
  function next() {
    if (!view || !frontier || blocked) return;
    reviewLanding.current = false;
    const selected = reviewChunk ?? frontier;
    if (selected.index === selected.total) return;
    const input: ContinueReadingInput = { receipt: { sourceId: selected.sourceId, planId: selected.planId,
      chunkId: selected.chunkId, readingRevision: view.readingRevision }, sessionId: view.sessionId, requestId: createReaderId() };
    follow.current = true;
    void perform("下一段", () => host.continueReading(input), () => { setDiscussionFocus(null); });
  }
  function freshContinue() {
    if (!view || !frontier || blocked) return;
    reviewLanding.current = false;
    const input = { receipt: cursorReceipt(view)!, sessionId: view.sessionId, requestId: createReaderId(), beginBody: !!view.structureIntro };
    follow.current = true;
    void perform("下一段", () => host.continueReading(input));
  }
  function reset() {
    if (!host.newSession || !view?.sessionId || blocked) return;
    const id = view.sessionId;
    void perform("新建会话", () => host.newSession!(id), () => {
      clearSessionUI();
      if (stream.current) stream.current.scrollTop = 0;
      composer.current?.focus({ preventScroll: true });
    });
  }
  function resume() {
    if (!host.resumeReading || !view?.sessionId) return;
    void perform("恢复阅读", () => host.resumeReading!(view.sessionId!), () => { follow.current = true; });
  }
  async function upload(file: File, id: string = createReaderId()) {
    if (!host.upload) return;
    const started = epoch.current;
    setUploads(old => [...old.filter(u => u.id !== id), { id, file, state: "uploading" }]);
    try {
      const result = await host.upload(file);
      if (!alive.current || started !== epoch.current) return;
      setUploads(old => old.map(u => u.id !== id ? u : result.ok ? { ...u, state: "ready", attachment: result.value } : { ...u, state: "failed", error: result.error.message }));
    } catch (error) {
      if (alive.current && started === epoch.current) setUploads(old => old.map(u => u.id !== id ? u : { ...u, state: "failed", error: String(error) }));
    }
  }
  function finish() {
    if (!view || !finishScope || finishPaused || !host.finishReading ||
      (readingSession && !readingSession.isCurrent(readingSession.generation, sourceId))) return;
    const receipt = cursorReceipt(view);
    if (!receipt || receipt.readingRevision === undefined) return;
    const requestId = mutationId(JSON.stringify(["finish", eventScope, sourceGeneration, receipt]));
    const input = { receipt, sessionId: view.sessionId, requestId };
    void perform("完成本篇", () => host.finishReading!(input), () => setReference(undefined));
  }
  async function changeNote(note: SourceNote, action: "edit" | "delete" | "undo", expectedRevision = note.revision) {
    if (!host.changeSourceNote || !view) return;
    const content = action === "edit" ? editDraft : undefined;
    const key = JSON.stringify([note.sourceId, note.noteId, action, expectedRevision, content]);
    const result = await host.changeSourceNote(note.sourceId, note.noteId, action, expectedRevision, mutationId(key), content,
      ...(view.readingVersion == null ? [] : [view.readingVersion] as const));
    if (!result.ok) { setNoteError(result.error.message); return; }
    accept(result.value);
    mutationIds.current.delete(key);
    const outcome = result.value.noteOperation;
    if (outcome?.status === "conflict") {
      setNoteConflict(outcome.current ?? null);
      setNoteError("笔记已由另一处修改；你的输入仍在，可查看新版后重新提交。");
    } else {
      setEditingNoteId(null); setEditDraft(""); setEditBaseRevision(null); setNoteConflict(null); setNoteError("");
    }
  }
  async function changeProgress(entry: ReadingProgressEntry, action: "edit" | "delete", expectedRevision = entry.revision) {
    if (!host.changeReadingProgress) return;
    const key = JSON.stringify([entry.progress_id, action, expectedRevision, action === "edit" ? progressDraft : undefined]);
    const result = await host.changeReadingProgress(entry.progress_id, action, expectedRevision,
      mutationId(key), action === "edit" ? progressDraft : undefined);
    if (!result.ok) { setProgressError(result.error.message); return; }
    accept(result.value);
    mutationIds.current.delete(key);
    if (result.value.progressOperation?.status === "conflict") {
      setProgressConflict(result.value.progressOperation.current ?? null);
      setProgressError("阅读记录已改变；输入已保留，请查看当前版本后重新提交。");
    } else {
      setEditingProgressId(null); setProgressDraft(""); setProgressBaseRevision(null);
      setProgressConflict(null); setProgressError("");
    }
  }
  function referencedElement(chunk: ReaderChunk) {
    return Array.from(stream.current?.querySelectorAll<HTMLElement>("[data-chunk-key]") ?? []).reverse().find(el => el.dataset.chunkKey === chunkKey(chunk));
  }
  function clearHighlight() {
    if (highlightTimer.current) clearTimeout(highlightTimer.current);
    highlightTimer.current = null;
    globalThis.CSS?.highlights?.delete("reader-quote");
  }
  function highlight(chunk: ReaderChunk, excerpt: string, timed = false) {
    clearHighlight();
    const body = referencedElement(chunk)?.querySelector(".focus-markdown");
    if (!body || !globalThis.CSS?.highlights || typeof Highlight === "undefined") return;
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT), nodes: Text[] = [];
    while (walker.nextNode()) nodes.push(walker.currentNode as Text);
    const full = nodes.map(n => n.data).join(""), start = full.indexOf(excerpt);
    if (start < 0 || !excerpt) return;
    const range = document.createRange(); let offset = 0;
    for (const node of nodes) {
      if (start >= offset && start < offset + node.length) range.setStart(node, start - offset);
      if (start + excerpt.length > offset && start + excerpt.length <= offset + node.length) { range.setEnd(node, start + excerpt.length - offset); break; }
      offset += node.length;
    }
    CSS.highlights.set("reader-quote", new Highlight(range));
    if (timed) highlightTimer.current = setTimeout(clearHighlight, 2400);
  }
  useEffect(() => () => clearHighlight(), [eventScope]);
  function jumpReference(chunk: ReaderChunk, excerpt = "") {
    const target = referencedElement(chunk);
    if (target) { scrolling.controller.current?.jump(target); highlight(chunk, excerpt, true); }
  }
  function openSentenceNote(note: SourceNote, edit: boolean, chunk: ReaderChunk) {
    preserveReading(() => setSideMode(null));
    const lost = note.sourceUpdated || sentenceNoteController.current?.lostSentenceNoteIds?.has(note.noteId);
    jumpReference(chunk, lost ? "" : note.sentence?.quote.exact ?? "");
    if (edit) sentenceNoteController.current?.openEditor(note);
    else sentenceNoteController.current?.openNote(note);
  }
  function referenceChunk(chunk: ReaderChunk, excerpt?: string) { setReference({ ...chunk, excerpt }); setCollapsed(false); requestAnimationFrame(() => composer.current?.focus({ preventScroll: true })); }
  function review(chunk: ReaderChunk) {
    setDiscussionFocus(null);
    setPanel(null);
    if (!host.reviewChunk) { reviewLanding.current = true; setReviewChunk(chunk); return; }
    const requestId = createReaderId();
    void perform("回看", () => host.reviewChunk!(chunk.sourceId, chunk.planId, chunk.chunkId, requestId), () => {
      reviewLanding.current = true;
      setReviewChunk(chunk.chunkId === frontier?.chunkId ? null : chunk); if (!draftRef.current) setReference(undefined); follow.current = true;
    });
  }

  const outline = view?.outline ?? Array.from({ length: current?.total ?? chunks.at(-1)?.total ?? 0 },
    (_, i) => ({ chunkId: `chunk-${String(i + 1).padStart(3, "0")}`, index: i + 1, sectionPath: [] as string[] }));
  const progressEntries = view?.readingProgress ?? [];
  /* Numbering must agree with the 继续 · 第 n 段 button: outline entries carry the
     display index, while raw chunk ids may arrive zero-based from a bundle. */
  const locatedIndex = (locatedChunk && outline.find(item => item.chunkId === locatedChunk.chunkId)?.index)
    ?? locatedChunk?.index ?? frontier?.index ?? current?.index ?? 0;
  const locationProgress = view?.structureIntro ? null : <small>{locatedIndex} / {view?.outline?.length ?? frontier?.total ?? current?.total ?? 0}</small>;
  const locationPath = <span>{showStructure ? "文章结构" : structureTitle || (view?.status === "completed" ? "已完成本篇" : "准备阅读")}</span>;
  const readingLocation = !!(view?.structure?.length || view?.outline?.length || frontier || current) && (mist
    ? <button type="button" className="reader-location-badge" aria-label="当前阅读位置" aria-haspopup="dialog" title={structureTitle} onClick={() => setPanel("contents")}>{locationProgress}{locationPath}</button>
    : <div className="reader-structure-status" aria-label="当前阅读位置" title={structureTitle}>
      {locationPath}{locationProgress}
      {!view?.structureIntro && <button aria-expanded={showStructure} onClick={() => setStructureOpen(!structureOpen)}>{showStructure ? "返回阅读" : "文章结构"}</button>}
    </div>);
  const composerFeedback = recoverDraft || connection || failure || (operation && !active) || (agent && active && !sharedApproval) || uploads.length > 0;
  function toggleComposer(nextCollapsed: boolean) {
    scrolling.controller.current?.hold(nextCollapsed ? layout.current?.querySelector<HTMLElement>(".focus-bottom")?.offsetHeight ?? 0 : 0);
    setCollapsed(nextCollapsed);
    requestAnimationFrame(() => {
      if (nextCollapsed) layout.current?.querySelector<HTMLButtonElement>(".mist-reading-actions .mist-composer-toggle")?.focus({ preventScroll: true });
      else composer.current?.focus({ preventScroll: true });
    });
  }
  const reviewing = lensReview || !!(reviewChunk && frontier && reviewChunk.planId === frontier.planId && reviewChunk.index < frontier.index);
  const latestNotice = useLatestNotice(eventScope, JSON.stringify([frontier?.planId, frontier?.chunkId]),
    !follow.current && (reviewing || scrolling.back || (scrolling.latest && (readingGroups.length > 1 || !!view?.conversation.length))));
  function focusNavigationFallback() {
    (layout.current?.querySelector<HTMLElement>(".reader-location-badge") ?? composer.current ?? stream.current)?.focus({ preventScroll: true });
  }
  const navigationNotices = !showStructure && <div className="reader-navigation-notices" aria-label="阅读导航提示">
    {latestNotice.visible && <span className="reader-scroll-notice"><button type="button" onClick={() => {
      setReviewChunk(null);
      const last = readingGroups.at(-1);
      const progressGroup = [...readingGroups].reverse().find(group => group.chunk && frontier && chunkKey(group.chunk) === chunkKey(frontier));
      const progressTarget = Array.from(stream.current?.querySelectorAll<HTMLElement>("[data-reading-group]") ?? [])
        .find(element => element.dataset.readingGroup === progressGroup?.id);
      // A review event can be last chronologically without being the reading frontier.
      // A live answer still takes precedence, preserving explicit stream-follow behavior.
      if (!active && progressGroup && progressTarget && progressGroup.id !== last?.id) {
        lens.focus(progressGroup.id);
        scrolling.controller.current?.land(progressTarget);
      } else {
        if (last) lens.focus(last.id);
        scrolling.controller.current?.toLatest();
      }
      focusNavigationFallback();
    }}>回到最新 ↓</button><button type="button" aria-label="关闭回到最新提示" onClick={() => {
      latestNotice.dismiss();
      focusNavigationFallback();
    }}><Close /></button></span>}
  </div>;
  const continueLabel = view?.status === "completed" && (!reviewChunk || reviewChunk.index === reviewChunk.total) ? "已读完" : (view?.sessionFresh && view.readingStarted && frontier?.index === frontier?.total) || (!view?.sessionFresh && displayed?.index === displayed?.total && !reviewChunk) ? "完成本篇" : operation === "下一段" ? "打开中…" : "继续";
  function dismissReadingLayer() {
    if (annotations.escape()) return true;
    if (widthOpen) {
      setWidthOpen(false);
      widthControl.current?.querySelector("button")?.focus({ preventScroll: true });
      return true;
    }
    if (structureOpen) {
      setStructureOpen(false); layout.current?.querySelector<HTMLButtonElement>(".reader-location-badge")?.focus({ preventScroll: true });
      return true;
    }
    if (!sideMode || showStructure) return false;
    preserveReading(() => setSideMode(null));
    layout.current?.querySelector<HTMLButtonElement>(mist ? ".reader-side-toggle" : ".reader-figures-toggle")?.focus({ preventScroll: true });
    return true;
  }
  useEffect(() => {
    if (!visible || (!annotations.overlay && !structureOpen && !sideMode && !widthOpen)) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (canDismissReaderLayer(event) && dismissReadingLayer()) event.preventDefault();
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  });
  return <AssetInstanceContext.Provider value={view?.workspace?.instanceId}><div ref={layout} data-reading-measure={measure} data-notes-layout={notesLayout} data-anno-rail={Object.values(stackedRails).some(Boolean) ? "stacked" : undefined} data-reading-narrow={readingWidth < 600} data-structure-open={showStructure} onKeyDown={event => {
    if (canDismissReaderLayer(event.nativeEvent) && dismissReadingLayer()) event.stopPropagation();
  }} data-materials-open={mist && materialsOpen && !showStructure} data-side-open={!!sideMode && !showStructure} className={`focus-reader reader-split${mist ? " focus-mist" : ""}`} data-font-size={fontSize} data-large-text={largeText || fontSize === "large" || fontSize === "extra"} data-composer-collapsed={collapsed}
    style={{ "--reader-column": `calc(${readingMeasures.find(m => m.id === measure)!.characters} * var(--reader-reading-size))`, "--reader-notes-width": `${readingLayout.noteWidth}px`, "--reader-notes-gap": `${readingLayout.noteGap}px`, "--reader-notes-max-height": readingHeight ? `${Math.max(80, readingHeight - 28)}px` : "60dvh", "--reader-available-width": availableWidth ? `${availableWidth}px` : "100%", "--reader-shift": `${readerShift}px`, "--reader-reading-size": `${readingFontSizes[fontSize]}px`, "--reader-text-share": `${textShare}fr`, "--reader-side-share": `${100 - textShare}fr` } as CSSProperties}>
    {!mist && <header className="focus-header">
      <span className="focus-brand">FOCUS<span>.</span></span>
      <button className="focus-title" title={view?.source.title} onClick={() => setPanel("materials")}>{view?.source.sourceId ? view.source.title : "阅读工作台"}</button>
      <nav aria-label="阅读操作">
        <button onClick={() => setPanel("materials")}>材料</button>
        <button onClick={() => setPanel("contents")}>目录</button>
        <button onClick={() => setPanel("settings")}>设置</button>
        <button className="focus-new" disabled={!host.newSession || !view || blocked} onClick={reset}>新建会话</button>
      </nav>
    </header>}
        {!mist && <nav className="reader-side-toolbar" aria-label="阅读侧栏">
          <button className="reader-figures-toggle" aria-controls="reader-side-space" aria-expanded={sideMode === "figures"} onClick={() => preserveReading(() => setSideMode(sideMode === "figures" ? null : "figures"))}>{sideMode === "figures" ? "隐藏图片区" : "展开图片区"}</button>
          <button className="reader-materials-toggle" aria-controls="reader-side-space" aria-expanded={materialsOpen} onClick={() => preserveReading(() => setSideMode(materialsOpen ? null : materialTab ?? "notes"))}>{materialsOpen ? "隐藏资料栏" : "笔记与记录"}</button>
        </nav>}
        {sideMode && !showStructure && !mist && <div className="reader-column-resizer" role="separator" aria-label="调整文字与侧栏宽度" aria-orientation="vertical" tabIndex={0} aria-valuemin={35} aria-valuemax={75} aria-valuenow={Math.round(textShare)} onKeyDown={event => {
          if (["ArrowLeft", "ArrowRight", "Home"].includes(event.key)) { event.preventDefault(); resizeColumns(event.key === "Home" ? 60 : textShare + (event.key === "ArrowRight" ? 2 : -2)); }
        }} onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); event.preventDefault(); }} onPointerMove={event => {
          if (!event.currentTarget.hasPointerCapture(event.pointerId) || !event.buttons || !layout.current) return;
          const box = layout.current.getBoundingClientRect(); const left = stream.current?.offsetLeft ?? 0;
          resizeColumns((event.clientX - box.left - left) / (box.width - left - 8) * 100);
        }} />}
        <section id="reader-side-space" className={`reader-side-space${mist ? " reader-left-drawer" : ""}`} data-side-placement={mist ? "left" : "right"} aria-label="阅读资料侧栏" data-open={!!sideMode && !showStructure} inert={!sideMode || showStructure} aria-hidden={!sideMode || showStructure} hidden={!mist && (!sideMode || showStructure)}>
        <header className="reader-side-heading" role="group" aria-label="资料分类"><button aria-label="图片" aria-pressed={renderedSideMode === "figures"} onClick={() => preserveReading(() => setSideMode("figures"))}>图片 <small>{sourceFigures.length}</small></button><button aria-label="笔记" aria-pressed={renderedSideMode === "notes"} onClick={() => preserveReading(() => setSideMode("notes"))}>笔记 <small>{view?.sourceNotes?.filter(note => !note.deleted).length ?? 0}</small></button><button aria-pressed={renderedSideMode === "progress"} onClick={() => preserveReading(() => setSideMode("progress"))}>进度</button><button aria-pressed={renderedSideMode === "discussion"} onClick={() => preserveReading(() => setSideMode("discussion"))}>讨论</button>{renderedSideMode && <button className="reader-side-close" aria-label="关闭阅读侧栏" onClick={() => preserveReading(() => setSideMode(null))}>×</button>}</header>
        {renderedSideMode === "figures" && <FigurePanel key={sourceId} figures={sourceFigures} selected={selectedFigure} selectionVersion={figureSelectionVersion} paragraph={f => figureChunk(f, visibleChunks)?.index} onParagraph={f => {
          const chunk = figureChunk(f, visibleChunks);
          const target = Array.from(stream.current?.querySelectorAll<HTMLElement>("[data-chunk-key]") ?? []).find(el => chunk && el.dataset.chunkKey === chunkKey(chunk));
          if (target) scrolling.controller.current?.jump(target);
        }} onZoom={(figure, origin) => setViewer({ figure, origin })} onSelect={figure => preserveReading(() => { setSelectedFigure(figure.id); setFigureSelectionVersion(old => old + 1); })} />}
        <aside id="reader-materials" role={mist ? "complementary" : "group"} className="reader-materials" hidden={renderedSideMode === "figures" || !renderedSideMode} aria-label="阅读资料">
        <div className="reader-panel" hidden={renderedSideMode !== "discussion"}>
        {view?.discussions?.length ? <section aria-label="历史讨论">{view.discussions.map((d, i) => <button key={d.discussionId} disabled={blocked} onClick={() => host.selectDiscussionSource && void perform("打开历史讨论", () => host.selectDiscussionSource!(d.sourceId, d.discussionId), undefined, d.sourceId)}>讨论 {i + 1} · {d.sourceId}</button>)}</section>
          : <p className="reader-panel__empty">开始讨论后，历史会保存在这里。</p>}
        </div>

        <div className="reader-panel" hidden={renderedSideMode !== "notes"}>
        {view?.noteFeedback?.status === "failed" && <p role="status" className="focus-note-feedback">未保存，可重试</p>}
        {view?.source.sourceId && view.sourceNotes && <SourceNotesPanel notes={view.sourceNotes} chunks={visibleChunks}
          error={noteError} lostSentenceNoteIds={sentenceNoteController.current?.lostSentenceNoteIds}
          editing={{ noteId: editingNoteId, draft: editDraft, revision: editBaseRevision, conflict: noteConflict }}
          onDraftChange={setEditDraft} onOpenSentence={openSentenceNote}
          onEdit={note => { setEditingNoteId(note.noteId); setEditDraft(note.content); setEditBaseRevision(note.revision); setNoteConflict(null); setNoteError(""); }}
          onChange={(note, action, expected) => void changeNote(note, action, expected)}
          onCancelEdit={() => { setEditingNoteId(null); setEditBaseRevision(null); setNoteConflict(null); setNoteError(""); }} />}
        </div>
        <div className="reader-panel" hidden={renderedSideMode !== "progress"}>
        {view?.source.sourceId && view.readingProgress && <details className="focus-source-notes" open><summary>阅读记录 · {progressEntries.filter(entry => !entry.deleted).length}</summary>
          {progressError && <p role="alert">{progressError}</p>}
          {progressEntries.length === 0 ? <p>推进或完成本篇后，此处显示已读记录。</p> : <ol>{progressEntries.filter(entry => !entry.deleted).map(entry =>
            <li key={entry.progress_id}>
              <small>第 {entry.reading_pass} 轮 · {entry.chunk_id}</small>
              {editingProgressId === entry.progress_id ? <div>
                <textarea aria-label="更正阅读记录" value={progressDraft} onChange={event => setProgressDraft(event.target.value)} />
                {progressConflict && <p>当前版本：{progressConflict.topic ?? progressConflict.fact}</p>}
                <button disabled={!progressDraft.trim()} onClick={() => void changeProgress(entry, "edit", progressConflict?.revision ?? progressBaseRevision ?? entry.revision)}>{progressConflict ? "重新提交" : "保存更正"}</button>
                <button onClick={() => { setEditingProgressId(null); setProgressConflict(null); setProgressError(""); }}>取消</button>
              </div> : <>
                <span>{entry.deleted ? "已删除" : [entry.fact, entry.topic, entry.user_understanding].filter(Boolean).join(" · ")}</span>
                {!entry.deleted && <button onClick={() => { setEditingProgressId(entry.progress_id); setProgressDraft(entry.topic ?? entry.fact); setProgressBaseRevision(entry.revision); setProgressConflict(null); setProgressError(""); }}>更正</button>}
                {!entry.deleted && <button onClick={event => setConfirmation({
                  title: "删除阅读记录", description: "删除这条阅读记录？阅读位置不会改变。",
                  label: "删除", opener: event.currentTarget, confirm: () => void changeProgress(entry, "delete"),
                })}>删除</button>}
                {!entry.deleted && ["pending", "failed", "interrupted"].includes(entry.status) && host.retryReadingProgress &&
                  <button onClick={() => { const requestId = createReaderId(); void perform("补记", () => host.retryReadingProgress!(entry.progress_id, requestId)); }}>补记</button>}
                {!entry.deleted && entry.status === "generating" && <small>整理中…</small>}
                {!entry.deleted && entry.status === "generating" && host.cancelReadingProgress &&
                  <button onClick={() => void perform("停止补记", () => host.cancelReadingProgress!(entry.progress_id))}>停止补记</button>}
                {!entry.deleted && (entry.status === "failed" || entry.status === "interrupted") && <small>生成未完成，已读位置不受影响。</small>}
              </>}
            </li>)}</ol>}
        </details>}
        </div>
        </aside>
        </section>
    <main className="focus-stream" ref={stream} aria-label="阅读与对话" tabIndex={0}
      onClick={annotations.onClick} onPointerOver={annotations.onPointerOver} onPointerOut={annotations.onPointerOut}
      onWheel={event => {
        if ((event.target as Element).closest(".reader-anno-rail, .reader-chunk-notes-fold")) return;
        scrolling.controller.current?.userIntent(event.deltaY < 0);
      }}
      onTouchStart={event => {
        if ((event.target as Element).closest(".reader-anno-rail, .reader-chunk-notes-fold")) return;
        pauseFollow();
      }}
      onKeyDown={event => {
        annotations.onKeyDown(event);
        completion.cancelIntent();
        const target = event.target as Element;
        if (event.defaultPrevented || target.closest(".reader-anno-rail, .reader-chunk-notes-fold") ||
            !["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", " "].includes(event.key)) return;
        const up = ["PageUp", "Home", "ArrowUp"].includes(event.key) || (event.key === " " && event.shiftKey);
        scrolling.controller.current?.userIntent(up);
        if (!up && event.nativeEvent.isTrusted && !event.ctrlKey && !event.altKey && !event.metaKey &&
            !target.closest("input, textarea, select, [contenteditable=true]") && (event.key !== " " || !target.closest("button, a, summary"))) {
          completion.scrollIntent(true);
        }
      }}
      onMouseUp={annotations.readSelection} onScroll={event => {
        if (event.target !== event.currentTarget) return;
        annotations.closeSelection();
        locateVisibleChunk();
        completion.onScroll();
        scrolling.controller.current?.onScroll();
      }}>
      {!mist && readingLocation}
      <div className="focus-content">
        {showStructure && view && (host.getArticleOverview ? <ArticleOverviewPanel host={host} sourceId={sourceId} title={view.source.title} view={view}
          currentChunkId={view.structureIntro ? undefined : structureChunkId} blocked={blocked}
          onReview={id => { const chunk = chunks.find(c => c.chunkId === id); if (chunk) { setStructureOpen(false); review(chunk); } }}
          onBody={() => { if (view.structureIntro) freshContinue(); else setStructureOpen(false); }} /> : <ArticleStructure view={view} currentChunkId={view.structureIntro ? undefined : structureChunkId} blocked={blocked}
          onReview={id => { const chunk = chunks.find(c => c.chunkId === id); if (chunk) { setStructureOpen(false); review(chunk); } }}
          onBody={() => { if (view.structureIntro) freshContinue(); else setStructureOpen(false); }} />)}
        <div hidden={showStructure} className={mist ? "reading-lens-document" : undefined} ref={lens.document}>
        {mist && <div ref={lens.surface} className="reading-lens" data-review={lensReview} data-lens-active={lens.activeId ?? undefined} hidden={!lens.activeId} aria-hidden="true" />}
        {!view && <p role="status">{connection ? "暂时无法连接" : "正在打开…"}</p>}

        {view && displayEmpty && <section className="focus-start">
          <span className="focus-start__label" aria-hidden="true">▤</span>
          <h1>{view.readingUnavailable ? view.source.title : view.source.sourceId ? `讨论 ${view.source.title}` : "打开一份材料"}</h1>
          {view.readingUnavailable && <p role="status">{view.readingUnavailable}</p>}
          <div><button className="focus-primary" onClick={() => setPanel("materials")}>打开材料</button>
            {!mist && host.upload && <button onClick={() => fileInput.current?.click()}>上传</button>}
            {(current || view.history.length > 0) && host.resumeReading && <button onClick={resume} disabled={blocked}>恢复阅读</button>}</div>
        </section>}
        {paragraphGroups.map(group => {
          const folded = !!group.chunk && discussionFolds.collapsed(foldKey(group.id));
          const discussionId = `discussion-${encodeURIComponent(foldKey(group.id))}`;
          const generating = active && group.indexes.some(index => entries[index].kind === "message" && entries[index].messageId === view?.conversation.at(-1)?.messageId);
          const groupIndex = readingGroups.findIndex(item => item.id === group.id);
          const state = group.id === lens.activeId ? "focus" : Math.abs(groupIndex - lensIndex) === 1 ? "near" : "far";
          return <div key={`${eventScope}:${group.id}`} className={mist ? "reading-lens-group" : undefined}
            data-reading-group={group.chunk ? group.id : undefined} data-lens-group={mist && group.chunk ? group.id : undefined} data-lens-index={group.chunk?.index}
            data-state={mist && group.chunk ? state : undefined} data-review={mist && group.id === lens.activeId && lensReview}>
          {([false, true] as const).filter(discussion => !discussion || group.indexes.some(index => entries[index].kind === "message")).map(discussion => <div key={String(discussion)} className={discussion ? "reading-group-discussion" : "reading-group-passage"}>
          {discussion && group.chunk && <div className="reading-discussion-divider"><button type="button"
            aria-expanded={!folded} aria-controls={discussionId} onClick={event => {
              follow.current = false;
              scrolling.controller.current?.holdDisclosure(event.currentTarget);
              event.currentTarget.focus({ preventScroll: true });
              discussionFolds.setCollapsed(foldKey(group.id), !folded);
            }}>{folded ? "展开讨论" : "收起讨论"}{generating && <span> · 生成中</span>}</button></div>}
          <div id={discussion ? discussionId : undefined} hidden={discussion && folded} className={discussion ? undefined : "reading-group-source"}>
          {group.indexes.filter(index => (entries[index].kind === "message") === discussion).map(index => {
          const e = entries[index];
          const message = e.kind === "message" ? view?.conversation.find(m => m.messageId === e.messageId) : null;
          const content = e.kind === "reading" ? <ReadingChunk chunk={e.chunk}
            explanationState={explanations.get(e.chunk)}
            onExplain={view?.answerVisualsEnabled && host.requestChunkExplanation && e.chunk.contentRevision
              ? force => void explanations.start(e.chunk, force) : undefined}
            onStopExplanation={() => explanations.stop(e.chunk)} evidence={chunkEvidence(e.chunk)} onEvidence={openEvidenceAnswer} located={annotations.located.get(group.id)}
            sharedNotes={projectedNotes.get(group.id)}
            bodyRef={finishGroup?.id === group.id ? completion.body : undefined}
            afterBody={finishGroup?.id === group.id && completion.inline &&
              <button type="button" className="focus-finish-chunk" disabled={finishPaused} onClick={finish}>读完</button>}
            pending={annotations.pending?.groupId === group.id ? annotations.pending : null} fresh={annotations.fresh} onMarks={annotations.onMarks(group.id)}
            onReference={referenceChunk} onFigure={showFigure} onZoom={(figure, origin) => setViewer({ figure, origin })} onLanguage={(chunk, original) => preserveReading(() => setFigureLanguages(old => ({ ...old, [chunkKey(chunk)]: original })))} /> : message ? <ReaderConversation messages={[message]} discussionId={discussionId} hideEvidence={resettingDiscussion} onEvidence={evidenceNavigation ? openEvidenceAnswer : undefined} chunks={chunks} figures={view?.figures} figureSourceId={sourceId} sourceFigures={sourceFigures} onFigure={showFigure} onZoom={(figure, origin) => setViewer({ figure, origin })} streaming={active && message.messageId === view?.conversation.at(-1)?.messageId}
            onJump={jumpReference} onHighlight={highlight} onClearHighlight={() => { if (!highlightTimer.current) clearHighlight(); }} onSaveNote={(reply, chunk) => send(`请把下面的回答记下来：\n\n${reply.content}`, false, false, chunk ?? null)} /> : null;
          const identity = eventKeys[index];
          return <TimelineEvent key={`${eventScope}:${identity}`} identity={identity} current={index === focusedIndex} fresh={committedEvents.current?.scope === eventScope && !committedEvents.current.ids.has(identity)} streaming={!folded && active && message?.role === "assistant" && message.messageId === view?.conversation.at(-1)?.messageId}>{content}</TimelineEvent>;
          })}
          </div>
          {!discussion && !notesOpen && group.chunk && <FoldedChunkNotes chunk={group.chunk} notes={projectedNotes.get(group.id) ?? []} host={host}
            onAccept={value => preserveReading(() => accept(value))} onToast={annotations.showToast}
            freshNoteId={noteFeedback.freshGroupId === group.id ? noteFeedback.freshNoteId : undefined}
            freshToken={noteFeedback.freshGroupId === group.id ? noteFeedback.freshToken : undefined}
            readingVersion={view?.readingVersion ?? undefined} resetVersion={view?.resetVersion} noteClearVersion={view?.noteClearVersion} />}
          {!discussion && notesOpen && group.chunk && <AnnotationRail chunk={group.chunk} notes={projectedNotes.get(group.id) ?? []}
            marks={annotations.registry.get(group.id)?.marks ?? []} host={host} onAccept={value => preserveReading(() => accept(value))}
            linkedKey={annotations.linkedKey} onLink={annotations.setLinkedKey} onEdit={annotations.openEditor}
            onDelete={mark => void annotations.deleteMark(mark)} onToast={annotations.showToast}
            readingVersion={view?.readingVersion ?? undefined} resetVersion={view?.resetVersion} noteClearVersion={view?.noteClearVersion}
            freshNoteId={noteFeedback.freshGroupId === group.id ? noteFeedback.freshNoteId : undefined}
            onStackedChange={stacked => setRailStacked(group.id, stacked)}
            onDiscuss={() => preserveReading(() => referenceChunk(group.chunk!))}
          />}
          </div>)}
          </div>;
        })}
        {view?.status === "completed" && !reviewChunk && <div className="focus-finished">已完成本篇 <button onClick={() => setPanel("contents")}>查看已读段落</button></div>}
        </div>
      </div>
      <div ref={scrolling.end} aria-hidden="true" />
      <div ref={scrolling.spacer} aria-hidden="true" style={{ height: 128, overflowAnchor: "none" }} />
      {annotations.overlay}
    </main>
      {!mist && navigationNotices}

    <div className="focus-bottom" hidden={showStructure} data-empty={mist && collapsed && !composerFeedback} role={mist ? "complementary" : undefined} aria-label={mist ? "阅读助手" : undefined}>
      <div className="focus-composer-wrap">
        <div className="focus-composer-notices">
        {recoverDraft && <details className="focus-recover"><summary>恢复草稿</summary>{Object.entries(drafts.current).filter(([, d]) => d.text || d.note || d.progress).map(([key, d]) => <div key={key}><p>{d.reference?.sourceId ?? key.split(":")[0]}：{d.text || d.note || d.progress}</p><button disabled={key.split(":")[0] !== view?.source.sourceId} onClick={() => { setDraft(d.text); setReference(d.reference); setEditingNoteId(d.noteId); setEditDraft(d.note); setEditBaseRevision(d.noteRevision); setEditingProgressId(d.progressId); setProgressDraft(d.progress); setProgressBaseRevision(d.progressRevision); setRecoverDraft(false); }}>恢复草稿</button></div>)}</details>}
        {connection && <div className="focus-error" role="alert">{connection}<button onClick={() => void reconnect()}>重新连接</button></div>}
        {failure && <div className="focus-error" role="alert">{failure.message}<button disabled={!!operation} onClick={failure.retry}>{failure.label}</button><button aria-label="关闭错误" onClick={() => setFailure(null)}>×</button></div>}
        {operation && !active && <p className="focus-operation" role="status">{operation === "下一段" ? "正在打开下一段…" : `${operation}中…`}</p>}
        {agent && !sharedApproval && (active || agent.run?.approvals.some(approval => approval.status === "expired")) &&
          <AgentControls agent={agent} showApproval={!approvalManaged} showStop={false} onStop={() => void perform("停止", () => host.stop!())} onAnswer={async input => {
          const result = await host.approve?.(input);
          if (result?.ok) { accept(result.value); return true; } return false;
        }} />}
        </div>
        <div className="focus-composer-collapse" data-collapsed={mist && collapsed} inert={mist && collapsed} aria-hidden={mist && collapsed}><div className="focus-composer-row">
          <form id="focus-composer-form" className="focus-composer" data-busy={blocked || uploading ? "true" : undefined} onSubmit={e => { e.preventDefault(); send(); }}>
          {reference && <div className="focus-reference"><button type="button" onClick={() => jumpReference(reference, reference.excerpt ?? "")}>引用第 {reference.index} 段 · {reference.excerpt || reference.sectionPath.at(-1)}</button><button type="button" onClick={() => setReference(displayed)}>改为当前段落</button><button type="button" className="focus-reference-remove" aria-label="取消段落引用" title="取消段落引用" onClick={() => { setReference(null); composer.current?.focus({ preventScroll: true }); }}><Close /></button></div>}
          {uploads.length > 0 && <ul className="focus-attachments">{uploads.map(u => <li key={u.id}>
            <span title={u.file.name}>{u.file.name}</span><small>{u.state === "uploading" ? "上传中" : u.state === "failed" ? "上传失败" : "已上传"}</small>
            {u.state === "failed" && <button type="button" title={u.error} onClick={() => void upload(u.file, u.id)}>重试上传</button>}
            <button type="button" aria-label={`移除 ${u.file.name}`} onClick={() => setUploads(old => old.filter(v => v.id !== u.id))}>移除</button>
          </li>)}</ul>}
          <label className="focus-sr-only" htmlFor="focus-question">输入问题或阅读需求</label>
          <span id="focus-question-hint" className="focus-sr-only">Enter 发送，Shift+Enter 换行</span>
          <textarea id="focus-question" aria-describedby="focus-question-hint" ref={composer} rows={1} disabled={blocked} value={draft} placeholder="问问这段原文…"
            onChange={e => { if (!draft && e.target.value && reference === undefined) setReference(displayed); setDraft(e.target.value); }} onKeyDown={e => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.nativeEvent.keyCode !== 229) { e.preventDefault(); send(); }
            }} />
          <div className="focus-composer__actions">
            {((!mist && host.upload) || uploads.some(u => u.state === "ready")) && <div className="focus-composer__tools">{!mist && host.upload && <><input ref={fileInput} className="focus-sr-only" aria-label="选择论文文件" type="file" accept=".pdf,.html" multiple onChange={e => {
              Array.from(e.target.files ?? []).forEach(f => void upload(f)); e.target.value = "";
            }} /><button type="button" onClick={() => fileInput.current?.click()} aria-label="添加附件">＋ 附件</button></>}
              {uploads.some(u => u.state === "ready") && <button type="button" disabled={blocked || uploading} onClick={() => send("请阅读附件", false)}>阅读附件</button>}
            </div>}
            {active && !sharedApproval && host.stop && !collapsed
              ? <button type="button" className="focus-primary focus-composer__send" aria-label="停止" title="停止" onClick={() => void perform("停止", () => host.stop!())} disabled={agent?.run?.status === "stopping"}><StopSquare /></button>
              : <button type="submit" className="focus-primary focus-composer__send" aria-label={operation === "发送" ? "发送中" : "发送"} title={operation === "发送" ? "发送中" : "发送"} disabled={!view || blocked || uploading || !draft.trim()}><ArrowUp /></button>}
          </div>
          </form>
        </div>
        </div>
        {!mist && view?.status !== "completed" && current && !reviewChunk && current.index < current.total && <div className="focus-next"><button disabled={blocked} onClick={next}>{operation === "下一段" ? "正在打开…" : "下一段 →"}</button></div>}
      </div>
    </div>
    {mist && <nav className="mist-reading-actions" aria-label="阅读功能控制区">
      <div className="reader-dock-context">{readingLocation}{navigationNotices}</div>
      <div className="reader-dock-tools">
      <button className="reader-side-toggle" aria-label={sideMode ? "收起资料" : "资料"} title={sideMode ? "收起资料" : "资料"} aria-controls="reader-side-space" aria-expanded={!!sideMode} onClick={() => preserveReading(() => setSideMode(sideMode ? null : sourceFigures.length ? "figures" : materialTab ?? "notes"))}><PanelLeft /><span className="mist-action-label">{sideMode ? "收起资料" : "资料"}</span></button>
      <div className="reader-width-control" ref={widthControl} onKeyDown={event => {
        if (event.key === "Escape") { event.stopPropagation(); setWidthOpen(false); widthControl.current?.querySelector("button")?.focus(); }
      }}>
        <button className="reader-width-toggle" aria-label="行宽" title="行宽" aria-expanded={widthOpen} aria-controls="reader-width-panel" onClick={() => setWidthOpen(!widthOpen)}><Widen /><span className="mist-action-label">行宽</span></button>
        {widthOpen && <div ref={widthPanel} popover="manual" id="reader-width-panel" className="reader-width-panel" role="radiogroup" aria-label="阅读行宽" onKeyDown={event => {
          if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
          event.preventDefault();
          const options = readingMeasures.filter(m => measureFits(m.id));
          if (!options.length) return;
          const index = options.findIndex(m => m.id === measure);
          const next = options[(index + (event.key === "ArrowRight" ? 1 : options.length - 1)) % options.length];
          selectMeasure(next.id); widthControl.current?.querySelector<HTMLButtonElement>(`[data-measure="${next.id}"]`)?.focus();
        }}>
          {readingMeasures.map(item => <button key={item.id} role="radio" data-measure={item.id} aria-checked={measure === item.id}
            disabled={!measureFits(item.id)} title={measureFits(item.id) ? `每行约 ${item.characters} 字` : "窗口宽度不足"}
            tabIndex={measure === item.id ? 0 : -1} autoFocus={measure === item.id} onClick={() => selectMeasure(item.id)}>{item.label}</button>)}
        </div>}

      </div>
      <button className="reader-attach-toggle" aria-pressed={attachNotes} title={attachNotes ? "关闭笔记吸附" : "打开笔记吸附"} onClick={() => preserveReading(() => {
        const next = !attachNotes; annotations.beforeAttachChange(next); setAttachNotes(next);
        try { localStorage.setItem("focus.attachNotes", String(next)); } catch { /* In-memory fallback. */ }
      })}><Pin /><span className="mist-action-label">笔记</span></button>
      <button className="reader-fullscreen-toggle" aria-label={fullscreen ? "退出全屏" : "全屏"} aria-pressed={fullscreen} onClick={() => onFullscreenChange?.(!fullscreen)}>{fullscreen ? <Collapse /> : <Expand />}<span className="mist-action-label">{fullscreen ? "退出全屏" : "全屏"}</span></button>
      <button type="button" className="mist-composer-toggle" aria-expanded={!collapsed} aria-controls="focus-composer-form" onClick={() => toggleComposer(!collapsed)}><ChevronDown />{collapsed ? "提问" : "收起"}{collapsed && draft && <span aria-hidden="true" className="mist-composer-toggle__draft" />}</button>
      {collapsed && active && !sharedApproval && host.stop && <button className="focus-reader__stop" onClick={() => void perform("停止", () => host.stop!())}><StopSquare />停止</button>}
      {view?.status !== "completed" && continueLabel !== "完成本篇" && <button className="focus-reader__continue" aria-label={continueLabel} disabled={showStructure || blocked || (!frontier && !reviewChunk)}
        onClick={() => { follow.current = true; view?.sessionFresh ? freshContinue() : next(); }}>
        {continueLabel === "继续" ? <>继续<span className="reader-continue-detail"> · 第 {view?.sessionFresh ? view.readingStarted ? (frontier?.index ?? 0) + 1 : frontier?.index ?? 1 : (displayed?.index ?? 0) + 1} 段</span></> : continueLabel}<ArrowRight /></button>}
      </div>
      {blocked && <span className="mist-reading-actions__status">{active ? "请等待回答完成，或停止此问答" : `${operation}中`}</span>}
    </nav>}

    {annotations.toast}
    {viewer && <FigureViewer request={viewer} figures={sourceFigures} onClose={() => setViewer(null)} />}
    <dialog ref={dialog} className="focus-dialog" data-panel={renderedPanel} onCancel={() => setPanel(null)} onClick={e => { if (e.target === dialog.current) setPanel(null); }}>
      <header><h2>{renderedPanel === "materials" ? "材料" : renderedPanel === "contents" ? "已加载段落" : "阅读设置"}</h2><button aria-label="关闭" onClick={() => setPanel(null)}>×</button></header>
      {renderedPanel === "materials" && <>
        {view?.source.sourceId && <p className="focus-full-title">{view.source.title}</p>}
        {!mist && host.upload && <button onClick={() => { setPanel(null); fileInput.current?.click(); }}>上传</button>}
        {agent?.catalog.sources.length ? <section><h3>来源</h3>{agent.catalog.sources.map(s => <button className="focus-material" disabled={blocked} key={s.sourceId} onClick={() => { follow.current = true; if (host.openSource) void perform("加载材料", () => host.openSource!(s.sourceId), () => setPanel(null), s.sourceId); else send(`开始阅读 Source ${s.sourceId}`, false, false); }}>{s.title}</button>)}</section> : <p>暂无已保存的材料。</p>}
        {!!agent?.catalog.topics.length && <section><h3>专题</h3>{agent.catalog.topics.map(t => <button className="focus-material" disabled={blocked} key={t.topicId} onClick={() => send(`开始阅读 Topic ${t.topicId}`, false, false)}>{t.title}</button>)}</section>}
      </>}
      {renderedPanel === "contents" && !!view?.structure?.length && !view.structureIntro && <button className="reader-structure-overview" onClick={() => { setPanel(null); setStructureOpen(true); requestAnimationFrame(() => stream.current?.querySelector<HTMLElement>(".article-structure h1")?.focus({ preventScroll: true })); }}>文章结构总览</button>}
      {renderedPanel === "contents" && <nav aria-label="已读段落">{outline.length ? outline.map(item => {
        const loaded = chunks.find(c => c.chunkId === item.chunkId);
        return <button className="focus-material" key={item.chunkId} disabled={!loaded} aria-current={displayed?.chunkId === item.chunkId ? "step" : undefined}
          onClick={() => { if (loaded) review(loaded); }}>第 {item.index} 段 · {loaded?.sectionPath.at(-1) ?? item.sectionPath.at(-1) ?? "未读段落"}</button>;
      }) : <p>打开材料后显示。</p>}</nav>}
      {renderedPanel === "settings" && <label><input type="checkbox" checked={largeText} onChange={e => setLargeText(e.target.checked)} /> 使用较大正文字号</label>}
    </dialog>
    {confirmation && <ReaderConfirmation input={confirmation} onClose={() => setConfirmation(null)} />}
  </div></AssetInstanceContext.Provider>;
}

export function FocusReader(props: FocusReaderProps) {
  return props.host.getSourceDocument ? <UnifiedReader {...props} /> : <LegacyFocusReader {...props} />;
}

function readSavedMode(hasBlog: boolean): ReadingMode {
  try {
    const saved = localStorage.getItem("focus.readingMode");
    if (saved === "chunks" || saved === "chat" || (saved === "blog" && hasBlog)) return saved;
  } catch { /* ignore */ }
  return "chat";
}

function PreparationOriginal({ host, view }: { host: ReaderHost; view: ReadingWindow }) {
  const { sourceId } = view.source;
  const [document, setDocument] = useState<ReadingDocument | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    async function load() {
      try {
        const result = await host.getSourceDocument!(sourceId);
        if (!current) return;
        if (!result.ok) throw new Error(result.error.message);
        const doc = result.value;
        if (doc.sourceId !== sourceId || (view.sourceBundleVersion && doc.bundleVersion !== view.sourceBundleVersion) ||
            (view.readingVersion !== undefined && doc.readingVersion !== undefined && doc.readingVersion !== view.readingVersion)) {
          throw new Error("原文版本已变化，请重新载入。");
        }
        setDocument(doc);
      } catch (reason) {
        if (current) setError(reason instanceof Error ? reason.message : String(reason));
      }
    }
    void load();
    return () => { current = false; };
  }, [host, sourceId, view.sourceBundleVersion, view.readingVersion, attempt]);
  if (error) return <p role="status">{error} <button onClick={() => { setError(""); setAttempt(n => n + 1); }}>重新载入原文</button></p>;
  if (!document) return <p role="status">正在载入原文…</p>;
  return <AssetInstanceContext.Provider value={view.workspace?.instanceId}>
    <article className="preparation-original" lang={document.language} aria-label="文章原文">
      <MarkdownContent text={document.markdown} sourceId={sourceId} bundleVersion={document.bundleVersion} inlineFigures />
    </article>
  </AssetInstanceContext.Provider>;
}

function UnifiedReader(props: FocusReaderProps) {
  const hasBlog = !!props.renderBlog;
  const localNavigation = useEvidenceNavigation();
  const evidenceNavigation = props.evidenceNavigation ?? localNavigation;
  const [mode, setMode] = useState<ReadingMode>(() => readSavedMode(hasBlog));
  const [mounted, setMounted] = useState<{ chunks: boolean; chat: boolean; blog: boolean }>(() => {
    const initial = readSavedMode(hasBlog);
    return { chunks: initial === "chunks", chat: initial === "chat", blog: initial === "blog" };
  });
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [localView, setLocalView] = useState<ReadingWindow | null>(null);
  const request = useRef<symbol | null>(null);
  const autoOpened = useRef(false);
  const managed = !!props.readingSession;
  const view = managed ? props.readingSession?.view : localView;
  const sourceId = view?.source.sourceId ?? "";
  const generation = props.readingSession?.generation;
  const preparation = view?.preparations?.[sourceId];
  const hasPlan = !!(view?.navigationCurrent ?? view?.current) || view?.status === "completed";
  const readyToOpen = !!(preparation?.selected_ready || (preparation?.ready && !preparation.candidate));
  const waiting = !!view?.unifiedPreparation && !!sourceId && !readyToOpen;
  const acceptSession = props.readingSession?.accept;
  const isCurrentSelection = props.readingSession?.isCurrent;
  const seenReset = useRef<{ sourceId: string; version: number } | null>(null);

  useLayoutEffect(() => {
    const preferred = readSavedMode(hasBlog);
    setMode(preferred);
    setMounted({ chunks: preferred === "chunks", chat: preferred === "chat", blog: preferred === "blog" });
    autoOpened.current = false;
    setFailure(null);
    setBusy(false);
    return () => { request.current = null; };
  }, [sourceId, generation, hasBlog, view?.readingVersion]);

  const resetVersion = view?.resetVersion;
  useLayoutEffect(() => {
    if (!sourceId || resetVersion === undefined) return;
    const previous = seenReset.current;
    seenReset.current = { sourceId, version: resetVersion };
    if (previous?.sourceId !== sourceId || previous.version === resetVersion) return;
    evidenceNavigation.cancel();
    request.current = null;
    autoOpened.current = false;
    setBusy(false);
    setFailure(null);
    setMode("chunks");
    setMounted(current => ({ ...current, chunks: true }));
    try { localStorage.setItem("focus.readingMode", "chunks"); } catch { /* In-memory preference remains active. */ }
  }, [sourceId, resetVersion, evidenceNavigation.cancel]);

  useEffect(() => {
    if (managed) return;
    let live = true;
    const receive = (result: ReaderHostResult<ReadingWindow>) => {
      if (live && result.ok) setLocalView(result.value);
    };
    void props.host.getReadingWindow().then(receive);
    const off = props.host.subscribe?.(receive);
    return () => { live = false; off?.(); };
  }, [props.host, managed]);

  useLayoutEffect(() => {
    const intent = evidenceNavigation.intent;
    if (props.visible === false || !intent || intent.sourceId !== sourceId || mode === "chat" ||
        intent.selectionGeneration !== generation || !evidenceNavigation.isLatest(intent)) return;
    setMode("chat");
    setMounted(previous => ({ ...previous, chat: true }));
  }, [mode, evidenceNavigation.intent, evidenceNavigation.isLatest, props.visible, sourceId, generation]);

  const run = useCallback(async (label: string, operation: (requestId: string) => Promise<ReaderHostResult<ReadingWindow>>, requestId = createReaderId()): Promise<void> => {
    if (request.current || !sourceId || (generation !== undefined && !isCurrentSelection?.(generation, sourceId))) return;
    const attempt = Symbol();
    request.current = attempt;
    const current = () => request.current === attempt &&
      (generation === undefined || isCurrentSelection?.(generation, sourceId));
    const failed = (message: string) => setFailure({ message, label, retry: () => void run(label, operation, requestId) });
    setFailure(null);
    setBusy(true);
    try {
      const result = await operation(requestId);
      if (!current()) return;
      if (!result.ok) { failed(result.error.message); return; }
      if (result.value.source.sourceId !== sourceId) return;
      if (generation !== undefined) acceptSession?.(result.value, generation);
      else setLocalView(result.value);
    } catch (error) {
      if (current()) failed(error instanceof Error ? error.message : String(error));
    } finally {
      if (current()) { request.current = null; setBusy(false); }
    }
  }, [sourceId, generation, acceptSession, isCurrentSelection]);

  const openSource = props.host.openSource;
  const open = useCallback((requestId: string) => managed
    ? props.host.openSource!(sourceId, requestId, { restore: true })
    : props.host.openSource!(sourceId, requestId), [props.host, sourceId, managed]);
  useEffect(() => {
    if (!readyToOpen) autoOpened.current = false;
    if (props.visible === false || mode !== "chunks" || hasPlan || !readyToOpen || !openSource || request.current || autoOpened.current) return;
    autoOpened.current = true;
    void run("重试打开精读", open);
  }, [props.visible, mode, hasPlan, readyToOpen, busy, openSource, open, run]);

  function selectMode(next: ReadingMode) {
    if (next === mode || !sourceId) return;
    evidenceNavigation.cancel();
    setMode(next);
    setMounted(prev => (prev[next] ? prev : { ...prev, [next]: true }));
    try { localStorage.setItem("focus.readingMode", next); } catch { /* keep in-memory selection */ }
    if (!managed && next === "chunks" && hasPlan && openSource) void run("重试打开精读", open);
  }

  const candidatePlan = preparation?.candidate && preparation.ready ? preparation.plan_id : null;
  const canActivate = candidatePlan &&
    view?.readingRevision !== undefined && props.host.activateReadingCandidate;
  const preparing = preparation?.status === "running";
  const prepFailed = preparationFailed(preparation) && !readyToOpen && !candidatePlan;
  const resume = prepFailed && preparation && preparationResumable(preparation) ? props.host.resumePreparation : undefined;
  const prepare = (prepFailed ? resume ?? props.host.replanSource : undefined) ?? openSource;
  const activate = canActivate ? <div className="reading-plan-action"><button type="button" disabled={busy} onClick={
    () => void run("重试打开新计划", requestId => props.host.activateReadingCandidate!(sourceId, candidatePlan, view.readingRevision!, requestId))
  }>打开新计划</button></div> : null;
  const canChangeMode = !!sourceId;

  const modeTabs: readonly ReadingMode[] = hasBlog ? ["chunks", "chat", "blog"] : ["chunks", "chat"];
  const modeLabel = (m: ReadingMode) => m === "chunks" ? "精读" : m === "chat" ? "对话" : "带读博客";

  return <div className="unified-reader" hidden={props.visible === false}>
    {props.renderModeNavigation && !props.fullscreen
      ? props.renderModeNavigation(mode, selectMode, !canChangeMode)
      : <div className={`reading-mode-tabs${props.fullscreen ? " reading-mode-tabs--fullscreen" : ""}`} role="tablist" aria-label="阅读方式">
          {modeTabs.map((value, index) => <button key={value}
            id={`reading-tab-${value}`} role="tab" aria-selected={mode === value}
            aria-controls="reading-mode-panel" disabled={!canChangeMode}
            onClick={() => void selectMode(value)}
            onKeyDown={event => {
              if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
                event.preventDefault();
                const buttons = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>("[role=tab]");
                const nextIndex = (index + (event.key === "ArrowRight" ? 1 : modeTabs.length - 1)) % modeTabs.length;
                buttons?.[nextIndex]?.focus();
              }
            }}>{value === "chunks" ? "逐段精读" : modeLabel(value)}</button>)}
        </div>}
    <div id="reading-mode-panel" className="reading-mode-panel" role={props.renderModeNavigation ? "region" : "tabpanel"} aria-label={modeLabel(mode)} aria-busy={busy}>
      {waiting && mode !== "blog" && <div className="preparation-preview"><section className="reading-preparation" aria-label="阅读准备">
        {prepFailed && <strong>可继续阅读下方原文</strong>}
        <p role={prepFailed ? "alert" : "status"}>{canActivate ? "新计划已就绪" : preparation ? preparationText(preparation, "阅读") : "等待准备阅读"}</p>
        {failure && <p role="alert">{failure.message}</p>}
        {activate}
        {!preparing && !canActivate && prepare && <button type="button" disabled={busy} onClick={
          () => void run("重试准备", requestId => prepare.call(props.host, sourceId, requestId))
        }>{prepFailed || failure ? "重试准备" : "准备阅读"}</button>}
      </section>
        {view && <PreparationOriginal key={JSON.stringify([generation, view.workspace?.instanceId, sourceId, view.sourceBundleVersion, view.readingVersion])} host={props.host} view={view} />}
      </div>}
      {mounted.chunks && !waiting && <div className="reading-mode-layer" hidden={mode !== "chunks"}>
        {failure && <div className="source-reader-error" role="alert">{failure.message}<button type="button" onClick={failure.retry}>{failure.label}</button><button type="button" aria-label="关闭错误" onClick={() => setFailure(null)}>×</button></div>}
        {activate}
        {hasPlan || !sourceId ? <LegacyFocusReader key={`${generation}:${view?.readingVersion}`} {...props} evidenceNavigation={evidenceNavigation} visible={props.visible !== false && mode === "chunks"} /> :
          <section className="reading-preparation" aria-label="精读准备">
            {preparation && (preparing || prepFailed) && <p role={prepFailed ? "alert" : "status"}>{preparationText(preparation, "精读")}</p>}
            {!preparing && !failure && !readyToOpen && !candidatePlan && prepare && <button type="button" disabled={busy} onClick={
              () => void run("重试准备", requestId => prepare.call(props.host, sourceId, requestId))
            }>{prepFailed ? "重试准备" : "准备精读"}</button>}
          </section>}
      </div>}
      {mounted.chat && !waiting && <div className="reading-mode-layer" hidden={mode !== "chat"}>
        <ConversationReader {...props} evidenceNavigation={evidenceNavigation} visible={props.visible !== false && mode === "chat"} />
      </div>}
      {hasBlog && mounted.blog && sourceId && <div className="reading-mode-layer" hidden={mode !== "blog"}>
        {props.renderBlog!(sourceId)}
      </div>}
    </div>
  </div>;
}
