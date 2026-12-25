// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { readerSuccess, type ActiveStatusItem, type BlogArtifactName, type BlogStatus, type IngestionItem, type TransferProgress, type ProcessingBatch, type ReaderChunk, type ReaderHostResult, type ReaderHost, type ReadingDocument, type ReadingOpening, type ReadingPreparation, type ReadingWindow } from "@focus/reader-contracts";
import { WorkspaceApp } from "./WorkspaceApp";
const empty: ReadingWindow = { status: "empty", current: null, history: [], conversation: [], source: { sourceId: "", title: "", topicId: null }, sessionId: "s1",
  agent: { run: null, catalog: { sources: [], topics: [] }, backend: "codex", backends: [{ id: "codex", label: "Codex" }, { id: "deepseek", label: "DeepSeek" }] } };
function workItem(value: Pick<ActiveStatusItem, "kind" | "targetId" | "status" | "label" | "error">): ActiveStatusItem {
  const running = value.status === "running";
  return { ...value, id: `${value.kind}:${value.targetId}:test-attempt`, attemptId: "test-attempt", phase: running ? "running" : "error", cancellable: running };
}
function blogStatus(overrides: Partial<BlogStatus> = {}, artifacts: Partial<Record<BlogArtifactName, { status: BlogStatus["artifacts"]["html"]["status"]; updatedAt: string | null }>> = {}): BlogStatus {
  return {
    sourceId: "a-paper", generated: true, methodVersion: "article-blog-v1", runStatus: "completed",
    artifacts: { reading_blog: { status: "completed", updatedAt: "2026-09-24T00:00:00Z" }, html: { status: "completed", updatedAt: "2026-09-24T00:00:00Z" }, ...artifacts },
    warnings: [], error: null, ...overrides,
  };
}
function setup(initialInbox: readonly IngestionItem[] = [], initialWindow: ReadingWindow = empty, overrides: Partial<ReaderHost> = {}) {
  const staged: IngestionItem = { itemId: "item-1", fileName: "test.pdf", status: "awaiting_confirmation", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"] };
  const confirmed: IngestionItem = { ...staged, status: "confirmed", confirmation: { services: ["mineru"], purpose: "register source", scope: "ingestion" } };
  const processing: IngestionItem = { ...staged, status: "processing" };
  const cancelled: IngestionItem = { ...staged, status: "cancelled" };
  const host: ReaderHost = {
    getReadingWindow: vi.fn(async () => readerSuccess(initialWindow)), continueReading: vi.fn(async () => readerSuccess(empty)), sendMessage: vi.fn(async () => readerSuccess(empty)),
    listTopics: vi.fn(async () => readerSuccess([{ topicId: "topic", title: "编译", sourceIds: ["a-paper"] }])),
    listSources: vi.fn(async () => readerSuccess([{ sourceId: "a-paper", title: "A Paper", kind: "paper" as const, parseStatus: "ready" as const, error: null, noteCount: 2, topicIds: ["topic"], progress: { completed: 1, total: 4, planId: "plan-001", chunkId: "chunk-002" } }])),
    listInbox: vi.fn(async () => readerSuccess(initialInbox)), stageIngestion: vi.fn(async () => readerSuccess(staged)),
    listBatches: vi.fn(async () => readerSuccess([])),
    clearFinishedStatuses: vi.fn(async () => readerSuccess(empty)),
    startBatch: vi.fn(async () => readerSuccess({ batchId: "batch-1", topicId: "topic", status: "confirmed" as const, error: null, items: [] })),
    controlBatch: vi.fn(async () => readerSuccess({ batchId: "batch-1", topicId: "topic", status: "paused" as const, error: null, items: [] })),
    createTopic: vi.fn(async () => readerSuccess({})), manageTopic: vi.fn(async () => readerSuccess({})),
    deletionImpact: vi.fn(async id => readerSuccess({ sourceId: id, title: "A Paper", topics: [{ topicId: "topic", title: "编译", sourceIds: [id] }], assets: { bundle: true, blog: true, notes: true, plans: 1, progress: true } })),
    resetSourceReading: vi.fn(async () => readerSuccess(empty)),
    saveSourceDetails: vi.fn(async () => readerSuccess(empty)),
    renameSource: vi.fn(async () => readerSuccess({})),
    startIngestion: vi.fn(async () => readerSuccess(confirmed)),
    confirmIngestion: vi.fn(async () => readerSuccess(confirmed)),
    processIngestion: vi.fn(async () => readerSuccess(processing)), continueIngestion: vi.fn(async () => readerSuccess(processing)), cancelIngestion: vi.fn(async () => readerSuccess(cancelled)),
    resubmitIngestion: vi.fn(async () => readerSuccess(processing)),
    sourceOriginalUrl: id => `/library/sources/${id}/original`, sourceContentUrl: id => `/library/sources/${id}/content`,
    openSource: vi.fn(async () => readerSuccess(empty)), deleteSource: vi.fn(async () => readerSuccess(empty)), rereadSource: vi.fn(async () => readerSuccess(empty)),
    blogStatus: vi.fn(async () => readerSuccess(blogStatus({ generated: false }))),
    generateBlog: vi.fn(async () => readerSuccess(blogStatus({ runStatus: "running" }))),
    regenerateBlog: vi.fn(async () => readerSuccess(blogStatus())),
    cancelBlog: vi.fn(async () => readerSuccess(blogStatus({ runStatus: "cancelled" }))),
    blogUrl: (id: string) => `/library/sources/${id}/blog/html`,
  };
  Object.assign(host, overrides);
  return { host, ...render(<WorkspaceApp host={host} />) };
}
beforeEach(() => {
  const values = new Map<string, string>();
  Object.defineProperty(window, "localStorage", { configurable: true, value: {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    removeItem: (key: string) => values.delete(key),
    clear: () => values.clear(),
  } });
  history.replaceState(null, "", "/"); localStorage.clear();
  HTMLElement.prototype.scrollIntoView = vi.fn();
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
});

it("clears only the connection alert when the workspace stream recovers", async () => {
  let receive: (result: ReaderHostResult<ReadingWindow>) => void = () => {};
  const subscribe = vi.fn<NonNullable<ReaderHost["subscribe"]>>(listener => {
    receive = listener;
    return () => {};
  });
  setup([], empty, { subscribe });
  await screen.findByRole("heading", { name: "A Paper" });
  act(() => receive({ ok: false, error: { code: "unavailable", message: "网络连接已中断", retryable: true } }));
  expect(screen.getByRole("alert")).toHaveTextContent("网络连接已中断");
  act(() => receive(readerSuccess(empty)));
  expect(screen.queryByText("网络连接已中断")).not.toBeInTheDocument();
  expect(subscribe).toHaveBeenCalledTimes(1);
});

it("reloads the library after reconnecting without discarding a separate operation error", async () => {
  let receive!: (result: ReaderHostResult<ReadingWindow>) => void;
  const { host } = setup([], empty, {
    subscribe: listener => { receive = listener; return () => {}; },
    openSource: async () => ({ ok: false, error: { code: "invalid-request", message: "本地计划有冲突", retryable: false } }),
  });
  fireEvent.click(await screen.findByRole("button", { name: "继续阅读" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("本地计划有冲突");
  const sources = await host.listSources!();
  vi.mocked(host.listSources!).mockResolvedValueOnce({ ok: false, error: { code: "unavailable", message: "来源列表已断线", retryable: true } });
  act(() => receive(readerSuccess({ ...empty, revision: 2, readingRevision: 2 })));
  expect(await screen.findByText("来源列表已断线")).toBeVisible();
  vi.mocked(host.listSources!).mockResolvedValue(sources);
  act(() => receive(readerSuccess({ ...empty, revision: 2, readingRevision: 2 })));
  await waitFor(() => expect(screen.queryByText("来源列表已断线")).not.toBeInTheDocument());
  expect(screen.getByRole("alert")).toHaveTextContent("本地计划有冲突");
});

it("keeps rejected links editable and starts only a verified link in the selected topic", async () => {
  const item: IngestionItem = { itemId: "link1", fileName: "article.html", status: "awaiting_confirmation",
    topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["local-html"] };
  const stageLink = vi.fn().mockResolvedValueOnce({ ok: false, error: { message: "需要登录" } })
    .mockResolvedValueOnce(readerSuccess(item));
  const { host } = setup([], empty, { stageLink });
  fireEvent.click(await screen.findByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByRole("combobox", { name: "专题" }), { target: { value: "编译" } });
  const input = screen.getByPlaceholderText("粘贴 arXiv、文章或博客链接");
  fireEvent.change(input, { target: { value: "https://example.org/login" } });
  fireEvent.click(screen.getByRole("button", { name: "核验并导入" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("需要登录");
  expect(host.startBatch).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: "https://example.org/story" } });
  fireEvent.click(screen.getByRole("button", { name: "核验并导入" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["link1"], expect.any(String), true));
  expect(stageLink).toHaveBeenLastCalledWith("https://example.org/story", { topicTitle: "编译" }, expect.anything(), expect.any(Function));
  expect(host.stageIngestion).not.toHaveBeenCalled();
});

it("does not start a batch after cancelling a slow link check", async () => {
  let finish!: (value: ReaderHostResult<IngestionItem>) => void;
  const stageLink = vi.fn((_url: string, _target: unknown, _signal?: AbortSignal, _progress?: (value: TransferProgress) => void) =>
    new Promise<ReaderHostResult<IngestionItem>>(resolve => { finish = resolve; }));
  const { host } = setup([], empty, { stageLink });
  fireEvent.click(await screen.findByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByPlaceholderText("粘贴 arXiv、文章或博客链接"), { target: { value: "https://example.org/story" } });
  fireEvent.click(screen.getByRole("button", { name: "核验并导入" }));
  expect(screen.getByText("正在获取链接内容…")).toBeVisible();
  expect(screen.queryByText("核验链接中…")).toBeNull();
  act(() => stageLink.mock.calls[0][3]?.({ stage: "model", completed: 0, total: 0 }));
  expect(screen.getByText("模型正在核验正文和标题…")).toBeVisible();
  act(() => stageLink.mock.calls[0][3]?.({ stage: "images", completed: 2, total: 7 }));
  expect(screen.getByText("正在保存正文图片，已完成 2/7…")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(stageLink.mock.calls[0][2]?.aborted).toBe(true);
  await act(async () => finish(readerSuccess({ itemId: "late", fileName: "article.html", status: "awaiting_confirmation",
    topicTitle: null, topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["local-html"] })));
  expect(host.startBatch).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "上传" })).toBeEnabled();
});

it("cancels a slow file transfer and skips later files and automatic processing", async () => {
  let finish!: (result: ReaderHostResult<IngestionItem>) => void;
  const stageIngestion = vi.fn((_file: File, _target: unknown, _signal?: AbortSignal, _progress?: (value: TransferProgress) => void) =>
    new Promise<ReaderHostResult<IngestionItem>>(resolve => { finish = resolve; }));
  const { host } = setup([], empty, { stageIngestion });
  fireEvent.click(await screen.findByRole("button", { name: "上传" }));
  const files = ["first.pdf", "second.pdf"].map(name => new File(["%PDF"], name));
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files } });
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  expect(await screen.findByText(/正在上传第 1\/2 个文件/)).toBeVisible();
  act(() => stageIngestion.mock.calls[0][3]?.({ stage: "upload", completed: 1, total: 4 }));
  expect(screen.getByText("（25%）")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(stageIngestion.mock.calls[0][2]?.aborted).toBe(true);
  await act(async () => finish(readerSuccess({ itemId: "late", fileName: "first.pdf", status: "awaiting_confirmation",
    topicTitle: null, topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started" })));
  expect(stageIngestion).toHaveBeenCalledTimes(1);
  expect(host.startBatch).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "上传" })).toBeEnabled();
});

it("accepts saved HTML and defaults to parsing with blog generation", async () => {
  const { host } = setup();
  const staged: IngestionItem = { itemId: "html-1", fileName: "article.html", status: "awaiting_confirmation", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["local-html"] };
  vi.mocked(host.stageIngestion!).mockResolvedValue(readerSuccess(staged));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByRole("combobox", { name: "专题" }), { target: { value: "编译" } });
  const file = new File(["<html>article</html>"], "article.html", { type: "text/html" });
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [file] } });
  expect(screen.queryByRole("checkbox", { name: "仅解析入库" })).toBeNull();
  expect(screen.queryByText(/本地 HTML 解析器（不上传原件）/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "开始解析并生成博客" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["html-1"], expect.any(String), true));
  expect(host.stageIngestion).toHaveBeenCalled();
  expect(host.processIngestion).not.toHaveBeenCalled();
});
it("offers Markdown in the file picker and starts a dropped Markdown-only batch without blog generation", async () => {
  const { host } = setup();
  const staged: IngestionItem = { itemId: "md-1", fileName: "notes.MARKDOWN", status: "awaiting_confirmation", topicTitle: null, topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["local-markdown"] };
  vi.mocked(host.stageIngestion!).mockResolvedValue(readerSuccess(staged));
  await screen.findByRole("heading", { name: "A Paper" });
  const file = new File(["# Notes"], staged.fileName, { type: "text/markdown" });
  fireEvent.drop(screen.getByRole("main"), { dataTransfer: { files: [file] } });
  expect(screen.getByLabelText("上传材料")).toHaveAttribute("accept", expect.stringContaining(".md,.markdown"));
  fireEvent.click(screen.getByRole("button", { name: "导入 Markdown" }));
  await waitFor(() => expect(host.stageIngestion).toHaveBeenCalledWith(file, {}, expect.any(AbortSignal), expect.any(Function)));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["md-1"], expect.any(String), false));
});
afterEach(cleanup);
it("shows the selected PDF backend and queued progress in the visible Inbox", async () => {
  const item: IngestionItem = { itemId: "pdf-1", fileName: "paper.pdf", status: "processing", topicTitle: null,
    topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started",
    parserBackend: "local-mineru", selectionReason: "本地 MinerU 4.2.3 Standard Tasks V1 可用", parserProgress: { status: "queued" } };
  setup([item]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  await screen.findByText(/本地 MinerU · 本地 MinerU 4.2.3 Standard Tasks V1 可用 · 排队中/);
});
it.each(["check", "open"])("retains the newest shared configuration when a late %s response arrives after another page refreshed", async action => {
  history.replaceState(null, "", action === "check" ? "/settings" : "/library");
  const codex = { backend: "codex" as const, model: "gpt-6-astra", runtimePath: null, credentialFile: null };
  const deepseek = { ...codex, backend: "deepseek" as const, model: "deepseek-v4-flash" };
  const initial = { ...empty, revision: 1, configuration: { saved: codex, effective: codex, pending: false, busy: false, refreshBlocked: false } };
  let publish!: (result: ReturnType<typeof readerSuccess<ReadingWindow>>) => void;
  let resolveSave!: (result: ReturnType<typeof readerSuccess<ReadingWindow>>) => void;
  const host: ReaderHost = {
    getReadingWindow: vi.fn(async () => readerSuccess(initial)),
    sendMessage: vi.fn(async () => readerSuccess(initial)),
    refreshBackendConfiguration: vi.fn(async () => readerSuccess(initial)),
    continueReading: vi.fn(async () => readerSuccess(initial)),
    listSources: vi.fn(async () => readerSuccess([{ sourceId: "a-paper", title: "A Paper", kind: "paper" as const, parseStatus: "ready" as const, error: null, noteCount: 0, topicIds: [], progress: { completed: 0, total: 0, planId: null, chunkId: null } }])),
    listTopics: vi.fn(async () => readerSuccess([])),
    subscribe: callback => { publish = callback; return () => {}; },
    backendSetup: vi.fn(async (action, input) => readerSuccess({ backend: input.backend, runtimePath: null, status: action === "prepare" ? "installed" : "success", message: "OK" })),
    saveBackendConfiguration: vi.fn(() => new Promise<ReturnType<typeof readerSuccess<ReadingWindow>>>(resolve => { resolveSave = resolve; })),
    openSource: vi.fn(() => new Promise<ReturnType<typeof readerSuccess<ReadingWindow>>>(resolve => { resolveSave = resolve; })),
  };
  await act(async () => { render(<WorkspaceApp host={host} />); });
  if (action === "check") {
    await screen.findByRole("radio", { name: "Codex" });
    fireEvent.click(screen.getByRole("radio", { name: "DeepSeek" }));
    fireEvent.click(screen.getByRole("button", { name: "连接检查" }));
  } else {
    fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
    fireEvent.click(within(screen.getByRole("list", { name: "来源" })).getByRole("button", { name: "准备阅读" }));
  }
  if (action === "check") await waitFor(() => expect(host.saveBackendConfiguration).toHaveBeenCalled());
  await act(async () => publish(readerSuccess({ ...initial, revision: 3, agent: { ...empty.agent!, backend: "deepseek" }, configuration: { ...initial.configuration, saved: deepseek, effective: deepseek } })));
  await act(async () => resolveSave(readerSuccess({ ...initial, revision: 2, configuration: { ...initial.configuration, saved: deepseek, pending: true } })));
  expect(screen.queryByText("配置更改，需要刷新页面")).not.toBeInTheDocument();
  if (action === "open") fireEvent.click(screen.getByRole("link", { name: "设置" }));
  expect(screen.getByRole("radio", { name: "DeepSeek" })).toBeChecked();
});
it("edits original metadata and Topic membership through Host actions", async () => {
  const { host } = setup();
  await screen.findByRole("heading", { name: "A Paper" });
  if (screen.getByRole("button", { name: "A Paper" }).getAttribute("aria-expanded") === "false") fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  fireEvent.click(screen.getByRole("button", { name: "管理来源" }));
  fireEvent.change(screen.getByRole("textbox", { name: "来源原题" }), { target: { value: "Correct title" } });
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() => expect(host.saveSourceDetails).toHaveBeenCalledWith("a-paper", "Correct title", ["topic"], expect.any(String), "Correct title"));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: "来源原题" })).not.toBeInTheDocument());
  if (screen.getByRole("button", { name: "A Paper" }).getAttribute("aria-expanded") === "false") fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  fireEvent.click(screen.getByRole("button", { name: "管理来源" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "编译" }));
  expect(host.manageTopic).not.toHaveBeenCalled();
  expect(host.saveSourceDetails).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(host.saveSourceDetails).toHaveBeenCalledTimes(1);
  expect(host.deleteSource).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '更多' }));
  fireEvent.click(screen.getByRole('button', { name: '管理来源' }));
  fireEvent.click(screen.getByRole('button', { name: '不关联专题' }));
  expect(screen.getByRole('checkbox', { name: '编译' })).not.toBeChecked();
  fireEvent.click(screen.getByRole('button', { name: '保存' }));
  await waitFor(() => expect(host.saveSourceDetails).toHaveBeenNthCalledWith(2, 'a-paper', 'A Paper', [], expect.any(String), 'A Paper'));
}, 15_000);
it("edits library heading independently from the original while preserving Source identity", async () => {
  const { host } = setup();
  let title = "A Paper";
  let displayTitle: string | null = null;
  const initial = await host.listSources!();
  if (!initial.ok) throw Error("Missing test sources");
  vi.mocked(host.listSources!).mockImplementation(async () => readerSuccess(
    initial.value.map(source => ({ ...source, title, displayTitle }))
  ));
  vi.mocked(host.saveSourceDetails!).mockImplementation(async (_id, nextTitle, _topics, _requestId, nextDisplay) => {
    title = nextTitle; displayTitle = nextDisplay ?? nextTitle;
    return readerSuccess(empty);
  });
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  fireEvent.click(screen.getByRole("button", { name: "管理来源" }));
  fireEvent.change(screen.getByRole("textbox", { name: "知识库显示标题" }), { target: { value: "我的 GPU 论文" } });
  fireEvent.change(screen.getByRole("textbox", { name: "来源原题" }), { target: { value: "Original GPU Architecture Paper" } });
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  expect(await screen.findByRole("heading", { name: "我的 GPU 论文", level: 3 })).toBeInTheDocument();
  expect(host.saveSourceDetails).toHaveBeenCalledWith("a-paper", "Original GPU Architecture Paper", ["topic"], expect.any(String), "我的 GPU 论文");
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  fireEvent.click(screen.getByRole("button", { name: "管理来源" }));
  expect(screen.getByRole("textbox", { name: "知识库显示标题" })).toHaveValue("我的 GPU 论文");
  expect(screen.getByRole("textbox", { name: "来源原题" })).toHaveValue("Original GPU Architecture Paper");
});

