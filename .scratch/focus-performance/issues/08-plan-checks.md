# 08 合并计划内部重复检查

Status: ready-for-agent
Priority: P1
Blocked by: 01

## 当前行为

一次准备状态有多次全计划核算。`status` 计算 selected_ready、progress、ready；对应的 `_plan_ready`、`_plan_status`、`_check_valid` 可重复进 `_plan_status`、`_content_revision`、`_checked_document`。已激活且准备就绪的同一计划与“旧计划 + 新候选”两种场景的重叠不同。[.agents/core/reading_application.py:233,664,795,811,838,873](../../../.agents/core/reading_application.py#L233)。

## 验收

先在同次只读调用内按来源/阅读轮次/计划/证书参数共享已验证输入与扫描产物，随后才考虑跨请求重用。逐计数 records、chunks、glossary 和 translation 的打开与解析，同一份输入结果应一致。覆盖旧证书、修订译段、候选计划、更换 Bundle 与重置冲突。
