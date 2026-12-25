import type { ChunkExplanationEvent, ChunkExplanationRecord, ChunkExplanationStart, RequestChunkExplanationInput } from "./chunk-explanation";
export * from "./chunk-explanation";
import type { ReadingDocument, ReadingOpening, ReadingViewBookmark, ValidatedAnswerEvidence } from "./source-document";
export * from "./source-document";
export type ReaderStatus = "empty" | "reading" | "completed";

export type ChunkPresentationStatus =
  | "source-ready"
  | "translation-required"
  | "presented";

export interface CursorReceipt {
  sourceId: string;
  planId: string;
  chunkId: string;
  readingRevision?: number;
}

export interface SourceAnchor {
  sourceLines: readonly [number, number];
  quote?: string;
}

export interface ReaderImage {
  src: string;
  caption: string;
}

export interface GlossaryTerm {
  source: string;
  translation: string;
}

export interface ReaderChunk {
  contentRevision?: string;
  explanation?: ChunkExplanationRecord | null;
  bundleVersion?: string;
  sourceId: string;
  planId: string;
  chunkId: string;
  index: number;
  total: number;
  sectionPath: readonly string[];
  sourceLines: readonly [number, number];
  /** Start of sourceMarkdown in canonical Markdown code points. */
  sourceOffset?: number;
  blockIds?: readonly string[];
  sourceMarkdown: string;
  translation: string | null;
  translationProjection?: { readingVersion: number; segments: readonly (MarkdownTextRange & { id: string; revised?: boolean })[] };
  images: readonly ReaderImage[];
  relevantGlossary: readonly GlossaryTerm[];
  presentationStatus: ChunkPresentationStatus;
}

export interface ReaderSource {
  sourceId: string;
  title: string;
  topicId: string | null;
}

export type BlogArtifactName = "reading_blog" | "html";
export type BlogRegenerationTarget = BlogArtifactName | "all";

export type BlogArtifactStatus =
  | "pending"
  | "generating"
  | "completed"
  | "failed";

/** One Blog Output: the Reading Blog and its single-file HTML page. */
export interface BlogStatus {
  attemptId?: string | null;
  sourceId: string;
  generated: boolean;
  artifacts: Record<BlogArtifactName, { status: BlogArtifactStatus; updatedAt: string | null }>;
  warnings: readonly string[];
  methodVersion: string | null;
  runStatus?: string | null;
  executing?: boolean;
  error?: { errorId: string; message: string } | null;
}

export type ReaderMessageRole = "user" | "assistant";

export interface VisualDisplayReport {
  sourceId: string;
  discussionId: string;
  bundleVersion: string;
  messageId: string;
  answerRevision: string;
  blockId: string;
  mode: "chart" | "table" | "flow" | "edges" | "error";
}

export interface ReaderMessage {
  visual?: unknown;
  illustrations?: readonly {after:string; revision:string; block: import("./chunk-explanation").ExplanationBlock}[];
  evidence?: readonly ValidatedAnswerEvidence[];
  answerRevision?: string;
  discussionId?: string | null;
  messageId: string;
  reference?: CursorReceipt | null;
  chunkId: string;
  role: ReaderMessageRole;
  content: string;
  sourceId?: string | null;
  sourceDeleted?: boolean;
}

