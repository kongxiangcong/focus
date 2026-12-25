# FOCUS 当前设计入口

2026-11-15：用户已批准精简版原文/对话双栏原型并授权开发。新界面以 [ADR 0034](../adr/0034-source-bound-answer-evidence.md) 和 [需求规格](../../.scratch/conversation-reading/spec.md) 为准；正式 HTTP 阅读入口已接入双栏页面与经校验的回答证据；旧 Host 适配器保留兼容页面。验收见 [.scratch/conversation-reading/production-acceptance.md](../../.scratch/conversation-reading/production-acceptance.md)。不要恢复宣传标题、引导小字和固定推荐问题。旧页面规范继续用于兼容维护。

本索引按当前分支已接受的决策组织设计文档（更新：2026-12-05）。它说明实施时查哪份规范，不宣称所有设计已完成或浏览器验收通过；验证状态看各验收记录。用户当前任务的明确变更优先于本文列出的旧条款。

## 按修改范围选择规范

| 范围 | 当前入口 | 适用及替代关系 |
|---|---|---|
| 对话阅读正文、引用定位、侧栏目录与论文阅读版本 | [设计文档 04](20261122-refactor/04-conversation-reading-bilingual-view.md) | 现行统一阅读方案（已落地生产）。原文、适用的译文、精读计划及全部小段就绪后，同时开放逐段精读与对话。重新阅读前自动备份，在论文管理中切换阅读版本。PDF 使用单栏重排，原文证据映射至当前译文，点击引用直接定位并高亮，章节导航集中到可折叠的侧栏目录。 |
| 对话阅读的只读图表、流程图 | [可视化设计](visual-answer-rendering.md) · [跨入口实施范围与验收](../../.scratch/visual-answer-rendering/spec.md) | 对话可用只读工具 `focus_illustrate` 在本轮支持性引用后插入静态图。未插图的回答保留实测图表与流程校验（前端已去 OpenUI 中转改纯 React）。启动 Host 前设置 `FOCUS_ANSWER_VISUALS=0` 可关闭。 |
| 逐段精读按需图文讲解（「梳理这段」） | [「梳理这段」实施文档](chunk-explanation-implementation.md) · [技术方案](../discussions/generative-reading/chunk-explanation-requirements.md) | 取代旧自动 `chunk-visual` 路径：按需触发，采用 A2UI NDJSON 流式协议 + Python Host 确定性预组包与第 1/2 层逐块校验 + 纯 React 视觉图形组件（`flowgraph`/`layers`/`scale`/`matrix`/`decision` 及时间轴、公式、原表和原图旁注）。 |
| 工作台总体布局、设置、共用视觉基础 | [CDS 设计规范](FOCUS_UI_CDS2_DESIGN_SPEC.md) §4–§12 + [ADR 0025](../adr/0025-cds-focus-presentation.md) | 作为基础；以下专项决策在各自范围内覆盖它，旧颜色、动效和 Composer 规则不能直接套回 |
| 跨表面的对齐轨道、控件层级、正文档位 | [布局语言](layout-language.md) | 2026-12-05 起的工作面约束：一条文本轨道、两级控件（ghost / solid）、一个度量。列表、来源详情、对话目录、精读状态条按此对齐；与 CDS 冲突时以本文件为几何权威 |
| 浅色强调色、炭灰深色、语义状态与外观启动 | [设计文档 03 §2](20261122-refactor/03_focus_theme_and_ui_consistency_refactor_design.md#2-简洁主题-token-架构浅色-4-套--深色-1-套) | 主题配色、状态提示和外观设置遵循本节；知识库电量等级沿用设计文档 02 |
| 阅读镜头、按需图片、讨论吸附、阅读主题与动效 | [阅读重设计](FOCUS_READING_REDESIGN_SPEC.md) + [ADR 0026](../adr/0026-reading-lens-on-demand-figures.md) | 覆盖 ADR 0025 对应的阅读视觉、图片自动展开和相关动效条款；领域 Reading Cursor 不由镜头控制 |
| 阅读功能行、输入框、发送与收起 | [ADR 0028](../adr/0028-reading-dock-ghost-controls-and-inline-send.md) | 覆盖旧边框控件、Chin 下沿和分离的收起按钮；按此处的 ghost 控件与行内发送执行 |
| 知识库列表、卡片、来源详情面板 | [知识库重设计](FOCUS_LIBRARY_REDESIGN_SPEC.md) 方向 A + [ADR 0027](../adr/0027-library-list-and-details-panel.md) | 覆盖 CDS §5.2 的行内／卡片内详情展开 |
| 中文文章结构、导读及知识库预览 | [ADR 0030](../adr/0030-shared-chinese-article-overview.md) | 两入口共用派生资产；生成和预览与正式阅读进度分离 |
| 吸附笔记与直接记笔记 | [ADR 0031](../adr/0031-attached-notes-and-direct-note-entry.md) + [ADR 0033](../adr/0033-reading-annotations-and-chunk-notes.md) | 取代 ADR 0026 中 Discussion attachment；句内标注（重点/备注）、小段笔记、吸附栏跟随卡片由 0033 定义；视觉数值见 [.scratch/reading-annotations/spec.md §7](../../.scratch/reading-annotations/spec.md#7-视觉与动效数值)，落地后迁入 focus-tokens.css。当前 spec 定义四挡行宽与抽屉平移，其余旧决定保留 |
| 亮度退役、小屏导航、完成后全文、导航提示与段下讨论折叠 | [阅读控制补充](reading-controls-update.md) | 2026-10-21 用户明确修改（其中阅读宽度滑杆条款已由上行四档行宽取代，其余亮度退役、完成后全文与段下讨论折叠条款继续有效） |
| 业务操作、数据与恢复 | [CONTEXT](../../CONTEXT.md) + [ADR 0018](../adr/0018-confirmed-reader-operation-semantics.md) 及相关领域 ADR | [ADR 0035](../adr/0035-close-reading-completion-and-reset.md) 定义 02 的精读完成与重新阅读规则，实施范围和验收见 [设计文档 02](20261122-refactor/02_focus_statusbar_and_core_logic_refactor_design.md) |

实施数值统一从 [focus-tokens.css](../../ui/packages/reader-ui/src/focus-tokens.css) 读取。规范表达目标；现有 CSS 表达实现。二者冲突时先依据上述范围与明确的后续决策定位原因，不能用实现覆盖已接受目标，也不能恢复已被替代的规范值。新决策更新对应 ADR／补充说明及本索引，避免按文件名或日期猜测优先级。

## 验证记录与历史材料

- [阅读批注与小段笔记交付](../../.scratch/reading-annotations/delivery.md)：A1–A17 验收矩阵、合成截图、隔离真实库副本检查及未验证范围。
- [阅读重设计验收](reading-redesign-acceptance.md)、[功能行验证](reading-dock-polish-validation.md)、[知识库验收](library-redesign-acceptance.md)、[文章结构验收](article-overview-acceptance.md)：各自范围的实施与证据记录，不是新的视觉权威。
- [focus-cds-ui.md](focus-cds-ui.md)：2026-10-18 迁移记录；其中的旧配色、段落、资料和 Composer 描述已由上述专项决策部分替代。
- [focus-reader-ui-spec.md](focus-reader-ui-spec.md)：历史统一流规范，已在文件内标明被 ADR 0008 替代；仍适用的渲染／领域能力由当前代码、CONTEXT 和相关 ADR 核对，不从中恢复历史外观。
- `focus-reader-current-session-prototype.md`、`focus-reader-design-verdict.md`、`FOCUS_LIBRARY_REDESIGN_PROMPTS.md`：原型、评议或执行提示材料；有已接受规范时按表中入口执行。

2026-11-15 补充：统一阅读入口内提供「逐段精读 / 对话」两个 tab，逐段精读继续使用既有计划、译文和逐段进度。
