# Focus「梳理这段」正式实施文档

2026-12-07 · 状态：已批准实施 · 设计依据：[chunk-explanation-requirements.md](../discussions/generative-reading/chunk-explanation-requirements.md) · v3 原型参考：`tmp/tarsim-ch2-proto/`

本文档定义如何将已验证的 v3 视觉图形版「梳理这段」正式接入 Focus 逐段精读主路径，并清理过时的 OpenUI Lang 透传层、自动 `chunk-visual` 路径及历史原型目录。实施过程严格遵守 [CONTEXT.md](../../CONTEXT.md) 领域契约与 [docs/design/README.md](README.md) 视觉规范。

---

## 1. 范围边界与清理清单

### 1.1 纳入范围
- 逐段精读（`ReadingChunk`）中按需触发的「梳理这段」静态图文讲解：
  - Python Host 确定性预组包 + 独立派生缓存 + 单轮零工具 NDJSON 流式生成 + 第 1/2 层毫秒级逐块校验 + SSE 块级推送；
  - 纯 React 联合类型渲染（`text`、`flowgraph`、`layers`、`scale`、`matrix`、`decision`），使用 Focus 原生 `--reader-*` 设计令牌，支持浅色（`mist`）与深色主题及窄栏自适应；
  - 对话阅读（`ConversationReader`）原有的 `answer_visual.py` 实测图表功能**继续保留**，但其前端 `VisualBlocks.tsx` 去掉 OpenUI Lang 中转，改为纯 React 直接分发。

### 1.2 明确不纳入
- 不做交互式小程序、JS 编译器、iframe 或客户端沙箱；
- 不引入任何新的第三方图表/布局库（不引入 AntV、ELK.js，也不保留 `@openuidev/*`）；
- 不做运行时 Skill 或模型侧脚本（ACP 后端显式拒绝 `skills`）；
- 不改变 Reading Cursor、划词高亮、句子备注、显式 Reading Notes 与原译文契约。

### 1.3 可直接删除的过时文件与依赖
实施时清理以下已过时或不兼容的代码与依赖（历史验收文档与 `.scratch/` 记录不动）：

| 类别 | 路径 / 项 | 清理方式 |
| --- | --- | --- |
| OpenUI 依赖 | `ui/packages/answer-visual/package.json` 中的 `@openuidev/react-lang`、`@openuidev/lang-core` | 移除依赖并更新 `pnpm-lock.yaml`；`VisualBlocks.tsx` 改为纯 React `switch (block.type)` |
| 旧自动逐段视觉 | `host/chunk_visual.py`、`tests/test_chunk_visual.py`、`tests/chunk_visual_browser.py` | 删除文件；从 `host/service.py`、`host/server.py`、`http-reader-host.ts`、`reader-contracts/src/index.ts`、`FocusReader.tsx`、`ReadingChunk.tsx` 移除 `request_chunk_visual` / `chunk-visual` 自动触发路径 |
| 旧原型目录 | `ui/packages/answer-visual/prototypes/tarsim/`、`ui/packages/answer-visual/prototypes/unseen-chunk/`、`ui/apps/standalone/prototypes/tarsim/` | 删除目录（均基于已废弃的 OpenUI Lang 或硬编码样例） |
| 临时预览文件 | 仓库根目录未跟踪的 `tarsim-ch2-proto.html`（若已不再需要） | 不入库；确认用户下载后可删除 |

---

## 2. 端到端架构与数据流

```text
① 浏览器前端（ReadingChunk 页脚点击「梳理这段」）
      │ POST /library/sources/<sourceId>/chunk-explanation
      ▼
② Python Host（host/server.py -> host/service.py -> host/chunk_explanation.py）
      ├─ 确定性预组包（当前段 + 标题链 + 相邻 ±1 段 + Plan Glossary 命中项）
      ├─ 查独立派生缓存 -> 命中则直接返回已完成记录
      └─ 未命中 -> CandidateTurns.run_streaming() 调起当前激活 Backend（单轮零工具）
            ▲ message/delta 逐行 NDJSON 流（Codex / DeepSeek / Antigravity / Cursor）
      ├─ 每闭合一行 -> 第 1/2 层毫秒级校验（<1ms）
      ├─ 通过 -> 通过 /reader/events 推送 event: chunk-explanation（单块立刻上屏）
      └─ 整轮完成 -> 原子写入独立派生缓存
      ▼
③ 浏览器前端（http-reader-host.ts -> FocusReader -> ReadingChunk -> ChunkExplanation）
      └─ 纯 React 联合类型 switch (block.type) 渲染，点节点/引文就地展开原文出处
```

