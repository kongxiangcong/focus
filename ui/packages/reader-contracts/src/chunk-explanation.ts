export type Tone = "slate" | "blue" | "teal" | "amber";

export interface FlowNode {
  id: string;
  label: string;
  sub?: string;
  role: "input" | "process" | "branch" | "store" | "output";
  layer: number;
  group?: string;
  evidence: string[];
}

export interface FlowEdge {
  from: string;
  to: string;
  label?: string;
  dashed?: boolean;
  evidence?: string[];
}

export interface FlowGroup {
  id: string;
  label: string;
  tone: Tone;
}

export interface FlowGraphBlock {
  id: string;
  type: "flowgraph";
  title: string;
  caption?: string;
  direction?: "TB" | "LR";
  groups?: FlowGroup[];
  nodes: FlowNode[];
  edges: FlowEdge[];
  caveat?: string;
  illustrative?: boolean;
  assumptions?: string[];
}

export interface LayerItem {
  name: string;
  tag?: string;
  keeps: string[];
  drops?: string[];
  evidence: string[];
}

export interface LayersBlock {
  id: string;
  type: "layers";
  title: string;
  caption?: string;
  variant: "funnel" | "nested";
  items: LayerItem[];
  caveat?: string;
  illustrative?: boolean;
  assumptions?: string[];
}

export interface ScaleTrack {
  label: string;
  sub?: string;
  start: number;
  end: number;
  tone: Tone;
  tag?: string;
  evidence: string[];
}

export interface ScaleBlock {
  id: string;
  type: "scale";
  title: string;
  caption?: string;
  threshold?: { label: string; pos: number };
  tracks: ScaleTrack[];
  caveat?: string;
  illustrative?: boolean;
  assumptions?: string[];
}

export interface MatrixCell {
  text: string;
  tone?: "neutral" | "accent" | "good" | "warn";
}

export interface MatrixRow {
  dimension: string;
  cells: MatrixCell[];
  evidence: string[];
}

export interface MatrixBlock {
  id: string;
  type: "matrix";
  title: string;
  caption?: string;
  subjects: string[];
  rows: MatrixRow[];
  caveat?: string;
  illustrative?: boolean;
  assumptions?: string[];
}

export interface ExplanationEvidenceEntry {
  role: "current" | "neighbor_prev" | "neighbor_next";
  lines: readonly [number, number];
  quote: string;
  kind: "heading" | "prose" | "table_whole" | "table_row" | "code_block" | "math";
}

export type TextBlock = {
  id: string;
  type: "text";
  markdown: string;
  evidence: string[];
  illustrative?: boolean;
  assumptions?: string[];
};

export type DecisionBranch = {
  when: string;
  action: string;
  outcome?: string;
  terminal: boolean;
  evidence: string[];
};

export type DecisionBlock = {
  id: string;
  type: "decision";
  title: string;
  question: string;
  context?: string;
  branches: DecisionBranch[];
  caveat?: string;
  illustrative?: boolean;
  assumptions?: string[];
};

interface StaticFigure {
  id: string;
  title: string;
  caption?: string;
  caveat?: string;
  illustrative?: never;
  assumptions?: never;
}
export type StaticBlock = StaticFigure & (
  | {type:"timeline"; events:{when:string; lane?:string; action:string; boundary?:boolean; evidence:string[]}[]}
  | {type:"formula"; latex:string; terms:{symbol:string; meaning:string; evidence:string[]}[]}
  | {type:"sourceTable"; evidence:string[]}
  | {type:"sourceFigure"; evidence:string[]; notes:string[]}
);
export type ExplanationBlock =
  | StaticBlock
  | TextBlock
  | FlowGraphBlock
  | LayersBlock
  | ScaleBlock
  | MatrixBlock
  | DecisionBlock;

export interface ChunkExplanationScope {
  sourceId: string;
  planId: string;
  chunkId: string;
  bundleVersion: string;
  readingVersion: number;
  contentRevision: string;
}

export type RequestChunkExplanationInput = Pick<ChunkExplanationScope,
  "planId" | "chunkId" | "readingVersion" | "contentRevision"> & { question?: string; force?: boolean };
export interface ChunkExplanationRecord {
  schemaVersion: 2;
  scope: ChunkExplanationScope;
  contextPackHash: string;
  promptVersion: string;
  question: string | null;
  blocks: readonly ExplanationBlock[];
  evidenceIndex: Record<string, ExplanationEvidenceEntry>;
  completedAt: string;
  rejected?: number;
}
export type ChunkExplanationStart =
  | { cached: true; record: ChunkExplanationRecord }
  | { cached: false; taskId: string; scope: ChunkExplanationScope };
export type ChunkExplanationEvent = { scope: ChunkExplanationScope; taskId: string; seq: number } & (
  | { kind: "started"; evidenceIndex: ChunkExplanationRecord["evidenceIndex"] }
  | { kind: "block"; block: ExplanationBlock }
  | { kind: "completed"; record: ChunkExplanationRecord; rejected: number }
  | { kind: "failed" | "cancelled" }
);