export interface NotePlacement { sourceId: string; bundle: string; sourceLines: readonly [number, number] }
export type AnnotationLayer = "source" | "translation";
export interface SentenceQuote { exact: string; prefix: string; suffix: string }
export interface SentenceInput {
  layer: AnnotationLayer;
  range: { start: number; end: number };
  quote: SentenceQuote;
}
export interface SentenceLocator extends SentenceInput { planId: string; chunkId: string }
interface SelectedTextScope {
  planId: string;
  bundleVersion: string;
}
/** A half-open range of Unicode code points in the corresponding Markdown. */
export interface MarkdownTextRange { start: number; end: number }
interface OriginalTextSelection extends SelectedTextScope {
  layer: "source";
  ranges: readonly MarkdownTextRange[];
}
interface TranslatedTextSelection extends SelectedTextScope {
  layer: "translation";
  readingVersion: number;
  ranges: readonly (MarkdownTextRange & { segmentId: string })[];
}
export type SourceTextSelectionInput = OriginalTextSelection | TranslatedTextSelection;
export type SourceTextSelection = { chunkIds: readonly string[] } & (
  OriginalTextSelection | (Omit<TranslatedTextSelection, "ranges"> & {
    ranges: readonly (MarkdownTextRange & { segmentId: string; quote?: string })[];
    chunkRanges: readonly { chunkId: string; ranges: readonly MarkdownTextRange[] }[];
  })
);
export interface ReadingHighlight extends SentenceLocator {
  highlightId: string; sourceId: string; revision: number; bundle: string;
  sourceLines: readonly [number, number]; deleted: boolean; canUndo: boolean; sourceUpdated: boolean;
}
export interface CreateHighlightInput extends SentenceInput {
  sourceId: string; requestId: string; chunk: { planId: string; chunkId: string };
  readingVersion?: number;
}
export interface HighlightOperation {
  sourceId: string; status: "saved" | "changed" | "conflict";
  operation?: "delete" | "undo"; highlight?: ReadingHighlight; current?: ReadingHighlight;
}

export interface SourceNote {
  noteId: string;
  sourceId: string;
  revision: number;
  content: string;
  kind: "example" | "conclusion" | "question" | "thought" | "concept";
  origin: "user" | "dialogue";
  evidenceRole: "source_claim" | "explanation" | "unresolved_question";
  bundle: string;
  anchor: { sourceId: string; bundle: string; sourceLines: readonly [number, number]; quote?: string } | null;
  placement?: NotePlacement | null;
  sentence?: SentenceLocator | null;
  selection?: SourceTextSelection;
  referenceStatus: "current" | "historical" | "unavailable";
  sourceUpdated: boolean;
  deleted: boolean;
  canUndo: boolean;
}

/** Sentence Reading Notes retain their quoted text in every plain text consumer. */
export function sentenceNoteText(note: SourceNote): string {
  return note.sentence ? `「${note.sentence.quote.exact}」\n${note.content}` : note.content;
}

export interface ReadingProgressEntry {
  progress_id: string;
  trigger_request_id: string;
  source_id: string;
  bundle: string;
  plan_id: string;
  chunk_id: string;
  reading_pass: number;
  operation: "continue" | "finish";
  status: "pending" | "generating" | "saved" | "failed" | "interrupted" | "deleted";
  revision: number;
  fact: string;
  topic: string | null;
  user_understanding: string | null;
  deleted: boolean;
  error: string | null;
}

export interface SourceNoteOperation {
  sourceId: string;
  status: "saved" | "changed" | "conflict";
  operation?: "edit" | "delete" | "undo";
  note?: SourceNote;
  current?: SourceNote;
  attemptedContent?: string | null;
}
export type SourceNoteRequestResult = SourceNoteOperation | { status: "saved"; note: SourceNote } | { status: "cancelled" };

export interface ReadingStructureNode {
  id: string;
  parentId: string | null;
  title: string;
  description: string;
  sourceLines: readonly [number, number];
}

export interface ArticleOverview {
  sourceId: string; title: string; status: "missing" | "running" | "ready" | "failed" | "interrupted" | "cancelled" | "stale";
  planId?: string; bundle?: string; chunksRevision?: string; version?: string; revision?: string;
  error?: string | null; guide?: string; structure?: readonly ReadingStructureNode[]; chunkNodes?: readonly string[];
}

export type TaskPhase = "running" | "approval" | "needs_action" | "error";

export interface ActiveStatusItem {
  id: string;
  kind: "chat" | "preparation" | "blog" | "ingestion" | "batch" | "progress" | "opening";
  targetId: string;
  attemptId: string;
  sourceId?: string | null;
  sourceTitle?: string | null;
  status: string;
  phase: TaskPhase;
  label: string;
  stage?: string | null;
  percent?: number | null;
  error?: string | null;
  retryable?: boolean;
  cancellable?: boolean;
  dismissed?: boolean;
}

