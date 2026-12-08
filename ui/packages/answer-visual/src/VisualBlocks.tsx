import { createContext, useContext, useEffect, useMemo, useRef } from "react";
import type { AnswerVisualProps, DisplayedVisual } from "./AnswerVisual";
import { readVisual } from "./contract";
import { ChartFigure, FlowFigure } from "./figures";
import "./visual.css";

const Context = createContext<AnswerVisualProps | null>(null);
export function useDisplayed(blockId: string, mode: DisplayedVisual["mode"]) {
  const props = useContext(Context)!;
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
  const failure = useRef(props.onFailure);
  failure.current = props.onFailure;
  const invalid = !data;
  useEffect(() => { if (invalid) failure.current?.(); }, [invalid, props.scope.answerRevision]);
  const figureProps = { language: props.language ?? "zh", evidenceNumbers: props.evidenceNumbers, onEvidence: props.onEvidence };
  return data?.blocks.length ? (
    <Context.Provider value={props}>
      <div className="answer-figures">{data.blocks.map(block => block.type === "chart"
        ? <ChartFigure key={block.id} block={block} {...figureProps} />
        : <FlowFigure key={block.id} block={block} {...figureProps} />)}</div>
    </Context.Provider>
  ) : null;
}
