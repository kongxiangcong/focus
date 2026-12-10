# Focus 性能优化规格

来源为 [48 项调研发现](../../research/focus-performance-and-call-paths.md)。每项使用独立工单，按依赖完成验收。01、02 已实现并完成[效率对照](acceptance.md)。其余 46 项保留在下表，优先处理已无依赖的 P0 工单。

01 仅在单一文档读取内复用验证过的输入，保留末端版本复核。02 将正常精读进入正文和推进的同步 HTTP 返回限制在当前阅读现场；完整快照继续负责后台状态和兼容回退。提交游标与进度回执后才返回正文。

| 工单 | 优先级 | 依赖 | 调研编号 |
|---|---|---|---|
| [01 原文请求内复用](issues/01-source-document.md) | P0 | — | C03 |
| [02 精读翻段与全库快照解耦](issues/02-navigation-scope.md) | P0 | 01 | H01 |
| [03 合并首屏重复刷新](issues/03-bootstrap.md) | P0 | — | W03 |
| [04 缩短工作台请求临界区](issues/04-workbench-lock.md) | P0 | 02 | W01 |
| [05 减少流式回答写入放大](issues/05-streaming.md) | P0 | — | M02 |
| [06 合并 PDF 暂存读取](issues/06-pdf-intake.md) | P0 | — | M01 |
| [07 按来源计算库概览](issues/07-source-list.md) | P1 | 02 | C01 |
| [08 合并计划内部重复检查](issues/08-plan-checks.md) | P1 | 01 | C02 |
| [09 减少已读段重建](issues/09-chunk-window.md) | P1 | 02 | C04 |
| [10 复用导航状态与回执](issues/10-navigation-state.md) | P1 | 02 | H05 |
| [11 降低空闲工作区轮询](issues/11-workspace-poll.md) | P1 | 03 | W02 |
| [12 合并同一代完整基线](issues/12-snapshot-coalescing.md) | P1 | 02 | H03 |
| [13 复用阅读段落传输实体](issues/13-chunk-wire.md) | P1 | 02, 09 | H02 |
| [14 按任务变更域更新](issues/14-job-poll.md) | P1 | 03, 11 | W04 |
| [15 消减 Bundle 指纹读取](issues/15-bundle-identity.md) | P1 | 01 | C05 |
| [16 复用原文结构投影](issues/16-source-blocks.md) | P1 | 01 | C06 |
| [17 复用已验证译文](issues/17-translation-read.md) | P1 | 01, 08 | C07 |
| [18 共享前端文档请求](issues/18-document-fetch.md) | P1 | 01, 03 | W05 |
| [19 把日志过期移出快照](issues/19-log-expiry.md) | P1 | — | H04 |
| [20 索引 PDF 与原文区域](issues/20-block-index.md) | P1 | 16 | C08 |
| [21 减轻来源与专题搜索](issues/21-search.md) | P1 | — | C09 |
| [22 减少引文定位工作](issues/22-citations.md) | P1 | 16, 20 | C10 |
| [23 合并标注数据库读取](issues/23-annotations-db.md) | P1 | — | C11 |
| [24 减少库恢复探测与专题扫描](issues/24-source-recovery.md) | P1 | 07 | C13 |
| [25 暂停隐藏阅读面的重计算](issues/25-hidden-reader.md) | P1 | — | W06 |
| [26 批量渲染流式消息](issues/26-stream-ui.md) | P1 | 05 | W07 |
| [27 合并滚动与书签采样](issues/27-scrolling.md) | P1 | — | W08 |
| [28 批量定位原文标注](issues/28-annotation-mapping.md) | P1 | — | W09 |
| [29 分段渲染长历史](issues/29-history-render.md) | P1 | 09, 25 | W10 |
| [30 归集列表筛选与排序](issues/30-library-ui.md) | P1 | — | W11 |
| [31 减少首屏静态资产](issues/31-entry-assets.md) | P1 | — | W12 |
| [32 版本化可选字体缓存](issues/32-fonts.md) | P1 | — | W13 |
| [33 流式提供已验证的原版 PDF](issues/33-pdf-transfer.md) | P1 | 04 | W14 |
| [34 复用图片与图示渲染](issues/34-figures.md) | P1 | — | W15 |
| [35 度量与复用候选会话传输](issues/35-candidate-session.md) | P2 | — | M03 |
| [36 合并同身份冷探测](issues/36-verification.md) | P2 | — | M04 |
| [37 恢复上下文断点](issues/37-context-checkpoint.md) | P2 | 35 | M05 |
| [38 按请求预算改进候选批次](issues/38-model-batches.md) | P2 | 35 | M06 |
| [39 避免重跑已通过批次](issues/39-model-retry.md) | P2 | 38 | M07 |
| [40 减少后台状态刷新放大](issues/40-job-progress.md) | P2 | 14 | M08 |
| [41 缩小讨论上下文组装](issues/41-discussion-context.md) | P2 | — | M09 |
| [42 按资源安排批导入](issues/42-ingestion-queue.md) | P2 | 35, 40 | M10 |
| [43 复用在途段落讲解](issues/43-explanation-dedupe.md) | P2 | 35 | M11 |
| [44 度量和调度后置图示](issues/44-visual-cost.md) | P2 | 35 | M12 |
| [45 缩小修复后的段落重算](issues/45-repair-projection.md) | P2 | 08 | M13 |
| [46 减少打开工作区的重复扫描](issues/46-workspace-open.md) | P3 | — | C14 |
| [47 降低持久状态随回执增长的成本](issues/47-state-growth.md) | P3 | 10 | C12 |
| [48 减少历史版本复制与锁占用](issues/48-version-restore.md) | P3 | 15, 46 | C15 |
