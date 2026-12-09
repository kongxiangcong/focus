# 22 减少引文定位工作

Status: ready-for-agent
Priority: P1
Blocked by: 16, 20

## 当前行为

引用核验：`SourceReading.cite` 调 `document`、再次解析 SourceBlocks、收集所有重叠匹配位置判断唯一；再扫描全部 PDF region 确认几何。[.agents/core/source_reading.py:120](../../../.agents/core/source_reading.py#L120)附近、[.agents/core/source_blocks.py:25,55](../../../.agents/core/source_blocks.py#L25)。

## 验收

文档/块索引与引用定位共用；找到两个满足 prefix/suffix 的位置即可判歧义。对重复引文、跨段 quote、表格、旧版本 PDF 坐标、非连续 block_ids 做差分验证，测高频短引文与较长唯一引文。