it("freezes a mixed selection into one Topic batch and exposes each result", async () => {
  const { host } = setup();
  vi.mocked(host.stageIngestion!).mockImplementation(async file => readerSuccess({
    itemId: file.name, fileName: file.name, status: "awaiting_confirmation", topicTitle: "编译", topicId: null,
    sourceId: null, documentStatus: "not_started", topicStatus: "not_started",
  }));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByRole("combobox", { name: "专题" }), { target: { value: "编译" } });
  const files = [new File(["%PDF"], "one.pdf"), new File(["<html>"], "two.html")];
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files } });
  expect(screen.getByLabelText("上传材料")).toHaveAttribute("multiple");
  vi.mocked(host.listBatches!).mockResolvedValue(readerSuccess([{
    batchId: "batch-1", topicId: "topic", status: "partial", error: null,
    items: [
      { itemId: "one.pdf", fileName: "one.pdf", sourceId: "a-paper", status: "completed", ingestionStatus: "completed", blog: blogStatus(), error: null },
      { itemId: "two.html", fileName: "two.html", sourceId: null, status: "failed", ingestionStatus: "failed", blog: null, error: { error_id: "article_image_missing", message: "图片缺失" } },
    ],
  }]));
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["one.pdf", "two.html"], expect.any(String), true));
  expect(host.stageIngestion).toHaveBeenNthCalledWith(1, files[0], { topicTitle: "编译" }, expect.any(AbortSignal), expect.any(Function));
  expect(host.stageIngestion).toHaveBeenNthCalledWith(2, files[1], { topicTitle: "编译" }, expect.any(AbortSignal), expect.any(Function));
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(await screen.findByText("当前任务 / 待处理", { selector: "summary" }));
  expect(await screen.findByText("编译 · 部分完成")).toBeVisible();
  expect(screen.getByText("图片缺失")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "继续剩余工作" }));
  await waitFor(() => expect(host.controlBatch).toHaveBeenCalledWith("batch-1", "continue", expect.any(String), undefined, undefined));
  expect(host.confirmIngestion).not.toHaveBeenCalled();
});
it("lands in Library and persists the chosen font across remounts", async () => {
  const app = setup(); await screen.findByRole("heading", { name: "A Paper" });
  expect(location.pathname).toBe("/library");
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  fireEvent.change(screen.getByRole("slider", { name: "字号" }), { target: { value: "3" } });
  expect(screen.getByLabelText("阅读字体预览")).toHaveStyle({ fontSize: "26px" });
  expect(screen.getByRole("radio", { name: "DeepSeek" })).toBeEnabled();
  await waitFor(() => expect(localStorage.getItem("focus.fontSize")).toBe("extra"));
  app.unmount(); setup();
  expect(await screen.findByRole("slider", { name: "字号" })).toHaveValue("3");
  fireEvent.click(screen.getByRole("link", { name: "阅读" }));
  expect(screen.getByRole("navigation", { name: "阅读功能控制区" })).toBeVisible();
  expect(document.querySelector(".focus-mist")).toHaveAttribute("data-font-size", "extra");
  expect(document.querySelector(".focus-mist")).toHaveStyle({ "--reader-reading-size": "26px" });
});
it("starts parsing and blog with one explicit confirmation", async () => {
  const { host } = setup(); await screen.findByRole("heading", { name: "A Paper" });
  const pdf = new File(["%PDF test"], "test.pdf", { type: "application/pdf" });
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByRole("combobox", { name: "专题" }), { target: { value: "编译" } });
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [pdf] } });
  expect(host.stageIngestion).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  await waitFor(() => expect(host.stageIngestion).toHaveBeenCalledWith(pdf, { topicTitle: "编译" }, expect.any(AbortSignal), expect.any(Function)));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["item-1"], expect.any(String), true));
  expect(host.confirmIngestion).not.toHaveBeenCalled();
  expect(host.processIngestion).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "删除…" })).toBeEnabled());
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "删除…" })); });
  expect(host.deleteSource).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "永久删除" }));
  await waitFor(() => expect(host.deleteSource).toHaveBeenCalledWith("a-paper"));
  await waitFor(() => expect(screen.queryByRole("button", { name: "从头阅读" })).not.toBeInTheDocument());
  expect(host.rereadSource).not.toHaveBeenCalled();
});
it("filters source cards, exposes source resources, and rejects unsupported ingestion formats", async () => {
  const { host } = setup(); await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  expect(document.querySelector(".source-badge")?.closest("article")).toBeInTheDocument();
  expect(screen.getByRole("progressbar", { name: "A Paper 精读进度" })).toHaveAttribute("aria-valuenow", "1");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "missing" } });
  expect(screen.getByText("没有标题匹配这次搜索。")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "清除搜索" }));
  const page = screen.getByRole("main");
  expect(screen.getByRole("link", { name: "原件" })).toHaveAttribute("href", "/library/sources/a-paper/original");
  expect(screen.getByRole("link", { name: "正文" })).toHaveAttribute("href", "/library/sources/a-paper/content");
  fireEvent.drop(page, { dataTransfer: { files: [new File(["text"], "file.txt")] } });
  expect(host.stageIngestion).not.toHaveBeenCalled();
  expect(screen.getByRole("alert")).toHaveTextContent("请选择 PDF、SingleFile HTML 或 Markdown");
});

