import type { ReadingWindow } from "@focus/reader-contracts";
import { afterEach, describe, expect, it, vi } from "vitest";

import { HttpReaderHost } from "./http-reader-host";

const completedWindow: ReadingWindow = {
  status: "completed",
  source: { sourceId: "fixture-paper", title: "Fixture Paper", topicId: null },
  current: null,
  history: [],
  conversation: [],
};

it("binds both new-tab source links to the active instance", () => {
  const host = new HttpReaderHost({ baseUrl: "", instanceId: "bound" });
  expect(host.sourceContentUrl("A B")).toBe("/library/sources/A%20B/content?instance=bound");
  expect(host.sourceOriginalUrl("A B", "v1")).toBe("/library/sources/A%20B/original?instance=bound&bundle=v1");
  expect(new HttpReaderHost({ baseUrl: "" }).sourceContentUrl("A")).toBe("/library/sources/A/content");
});

it("merges a Continue update into its acknowledged window and retains workbench fields", async () => {
  const workspace = { workspaceId: "workspace", instanceId: "instance", path: "/workspace" };
  const baseline = { ...completedWindow, revision: 12, readingRevision: 3, sessionId: "session",
    workspace, readingVersion: 1, workItems: [], clearableStatusTokens: ["finish-task"] };
  const readingOperation = { operation: "continue", source_id: "fixture-paper", reading_revision: 4 };
  const reading = { ...completedWindow, revision: 13, readingRevision: 4, sessionId: "session",
    workspace, readingVersion: 1, readingOperation };
  const fetch = vi.fn<typeof globalThis.fetch>()
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: baseline })))
    .mockImplementation(async () => new Response(JSON.stringify({
      ok: true, value: { readingUpdate: { baseRevision: 12, window: reading } },
    })));
  const host = new HttpReaderHost({ baseUrl: "", fetch, instanceId: "instance" });
  await host.getReadingWindow();
  const input = { requestId: "advance-1", sessionId: "session", receipt: {
    sourceId: "fixture-paper", planId: "plan-001", chunkId: "chunk-001", readingRevision: 3,
  } };
  expect(await host.continueReading(input)).toMatchObject({
    ok: true, value: { revision: 13, readingOperation, clearableStatusTokens: ["finish-task"] },
  });
  expect(JSON.parse(fetch.mock.calls[1][1]?.body as string).readingWindowRevision).toBe(12);
  expect(await host.continueReading(input)).toMatchObject({ ok: false, error: { code: "invalid-response" } });
  expect(JSON.parse(fetch.mock.calls[2][1]?.body as string).readingWindowRevision).toBeUndefined();
});

it('clears status notifications through the bound Host and decodes inbox dismissal', async () => {
  const boundWindow = { ...completedWindow, workspace: { workspaceId: 'workspace', instanceId: 'instance', path: '/workspace' } };
  const fetch = vi.fn<typeof globalThis.fetch>()
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: boundWindow })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: [{
      item_id: 'item', file_name: 'paper.pdf', status: 'failed', topic_title: null,
      topic_id: null, source_id: null, document_status: 'failed', topic_status: 'not_started', dismissed: true,
    }] })));
  const host = new HttpReaderHost({ baseUrl: 'http://127.0.0.1:4317', fetch, instanceId: 'instance' });
  expect(await host.clearFinishedStatuses('clear-1', ['failure-token'])).toEqual({ ok: true, value: boundWindow });
  const [, request] = fetch.mock.calls[0];
  expect(request?.method).toBe('POST');
  expect(new Headers(request?.headers).get('X-FOCUS-Instance')).toBe('instance');
  expect(JSON.parse(request?.body as string)).toEqual({ requestId: 'clear-1', clearableStatusTokens: ['failure-token'] });
  expect(await host.listInbox()).toMatchObject({ ok: true, value: [{ itemId: 'item', dismissed: true }] });
});

