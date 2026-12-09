# 31 减少首屏静态资产

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

当前 dist HTML 直接引用主 JS 1,207,656 B、CSS 191,210 B。主机按指纹缓存但不协商压缩。Mermaid 和 VisualBlocks 已动态导入；不能把整个 assets 目录当首屏下载。[ui/apps/standalone/dist/index.html](../../../ui/apps/standalone/dist/index.html)、[host/server.py:110–126](../../../host/server.py#L110)、[MermaidDiagram.tsx:37](../../../ui/packages/reader-ui/src/MermaidDiagram.tsx#L37)、[AnswerVisual.tsx:3](../../../ui/packages/answer-visual/src/AnswerVisual.tsx#L3)。

## 验收

用新浏览器上下文记录冷加载不同路由的实际传输、JS 解析 CPU、首帧。按实际首包模块图决定按阅读/设置路由拆包和预压缩文本。保留离线使用与 CSP，分别测本机和局域网。