it("restores authoritative Inbox state after refresh and continues attachment recovery", async () => {
  const recovering: IngestionItem = { itemId: "recover", fileName: "paper.pdf", status: "topic_attachment_pending", topicTitle: "系统", topicId: null, sourceId: "a-paper", documentStatus: "published", topicStatus: "pending_recovery" };
  const { host } = setup([recovering]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(await screen.findByText("文档已入库，专题关联待恢复")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "继续" }));
  await waitFor(() => expect(host.continueIngestion).toHaveBeenCalledWith("recover", expect.any(String)));
});
it("offers explicit reconfirmation for a recoverable Inbox item", async () => {
  const interrupted: IngestionItem = { itemId: "recover", fileName: "paper.pdf", status: "interrupted", topicTitle: "系统", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"] };
  const { host } = setup([interrupted]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(await screen.findByRole("button", { name: "重新确认并开始" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["recover"], expect.any(String)));
  expect(host.processIngestion).not.toHaveBeenCalled();
});
it("omits brightness and ignores the retired saved preference", async () => {
  localStorage.setItem("focus.brightness", "85");
  setup(); await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  expect(screen.queryByRole("slider", { name: "亮度" })).not.toBeInTheDocument();
  expect(document.querySelector<HTMLElement>(".workspace-app")!.style.getPropertyValue("--reader-brightness")).toBe("");
  expect(screen.queryByRole("switch", { name: "网络" })).not.toBeInTheDocument();
});
it("shows the original unfinished task instead of a new one when the same file is added again", async () => {
  const { host } = setup();
  const existing: IngestionItem = { itemId: "item-1", fileName: "test.pdf", status: "status_check_required", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"], duplicate: true };
  vi.mocked(host.stageIngestion!).mockResolvedValue(readerSuccess(existing));
  vi.mocked(host.listInbox!).mockResolvedValue(readerSuccess([existing]));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByRole("combobox", { name: "专题" }), { target: { value: "编译" } });
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [new File(["%PDF test"], "test.pdf", { type: "application/pdf" })] } });
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));

  const notice = await screen.findByText(/该原件已有未完成任务/);
  expect(notice.closest("[role=status]")).not.toBeNull();
  expect(notice).toHaveTextContent("原件已上传，文档尚未入库");
  expect(notice).toHaveTextContent("不会自动重复解析");
  expect(screen.getByRole("button", { name: "任务详情" })).toHaveAttribute("aria-expanded", "true");
  const row = document.querySelector(".library-inbox-item");
  expect(row).toHaveTextContent("test.pdf");
  expect(row).toHaveTextContent("远端状态待核对");
  expect(row).toHaveTextContent("编译");
  expect(host.processIngestion).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "关闭" }));
  expect(screen.queryByText(/该原件已有未完成任务/)).not.toBeInTheDocument();
});
it("explains the duplicate-parsing risk next to an explicit resubmission action", async () => {
  const unknown: IngestionItem = { itemId: "item-1", fileName: "paper.pdf", status: "status_check_required", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"], remoteReference: false, resubmitRisk: { choiceId: "choice-1" } };
  const { host } = setup([unknown]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(await within(screen.getByLabelText("任务框")).findByText("远端状态待核对")).toBeInTheDocument();
  expect(screen.getByText("上次提交结果未知，重新提交可能重复解析。")).toBeInTheDocument();
  // Without a remote reference, a plain continue is never offered as a way out;
  // reconfirming the changed scope stays a separate, explicit action.
  expect(screen.queryByRole("button", { name: "继续" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查询并续接原任务" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "重新确认并开始" })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "重新提交" }));

  await waitFor(() => expect(host.resubmitIngestion).toHaveBeenCalledWith("item-1", expect.any(String), "choice-1"));
  expect(host.continueIngestion).not.toHaveBeenCalled();
  expect(host.processIngestion).not.toHaveBeenCalled();
});
it("offers resubmission instead of a doomed continue for a cancelled acceptance-unknown item", async () => {
  const cancelled: IngestionItem = { itemId: "item-1", fileName: "paper.pdf", status: "cancelled", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"], remoteReference: false, resubmitRisk: { choiceId: "choice-1" } };
  const { host } = setup([cancelled]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(await screen.findByText("上次提交结果未知，重新提交可能重复解析。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "继续" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "重新提交" }));

  await waitFor(() => expect(host.resubmitIngestion).toHaveBeenCalledWith("item-1", expect.any(String), "choice-1"));
  expect(host.continueIngestion).not.toHaveBeenCalled();
});
it("generates a blog from the source card and shows the three sub-statuses", async () => {
  const { host } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "生成博客" }));
  await waitFor(() => expect(host.generateBlog).toHaveBeenCalledWith("a-paper", expect.any(String)));
  expect(await within(screen.getByRole("complementary", { name: "来源详情" })).findByText("带读博客")).toBeInTheDocument();
  expect(screen.queryByText("价值分析")).not.toBeInTheDocument();
  expect(within(screen.getByRole("complementary", { name: "来源详情" })).getByText("带读博客")).toBeInTheDocument();
  expect(screen.getByText("HTML")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "打开博客" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "重新生成" })).toBeEnabled();
});
it("names the retry button by the failed artifact only", async () => {
  const { host } = setup();
  host.generateBlog = vi.fn(async () => readerSuccess(blogStatus({}, { html: { status: "failed", updatedAt: null } })));
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "生成博客" }));
  const retry = await screen.findByRole("button", { name: "重新生成 HTML" });
  expect(screen.queryByRole("button", { name: "重新生成价值分析" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "重新生成带读博客" })).not.toBeInTheDocument();
  fireEvent.click(retry);
  await waitFor(() => expect(host.regenerateBlog).toHaveBeenCalledWith("a-paper", expect.any(String), "html"));
});
it("cancels a running blog through the shared host contract", async () => {
  const { host } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "生成博客" }));
  fireEvent.click(await screen.findByRole("button", { name: "取消生成" }));
  await waitFor(() => expect(host.cancelBlog).toHaveBeenCalledWith("a-paper"));
});
it("keeps internal generation warnings out of the reading surface", async () => {
  const { host } = setup();
  host.generateBlog = vi.fn(async () => readerSuccess(blogStatus({
    warnings: ["本次运行环境无网络，未检索论文内链接与官方仓库"],
  })));
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "生成博客" }));
  expect(screen.queryByText(/架构价值分析不适用/)).not.toBeInTheDocument();
  expect(screen.queryByText(/降级与证据缺口：/)).not.toBeInTheDocument();
  expect(screen.queryByText(/本次运行环境无网络/)).not.toBeInTheDocument();
});
it("opens the blog in the embedded viewer from the same host surface", async () => {
  const { host } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "生成博客" }));
  fireEvent.click(await screen.findByRole("button", { name: "打开博客" }));
  const frame = await screen.findByTitle("博客");
  expect(frame).toHaveAttribute("src", "/library/sources/a-paper/blog/html");
  fireEvent.click(screen.getByRole("button", { name: "关闭" }));
  expect(screen.queryByTitle("博客")).not.toBeInTheDocument();
});
it("always includes blog in the explicit ingestion confirmation", async () => {
  const staged: IngestionItem = { itemId: "item-1", fileName: "paper.pdf", status: "awaiting_confirmation", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"] };
  const { host } = setup([staged]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(screen.queryByRole("checkbox", { name: /同时生成博客/ })).not.toBeInTheDocument();
  await screen.findByRole("button", { name: "开始解析并生成博客" });
  fireEvent.click(screen.getByRole("button", { name: "开始解析并生成博客" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["item-1"], expect.any(String)));
});
it("offers querying the original task first when a remote reference exists", async () => {
  const unknown: IngestionItem = { itemId: "item-1", fileName: "paper.pdf", status: "status_check_required", topicTitle: "编译", topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started", services: ["mineru"], remoteReference: true, resubmitRisk: { choiceId: "choice-1" } };
  const { host } = setup([unknown]);
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(await screen.findByRole("button", { name: "查询并续接原任务" })).toBeEnabled();
  expect(screen.getByText("上次提交结果未知，重新提交可能重复解析。")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "查询并续接原任务" }));

  await waitFor(() => expect(host.continueIngestion).toHaveBeenCalledWith("item-1", expect.any(String)));
  expect(host.resubmitIngestion).not.toHaveBeenCalled();
});

it("confirms a fresh reading and discussion before changing the source", async () => {
  const { host } = setup([], { ...empty, readingVersion: 2, source: { sourceId: "a-paper", title: "A Paper", topicId: null } });
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  fireEvent.click(within(screen.getByRole("group", { name: "更多操作" })).getByRole("button", { name: "重新阅读" }));
  expect(screen.getByRole("dialog", { name: "重新阅读本篇？" })).toHaveAccessibleDescription(
    /会先备份本轮进度、译文、批注和对话。你可以在管理来源中切回本轮。新一轮从头准备，只复制整篇笔记，并开启空白对话。/,
  );
  expect(screen.getByRole("button", { name: "取消" })).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(screen.getByRole("button", { name: "更多" })).toHaveFocus();
  expect(host.resetSourceReading).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  fireEvent.click(within(screen.getByRole("group", { name: "更多操作" })).getByRole("button", { name: "重新阅读" }));
  fireEvent.click(screen.getByRole("button", { name: "确认重新阅读" }));
  await waitFor(() => expect(host.resetSourceReading).toHaveBeenCalledWith("a-paper", expect.any(String), 2));
  expect(host.deleteSource).not.toHaveBeenCalled();
});

it("keeps rows compact, opens the inspector, and persists card display", async () => {
  const app = setup();
  const title = await screen.findByRole("button", { name: "A Paper" });
  const row = title.closest("article")!;
  expect(within(row).getAllByRole("button").map(button => button.getAttribute("aria-label") ?? button.textContent)).toEqual(["A Paper", "文章结构", "博客：博客状态未载入", "继续阅读", "更多"]);
  expect(screen.queryByRole("button", { name: "管理来源" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "打开博客" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "列表显示" })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(title);
  expect(title).toHaveAttribute("aria-expanded", "true");
  const inspector = screen.getByRole("complementary", { name: "来源详情" });
  expect(within(inspector).getByRole("button", { name: "打开博客" })).toBeDisabled();
  expect(within(inspector).getByText("解析：已完成")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "更多" }));
  expect(screen.getByRole("button", { name: "管理来源" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "卡片显示" }));
  const card = screen.getByRole("button", { name: "A Paper" }).closest("article")!;
  expect(card.parentElement).toHaveAttribute("data-view", "cards");
  fireEvent.click(screen.getByRole("button", { name: "关闭详情" }));
  expect(screen.queryByRole("complementary", { name: "来源详情" })).not.toBeInTheDocument();
  expect(within(card).getAllByRole("button")).toHaveLength(5);
  fireEvent.click(within(card).getByRole("button", { name: "继续阅读" }));
  await waitFor(() => expect(app.host.openSource).toHaveBeenCalledWith("a-paper", expect.any(String)));
  app.unmount(); setup();
  await screen.findByRole("heading", { name: "A Paper" });
  expect(screen.getByRole("button", { name: "卡片显示" })).toHaveAttribute("aria-pressed", "true");
});
it("keeps preparation details collapsed while its main action reflects progress", async () => {
  const { host } = setup();
  const preparation: ReadingPreparation = { source_id: "a-paper", status: "running", step: "context", completed: 0, total: 0, ready: false, error: null, plan_id: null };
  vi.mocked(host.openSource!).mockResolvedValue(readerSuccess({ ...empty, preparations: { "a-paper": preparation } }));
  const card = (await screen.findByRole("heading", { name: "A Paper" })).closest("article")!;
  fireEvent.click(within(card).getByRole("button", { name: "继续阅读" }));
  await within(card).findByRole("button", { name: "阅读准备中…" });
  expect(within(card).queryByText("阅读准备中 · 正在分析全文")).not.toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "A Paper" })).toHaveAttribute("aria-expanded", "false");
  expect(within(card).getByRole("button", { name: "阅读准备中…" })).toBeDisabled();

  fireEvent.click(within(card).getByRole("button", { name: "A Paper" }));
  expect(within(screen.getByRole("complementary", { name: "来源详情" })).getByText("阅读准备中 · 正在分析全文")).toBeVisible();
  expect(host.openSource).toHaveBeenCalledTimes(1);
});
it.each([
  ["plan", "running", 0, 0, null, "阅读准备中 · 正在生成计划"],
  ["translate", "running", 9, 10, null, "阅读准备中 · 正在翻译 · 9/10 段"],
  ["check", "running", 10, 10, null, "阅读准备中 · 正在检查译文"],
  ["translate", "failed", 9, 10, "网络错误", "阅读准备失败 · 网络错误"],
  ["translate", "interrupted", 9, 10, null, "阅读准备已中断"],
] as const)("reveals %s/%s preparation only when details are requested", async (step, status, completed, total, error, message) => {
  const preparation: ReadingPreparation = { source_id: "a-paper", step, status, ready: false, completed, total, error, plan_id: null };
  setup([], { ...empty, preparations: { "a-paper": preparation } });
  const card = (await screen.findByRole("heading", { name: "A Paper" })).closest("article")!;
  expect(within(card).getByRole("button", { name: "A Paper" })).toHaveAttribute("aria-expanded", "false");
  expect(within(card).queryByText(message)).not.toBeInTheDocument();
  if (step === "check") {
    const bar = within(card).getByRole("progressbar", { name: "A Paper 阅读准备进度" });
    expect(bar).not.toHaveAttribute("value");
  }
  fireEvent.click(within(card).getByRole("button", { name: "A Paper" }));
  expect(within(screen.getByRole("complementary", { name: "来源详情" })).getByText(message)).toBeVisible();
});