it('accepts batches without an associated topic, including control responses', async () => {
  const batch = {
    batchId: 'deleted-topic-batch', topicId: null, status: 'partial', error: null,
    items: [{ itemId: 'deleted-item', fileName: 'paper.pdf', sourceId: null,
      status: 'deleted', ingestionStatus: 'cancelled', blog: null, error: null }],
  };
  const fetch = vi.fn<typeof globalThis.fetch>()
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: [batch] })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: batch })));
  const host = new HttpReaderHost({ baseUrl: 'http://127.0.0.1:4317', fetch });
  expect(await host.listBatches()).toEqual({ ok: true, value: [batch] });
  expect(await host.controlBatch(batch.batchId, 'stop', 'request-1')).toEqual({ ok: true, value: batch });
});

it.each([undefined, 123, {}])('rejects a malformed batch topic %j', async topicId => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({
    ok: true, value: [{ batchId: 'batch', topicId, status: 'partial', items: [], error: null }],
  })));
  const host = new HttpReaderHost({ baseUrl: '', fetch });
  expect(await host.listBatches()).toMatchObject({ ok: false, error: { code: 'invalid-response' } });
});

describe("HttpReaderHost", () => {
  it("normalizes the HTTP host behind ReaderHost", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(
      new Response(JSON.stringify({ ok: true, value: completedWindow }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317/", fetch });

    const result = await host.getReadingWindow();

    expect(result).toEqual({ ok: true, value: completedWindow });
    expect(fetch).toHaveBeenCalledWith("http://127.0.0.1:4317/reader/window", {
      method: "GET",
      signal: undefined,
    });
  });

  it("rejects a successful HTTP envelope with an invalid body", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(
      new Response(JSON.stringify({ ok: true, value: { status: "reading" } }), { status: 200 }),
    );
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });

    const result = await host.getReadingWindow();

    expect(result).toEqual({
      ok: false,
      error: {
        code: "invalid-response",
        message: "The Focus host returned an invalid response.",
        retryable: false,
      },
    });
  });

  it("rejects empty and oversized files before sending a body or starting progress polling", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>();
    const host = new HttpReaderHost({ baseUrl: "", fetch });
    const empty = new File([], "empty.pdf");
    const large = new File(["%PDF"], "large.pdf");
    Object.defineProperty(large, "size", { value: 200 * 1024 * 1024 + 1 });
    for (const file of [empty, large, new File(["%PDF"], "x".repeat(180) + ".pdf")]) {
      const message = file === empty ? "文件为空" : file === large ? "200 MB" : "文件名";
      const error = { ok: false, error: { message: expect.stringContaining(message), retryable: false } };
      expect(await host.stageIngestion(file, {}, undefined, vi.fn())).toMatchObject(error);
      expect(await host.upload(file)).toMatchObject(error);
    }
    expect(fetch).not.toHaveBeenCalled();
  });

  it("diagnoses a lost transfer response without ever replaying the upload", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: {
        bound: true, workspace: { instanceId: "switched" },
      } })));
    const host = new HttpReaderHost({ baseUrl: "", instanceId: "original", fetch });
    expect(await host.stageIngestion(new File(["%PDF"], "paper.pdf"), {})).toMatchObject({
      ok: false, error: { message: expect.stringContaining("工作区已更换"), retryable: false },
    });
    expect(fetch.mock.calls.map(([url, init]) => [url, init?.method ?? "GET"])).toEqual([
      ["/library/inbox?name=paper.pdf", "POST"], ["/reader/workspace", "GET"],
    ]);
    const controller = new AbortController();
    controller.abort();
    fetch.mockRejectedValueOnce(new TypeError("aborted"));
    expect(await host.stageLink("https://example.org", {}, controller.signal)).toMatchObject({
      ok: false, error: { message: "已取消上传。" },
    });
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("posts links as JSON and preserves the rejection message", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({
      ok: false, error: { code: "link_login", message: "需要登录", retryable: false },
    }), { status: 422 }));
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });
    const signal = new AbortController().signal;
    const result = await host.stageLink("https://example.org/story", { topicTitle: "研究" }, signal);
    expect(fetch.mock.calls[0][0]).toBe("http://127.0.0.1:4317/library/inbox/link");
    expect(fetch.mock.calls[0][1]!.signal).toBe(signal);
    expect(JSON.parse(fetch.mock.calls[0][1]!.body as string)).toEqual({ url: "https://example.org/story", topicTitle: "研究" });
    expect(result).toMatchObject({ ok: false, error: { message: "需要登录", retryable: false } });
  });

  it("tracks a slow upload without repeating it, and stops polling after a rejection", async () => {
    vi.useFakeTimers();
    try {
      let finish!: (result: Response) => void;
      const progress = { stage: "model", completed: 0, total: 0 };
      const fetch = vi.fn<typeof globalThis.fetch>()
        .mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve; }))
        .mockRejectedValueOnce(new Error("temporary network error"))
        .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: progress })));
      const report = vi.fn();
      const host = new HttpReaderHost({ baseUrl: "http://localhost", instanceId: "work", fetch });
      const pending = host.stageLink("https://example.org/story", {}, undefined, report);
      await vi.advanceTimersByTimeAsync(2600);
      expect(fetch).toHaveBeenCalledTimes(3);
      const id = new Headers(fetch.mock.calls[0][1]?.headers).get("X-FOCUS-Transfer");
      expect(id).toHaveLength(36);
      for (const [url, init] of fetch.mock.calls.slice(1)) {
        expect(url).toBe("http://localhost/library/inbox/transfer");
        expect(new Headers(init?.headers).get("X-FOCUS-Transfer")).toBe(id);
        expect(new Headers(init?.headers).get("X-FOCUS-Instance")).toBe("work");
      }
      expect(report).toHaveBeenCalledExactlyOnceWith(progress);
      finish(new Response(JSON.stringify({ ok: false, error: { message: "登录受限" } }), { status: 422 }));
      expect(await pending).toMatchObject({ ok: false, error: { message: "登录受限" } });
      await vi.advanceTimersByTimeAsync(5000);
      expect(fetch).toHaveBeenCalledTimes(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it("uses the Inbox API and keeps staging separate from confirmation and processing", async () => {
    const item = { item_id: "abc", file_name: "paper.pdf", status: "awaiting_confirmation", topic_title: null, topic_id: "systems", source_id: null, document_status: "not_started", topic_status: "not_started" };
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({ ok: true, value: item })));
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });
    const pdf = new File(["%PDF"], "paper.pdf", { type: "application/pdf" });
    const controller = new AbortController();
    await host.stageIngestion(pdf, { topicId: "systems" }, controller.signal);
    expect(fetch.mock.calls[0][1]?.signal).toBe(controller.signal);
    await host.confirmIngestion("abc", true);
    await host.processIngestion("abc", "request-1");
    expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
      "http://127.0.0.1:4317/library/inbox?name=paper.pdf&topicId=systems",
      "http://127.0.0.1:4317/library/inbox/abc/confirm",
      "http://127.0.0.1:4317/library/inbox/abc/process",
    ]);
    expect(JSON.parse(fetch.mock.calls[1][1]!.body as string)).toEqual({ generateBlog: true });
  });

  it("keeps the verified title separate from the link snapshot's filename", async () => {
    const item = { item_id: "web", file_name: "Go maps in action.html", status: "awaiting_confirmation",
      link: { url: "https://go.dev/blog/maps", title: "Go maps in action" }, topic_title: null, topic_id: null,
      source_id: null, document_status: "not_started", topic_status: "not_started" };
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({ ok: true, value: item })));
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });
    expect(await host.stageLink(item.link.url, {})).toMatchObject({ ok: true, value: {
      fileName: item.file_name, sourceTitle: item.link.title,
    } });
  });

  it("sends generation and artifact retry as POST with the requested IDs", async () => {
    const status = {
      sourceId: "fixture-paper", generated: true, artifacts: {}, warnings: [],
    };
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async () =>
      new Response(JSON.stringify({ ok: true, value: status })),
    );
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });

    expect((await host.generateBlog("fixture-paper", "generate-1")).ok).toBe(true);
    expect((await host.regenerateBlog("fixture-paper", "retry-1", "reading_blog")).ok).toBe(true);
    expect((await host.cancelBlog("fixture-paper")).ok).toBe(true);
    expect(fetch.mock.calls).toEqual([
      ["http://127.0.0.1:4317/library/sources/fixture-paper/blog/generate", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ requestId: "generate-1" }),
      }],
      ["http://127.0.0.1:4317/library/sources/fixture-paper/blog/regenerate", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ requestId: "retry-1", artifact: "reading_blog" }),
      }],
      ["http://127.0.0.1:4317/library/sources/fixture-paper/blog/cancel", {
        method: "POST", headers: { "content-type": "application/json" }, body: "{}",
      }],
    ]);
  });

  it("rejects a successful Inbox envelope whose value is not an array", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(
      new Response(JSON.stringify({ ok: true, value: { item_id: "not-a-list" } })),
    );
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });

    const result = await host.listInbox();

    expect(result).toEqual({
      ok: false,
      error: { code: "invalid-response", message: "Inbox 响应格式错误", retryable: false },
    });
  });

  it("sends an explicit resubmission with its risk choice and decodes the risk state", async () => {
    const item = {
      item_id: "abc", file_name: "paper.pdf", status: "status_check_required",
      topic_title: null, topic_id: "systems", source_id: null,
      document_status: "not_started", topic_status: "not_started",
      remote_reference: false, resubmit_risk: { choice_id: "choice-1" },
    };
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(
      new Response(JSON.stringify({ ok: true, value: item })),
    );
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });

    const result = await host.resubmitIngestion("abc", "request-1", "choice-1");

    expect(result).toEqual({
      ok: true,
      value: {
        itemId: "abc", fileName: "paper.pdf", status: "status_check_required",
        topicTitle: null, topicId: "systems", sourceId: null,
        documentStatus: "not_started", topicStatus: "not_started",
        remoteReference: false, resubmitRisk: { choiceId: "choice-1" },
      },
    });
    expect(fetch).toHaveBeenCalledWith("http://127.0.0.1:4317/library/inbox/abc/resubmit", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ requestId: "request-1", riskChoiceId: "choice-1" }),
    });
  });
});


