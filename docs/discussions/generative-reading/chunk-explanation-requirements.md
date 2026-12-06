# Focus「梳理这段」技术方案

2026-12-06 · 状态：方案定稿（待离线对照实验） · 代码基线：`9fa252c`

**方案定位**：为 Focus 逐段精读提供按需触发的静态图文讲解（「梳理这段」）。整体采用 **A2UI 思路的 NDJSON 逐块流式协议 + Python Host 确定性预组包与轻量逐块校验 + `host/prompts/` 精简系统提示词 + 纯 React 联合类型渲染**。首阶段先以离线 3 臂归因盲测验证提示词与组件的各自收益，通过后再接入正式 Host 链路。

## 1. 用户场景与产品边界

读者在逐段精读中遇到难懂的小段（Reading Chunk），主动点击「梳理这段」。系统基于当前小段及同一来源的必要局部上下文，提炼读者最容易卡壳的核心关系、条件或截止点，在原文下方展开可收起的**只读静态图文混排讲解**。读者已有具体问题时优先回答该问题；直接点击时由模型判断本段最值得解释的关系。

本方案严格遵守 Focus 领域契约（[CONTEXT.md](../../../CONTEXT.md)）：不提供交互式小程序或可运行脚本，不替代或改写原文与译文，不推进 Reading Cursor，不自动生成笔记或重点。现行视觉协议（[visual-answer-rendering.md](../../design/visual-answer-rendering.md) · [chunk_visual.py](../../../host/chunk_visual.py)）及历史视觉记录继续保持兼容；已暂停的章节级整章重排探索（[winson-whiteboard.md](winson-whiteboard.md)）不在本方案范围内。

| 编号 | 需求 | 可观察结果 |
| --- | --- | --- |
| R1 | 在当前 chunk 下按需展开，与原文、译文、进度、高亮、笔记完全解耦。 | 展开、收起、跳转引用、失败重试后仍能回到原段；生成内容在正文选区计算之外渲染，不直接套用原文字符偏移。 |
| R2 | 模型自主决定讲解重点、叙述顺序与表达形式；允许图文混排，也允许纯文字。 | 两句话讲清的术语或限定保留文字/公式；条件直接写在分支旁，单位靠近数值，示例紧邻规则，无需在图与下方边清单之间来回对照。 |
| R3 | 稳定性以信息表达衡量。 | 同一材料重复生成允许标题与块数变化，但关键事实、方向、单位、锚点和限定条件一致；相同已接纳数据在同一渲染版本下可确定性重放。 |
| R4 | 原文事实可追溯，教学示意可识别。 | 关键数字、比较项与分支依据可定位到同一来源版本引文；构造算例必须列明假设、绑定原文规则并就近标注「机制示意 · 非实测」，可复算结果由 Host 复算。 |
| R5 | 只读静态内容逐块流式交付与安全降级。 | 原文持续可读；单块闭合且通过校验即原位显示。窄屏、长中文标签、深浅主题切换及单块失败时，核心信息仍可读且可回退至有依据的文字或表格。 |

## 2. 整体架构与技术选型

```text
① 浏览器前端（React 联合类型渲染）
      ↑ SSE 块级事件（正文增量 + 已校验语义块）
② Python Host（本地服务：确定性预组包 → 查缓存 → 逐行解析 NDJSON → 毫秒级安检）
      ↑ NDJSON 逐行流（message/delta）
③ AI Backend（Codex / DeepSeek / Antigravity / Cursor，单轮零工具直出）
```

核心技术决策及源码依据：

