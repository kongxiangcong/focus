# 17 复用已验证译文

Status: ready-for-agent
Priority: P1
Blocked by: 01, 08

## 当前行为

整篇译文 `SourceTranslation.load` 做 JSON 解析、覆盖与身份检查并逐译段验证 markup；在准备状态、原文打开和归档历史的组合中可重复。`_covering_blocks` 与 `overlapping_segments` 已有二分实现。[.agents/core/source_translation.py:137,157,165,263](../../../.agents/core/source_translation.py#L137)、[.agents/core/reading_application.py:838](../../../.agents/core/reading_application.py#L838)。

## 验收

复用同一版本已验证的不可变资产与验证结果，并绑定校验模式；仍在写入、恢复与资源变更时全检。对比 markup 验证调用数、一次修改后失效和修复中间态，评估热内存容量。