it.each([["context", "正在分析全文"], ["check", "正在检查译文"]] as const)("shows saved %s batches in reading details", async (step, label) => {
  const preparation: ReadingPreparation = { source_id: "a-paper", step, status: "running", ready: false,
    completed: 10, total: 10, error: null, plan_id: null, [step + "_batch"]: { completed: 1, total: 3 } };
  setup([], { ...empty, preparations: { "a-paper": preparation } });
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  const details = screen.getByRole("complementary", { name: "来源详情" });
  expect(within(details).getByText("阅读准备中 · " + label + " · 1/3 批")).toBeVisible();
});

it("offers continued reading from library details without a redundant readiness notice", async () => {
  const preparation: ReadingPreparation = { source_id: "a-paper", step: "ready", status: "ready", ready: true, completed: 3, total: 3, error: null, plan_id: "plan-001" };
  const { host } = setup([], { ...empty, preparations: { "a-paper": preparation } });
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  const details = screen.getByRole("complementary", { name: "来源详情" });
  expect(within(details).queryByLabelText("准备阅读状态")).not.toBeInTheDocument();
  fireEvent.click(within(details).getByRole("button", { name: "继续阅读" }));
  await waitFor(() => expect(host.openSource).toHaveBeenCalledWith("a-paper", expect.any(String)));
});
it.each([
  ["invalid", "completed", 4, "failed"],
  ["ready", "unplanned", 0, "unread"],
  ["ready", "reading", 0, "reading"],
  ["ready", "reading", 1, "reading"],
  ["ready", "completed", 4, "completed"],
] as const)("projects %s / %s / %i to the %s card state", async (parseStatus, readingStatus, completed, expected) => {
  const { host } = setup();
  vi.mocked(host.listSources!).mockResolvedValue(readerSuccess([{ sourceId: "a-paper", title: "A Paper", kind: "paper", parseStatus, readingStatus, error: null, noteCount: 0, topicIds: [], progress: { completed, total: 4, planId: "plan-001", chunkId: readingStatus === "completed" ? null : "chunk-001" } }]));
  // The initial refresh starts before the mock replacement; trigger a fresh projection.
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  fireEvent.click(screen.getByRole("link", { name: "知识库" }));
  await waitFor(() => expect(screen.getByRole("heading", { name: "A Paper" }).closest("article")).toHaveAttribute("data-status", expected));
});

it("T23/T24 uploads unclassified HTML and generates its blog", async () => {
  const { host } = setup();
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole('button', { name: /^编译/ }));
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  expect(screen.getByRole('combobox', { name: '专题' })).toHaveValue('编译');
  fireEvent.click(screen.getByRole('button', { name: '展开已有专题' }));
  fireEvent.click(within(screen.getByRole('listbox', { name: '已有专题' })).getByRole('option', { name: '不关联专题' }));
  expect(screen.getByRole('combobox', { name: '专题' })).toHaveValue('');
  const file = new File(["<html>test</html>"], "unclassified.html");
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "开始解析并生成博客" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["item-1"], expect.any(String), true));
  expect(host.stageIngestion).toHaveBeenCalledWith(file, {}, expect.any(AbortSignal), expect.any(Function));
});

it.each(["existing", "new", "unclassified"] as const)("uploads with a %s topic from the expandable picker", async mode => {
  const { host } = setup();
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  const topic = screen.getByRole("combobox", { name: "专题" });
  expect(topic).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(screen.getByRole("button", { name: "展开已有专题" }));
  expect(screen.getByRole("listbox", { name: "已有专题" })).toBeVisible();
  fireEvent.click(within(screen.getByRole("listbox", { name: "已有专题" })).getByRole("option", { name: "编译" }));
  expect(topic).toHaveValue("编译");
  expect(topic).toHaveAttribute("aria-expanded", "false");
  if (mode === "new") {
    fireEvent.change(topic, { target: { value: "架构探索" } });
    fireEvent.keyDown(topic, { key: "Escape" });
  } else if (mode === "unclassified") {
    fireEvent.click(screen.getByRole("button", { name: "展开已有专题" }));
    fireEvent.keyDown(topic, { key: "ArrowDown" });
    fireEvent.keyDown(topic, { key: "Enter" });
    expect(topic).toHaveValue("");
  }
  const file = new File(["%PDF test"], "topic.pdf");
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["item-1"], expect.any(String), true));
  expect(host.stageIngestion).toHaveBeenCalledWith(file, mode === "unclassified" ? {} : { topicTitle: mode === "new" ? "架构探索" : "编译" }, expect.any(AbortSignal), expect.any(Function));
});

it('clears terminal statuses while an active chat continues, and keeps source management available later', async () => {
  const failed: IngestionItem = { itemId: 'failed', fileName: 'failed.pdf', status: 'failed', topicId: null, topicTitle: null, sourceId: null, documentStatus: 'failed', topicStatus: 'not_started' };
  const initial: ReadingWindow = { ...empty, clearableStatusTokens: ['old-failure-token'], workItems: [
    workItem({ kind: 'chat', targetId: 'chat-active', status: 'running', label: '正在回答问题' }),
    workItem({ kind: 'blog', targetId: 'a-paper', status: 'failed', label: '旧博客失败', error: 'old failure' }),
  ], agent: { ...empty.agent!, run: { runId: 'chat-active', status: 'running', approvals: [], activity: [], error: null } } };
  const { host } = setup([failed], initial);
  vi.mocked(host.clearFinishedStatuses!).mockImplementation(async () => {
    vi.mocked(host.listInbox!).mockResolvedValue(readerSuccess([{ ...failed, dismissed: true }]));
    const cleared = { ...initial, clearableStatusTokens: [], workItems: initial.workItems!.map(item => ({ ...item, dismissed: item.status === 'failed' })) };
    vi.mocked(host.getReadingWindow).mockResolvedValue(readerSuccess(cleared));
    return readerSuccess(cleared);
  });
  await screen.findByRole('heading', { name: 'A Paper' });
  fireEvent.click(screen.getByRole('button', { name: '任务详情' }));
  expect(within(screen.getByLabelText('任务框')).getByText('failed.pdf')).toBeVisible();
  expect(within(screen.getByRole('region', { name: '入库中' })).getByText('failed.pdf')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '全部清空' }));
  await waitFor(() => expect(screen.queryByText('failed.pdf')).not.toBeInTheDocument());
  expect(screen.queryByText('old failure')).not.toBeInTheDocument();
  expect(screen.getByText('正在回答问题 · 进行中')).toBeVisible();
  expect(host.clearFinishedStatuses).toHaveBeenCalledWith(expect.any(String), ['old-failure-token']);
});

it("retries a lost clear response with the same snapshot after a new failure appears", async () => {
  const initial = { ...empty, revision: 1, clearableStatusTokens: ["first-failure"] };
  let publish!: Parameters<NonNullable<ReaderHost["subscribe"]>>[0];
  const clearFinishedStatuses = vi.fn<NonNullable<ReaderHost["clearFinishedStatuses"]>>()
    .mockResolvedValueOnce({ ok: false, error: { code: "unavailable", message: "响应丢失", retryable: true } })
    .mockResolvedValueOnce(readerSuccess({ ...initial, revision: 3, clearableStatusTokens: ["second-failure"] }));
  setup([], initial, { clearFinishedStatuses, subscribe: listener => { publish = listener; return () => {}; } });
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(screen.getByRole("button", { name: "全部清空" }));
  const retry = await screen.findByRole("button", { name: "重试此操作" });
  act(() => publish(readerSuccess({ ...initial, revision: 2, clearableStatusTokens: ["second-failure"] })));
  fireEvent.click(retry);
  await waitFor(() => expect(clearFinishedStatuses).toHaveBeenCalledTimes(2));
  expect(clearFinishedStatuses.mock.calls[0][1]).toEqual(["first-failure"]);
  expect(clearFinishedStatuses.mock.calls[1]).toEqual(clearFinishedStatuses.mock.calls[0]);
});

it("T2 appearance changes auto-save immediately and show feedback", async () => {
  setup(); await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  fireEvent.change(screen.getByRole("slider", { name: "字号" }), { target: { value: "3" } });
  fireEvent.change(screen.getByRole("combobox", { name: "正文字体" }), { target: { value: "source-han-sans" } });
  await waitFor(() => expect(localStorage.getItem("focus.fontSize")).toBe("extra"));
  expect(localStorage.getItem("focus.readingFont")).toBe("source-han-sans");
  expect(screen.getByText("已自动保存")).toBeInTheDocument();
});

it("saves the reading font and restores it after reopening the app", async () => {
  const { host, container } = setup();
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  const select = screen.getByRole("combobox", { name: "正文字体" });
  expect(within(select).getAllByRole("option").map(option => option.textContent)).toEqual(["默认字体", "思源宋体", "思源黑体", "新致宋屏幕阅读版"]);
  fireEvent.change(select, { target: { value: "neo-zhisong-screen" } });
  expect(screen.getByLabelText("阅读字体预览")).toHaveTextContent("Reading brings ideas into focus.");
  expect(container.querySelector<HTMLElement>(".workspace-app")!.style.getPropertyValue("--reader-body-font")).toContain("FOCUS Neo ZhiSong Screen");
  await waitFor(() => expect(localStorage.getItem("focus.readingFont")).toBe("neo-zhisong-screen"));
  cleanup();
  render(<WorkspaceApp host={host} />);
  expect(screen.getByRole("combobox", { name: "正文字体" })).toHaveValue("neo-zhisong-screen");
});

it("falls back to the default reading font for an unknown saved value", async () => {
  localStorage.setItem("focus.readingFont", "removed-font");
  history.replaceState(null, "", "/settings");
  setup();
  expect(screen.getByRole("combobox", { name: "正文字体" })).toHaveValue("default");
});

it("T17/T18 routes expose all work and Stop targets only the selected preparation", async () => {
  const { host } = setup([], { ...empty, workItems: [
    workItem({ kind: "preparation", targetId: "a-paper", status: "running", label: "准备 A" }),
    workItem({ kind: "blog", targetId: "b-paper", status: "running", label: "生成 B" }),
  ] });
  host.cancelPreparation = vi.fn(async () => readerSuccess(empty));
  host.stop = vi.fn(async () => readerSuccess(empty));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  const frame = screen.getByLabelText("任务框");
  expect(frame).toHaveTextContent("生成 B");
  fireEvent.click(within(frame).getByRole("button", { name: "取消准备" }));
  await waitFor(() => expect(host.cancelPreparation).toHaveBeenCalledWith("a-paper"));
  expect(host.stop).not.toHaveBeenCalled();
});

