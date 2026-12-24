import type { ChunkExplanationEvent, ChunkExplanationStart, RequestChunkExplanationInput, ReadingDocument, ReadingOpening, ReadingViewBookmark } from "@focus/reader-contracts";
import { mergeText } from "./text-stream";
import { createReaderId, readerFailure, type CreateSourceNoteInput, type CreateHighlightInput, type HighlightOperation,
  type BackendSetupAction, type BackendSetupInput, type BackendSetupResult,
  type BlogRegenerationTarget,
  type BlogStatus,
  type LibrarySource,
  type IngestionItem,
  type ProcessingBatch,
  type SourceDeletionImpact,
  type IngestionTarget,
  type TransferProgress,
  type LibraryTopic,
  type ContinueReadingInput,
  type FinishReadingInput,
  type RereadReadingInput,
  type ReaderApprovalResponse,
  type ReaderAttachment,
  type ReaderFailureCode,
  type ReaderHost,
  type ReaderHostResult,
  type ReadingWindow,
  type ReadingVersion,
  type ArticleOverview,
  type SendReaderMessageInput,
  type SourceNoteRequestResult,
  type VisualDisplayReport,
  type WorkbenchSourceSelection,
} from "@focus/reader-contracts";

type Fetch = typeof fetch;

function fileProblem(file: File): ReaderHostResult<never> | undefined {
  const message = !file.size ? "文件为空，请选择完整的文件。"
    : file.size > 200 * 1024 * 1024 ? "文件超过 200 MB，请选择较小的文件。"
    : [...file.name].length > 180 ? "文件名超过 180 个字符，请缩短后上传。"
    : undefined;
  if (message) return { ok: false, error: { code: "invalid-request", message, retryable: false } };
}

function readingVersionQuery(readingVersion?: number) {
  return readingVersion === undefined ? "" : `?readingVersion=${readingVersion}`;
}

export interface HttpReaderHostOptions {
  baseUrl: string;
  fetch?: Fetch;
  instanceId?: string;
}

function isStringArray(value: unknown): value is readonly string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isReaderChunk(value: unknown): value is NonNullable<ReadingWindow["current"]> {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const chunk = value as Record<string, unknown>;
  return (
    typeof chunk.sourceId === "string" &&
    typeof chunk.planId === "string" &&
    (chunk.bundleVersion === undefined || typeof chunk.bundleVersion === "string") &&
    typeof chunk.chunkId === "string" &&
    typeof chunk.index === "number" &&
    typeof chunk.total === "number" &&
    isStringArray(chunk.sectionPath) &&
    (chunk.blockIds === undefined || isStringArray(chunk.blockIds)) &&
    Array.isArray(chunk.sourceLines) &&
    chunk.sourceLines.length === 2 &&
    chunk.sourceLines.every((line) => typeof line === "number") &&
    typeof chunk.sourceMarkdown === "string" &&
    (chunk.translation === null || typeof chunk.translation === "string") &&
    Array.isArray(chunk.images) &&
    Array.isArray(chunk.relevantGlossary) &&
    ["source-ready", "translation-required", "presented"].includes(String(chunk.presentationStatus))
  );
}

function isReadingWindow(value: unknown): value is ReadingWindow {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Partial<ReadingWindow>;
  return (
    (["empty", "reading", "completed"].includes(String(candidate.status))) &&
    (candidate.clearableStatusTokens === undefined || isStringArray(candidate.clearableStatusTokens)) &&
    typeof candidate.source === "object" &&
    candidate.source !== null &&
    typeof candidate.source.sourceId === "string" &&
    typeof candidate.source.title === "string" &&
    (candidate.source.topicId === null || typeof candidate.source.topicId === "string") &&
    (candidate.outline === undefined || (Array.isArray(candidate.outline) && candidate.outline.every(item =>
      item && typeof item.chunkId === "string" && typeof item.index === "number" && isStringArray(item.sectionPath)))) &&
    Array.isArray(candidate.history) &&
    candidate.history.every(isReaderChunk) &&
    Array.isArray(candidate.conversation) &&
    candidate.conversation.every(
      (message) =>
        typeof message === "object" &&
        message !== null &&
        typeof message.messageId === "string" &&
        typeof message.chunkId === "string" &&
        (message.role === "user" || message.role === "assistant") &&
        typeof message.content === "string",
    ) &&
    (candidate.current === null || isReaderChunk(candidate.current)) &&
    (((candidate.status === "completed" || candidate.status === "empty") && candidate.current === null) ||
      (candidate.status === "reading" && candidate.current !== null))
  );
}

function isFailureCode(value: unknown): value is ReaderFailureCode {
  return ["highlight_overlap", "note_sentence_overlap", "highlight_bundle_changed", "highlight_invalid", "highlight_request_conflict", "highlight_not_found", "note_sentence_invalid", "note_selection_invalid", "note_bundle_changed", "cursor-changed", "invalid-request", "invalid-response", "unavailable", "unknown"].includes(
    String(value),
  );
}

function decodeResult(value: unknown): ReaderHostResult<ReadingWindow> {
  if (typeof value !== "object" || value === null || !("ok" in value)) {
    return {
      ok: false,
      error: { code: "invalid-response", message: "The Focus host returned an invalid response.", retryable: false },
    };
  }
  const candidate = value as Record<string, unknown>;
  if (candidate.ok === true && isReadingWindow(candidate.value)) {
    const value = candidate.value;
    if (Array.isArray(value.taskInbox)) {
      const taskInbox = value.taskInbox.map(decodeIngestionItem);
      if (taskInbox.every(item => item !== null)) return { ok: true, value: { ...value, taskInbox } };
    } else {
      return { ok: true, value };
    }
  }
  if (candidate.ok === false && typeof candidate.error === "object" && candidate.error !== null) {
    const error = candidate.error as Record<string, unknown>;
    if (isFailureCode(error.code) && typeof error.message === "string" && typeof error.retryable === "boolean") {
      return {
        ok: false,
        error: { code: error.code, message: error.message, retryable: error.retryable },
      };
    }
  }
  return {
    ok: false,
    error: { code: "invalid-response", message: "The Focus host returned an invalid response.", retryable: false },
  };
}

