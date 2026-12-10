# 14 按任务变更域更新

Status: ready-for-agent
Priority: P1
Blocked by: 03, 11

## 当前行为

有处理中的上传或批次时，1.2 秒触发一次含来源、专题、Inbox、批次的刷新。活动任务或断线还每次完成后等 1.5 秒再取整个窗口；运行中的博客额外每 1.5 秒逐来源取状态；导读运行中也有专属 1.5 秒检查。库刷新已有在途合并；应度量触发条件重叠。[WorkspaceApp.tsx:227–274,304–351](../../../ui/apps/standalone/src/WorkspaceApp.tsx#L227)、[ConversationReader.tsx:403–425](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L403)。

## 验收

用业务状态版本订阅变更域；在 SSE 健康时跳过冗余轮询，对缺乏推送的外部进度保留低频 watchdog。分别计一项任务和多项任务每分钟各端点次数、响应字节、状态可见延迟和断线恢复。
