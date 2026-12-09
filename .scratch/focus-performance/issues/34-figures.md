# 34 复用图片与图示渲染

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

精读 figure 合并中同一 Chunk 的 chunkFigures 分别用于 mergeFigures 和 localized，两次扫描；Mermaid 图每个实例侦听主题并进入全局串行运行队列。[FocusReader.tsx:363–371](../../../ui/packages/reader-ui/src/FocusReader.tsx#L363)、[MermaidDiagram.tsx:7,34–55](../../../ui/packages/reader-ui/src/MermaidDiagram.tsx#L7)。

## 验收

复用一次图提取结果，在多图文章测；可进一步按图源码与主题缓存已清理的渲染结果，仅在可见时排队。保留主题一致性、严格 Mermaid 模式、失败显示源码。
