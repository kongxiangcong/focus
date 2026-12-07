import catalog from "../../../../host/prompts/chunk_explanation_catalog.json";
import type { ExplanationBlock, ExplanationEvidenceEntry } from "./chunk-explanation";

interface Rule {
  enum?: string[];
  type?: string;
  properties?: Record<string, Rule>;
  required?: string[];
  items?: Rule;
  minItems?: number;
  maxItems?: number;
  minimum?: number;
  maximum?: number;
  maxLength?: number;
}
const object = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

function matches(value: unknown, rule: Rule, index: Record<string, ExplanationEvidenceEntry>): boolean {
  if (rule.enum) return typeof value === "string" && rule.enum.includes(value);
  switch (rule.type) {
    case "object": {
      const fields = rule.properties!;
      return object(value) && rule.required!.every(k => Object.hasOwn(value, k)) &&
        Object.entries(value).every(([k, v]) => Object.hasOwn(fields, k) && matches(v, fields[k], index)) &&
        (!Array.isArray(value.evidence) || value.evidence.every(id => Object.hasOwn(index, id)));
    }
    case "array": return Array.isArray(value) && value.length >= rule.minItems! &&
      value.length <= (rule.maxItems ?? Infinity) && value.every(v => matches(v, rule.items!, index));
    case "string": return typeof value === "string" && !!value.trim() && [...value].length <= (rule.maxLength ?? Infinity);
    case "boolean": return typeof value === "boolean";
    default: return typeof value === "number" && (rule.type !== "integer" || Number.isInteger(value)) &&
      value >= rule.minimum! && value <= rule.maximum!;
  }
}

export function validExplanationBlock(value: unknown, index: Record<string, ExplanationEvidenceEntry>, seen: Set<string>): value is ExplanationBlock {
  if (!object(value) || typeof value.type !== "string" || !Object.hasOwn(catalog, value.type) ||
      !matches(value, catalog[value.type as keyof typeof catalog], index) ||
      new TextEncoder().encode(JSON.stringify(value)).length > 16384) return false;
  const block = value as unknown as ExplanationBlock;
  if (seen.has(block.id) || (block.illustrative && !block.assumptions?.length)) return false;
  if (block.type === "text" && /^\s*(?:`{3,}|~{3,})\s*mermaid\b/im.test(block.markdown)) return false;
  if (block.type === "flowgraph") {
    const nodes = new Set(block.nodes.map(n => n.id)), groups = new Set(block.groups?.map(g => g.id));
    if (nodes.size !== block.nodes.length || groups.size !== (block.groups?.length ?? 0) ||
        block.nodes.some(n => n.group && !groups.has(n.group)) ||
        block.edges.some(e => e.from === e.to || !nodes.has(e.from) || !nodes.has(e.to))) return false;
  }
  if (block.type === "matrix" && block.rows.some(r => r.cells.length !== block.subjects.length)) return false;
  if (block.type === "scale" && block.tracks.some(t => t.start >= t.end)) return false;
  seen.add(block.id);
  return true;
}
