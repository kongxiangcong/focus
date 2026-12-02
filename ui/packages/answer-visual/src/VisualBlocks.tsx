import { createContext, useContext, useEffect, useMemo, useRef } from "react";
import {
  createLibrary,
  defineComponent,
  Renderer,
} from "@openuidev/react-lang";
import { parseExpression, split, tokenize } from "@openuidev/lang-core";
import { z } from "zod";
import type { AnswerVisualProps, DisplayedVisual } from "./AnswerVisual";
import { readVisual, type Block } from "./contract";
import { ChartFigure, FlowFigure } from "./figures";
import "./visual.css";

const Context = createContext<{
  props: AnswerVisualProps;
  blocks: Block[];
} | null>(null);
function Figure({ encoded, kind }: { encoded: string; kind: Block["type"] }) {
  const { blocks, props } = useContext(Context)!;
  const block = blocks.find(
    (item) => item.type === kind && JSON.stringify(item) === encoded,
  );
  if (!block) throw Error("Unexpected visual");
  const language = props.language ?? "zh";
  return block.type === "chart" ? (
    <ChartFigure
      block={block}
      language={language}
      evidenceNumbers={props.evidenceNumbers}
      onEvidence={props.onEvidence}
    />
  ) : (
    <FlowFigure
      block={block}
      language={language}
      evidenceNumbers={props.evidenceNumbers}
      onEvidence={props.onEvidence}
    />
  );
}
const input = () => z.object({ encoded: z.string() });
const Chart = defineComponent({
  name: "Chart",
  description: "Static chart",
  props: input(),
  component: ({ props }) => <Figure encoded={props.encoded} kind="chart" />,
});
const Flow = defineComponent({
  name: "Flow",
  description: "Static flow",
  props: input(),
  component: ({ props }) => <Figure encoded={props.encoded} kind="flow" />,
});
const Answer = defineComponent({
  name: "Answer",
  description: "Ordered figures",
  props: z.object({ items: z.array(z.union([Chart.ref, Flow.ref])) }),
  component: ({ props, renderNode }) => (
    <div className="answer-figures">{renderNode(props.items)}</div>
  ),
});
const library = createLibrary({
  components: [Answer, Chart, Flow],
  root: "Answer",
});

function compile(blocks: Block[]) {
  const names = blocks.map((_, index) => "block" + index);
  const literals = blocks.map((block) => JSON.stringify(block));
  const kinds = blocks.map((block) =>
    block.type === "chart" ? "Chart" : "Flow",
  );
  const source = [
    "root = Answer([" + names.join(",") + "])",
    ...names.map(
      (id, i) =>
        id + " = " + kinds[i] + "(" + JSON.stringify(literals[i]) + ")",
    ),
  ].join("\n");
  const statements = split(tokenize(source));
  if (statements.length !== blocks.length + 1 || statements[0].id !== "root")
    return null;
  const root = parseExpression(statements[0].tokens);
  if (root.k !== "Comp" || root.name !== "Answer" || root.args.length !== 1)
    return null;
  const refs = root.args[0];
  if (
    refs.k !== "Arr" ||
    refs.els.length !== names.length ||
    !refs.els.every((ref, i) => ref.k === "Ref" && ref.n === names[i])
  )
    return null;
  for (const [i, stmt] of statements.slice(1).entries()) {
    const node = parseExpression(stmt.tokens);
    if (
      stmt.id !== names[i] ||
      node.k !== "Comp" ||
      node.name !== kinds[i] ||
      node.args.length !== 1 ||
      node.args[0].k !== "Str" ||
      node.args[0].v !== literals[i]
    )
      return null;
  }
  return source;
}
export function useDisplayed(blockId: string, mode: DisplayedVisual["mode"]) {
  const { props } = useContext(Context)!;
  const callback = useRef(props.onDisplayed);
  callback.current = props.onDisplayed;
  useEffect(
    () => {
      callback.current?.({
        blockId,
        mode,
        answerRevision: props.scope.answerRevision,
      });
    },
    [blockId, mode, props.scope.answerRevision],
  );
}
export default function VisualBlocks(props: AnswerVisualProps) {
  const data = useMemo(
    () => readVisual(props.visual, props.scope, props.evidenceNumbers),
    [props.visual, props.scope, props.evidenceNumbers],
  );
  const source = useMemo(
    () => (data?.blocks.length ? compile(data.blocks) : null),
    [data],
  );
  const failure = useRef(props.onFailure);
  failure.current = props.onFailure;
  const invalid = !data || (!!data.blocks.length && !source);
  useEffect(() => { if (invalid) failure.current?.(); }, [invalid, props.scope.answerRevision]);
  return source && data ? (
    <Context.Provider value={{ props, blocks: data.blocks }}>
      <Renderer library={library} isStreaming={false} response={source} />
    </Context.Provider>
  ) : null;
}
