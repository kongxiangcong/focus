import { createRoot } from "react-dom/client";
import { AnswerVisual } from "./src/AnswerVisual";
import { chart, flow, record, scope, trend } from "./src/fixtures";

const variants: Record<string, readonly unknown[]> = {
  bar: [chart],
  line: [trend],
  flow: [flow],
  pair: [chart, flow],
  empty: [],
};

const body = <p>正文先行。该样例比较同一测试集上的方法，并展示处理步骤。</p>;
const root = createRoot(document.getElementById("root")!);
function render() {
  const visual = record(variants[location.hash.slice(1)] ?? variants.pair);
  root.render(
    <AnswerVisual scope={scope} visual={visual}>
      {body}
    </AnswerVisual>,
  );
}
window.addEventListener("hashchange", render);
render();
