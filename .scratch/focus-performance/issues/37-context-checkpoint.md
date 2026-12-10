# 37 恢复上下文断点

Status: ready-for-agent
Priority: P2
Blocked by: 35

## 当前行为

**上下文断点与规划**。每 500 行一次上下文调用，不看字节量；整轮范围结束后才 commit_context。规划接收全篇带行号原文，校验失败还会附上整个失败草稿，最多 3 次。长行与晚期失败会放大重读。（[.agents/core/reading_application.py:1927,2257](../../../.agents/core/reading_application.py#L1927)、[host/reading_runtime.py:51](../../../host/reading_runtime.py#L51)）

## 验收

按原文/上下文方法/模型标识存渐进覆盖游标和中间上下文，恢复后只补缺口；对单个长行、长表格按结构和输入预算分段。规划重试先测试只发送错误定位与必要字段，逐段与参考文献覆盖、树结构和导读质量不下降。
