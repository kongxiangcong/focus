import { expect, it } from "vitest";
import { render, fireEvent, within } from "@testing-library/react";
import fixture from "../../../../tests/fixtures/chunk-explanation-contract.json";
import { validExplanationBlock, type ExplanationEvidenceEntry } from "@focus/reader-contracts";
import { ChunkExplanation } from "./ChunkExplanation";

it("accepts the shared six-block contract and isolates invalid blocks", () => {
  const index = fixture.evidenceIndex as unknown as Record<string, ExplanationEvidenceEntry>;
  const seen = new Set<string>();
  const blocks = fixture.valid.filter(b => validExplanationBlock(b, index, seen));
  expect(seen.size).toBe(6);
  for (const b of [...fixture.valid, ...fixture.invalid]) expect(validExplanationBlock(b, index, seen)).toBe(false);
  for (const b of fixture.invalid) expect(validExplanationBlock(b, index, new Set())).toBe(false);
  const { container } = render(<ChunkExplanation blocks={blocks as import("@focus/reader-contracts").ExplanationBlock[]}
    evidenceIndex={index} renderMarkdown={text => text} />);
  expect(container.querySelectorAll("[data-block-id]").length).toBe(6);
  fireEvent.click(within(container).getByRole("button", { name: /别名（点击查看/ }));
  expect(container.querySelector("blockquote")?.textContent).toContain("The alias address keeps source order.");
});

it("turns only exact paired table data into within-row changes", () => {
  const quote = "| 组 | 初始 → 最终 | 说明 |\n| --- | --- | --- |\n| A | 100 → 20 | 一致 |\n| B | 40 → 30 | 一致 |";
  const {container} = render(<ChunkExplanation evidenceIndex={{a:{role:"current",kind:"table_whole",lines:[1,4],quote}}}
    blocks={[{type:"sourceTable",id:"t",title:"变化", evidence:["a"]}]} renderMarkdown={s=>s}/>);
  expect(container.textContent).toContain("80.0%");
  expect(container.textContent).toContain("25.0%");
});