export interface ReadingWindow {
  answerVisualsEnabled?: boolean;
  readingVersion?: number | null;
  sourceBundleVersion?: string | null;
  sourceGeneration?: number;
  articleOverview?: ArticleOverview;
  structure?: readonly ReadingStructureNode[];
  structureIntro?: boolean;
  workspace?: { workspaceId: string; instanceId: string; path: string };
  workItems?: readonly ActiveStatusItem[];
  taskInbox?: readonly IngestionItem[];
  taskBatches?: readonly ProcessingBatch[];
  clearableStatusTokens?: readonly string[];
  configuration?: BackendConfigurationState;
  clearBusySources?: readonly string[];
  reviewChunk?: ReaderChunk | null;
  readingUnavailable?: string;
  unavailableReferences?: readonly { sourceId: string; planId: string; chunkId: string; reason: string }[];
  readingRevision?: number;
  readingOperation?: { operation: string; source_id: string; run_id?: string; status?: string;
    plan_id?: string; previous_chunk_id?: string | null; chunk_id?: string | null; reading_revision?: number } | null;
  preparations?: Readonly<Record<string, ReadingPreparation>>;
  unifiedPreparation?: boolean;
  outline?: readonly { chunkId: string; index: number; sectionPath: readonly string[]; nodeId?: string }[];
  revision?: number;
  sessionId?: string;
  discussionId?: string;
  discussionReadingVersion?: number;
  discussions?: readonly { discussionId: string; sourceId: string }[];
  sessionFresh?: boolean;
  readingStarted?: boolean;
  resetVersion?: number;
  /** Source note/highlight clear generation, including a clear that preserves the reading cursor. */
  noteClearVersion?: number;
  /** Persistent frontier, also available when a fresh session hides its cards. */
  navigationCurrent?: ReaderChunk | null;
  timeline?: readonly ({ kind: "reading"; chunk: ReaderChunk; eventId?: string } | { kind: "message"; messageId: string })[];
  status: ReaderStatus;
  source: ReaderSource;
  /** Images bound to the current Source, including figures in unread Chunks. */
  figures?: readonly ReaderImage[];
  figureGroups?: readonly { number: string; caption: string; members: readonly string[]; preview: string; full: string }[];
  current: ReaderChunk | null;
  /** Complete ordered Reading Chunks before `current`; the Reader UI does not cache a second history. */
  history: readonly ReaderChunk[];
  conversation: readonly ReaderMessage[];
  agent?: ReaderAgentState;
  /** Blog Output projection per Source id; absent when the Host has no blog surface. */
  blog?: Readonly<Record<string, BlogStatus>>;
  sourceNotes?: readonly SourceNote[];
  sourceHighlights?: readonly ReadingHighlight[];
  highlightOperation?: HighlightOperation | null;
  readingProgress?: readonly ReadingProgressEntry[];
  progressOperation?: { status: "saved" | "changed" | "conflict"; entry?: ReadingProgressEntry; current?: ReadingProgressEntry; attempted_content?: string | null } | null;
  noteFeedback?: { sourceId: string; status: "saved" | "failed" } | null;
  noteOperation?: SourceNoteOperation | null;
}

export interface ReadingPreparationDiagnostic {
  stage: string;
  source_id: string;
  bundle: string;
  reading_version: number;
  chunk_id?: string | null;
  segment_id?: string | null;
  source_lines?: readonly [number, number] | null;
  category: string;
  severity: "blocking" | "advisory" | "source_issues";
  attempts: number;
  remaining?: number;
  disposition: string;
  message: string;
}

export interface ReadingPreparation {
  reading_version?: number;
  diagnostics?: readonly ReadingPreparationDiagnostic[];
  resumable?: boolean | null;
  context_batch?: { completed: number; total: number };
  check_batch?: { completed: number; total: number };
  document_batch?: {
    index: number;
    total: number;
    completed: number;
    source_lines: [number, number];
    action: "generate" | "saved" | "retry" | "failed";
    retry_count?: number;
    message?: string;
    last_progress_at: string;
  };
  attempt?: string;
  dismissed?: boolean;
  timed_out?: boolean;
  source_id: string;
  status: "running" | "ready" | "failed" | "cancelled" | "interrupted" | "bundle_changed" | "commit_conflict";
  step: string;
  total: number;
  completed: number;
  ready: boolean;
  error: string | null;
  plan_id: string | null;
  glossary_revision?: string | null;
  selected_plan_id?: string | null;
  selected_ready?: boolean;
  candidate?: boolean;
}