afterEach(() => vi.unstubAllGlobals());
it.each([true, false])("holds draft acceptance until the Backend probe resolves (success %s)", async success => {
  const run = { runId: "first-run", status: "running", backendVerification: "checking",
    pendingMessageId: "first-question", error: null, approvals: [], activity: [] };
  const checking = { ...completedWindow, agent: { run, catalog: { sources: [], topics: [] } } };
  const resolved = { ...checking, agent: { ...checking.agent, run: {
    ...run, backendVerification: success ? "passed" : "failed",
    status: success ? "completed" : "failed", error: success ? null : "无法读取临时原文。",
  } } };
  const fetch = vi.fn<typeof globalThis.fetch>()
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: checking })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, value: resolved })));
  const host = new HttpReaderHost({ baseUrl: "", fetch });
  const result = await host.sendMessage({ receipt: null, content: "保留这条草稿", requestId: "first-question" });

  expect(fetch.mock.calls.map(([url, options]) => [url, options?.method])).toEqual([
    ["/reader/messages", "POST"], ["/reader/window", "GET"],
  ]);
  expect(result).toEqual(success ? { ok: true, value: resolved } : {
    ok: false, error: { code: "unavailable", message: "无法读取临时原文。", retryable: true },
  });
});

it("sends both HTTP actions without randomUUID and preserves supplied retry IDs", async () => {
  const getRandomValues = globalThis.crypto.getRandomValues.bind(globalThis.crypto);
  vi.stubGlobal("crypto", { getRandomValues });
  const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async () =>
    new Response(JSON.stringify({ ok: true, value: completedWindow })));
  const host = new HttpReaderHost({ baseUrl: "http://192.168.1.10:4317", fetch });
  const receipt = { sourceId: "fixture-paper", planId: "plan-001", chunkId: "chunk-001" };
  expect((await host.continueReading({ receipt })).ok).toBe(true);
  expect((await host.sendMessage({ receipt, content: "解释这段" })).ok).toBe(true);
  const ids = fetch.mock.calls.map(([, init]) => JSON.parse(init!.body as string).requestId);
  expect(ids[0]).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
  expect(ids[1]).toMatch(/^[a-f0-9-]{36}$/);
  expect(ids[1]).not.toBe(ids[0]);
  await host.continueReading({ receipt, requestId: ids[0] });
  expect(JSON.parse(fetch.mock.calls[2][1]!.body as string).requestId).toBe(ids[0]);
});


