import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MarkdownContent } from "./MarkdownContent";
import { domAnnotatableText } from "./annotatable-text";

const renderDiagram = vi.hoisted(() => vi.fn());
vi.mock("mermaid", () => ({ default: { initialize: vi.fn(), render: renderDiagram } }));
afterEach(() => { cleanup(); renderDiagram.mockReset(); });

it("renders a Mermaid fence and preserves its annotatable source exactly once", async () => {
  renderDiagram.mockResolvedValue({ svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 80"><title>数据路径</title></svg>' });
  const { container } = render(<MarkdownContent text={"前\n\n```mermaid\nflowchart LR\nA --> B\n```\n\n后"} />);
  expect(await screen.findByRole("img", { name: "数据路径" })).toBeInTheDocument();
  expect(domAnnotatableText(container).text).toBe("前\nflowchart LR\nA --> B\n\n后");
});

it("keeps invalid Mermaid readable and leaves other code fences alone", async () => {
  renderDiagram.mockRejectedValue(new Error("parse error"));
  render(<MarkdownContent text={"```mermaid\ninvalid\n```\n\n```python\nprint(1)\n```"} />);
  expect(await screen.findByRole("status")).toHaveTextContent("图表未能渲染");
  expect(screen.getByText("invalid")).toBeVisible();
  expect(screen.getByText("print(1)")).toBeVisible();
  expect(renderDiagram).toHaveBeenCalledTimes(1);
});
