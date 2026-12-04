# FOCUS 译文修订恢复与 `methods/` 重构联合实施方案

2026-12-04 · 评审整合稿 · 实施已合入集成分支，现场工作区验收待补。 [验收记录](../../.scratch/focus-translation-recovery-and-methods-refactor/acceptance.md)

本方案由 [focus-translation-repair-and-recovery.md](focus-translation-repair-and-recovery.md) 与 [focus-methods-refactor.md](focus-methods-refactor.md) 结合现网源码审核后合并而成，按 **「止血修复 → 工程收口 → 底层存储演进」** 的顺序分三阶段推进。

## 执行顺序与依赖关系

| 阶段 | 对应主题 | 优先级与定位 | 主要修改范围 | 阶段出口 |
|---|---|---|---|---|
| **阶段一（P0）** | 译文修订提交前校验、自动恢复与跨层诊断 | **最高**；修复真实数据污染、死循环重试与错误吞没 | `.agents/core/reading_application.py`、`.agents/core/source_translation.py`、`.agents/core/batch_application.py`、`host/reading_runtime.py`、`host/service.py`、前端状态展示 | 坏稿无法落盘、历史故障样本可一键自愈、原文与博客入口不被阻塞 |
| **阶段二（收口）** | 移除 `methods/` 目录，提示词与渲染归位 | **次之**；与阶段一几乎零代码冲突，范围小、风险低 | `.agents/core/blog_application.py`、`.agents/core/blog_renderer.py`、`.agents/core/assets/katex/`、`.agents/core/discussion_application.py`、`host/blog_runtime.py`、`host/service.py`、`host/prompts/`、`integrations/dsh-focus/worker.py` | 干净检出不含 `methods/`，博客生成、离线渲染、来源讨论与 DSH 全部通过 |
| **阶段三（P1）** | 按 Segment 保存唯一有效译文与误报评估 | **最后**；数据结构收敛与校验精度演进 | `.agents/core/source_translation.py`、`.agents/core/reading_application.py`、批注与旧 Plan 投影兼容层 | 移除延迟合并队列、局部修订不破坏分段粒度、完成真实样本误报评估 |

> 两项工作的代码修改面高度正交，仅在 `host/service.py` 的不同职责区（阅读准备/状态汇总 vs 讨论指令组装）有轻微交集。先交付阶段一止血，再收掉阶段二，最后独立推进需要历史兼容与误报评估的阶段三，整体风险最低。

---

## 阶段一（P0）：译文修订提交前校验、自动恢复与跨层诊断

### 1.1 源码核实的故障根因

以《Empowering Hybrid Attention Models on NPUs》现场故障为代表，PDF 与博客均已发布，失败发生在阅读准备的全文质检阶段（9 条待合并修订中有 3 条公式不匹配，如 `chunk-004` 仅需删空格却将 `$S_{t - 1}$` 改坏为 `$t$`，另有 `chunk-008`、`chunk-010`）。对照现网源码，阻塞链条如下：

| 当前步骤 | 源码位置与实际缺陷 |
|---|---|
| 首轮翻译 | `SourceTranslation.add_candidates()` + `validate_markup()`（`.agents/core/source_translation.py`）使用 `zip_longest` 逐位检查受保护内容，首项缺失会引发后续级联误报 |
| 质检与修订 | `ReadingCore.commit_translation(..., repair=True)`（`.agents/core/reading_application.py`）未做结构校验，直接覆盖 `records/{chunk_id}.json`，再将 `(source_lines, translation)` 写入 `run["document_repairs"]`；`ReadingApplication` 修订循环无 `feedback` 返工路径 |
| 全文合并 | 直到 `commit_check()` 通过后，`_apply_document_repairs()` 才调用 `validate_markup()` 校验并合并；一处公式差异即中止合并，此时段落 record 已被坏稿覆盖 |
| 用户重试 | `ReadingCore.resume()` 将 `repair_rounds` 重置为 `0`，重启/重试后重新读回坏稿并绕过轮次限制 |
| 跨层报错 | `host/service.py` 的 `_prepare_uploaded_reading()` 将所有非 ready 结果概括为 `translation_failed`；`.agents/core/batch_application.py` 的 `BatchApplication.run()` 捕获所有异常后丢弃原始消息，统一覆盖为 `处理未完成，请检查服务配置后重试。` |

