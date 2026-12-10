# 28 批量定位原文标注

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

同一正文有多条原文标注时，permanentMarks 逐项调用 projectSourceAnnotation；原始树已有缓存，但每条又执行 renderedSource 重建文字索引。证据投影与 Markdown 插件还分别调用 resolve，插件树会被修改。[ConversationReader.tsx:548–561](../../../ui/packages/reader-ui/src/ConversationReader.tsx#L548)、[source-evidence.ts:117–187](../../../ui/packages/reader-ui/src/source-evidence.ts#L117)。

## 验收

优先按文档构建共享只读文本映射并批量定位，以 0、100、1000 个标注分层记录耗时与堆。仅共享不可变索引，保留重复引文歧义、CRLF、公式及块回退语义。
