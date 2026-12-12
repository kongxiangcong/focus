import type { ReactNode } from "react";
import { ChunkExplanation } from "@focus/answer-visual";
import type { ReaderMessage, ExplanationEvidenceEntry } from "@focus/reader-contracts";
import { messageEvidence } from "./source-evidence";
import { MarkdownContent } from "./MarkdownContent";

export function inlineFigures(message: ReaderMessage, sourceId: string, bundle: string, discussionId: string) {
  if (!message.illustrations?.length || message.role !== "assistant" || message.sourceDeleted ||
    message.sourceId !== sourceId || message.discussionId !== discussionId) return;
  const refs = messageEvidence(message, {sourceId}, discussionId);
  const index: Record<string, ExplanationEvidenceEntry> = Object.create(null);
  for (const ref of refs) if (ref.bundleVersion === bundle && ref.relation === "supports")
    index[ref.evidenceId] = {quote:ref.quote.exact,lines:ref.sourceLines,kind:"prose",role:"current"};
  const inserts = new Map<string,ReactNode[]>();
  for (const {after,block,revision} of message.illustrations) {
    if (!index[after] || revision !== message.answerRevision || !block || !["matrix","decision","timeline","formula","sourceTable","sourceFigure","layers"].includes(block.type)) continue;
    const group = inserts.get(after) ?? [];
    group.push(<ChunkExplanation inline key={block.id} blocks={[block]} evidenceIndex={index}
      renderMarkdown={text => <MarkdownContent text={text} sourceId={sourceId} bundleVersion={bundle} />} />);
    inserts.set(after,group);
  }
  return inserts;
}
