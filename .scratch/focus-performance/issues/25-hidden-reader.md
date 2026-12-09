# 25 暂停隐藏阅读面的重计算

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

经过某模式后仍将其隐藏挂载，离开阅读页也保留阅读子树，以保存状态。隐藏 DOM 本身不会阻止所有选择器和 React 更新。正式挂载下有共享 readingSession，各子组件受 managed guard 保护，不能把兼容模式的 subscribe 算作额外生产 SSE。[WorkspaceApp.tsx:915,960–965](../../../ui/apps/standalone/src/WorkspaceApp.tsx#L915)、[FocusReader.tsx:252,1130,1231–1245](../../../ui/packages/reader-ui/src/FocusReader.tsx#L252)、[ConversationReader.tsx:95](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L95)。

## 验收

用 React Profiler 记录聊天输出时未显示面板的 commits；暂停隐藏面的昂贵派生与导读/文档加载，保留草稿、选择、滚动和历史位置。以预热切换延迟与 CPU 同时验收。