function isRiskChoice(value: unknown): value is { choice_id: string } {
  return typeof value === "object" && value !== null && typeof (value as Record<string, unknown>).choice_id === "string";
}

function decodeIngestionItem(value: unknown): IngestionItem | null {
  if (value === null || typeof value !== "object") return null;
  const item = value as Record<string, unknown>;
  if (!(typeof item.item_id === "string" && typeof item.file_name === "string" &&
    typeof item.status === "string" && (item.topic_title === null || typeof item.topic_title === "string") &&
    (item.topic_id === null || typeof item.topic_id === "string") &&
    (item.source_id === null || typeof item.source_id === "string") &&
    typeof item.document_status === "string" && typeof item.topic_status === "string")) return null;
  const error = item.error as Record<string, unknown> | undefined;
  const topicError = item.topic_error as Record<string, unknown> | undefined;
  const title = item.sourceTitle ?? (item.link as Record<string, unknown> | null)?.title;
  return {
    itemId: item.item_id, fileName: item.file_name, status: item.status as IngestionItem["status"],
    ...(typeof item.dismissed === 'boolean' ? { dismissed: item.dismissed } : {}),
    ...(typeof item.attemptId === "string" ? { attemptId: item.attemptId } : {}),
    ...(["running", "approval", "needs_action", "error"].includes(String(item.phase)) ? { phase: item.phase as IngestionItem["phase"] } : {}),
    ...(typeof title === "string" ? { sourceTitle: title } : {}),
    topicTitle: item.topic_title as string | null, topicId: item.topic_id as string | null,
    sourceId: item.source_id as string | null, documentStatus: item.document_status,
    topicStatus: item.topic_status,
    services: isStringArray(item.services) ? item.services : undefined,
    confirmation: item.confirmation as IngestionItem["confirmation"],
    ...(item.duplicate === true ? { duplicate: true } : {}),
    ...(typeof item.remote_reference === "boolean" ? { remoteReference: item.remote_reference } : {}),
    ...(item.parser_backend === "local-mineru" || item.parser_backend === "cloud" ? { parserBackend: item.parser_backend } : {}),
    ...(typeof item.selection_reason === "string" ? { selectionReason: item.selection_reason } : {}),
    ...(item.parser_progress && typeof item.parser_progress === "object" ? { parserProgress: item.parser_progress as IngestionItem["parserProgress"] } : {}),
    ...(isRiskChoice(item.resubmit_risk) ? { resubmitRisk: { choiceId: item.resubmit_risk.choice_id } } : {}),
    ...(error && typeof error.message === "string" ? { error: { errorId: String(error.error_id), message: error.message } } : {}),
    ...(topicError && typeof topicError.message === "string" ? { topicError: { errorId: String(topicError.error_id), message: topicError.message } } : {}),
  };
}

function isBatch(value: unknown): value is ProcessingBatch {
  if (!value || typeof value !== "object") return false;
  const b = value as Record<string, unknown>;
  return typeof b.batchId === "string" && (b.topicId === null || typeof b.topicId === "string") &&
    ["confirmed", "running", "paused", "completed", "partial"].includes(String(b.status)) &&
    Array.isArray(b.items) && b.items.every(i => i && typeof i.itemId === "string" &&
      typeof i.fileName === "string" && (i.sourceId === null || typeof i.sourceId === "string") &&
      ["queued", "processing", "completed", "failed", "cancelled", "partial", "deleted"].includes(i.status));
}

export class HttpReaderHost implements ReaderHost {
  private readonly baseUrl: string;
  private readonly fetch: Fetch;
  private readonly instanceId?: string;
  private readonly pendingBookmarks = new Map<string, ReadingViewBookmark>();
  private readonly bookmarkWrites = new Map<string, Promise<void>>();
  private lastWindow?: ReadingWindow;

  constructor(options: HttpReaderHostOptions) {
    this.baseUrl = options.baseUrl.replace(/\/$/, "");
    const fetcher = options.fetch ?? globalThis.fetch.bind(globalThis);
    this.instanceId = options.instanceId;
    this.fetch = (input, init) => {
      if (!this.instanceId) return fetcher(input, init);
      const headers = new Headers(init?.headers);
      if (this.instanceId) headers.set('X-FOCUS-Instance', this.instanceId);
      return fetcher(input, { ...init, headers });
    };
  }

  async listTopics(): Promise<ReaderHostResult<readonly LibraryTopic[]>> {
    return this.libraryList<LibraryTopic>("/library/topics", item => typeof item.topicId === "string" && typeof item.title === "string" && isStringArray(item.sourceIds));
  }

