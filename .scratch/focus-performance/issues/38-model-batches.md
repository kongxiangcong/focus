# 38 按请求预算改进候选批次

Status: ready-for-agent
Priority: P2
Blocked by: 35

## 当前行为

**翻译与检查合批**。翻译批上限 24 段、按源偏移合计约 10,000 字符（超长单段可超过）；每批携整个 context+glossary。质量检查按 chunk JSON 累计 96,000 UTF-8 字节切分（超长单块也可超过），不计固定 instruction/context/glossary，且逐批串行。（[.agents/core/reading_application.py:1965,2054](../../../.agents/core/reading_application.py#L1965)、[host/reading_runtime.py:119,151](../../../host/reading_runtime.py#L119)）

## 验收

按最终序列化请求估算输入与输出余量，模型支持时收集真实 usage。仅并行无相互依赖的候选批，保持覆盖/顺序与跨批边界一致性检查；以长短段混排、双语和跨批术语验证质量与取消、多候选晚到。