export interface ReaderApproval {
  id: string;
  status?: "expired";
  title: string;
  detail: string;
  kind: "approval" | "continue" | "input";
  choices: readonly string[];
  questions: readonly { id: string; question: string; options?: readonly { label: string; description: string }[] }[];
}

export interface ReaderAgentState {
  backend?: string | null;
  backends?: readonly BackendDescriptor[];
  run: null | {
    runId: string;
    sourceId?: string | null;
    status: "running" | "approval" | "stopping" | "completed" | "failed" | "interrupted";
    error: string | null;
    backendVerification?: "checking" | "passed" | "failed";
    pendingMessageId?: string;
    progress?: { label: string; startedAt: number; stageStartedAt?: number; updatedAt: number; finishedAt?: number };
    /** Numeric phase timestamps only; no source text, model reasoning, or credentials. */
    phaseTiming?: { sentAt?: number; sessionStart?: number; sessionReady?: number;
      summaryStart?: number; summaryEnd?: number; answerSubmitted?: number;
      turnStarted?: number; firstOutput?: number; completed?: number;
      summaryBatches?: number; summaryInputChars?: number };
    approvals: readonly ReaderApproval[];
    activity: readonly { id: string; title: string; status: string; detail: string }[];
  };
  catalog: {
    sources: readonly { sourceId: string; title: string }[];
    topics: readonly { topicId: string; title: string }[];
  };
}

export interface ReaderApprovalResponse {
  approvalId: string;
  decision?: string;
  answers?: Record<string, { answers: string[] }>;
}

export interface ReaderAttachment { attachmentId: string; name: string }

export type ReaderNoteKind = "thought" | "emphasis" | "question" | "clarification";
export type ReaderNoteOrigin = "user" | "dialogue";

export interface ReaderNoteDraft {
  kind: ReaderNoteKind;
  origin: ReaderNoteOrigin;
  content: string;
  anchor?: SourceAnchor;
}

export interface ContinueReadingInput {
  /** Enter the first body chunk; does not advance or log reading progress. */
  beginBody?: boolean;
  sessionId?: string;
  receipt: CursorReceipt;
  requestId?: string;
  pendingNotes?: readonly ReaderNoteDraft[];
}

export interface FinishReadingInput {
  sessionId?: string;
  receipt: CursorReceipt;
  requestId?: string;
}

export interface RereadReadingInput {
  sessionId?: string;
  receipt: { sourceId: string; planId: string; chunkId: string | null; readingRevision: number };
  requestId?: string;
}

export interface SendReaderMessageInput {
  readingVersion?: number;
  sessionId?: string;
  discussionId?: string;
  receipt: CursorReceipt | null;
  content: string;
  sourceId?: string;
  requestId?: string;
  attachmentIds?: readonly string[];
}

export type ReaderFailureCode =
  | "highlight_overlap"
  | "note_sentence_overlap"
  | "highlight_bundle_changed"
  | "highlight_invalid"
  | "highlight_request_conflict"
  | "highlight_not_found"
  | "note_sentence_invalid"
  | "note_selection_invalid"
  | "note_bundle_changed"
  | "cursor-changed"
  | "invalid-request"
  | "invalid-response"
  | "unavailable"
  | "unknown";

export interface ReaderFailure {
  code: ReaderFailureCode;
  message: string;
  retryable: boolean;
}

export type ReaderHostResult<T> =
  | { ok: true; value: T }
  | { ok: false; error: ReaderFailure };

export interface LibraryTopic {
  topicId: string;
  title: string;
  sourceIds: readonly string[];
}

export interface IngestionTarget { topicTitle?: string; topicId?: string }
export interface TransferProgress {
  stage: "upload" | "download" | "pdf" | "model" | "title" | "extract" | "images" | "stage";
  completed: number;
  total: number;
}

