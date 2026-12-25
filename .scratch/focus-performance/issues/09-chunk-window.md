# 09 减少已读段重建

Status: wontfix
Priority: P1
Blocked by: 02

## 当前行为

`reading_window` 从第 1 段逐个重建至游标，完成时重建整篇；每段读取 record 和 glossary，每个术语在循环中对正文再次 casefold，并调用全体 block 线性相交查询。当前已在窗口内重用一个 SourceBlocks 和一份翻译资产。[.agents/core/reading_workspace.py:537,598,1065](../../../.agents/core/reading_workspace.py#L537)、[.agents/core/source_blocks.py:25](../../../.agents/core/source_blocks.py#L25)。

## 验收

低风险先把词表/规范化词项移到请求或计划层，每段正文仅 casefold 一次；块范围使用有序区间索引。进一步分页/复用历史段需保留时间线事件、review、重开已完成来源和旧计划定位。测第 1/中间/末段、同版已读段与最新段的返回体和打开数。

## 本轮结论

独立实验 `4f5021c` 仅做窗口内词表复用和正文一次 casefold。相同 12 段计划，中段端到端降低 12.2 ms（3.2%），后期降低 22.7 ms（4.0%），两档均未达到 10%。维持基线实现，停止扩大范围。Block 相交中位不足 1 ms，未实验区间索引；不推断更长文章的结果。详见[验收与原始数据](../acceptance.md#09-的上限独立实验与停止依据)。