- **声明式静态图文（A2UI 思路）**：目标限定为静态图文混排，不含需要局部状态计算的交互式小程序，因此采用声明式组件目录（Catalog）加客户端原生组件渲染，不引入服务端 JS 编译器、iframe 或客户端沙箱。
- **纯 React 联合类型分发**：模型与 Host 之间采用 NDJSON 交换结构化数据，前端收到的已是 Python Host 校验通过的完整 JSON 块，直接通过 TypeScript 联合类型 `switch (block.type)` 分发给固定 React 组件。由同一份 Schema 同步生成给模型的组件目录、Python 校验规则与前端类型，将契约维护收敛到最小集合。
- **复用既有渲染底座，不新增第三方图形库**：自然段、公式、常规对照表与流程/时序图优先复用 Focus 已有能力（[MarkdownContent.tsx](../../../ui/packages/reader-ui/src/MarkdownContent.tsx)、KaTeX 0.16.47、自带懒加载与 strict 安全及主题同步的 [MermaidDiagram.tsx](../../../ui/packages/reader-ui/src/MermaidDiagram.tsx)）；仅针对盲测确证有明显阅读摩擦的高频关系，编写少量原生 React/CSS/SVG 组件。
- **多后端流式兼容**：Focus 四个内置后端（[codex.py](../../../host/backends/codex.py)、[acp.py](../../../host/backends/acp.py) 及 `host/backends/manifests/*.json`）均已声明 `streaming: true` 并在驱动层发送 `message/delta`。正式接入时只需在 [candidates.py](../../../host/candidates.py) 增加流式行回调并在 [server.py](../../../host/server.py) 增加块级 SSE 帧，不绑定单一厂商能力；若某后端仅返回整包结果，Host 自动按结束提交降级。

## 3. 端到端实施流程

### 3.1 Python Host 确定性预组包

点击「梳理这段」后，Python Host 在调用模型前本地完成证据封闭：

1. 固定 `sourceId`、`bundleVersion`、`readingVersion`、`planId`、`chunkId`。
2. 按优先级与 token 预算确定性收集：**当前 chunk 原文与译文 + 章节标题链 + 相邻 ±1 段 + 当前段显式引用的表头/表身/图注 + Plan Glossary 在本段命中的条目**。
3. 为每条入选片段分配稳定 `evidenceId`、原文行范围与精确引文，并明确标示“当前段”与“补充上下文”的身份；首次出现但无明确定义的术语不自动推断为定义。
4. **首版采用单轮零工具直出**：模型直接基于上下文包生成讲解，避免多轮工具检索拖慢首字延迟、破坏缓存键确定性，也避免跨全文不完整定义检索引发的误导。仅当盲测表明“远距跨节定义缺失”构成高频错误时，再评估开放 [task_tools.py](../../../host/backends/task_tools.py) 既有的只读 `search`/`read_range`。

### 3.2 缓存与系统提示词

- **独立派生缓存**：缓存键纳入当前展示文本、上下文包规范化摘要、用户问题（如有）、提示词与组件 Schema 版本及影响产物的生成配置。命中缓存直接返回，未命中则发起生成；仅完整接受的产物写入独立派生缓存，不覆盖原有 visual v1 文件。
- **固定提示词（非运行时 Skill）**：指令存放于 `host/prompts/chunk_explanation.md`（与 [source_discussion.md](../../../host/prompts/source_discussion.md) 同路径），经 `instructions` 传入各后端。不做成运行时 Skill，也不附带模型侧脚本——ACP 后端（DeepSeek / Antigravity / Cursor，见 [acp.py](../../../host/backends/acp.py)）显式拒绝 `skills`，且所有确定性组包、校验与复算均已在 Python Host 进程内执行。
- **精简提示结构（控制在约 600–1000 tokens）**：
  1. **编辑规则（4–5 句）**：先抓住读者最卡壳的问题、前提或截止条件；两句话能讲清则只输出文字块，禁止为凑版式强行画图；保留原文限定与不确定性；示意图必须列明假设。
  2. **组件目录（Catalog）**：由单一 Schema 自动生成并注入，列出允许的 `type`、必填字段与用途边界。
  3. **NDJSON 协议约定（2–3 句）**：严格一行一个合法 JSON 对象，禁止 Markdown 代码围栏与多余前后缀，关键事实引用包内 `evidenceId`。
  4. **极短正反示例（至多 2 个，各 2–3 行）**：一个“纯文字跳过画图”示例，一个“文字 + 1 个语义块”示例，避免长样板诱导模型机械套用固定卡片数量。