it("T22 source refresh does not await every blog status", async () => {
  const { host } = setup();
  host.blogStatus = vi.fn(() => new Promise<ReaderHostResult<BlogStatus>>(() => {}));
  await screen.findByRole("heading", { name: "A Paper" });
  expect(host.blogStatus).not.toHaveBeenCalled();
});

it("T20 retries the failed operation with the same request identity", async () => {
  const { host } = setup();
  vi.mocked(host.openSource!).mockResolvedValueOnce({ ok: false, error: { code: "unavailable", message: "结果未知", retryable: true } }).mockResolvedValue(readerSuccess(empty));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "继续阅读" }));
  await screen.findByRole("button", { name: "重试此操作" });
  const firstRequest = vi.mocked(host.openSource!).mock.calls[0][1];
  fireEvent.click(screen.getByRole("button", { name: "重试此操作" }));
  await waitFor(() => expect(host.openSource).toHaveBeenCalledTimes(2));
  expect(vi.mocked(host.openSource!).mock.calls[1][1]).toBe(firstRequest);
});

it("T19 disconnection is never presented as idle and keeps the last known task", async () => {
  let emit!: Parameters<NonNullable<ReaderHost["subscribe"]>>[0];
  const { host } = setup();
  host.subscribe = callback => { emit = callback; return () => {}; };
  cleanup(); render(<WorkspaceApp host={host} />);
  await screen.findByRole("heading", { name: "A Paper" });
  await act(async () => emit({ ok: false, error: { code: "unavailable", message: "offline", retryable: true } }));
  expect(screen.getByText("连接中断，正在恢复")).toBeInTheDocument();
  expect(screen.queryByText("当前无工作")).not.toBeInTheDocument();
});


it("keeps the shared task box collapsed and hides successful uploads", async () => {
  const item: IngestionItem = { itemId: "pending-1", fileName: "pending.pdf", status: "processing", topicTitle: null, topicId: null, sourceId: null, documentStatus: "not_started", topicStatus: "not_started" };
  const { host } = setup([item], { ...empty, workItems: [
    workItem({ kind: "ingestion", targetId: "pending-1", status: "running", label: "解析 pending.pdf" }),
    workItem({ kind: "blog", targetId: "b-paper", status: "running", label: "生成 B" }),
  ] });
  vi.mocked(host.listBatches!).mockResolvedValue(readerSuccess([{ batchId: "done", topicId: null, status: "completed", items: [], error: null }]));
  cleanup(); render(<WorkspaceApp host={host} />);
  await screen.findByRole("heading", { name: "A Paper" });
  const toggle = screen.getByRole("button", { name: "任务详情" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveTextContent(/^任务$/);
  expect(toggle).toHaveAccessibleDescription(/2 项进行中/);
  expect(screen.queryByRole("region", { name: "任务框" })).not.toBeInTheDocument();
  expect(document.querySelector(".workspace-task-frame .library-inbox-item")).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "入库中" })).getByText("pending.pdf")).toBeVisible();
  fireEvent.click(toggle);
  expect(screen.getByLabelText("任务框")).toHaveTextContent("生成 B");
  expect(within(screen.getByLabelText("任务框")).getByText("pending.pdf")).toBeVisible();
  expect(screen.queryByText("解析 pending.pdf · 进行中")).not.toBeInTheDocument();
  expect(screen.queryByText("已完成任务")).not.toBeInTheDocument();
  expect(screen.queryByText("未关联专题 · 完成")).not.toBeInTheDocument();
  fireEvent.click(toggle);
  expect(screen.queryByRole("region", { name: "任务框" })).not.toBeInTheDocument();
  expect(document.getElementById("workspace-tasks")).toHaveAttribute("inert");
  expect(document.getElementById("workspace-tasks")).toHaveAttribute("aria-hidden", "true");
});

it("removes successful upload rows on the first new snapshot with cached lists", async () => {
  const pending: IngestionItem = { itemId: "stale-item", fileName: "stale.pdf", status: "processing", topicTitle: null, topicId: null,
    sourceId: null, documentStatus: "not_started", topicStatus: "not_started" };
  let emit!: (result: ReaderHostResult<ReadingWindow>) => void;
  setup([pending], { ...empty, revision: 1, taskInbox: [pending], taskBatches: [] }, {
    subscribe: listener => { emit = listener; return () => undefined; },
  });
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(within(screen.getByRole("region", { name: "任务框" })).getByText("stale.pdf")).toBeVisible();
  await act(async () => emit(readerSuccess({ ...empty, revision: 2, taskInbox: [], taskBatches: [], workItems: [] })));
  expect(screen.queryByText("stale.pdf")).not.toBeInTheDocument();
  expect(screen.getByText("当前无工作")).toBeInTheDocument();
});

it("provides one approval on each route and removes it when the request expires", async () => {
  const run = { runId: "run-approval", status: "approval" as const, error: null, activity: [], approvals: [{
    id: "unique-approval", kind: "approval" as const, title: "读取授权", detail: "", choices: ["accept", "decline"], questions: [],
  }] };
  const awaiting: ReadingWindow = { ...empty, revision: 1, agent: { ...empty.agent!, run } };
  let emit!: (result: ReaderHostResult<ReadingWindow>) => void;
  const { host } = setup([], empty, {
    approve: vi.fn(async () => readerSuccess(awaiting)),
    subscribe: listener => { emit = listener; return () => undefined; },
  });
  await act(async () => emit(readerSuccess(awaiting)));
  expect(screen.getAllByRole("button", { name: "允许本次" })).toHaveLength(1);
  fireEvent.click(screen.getByRole("link", { name: "阅读" }));
  expect(screen.getAllByRole("button", { name: "允许本次" })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "拒绝" }));
  await waitFor(() => expect(host.approve).toHaveBeenCalledWith({ approvalId: "unique-approval", decision: "decline" }));
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  expect(screen.getAllByRole("button", { name: "允许本次" })).toHaveLength(1);
  await act(async () => emit(readerSuccess({ ...awaiting, revision: 2, agent: { ...empty.agent!, run: {
    ...run, status: "failed", error: "运行时断开", approvals: [{ ...run.approvals[0], status: "expired" }],
  } } })));
  expect(screen.queryByRole("button", { name: "允许本次" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "拒绝" })).not.toBeInTheDocument();
});

it("keeps one approval and stop control in prepared close reading and in fullscreen", async () => {
  history.replaceState(null, "", "/reading");
  localStorage.setItem("focus.readingMode", "chunks");
  const current: ReaderChunk = {
    sourceId: "a-paper", planId: "plan-001", chunkId: "chunk-001", index: 1, total: 2, sectionPath: [],
    sourceLines: [1, 2], sourceMarkdown: "Prepared passage.", images: [], translation: null, relevantGlossary: [], presentationStatus: "source-ready",
  };
  const run = { runId: "run-approval", sourceId: "a-paper", status: "approval" as const, error: null, activity: [], approvals: [{
    id: "unique-approval", kind: "approval" as const, title: "读取授权", detail: "", choices: ["accept", "decline"], questions: [],
  }] };
  const awaiting: ReadingWindow = { ...empty, status: "reading", current,
    source: { sourceId: "a-paper", title: "A Paper", topicId: null }, agent: { ...empty.agent!, run } };
  const { host } = setup([], awaiting, {
    getSourceDocument: async sourceId => readerSuccess({ sourceId, bundleVersion: "v1", title: "Original", markdown: "Original passage.", lineCount: 1 }),
    approve: vi.fn(async () => readerSuccess(awaiting)),
    stop: vi.fn(async () => readerSuccess(awaiting)),
  });
  await screen.findByText("Prepared passage.");
  expect(screen.getAllByRole("button", { name: "允许本次" })).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: "停止" })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "全屏" }));
  expect(screen.getByRole("button", { name: "关闭全屏模式" })).toBeVisible();
  expect(screen.getAllByRole("button", { name: "允许本次" })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "停止" }));
  await waitFor(() => expect(host.stop).toHaveBeenCalledTimes(1));
});

it("uses a modal blog viewer and restores the workspace on Escape", async () => {
  const { host } = setup();
  host.blogStatus = vi.fn(async () => readerSuccess(blogStatus()));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "打开博客" })).toBeEnabled());
  const modal = vi.spyOn(HTMLDialogElement.prototype, "showModal");
  fireEvent.click(screen.getByRole("button", { name: "打开博客" }));
  const dialog = screen.getByTitle("博客").closest("dialog")!;
  expect(modal).toHaveBeenCalled();
  fireEvent(dialog, new Event("cancel", { bubbles: false }));
  expect(screen.queryByTitle("博客")).not.toBeInTheDocument();
  modal.mockRestore();
});

function failedPreparationWindow(dismissed = false, attempt = "attempt-1"): ReadingWindow {
  return { ...empty, preparations: { "a-paper": {
    source_id: "a-paper", status: "failed", step: "translate", completed: 1, total: 4,
    ready: false, selected_ready: false, plan_id: "plan-001", error: "Runtime timed out",
    attempt, timed_out: true, dismissed,
  } }, workItems: dismissed ? [] : [{ id: `preparation:a-paper:${attempt}`, kind: "preparation", targetId: "a-paper", attemptId: attempt, phase: "error", status: "failed", label: "准备阅读", sourceTitle: "A Paper", error: "Runtime timed out" }] };
}

it("removes a timed-out preparation immediately, without confirmation, retry or cancellation", async () => {
  const { host } = setup([], failedPreparationWindow());
  let resolve!: (result: ReturnType<typeof readerSuccess<ReadingWindow>>) => void;
  host.dismissPreparation = vi.fn(() => new Promise<ReaderHostResult<ReadingWindow>>(done => { resolve = done; }));
  host.cancelPreparation = vi.fn(async () => readerSuccess(empty));
  host.resumePreparation = vi.fn(async () => readerSuccess(empty));
  const confirm = vi.spyOn(window, "confirm");
  cleanup(); render(<WorkspaceApp host={host} />);
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  expect(screen.getByText("准备超时", { exact: true })).toBeVisible();
  expect(screen.getByRole("button", { name: "重试" })).toBeEnabled();
  expect(screen.queryByText(/待处理/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "关闭准备阅读提示" }));
  expect(screen.queryByText("准备超时", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("准备阅读状态")).not.toBeInTheDocument();
  expect(within(screen.getByRole("list", { name: "来源" })).getByRole("button", { name: "准备阅读" })).toBeEnabled();
  expect(host.dismissPreparation).toHaveBeenCalledWith("a-paper", "attempt-1");
  expect(host.cancelPreparation).not.toHaveBeenCalled();
  expect(host.resumePreparation).not.toHaveBeenCalled();
  expect(confirm).not.toHaveBeenCalled();
  await act(async () => resolve(readerSuccess(failedPreparationWindow(true))));
  expect(screen.queryByText("准备超时", { exact: true })).not.toBeInTheDocument();
  confirm.mockRestore();
});

it("keeps dismissed preparation hidden after reload and exposes the next explicit attempt", async () => {
  const { host } = setup([], failedPreparationWindow(true));
  host.dismissPreparation = vi.fn(async () => readerSuccess(empty));
  host.resumePreparation = vi.fn(async () => readerSuccess(failedPreparationWindow(false, "attempt-2")));
  cleanup(); render(<WorkspaceApp host={host} />);
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(screen.getByRole("button", { name: "A Paper" }));
  expect(screen.queryByLabelText("准备阅读状态")).not.toBeInTheDocument();
  expect(host.resumePreparation).not.toHaveBeenCalled();
  fireEvent.click(within(screen.getByRole("list", { name: "来源" })).getByRole("button", { name: "准备阅读" }));
  await waitFor(() => expect(host.resumePreparation).toHaveBeenCalledWith("a-paper", expect.any(String)));
  expect(screen.getAllByLabelText("准备阅读状态")).toHaveLength(2);
  expect(screen.getAllByText("准备超时", { exact: true })).toHaveLength(2);
});