**阶段一成功标准**：用户从正常入口恢复一次，系统自行定位错误、决定是否返工、复用已完成产物，并明确展示哪些内容已可阅读；重复点击、模型持续输出坏稿或 Host 重启，均产生确定且可解释的结果。

### 1.2 先定性：区分阻断问题与润色建议

质检报告分别保存 **阻断问题（blocking）**、**润色建议（advisory）** 与已有的 **原文问题（`source_issues`）**，并保留完整 `coverage`。阻断问题必须定位到对应原文与译文，说明哪项含义受损。旧格式报告中含义不明的自由文本问题在恢复时进入重新分类。Core 依据当前有效译稿与报告版本计算 `ready`。

| 当前有效译文情况 | 处理与终态 |
|---|---|
| 空格、标点、排版或一般措辞建议 | 默认保留译文，记录为 `advisory`。整篇仅余此类建议且满足既有就绪条件时允许 `ready` |
| 漏译、对象颠倒、结论反转等实质错误 | 对受影响段落启动有界修订。预算耗尽后保留原稿与具体诊断，该版本译文保持未通过质检 |
| 原文自身的 OCR 缺陷、数字冲突 | 沿用 `source_issues` 供读者核对，允许忠实译文通过 |
| 修订候选违反公式、图片或代码约束 | 拒绝候选，沿用最近一版可信译文；是否发布取决于该可信译文是否仍有阻断问题 |

### 1.3 提交前校验、集中反馈与跨重启有界预算

1. **统一结构门禁**：Core 根据 Source、Parser Bundle、阅读版本与段落范围获取规范 Markdown。首轮翻译、修订提交（`commit_translation(..., repair=True)`）和最终合并共用同一套原文范围与受保护内容校验规则；批次形状、段落身份、标题层级等既有检查继续在各自入口执行。
2. **序列对齐与集中反馈**：
   - 将 `SourceTranslation.validate_markup()` 中的 `zip_longest` 替换为确定性序列对齐（如 `difflib.SequenceMatcher`），对图片、行内公式与原样保留内容一次性收集整段差异，标记缺失、新增或替换，避免首项缺失导致后续项被逐项误报。
   - 实现前核对 `inline_math` 正则与 `verbatim_ranges()` 对行间公式 `$$...$$` 及跨行结构的覆盖边界，避免引入新的漏检或误报。
   - 保持现有严格通过条件；模型一次收到段落标识、原文行范围、完整差异列表、原质检意见和本轮被拒稿。`TranslationIssue` 保留首项字段兼容现有调用方。
3. **版本门禁与语义复检**：
   - 校验通过后，由 Core 核对候选绑定的 `attempt`、原文版本和旧译文修订号，再提交到有效记录；迟到或基线失效的候选不得覆盖当前版本。
   - 结构通过后仍需按原质检意见核对语义，**优先对受影响 chunk 定向复核**，避免无界重跑全量质检引入新的非阻断措辞建议；**语义复检不通过同样计入同一问题的预算**。
4. **跨重启持久化预算与防漂移兜底**：
   - 同一版本、同一段落、同一基线和同一问题最多生成 **3 次候选（含首次）**。
   - 问题标识由「原文定位 + 有限枚举的稳定问题类别（如 `omission` / `relation_reversal` / `factual_error` / `terminology` / `style`）」构成；同时增加 **chunk 级总尝试上限** 作为兜底，防止模型在两次质检中切换类别绕过单问题 3 次上限。
   - Core 在派发前持久化问题标识与已用次数；返回后记录差异、候选处置和剩余预算。`ReadingCore.resume()` **不得清零** 已持久化的修订预算；模型改写措辞、刷新页面、重新质检、用户重试或进程中途退出均不刷新预算。
   - 第三次仍失败时，保存最后差异与未解决的原始意见，继续处理其他段落。恢复基线选取同版本最近的可信译文（含此前已通过的合法修订），相同问题沿用已记录处置。