export type IngestionStatus =
  | "awaiting_confirmation"
  | "confirmed"
  | "processing"
  | "status_check_required"
  | "retry_waiting"
  | "failed"
  | "commit_conflict"
  | "topic_attachment_pending"
  | "cancelled"
  | "interrupted"
  | "completed";

export interface SourceDeletionImpact {
  sourceId: string; title: string; topics: readonly LibraryTopic[];
  assets: { bundle: boolean; blog: boolean; notes: boolean; plans: number; progress: boolean };
}

export interface ProcessingBatch {
  dismissed?: boolean;
  phase?: TaskPhase;
  attemptId?: string;
  batchId: string;
  topicId: string | null;
  status: "confirmed" | "running" | "paused" | "completed" | "partial";
  error: { error_id: string; message: string } | null;
  executing?: boolean;
  items: readonly {
    dismissed?: boolean;
    phase?: TaskPhase;
    attemptId?: string;
    sourceTitle?: string | null;
    itemId: string; fileName: string; sourceId: string | null;
    status: "queued" | "processing" | "completed" | "failed" | "cancelled" | "partial" | "deleted";
    ingestionStatus: string; blog: BlogStatus | null;
    error: { error_id: string; message: string; diagnostics?: readonly ReadingPreparationDiagnostic[] } | null;
    remoteReference?: boolean;
    parserBackend?: "local-mineru" | "cloud";
    selectionReason?: string;
    parserProgress?: { status?: string; [key: string]: unknown };
    resubmitRisk?: { choice_id: string } | null;
  }[];
}

export interface IngestionItem {
  dismissed?: boolean;
  phase?: TaskPhase;
  attemptId?: string;
  sourceTitle?: string | null;
  itemId: string;
  fileName: string;
  status: IngestionStatus;
  topicTitle: string | null;
  topicId: string | null;
  sourceId: string | null;
  documentStatus: string;
  topicStatus: string;
  services?: readonly string[];
  confirmation?: { services: readonly string[]; purpose: string; scope: string } | null;
  /** Staging returned this unfinished task for the same original instead of a new one. */
  duplicate?: boolean;
  /** A persisted remote task reference exists for the unfinished parse step. */
  remoteReference?: boolean;
  parserBackend?: "local-mineru" | "cloud";
  selectionReason?: string;
  parserProgress?: { status?: string; [key: string]: unknown };
  /** The risk choice bound to the current acceptance-unknown state, if any. */
  resubmitRisk?: { choiceId: string } | null;
  error?: { errorId: string; message: string };
  topicError?: { errorId: string; message: string };
}

export interface LibrarySource {
  /** Library card heading; does not change immutable Source ID or short name. */
  displayTitle?: string | null;
  shortName?: string;
  format?: "PDF" | "HTML" | "Markdown";
  publishedAt?: string | null;
  venue?: string | null;
  uploader?: string | null;
  preparation?: { ready: boolean; completed: number; total: number } | null;
  readingStatus?: "unplanned" | "ready" | "reading" | "completed";
  sourceId: string;
  title: string;
  kind: "paper" | "article";
  parseStatus: "ready" | "invalid";
  error: string | null;
  progress: { completed: number; total: number; planId: string | null; chunkId: string | null };
  /** Total saved Notes across this Source's Plans; records have no timestamps. */
  noteCount: number;
  topicIds: readonly string[];
}

export interface CreateSourceNoteInput {
  sourceId: string;
  readingVersion?: number;
  requestId: string;
  content: string;
  kind: "thought" | "conclusion" | "question";
  origin: "user" | "dialogue";
  chunk?: { planId: string; chunkId: string };
  quote?: string;
  sentence?: SentenceInput;
  selection?: SourceTextSelectionInput;
}

export type WorkbenchSourceSelection = { workbenchId: string; generation: number };

export interface ReadingVersion {
  readingVersion: number;
  selected: boolean;
  ready: boolean;
  backedUpAt: number | null;
}