  clearFinishedStatuses(requestId: string, clearableStatusTokens: readonly string[]): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request('/reader/status/clear', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ requestId, clearableStatusTokens }) });
  }

  listBatches(): Promise<ReaderHostResult<readonly ProcessingBatch[]>> {
    return this.libraryList<ProcessingBatch>("/library/batches", isBatch);
  }

  createTopic(title: string): Promise<ReaderHostResult<unknown>> {
    return this.managementRequest('/library/topics', { title });
  }
  manageTopic(topicId: string, action: 'rename' | 'delete' | 'attach' | 'detach' | 'reorder', input: { title?: string; sourceId?: string; sourceIds?: readonly string[] }): Promise<ReaderHostResult<unknown>> {
    return this.managementRequest(`/library/topics/${encodeURIComponent(topicId)}/${action}`, input);
  }
  renameSource(sourceId: string, title: string): Promise<ReaderHostResult<unknown>> {
    return this.managementRequest(`/library/sources/${encodeURIComponent(sourceId)}/title`, { title });
  }
  async deletionImpact(sourceId: string): Promise<ReaderHostResult<SourceDeletionImpact>> {
    try {
      const response = await this.fetch(this.baseUrl + `/library/sources/${encodeURIComponent(sourceId)}/deletion-impact`);
      const body = await response.json();
      if (body.ok === false) return body;
      if (body.ok && body.value?.sourceId === sourceId && Array.isArray(body.value.topics) && body.value.assets) return body;
      return { ok: false, error: { code: 'invalid-response', message: '删除摘要响应格式错误', retryable: false } };
    } catch {
      return { ok: false, error: { code: 'unavailable', message: '无法读取删除影响', retryable: true } };
    }
  }
  private async managementRequest(path: string, input: unknown): Promise<ReaderHostResult<unknown>> {
    try {
      const response = await this.fetch(this.baseUrl + path, {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(input),
      });
      const body = await response.json();
      if (body.ok === true || body.ok === false) return body;
      return { ok: false, error: { code: 'invalid-response', message: '管理响应格式错误', retryable: false } };
    } catch {
      return { ok: false, error: { code: 'unavailable', message: '无法连接知识库', retryable: true } };
    }
  }

  async startBatch(itemIds: readonly string[], requestId: string, generateBlog = true): Promise<ReaderHostResult<ProcessingBatch>> {
    return this.batchRequest('/library/batches', { itemIds, requestId, generateBlog, prepareReading: true });
  }

  controlBatch(batchId: string, action: Parameters<NonNullable<ReaderHost['controlBatch']>>[1], requestId: string, itemId?: string, riskChoiceId?: string): Promise<ReaderHostResult<ProcessingBatch>> {
    return this.batchRequest(`/library/batches/${encodeURIComponent(batchId)}/${action}`, { requestId, itemId, riskChoiceId });
  }

  private async batchRequest(path: string, payload: unknown): Promise<ReaderHostResult<ProcessingBatch>> {
    try {
      const response = await this.fetch(this.baseUrl + path, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload),
      });
      const body = await response.json();
      if (body.ok === false) return body;
      if (body.ok && isBatch(body.value)) return { ok: true, value: body.value };
      return { ok: false, error: { code: "invalid-response", message: "Invalid batch response", retryable: false } };
    } catch {
      return { ok: false, error: { code: "unavailable", message: "无法连接材料处理服务", retryable: true } };
    }
  }

  async listSources(): Promise<ReaderHostResult<readonly LibrarySource[]>> {
    return this.libraryList<LibrarySource>("/library/sources", item => {
      const progress = item.progress as LibrarySource["progress"] | undefined;
      return typeof item.sourceId === "string" && typeof item.title === "string" &&
        (item.displayTitle === undefined || item.displayTitle === null || typeof item.displayTitle === "string") &&
        ["paper", "article"].includes(String(item.kind)) && ["ready", "invalid"].includes(String(item.parseStatus)) &&
        (item.error === null || typeof item.error === "string") && typeof item.noteCount === "number" &&
        isStringArray(item.topicIds) && !!progress && typeof progress.completed === "number" && typeof progress.total === "number" &&
        (progress.planId === null || typeof progress.planId === "string") && (progress.chunkId === null || typeof progress.chunkId === "string");
    });
  }

  private async libraryList<T>(path: string, validate: (item: Record<string, unknown>) => boolean): Promise<ReaderHostResult<readonly T[]>> {
    try {
      const response = await this.fetch(`${this.baseUrl}${path}`);
      const body = await response.json();
      if (response.ok && body.ok === true && Array.isArray(body.value) && body.value.every((x: unknown) =>
        x !== null && typeof x === "object" && validate(x as Record<string, unknown>))) return { ok: true, value: body.value };
      return { ok: false, error: { code: "invalid-response", message: body.error?.message ?? "知识库响应格式错误", retryable: false } };
    } catch (e) { return { ok: false, error: { code: "unavailable", message: String(e), retryable: true } }; }
  }

  async listInbox(): Promise<ReaderHostResult<readonly IngestionItem[]>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/library/inbox`);
      const body = await response.json();
      const items = Array.isArray(body.value) ? body.value.map(decodeIngestionItem) : null;
      if (response.ok && body.ok === true && items !== null && items.every(Boolean)) return { ok: true, value: items as IngestionItem[] };
      return { ok: false, error: { code: "invalid-response", message: body.error?.message ?? "Inbox 响应格式错误", retryable: false } };
    } catch (e) { return { ok: false, error: { code: "unavailable", message: String(e), retryable: true } }; }
  }
  stageLink(url: string, target: IngestionTarget, signal?: AbortSignal, onProgress?: (value: TransferProgress) => void) {
    return this.transferRequest("/library/inbox/link", {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url, ...target }), signal,
    }, onProgress);
  }
  stageIngestion(file: File, target: IngestionTarget, signal?: AbortSignal, onProgress?: (value: TransferProgress) => void) {
    const problem = fileProblem(file);
    if (problem) return Promise.resolve(problem);
    const query = new URLSearchParams({ name: file.name });
    if (target.topicTitle) query.set("topic", target.topicTitle);
    if (target.topicId) query.set("topicId", target.topicId);
    return this.transferRequest(`/library/inbox?${query}`, { method: "POST", body: file, signal }, onProgress);
  }
  private async transferRequest(path: string, init: RequestInit, onProgress?: (value: TransferProgress) => void) {
    if (!onProgress) return this.ingestionRequest(path, init);
    const id = createReaderId();
    const headers = new Headers(init.headers);
    headers.set("X-FOCUS-Transfer", id);
    const polling = new AbortController();
    const poll = async () => {
      if (polling.signal.aborted || init.signal?.aborted) return;
      try {
        const response = await this.fetch(`${this.baseUrl}/library/inbox/transfer`, {
          headers: { "X-FOCUS-Transfer": id }, signal: polling.signal,
        });
        const body = await response.json();
        const value = body?.value;
        if (!polling.signal.aborted && !init.signal?.aborted && response.ok && body?.ok && value &&
            ["upload", "download", "pdf", "model", "title", "extract", "images", "stage"].includes(value.stage) &&
            Number.isSafeInteger(value.completed) && Number.isSafeInteger(value.total) &&
            value.completed >= 0 && value.completed <= value.total) onProgress(value);
      } catch { /* A missed progress update must never retry or cancel the upload. */ }
      if (!polling.signal.aborted && !init.signal?.aborted) timer = setTimeout(poll, 1500);
    };
    let timer = setTimeout(poll, 1000);
    try {
      return await this.ingestionRequest(path, { ...init, headers });
    } finally {
      clearTimeout(timer);
      polling.abort();
    }
  }
  confirmIngestion(itemId: string, generateBlog = false): Promise<ReaderHostResult<IngestionItem>> {
    return this.ingestionRequest(`/library/inbox/${encodeURIComponent(itemId)}/confirm`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ generateBlog }) });
  }
  startIngestion(itemId: string, requestId: string): Promise<ReaderHostResult<IngestionItem>> {
    return this.ingestionRequest(`/library/inbox/${encodeURIComponent(itemId)}/start`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }),
    });
  }
  blogStatus(sourceId: string): Promise<ReaderHostResult<BlogStatus>> {
    return this.blogRequest(`/library/sources/${encodeURIComponent(sourceId)}/blog`, { method: "GET" });
  }
  generateBlog(sourceId: string, requestId: string): Promise<ReaderHostResult<BlogStatus>> {
    return this.blogRequest(`/library/sources/${encodeURIComponent(sourceId)}/blog/generate`,
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }
  regenerateBlog(sourceId: string, requestId: string, artifact: BlogRegenerationTarget): Promise<ReaderHostResult<BlogStatus>> {
    return this.blogRequest(`/library/sources/${encodeURIComponent(sourceId)}/blog/regenerate`,
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId, artifact }) });
  }
  cancelBlog(sourceId: string): Promise<ReaderHostResult<BlogStatus>> {
    return this.blogRequest(`/library/sources/${encodeURIComponent(sourceId)}/blog/cancel`,
      { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  }
  blogUrl(sourceId: string): string {
    return `${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/blog/html${this.instanceId ? '?instance=' + this.instanceId : ''}`;
  }

  private async blogRequest(path: string, init: RequestInit): Promise<ReaderHostResult<BlogStatus>> {
    try {
      const response = await this.fetch(`${this.baseUrl}${path}`, init);
      const body = await response.json();
      const value = body?.value as Partial<BlogStatus> | undefined;
      if (response.ok && body.ok === true && value && typeof value.sourceId === "string" && typeof value.generated === "boolean" &&
        value.artifacts && typeof value.artifacts === "object" && Array.isArray(value.warnings)) {
        // The Host reports failures in the Core's snake_case shape; the contract is camelCase.
        const error = value.error as { error_id?: unknown; errorId?: unknown; message?: unknown } | null | undefined;
        const normalized = { ...value } as Record<string, unknown>;
        if (error && typeof error === "object") {
          normalized.error = {
            errorId: String(error.errorId ?? error.error_id ?? "blog_failed"),
            message: typeof error.message === "string" ? error.message : "博客生成失败",
          };
        }
        return { ok: true, value: normalized as unknown as BlogStatus };
      }
      return { ok: false, error: { code: "invalid-response", message: body?.error?.message ?? "博客状态响应格式错误", retryable: false } };
    } catch (e) { return { ok: false, error: { code: "unavailable", message: String(e), retryable: true } }; }
  }
  processIngestion(itemId: string, requestId: string): Promise<ReaderHostResult<IngestionItem>> {
    return this.ingestionRequest(`/library/inbox/${encodeURIComponent(itemId)}/process`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }
  continueIngestion(itemId: string, requestId: string): Promise<ReaderHostResult<IngestionItem>> {
    return this.ingestionRequest(`/library/inbox/${encodeURIComponent(itemId)}/continue`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }
  resubmitIngestion(itemId: string, requestId: string, riskChoiceId: string): Promise<ReaderHostResult<IngestionItem>> {
    return this.ingestionRequest(`/library/inbox/${encodeURIComponent(itemId)}/resubmit`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId, riskChoiceId }) });
  }
  cancelIngestion(itemId: string): Promise<ReaderHostResult<IngestionItem>> {
    return this.ingestionRequest(`/library/inbox/${encodeURIComponent(itemId)}/cancel`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  }
  private sourceResourceUrl(sourceId: string, resource: "original" | "content", bundleVersion?: string): string {
    const params = new URLSearchParams();
    if (this.instanceId) params.set("instance", this.instanceId);
    if (bundleVersion) params.set("bundle", bundleVersion);
    const query = params.toString();
    return `${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/${resource}${query ? `?${query}` : ""}`;
  }
  sourceOriginalUrl(sourceId: string, bundleVersion?: string): string {
    return this.sourceResourceUrl(sourceId, "original", bundleVersion);
  }
  sourceContentUrl(sourceId: string): string {
    return this.sourceResourceUrl(sourceId, "content");
  }
  deleteSource(sourceId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}`, { method: "DELETE" });
  }
  replanSource(sourceId: string, requestId = createReaderId()): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/replan`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }
  rereadSource(sourceId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/reread`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  }
  getSourceDocument(sourceId: string): Promise<ReaderHostResult<ReadingDocument>> {
    return this.sourceAsset<ReadingDocument>(sourceId, "document", false);
  }
  saveReadingViewBookmark(sourceId: string, bookmark: ReadingViewBookmark) {
    const key = `${sourceId}:${bookmark.readingVersion}`;
    this.pendingBookmarks.set(key, bookmark);
    if (this.bookmarkWrites.has(key)) return;
    const drain = async () => {
      let next: ReadingViewBookmark | undefined;
      while ((next = this.pendingBookmarks.get(key))) {
        this.pendingBookmarks.delete(key);
        try {
          await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/reading-bookmark`, {
            method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(next),
          });
        } catch { /* The browser retains the position locally when offline. */ }
      }
      this.bookmarkWrites.delete(key);
    };
    this.bookmarkWrites.set(key, Promise.resolve().then(drain));
  }
  getSourceOpening(sourceId: string, prepare = false, readingVersion?: number): Promise<ReaderHostResult<ReadingOpening>> {
    return this.sourceAsset<ReadingOpening>(sourceId, "opening", prepare, readingVersion);
  }
  private async sourceAsset<T>(sourceId: string, asset: string, prepare: boolean, readingVersion?: number): Promise<ReaderHostResult<T>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/${asset}${readingVersionQuery(readingVersion)}`, {
        method: prepare ? "POST" : "GET", headers: { "content-type": "application/json" },
        ...(prepare ? { body: "{}" } : {}), cache: "no-store",
      });
      const body = await response.json();
      if (response.ok && body.ok && body.value?.sourceId === sourceId && typeof body.value.bundleVersion === "string" &&
        (asset === "document" ? typeof body.value.markdown === "string" : ["missing", "running", "ready", "failed"].includes(body.value.status)))
        return { ok: true, value: body.value };
      throw new Error(body.error?.message ?? "文章响应无效");
    } catch (error) { return { ok: false, error: { code: "unavailable", message: String(error), retryable: true } }; }
  }

  getArticleOverview(sourceId: string): Promise<ReaderHostResult<ArticleOverview>> {
    return this.overviewRequest(sourceId, false);
  }
  prepareArticleOverview(sourceId: string, requestId: string): Promise<ReaderHostResult<ArticleOverview>> {
    return this.overviewRequest(sourceId, true, requestId);
  }
  private async overviewRequest(sourceId: string, prepare: boolean, requestId?: string): Promise<ReaderHostResult<ArticleOverview>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/overview`, {
        method: prepare ? "POST" : "GET", headers: { "content-type": "application/json" },
        ...(prepare ? { body: JSON.stringify({ requestId }) } : {}), cache: "no-store",
      });
      const body = await response.json();
      if (response.ok && body.ok && body.value?.sourceId === sourceId && typeof body.value.title === "string" &&
          ["missing", "running", "ready", "failed", "interrupted", "cancelled", "stale"].includes(body.value.status) &&
          (body.value.status !== "ready" || (typeof body.value.guide === "string" && Array.isArray(body.value.structure) && Array.isArray(body.value.chunkNodes))))
        return { ok: true, value: body.value };
      return { ok: false, error: { code: "unavailable", message: body.error?.message ?? "文章结构响应无效", retryable: true } };
    } catch (error) {
      return { ok: false, error: { code: "unavailable", message: String(error), retryable: true } };
    }
  }

  openSource(sourceId: string, requestId = createReaderId(), options?: { restore?: boolean }): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/open`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId, restore: options?.restore }) });
  }
  activateReadingCandidate(sourceId: string, planId: string, readingRevision: number, requestId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/activate`, { method: "POST",
      headers: { "content-type": "application/json" }, body: JSON.stringify({ planId, readingRevision, requestId }) });
  }

  dismissPreparation(sourceId: string, attempt: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/preparation/dismiss`,
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ attempt }) });
  }

  resumePreparation(sourceId: string, requestId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/preparation/resume`,
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }

  cancelPreparation(sourceId: string, requestId = createReaderId()): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/preparation/cancel`,
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }

  async requestChunkExplanation(sourceId: string, input: RequestChunkExplanationInput): Promise<ReaderHostResult<ChunkExplanationStart>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/chunk-explanation`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(input),
      });
      const body = await response.json();
      if (!response.ok || !body.ok) throw new Error(body.error?.message ?? "讲解请求失败");
      return { ok: true, value: body.value };
    } catch (error) { return readerFailure("unavailable", String(error), true); }
  }
  async cancelChunkExplanation(sourceId: string, taskId: string): Promise<void> {
    const response = await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/chunk-explanation/cancel`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ taskId }),
    });
    if (!response.ok) throw new Error("停止讲解失败");
  }

  acknowledgeVisual({ sourceId, ...input }: VisualDisplayReport): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/visual-displayed`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(input),
    });
  }

  selectDiscussionSource(sourceId: string, discussionId?: string, selection?: WorkbenchSourceSelection): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/discuss`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ discussionId, selection }) });
  }

  createSourceNote({ sourceId, ...input }: CreateSourceNoteInput): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/notes`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(input),
    });
  }

  createHighlight({ sourceId, ...input }: CreateHighlightInput): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/highlights`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(input),
    });
  }

  changeHighlight(sourceId: string, highlightId: string, operation: "delete" | "undo",
    expectedRevision: number, requestId: string, readingVersion?: number): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/highlights/${encodeURIComponent(highlightId)}/${operation}`,
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ expectedRevision, requestId, readingVersion }) });
  }

  async highlightRequestResult(sourceId: string, requestId: string, readingVersion?: number): Promise<ReaderHostResult<HighlightOperation | { status: "cancelled" } | null>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/highlights/requests/${encodeURIComponent(requestId)}${readingVersionQuery(readingVersion)}`, { method: "GET" });
      const body = await response.json();
      if (response.ok && body?.ok === true) return { ok: true, value: body.value && body.value.status !== "cancelled" ? { sourceId, ...body.value } : body.value ?? null };
      return { ok: false, error: { code: isFailureCode(body?.error?.code) ? body.error.code : "invalid-request", message: body?.error?.message ?? "标注请求结果不可用", retryable: false } };
    } catch (error) {
      return { ok: false, error: { code: "unavailable", message: String(error), retryable: true } };
    }
  }

  changeSourceNote(sourceId: string, noteId: string, operation: "edit" | "delete" | "undo",
    expectedRevision: number, requestId: string, content?: string, readingVersion?: number): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/notes/${encodeURIComponent(noteId)}/${operation}`,
      { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ expectedRevision, requestId, readingVersion, ...(content === undefined ? {} : { content }) }) });
  }

  async sourceNoteRequestResult(sourceId: string, requestId: string, readingVersion?: number): Promise<ReaderHostResult<SourceNoteRequestResult | null>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/library/sources/${encodeURIComponent(sourceId)}/notes/requests/${encodeURIComponent(requestId)}${readingVersionQuery(readingVersion)}`);
      const body = await response.json();
      if (response.ok && body?.ok === true) return { ok: true, value: body.value ?? null };
      return { ok: false, error: { code: "invalid-request", message: body?.error?.message ?? "笔记请求结果不可用", retryable: false } };
    } catch (error) {
      return { ok: false, error: { code: "unavailable", message: String(error), retryable: true } };
    }
  }

  getReadingWindow(signal?: AbortSignal): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/window", { method: "GET", signal });
  }

  continueReading(
    input: ContinueReadingInput,
    signal?: AbortSignal,
  ): Promise<ReaderHostResult<ReadingWindow>> {
    const base = this.lastWindow;
    const readingBase = base?.revision !== undefined && base.source.sourceId === input.receipt?.sourceId &&
      base.readingRevision === input.receipt?.readingRevision && (!input.sessionId || input.sessionId === base.sessionId)
      ? base : undefined;
    return this.request("/reader/continue", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...input, requestId: input.requestId ?? createReaderId(), readingWindowRevision: readingBase?.revision }),
      signal,
    }, readingBase);
  }

  finishReading(input: FinishReadingInput): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/finish", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...input, requestId: input.requestId ?? createReaderId() }) });
  }

  rereadReading(input: RereadReadingInput): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/reread", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...input, requestId: input.requestId ?? createReaderId() }) });
  }

  retryReadingProgress(progressId: string, requestId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/reader/progress/${encodeURIComponent(progressId)}/retry`, { method: "POST",
      headers: { "content-type": "application/json" }, body: JSON.stringify({ requestId }) });
  }

  cancelReadingProgress(progressId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/reader/progress/${encodeURIComponent(progressId)}/cancel`, { method: "POST",
      headers: { "content-type": "application/json" }, body: "{}" });
  }

  changeReadingProgress(progressId: string, operation: "edit" | "delete", expectedRevision: number,
    requestId: string, content?: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/reader/progress/${encodeURIComponent(progressId)}/${operation}`, { method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ expectedRevision, requestId, content }) });
  }

  reviewChunk(sourceId: string, planId: string, chunkId: string, requestId = createReaderId()): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request('/reader/review', { method: 'POST', body: JSON.stringify({ sourceId, planId, chunkId, requestId }) });
  }

  async readingRequestResult(requestId: string): Promise<ReaderHostResult<ReadingWindow["readingOperation"]>> {
    try {
      const response = await this.fetch(`${this.baseUrl}/reader/requests/${encodeURIComponent(requestId)}`);
      const body = await response.json();
      if (response.ok && body?.ok === true) return { ok: true, value: body.value ?? null };
      return { ok: false, error: { code: "invalid-request", message: body?.error?.message ?? "阅读请求结果不可用", retryable: false } };
    } catch (error) {
      return { ok: false, error: { code: "unavailable", message: String(error), retryable: true } };
    }
  }

  async sendMessage(
    input: SendReaderMessageInput,
    signal?: AbortSignal,
  ): Promise<ReaderHostResult<ReadingWindow>> {
    const initial = await this.request("/reader/messages", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...input, requestId: input.requestId ?? createReaderId() }),
      signal,
    });
    if (!initial.ok) return initial;
    const pending = initial.value.agent?.run;
    if (pending?.backendVerification !== "checking") return initial;
    // The Host continues the original request itself. Keep the composer draft until
    // the admitted message or the verification failure appears in its snapshot.
    const deadline = Date.now() + 90_000;
    while (!signal?.aborted && Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 250));
      const result = await this.getReadingWindow(signal);
      if (!result.ok) return result;
      if (pending.pendingMessageId && result.value.conversation.some(message => message.messageId === pending.pendingMessageId)) return result;
      const run = result.value.agent?.run;
      if (run?.runId !== pending.runId) break;
      if (run.backendVerification === "passed") return result;
      if (run.backendVerification === "failed" || run.status === "failed" || run.status === "interrupted") {
        return readerFailure("unavailable", run.error ?? "Backend 检测未完成，请重试。", true);
      }
    }
    return readerFailure("unavailable", "未能确认 Backend 检测结果，请重试。", true);
  }

  newSession(sessionId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/session", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ sessionId }) });
  }

  selectBackend(backend: string, sessionId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request('/reader/backend', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ backend, sessionId }) });
  }

  saveSourceDetails(sourceId: string, title: string, topicIds: readonly string[], requestId: string, displayTitle?: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/manage`, { method: "POST", body: JSON.stringify({ title, topicIds, requestId, displayTitle }) });
  }
  clearSource(sourceId: string, requestId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/clear`, {
      method: "POST", body: JSON.stringify({ requestId, confirmed: true, resetReading: true }),
    });
  }
  async resetSourceReading(sourceId: string, requestId: string, readingVersion?: number): Promise<ReaderHostResult<ReadingWindow>> {
    await Promise.all(Array.from(this.bookmarkWrites, ([key, pending]) => key.startsWith(`${sourceId}:`) ? pending : undefined));
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/reset-reading`, {
      method: "POST", body: JSON.stringify({ requestId, confirmed: true, readingVersion }),
    });
  }

  listReadingVersions(sourceId: string): Promise<ReaderHostResult<readonly ReadingVersion[]>> {
    return this.libraryList<ReadingVersion>(`/library/sources/${encodeURIComponent(sourceId)}/reading-versions`,
      item => Number.isSafeInteger(item.readingVersion) && typeof item.selected === "boolean" &&
        typeof item.ready === "boolean" && (item.backedUpAt === null || typeof item.backedUpAt === "number"));
  }

  async switchReadingVersion(sourceId: string, readingVersion: number): Promise<ReaderHostResult<ReadingWindow>> {
    await Promise.all(Array.from(this.bookmarkWrites, ([key, pending]) => key.startsWith(`${sourceId}:`) ? pending : undefined));
    return this.request(`/library/sources/${encodeURIComponent(sourceId)}/reading-versions/${readingVersion}/select`,
      { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  }

  saveBackendConfiguration(input: BackendSetupInput): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request('/reader/configuration', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(input) });
  }

  refreshBackendConfiguration(): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request('/reader/configuration/refresh', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' });
  }

  async backendSetup(action: BackendSetupAction, input: BackendSetupInput): Promise<ReaderHostResult<BackendSetupResult>> {
    try {
      const response = await this.fetch(this.baseUrl + '/reader/backend/setup', { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ ...input, action }) });
      const body = await response.json();
      if (body.ok === false) return body;
      const value = body.value;
      if (response.ok && body.ok === true && value && typeof value.backend === 'string' &&
          typeof value.status === 'string' && typeof value.message === 'string' &&
          (value.runtimePath === null || typeof value.runtimePath === 'string')) return { ok: true, value };
      return { ok: false, error: { code: 'invalid-response', message: '后端设置响应格式错误', retryable: false } };
    } catch {
      return { ok: false, error: { code: 'unavailable', message: '无法连接后端设置服务', retryable: true } };
    }
  }

  resumeReading(sessionId: string): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/resume", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ sessionId }) });
  }

  stop(): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/stop", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  }

  approve(input: ReaderApprovalResponse): Promise<ReaderHostResult<ReadingWindow>> {
    return this.request("/reader/approval", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(input) });
  }

  async upload(file: File): Promise<ReaderHostResult<ReaderAttachment>> {
    const problem = fileProblem(file);
    if (problem) return problem;
    try {
      const response = await this.fetch(`${this.baseUrl}/reader/upload?name=${encodeURIComponent(file.name)}`, {
        method: "POST", body: file,
      });
      const result = await response.json();
      if (result.ok && typeof result.value?.attachmentId === "string" && typeof result.value?.name === "string") return result;
      return { ok: false, error: { code: "invalid-request", message: result.error?.message ?? "上传失败", retryable: false } };
    } catch {
      return this.transferFailure();
    }
  }

  subscribe(listener: (result: ReaderHostResult<ReadingWindow>) => void, onChunkExplanation?: (event: ChunkExplanationEvent) => void): () => void {
    let current: ReadingWindow | null = null;
    let closed = false;
    let stream: EventSource;
    const connect = () => {
      current = null;
      stream = new EventSource(`${this.baseUrl}/reader/events${this.instanceId ? '?instance=' + this.instanceId : ''}`);
      const connection = stream;
      stream.addEventListener("workspace-changed", () => {
        if (closed || stream !== connection) return;
        closed = true; current = null; stream.close();
        listener({ ok: false, error: { code: "invalid-response", message: "工作区已切换，请重新载入。", retryable: false } });
      });
      stream.addEventListener("snapshot", (event) => {
        if (closed || stream !== connection) return;
        try {
          const result = this.boundResult(JSON.parse((event as MessageEvent).data));
          current = result.ok ? result.value : null;
          listener(result);
        } catch { listener({ ok: false, error: { code: "invalid-response", message: "任务状态流格式错误", retryable: true } }); }
      });
      stream.addEventListener("chunk-explanation", event => {
        if (closed || stream !== connection || !onChunkExplanation) return;
        try { onChunkExplanation(JSON.parse((event as MessageEvent).data)); }
        catch { /* Ignore a malformed explanation frame; keep the snapshot stream alive. */ }
      });
      stream.addEventListener("text", (event) => {
        if (closed || stream !== connection) return;
        try {
          if (!current) throw new Error("Missing baseline");
          current = mergeText(current, JSON.parse((event as MessageEvent).data));
          this.rememberWindow(current);
          listener({ ok: true, value: current });
        } catch {
          // A new connection always starts with a complete authoritative baseline.
          stream.close(); connect();
        }
      });
      stream.onerror = () => {
        if (closed || stream !== connection) return;
        listener({ ok: false, error: { code: "unavailable", message: "连接中断，正在恢复；后台任务可能仍在运行。", retryable: true } });
      };
    };
    connect();
    return () => { closed = true; stream.close(); };
  }

  private async request(path: string, init: RequestInit, readingBase?: ReadingWindow): Promise<ReaderHostResult<ReadingWindow>> {
    try {
      const response = await this.fetch(`${this.baseUrl}${path}`, init);
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        if (body?.ok === false) return decodeResult(body);
        return {
          ok: false,
          error: {
            code: "unavailable",
            message: `The Focus host request failed with HTTP ${response.status}.`,
            retryable: response.status >= 500,
          },
        };
      }
      const body = await response.json();
      const update = body?.ok === true ? body.value?.readingUpdate : undefined;
      if (update !== undefined && readingBase) {
        const next = update?.window;
        if (update?.baseRevision === readingBase.revision && isReadingWindow(next) &&
          typeof readingBase.revision === 'number' && typeof next.revision === 'number' && next.revision > readingBase.revision &&
          next.workspace?.instanceId === readingBase.workspace?.instanceId && next.sessionId === readingBase.sessionId &&
          next.source.sourceId === readingBase.source.sourceId && next.readingVersion === readingBase.readingVersion &&
          (next.readingOperation?.operation === 'start' || next.readingOperation?.operation === 'continue')) {
          const value = {
            ...readingBase, ...next,
            articleOverview: next.articleOverview, readingUnavailable: next.readingUnavailable,
            discussionReadingVersion: next.discussionReadingVersion, reviewChunk: undefined, progressOperation: undefined,
            agent: readingBase.agent && { ...readingBase.agent, run: null },
          };
          this.rememberWindow(value);
          return { ok: true, value };
        }
      }
      return this.boundResult(body);
    } catch (error) {
      if (init.signal?.aborted) {
        return {
          ok: false,
          error: { code: "unavailable", message: "The Focus host request was cancelled.", retryable: true },
        };
      }
      return {
        ok: false,
        error: {
          code: "unavailable",
          message: error instanceof Error ? error.message : "The Focus host is unavailable.",
          retryable: true,
        },
      };
    }
  }

  private boundResult(body: unknown): ReaderHostResult<ReadingWindow> {
    const result = decodeResult(body);
    if (this.instanceId && result.ok && result.value.workspace?.instanceId !== this.instanceId) {
      return { ok: false, error: { code: 'invalid-response', message: '工作区打开实例已改变，请重新载入。', retryable: false } };
    }
    if (result.ok) this.rememberWindow(result.value);
    return result;
  }

  private rememberWindow(window: ReadingWindow) {
    if (window.revision === undefined || (this.lastWindow?.revision ?? -1) > window.revision) return;
    this.lastWindow = window;
  }

  private async transferFailure(signal?: AbortSignal | null): Promise<ReaderHostResult<never>> {
    // A browser can lose an early rejection while it is still sending a large
    // file. Check the binding without replaying any part of the upload.
    if (this.instanceId && !signal?.aborted) {
      const probe = new AbortController();
      const cancel = () => probe.abort();
      const timer = setTimeout(cancel, 2000);
      signal?.addEventListener("abort", cancel, { once: true });
      try {
        const response = await this.fetch(`${this.baseUrl}/reader/workspace`, { signal: probe.signal });
        const body = await response.json();
        if (response.ok && body?.ok && (body.value?.bound === false ||
            (body.value?.workspace?.instanceId && body.value.workspace.instanceId !== this.instanceId))) {
          return { ok: false, error: { code: "invalid-request", message: "工作区已更换，请重新载入后检查任务。", retryable: false } };
        }
      } catch { /* The Host may also be offline. */ }
      finally {
        clearTimeout(timer);
        signal?.removeEventListener("abort", cancel);
      }
    }
    return { ok: false, error: { code: "unavailable",
      message: signal?.aborted ? "已取消上传。" : "上传连接中断，请检查服务和任务接收状态后重试。", retryable: true } };
  }

  private async ingestionRequest(path: string, init: RequestInit): Promise<ReaderHostResult<IngestionItem>> {
    try {
      const response = await this.fetch(`${this.baseUrl}${path}`, init);
      const body = await response.json();
      const item = decodeIngestionItem(body.value);
      if (response.ok && body.ok === true && item) return { ok: true, value: item };
      if (body?.ok === false && typeof body.error?.message === "string") return { ok: false, error: { code: isFailureCode(body.error.code) ? body.error.code : "unknown", message: body.error.message, retryable: body.error.retryable === true } };
      return { ok: false, error: { code: "invalid-response", message: "Inbox 响应格式错误", retryable: false } };
    } catch (error) {
      if (path === "/library/inbox/link" || path.startsWith("/library/inbox?")) return this.transferFailure(init.signal);
      return { ok: false, error: { code: "unavailable", message: String(error), retryable: true } };
    }
  }
}
