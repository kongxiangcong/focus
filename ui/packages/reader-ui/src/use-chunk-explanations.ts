import { useCallback, useLayoutEffect, useRef, useState } from "react";
import type { ChunkExplanationEvent, ChunkExplanationRecord, ReaderChunk, ReaderHost } from "@focus/reader-contracts";

export interface ExplanationView extends Pick<ChunkExplanationRecord, "blocks" | "evidenceIndex"> {
  status: "streaming" | "ready" | "error" | "cancelled";
  message?: string;
}

function key(chunk: Pick<ReaderChunk, "sourceId" | "planId" | "chunkId" | "contentRevision">, version: number) {
  return JSON.stringify([chunk.sourceId, version, chunk.planId, chunk.chunkId, chunk.contentRevision]);
}

interface Attempt {
  sourceId: string;
  taskId?: string;
  seq: number;
  pending: ChunkExplanationEvent[];
}

export function useChunkExplanations(host: ReaderHost, sourceId: string, version?: number | null) {
  const [views, setViews] = useState<Record<string, ExplanationView>>({});
  const attempts = useRef(new Map<string, Attempt>());
  const cancel = useCallback((source: string, id: string) => {
    void host.cancelChunkExplanation?.(source, id).catch(() => {});
  }, [host]);
  useLayoutEffect(() => {
    setViews({});
    return () => {
      for (const attempt of attempts.current.values()) if (attempt.taskId) cancel(attempt.sourceId, attempt.taskId);
      attempts.current.clear();
    };
  }, [host, sourceId, version, cancel]);

  const receive = useCallback((event: ChunkExplanationEvent) => {
    const k = key(event.scope, event.scope.readingVersion);
    const attempt = attempts.current.get(k);
    if (!attempt) return;
    // The stream may deliver started and even completed before the POST resolves.
    if (!attempt.taskId) { attempt.pending.push(event); return; }
    if (attempt.taskId !== event.taskId || event.seq <= attempt.seq) return;
    attempt.seq = event.seq;
    if (event.kind !== "started" && event.kind !== "block") attempts.current.delete(k);
    setViews(old => {
      const current = old[k];
      if (!current) return old;
      let next: ExplanationView;
      switch (event.kind) {
        case "started": next = { ...current, evidenceIndex: event.evidenceIndex }; break;
        case "block": next = { ...current, blocks: [...current.blocks, event.block] }; break;
        case "completed": next = { ...event.record, status: "ready", message: event.rejected ? "部分讲解块未通过校验" : undefined }; break;
        case "failed": next = { ...current, status: "error", message: "讲解生成中断" }; break;
        case "cancelled": next = { ...current, status: "cancelled", message: "已停止生成" }; break;
      }
      return { ...old, [k]: next };
    });
  }, []);

  async function start(chunk: ReaderChunk, force = false) {
    if (!host.requestChunkExplanation || !version || !chunk.contentRevision) return;
    const k = key(chunk, version);
    if (attempts.current.has(k)) return;
    const attempt: Attempt = { sourceId, seq: -1, pending: [] };
    attempts.current.set(k, attempt);
    setViews(old => ({ ...old, [k]: { status: "streaming", evidenceIndex: {}, blocks: [] } }));
    try {
      const result = await host.requestChunkExplanation(sourceId, { chunkId: chunk.chunkId, planId: chunk.planId,
        readingVersion: version, contentRevision: chunk.contentRevision, force });
      if (!result.ok) throw new Error(result.error.message);
      const value = result.value;
      if (attempts.current.get(k) !== attempt) {
        if (!value.cached) cancel(sourceId, value.taskId);
        return;
      }
      if (value.cached) {
        attempts.current.delete(k);
        setViews(old => ({ ...old, [k]: { ...value.record, status: "ready" } }));
      } else {
        attempt.taskId = value.taskId;
        attempt.pending.splice(0).forEach(receive);
      }
    } catch (error) {
      if (attempts.current.get(k) !== attempt) return;
      attempts.current.delete(k);
      setViews(old => ({ ...old, [k]: { ...old[k], status: "error", message: String(error) } }));
    }
  }
  function stop(chunk: ReaderChunk) {
    const k = key(chunk, version!);
    const attempt = attempts.current.get(k);
    if (!attempt) return;
    attempts.current.delete(k);
    if (attempt.taskId) cancel(sourceId, attempt.taskId);
    setViews(old => ({ ...old, [k]: { ...old[k], status: "cancelled", message: "已停止生成" } }));
  }
  return { receive, start, stop, get: (chunk: ReaderChunk) => views[key(chunk, version!)] };
}