5. **接口兼容**：模型反馈扩展覆盖内置 `AgentReadingRuntime`（`host/reading_runtime.py`）、兼容适配器与测试替身；常规翻译调用保持可用。

### 1.4 双写中断恢复与历史坏任务自愈

1. **原子提交意图（P0 双写保护）**：P0 暂保留 chunk record 与全文译文两种表示。跨文件更新前先原子写入提交意图（含段落、源版本、基线与候选摘要、经校验的候选或其持久引用）。Core 在工作区写入权与当前 `attempt` 校验下幂等推进：恢复时按摘要判断各目标处于旧版还是已应用版，先补齐缺失写入再标记提交完成；出现未知版本时隔离候选并重新核对有效基线。读取端只将完整提交的对应版本公布为就绪。
2. **历史坏任务恢复**：
   - 首次恢复旧格式失败任务时，按绑定的来源和阅读版本核查待合并修订（`document_repairs`）以及已被覆盖的段落 `records/{chunk_id}.json`。
   - 结构合格的候选继续参与原有质检；结构非法的候选隔离，并从可信全文译文（`SourceTranslation`）重新投影对应 record。缺少可信基线时仅重建受影响范围（受同一预算约束）。
   - 历史记录缺少提交意图时，同时排查「仅 record 被改写、队列尚未登记」的情况。恢复完成标记与修订进度一同持久化，再次进入可安全重放。
   - 现场样本应识别出 6 条结构通过、3 条结构失败（仅作回归断言），恢复后按原质检意见决定是否返工，空格建议直接按 `advisory` 处置。
3. **并发与单写者**：Host 负责调度与防重入，Core 负责版本、写入与恢复；两个不同请求同时恢复同一来源时仅允许一个活跃写入者。

### 1.5 跨层诊断透传与按产物呈现

1. **逐层保留真实诊断**：Core 保存阶段、来源及版本、段落与行范围、问题类别、严重级别、尝试次数、处置和可读摘要；`host/service.py`（不再一刀切覆盖为 `translation_failed`）与 `.agents/core/batch_application.py`（不再将所有非服务异常覆盖为“请检查服务配置后重试”）逐层保留这些字段。模型使用的完整被拒稿与内部调用细节留在修订执行路径。
2. **按产物独立展示（限定 P0 UI 边界）**：
   - 知识库从已发布资产推导原文与博客的可用性，将译文就绪状态及告警单独展示，例如：
     - 仅有润色建议：「原文和博客可读。译文已就绪，有 1 条措辞建议。」
     - 仍有严重错译：「原文和博客可读。译文质检未通过，第 12 段的比较对象仍有误。」
   - P0 的 UI 改动仅限于**透传真实阶段/摘要文案**与**保持已发布原文和博客入口可点击**，不引入新的交互面板；正式精读和对话仍按所选阅读版本的就绪条件开放。

---

## 阶段二（收口）：移除 `methods/` 目录与提示词／渲染归位

### 2.1 目标、边界与源码核实

移除顶层 `methods/`，将模型提示词放回使用它的 Host，将博客素材准备、HTML 渲染和离线 KaTeX 资产放回 Core。保持现有 Web 入口、后端调用协议、博客发布与历史产物读取方式不变。本次**不引入** Skill 加载机制、Prompt 哈希、通用资源加载器或新的发布机制，也不重构其他阅读提示词。

源码核实结果：
- `methods/` 当前共 7 个有效文件（`article-blog/` 6 个 + `source-discussion/METHOD.md` 1 个）。
- `.agents/core/blog_application.py` 动态加载 `article2blog.py` 后，运行时**仅调用** `_prepare_registered(workspace, source_id, candidate)` 与 `_render(candidate, embed_images=True, bundle=bundle)` 两个函数；脚本其余 CLI 入口无运行时调用。
- `host/service.py` 仅在一处拼接 `self.discussion_app.method()` 与硬编码讨论规则；`host/blog_runtime.py` 仅拼接 `reading-blog-method.md`、`reading-format.md` 与硬编码写作要求。

