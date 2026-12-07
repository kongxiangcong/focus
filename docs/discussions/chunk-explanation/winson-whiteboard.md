# 小段按需讲解（「梳理这段」）

所属分组：阅读界面 · 2026-12-06。讨论范围为逐段精读中按需触发的当前 chunk 静态图文讲解，独立于已暂停的[章节级生成式精读](../generative-reading/winson-whiteboard.md)及[回答的可视化呈现](../visual-answers/winson-whiteboard.md)。定稿技术方案：[Focus「梳理这段」技术方案](../generative-reading/chunk-explanation-requirements.md)（基线提交 `9fa252c`）。

## 目标与边界

- **评审结论**：**可进入隔离实验（缩小范围后），暂不接入正式阅读入口，暂不引入第三方图形库。**
- **Focus 源码已有资产（已读源码核对）**：
  - 所有 4 个内置后端（`codex`、`deepseek`、`agy`、`cursor`）在 manifest 中均声明 `streaming: true` 且驱动层已发 `message/delta`（`host/backends/codex.py:280`、`host/backends/acp.py:286`）。
  - 当前瓶颈不在后端流式，而在 `host/candidates.py`（`_run` 吞掉增量直至 `turn/completed`；`run_submission` 等工具调用整包返回）及 `host/server.py`（`/reader/events` 目前只有 `text` 与 `snapshot` 两类 SSE 帧）。
  - 前端 `ui/packages/reader-ui/src/MermaidDiagram.tsx` 已具备懒加载、strict 安全级别、主题监听与源码回退；`MarkdownContent.tsx` 已有 GFM 表格与 KaTeX。
  - `ui/packages/answer-visual/src/VisualBlocks.tsx` 目前将已校验 JSON 序列化后拼成 OpenUI Lang 字符串、过 AST 预检再交给 `<Renderer>`，最终在 `<Figure>` 里通过 Context 反查原对象渲染——实际未获得 OpenUI Lang 的省 token 或流式解析收益。
  - `host/answer_visual.py` 的 `check_edge()` 显式禁用否定/条件词（`if`/`whether`/`未`/`不`/`假设`），因此在五篇论文实测中流程仅 13/20（65%）放行，派生耗时 P95 为 15.78s，中位额外 token 15,640（`.scratch/visual-answer-rendering/evaluation/acceptance.md`）。

## 问题地图

- **当前焦点**：确认“编辑思路改善 + 跨段补材”与“新增定制 UI 组件目录”各自贡献了多少阅读理解收益，以及脱离 `check_edge` 严格正则后语义忠实度的失真率。
- **核心技术矛盾**：现有视觉管线靠禁用条件句/改写来保证零幻觉边；「梳理这段」核心场景（如 `cancel-before-enqueue` 分支）恰恰依赖条件判断、改写与教学示意，Host 只能做结构与引文存在性校验，无法机械核验释义忠实度。
- **支线与返回点**：概念拆解支线已收束（① 角色分工与 A2UI 对照 → ② Python Host 三层校验与速度 → ③ 去掉 OpenUI Lang 与纯 React 联合类型分发）。**已返回主线**：进入技术路线拍板与离线 3 臂盲测准备。

## 已达成共识的技术骨架（2026-12-06）

- **目标边界**：只做静态图文混排讲解，不做带局部交互状态的小程序（因此无需 ChatGPT DIL 编译器与沙箱）。
- **上下文获取**：首版由 **Python Host 确定性预组包**（当前段 + 标题链 + 相邻 ±1 段 + 显式引用表/图注 + Plan Glossary 命中），模型单轮零工具直出 NDJSON；不让模型默认自己调工具找上下文（避免多轮延迟与缓存键不可确定）。仅当盲测证明“远距定义缺失”构成高频失误时，再考虑开放已有只读 `search`/`read_range`。
- **提示词与形态**：放在 `host/prompts/`（与 `source_discussion.md` 同机制），**不采用运行时 Skill，不带 `scripts/`**——源码实证 `host/backends/acp.py`（DeepSeek/Antigravity/Cursor 共用）显式拒绝 `skills`，且确定性逻辑已由 Python Host 进程内执行。提示词按“编辑原则 + 代码生成的组件 Catalog + NDJSON 协议 + 至多 2 个极短正反示例（纯文字 vs 图文）”精简控制。
- **协议与流式**：采用 A2UI 思路的 NDJSON 逐块流式交付，模型每闭合一行即可放行。
- **Python Host 校验**：保留第 1 层（格式与白名单）+ 第 2 层（本篇版本引文存在性与实测数 `Decimal` 核对），**删掉**第 3 层（严苛 `check_edge` 正则）；毫秒级逐块校验不拖慢首字/首图。
- **前端渲染**：去掉 `@openuidev/react-lang` 中转，采用纯 React 联合类型（`switch (block.type)`）直接分发渲染，契约从三份减为两份（甚至单源 JSON Schema 驱动）。

## 理解进展

