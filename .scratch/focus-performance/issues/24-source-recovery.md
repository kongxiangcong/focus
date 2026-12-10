# 24 减少库恢复探测与专题扫描

Status: ready-for-agent
Priority: P1
Blocked by: 07

## 当前行为

SourceLibrary 构造时会读 state 并处理未完成删除；Core 各处短命构造实例会重复触发恢复探测。topicIds 对每个来源扫描专题的来源数组。Markdown 去重导入按同类型来源顺序打开候选（`filecmp` 可先按大小快速排除）。[.agents/core/source_library.py:86,92,111,173,440](../../../.agents/core/source_library.py#L86)、[.agents/core/ingestion.py:679](../../../.agents/core/ingestion.py#L679)。

## 验收

复用请求内 SourceLibrary 或已扫描的输入，保留公开入口恢复未完成删除的责任；概览用单次倒置 topic membership；Markdown 批量导入按大小/指纹找候选再确认原件。验证 staging 隐身、待清理状态、专题顺序和不同文件名的相同内容。
