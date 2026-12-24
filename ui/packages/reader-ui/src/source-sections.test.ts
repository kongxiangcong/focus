import { expect, it } from "vitest";
import { sourceSections } from "./source-sections";

function directory(...headings: string[]) {
  const markdown = ["# Paper", ...headings].join("\n\n");
  return sourceSections({ sourceId: "paper", bundleVersion: "bundle", title: "Paper",
    markdown, lineCount: markdown.split("\n").length }).order;
}

it("respects authored paper numbers, including flattened PDF subheadings", () => {
  const labels = ["ABSTRACT", "1 Introduction", "2 Experiments", "2.1 Testing", "2.2 Comparison",
    "3 Conclusion", "ACKNOWLEDGMENT", "REFERENCES", "B HISTORY OF GELU"];
  const sections = directory(...labels.map(label => "## " + label));
  expect(sections.map(section => section.originalTitle)).toEqual(labels);
  expect(sections.map(section => section.translatedTitle)).toEqual(labels);
  expect(sections.map(section => section.position.lines[0])).toEqual(labels.map((_, i) => 3 + 2 * i));
});

it("fills only available numbers and retains the hierarchy in unnumbered articles", () => {
  const titles = (...headings: string[]) => directory(...headings).map(section => section.originalTitle);
  expect(titles("## 背景", "## 方法", "### 实验", "## 结论")).toEqual(["1 背景", "2 方法", "2.1 实验", "3 结论"]);
  expect(titles("## 摘要", "## 1 引言", "## 1.1 背景", "## 方法", "## 3 总结", "## 参考文献"))
    .toEqual(["摘要", "1 引言", "1.1 背景", "2 方法", "3 总结", "参考文献"]);
});