it("restores a preparation card and reports persistence failure if dismiss could not be saved", async () => {
  const { host } = setup([], failedPreparationWindow());
  host.dismissPreparation = vi.fn(async (): Promise<ReaderHostResult<ReadingWindow>> => ({ ok: false as const, error: { code: "unavailable", message: "关闭提示未保存", retryable: true } }));
  cleanup(); render(<WorkspaceApp host={host} />);
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(screen.getByRole("button", { name: "关闭准备阅读提示" }));
  expect(await screen.findByText("关闭提示未保存", { selector: ".workspace-error" })).toBeVisible();
  expect(screen.getByText("准备超时", { exact: true })).toBeVisible();
});

it("uses snapshot tasks on direct reading and loads current metadata before editing", async () => {
  history.replaceState(null, "", "/reading");
  const source = { sourceId: "a-paper", title: "Old title", topicId: null };
  const { host } = setup([], { ...empty, source, taskInbox: [], taskBatches: [] }, {
    listReadingVersions: async () => readerSuccess([]),
    getSourceDocument: async () => readerSuccess({ ...source, bundleVersion: "v1", markdown: "Read directly.", lineCount: 1 }),
  });
  const manage = await screen.findByRole("button", { name: "管理来源" });
  for (const list of [host.listSources, host.listTopics, host.listInbox, host.listBatches]) expect(list).not.toHaveBeenCalled();
  fireEvent.click(manage);
  const dialog = await screen.findByRole("dialog", { name: "管理来源" });
  expect(within(dialog).getByLabelText("来源原题")).toHaveValue("A Paper");
  expect(within(dialog).getByLabelText("编译")).toBeChecked();
  expect(host.listSources).toHaveBeenCalledTimes(1);
  expect(host.listInbox).not.toHaveBeenCalled();
});

it("hides top chrome in reading fullscreen and restores it from the exit control", async () => {
  history.replaceState(null, "", "/reading");
  setup();
  const app = document.querySelector(".workspace-app");
  expect(app).toHaveAttribute("data-reading-fullscreen", "false");
  fireEvent.click(await screen.findByRole("button", { name: "全屏" }));
  expect(app).toHaveAttribute("data-reading-fullscreen", "true");
  fireEvent.click(screen.getByRole("button", { name: "资料" }));
  expect(screen.getByRole("region", { name: "阅读资料侧栏" })).toHaveAttribute("data-side-placement", "left");
  expect(screen.getByRole("navigation", { name: "阅读功能控制区" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "关闭全屏模式" }));
  expect(app).toHaveAttribute("data-reading-fullscreen", "false");
  expect(screen.queryByRole("combobox", { name: "阅读专题" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "选择阅读材料" })).not.toBeInTheDocument();
});

it("closes the conversation notes drawer before exiting fullscreen and restores focus", async () => {
  history.replaceState(null, "", "/reading");
  const source = { sourceId: "a-paper", title: "A Paper", topicId: null };
  const selected = { ...empty, source };
  setup([], selected, {
    getSourceDocument: async () => readerSuccess({ sourceId: source.sourceId, bundleVersion: "v1", title: source.title, markdown: "Original.", lineCount: 1 }),
    selectDiscussionSource: async () => readerSuccess(selected),
  });
  fireEvent.click(await screen.findByRole("button", { name: "对话全屏" }, { timeout: 10_000 }));
  expect(screen.getByRole("tab", { name: "对话" })).toHaveAttribute("aria-selected", "true");
  const opener = screen.getByRole("button", { name: "笔记" });
  fireEvent.click(opener);
  const input = screen.getByRole("textbox", { name: "笔记内容" });
  expect(input).toHaveFocus();
  const fullscreenExit = screen.getByRole("button", { name: "关闭全屏模式" });
  fullscreenExit.focus();
  fireEvent.keyDown(fullscreenExit, { key: "Escape" });
  expect(opener).toHaveFocus();
  expect(screen.getByRole("button", { name: "关闭全屏模式" })).toBeInTheDocument();
  fireEvent.keyDown(opener, { key: "Escape" });
  expect(screen.queryByRole("button", { name: "关闭全屏模式" })).not.toBeInTheDocument();
});

it.each([false, true])("keeps reading text, draft and controls intact when browsing materials (fullscreen=%s)", async fullscreen => {
  history.replaceState(null, "", "/reading");
  const initialWindow: ReadingWindow = { ...empty, status: "reading", current: {
    sourceId: "a-paper", planId: "p1", chunkId: "c1", index: 1, total: 2,
    sectionPath: ["Method"], sourceLines: [1, 2], sourceMarkdown: "正文始终保留",
    translation: null, images: [], relevantGlossary: [], presentationStatus: "source-ready",
  } };
  const { host } = setup([], initialWindow);
  const text = await screen.findByText("正文始终保留");
  const input = screen.getByRole("textbox", { name: "输入问题或阅读需求" });
  fireEvent.change(input, { target: { value: "保留的草稿" } });
  if (fullscreen) fireEvent.click(screen.getByRole("button", { name: "全屏" }));
  fireEvent.click(screen.getByRole("button", { name: "资料" }));
  expect(screen.getByRole("region", { name: "阅读资料侧栏" })).toHaveAttribute("data-side-placement", "left");
  expect(text).toBeVisible();
  expect(input).toHaveValue("保留的草稿");
  expect(screen.getByRole("button", { name: "继续" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "关闭阅读侧栏" }));
  expect(text).toBeVisible();
  expect(input).toHaveValue("保留的草稿");
  expect(host.continueReading).not.toHaveBeenCalled();
  expect(host.sendMessage).not.toHaveBeenCalled();
});

it("moves through visible source titles and restores focus after closing details", async () => {
  const { host } = setup();
  const result = await host.listSources!();
  if (!result.ok) throw Error("Missing test sources");
  await screen.findByRole("button", { name: "A Paper" });
  vi.mocked(host.listSources!).mockResolvedValue(readerSuccess([result.value[0], { ...result.value[0], sourceId: '材料 "B"-paper', title: "B Paper" }, { ...result.value[0], sourceId: "c-paper", title: "C Source" }]));
  fireEvent.click(screen.getByRole("link", { name: "设置" })); fireEvent.click(screen.getByRole("link", { name: "知识库" }));
  const first = await screen.findByRole("button", { name: "A Paper" }), second = await screen.findByRole("button", { name: "B Paper" });
  fireEvent.click(first.closest("article")!); expect(first).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "关闭详情" }));
  first.focus(); fireEvent.keyDown(first, { key: "ArrowDown" });
  expect(second).toHaveFocus(); expect(second.closest("article")).toHaveAttribute("data-selected", "true");
  expect(screen.queryByRole("complementary", { name: "来源详情" })).not.toBeInTheDocument();
  fireEvent.click(second);
  expect(within(screen.getByRole("complementary", { name: "来源详情" })).getByRole("heading", { name: "B Paper" })).toBeInTheDocument();
  fireEvent.keyDown(second, { key: "ArrowUp" });
  expect(first).toHaveFocus();
  expect(within(screen.getByRole("complementary", { name: "来源详情" })).getByRole("heading", { name: "A Paper" })).toBeInTheDocument();
  fireEvent.keyDown(first, { key: "ArrowDown" });
  fireEvent.keyDown(screen.getByRole("complementary", { name: "来源详情" }), { key: "Escape" });
  expect(second).toHaveFocus(); expect(second).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("complementary", { name: "来源详情" })).not.toBeInTheDocument();
  fireEvent.click(second); fireEvent.click(screen.getByRole("button", { name: "关闭详情" }));
  expect(second).toHaveFocus();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Paper" } });
  fireEvent.keyDown(second, { key: "ArrowDown" }); expect(second).toHaveFocus();
  expect(host.openSource).not.toHaveBeenCalled();
});

it("closes the more menu before the inspector and includes its trigger in outside-click handling", async () => {
  setup(); const title = await screen.findByRole("button", { name: "A Paper" }); fireEvent.click(title);
  const more = screen.getByRole("button", { name: "更多" });
  fireEvent.click(more); fireEvent.pointerDown(more);
  expect(screen.getByRole("group", { name: "更多操作" })).toBeInTheDocument();
  fireEvent.keyDown(screen.getByRole("button", { name: "管理来源" }), { key: "Escape" });
  expect(more).toHaveFocus(); expect(screen.queryByRole("group", { name: "更多操作" })).not.toBeInTheDocument();
  expect(screen.getByRole("complementary", { name: "来源详情" })).toBeInTheDocument();
  fireEvent.click(more); fireEvent.keyDown(title, { key: "Escape" });
  expect(more).toHaveFocus(); expect(screen.getByRole("complementary", { name: "来源详情" })).toBeInTheDocument();
  fireEvent.click(more); fireEvent.pointerDown(screen.getByRole("searchbox"));
  expect(more).toHaveFocus(); expect(screen.queryByRole("group", { name: "更多操作" })).not.toBeInTheDocument();
  fireEvent.keyDown(title, { key: "Escape" }); expect(title).toHaveFocus();
  expect(screen.queryByRole("complementary", { name: "来源详情" })).not.toBeInTheDocument();
});

it("loads missing blog state only when opening details and reuses loaded state", async () => {
  const { host } = setup(); const title = await screen.findByRole("button", { name: "A Paper" });
  expect(host.blogStatus).not.toHaveBeenCalled();
  fireEvent.click(title); await waitFor(() => expect(host.blogStatus).toHaveBeenCalledTimes(1));
  await screen.findByRole("button", { name: "生成博客" });
  fireEvent.click(screen.getByRole("button", { name: "关闭详情" })); fireEvent.click(title);
  expect(host.blogStatus).toHaveBeenCalledTimes(1);
});

it("opens parse problems without invoking reading and preserves double-click primary actions", async () => {
  const { host } = setup();
  const result = await host.listSources!(); if (!result.ok) throw Error("Missing test sources");
  await screen.findByRole("button", { name: "A Paper" });
  vi.mocked(host.listSources!).mockResolvedValue(readerSuccess([{ ...result.value[0], parseStatus: "invalid", error: "Missing content" }]));
  fireEvent.click(screen.getByRole("link", { name: "设置" })); fireEvent.click(screen.getByRole("link", { name: "知识库" }));
  fireEvent.click(await screen.findByRole("button", { name: "查看问题" }));
  expect(screen.getByRole("complementary", { name: "来源详情" })).toHaveTextContent("Missing content");
  expect(host.openSource).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "关闭详情" }));
  vi.mocked(host.listSources!).mockResolvedValue(result);
  fireEvent.click(screen.getByRole("link", { name: "设置" })); fireEvent.click(screen.getByRole("link", { name: "知识库" }));
  const action = await screen.findByRole("button", { name: "继续阅读" });
  fireEvent.doubleClick(action.closest("article")!);
  await waitFor(() => expect(host.openSource).toHaveBeenCalledTimes(1));
});


it("keeps reading width out of workspace settings", async () => {
  setup();
  fireEvent.click(screen.getByRole("link", { name: "设置" }));
  expect(screen.queryByRole("slider", { name: "标准阅读宽度" })).not.toBeInTheDocument();
});

it.each(["列表显示", "卡片显示"])("opens a structure preview from %s and restores library context without starting reading", async display => {
  const getArticleOverview = vi.fn(async () => readerSuccess({ sourceId: "a-paper", title: "A Paper", status: "ready" as const,
    revision: "v1", guide: "作者先指出等待数据的问题，再提出改进办法，最后用模型分析检验效果。",
    structure: [{ id: "root", parentId: null, title: "问题与验证", description: "说明方法成立的条件。", sourceLines: [1, 4] as const }], chunkNodes: ["root"] }));
  const { host, container } = setup([], empty, { getArticleOverview });
  await screen.findByRole("button", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: display }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索材料" }), { target: { value: "Paper" } });
  const scroller=container.querySelector<HTMLElement>(".library-sources")!;
  scroller.scrollTop=240;
  const trigger=screen.getByRole("button", { name: "文章结构" });
  trigger.focus(); fireEvent.click(trigger);
  const dialog=await screen.findByRole("dialog", { name: "文章结构预览" });
  await within(dialog).findByRole("heading", { name: "文章导读" });
  expect(host.openSource).not.toHaveBeenCalled(); expect(host.continueReading).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "关闭文章结构" }));
  expect(screen.queryByRole("dialog", { name: "文章结构预览" })).not.toBeInTheDocument();
  expect(screen.getByRole("searchbox", { name: "搜索材料" })).toHaveValue("Paper");
  expect(scroller.scrollTop).toBe(240); expect(trigger).toHaveFocus();
  fireEvent.click(trigger);
  const again=await screen.findByRole("dialog", { name: "文章结构预览" });
  fireEvent(again, new Event("cancel", { bubbles: true, cancelable: true }));
  expect(screen.queryByRole("dialog", { name: "文章结构预览" })).not.toBeInTheDocument();
});