it("dismisses only the referenced preparation attempt through its dedicated endpoint", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({ ok: true, value: completedWindow }), { status: 200 }));
  const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });
  expect(await host.dismissPreparation("Model A-paper", "attempt-1")).toEqual({ ok: true, value: completedWindow });
  expect(fetch).toHaveBeenCalledWith("http://127.0.0.1:4317/library/sources/Model%20A-paper/preparation/dismiss", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ attempt: "attempt-1" }),
  });
});

it("posts independent library display title through Source management", async () => {
  const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(
    new Response(JSON.stringify({ ok: true, value: completedWindow }), { status: 200 })
  );
  const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });
  expect((await host.saveSourceDetails("fixture-paper", "Official Title", ["topic"], "edit-12345", "My Display")).ok).toBe(true);
  expect(fetch).toHaveBeenCalledWith("http://127.0.0.1:4317/library/sources/fixture-paper/manage", expect.objectContaining({
    method: "POST", body: JSON.stringify({
      title: "Official Title", topicIds: ["topic"], requestId: "edit-12345", displayTitle: "My Display",
    }),
  }));
});

it("preserves explicit annotation occupancy conflicts from HTTP", async () => {
  for (const code of ["highlight_overlap", "note_sentence_overlap"]) {
    const error = { code, message: "Range occupied", retryable: false };
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({ ok: false, error }), { status: 409 }));
    const host = new HttpReaderHost({ baseUrl: "http://127.0.0.1:4317", fetch });
    expect(await host.changeHighlight("fixture-paper", "highlight", "undo", 2, "overlap-request")).toEqual({ ok: false, error });
  }
});

