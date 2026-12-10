# 20 索引 PDF 与原文区域

Status: ready-for-agent
Priority: P1
Blocked by: 16

## 当前行为

`_translation_chunks` 对每个计划段筛完整 PDF blocks 得 blockIds，最坏为段数 × PDF 区域数；`SourceBlocks.headers` 每个搜索命中扫描所有 blocks，其 `selected_blocks` 对每次 ID 查询全扫描。[.agents/core/reading_application.py:305](../../../.agents/core/reading_application.py#L305)、[.agents/core/source_blocks.py:25,34,58](../../../.agents/core/source_blocks.py#L25)、[.agents/core/reading_workspace.py:1417,1467](../../../.agents/core/reading_workspace.py#L1417)。

## 验收

为有序 span 构建区间索引、ID → 多片段索引；跨页同一块、相交段、重复 ID、分离引用的原顺序均需逐字段对照。测 100/1,000/10,000 块的访问次数、建索引成本。
