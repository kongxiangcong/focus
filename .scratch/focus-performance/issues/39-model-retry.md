# 39 避免重跑已通过批次

Status: ready-for-agent
Priority: P2
Blocked by: 38

## 当前行为

**批次失败重复**。文档批成功兄弟片段目前在同一次任务内已复用；只有整批完成才有磁盘 checkpoint。质量检查多批的结果累积在内存，若后批遇可重试传输错，外层 _call 重调 runtime.check，成功的早批可能再次出网。（[.agents/core/reading_application.py:1915,1980,2054,2330](../../../.agents/core/reading_application.py#L1915)、[host/reading_runtime.py:151](../../../host/reading_runtime.py#L151)）

## 验收

先在批内处理传输错误或为各质量批保存输入摘要+报告，覆盖重试、取消、模型/方法变更与重启；对于翻译，仅在错误或大批时保存已验证兄弟片段，实测节约工作量与额外落盘成本。