export interface ReaderHost {
  getSourceDocument?(sourceId: string): Promise<ReaderHostResult<ReadingDocument>>;
  saveReadingViewBookmark?(sourceId: string, bookmark: ReadingViewBookmark): void;
  getSourceOpening?(sourceId: string, prepare?: boolean, readingVersion?: number): Promise<ReaderHostResult<ReadingOpening>>;
  createHighlight?(input: CreateHighlightInput): Promise<ReaderHostResult<ReadingWindow>>;
  changeHighlight?(sourceId: string, highlightId: string, operation: "delete" | "undo", expectedRevision: number,
    requestId: string, readingVersion?: number): Promise<ReaderHostResult<ReadingWindow>>;
  highlightRequestResult?(sourceId: string, requestId: string, readingVersion?: number): Promise<ReaderHostResult<HighlightOperation | { status: "cancelled" } | null>>;
  createSourceNote?(input: CreateSourceNoteInput): Promise<ReaderHostResult<ReadingWindow>>;
  clearFinishedStatuses?(requestId: string, clearableStatusTokens: readonly string[]): Promise<ReaderHostResult<ReadingWindow>>;
  listTopics?(): Promise<ReaderHostResult<readonly LibraryTopic[]>>;
  listSources?(): Promise<ReaderHostResult<readonly LibrarySource[]>>;
  listInbox?(): Promise<ReaderHostResult<readonly IngestionItem[]>>;
  listBatches?(): Promise<ReaderHostResult<readonly ProcessingBatch[]>>;
  createTopic?(title: string): Promise<ReaderHostResult<unknown>>;
  manageTopic?(topicId: string, action: "rename" | "delete" | "attach" | "detach" | "reorder", input: { title?: string; sourceId?: string; sourceIds?: readonly string[] }): Promise<ReaderHostResult<unknown>>;
  renameSource?(sourceId: string, title: string): Promise<ReaderHostResult<unknown>>;
  deletionImpact?(sourceId: string): Promise<ReaderHostResult<SourceDeletionImpact>>;
  startBatch?(itemIds: readonly string[], requestId: string, generateBlog?: boolean): Promise<ReaderHostResult<ProcessingBatch>>;
  controlBatch?(batchId: string, action: "stop" | "continue" | "cancel-item" | "remove-item" | "retry-item" | "resubmit-item", requestId: string, itemId?: string, riskChoiceId?: string): Promise<ReaderHostResult<ProcessingBatch>>;
  stageLink?(url: string, target: IngestionTarget, signal?: AbortSignal, onProgress?: (value: TransferProgress) => void): Promise<ReaderHostResult<IngestionItem>>;
  stageIngestion?(file: File, target: IngestionTarget, signal?: AbortSignal, onProgress?: (value: TransferProgress) => void): Promise<ReaderHostResult<IngestionItem>>;
  /** `generateBlog` is the Inbox checkbox: one confirmation, one authorized follow-up. */
  confirmIngestion?(itemId: string, generateBlog?: boolean): Promise<ReaderHostResult<IngestionItem>>;
  startIngestion?(itemId: string, requestId: string): Promise<ReaderHostResult<IngestionItem>>;
  blogStatus?(sourceId: string): Promise<ReaderHostResult<BlogStatus>>;
  generateBlog?(sourceId: string, requestId: string): Promise<ReaderHostResult<BlogStatus>>;
  regenerateBlog?(sourceId: string, requestId: string, artifact: BlogRegenerationTarget): Promise<ReaderHostResult<BlogStatus>>;
  cancelBlog?(sourceId: string): Promise<ReaderHostResult<BlogStatus>>;
  blogUrl?(sourceId: string): string;
  processIngestion?(itemId: string, requestId: string): Promise<ReaderHostResult<IngestionItem>>;
  continueIngestion?(itemId: string, requestId: string): Promise<ReaderHostResult<IngestionItem>>;
  /** Explicit resubmission after the user accepted the duplicate-parsing risk. */
  resubmitIngestion?(itemId: string, requestId: string, riskChoiceId: string): Promise<ReaderHostResult<IngestionItem>>;
  cancelIngestion?(itemId: string): Promise<ReaderHostResult<IngestionItem>>;
  sourceOriginalUrl?(sourceId: string, bundleVersion?: string): string;
  sourceContentUrl?(sourceId: string): string;
  deleteSource?(sourceId: string): Promise<ReaderHostResult<ReadingWindow>>;
  saveSourceDetails?(sourceId: string, title: string, topicIds: readonly string[], requestId: string, displayTitle?: string): Promise<ReaderHostResult<ReadingWindow>>;
  clearSource?(sourceId: string, requestId: string): Promise<ReaderHostResult<ReadingWindow>>;
  resetSourceReading?(sourceId: string, requestId: string, readingVersion?: number): Promise<ReaderHostResult<ReadingWindow>>;
  listReadingVersions?(sourceId: string): Promise<ReaderHostResult<readonly ReadingVersion[]>>;
  switchReadingVersion?(sourceId: string, readingVersion: number): Promise<ReaderHostResult<ReadingWindow>>;
  replanSource?(sourceId: string, requestId?: string): Promise<ReaderHostResult<ReadingWindow>>;
  rereadSource?(sourceId: string): Promise<ReaderHostResult<ReadingWindow>>;
  getArticleOverview?(sourceId: string): Promise<ReaderHostResult<ArticleOverview>>;
  prepareArticleOverview?(sourceId: string, requestId: string): Promise<ReaderHostResult<ArticleOverview>>;
  /** Restore only reopens ready reading for the currently selected Source. */
  openSource?(sourceId: string, requestId?: string, options?: { restore?: boolean }): Promise<ReaderHostResult<ReadingWindow>>;
  activateReadingCandidate?(sourceId: string, planId: string, readingRevision: number, requestId: string): Promise<ReaderHostResult<ReadingWindow>>;
  dismissPreparation?(sourceId: string, attempt: string): Promise<ReaderHostResult<ReadingWindow>>;
  resumePreparation?(sourceId: string, requestId: string): Promise<ReaderHostResult<ReadingWindow>>;
  cancelPreparation?(sourceId: string): Promise<ReaderHostResult<ReadingWindow>>;
  requestChunkExplanation?(sourceId: string, input: RequestChunkExplanationInput): Promise<ReaderHostResult<ChunkExplanationStart>>;
  cancelChunkExplanation?(sourceId: string, taskId: string): Promise<void>;
  acknowledgeVisual?(input: VisualDisplayReport): Promise<ReaderHostResult<ReadingWindow>>;
  selectDiscussionSource?(sourceId: string, discussionId?: string, selection?: WorkbenchSourceSelection): Promise<ReaderHostResult<ReadingWindow>>;
  changeSourceNote?(sourceId: string, noteId: string, operation: "edit" | "delete" | "undo",
    expectedRevision: number, requestId: string, content?: string, readingVersion?: number): Promise<ReaderHostResult<ReadingWindow>>;
  sourceNoteRequestResult?(sourceId: string, requestId: string, readingVersion?: number): Promise<ReaderHostResult<SourceNoteRequestResult | null>>;
  retryReadingProgress?(progressId: string, requestId: string): Promise<ReaderHostResult<ReadingWindow>>;
  cancelReadingProgress?(progressId: string): Promise<ReaderHostResult<ReadingWindow>>;
  changeReadingProgress?(progressId: string, operation: "edit" | "delete", expectedRevision: number,
    requestId: string, content?: string): Promise<ReaderHostResult<ReadingWindow>>;
  backendSetup?(action: BackendSetupAction, input: BackendSetupInput): Promise<ReaderHostResult<BackendSetupResult>>;
  saveBackendConfiguration?(input: BackendSetupInput): Promise<ReaderHostResult<ReadingWindow>>;
  refreshBackendConfiguration?(): Promise<ReaderHostResult<ReadingWindow>>;
  selectBackend?(backend: string, sessionId: string): Promise<ReaderHostResult<ReadingWindow>>;
  newSession?(sessionId: string): Promise<ReaderHostResult<ReadingWindow>>;
  resumeReading?(sessionId: string): Promise<ReaderHostResult<ReadingWindow>>;
  subscribe?(listener: (result: ReaderHostResult<ReadingWindow>) => void, onChunkExplanation?: (event: ChunkExplanationEvent) => void): () => void;
  stop?(): Promise<ReaderHostResult<ReadingWindow>>;
  approve?(input: ReaderApprovalResponse): Promise<ReaderHostResult<ReadingWindow>>;
  upload?(file: File): Promise<ReaderHostResult<ReaderAttachment>>;
  getReadingWindow(signal?: AbortSignal): Promise<ReaderHostResult<ReadingWindow>>;
  continueReading(
    input: ContinueReadingInput,
    signal?: AbortSignal,
  ): Promise<ReaderHostResult<ReadingWindow>>;
  finishReading?(input: FinishReadingInput): Promise<ReaderHostResult<ReadingWindow>>;
  rereadReading?(input: RereadReadingInput): Promise<ReaderHostResult<ReadingWindow>>;
  reviewChunk?(sourceId: string, planId: string, chunkId: string, requestId?: string): Promise<ReaderHostResult<ReadingWindow>>;
  readingRequestResult?(requestId: string): Promise<ReaderHostResult<ReadingWindow["readingOperation"]>>;
  sendMessage(
    input: SendReaderMessageInput,
    signal?: AbortSignal,
  ): Promise<ReaderHostResult<ReadingWindow>>;
}