---

## 3. 单源协议与数据契约（Schema v2）

### 3.1 证据索引与产物信封
```ts
export interface ExplanationEvidenceEntry {
  role: "current" | "neighbor_prev" | "neighbor_next";
  lines: readonly [number, number];
  quote: string;
  kind: "heading" | "prose" | "table_whole" | "table_row" | "code_block" | "math";
}

export interface ChunkExplanationScope {
  sourceId: string;
  bundleVersion: string;
  readingVersion: number;
  planId: string;
  chunkId: string;
  contentRevision: string; // sha256([sourceLines, sourceMarkdown, translation])
}

export interface ChunkExplanationRecord {
  schemaVersion: 2;
  scope: ChunkExplanationScope;
  contextPackHash: string;
  promptVersion: string;
  question: string | null;
  blocks: readonly ExplanationBlock[];
  evidenceIndex: Readonly<Record<string, ExplanationEvidenceEntry>>;
  completedAt: string;
}
```

### 3.2 六类声明式块（TypeScript 联合类型 & Python 校验唯一真源）
每块序列化 UTF-8 ≤ `16 KiB`；每块携带块内唯一 `id`；当 `illustrative === true` 时 `assumptions` 必须为非空字符串数组；所有 `evidence` ID 必须存在于本次 `evidenceIndex`。

1. **`text`**（破题 / 公式 / 边界收束，严禁内嵌 Mermaid）：
   - 必填：`id`, `type: "text"`, `markdown`, `evidence: string[]`
   - 可选：`illustrative`, `assumptions`
2. **`flowgraph`**（React SVG 架构/流程图，替代原生 Mermaid 审美）：
   - 必填：`id`, `type: "flowgraph"`, `title`（≤24字）, `nodes`（2..10个）, `edges`（1..16条）
   - `nodes[i]`：`{ id, label (≤16字), sub? (≤18字), role: "input"|"process"|"branch"|"store"|"output", layer: 0..6, group?, evidence: string[] }`
   - `edges[i]`：`{ from, to, label? (≤12字), dashed?, evidence?: string[] }`（`from !== to` 且两端点存在）
   - 可选：`caption`, `direction: "TB"|"LR"`, `groups: [{ id, label (≤18字), tone: "slate"|"blue"|"teal"|"amber" }]`, `caveat`, `illustrative`, `assumptions`
3. **`layers`**（漏斗折叠 / 嵌套层次图）：
   - 必填：`id`, `type: "layers"`, `title`, `variant: "funnel"|"nested"`, `items`（2..5层）
   - `items[i]`：`{ name (≤26字), tag? (≤8字), keeps: string[] (1..4项，每项≤14字), drops?: string[] (0..3项，每项≤16字), evidence: string[] }`
   - 可选：`caption`, `caveat`, `illustrative`, `assumptions`
4. **`scale`**（相对尺度 / 下界约束轨道图）：
   - 必填：`id`, `type: "scale"`, `title`, `tracks`（2..5条）
   - `tracks[i]`：`{ label (≤18字), sub? (≤18字), start: 0..80, end: 10..100 (start < end), tone: "slate"|"blue"|"teal"|"amber", tag? (≤14字), evidence: string[] }`
   - 可选：`caption`, `threshold: { label (≤16字), pos: 10..90 }`, `caveat`, `illustrative`, `assumptions`
5. **`matrix`**（极简徽章对照矩阵）：
   - 必填：`id`, `type: "matrix"`, `title`, `subjects`（2..3个）, `rows`（2..6行）
   - `rows[i]`：`{ dimension (≤12字), cells: [{ text (≤24字), tone?: "neutral"|"accent"|"good"|"warn" }] (长度等于 subjects), evidence: string[] }`
   - 可选：`caption`, `caveat`, `illustrative`, `assumptions`
