import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AnswerVisual } from "./AnswerVisual";
import { chart, flow, scope, record, special } from "./fixtures";

afterEach(cleanup);

it("shows the body immediately and renders exact labels, values and missing cells", async () => {
  render(
    <AnswerVisual visual={record([chart])} scope={scope}>
      正文
    </AnswerVisual>,
  );
  expect(screen.getByText("正文")).toBeTruthy();
  const table = await screen.findByRole("table", {}, { timeout: 5000 });
  expect(table.textContent).toContain(special);
  expect(within(table).getByText("92.10")).toBeTruthy();
  expect(within(table).getByText("—")).toBeTruthy();
});

it("drops a record with unknown keys, malformed or oversize blocks, or another revision", async () => {
  const { readVisual } = await import("./contract");
  const invalid = [
    { ...record([]), schemaVersion: 2 },
    { ...record([chart]), answerRevision: "older" },
    record([{ ...chart, action: "run" }]),
    record([chart, chart, chart]),
    record([{ ...chart, title: "中".repeat(81) }]),
    record([{ ...chart, type: "html" }]),
    record([{ ...chart, id: "x".repeat(16384) }]),
    record([
      {
        ...chart,
        series: [
          { name: "A", points: Array(25).fill(chart.series[0].points[0]) },
        ],
      },
    ]),
  ];
  for (const visual of invalid) expect(readVisual(visual, scope)).toBeNull();
});

it("displays the ordered chart and flow, reports their modes and navigates evidence", async () => {
  const onEvidence = vi.fn(),
    onDisplayed = vi.fn();
  render(
    <AnswerVisual
      scope={scope}
      visual={record([chart, flow])}
      onEvidence={onEvidence}
      onDisplayed={onDisplayed}
    />,
  );
  const figures = await screen.findAllByRole("figure");
  expect(
    figures.map((f) => f.querySelector("figcaption")?.textContent),
  ).toEqual(["准确率", "处理流程"]);
  expect(
    within(figures[1]).getByRole("list", { name: "有向边" }).children,
  ).toHaveLength(4);
  fireEvent.click(within(figures[1]).getByRole("button", { name: "[e4]" }));
  expect(onEvidence).toHaveBeenCalledWith("e4");
  expect(onDisplayed.mock.calls.map((call) => call[0])).toEqual([
    { blockId: "accuracy", answerRevision: "r1", mode: "chart" },
    { blockId: "pipeline", answerRevision: "r1", mode: "flow" },
  ]);
});
it("keeps gaps in line series and keys long method labels to the chart axis", async () => {
  const { rerender, container } = render(
    <AnswerVisual
      scope={scope}
      visual={record([{ ...chart, chartType: "line" }])}
    />,
  );
  await screen.findByRole("table");
  expect(container.querySelectorAll(".visual-chart circle")).toHaveLength(2);
  expect(container.querySelectorAll(".visual-chart g line[stroke-width]")).toHaveLength(0);
  const long = "方法".repeat(36);
  rerender(
    <AnswerVisual
      scope={scope}
      visual={record([
        {
          ...chart,
          series: [
            {
              name: "准确率",
              points: [{ ...chart.series[0].points[0], method: long }],
            },
          ],
        },
      ])}
    />,
  );
  expect(await screen.findByText("1. " + long)).toBeTruthy();
  expect(container.querySelector(".visual-chart")).toBeTruthy();
});

it("keeps the body on serialization failure and recovers on the next record", async () => {
  const broken:unknown[]=[];
  broken.push(broken);
  const onCaughtError=vi.fn();
  const {rerender}=render(<AnswerVisual scope={scope} visual={broken}>原正文</AnswerVisual>,{onCaughtError});
  const {waitFor}=await import("@testing-library/react");
  await waitFor(()=>expect(onCaughtError).toHaveBeenCalled());
  expect(screen.getByText("原正文")).toBeTruthy();
  expect(screen.queryByRole("figure")).toBeNull();
  rerender(<AnswerVisual scope={scope} visual={record([flow])}>原正文</AnswerVisual>);
  expect(await screen.findByRole("figure")).toBeTruthy();
});

it("draws labelled residual-block operations and their directed edge", async () => {
  const { container } = render(<AnswerVisual scope={scope} visual={record([{ ...flow,
    nodes: [{ id: "a", label: "addition" }, { id: "b", label: "second nonlinearity" }],
    edges: [{ from: "a", to: "b", relation: "before", evidenceId: "e" }],
  }])} />);
  await screen.findByRole("figure");
  const svg = container.querySelector(".visual-flow");
  expect(svg?.textContent).toContain("addition");
  expect(svg?.textContent).toContain("second nonlinearity");
  expect(svg?.querySelector("[marker-end]")).toBeTruthy();
});

it("agrees with the Host on shared structural cases", async () => {
  const { default: cases } = await import("../../../../tests/fixtures/answer-visual-contract.json");
  const { readVisual } = await import("./contract");
  for (const { field, value, valid } of cases) {
    const current = field in scope ? { ...scope, [field]: value } : scope;
    const block = field in scope ? chart : { ...chart, [field]: value };
    expect(Boolean(readVisual({ ...record([block]), ...current }, current))).toBe(valid);
  }
});


it("places uneven samples on a numeric axis and preserves precise labels", async () => {
  const points = [1,2,10].map(n=>({...chart.series[0].points[0],method:n+" 轮",row:n+" 轮",value:String(n)}));
  const {container}=render(<AnswerVisual scope={scope} visual={record([{...chart,chartType:"line",series:[{name:"A",points}]}])}/>);
  await screen.findByRole("table");
  const [a,b,c] = Array.from(container.querySelectorAll("circle"),n=>Number(n.getAttribute("cx")));
  expect((c-b)/(b-a)).toBeCloseTo(8);
  expect(screen.getByText("10 轮")).toBeTruthy();
});