### 3.3 NDJSON 块协议与逐块流式交付

模型按行输出有序块，每行是一个独立闭合的 JSON 对象。Host 对 `message/delta` 按换行符切分（容错跳过空行与意外代码围栏），每闭合一行即校验并通过带 `taskId` 与递增 `seq` 的 SSE 事件推送前端；半截 JSON 绝不发往渲染层。

协议示例（简写，`evidence` ID 必须能在上下文包内解析到原文位置）：

```json
{"id":"lead","type":"text","markdown":"任务是否还能取消，关键截止点在本地工作线程把它送入 Call Q 之前。","evidence":["worker.cancelled"]}
{"id":"cancel-before-enqueue","type":"decision","question":"线程查到的任务是否已取消？","branches":[{"when":"已取消","action":"删除对应字典项","terminal":true,"evidence":["worker.cancelled"]},{"when":"未取消","action":"重新封装并送入 Call Q","terminal":false,"evidence":["worker.enqueue"]}]}
```

若为教学示意块，额外携带 `"illustrative": true` 与 `"assumptions": [...]`，由前端在图旁固定渲染「机制示意 · 非实测」。

### 3.4 Python Host 轻量逐块校验

Host 对每一行闭合 JSON 执行毫秒级本地校验（总耗时约 1–5 ms/块，相对模型 15–19 秒耗时可忽略），仅保留两层确定性安检：

1. **第 1 层：格式与安全白名单**。验证 JSON 合法性、`type` 属于已注册组件白名单、字段类型/必填项/长度与总大小上限（≤ 16 KiB），拦截非法字段与畸形结构。
2. **第 2 层：引文落地与数值/算术核对**。验证所有 `evidenceId` 归属当前 Source 与 Bundle 版本且存在于本次上下文包中；实测表格数值沿用 `Decimal` 精确核对（零容差，单位与比较条件一致，缺测保留 `null` 不补零）；可复算的教学算例由 Host 复算结果并强制附带示意标记。

本方案不再沿用现行 [answer_visual.py](../../../host/answer_visual.py) 中禁用 `if`/`未`/`不`/`假设` 的 `check_edge` 句式正则，避免误杀条件分支与合理改写；释义是否忠实于引文，通过引文就近可回溯与盲测评测共同约束。

### 3.5 失败降级、中断与并发恢复

- **单块失败隔离**：某块未通过第 1/2 层校验时，仅降级为有依据的文字/表格或丢弃该块，已通过校验的正文与其他块照常保留。
- **中断与防覆盖**：取消或连接中断时立即释放占位并标明未完成，不写入缓存；相同事件按 `(taskId, seq)` 幂等处理；重试生成新 `taskId`，过期回调在作用域与任务核对后丢弃，不覆盖最新结果。

## 4. 首轮组件范围与演进原则

先用最小集合跑通归因盲测，再按实测缺口逐个增补组件；所有字体、配色、栏宽、换行与深浅主题适配统一由宿主负责：