6. **`decision`**（条件分岔图）：
   - 必填：`id`, `type: "decision"`, `title`, `question`（≤28字）, `branches`（2..4条）
   - `branches[i]`：`{ when (≤16字), action (≤28字), outcome? (≤24字), terminal: boolean, evidence: string[] }`
   - 可选：`context`, `caveat`, `illustrative`, `assumptions`

契约防漂移：在 `tests/fixtures/chunk-explanation-contract.json` 维护正反例夹具，Python `tests/test_chunk_explanation.py` 与前端 Vitest 共同消费该夹具核验解析与拒收一致。

---

## 4. Python Host 实现规格

### 4.1 新增 `host/prompts/chunk_explanation.md`
采用与 `host/prompts/source_discussion.md` 相同的模块路径加载方式，**不做成运行时 Skill，不附带脚本**。提示词由固定正文 + `host/chunk_explanation.py` 根据唯一 `CATALOG_SPEC` 动态生成的组件目录组成，包含四条硬规则：
1. **图形主讲、少字点睛**：首块 1–2 句点破核心误区；图内节点、词条、矩阵格必须用电报式短语，严禁写长句；不在 `text` 内写 Mermaid。
2. **按语义选真图形**：架构/汇合/分流用 `flowgraph`（即使原文有 Mermaid 也重构）；嵌套或逐层折叠用 `layers`；下界不等式或区间用 `scale`；参数/职责对比用 `matrix` 徽章；开关/截止点用 `decision`；纯单句定义段只出 1 块 `text`。
3. **讲清因果与敏感点**：明确写出前提变化时结论如何翻转、每层/指标省略了什么及不能证明什么；无实测比例的相对轨道必须设 `illustrative: true` 并写明 `assumptions`。
4. **严格 NDJSON 协议**：一行一个完整 JSON 对象，禁止代码围栏与多余前后缀，独立公式 `$$...$$` 上下留空行，所有 `evidence` 只能引用包内 `evidenceId`。附 1 组 2 行极短示例。

### 4.2 新增 `host/chunk_explanation.py`
1. **确定性预组包 `build_context_pack(chunk, all_chunks, source_blocks, glossary, scope)`**：
   - 将当前段按行拆分为可寻址证据单元（保留代码块/Mermaid、独立公式 `$$...$$`、Markdown 表格整表与逐行、标题、段落），前缀 `C.`；
   - 相邻前段末尾 ≤20 行（前缀 `P.`）与后段开头 ≤20 行（前缀 `N.`），显式标明 `neighbor_prev` / `neighbor_next`；
   - 匹配当前段出现的 `Plan Glossary` 词条；
   - 计算规范化 `contextPackHash = sha256(canonical_json)[:16]`。
2. **独立派生缓存**：
   - 路径：`<workspace>/sources/<sourceId>/reading/explanations/<readingVersion>/<planId>/<chunkId>.json`；
   - 命中条件：`schemaVersion == 2`、全套 `scope` 字段完全匹配、`contextPackHash`、`promptVersion` 与 `question`（默认 `None`）一致。
3. **轻量逐块校验 `validate_block(block, evidence_index, seen_ids)`**：
   - **第 1 层**：JSON 合法、`type` 在白名单、体积 ≤16 KiB、无未知字段、必填项与长度/数量上限通过、`id` 不重复；
   - **第 2 层**：全部 `evidenceId` 存在于 `evidence_index`；`illustrative=True` 时 `assumptions` 非空；
   - **明确禁止**引入 `answer_visual.py` 的 `check_edge` 句式正则。
