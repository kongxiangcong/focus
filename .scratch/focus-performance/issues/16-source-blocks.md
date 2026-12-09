# 16 复用原文结构投影

Status: ready-for-agent
Priority: P1
Blocked by: 01

## 当前行为

`SourceBlocks` 每次构造读取并验证 source-ir.json、重建完整 Markdown 比较、扫描块锚点，再创建块/章节投影。IR PDF 重建每个 region 与 layout 指纹。已有 legacy PDF 页/归档 layout 缓存各 16 项、文件摘要缓存 256 项。[.agents/core/source_blocks.py:10](../../../.agents/core/source_blocks.py#L10)、[.agents/core/source_ir_document.py:19,53,66](../../../.agents/core/source_ir_document.py#L19)、[.agents/core/pdf_layout.py:334,381,408,432,447](../../../.agents/core/pdf_layout.py#L334)。

## 验收

请求内共享只读 SourceBlocks；跨请求时按工作区实例、原文/IR/PDF/几何输入身份约束和按字节限额，测试同一 markdown、不同版几何以及失配 IR 的无坐标退化。若主要延迟在首次解析，缓存只能改善复访。
