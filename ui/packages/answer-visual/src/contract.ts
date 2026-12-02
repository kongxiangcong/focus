import { z } from "zod";
import type { AnswerVisualScope } from "./AnswerVisual";

const id = z.string().regex(/[^\p{White_Space}\u001c-\u001f\uFEFF]/u);
const label = id.refine((value) => Array.from(value).length <= 80);
const point = z.strictObject({
  method: label,
  metric: label,
  unit: label,
  value: z
    .string()
    .regex(/^-?\d+(?:\.\d+)?$/)
    .nullable(),
  row: label,
  column: label,
  evidenceId: id,
});
const chart = z
  .strictObject({
    id,
    type: z.literal("chart"),
    title: label,
    chartType: z.enum(["bar", "line"]),
    condition: label,
    series: z
      .array(
        z.strictObject({ name: label, points: z.array(point).min(1).max(24) }),
      )
      .min(1)
      .max(24),
  })
  .refine((block) => {
    const points = block.series.flatMap((s) => s.points);
    return (
      points.length <= 24 &&
      points.every(
        (p) => p.metric === points[0].metric && p.unit === points[0].unit && p.column === points[0].column,
      ) &&
      block.series.every(
        (s) => new Set(s.points.map((p) => p.method)).size === s.points.length,
      ) &&
      new Set(block.series.map((s) => s.name)).size === block.series.length
    );
  });
const flow = z
  .strictObject({
    id,
    type: z.literal("flow"),
    title: label,
    arrowMeaning: label,
    nodes: z.array(z.strictObject({ id, label })).min(1).max(12),
    edges: z
      .array(
        z.strictObject({ from: id, to: id, relation: label, evidenceId: id }),
      )
      .min(1)
      .max(20),
  })
  .refine((block) => {
    const ids = new Set(block.nodes.map((node) => node.id));
    return (
      ids.size === block.nodes.length &&
      block.edges.every((edge) => edge.from !== edge.to && ids.has(edge.from) && ids.has(edge.to)) &&
      new Set(block.edges.flatMap(edge => [edge.from, edge.to])).size === ids.size
    );
  });
const schema = z
  .strictObject({
    schemaVersion: z.literal(1),
    sourceId: id,
    bundleVersion: id,
    discussionId: id,
    messageId: id,
    answerRevision: id,
    blocks: z.array(z.discriminatedUnion("type", [chart, flow])).max(2),
  })
  .refine(
    (value) =>
      new Set(value.blocks.map((b) => b.id)).size === value.blocks.length,
  );
export type Block = z.infer<typeof chart> | z.infer<typeof flow>;
export function readVisual(input: unknown, scope: AnswerVisualScope, evidenceNumbers?: Readonly<Record<string, number>>) {
  const encoded = JSON.stringify(input);
  if (!encoded || new TextEncoder().encode(encoded).length > 16384) return null;
  const result = schema.safeParse(input);
  if (!result.success) return null;
  for (const key of [
    "sourceId",
    "bundleVersion",
    "discussionId",
    "messageId",
    "answerRevision",
  ] as const)
    if (result.data[key] !== scope[key]) return null;
  if (evidenceNumbers && result.data.blocks.some(block => {
    const items = block.type === "chart" ? block.series.flatMap(s => s.points) : block.edges;
    return items.some(item => !Object.hasOwn(evidenceNumbers, item.evidenceId));
  })) return null;
  return result.data;
}