it("merges real subscription text frames and reconnects from an authoritative baseline after gaps", () => {
  class Stream {
    static instances: Stream[] = [];
    handlers = new Map<string, (event: { data: string }) => void>();
    close = vi.fn(); onerror: unknown;
    constructor() { Stream.instances.push(this); }
    addEventListener(name: string, handler: (event: {data:string}) => void) { this.handlers.set(name,handler); }
    emit(name:string, value:unknown) { this.handlers.get(name)?.({data:JSON.stringify(value)}); }
  }
  vi.stubGlobal("EventSource", Stream);
  try {
    const listener = vi.fn();
    const host = new HttpReaderHost({baseUrl:"",instanceId:"instance"});
    const close = host.subscribe(listener);
    const initial = {...completedWindow, revision:1, sessionId:"session",workspace:{workspaceId:"w",instanceId:"instance",path:"/fixture"}};
    const first = Stream.instances[0]; first.emit("snapshot",{ok:true,value:initial});
    first.emit("text",{baseRevision:1,revision:2,sessionId:"session",instanceId:"instance",messages:[{messageId:"reply",role:"assistant",chunkId:"",content:"abcd"}],run:null});
    expect(listener.mock.calls.at(-1)?.[0].value.conversation[0].content).toBe("abcd");
    first.emit("text",{baseRevision:0,revision:3,sessionId:"session",instanceId:"instance",messages:[],run:null});
    expect(first.close).toHaveBeenCalled(); expect(Stream.instances).toHaveLength(2);
    const calls = listener.mock.calls.length;
    first.emit("snapshot",{ok:true,value:initial});
    expect(listener).toHaveBeenCalledTimes(calls);
    Stream.instances[1].emit("snapshot",{ok:true,value:{...initial,revision:4}});
    close();
    Stream.instances[1].emit("snapshot",{ok:true,value:initial});
    expect(listener.mock.calls.at(-1)?.[0].value.revision).toBe(4);
  } finally { vi.unstubAllGlobals(); }
});