- **已确认**：① Focus 四层角色分工及与 A2UI 异同；② Python Host 三层校验取舍与速度推导；③ 目标限定静态图文。
- **本轮收尾**：为什么 JSON 路线下 OpenUI Lang 是多余透传，以及“三份契约减成两份”。

## 减法记录

| 动作 | 事项 | 依据 | 重新考虑条件 |
| --- | --- | --- | --- |
| 删掉 | 新讲解渲染链经由 `@openuidev/react-lang` 中转 | 方案已选版本化 JSON/NDJSON 作为模型与 Host 协议；源码显示 OpenUI 层仅为字符串往返透传，零省 token、零流式收益 | 只有当模型直接输出 OpenUI Lang 且跳过 Python 逐块核验时 |
| 删掉 | 首轮评估/引入 AntV Infographic、ELK.js、Tier 2 受限 SVG | 不决定核心未知（编辑选型稳定性与语义忠实度）；Focus 已有 `MermaidDiagram.tsx` | Stage B 盲测证明现有 Markdown/Mermaid 与简单 React 组件在高频真实段落中导致系统性误读 |
| 推迟 | 全套 6 类定制编辑组件（区间轨道、分组拓扑、Transit 等） | `editorial.tsx` 未隔离提示与组件变量；`FlowFigure` 难读首先因为箭头上未画边标签 | 拆因对照显示某类高频关系在“编辑提示 + Markdown/Mermaid”下仍显著拖慢理解或拉低正确率 |
| 推迟 | 改造 `candidates.py` 流式分帧、SSE 块事件及正式缓存落盘 | 离线单轮效果未过盲测前，改动 Host 并发与状态机属于过早投入 | Stage B 盲测达标且确认值得进正式入口 |
| 缩小 | Stage B 盲测与跨段上下文包 | 盲测缩为 6–8 段陌生材料的 3 臂归因对照；上下文包首版缩为“当前段 + 标题链 + 相邻 ±1 段 + 显式引用的表/图注 + Plan Glossary 命中”，不做跨全文隐式术语抽取 | 明确出现因缺少远距定义导致的漏条件错误，且能防止多义定义不全引发的误导 |

## 证据与假设

- **外部调研（均基于公开仓库/论文摘要核对，未在本机运行）**：
  - **Thesys OpenUI** (`thesysdev/openui`, 本地锁定 `1.2.0`)：宣称 OpenUI Lang 相比 JSON 省约 67% token 并支持宽容流式解析；但 Focus 走 JSON 经 Host 核验的路线，这两项优势都用不上。
  - **Vercel Labs json-render** (`vercel-labs/json-render`)：通过单份 Zod catalog 生成模型提示并用 JSONL RFC 6902（SpecStream）增量打补丁；可借鉴“单源契约生成 Prompt 与前端类型”，但不解决事实语义核验。
  - **AntV Infographic** (`antvis/Infographic`)：约 200 种信息图模板与 SVG 输出，面向信息图/演示展示而非带逐条引文校验的学术精读窄栏。
  - **Paper Plain** (August et al., CHI 2023) & **ScholarPhi** (Head et al., CHI 2021)：实证表明技术阅读的主要降障来自“问题导向的白话重述 + 就地术语定义 + 锚定回跳”；同时 ScholarPhi 反例显示定义不全的多义术语会导致近乎全员答错。
- **敏感点**：
  1. 若盲测中“编辑提示 + 现有 Markdown/KaTeX/Mermaid（边标签直接画在箭头上）”在陌生材料上已覆盖 80%+ 理解收益，则整个新组件目录与块协议应大幅降级。
  2. 若单轮同时做意图判断、跨段取证、结构编排的漏条件或幻觉率偏高（尤其在 15–20 秒延迟与 ~15k token 成本下），则方案需退回更轻量的“问题直答 + 就地定义”（Route C）或拆两阶段。
- **竞争解释**：原型 3 相比原型 2 变好读，可能并非因为新增了 5 个编辑组件，而是因为：(a) 提示改成了先抓读者核心问题（截止点）；(b) `FlowFigure` 本身没把条件画在箭头上，换任何支持边标签的图都能消除来回查清单的摩擦。

## 下一步

### 2026-12-06 · TarSim 第 2 章真实 Focus 切块与三臂原型首测（已运行实测）

- **真实切块**：在隔离工作区用 Focus `ReadingApplication`（`codex / gpt-6-astra`）切分 [TarSim_Performance_Modeling_Architecture.md](../generative-reading/TarSim_Performance_Modeling_Architecture.md)（全篇 47 段，词表 18 项）。第 2 章落为 3 个 chunk：`chunk-004`（2.1，L130–156）、`chunk-005`（2.2+2.3，L157–193）、`chunk-006`（2.4，L194–236）。
- **三臂实测结果（`tmp/tarsim-ch2-proto/ch2_results.json`，已嵌入真实 Focus `ReadingChunk` 渲染并截图验证）**：
  - **臂 A（现行 Visual v1 基线）**：3/3 全部未放行（`rejected:limit`、`rejected:evidence`、`rejected:evidence`），每段耗时 12.4–15.5s 却产出 0 块。
  - **臂 B（默认复用层）**：3/3 全部通过第 1/2 层校验（11/11 块，0 拒收），总校验耗时 **0.24–0.27 ms**，首块到达 **7.3–8.9s**，整轮 15.0–23.9s。
  - **臂 C（纯 React 联合类型：默认层 + `decision` + `comparison`）**：3/3 全部通过第 1/2 层校验（12/12 块，0 拒收），总校验耗时 **0.19–0.34 ms**，首块到达 **5.6–7.3s**，整轮 13.2–23.8s。