4. **NDJSON 流式行切分器 `NdjsonLineFramer`**：
   - 喂入每个 `delta`，按 `\n` 切分；容错忽略空行及意外的 ```` ``` ```` 围栏行；
   - 单行解析或校验失败只记诊断计数并跳过该块，不中断已通过的其他块。

### 4.3 扩展 `host/candidates.py`
新增 `CandidateTurns.run_streaming(prompt, *, instructions, on_delta, scope, timeout=90, cancelled=None, usage=None)`：
- 复用 `_run` 相同的隔离临时目录、`tools=[]`、`bounded_submission=True`、`deadline` 监控与 `cancel(scope=...)` 机制；
- 收到 `message/delta` 时立即调用 `on_delta(delta)`；若某后端未产生任何 `message/delta` 而只在 `message/completed` 返回完整文本，则在完成时将完整文本一次性送入 `on_delta` 实现平滑降级。

### 4.4 接入 `host/service.py` 与 `host/server.py`
- **HTTP 路由**（`host/server.py`）：
  - `POST /library/sources/<sourceId>/chunk-explanation`：入参 `{ planId, chunkId, readingVersion, contentRevision, question?, force? }`；缓存命中直接返回 `{ cached: true, record }`，未命中启动后台任务返回 `{ cached: false, taskId, scope }`。
  - `POST /library/sources/<sourceId>/chunk-explanation/cancel`：入参 `{ taskId }`，立刻取消对应任务。
- **SSE 推送**（`host/server.py` `/reader/events`）：
  - 在 `HostService` 维护轻量有界队列/序号（如 `explanation_events`），每当任务产生 `started` / `block` / `completed` / `failed` / `cancelled` 时唤醒 `service.condition`，SSE 发送 `event: chunk-explanation\ndata: <json>\n\n`（独立于 `event: text` 与 `event: snapshot`，不抢锁做 JSON 序列化）。
- **并发与生命周期**：
  - 同一 `(sourceId, planId, chunkId)` 发起新请求或重试时自动取消旧任务并生成新 `taskId`；切换来源、重新阅读（Reset Source Reading）、清除讨论或 Host 关闭时统一取消；
  - 仅完整完成且至少有 1 个通过校验的块才落盘写入派生缓存；`ReadingWindow` 投影中对已命中缓存的 chunk 挂载 `explanation`（仅在未禁用时投影）。

---

## 5. 前端实现规格（符合 Focus 视觉规范）

### 5.1 `ui/packages/reader-contracts/src/index.ts`
- 新增 `ExplanationBlock`（6 类联合类型）、`ExplanationEvidenceEntry`、`ChunkExplanationRecord`、`ChunkExplanationEvent`；
- `ReaderChunk` 增加可选 `explanation?: ChunkExplanationRecord | null`；移除已废弃的 `visual` / `visualEvidence`（仅保留 `ReaderMessage.visual` 给对话回答图表）；
- `ReaderHost` 移除 `requestChunkVisual`，新增：
  - `requestChunkExplanation?(sourceId: string, input: RequestChunkExplanationInput): Promise<ReaderHostResult<ChunkExplanationStart>>`
  - `cancelChunkExplanation?(sourceId: string, taskId: string): Promise<void>`
  - 在 `subscribe` 事件回调中透传 `onChunkExplanation?: (event: ChunkExplanationEvent) => void`。

### 5.2 `ui/packages/answer-visual/` 重构与扩展
1. **去掉 OpenUI Lang**：
   - `package.json` 删除 `@openuidev/react-lang` 与 `@openuidev/lang-core`；
   - `VisualBlocks.tsx` 改写为纯 React 直接遍历 `data.blocks` 按 `block.type === "chart" ? <ChartFigure .../> : <FlowFigure .../>` 渲染，保留 `readVisual` 校验、`useDisplayed` 上报与 `AnswerVisual.test.tsx`（更新测试去掉 OpenUI 断言）。
2. **新增「梳理这段」视觉组件**（参考已验证的 v3 原型 `tmp/tarsim-ch2-proto/viewer/` 实现，迁移并整理为正式组件）：
   - `VisualDiagrams.tsx`：`FlowGraphSvg`（含 `groupAnchorX` 分组纵列对齐、跨层边外侧绕行贝塞尔曲线、节点角色顶条、中文/ASCII 宽度换行、点节点查引文）、`LayersFigure`（`funnel` 缩窄漏斗 + `nested` 缩进嵌套帧）、`ScaleFigure`（横向轨道条 + 竖向虚线基准线）、`MatrixFigure`（语义色短徽章网格）、`DecisionFigure`（条件分岔卡，桌面多列、窄栏单列）；
   - `ChunkExplanation.tsx`：纯 React `switch (block.type)` 分发器 + `normalizeDisplayMath()` 块级公式兜底 + 可点击 `EvidenceChips` 与 `EvidenceQuote` 展开块 + `IllustrativeNotice`（「机制示意 · 非实测」）；
   - `explanation.css`：全部基础色、字体、圆角、间距取自 `focus-tokens.css`（`--reader-*`），图内语义色同时定义浅色与 `[data-theme="dark"]` 变量；不得引入第二套字号/颜色体系。

### 5.3 `ui/packages/reader-ui/` 接入逐段精读入口
- **`ReadingChunk.tsx`**：
  - 移除旧 `<ChunkVisual>`；
  - 在页脚 `<footer>` 中与「引用提问」并列增加 ghost 按钮「梳理这段」（已展开时可收起，生成中显示「停止」）；
  - 在 `afterBody` 槽位（带 `data-anno-ui=""`，严格处于正文划词选区计算之外）渲染可收起的 `<details className="ce-drawer">`，支持：
    - 缓存命中直接展示完整讲解；
    - 流式生成时先显示轻量状态条，每到达一个校验通过的块立刻原位追加；
    - 单块失败或整轮中断时保留已到达块并给出「重试」按钮；
    - 点击引文或 SVG 节点就地展开 `<blockquote>` 显示原文行号、角色（当前段/前文衔接/后文衔接）与原句。
- **`FocusReader.tsx`**：
  - 删除第 396–408 行自动调用 `host.requestChunkVisual` 的 `useEffect`；
  - 管理按 `chunkKey` 索引的流式解释状态（`idle | streaming | ready | error | cancelled`），消费 `chunk-explanation` SSE 事件（按 `(taskId, seq)` 去重与防过期覆盖）；
  - 严格确保展开、收起、点引文、重试均**不调用** `continueReading`、不修改 Reading Cursor、不触发笔记/高亮状态变更。

### 5.4 `ui/apps/standalone/src/adapters/http-reader-host.ts`
- 实现 `requestChunkExplanation` 与 `cancelChunkExplanation`；
- 在 `EventSource` 订阅中新增 `addEventListener("chunk-explanation", ...)` 解析并派发到 `FocusReader`。

---

## 6. 实施顺序与验证门槛

### 建议实施顺序
1. **清理与去 OpenUI**：移除 `@openuidev/*`、重写 `VisualBlocks.tsx` 为纯 React、删旧原型目录与旧 `chunk_visual.py` 路径，先跑绿既有对话视觉与前端测试。
2. **后端核心**：新增 `host/prompts/chunk_explanation.md`、`host/chunk_explanation.py`、`CandidateTurns.run_streaming()`，补齐 `tests/test_chunk_explanation.py` 与契约夹具。
3. **Host 接口与 SSE**：接入 `host/service.py` 与 `host/server.py` 的启动/取消接口、缓存投影与 `chunk-explanation` SSE 帧。
4. **前端组件与精读入口**：更新 `reader-contracts`、`answer-visual` 视觉组件、`ReadingChunk` / `FocusReader` / `http-reader-host`，构建 `ui/apps/standalone/dist/`。
5. **全量验证**：执行全部单元测试、前端检查与浏览器验收。

### 必过验收门槛
- **Python 回归**：
  - `PYTHONPATH=tests python -m unittest tests/test_chunk_explanation.py tests/test_answer_visual.py tests/test_repository_boundaries.py` 全绿；
  - 覆盖：预组包确定性、缓存命中/失效、NDJSON 逐行分帧（含围栏容错）、第 1/2 层校验与拒收、单块失败保留已通过块、取消与过期回调防覆盖、无 delta 后端降级。
- **前端检查与构建**：
  - `pnpm reader:typecheck`、`pnpm reader:test`、`pnpm reader:build` 全绿（`ui/apps/standalone/dist/` 已重建）；
  - 确认 `ui/packages/answer-visual` 与构建产物中不再包含 `@openuidev`。
- **浏览器实测**（桌面宽度 + ≤410px 窄栏 + 浅色/深色主题）：
  - 点击「梳理这段」逐块流式上屏，点击 `flowgraph` 节点与引文徽章可查看原句；
  - 展开/收起/重试/取消均不推进 Reading Cursor、不破坏划词高亮与句子备注；
  - 刷新页面后同一 chunk 直接命中缓存显示。