### 2.2 目标目录结构

```text
.agents/core/
  article_blog.py           # 博客产物契约、确定性校验、metadata、发布（保留 article-blog-v2）
  blog_application.py       # 准备、生成、校验、发布的编排（移除 method_dir 与动态导入）
  blog_renderer.py          # 注册素材准备与 HTML 渲染（提供清晰公开函数）
  assets/katex/             # 离线公式渲染资源（katex.min.css, katex.min.js）
  discussion_application.py # 确定性的来源绑定与范围校验（删除 method()）
host/
  blog_runtime.py           # 按模块路径加载提示词、构造候选 Schema、调用 Backend
  service.py                # 按模块路径加载讨论规则，结合动态上下文组装指令
  prompts/
    reading_blog.md
    source_discussion.md
```

### 2.3 迁移步骤

1. **迁移博客渲染与 KaTeX 资产**：
   - 从 `methods/article-blog/scripts/article2blog.py` 提取现用的注册素材准备（`_prepare_registered`）与 HTML 渲染（`_render` 及相关辅助函数）到 `.agents/core/blog_renderer.py`，搬迁 KaTeX 资产到 `.agents/core/assets/katex/`。
   - 使用普通模块导入与明确函数接口，移除 `BlogApplication` 的动态 `importlib` 加载、`method_dir` 参数以及旧脚本的 `sys.path.insert` 注入；保留对外产物路径、校验和 Core 单写者发布流程。
   - 不迁移无人使用的旧 CLI 入口；删除前全局搜索代码、部署脚本与测试确认无残留引用。
2. **收拢博客提示词**：
   - 将 `methods/article-blog/reference/reading-blog-method.md`、`reading-format.md` 及 `host/blog_runtime.py` 中面向模型的文字约束合并为 `host/prompts/reading_blog.md`，由 Host 按模块相对路径读取（不依赖启动工作目录）。
   - 正文统一使用 `[n]` 并在 `## 参考文献` 下给出编号条目，删除“作者／团队＋年份”和“两篇正文”的旧要求；继续生成一篇用户可见博客并保留内部 `evidence/evidence-map.md` 契约。Host 持有响应 Schema，Core 继续独立校验候选。
3. **收拢来源讨论提示词**：
   - 将 `methods/source-discussion/METHOD.md` 与 `host/service.py` 中的固定讨论规则合并到 `host/prompts/source_discussion.md`，删除 `DiscussionApplication.method()`。
   - 运行时仍按原条件绑定讨论范围、区分绑定材料与外部证据、处理显式笔记授权及视觉辅助，不将动态上下文写进静态文件。
4. **迁移 DSH、适配测试并删除 `methods/`**：
   - 将 `integrations/dsh-focus/worker.py` 的 `live_context()` 改为读取 `host/prompts/reading_blog.md`，保持现有响应形状，不维护第二份规则（默认保留 DSH；若另行决定下线则先明确移除入口与测试）。
   - 同步改造强绑定旧路径的测试：
     - `tests/test_blog_html.py`：移除 `_broken_method_dir()`，改为直接 patch `blog_renderer` 覆盖渲染失败分支，不为测试保留 `method_dir` 后门。
     - `tests/test_dsh_focus_worker.py`：核对 `context["method"]` 中 `"article-blog"` 断言与下游兼容性。
     - `tests/test_article_blog_method_pack.py`、`tests/test_article_reading_journey.py`、`tests/test_html_ingestion.py`、`tests/test_blog_runtime.py`、`tests/test_blog_host.py`、`tests/test_blog_application.py`：改为验证新模块路径、接口与实际行为。
   - 迁移检查全部通过后删除 `methods/`。
5. **整理文档与版本标记**：
   - 将 `docs/requirements/reading-blog-guide.md`、`docs/requirements/blog-reading-format.md` 等重复文档改为指向 `host/prompts/reading_blog.md` 的索引；历史 ADR 保留不抹除。
   - 继续由 `.agents/core/article_blog.py` 维护并写入 `article-blog-v2` 版本标记，旧版 `article-blog-v1` 产物仍按既有兼容规则读取。