- **核心发现（输出效果诊断）**：
  1. **事实忠实度与跨段补材显著过关**：三段全部主动保留了关键限定（`spec_ideal`/`target_rtl` 实例独立、`PhaseResourceRequest` 非不可变契约、`task_persistent`/`OPT5=OFF`、不等式不证 RTL 一致、九组基线 Controller 开销为 0），且成功引用了前文 1.3（`P.L118-129`）与后文 2.2（`N.L171`）衔接证据。
  2. **暴露出的核心短板——首版提示词过于保守，导致在原文已有图表的章节退回“文字直铺”**：臂 C 在 `chunk-004`（`text×3`）和 `chunk-005`（`text×4`）均未触发任何结构化块或补图；仅在 `chunk-006` 产出了 1 个 `comparison` 块（按读者问题重组 `spec_ideal` vs `target_rtl`，显著优于原文参数平铺）。
- **2026-12-06 · TarSim 第 2 章原型 v2 迭代（已运行实测、单文件 HTML `file://` 验证）**：
  - **改动**：① 新增通用纯 React 层次/阶段组件 `stages`（支持纵向层次脊 / 横向流程轨，每步显式拆 `keeps` 与 `dropsOrLimit`）；② 提示词吸收 `/winson` 风格（首块破题、因果推导与敏感点、显式边界）并去掉“原文已有图表就回避组件”的过严限制；③ 修复 `$$...$$` 块级公式上下无空行被当行内排版的渲染问题。
  - **实测结果（`tmp/tarsim-ch2-proto/ch2_results_v2.json`）**：3 段全部自动选出 `text + stages + comparison + text`，**28/28 块（含臂 B v2）100% 通过第 1/2 层校验、0 拒收**，总校验耗时 **0.27–0.31 ms/段**，首块到达 **5.7–7.5s**。
  - **观察到的显著变化**：`chunk-004` 形成“汇合→分流→汇合”4 步横向流程 + 三路角色对照；`chunk-005` 形成 4 层 IR 逐层折叠（每层标清保留与省略） + 静态/动态对照；`chunk-006` 形成 `arch_LB → plan_LB` 两级约束收紧阶梯 + 策略 3 维度对照 + 居中块级公式。单文件离线版已生成于根目录 `tarsim-ch2-proto.html`（含 v1/v2 一键切换对比）。
- **2026-12-07 · TarSim 第 2 章原型 v3 视觉图形版（已运行实测、单文件 HTML `file://` 验证并像素级修图）**：
  - **改动**：针对 v2“卡片/表格文字仍偏多、视觉观感单调、未替代原生 Mermaid 审美”的问题，升级为 5 个**真正图形化、严控电报式短标**的纯 React SVG/CSS 组件（仍零新增第三方图形库）：① `flowgraph`（React SVG 分层流程图 + 分组虚线框 + 跨层绕行曲线 + 点节点查原文）；② `layers`（缩窄漏斗/嵌套盒 + 保留/省略词条 chip）；③ `scale`（横向约束轨道 + 竖向虚线基准线）；④ `matrix`（短徽章对照矩阵）；⑤ `decision`（条件分岔图）。
  - **实测结果（`tmp/tarsim-ch2-proto/ch2_results_v3.json`）**：3 段自动分化出完全贴合内容的异构组合——`chunk-004` 选 `text + flowgraph×2 + text`，`chunk-005` 选 `text + layers(漏斗) + matrix + decision(OPT5=OFF)`，`chunk-006` 选 `text + scale(下界轨道) + matrix + decision(双OUT重叠)`；**12/12 块 100% 通过第 1/2 层校验、0 拒收**，总校验耗时 **0.35–0.47 ms/段**。
  - **视觉审阅与即时修复**：通过无头浏览器截图发现并修复了 `FlowGraphSvg` 的跨层边穿透中间节点、分组框横向对齐碰撞、3 分支 `decision` 折行孤儿及 `scale` 右栏引文换行问题，重新打包并二次截图核验。单文件离线版已原位更新至 `/root/focus/tarsim-ch2-proto.html`（内置 v3 / v2 / v1 一键对比）。
- **下一步聚焦**：待用户审阅 v3 视觉图形版后，用跨领域陌生段落（含简单纯定义反例）检验泛化与克制度，再决定进入阶段 2 正式 Host 接入。
