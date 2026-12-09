# 29 分段渲染长历史

Status: ready-for-agent
Priority: P1
Blocked by: 09, 25

## 当前行为

精读/对话全文与历史消息直接渲染；历史增长时 DOM 数量、完整基线和几何查询一起增加。原文 Markdown、对话消息已有部分 memo。[FocusReader.tsx:905](../../../ui/packages/reader-ui/src/FocusReader.tsx#L905)、[ConversationReader.tsx:1087–1092,1122](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L1087)、[MarkdownContent.tsx](../../../ui/packages/reader-ui/src/MarkdownContent.tsx)。

## 验收

先量 10/100/1000 段的 DOM、堆和焦点跳转，再对历史消息与非活动节尝试分段延迟渲染。验证原生查找、复制选区、屏幕阅读器、证据定位与焦点归还；避免仅凭风险大范围虚拟化。