---

## 阶段三（P1）：按 Segment 保存唯一有效译文与误报评估

### 3.1 单一权威数据源（Segment）

- 以 `SourceTranslation` 中带版本的 `segment` 为译文唯一权威记录。质检保留 chunk 和全文上下文，修订目标直接落到具体 segment；chunk record 通过版本引用或可重建投影读取。
- 消除当前 `SourceTranslation.segments(start, end, translated=text)` 将整个修订 chunk 合并为单个粗粒度 `granularity="group"` segment 的问题，局部修订保留原文范围、证据定位和其他段落边界。
- 验证旧 Plan、历史阅读版本与已有句内批注/小段笔记的投影一致性后，再移除 `document_repairs` 延迟合并队列。

### 3.2 校验误报独立评估

- 在真实案例上单独评估 `validate_markup` 误报：成对比较合法调序与变量角色颠倒，检查公式重复次数、代码块与有语义的 LaTeX 空白。
- 多重集统计仅作为辅助诊断，不替代语义关系判断（单靠多重集无法识别比较方向反转）。
- 空格等确定性整理严格限定在普通文本节点，不触碰公式、代码或受保护标记。

---

## 统一验收矩阵

所有用例均需在对应阶段完成并留存验证记录；阶段一的真实样本使用失败工作区的一致性副本，自动化回归使用最小合成样本。

| 阶段 | 验收项 | 通过条件 |
|---|---|---|
| **阶段一（P0）** | 历史坏状态恢复 | 现场样本识别出 6 条结构通过、3 条结构失败，错误 record 被隔离并从可信基线恢复；再次进入结果一致，MinerU 提交次数与已发布博客版本无变化 |
| **阶段一（P0）** | 集中反馈与序列对齐 | 单段同时漏公式并改坏图片引用，两类差异同轮反馈；漏掉首项公式不导致后续项级联误报；第二次候选合格后正常合并 |
| **阶段一（P0）** | 返工耗尽与分级终态 | 连续 3 次坏稿均无法覆盖有效译文；残留 `advisory` 允许 `ready`，残留实质错译保持未通过但原文和博客入口可用 |
| **阶段一（P0）** | 重放、并发与跨重启预算 | 重放同请求或并发恢复仅产生一个活跃 `attempt`；第二次派发后重启，同一问题最多再生成 1 次；迟到响应不可写入；切换问题类别无法突破 chunk 总上限 |
| **阶段一（P0）** | 跨文件双写中断 | 分别在保存提交意图后、写 record 后、写全文后模拟中断，恢复后全文与段落指向一致版本；旧格式仅 record 被覆盖的样本也可自愈 |
| **阶段一（P0）** | 跨层诊断透传 | 从正常上传与重试入口验证 Core → Host → Batch → UI，显示真实阶段、产物状态与具体原因，不再被吞成 `translation_failed` 或“检查服务配置” |
| **阶段二（收口）** | 干净检出与跨目录启动 | 不含 `methods/` 的检出在不同工作目录下均可加载提示词与 `.agents/core/assets/katex/` 资源，确认打包/部署不跳过隐藏目录下 `.css`/`.js` 文件 |
| **阶段二（收口）** | 博客生成与离线渲染 | 生成含编号引文 `[n]`、图片及行内/块级公式的博客，通过 Core 校验；离线打开 HTML 时图片与 KaTeX 公式实际渲染 |
| **阶段二（收口）** | 历史产物与重渲染保护 | 覆盖已有博客读取与 HTML 重渲染，不改写已发布的 Markdown、证据映射或 `article-blog-v2` / `v1` 版本元数据 |
| **阶段二（收口）** | 讨论、DSH 与无残留依赖 | 来源讨论的证据范围、笔记约束与视觉条件不变；DSH `liveContext` 从新路径返回可用响应；代码、测试与部署脚本无运行时旧路径依赖 |
| **阶段三（P1）** | Segment 投影与误报评估 | 修改单一 segment 后重新切 Plan，译文与证据定位/批注保持正确；合法调序与关系反转样本分别得到预期处理 |
