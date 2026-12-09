# 07 按来源计算库概览

Status: ready-for-agent
Priority: P1
Blocked by: 02

## 当前行为

全库概览与安全扫描。每次 `SourceLibrary.overview` 都对每个来源调用 `_safe_root`，后者对整个来源树逐项检查符号链接，包含旧计划、备份和图片。随后逐源验证 parser bundle、遍历所有计划的 records 统计旧式笔记数、再扫描所选计划计算准备状态。来源越多，每个来源的历史越深，单次翻段夹带的无关 I/O 越多。[.agents/core/source_library.py:424,440](../../../.agents/core/source_library.py#L424)、[.agents/core/reading_workspace.py:1271](../../../.agents/core/reading_workspace.py#L1271)、[host/service.py:404](../../../host/service.py#L404)附近。

## 验收

拆出列表必需的轻量字段，按来源请求或重算详情，事件按来源刷新派生概览。单次读取可共享已验证的元数据，删除和目录操作仍在操作点执行完整安全校验。以 1/10/100 来源和新旧多计划对照目录遍历数、JSON 打开数、列表字段逐项相等；测篡改符号链接、孤立记录和删除中的来源。
