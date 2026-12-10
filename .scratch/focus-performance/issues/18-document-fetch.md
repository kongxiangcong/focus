# 18 共享前端文档请求

Status: ready-for-agent
Priority: P1
Blocked by: 01, 03

## 当前行为

对话和精读证据分别取完整 Source Document。精读仅在可见且有证据时请求；对话在选中计划和准备状态等改变时重新取。适配器每次直接读 document，无在途合并。[FocusReader.tsx:329–344](../../../ui/packages/reader-ui/src/FocusReader.tsx#L329)、[ConversationReader.tsx:427–439](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L427)、[http-reader-host.ts:393–395](../../../ui/apps/standalone/src/adapters/http-reader-host.ts#L393)。

## 验收

共用按实例/来源/Bundle/阅读版本/翻译就绪度隔离的请求，拆分不变正文/块索引与可变译文、书签。切换模式后验证文档请求数、迟到应答、重新翻译与版本回切。