it("allows narrow-screen navigation to expand and retains the explicit choice", async () => {
  const original = window.matchMedia;
  window.matchMedia = vi.fn(query => ({ matches: query === "(max-width: 1180px)", media: query, onchange: null,
    addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn() })) as typeof window.matchMedia;
  try {
    const { container } = setup();
    const toggle = screen.getByRole("button", { name: "展开导航" });
    expect(container.querySelector(".workspace-app")).toHaveAttribute("data-nav-collapsed", "true");
    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "收起导航" })).toHaveAttribute("aria-expanded", "true");
    expect(container.querySelector(".workspace-app")).toHaveAttribute("data-nav-collapsed", "false");
    expect(localStorage.getItem("focus.navigation")).toBe("expanded");
    fireEvent.click(screen.getByRole("button", { name: "收起导航" }));
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  } finally { window.matchMedia = original; }
});

it.each([false, true])("restores a cleared duplicate and focuses retry (batch=%s), preserving other dismissals across reload", async batched => {
  const failed: IngestionItem = { itemId: "failed-1", fileName: "2609.20519v1.pdf", status: "failed", topicId: null, topicTitle: null,
    sourceId: null, documentStatus: "not_started", topicStatus: "not_started", error: { errorId: "parse_failed", message: "解析失败" } };
  const other: IngestionItem = { ...failed, itemId: "other-1", fileName: "other.pdf" };
  let dismissed = new Set<string>();
  const items = () => [failed, other].map(item => ({ ...item, dismissed: dismissed.has(item.itemId) }));
  const batches = (): ProcessingBatch[] => batched ? [{ batchId: "original-batch", topicId: null, status: "partial", error: null,
    dismissed: dismissed.has(failed.itemId) && dismissed.has(other.itemId), items: items().map(item => ({
      itemId: item.itemId, fileName: item.fileName, sourceId: null, status: "failed", ingestionStatus: "failed", blog: null, error: null, dismissed: item.dismissed,
    })) }] : [];
  const { host, unmount } = setup([], { ...empty, clearableStatusTokens: ["first", "second"] }, {
    listInbox: vi.fn(async () => readerSuccess(items())), listBatches: vi.fn(async () => readerSuccess(batches())),
    clearFinishedStatuses: vi.fn(async () => { dismissed = new Set([failed.itemId, other.itemId]); return readerSuccess(empty); }),
    stageIngestion: vi.fn(async () => { dismissed.delete(failed.itemId); return readerSuccess({ ...failed, duplicate: true }); }),
  });
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(screen.getByRole("button", { name: "全部清空" }));
  await screen.findByText("没有进行中或待处理的任务。");
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [new File(["%PDF failed"], failed.fileName)] } });
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  const taskFrame = await screen.findByRole("region", { name: "任务框" });
  const retryName = batched ? "重试未完成步骤" : "重试解析";
  const retry = await within(taskFrame).findByRole("button", { name: retryName });
  await waitFor(() => expect(retry).toHaveFocus());
  expect(within(taskFrame).getByText(failed.fileName)).toBeVisible();
  expect(within(taskFrame).queryByText(other.fileName)).not.toBeInTheDocument();
  expect(screen.getByText(/原件已上传，文档尚未入库/)).toBeVisible();
  expect(host.startBatch).not.toHaveBeenCalled();
  expect(host.processIngestion).not.toHaveBeenCalled();
  expect(host.continueIngestion).not.toHaveBeenCalled();
  expect(host.controlBatch).not.toHaveBeenCalled();
  if (batched) expect(retry.closest("details")).toHaveAttribute("open");
  unmount(); render(<WorkspaceApp host={host} />);
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  const reloaded = screen.getByRole("region", { name: "任务框" });
  if (batched) fireEvent.click(within(reloaded).getByText("当前任务 / 待处理", { selector: "summary" }));
  expect(within(reloaded).getByText(failed.fileName)).toBeVisible();
  expect(within(reloaded).queryByText(other.fileName)).not.toBeInTheDocument();
  fireEvent.click(within(reloaded).getByRole("button", { name: retryName }));
  if (batched) await waitFor(() => expect(host.controlBatch).toHaveBeenCalledWith("original-batch", "retry-item", expect.any(String), failed.itemId, undefined));
  else await waitFor(() => expect(host.continueIngestion).toHaveBeenCalledWith(failed.itemId, expect.any(String)));
});

it("starts only new files in a mixed upload and restores existing confirmed tasks without submitting them again", async () => {
  const existing: IngestionItem = { itemId: "old", fileName: "old.pdf", status: "confirmed", topicTitle: null, topicId: null,
    sourceId: null, documentStatus: "not_started", topicStatus: "not_started", duplicate: true };
  const fresh = { ...existing, itemId: "fresh", fileName: "fresh.pdf", status: "awaiting_confirmation" as const, duplicate: false };
  const { host } = setup([], empty, {
    stageIngestion: vi.fn(async file => readerSuccess(file.name === "old.pdf" ? existing : fresh)),
    listInbox: vi.fn(async () => readerSuccess([existing, fresh])),
  });
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [new File(["%PDF old"], "old.pdf"), new File(["%PDF fresh"], "fresh.pdf")] } });
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  await waitFor(() => expect(host.startBatch).toHaveBeenCalledWith(["fresh"], expect.any(String), true));
  expect(host.startBatch).toHaveBeenCalledTimes(1);
  expect(await screen.findByRole("region", { name: "任务框" })).toBeVisible();
  expect(host.processIngestion).not.toHaveBeenCalled();
});

it("refreshes restored tasks after an older list request and identifies an already published document", async () => {
  const item: IngestionItem = { itemId: "published", fileName: "published.pdf", status: "topic_attachment_pending", topicTitle: null, topicId: null,
    sourceId: "published-source", documentStatus: "published", topicStatus: "failed" };
  const { host } = setup([item], empty, {
    stageIngestion: vi.fn(async () => readerSuccess({ ...item, duplicate: true })),
  });
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  let finishOldRequest!: (result: ReaderHostResult<readonly IngestionItem[]>) => void;
  vi.mocked(host.listInbox!).mockImplementationOnce(() => new Promise(resolve => { finishOldRequest = resolve; }));
  fireEvent.click(screen.getByRole("button", { name: "刷新状态" }));
  fireEvent.click(screen.getByRole("button", { name: "上传" }));
  fireEvent.change(screen.getByLabelText("上传材料"), { target: { files: [new File(["%PDF"], item.fileName)] } });
  fireEvent.click(screen.getByRole("button", { name: "上传并准备阅读" }));
  await waitFor(() => expect(host.stageIngestion).toHaveBeenCalledTimes(1));
  await act(async () => { finishOldRequest(readerSuccess([{ ...item, dismissed: true }])); });
  const panel = await screen.findByRole("region", { name: "任务框" });
  await waitFor(() => expect(within(panel).getByRole("button", { name: "继续" })).toHaveFocus());
  expect(within(panel).getByText(item.fileName)).toBeVisible();
  expect(screen.getByText(/文档已入库，仍有后续步骤未完成/)).toBeVisible();
  expect(screen.queryByText(/文档尚未入库/)).not.toBeInTheDocument();
  expect(host.startBatch).not.toHaveBeenCalled();
  expect(host.continueIngestion).not.toHaveBeenCalled();
});

it("opens unified reading without a Plan or a separate overview action", async () => {
  const selected: ReadingWindow = { ...empty, source: { sourceId: "a-paper", title: "A Paper", topicId: null }, discussionId: "discussion" };
  const { host } = setup([], empty, {
    getReadingWindow: vi.fn(async () => readerSuccess(selected)),
    getSourceDocument: vi.fn(async () => readerSuccess({ sourceId: "a-paper", bundleVersion: "v1", title: "A Paper", markdown: "# A Paper\n\nOriginal full article.", lineCount: 3 })),
    getSourceOpening: vi.fn(async () => readerSuccess({ sourceId: "a-paper", bundleVersion: "v1", status: "ready" as const, structure: [{ id: "one", parentId: null, title: "论证", sourceLines: [1, 3] as const }], guide: "中文导读。" })),
    selectDiscussionSource: vi.fn(async () => readerSuccess(selected)),
  });
  await screen.findByRole("heading", { name: "A Paper" });
  expect(screen.queryByRole("button", { name: "文章结构" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "阅读" }));
  await waitFor(() => expect(host.selectDiscussionSource).toHaveBeenCalledWith(
    "a-paper", undefined, { workbenchId: expect.any(String), generation: expect.any(Number) }));
  expect(host.openSource).not.toHaveBeenCalled();
  expect(await screen.findByText("Original full article.")).toBeInTheDocument();
  expect(await screen.findByText("中文导读。")).toBeInTheDocument();
});

it("orders concurrent source selections for the Host and ignores the delayed result", async () => {
  const sourceA = {
    sourceId: "a-paper", title: "A Paper", kind: "paper" as const, parseStatus: "ready" as const, error: null,
    noteCount: 0, topicIds: [], progress: { completed: 0, total: 0, planId: null, chunkId: null },
  };
  const sourceB = { ...sourceA, sourceId: "b-paper", title: "B Paper" };
  let finishA!: (result: ReaderHostResult<ReadingWindow>) => void;
  const { host } = setup([], empty, {
    listSources: vi.fn(async () => readerSuccess([sourceA, sourceB])),
    getSourceDocument: async sourceId => readerSuccess({ sourceId, bundleVersion: "v1", title: "Original", markdown: sourceId, lineCount: 1 }),
    selectDiscussionSource: vi.fn<NonNullable<ReaderHost["selectDiscussionSource"]>>(sourceId => sourceId === sourceA.sourceId
      ? new Promise(resolve => { finishA = resolve; })
      : Promise.resolve(readerSuccess({ ...empty, source: { ...sourceB, topicId: null }, revision: 2 }))),
  });
  const read = await screen.findAllByRole("button", { name: "阅读" });
  fireEvent.click(read[0]);
  fireEvent.click(read[1]);
  const calls = vi.mocked(host.selectDiscussionSource!).mock.calls;
  expect(calls.map(([source]) => source)).toEqual([sourceA.sourceId, sourceB.sourceId]);
  const first = calls[0][2];
  const second = calls[1][2];
  expect(first).toMatchObject({ workbenchId: expect.any(String), generation: expect.any(Number) });
  expect(second).toMatchObject({ workbenchId: first!.workbenchId, generation: first!.generation + 1 });
  await act(async () => finishA({ ok: false, error: { code: "cursor-changed", message: "A 已过期", retryable: false } }));
  expect(await screen.findByText("b-paper")).toBeVisible();
  expect(screen.queryByText("A 已过期")).not.toBeInTheDocument();
});


it("keeps the chosen source when the previous document, guide and stream snapshot arrive late", async () => {
  history.replaceState(null, "", "/reading");
  const previous: ReadingWindow = { ...empty, revision: 1, source: { sourceId: "previous", title: "Previous Source", topicId: null }, discussionId: "previous-discussion" };
  const current: ReadingWindow = { ...empty, revision: 2, source: { sourceId: "a-paper", title: "A Paper", topicId: null }, discussionId: "current-discussion" };
  const selectedDocument: ReadingDocument = { sourceId: "a-paper", bundleVersion: "v1", title: "A Paper", markdown: "Current original text.", lineCount: 1 };
  const selectedOpening: ReadingOpening = { sourceId: "a-paper", bundleVersion: "v1", status: "ready", guide: "Current reading guide." };
  let resolvePreviousDocument!: (result: ReaderHostResult<ReadingDocument>) => void;
  let resolvePreviousOpening!: (result: ReaderHostResult<ReadingOpening>) => void;
  const listeners = new Set<(result: ReaderHostResult<ReadingWindow>) => void>();
  setup([], previous, {
    subscribe: listener => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    getSourceDocument: sourceId => sourceId === "a-paper" ? Promise.resolve(readerSuccess(selectedDocument)) : new Promise(resolve => { resolvePreviousDocument = resolve; }),
    getSourceOpening: sourceId => sourceId === "a-paper" ? Promise.resolve(readerSuccess(selectedOpening)) : new Promise(resolve => { resolvePreviousOpening = resolve; }),
    selectDiscussionSource: async () => readerSuccess(current),
  });
  await screen.findByText("Previous Source");
  fireEvent.click(screen.getByRole("link", { name: "知识库" }));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "阅读" }));
  expect(await screen.findByText("Current original text.")).toBeVisible();
  expect(await screen.findByText("Current reading guide.")).toBeVisible();
  await act(async () => {
    resolvePreviousDocument(readerSuccess({ ...selectedDocument, sourceId: "previous", markdown: "Previous original text." }));
    resolvePreviousOpening(readerSuccess({ ...selectedOpening, sourceId: "previous", guide: "Previous reading guide." }));
    listeners.forEach(listener => listener(readerSuccess({ ...previous, revision: 3 })));
  });
  expect(screen.getByText("Current original text.")).toBeVisible();
  expect(screen.getByText("Current reading guide.")).toBeVisible();
  expect(screen.queryByText("Previous original text.")).not.toBeInTheDocument();
  expect(screen.queryByText("Previous reading guide.")).not.toBeInTheDocument();
});

