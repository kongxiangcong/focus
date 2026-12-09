# 26 批量渲染流式消息

Status: ready-for-agent
Priority: P1
Blocked by: 05

## 当前行为

Host SSE 文本最多每约 16ms 合并为一次绝对文本替换；适配器逐帧 parse 并通知整个窗口。mergeText 会遍历会话和查时间线，阅读面会重算分组、证据，渲染循环再次处理消息。[host/server.py:241–266](../../../host/server.py#L241)、[text-stream.ts:4–23](../../../ui/apps/standalone/src/adapters/text-stream.ts#L4)、[http-reader-host.ts:751](../../../ui/apps/standalone/src/adapters/http-reader-host.ts#L751)、[ConversationReader.tsx:521–535,1122–1144](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L521)。

## 验收

区分网络帧、React 提交与实际 paint；同一会话按消息 ID 和内容修订缓存历史派生，只提交帧内最新绝对文本。保持严格 baseRevision 顺序、最后文本、断线重建、批准事件；不能直接丢弃需要相邻基线的传输帧。