| 层次 | 表达形式 / 组件 | 适用场景 | 实现方式 |
| --- | --- | --- | --- |
| **默认复用层** | `text`（受控 Markdown + KaTeX + GFM 表格 + 带边标签的 Mermaid） | 术语与条件限定、公式推导、普通对比表、标准流程图与消息时序图 | 直接复用现有 [MarkdownContent.tsx](../../../ui/packages/reader-ui/src/MarkdownContent.tsx) 与 [MermaidDiagram.tsx](../../../ui/packages/reader-ui/src/MermaidDiagram.tsx) |
| **首轮纯 React 语义块（2 个）** | `decision`（条件分支/截止点） | 需要将判断条件直接标在分岔路径旁、明确区分终止与继续路径的规则 | 原生 React + CSS，桌面并排、窄栏纵向堆叠，点击引用直达原文 |
| | `comparison`（同维度对照） | 两种对象、机制、配置或阶段按共同维度并排对照，附单位与限定条件 | 原生 React + CSS，逐行/逐项附引文入口，窄栏自动转卡片行 |
| **已有能力复用** | `chart`（实测定量图） | 同单位、同条件的实测数据比较 | 复用 [figures.tsx](../../../ui/packages/answer-visual/src/figures.tsx) 受控图表并保留语义数据表 |

**扩展条件**：更细分的组件（如双终点区间轨道、分层分组拓扑等）在首轮不预建；只有当离线盲测在真实陌生材料上证明上述默认层 + 2 个语义块仍造成明显误读或频繁回查原文时，再以纯 React 组件形式按需新增。

## 5. 原型基础与分阶段验证计划

既有原型已提供三项明确约束：静态样稿仅能校验栏宽与图型，不能推论自动选型；探针 [run_probe.py](../../../ui/packages/answer-visual/prototypes/unseen-chunk/run_probe.py) 验证了单轮流式既可跳过画图也可在结束前出图（单次参考观测首图 ~15.3 秒、整轮 ~19.2 秒）；组件化原型 [editorial.tsx](../../../ui/packages/answer-visual/prototypes/unseen-chunk/editorial.tsx) 同时改了提示和组件且硬编码了进程池名词，未隔离改善来源。

### 阶段 1：离线原型与 3 臂归因盲测（下一步执行，不改正式 Host）

1. **固定测试集**：准备 6–8 段未经调优的真实陌生技术段落（覆盖术语限定、条件分支/截止点、多模块时序、对象/数值对比、跨段机制及证据不足反例），预先写定每段关键事实、读者核心问题与理解题。
2. **三臂同源对照**：固定同一模型配置、同一确定性预组上下文包、同一套精简编辑提示，每段独立生成 3 次：
   - **臂 1（基线）**：现行 Focus「正文 + 现有 Flow/Chart」。
   - **臂 2（最小路线）**：新编辑提示 + 仅使用默认复用层（Markdown / KaTeX / GFM 表格 / 带边标签 Mermaid）。
   - **臂 3（受控组件）**：新编辑提示 + 默认复用层 + 纯 React 渲染的 `decision` 与 `comparison` 块。
3. **记录与判停标准**：分开统计结构与引文通过率、限定条件遗漏、方向/数值错误、强行画图比例、单块接收耗时，以及桌面与窄栏下读者回答预设理解题的正确率、用时与回查原文次数。
   - 若臂 2 已拿到绝大部分理解收益，正式版优先只落默认复用层，暂不增新组件；
   - 若臂 3 在分支与对照类段落上相对臂 2 有稳定且可辨认的理解与读图收益，再将对应纯 React 块纳入首版；
   - 若单轮生成在陌生材料上出现高频漏条件或事实曲解，优先修正上下文包与提示词，暂缓接入正式入口。

### 阶段 2：隔离 Host 接入与正式验收（阶段 1 通过后启动）

在隔离工作区打通真实精读入口：扩展 [candidates.py](../../../host/candidates.py) 的流式行解析回调、[server.py](../../../host/server.py) / [service.py](../../../host/service.py) 的块级 SSE 事件、第 1/2 层逐块校验、取消重试与独立派生缓存；完成 `pnpm reader:typecheck`、`pnpm reader:test`、`pnpm reader:build`、受影响的 Host Python 测试，以及冷启动/缓存命中、单块降级、阅读位置与高亮/笔记隔离的端到端验收。

参考讨论与共识演进记录见：[小段按需讲解白板](../chunk-explanation/winson-whiteboard.md)。