it.each(["success", "failure"] as const)("restores the selected Plan after switching sources and ignores a late %s", async outcome => {
  history.replaceState(null, "", "/reading");
  localStorage.setItem("focus.readingMode", "chunks");
  const savedWindow = (sourceId: string, title: string, revision: number): ReadingWindow => ({
    ...empty, revision, source: { sourceId, title, topicId: null },
    preparations: { [sourceId]: {
      source_id: sourceId, status: "ready", step: "ready", total: 3, completed: 3, error: null,
      ready: true, plan_id: "candidate-plan", selected_plan_id: "saved-plan", selected_ready: true, candidate: true,
    } },
  });
  const previous = savedWindow("previous", "Previous Paper", 1);
  const selected = savedWindow("a-paper", "A Paper", 2);
  const body = (sourceId: string, text: string): ReaderChunk => ({
    sourceId, planId: "saved-plan", chunkId: "saved-position", index: 2, total: 3, sectionPath: [],
    sourceLines: [3, 5], sourceMarkdown: text, translation: null, images: [], relevantGlossary: [], presentationStatus: "source-ready",
  });
  let resolvePrevious!: (result: ReaderHostResult<ReadingWindow>) => void;
  const { host } = setup([], previous, {
    getSourceDocument: async sourceId => readerSuccess({ sourceId, bundleVersion: "v1", title: "Original", markdown: "Read the original source.", lineCount: 1 }),
    selectDiscussionSource: async () => readerSuccess(selected),
    activateReadingCandidate: vi.fn(),
    openSource: vi.fn<NonNullable<ReaderHost["openSource"]>>(sourceId => sourceId === "previous" ? new Promise(resolve => { resolvePrevious = resolve; }) : Promise.resolve(readerSuccess({
      ...selected, revision: 3, readingRevision: 2, status: "reading", current: body(sourceId, "Saved second passage in A."),
    }))),
  });
  await waitFor(() => expect(resolvePrevious).toBeDefined());
  fireEvent.click(screen.getByRole("link", { name: "知识库" }));
  await screen.findByRole("heading", { name: "A Paper" });
  fireEvent.click(screen.getByRole("button", { name: "阅读" }));
  expect(await screen.findByText("Saved second passage in A.")).toBeVisible();
  await act(async () => resolvePrevious(outcome === "success" ? readerSuccess({
    ...previous, revision: 4, status: "reading", current: body("previous", "Previous passage arriving late."),
  }) : { ok: false, error: { code: "unavailable", message: "Previous source failed.", retryable: true } }));
  expect(screen.getByText("Saved second passage in A.")).toBeVisible();
  expect(screen.getByRole("button", { name: "精读" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByText("Previous passage arriving late.")).not.toBeInTheDocument();
  expect(screen.queryByText("Previous source failed.")).not.toBeInTheDocument();
  expect(screen.queryByText(/已就绪|已打开|正在阅读 A Paper/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "打开新计划" })).toBeVisible();
  expect(host.activateReadingCandidate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "对话" }));
  expect(await screen.findByText("Read the original source.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "精读" }));
  expect(screen.getByText("Saved second passage in A.")).toBeVisible();
  expect(host.continueReading).not.toHaveBeenCalled();
});

it("prepares and retries the current source inside close reading while conversation stays available", async () => {
  history.replaceState(null, "", "/reading");
  const selected: ReadingWindow = { ...empty, revision: 1, source: { sourceId: "a-paper", title: "A Paper", topicId: null } };
  const running: ReadingPreparation = { source_id: "a-paper", status: "running", step: "translate", completed: 1, total: 3, ready: false, error: null, plan_id: "new-plan" };
  const snapshot = (preparation: ReadingPreparation, revision: number): ReadingWindow => ({ ...selected, revision, preparations: { "a-paper": preparation } });
  const prepared = snapshot({ ...running, status: "ready", step: "ready", completed: 3, ready: true }, 4);
  const current: ReaderChunk = { sourceId: "a-paper", chunkId: "first", planId: "new-plan", index: 1, total: 3, sectionPath: [], sourceLines: [1, 2],
    sourceMarkdown: "Newly prepared first passage.", images: [], translation: null, relevantGlossary: [], presentationStatus: "source-ready" };
  let publish!: (result: ReaderHostResult<ReadingWindow>) => void;
  const { host } = setup([], selected, {
    getSourceDocument: async sourceId => readerSuccess({ sourceId, bundleVersion: "v1", title: "Original", markdown: "Read this while preparing.", lineCount: 1 }),
    selectDiscussionSource: async () => readerSuccess(selected),
    subscribe: listener => { publish = listener; return () => {}; },
    openSource: vi.fn<NonNullable<ReaderHost["openSource"]>>()
      .mockResolvedValueOnce(readerSuccess(snapshot(running, 2)))
      .mockResolvedValueOnce(readerSuccess({ ...prepared, revision: 5, status: "reading", current })),
    resumePreparation: async () => readerSuccess(snapshot({ ...running, completed: 2 }, 3)),
  });
  await screen.findByText("Read this while preparing.");
  fireEvent.click(screen.getByRole("button", { name: "精读" }));
  expect(host.openSource).not.toHaveBeenCalled();
  const pane = screen.getByRole("region", { name: "精读" });
  fireEvent.click(within(pane).getByRole("button", { name: "准备精读" }));
  expect(await within(pane).findByText(/正在翻译 · 1\/3 段/)).toBeVisible();
  expect(within(pane).queryByRole("alert")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "对话" }));
  expect(screen.getByText("Read this while preparing.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "精读" }));
  await act(async () => publish(readerSuccess(snapshot({ ...running, status: "failed", error: "翻译中断" }, 3))));
  expect(within(pane).getByText(/准备失败.*翻译中断/)).toBeVisible();
  fireEvent.click(within(pane).getByRole("button", { name: "重试准备" }));
  expect(await within(pane).findByText(/正在翻译 · 2\/3 段/)).toBeVisible();
  await act(async () => publish(readerSuccess(prepared)));
  expect(await within(pane).findByText("Newly prepared first passage.")).toBeVisible();
  expect(screen.queryByText(/已就绪|已打开|正在阅读 A Paper/)).not.toBeInTheDocument();
});

it("shows the translation failure in the upload task and source details with the published assets", async () => {
  const findings = [{ stage: "repair", source_id: "a-paper", bundle: "bundle-a", reading_version: 1,
    chunk_id: "chunk-002", source_lines: [7, 12], category: "reversal", severity: "blocking",
    attempts: 3, disposition: "exhausted", message: "结论的方向译反了。" }] as const;
  const publishedBlog = blogStatus();
  const failed = failedPreparationWindow();
  const initial = { ...failed, unifiedPreparation: true, blog: { "a-paper": publishedBlog },
    preparations: { "a-paper": { ...failed.preparations!["a-paper"], step: "repair", timed_out: false,
      error: "译文仍有阻断阅读的问题。", diagnostics: findings } } };
  setup([], initial, { listBatches: async () => readerSuccess([{
    batchId: "upload", status: "partial", topicId: "topic", error: null,
    items: [{ itemId: "item-1", fileName: "test.pdf", status: "partial", sourceId: "a-paper",
      ingestionStatus: "completed", blog: publishedBlog,
      error: { error_id: "translation_failed", message: "译文仍有阻断阅读的问题。", diagnostics: findings } }],
  }]) });
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  const details = screen.getByLabelText("来源详情");
  expect(within(details).getByText(/chunk-002.*7–12.*3 次.*结论的方向译反了/)).toBeVisible();
  expect(within(details).getByRole("link", { name: "原件" })).toHaveAttribute("href", "/library/sources/a-paper/original");
  expect(within(details).getByRole("button", { name: "打开博客" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
  fireEvent.click(await screen.findByText("当前任务 / 待处理", { selector: "summary" }));
  const batch = screen.getByRole("region", { name: "处理任务" });
  expect(within(batch).getByText(/chunk-002.*7–12.*3 次.*结论的方向译反了/)).toBeVisible();
  expect(within(batch).getByRole("button", { name: "重试未完成步骤" })).toBeEnabled();
  expect(within(batch).getByRole("link", { name: "博客" })).toHaveAttribute("href", "/library/sources/a-paper/blog/html");
});

it("gates both reading modes on the selected reading version", async () => {
  history.replaceState(null, "", "/reading");
  const current: ReaderChunk = { sourceId: "a-paper", chunkId: "first", planId: "prior-plan", index: 1, total: 3,
    sectionPath: [], sourceLines: [1, 2], sourceMarkdown: "The prior version's first passage.", images: [],
    translation: null, relevantGlossary: [], presentationStatus: "source-ready" };
  const failed: ReadingWindow = { ...failedPreparationWindow(), revision: 1, readingVersion: 2, unifiedPreparation: true,
    source: { sourceId: "a-paper", title: "A Paper", topicId: null } };
  const prior: ReadingWindow = { ...failed, revision: 2, readingVersion: 1, status: "reading", current,
    preparations: { "a-paper": { ...failed.preparations!["a-paper"], reading_version: 1,
      selected_ready: true, selected_plan_id: "prior-plan", candidate: true } } };
  let publish!: (result: ReaderHostResult<ReadingWindow>) => void;
  setup([], failed, {
    getSourceDocument: async sourceId => readerSuccess({ sourceId, readingVersion: 1, bundleVersion: "v1",
      title: "A Paper", markdown: "The prior version's original.", lineCount: 1 }),
    selectDiscussionSource: async () => readerSuccess(failed),
    subscribe: listener => { publish = listener; return () => {}; },
  });
  const list = await screen.findByRole("list", { name: "来源" });
  expect(location.pathname).toBe("/library");
  expect(within(list).getByRole("button", { name: "阅读" })).toBeDisabled();
  const preparation = failed.preparations!["a-paper"];
  await act(async () => publish(readerSuccess({ ...failed, revision: 2, preparations: {
    "a-paper": { ...preparation, status: "running", step: "translate", completed: 1, total: 3 },
  } })));
  const bar = within(list).getByRole("progressbar", { name: "A Paper 阅读准备进度" });
  expect(bar).toHaveAttribute("value", "1");
  expect(bar).toHaveAttribute("max", "3");
  fireEvent.doubleClick(within(list).getByRole("button", { name: "A Paper" }));
  expect(location.pathname).toBe("/library");
  await act(async () => publish(readerSuccess({ ...prior, revision: 3 })));
  expect(within(list).getByRole("button", { name: "阅读" })).toBeEnabled();
  fireEvent.click(screen.getByRole("link", { name: "阅读" }));
  expect(await screen.findByText("The prior version's original.")).toBeVisible();

});

it("resumes recoverable certification conflicts from the source details", async () => {
  const failed = failedPreparationWindow();
  const initial: ReadingWindow = { ...failed, preparations: { "a-paper": { ...failed.preparations!["a-paper"],
    status: "commit_conflict", timed_out: false, resumable: true, error: "已准备的阅读内容发生变化，请重试。" } } };
  const { host } = setup([], initial, {
    resumePreparation: vi.fn(async () => readerSuccess(initial)),
    replanSource: vi.fn(async () => readerSuccess(initial)),
  });
  fireEvent.click(await screen.findByRole("button", { name: "A Paper" }));
  fireEvent.click(within(screen.getByLabelText("来源详情")).getByRole("button", { name: "重试" }));
  await waitFor(() => expect(host.resumePreparation).toHaveBeenCalledWith("a-paper", expect.any(String)));
  expect(host.replanSource).not.toHaveBeenCalled();
});
