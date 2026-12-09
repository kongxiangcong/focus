# 15 消减 Bundle 指纹读取

Status: ready-for-agent
Priority: P1
Blocked by: 01

## 当前行为

Bundle 身份计算读取 content.md 和按序的所有图片完整字节，单请求已有 ContextVar memo。无参和显式 markdown bytes 是不同 key，一次调用链可能两次计算。通用 file_digest 已有按 stat 身份的 LRU，但它算的是单文件摘要，不能直接拼出既有 Bundle SHA。[.agents/core/source_provenance.py:16,29,49,62](../../../.agents/core/source_provenance.py#L16)、[.agents/core/source_ir_document.py:19](../../../.agents/core/source_ir_document.py#L19)、[.agents/core/reading_workspace.py:386](../../../.agents/core/reading_workspace.py#L386)。

## 验收

优先传递已计算且语义一致的身份，在版本发布/受控变更点发放可验证证书；CRLF 文本规范化与原始字节可能不同，不能盲目合并两种 key。测图集字节和读取次数，更换同名图片、重命名、删除、旧 Bundle、带 CRLF 与冷/热读，保留字节级版本与篡改拒绝。
