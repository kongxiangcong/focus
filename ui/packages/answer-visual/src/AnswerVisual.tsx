import { Component, lazy, Suspense, type ReactNode } from "react";

const VisualBlocks = lazy(() => import("./VisualBlocks"));
export interface AnswerVisualScope {
  sourceId: string;
  bundleVersion: string;
  discussionId: string;
  messageId: string;
  answerRevision: string;
}
export interface DisplayedVisual {
  blockId: string;
  answerRevision: string;
  mode: "chart" | "table" | "flow" | "edges";
}
export interface AnswerVisualProps {
  visual: unknown;
  scope: AnswerVisualScope;
  children?: ReactNode;
  language?: string;
  evidenceNumbers?: Readonly<Record<string, number>>;
  onFailure?: () => void;
  onEvidence?: (id: string) => void;
  onDisplayed?: (item: DisplayedVisual) => void;
}
class VisualBoundary extends Component<
  { children: ReactNode; visual: unknown; onFailure?: () => void },
  { failed: boolean; visual: unknown }
> {
  state = { failed: false, visual: this.props.visual };
  static getDerivedStateFromProps(
    props: { visual: unknown },
    state: { visual: unknown },
  ) {
    return props.visual !== state.visual
      ? { failed: false, visual: props.visual }
      : null;
  }
  componentDidCatch() {
    this.props.onFailure?.();
  }
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}
export function AnswerVisual({ children, ...props }: AnswerVisualProps) {
  return (
    <>
      {children}
      {props.visual != null && (
        <VisualBoundary visual={props.visual} onFailure={props.onFailure}>
          <Suspense fallback={null}>
            <VisualBlocks {...props} />
          </Suspense>
        </VisualBoundary>
      )}
    </>
  );
}

export { ChunkExplanation } from "./ChunkExplanation";