export function cursorReceipt(window: ReadingWindow): CursorReceipt | null {
  const chunk = window.navigationCurrent ?? window.current;
  if (chunk === null) {
    return null;
  }
  return {
    sourceId: chunk.sourceId,
    planId: chunk.planId,
    chunkId: chunk.chunkId,
    ...(window.readingRevision === undefined ? {} : { readingRevision: window.readingRevision }),
  };
}

export function readerSuccess<T>(value: T): ReaderHostResult<T> {
  return { ok: true, value };
}

export function readerFailure(
  code: ReaderFailureCode,
  message: string,
  retryable = false,
): ReaderHostResult<never> {
  return { ok: false, error: { code, message, retryable } };
}

/** Stable request/session identifiers, including LAN HTTP where randomUUID is absent. */
export function createReaderId(): string {
  if (typeof globalThis.crypto.randomUUID === "function") return globalThis.crypto.randomUUID();
  // getRandomValues is also available outside secure contexts. Keep UUID v4
  // entropy and format; these IDs provide retry deduplication, not authentication.
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
export type BackendSetupAction = "inspect" | "prepare" | "account" | "login-start" | "login-status" | "login-cancel" | "check" | "models" | "rescan";
export interface BackendDescriptor {
  id: string;
  label: string;
  driver?: string;
  available?: boolean;
  runtimePath?: string | null;
  defaultModel?: string | null;
  installHint?: string;
  loginHint?: string;
  credentialEnv?: readonly string[];
  unavailableReason?: string | null;
  capabilities?: {
    authMode?: string;
    modelDiscovery?: string;
    mcpTransport?: string;
    streaming?: boolean;
    images?: boolean;
  };
}
export interface BackendConfiguration {
  backend: string;
  model: string | null;
  runtimePath: string | null;
  credentialFile: string | null;
}
export interface BackendConfigurationState {
  saved: BackendConfiguration | null;
  effective: BackendConfiguration | null;
  pending: boolean;
  busy: boolean;
  refreshBlocked: boolean;
  preferences?: Partial<Record<string, Partial<BackendConfiguration>>>;
  backends?: readonly BackendDescriptor[];
  backendErrors?: readonly { file: string; message: string }[];
  startupOverride?: boolean;
  startupError?: string | null;
  operationId?: string;
}
export interface BackendSetupInput {
  backend: string;
  runtimePath?: string | null;
  model?: string;
  credentialFile?: string;
  loginId?: string;
  requestId?: string;
  preferences?: Partial<Record<string, Pick<BackendSetupInput, 'model' | 'runtimePath' | 'credentialFile'>>>;
}
export interface BackendSetupResult {
  backend: string;
  runtimePath: string | null;
  status: string;
  message: string;
  authUrl?: string;
  loginId?: string;
  environmentId?: string;
  dependencyStatus?: string;
  checkedModel?: string;
  catalogStatus?: string;
  catalogMessage?: string;
  models?: string[];
  backends?: BackendConfigurationState["backends"];
  backendErrors?: BackendConfigurationState["backendErrors"];
}
export { validExplanationBlock } from "./explanation-validation";
