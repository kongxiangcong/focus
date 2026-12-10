# 01 原文请求内复用

Status: resolved
Priority: P0
Blocked by: none

## 当前行为

进入原文时相同 `status` 在 `note_plan` 和 `shared_translation` 可各执行一次；Core `SourceReading.document` 已取两次版本做变更检测，Host 再解析一次 Bundle 并读语言与书签。[host/service.py:726](../../../host/service.py#L726)附近、[.agents/core/reading_application.py:268,285](../../../.agents/core/reading_application.py#L268)附近、[.agents/core/source_reading.py:24](../../../.agents/core/source_reading.py#L24)。

## 验收

传递同次不可变的 source、plan/status 和文档身份，仅合并同一读视图的重复工作。若将快照构造移出锁，发布前仍须核对源版本。记录首开 PDF/Markdown 的阶段时间、不同阅读轮次、准备中转 ready 与原文件替换。

- 真正的文档入口只运行一次准备状态计算，已准备 PDF 的完整响应保持一致。
- 保留读取结束后独立复核 Bundle 的能力，覆盖读取期间原文变化。

## Answer

实现于 dffdf83。单次原文组装让计划与译文使用同一次准备核验，在请求内复用 Bundle 读取，退出复用作用域后重新查询当前阅读版本和 Bundle。回归用例断言核验次数并在投影完成时修改原文，确认后置版本检查拒绝过期输出。真实阅读库副本上的原文 JSON 摘要在两版相同；分阶段数据见[效率实测](../acceptance.md)。
