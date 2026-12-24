# FOCUS Reading Workspace

## Unified reading (ADR 0034)

**Answer Evidence（回答证据）**: A traceable association between a particular answer's claim and original-source content or an external source. It belongs to the answer revision, retains source identity and version, and does not establish that the claim is true. It is neither a saved Reading Note nor a user Reading Highlight.

**Source Document（原文文档）**: The complete readable original representation of a Reading Source at a particular Parser Bundle version, independent of reading plans and translations.

**Reading View Bookmark（阅读视图书签）**: The reader's last manual browsing location in a Source Document. Evidence navigation does not advance this bookmark or Reading Cursor.

The additions above describe the approved new reading model. Existing sequential operations below remain supported during implementation and compatibility migration.

FOCUS 是一个以来源原文为锚点的私人阅读工作台。它保存可跨会话恢复的阅读位置、精简阅读资产及自己的来源讨论，不把外部宿主或 Runtime 的原生日志复制为讨论，也不评价读者的理解、掌握或能力。

## Language

**Backend（后端）**:
用户可在 FOCUS 中独立选择、检查和应用的一条 AI 执行配置。同一 Host 同时只有一个生效 Backend，供各项 AI 任务共用。
_Avoid_: Harness, Driver

**FOCUS Workbench（工作台）**:
打开和操作 FOCUS Workspace 的应用入口；工作台的安装与升级独立于用户阅读数据。
_Avoid_: Knowledge Base, user data directory

**FOCUS Workspace（工作区）**:
一份可独立保存、打开和搬迁的完整私人阅读数据集合，包含一个 Knowledge Base、FOCUS Discussions 和必要的业务恢复信息。
程序、机器凭据及 Runtime 原生会话不属于工作区。
_Avoid_: Code repository, application installation, native Runtime profile

**Knowledge Base**:
FOCUS Workspace 中保存来源、专题及私人阅读资产的本地知识库，是这些资产及其关系的唯一权威集合。
_Avoid_: Host chat history, duplicate asset store

**Topic**:
按阅读意图组织 Reading Source ID 的命名有序集合；顺序就是 Topic Reading 顺序；同时作为来源的专题标签。一份来源可属于多个专题，不拥有或复制来源资产。
知识库按 Topic 展示，同一来源在不同专题中的展示指向同一份来源资产。
名称去首尾空白并忽略大小写后相同的 Topic 是同一个专题。
_Avoid_: Course, physical asset owner, knowledge domain

**Source Library**:
Knowledge Base 内唯一的来源权威集合；每份 Reading Source 及其 Parser Bundle、Reading Plans、Records 与 Notes 只保存一次。
_Avoid_: Topic-owned sources, object store, duplicate source tree

**Reading Source**:
一份已在 Knowledge Base 本地注册、可稳定阅读的来源及其可复用源资产；类型只区分 Paper Source 与 Article Source。
_Avoid_: Learning object, assessment subject, knowledge item

**Inbox Item**:
一份待入库材料及其处理目标、确认和可恢复进展；它本身不是已注册 Reading Source。相同原件已有未完成入库任务时，重复添加指回原任务。
_Avoid_: Reading Source, duplicate parsing task

**Ingestion**:
将来源原件及通过校验的 Parser Bundle 发布到 Source Library 的过程。链接须在创建 Inbox Item 前完成[内容与标题核验](docs/adr/0036-verify-public-links-before-staging.md)。文件和已核验的链接共用发布流程，发布无需额外的模型审核、Reading Plan 或博客。文档发布与所请求的 Topic 关联分别报告结果。
_Avoid_: Reading Preparation, AI quality certification, Topic attachment

**Paper Source**:
以 PDF 提供并由 MinerU 文档模型解析的学术作品。
_Avoid_: Article Source, generic document

**Article Source**:
以 URL、单文件 HTML 或 Markdown 提供的文章或博客，不按发布平台细分。
_Avoid_: Zhihu Source, WeChat Source, Paper Source

**Source Title**:
Reading Source 由发布者或文档给出的完整原题；不混入 Source ID、Source 类型、发布日期或目录消歧信息。
_Avoid_: Source ID, storage name, title with type suffix

**Source Short Name**:
Reading Source 注册时确定的简短、可读且稳定的工作名；优先采用作品公认简称，否则概括其核心对象或主张，确定后不随摘要或展示文案变化。
_Avoid_: Source Title, generated summary, mutable alias

**Source ID**:
Reading Source 注册时分配的稳定引用和目录键；以 Source Short Name 加 `-paper` 或 `-article` 构成，不作为展示标题，只有同名同类型冲突时才追加消歧信息。
_Avoid_: Source Title, source hash, mutable display name

**Source Identity**:
用于识别相同规范 URL、相同 Paper 原件或没有 URL 的相同 HTML 原件并复用已注册 Reading Source 的稳定输入身份；它独立于 MinerU Parser Task ID 与 Source ID。
相同 PDF 内容即为相同 Paper 原件，改名或加入另一 Topic 不产生新 Source 或 Parser Bundle。普通导入时，重新排版的另一份 PDF 构成新的 Reading Source，即使解析出的正文与图片相同。
_Avoid_: Source ID, directory name, display title

**Parser Bundle**:
由来源解析或 Markdown 导入得到的规范来源表示、Markdown、引用图片、最小元数据与结构验证结果。
_Avoid_: Temporary extraction, duplicate source tree, Reading Plan

**Blog Output**:
从 Reading Source 的 Parser Bundle 派生的解释性产物集合，包含 Reading Blog 及其单文件 HTML；它不拥有或修改阅读数据。
_Avoid_: Reading Plan, Reading Record, source bundle

**Reading Blog**:
Blog Output 中按 [Host 写作提示词](host/prompts/reading_blog.md)生成的技术细读长文（`blog.md`）；以问题组织材料、解释方法成立的原因。
_Avoid_: full translation, section-by-section summary, paper2blog（历史资产名）

**article-blog**:
从 Paper Source 或 Article Source 的 Parser Bundle 生成 Blog Output 的统一方法；取代历史名 paper2blog，不按来源类型分成不同方法。
_Avoid_: paper2blog, per-source-type blog method

**Reading Plan**:
对一份 Reading Source 的固定、有序、原文锚定的 Reading Chunks 定义。
_Avoid_: Curriculum, mastery plan, knowledge map

**Plan Glossary**:

属于一个 Reading Plan 的原文术语到中文译法表。
_Avoid_: Knowledge graph, global terminology authority

**Article Structure（文章骨架）**:
Reading Plan 中以原文章节和顺序为基础的层级结构，以简短标题和逻辑作用说明呈现全文，每个 Reading Chunk 归属于一个结构节点。它帮助读者定位当前内容与全文的关系，不是正文 Chunk，也不是另一份文章摘要。

**Structure Introduction（结构导读）**:
首次打开已准备的 Reading Plan 时呈现的文章骨架。读者明确进入正文后才开始第一段阅读；查看骨架不推进阅读位置，也不生成阅读进度记录。
_Avoid_: Reading Chunk, Reading Progress Entry

**Article Overview（文章结构与导读）**:
Reading Plan 的派生展示资产，由中文 Article Structure 和与其对应的简短文章导读组成。知识库独立预览与首次正式阅读共用同一份内容，按“标题、中文骨架、导读”的顺序显示。资产绑定 Source、Plan、原文版本与段落版本；准备和预览不选择或推进 Reading Cursor，不生成阅读记录。旧 Plan 按用户请求补齐，不改写已保存的段落、译文或进度。
_Avoid_: Reading Chunk, Reading Blog, independent progress cursor

**Reading Chunk**:
Reading Plan 中一个稳定、连续、可整体展示的原文单元。
_Avoid_: Lesson, checkpoint, mastery node

**Cursor State**:
Knowledge Base 中保存当前 Reading Source、可选当前 Topic，以及每份 Source 当前 Plan/Chunk 引用及是否已开始阅读的极小持久化对象。
_Avoid_: Session state, event log, per-Topic progress matrix

**Reading Cursor**:
Cursor State 中当前选择的 Reading Chunk 引用；null 表示当前 Plan 已经经过最后一个 Chunk。
_Avoid_: Learning progress, understanding state, mastery state

**Hot Cursor Receipt**:
同一连续宿主会话复用的最近一次 Source、Plan 和 Chunk 返回值；持久化权威仍是 Cursor State。
_Avoid_: Lock, revision, second state authority

**Continue Reading**:
读者明确要求向后阅读时打开所查看 Chunk 的下一段。在已读范围内仅追加回看事件；到达正式前沿后才推进 Reading Cursor 并生成一条 Reading Progress Entry。新会话从持久前沿继续，未开始阅读时首次继续打开第一段。
_Avoid_: Bare continue, confirmed, understood, mastered, passed

**Topic Reading**:
沿 Topic manifest 的 Source ID 顺序组织多份 Source，并复用每份 Source 自己的 Reading Plan、Cursor、Records 与 Notes；不创建 Topic 进度副本。现行网页主路径以单篇完成展示全文为准，不提供跨 Source 自动连续推进按钮。
_Avoid_: Topic-owned plan, duplicated progress, tag browsing

**Reading Record**:
按 Chunk 隔离的阅读进度与兼容记录，以及版本化的 **Translation Segment** 译文资产。对于已建立原文映射的外文来源，译文写入权威收拢到按 Parser Bundle 与 Reading Version 归属的版本化 Segment；新旧 Plan 以及与 Segment 相交的 Reading Chunk 均从该 Segment 投影显示，重切 Plan 时保留已通过的 Segment 修订，迟到候选不能覆盖独立修订。分离的旧 Chunk 译文缓存仅保留用于历史坏稿、旧 Plan 或无映射旧记录的兼容读取与恢复，不得作为新的译文写入权威；中文来源不保存重复翻译，主动 Reading Notes 独立属于 Source。
_Avoid_: Chat history, plan row, learner record, chunk-owned translation authority

**Reading Note**:
用户明确要求记录后保留的 Source 级精简笔记，脱离原始对话仍可理解，通常以例子和总结后的结论表达，也可包含理解链、澄清的概念或待解的问题；不依附某个 Topic 或 Reading Plan。可带 Source Anchor 或 Placement，显示在对应 Reading Chunk 旁，但不属于 Chunk 或 Plan；Placement 只决定显示位置，不表示原文支持。可由用户直接手写，或从讨论回答中确认保存。同一条小段笔记在逐段精读与对话阅读之间共享，中文与原文均可在对应小段查看。正文选文跨越多个 Reading Chunk 时，每个被选文覆盖的 Chunk 均可显示这条笔记。
可带 Sentence Locator（`sentence`），这样的笔记称为“句子备注”，记录“句子 + 备注”：`content` 是备注文字，原句在 `sentence.quote.exact`；只能由用户在正文直接创建，类型固定为“想法”。任何以纯文本显示笔记的地方均以“「原句」+ 备注”呈现。界面称“备注”（句子备注）、“小段笔记”（投影到段且无 `sentence`）或“整篇笔记”（无位置）。
_Avoid_: Transcript, discussion log, assessment result, cognitive evidence

**Sentence Locator（句子定位）**:
指向某 Parser Bundle 版本下某 Reading Chunk 的一个显示层（原文或译文）中的字符区间，并保存原句引文（exact/prefix/suffix），供 Plan 重建或译文变化后重新定位；Reading Highlight 与句子备注共用。它不要求是 content.md 原文子串，不作为来源证据。
_Avoid_: Source Anchor, evidence anchor, reading position

**Reading Highlight（重点）**:
属于 Source（按 Reading Version 隔离）的独立记录，只持有一个 Sentence Locator，没有文字内容；可创建、删除、撤销，不可编辑。它不进入笔记列表、不推进 Reading Cursor；清除讨论与笔记时与 Reading Note 一起清除，重新阅读（Reset Source Reading）时随旧 Reading Version 备份保留，新轮次从空白重点开始。界面称“重点”。
_Avoid_: Reading Note, author highlight, progress entry

**Placement（显示位置）**:
Reading Note 的可选显示位置，形状同 Source Anchor 但不含 quote；讨论绑定了段落引用而模型未提供证据锚点时由 Host 填写。它仅决定 Attached Notes 的显示位置，不声称原文支持笔记内容；投影使用 `anchor ?? placement`。
_Avoid_: Source Anchor, evidence, note ownership

**Attached Notes（吸附笔记）**:
将 Source 级 Reading Notes 展示在当前已加载 Reading Chunk 旁的形态，界面入口名为“笔记”。小段笔记按 `anchor ?? placement` 投影并排除句子备注；句子备注以卡片形式跟随句子显示，Reading Highlight 不进入吸附栏。空间充足时使用旁注，空间不足时使用分栏或堆叠布局；关闭吸附时句子备注回到句内灯泡，小段笔记折叠在段末。不改变笔记归属或 Reading Cursor；逐段精读中 FOCUS Discussion 保留在阅读流中，对话阅读视图中讨论位于独立右侧栏。
_Avoid_: Chunk-owned notes, attached discussion, second note store

**FOCUS Discussion**:
属于 FOCUS Workspace、固定绑定一份 Reading Source 的持续讨论，独立于所选 Backend；切换 Backend 不拆分或重建讨论。讨论历史与显式 Reading Notes、Reading Cursor 分开，保留至用户明确清除。
_Avoid_: Backend-specific chat, native Runtime Session, Reading Note, reading checkpoint

**Clear Source Discussion and Notes**:
用户确认后清除一份 Reading Source 的全部 FOCUS Discussions、派生讨论摘要、Reading Notes（含句子备注）和 Reading Highlights，并使关联运行上下文失效。它保留 Reading Plan、Reading Cursor、Blog Output 和 Reading Progress Entries，不等于删除来源。
_Avoid_: Delete Source, reset reading progress, clear one Backend chat

**Reading Version（阅读版本）**:
同一 Reading Source 在一轮阅读中的完整阅读状态，包含该轮的译文、精读计划与进度、笔记、重点和对话。读者在论文管理中选定版本后，可以从该轮进度继续阅读、编辑笔记并续接该轮对话。

**Reset Source Reading（重新阅读）**:
读者确认后先备份当前选中的阅读版本，再按该 Reading Source 的轮次顺序追加新一轮精读，重新生成 Reading Plan、划分 Reading Chunk，并为外文来源重新翻译正文，从新计划首段开始。整篇笔记按重读时的内容带入新一轮，随后各轮独立修改。旧精读进度、小段笔记、句子备注和重点保存在旧版本；新一轮开启新的 FOCUS Discussion，旧讨论存档。

**Fresh Reading Session（新会话）**:
从空白对话上下文开始的 FOCUS Discussion，历史讨论独立存档。读者通过「重新阅读」开启新会话。

**Reading Timeline**:
逐段精读视图中按出现次序保存阅读窗口、用户问题和回复的流式时间线（对话阅读视图中讨论独立展示在右栏）；每次阅读出现具有独立事件身份，并绑定 Source、Plan 和 Discussion。问题草稿保留起草时的引用，只有用户明确更改引用才跟随新段落。

**Reading Progress Entry**:
每个 Reading Chunk 推进或完成本篇时系统简短保存的阅读进度记录，记载读过的段落、实际讨论的话题及用户明确表达的理解；与主动 Reading Note 分开，不表示系统对能力的评价，也不决定阅读位置。
_Avoid_: Reading Note, Reading Cursor, mastery evidence, transcript

**Source Anchor**:
Reading Chunk 或 Reading Note 回到对应版本 Parser Bundle 原文的行范围及可选短引文；来源更新不改变旧锚点指向。
_Avoid_: Content hash, duplicated source text

**Topic Synthesis**:
用户显式请求后，从 Topic 内带 Source Anchor 的 Reading Notes 与选定原文范围生成的简洁 claims 集合；它保存在 Topic 下但只是可重新生成的派生产物（当前仅保留在 Core 底层能力中，网页端暂未暴露入口）。
_Avoid_: Source authority, automatic summary, copied Parser Bundle, knowledge graph

**Relevant Glossary**:
当前 Chunk 原文实际出现的 Plan Glossary 子集。
_Avoid_: Full glossary projection, global vocabulary

**Private Reading Data**:
留在本地 Knowledge Base 的 Cursor State、翻译、Reading Notes 和其他读者特定资产。
_Avoid_: Public fixture, reusable project asset, user profile

**Reading Status**:
阅读来源在精读中处于未开始、阅读中或已读完。进入精读正文后即处于阅读中，当前 Reading Plan 的全部 Chunk 已读完后才算完成。
_Avoid_: Understanding score, per-Topic progress copy

**精读覆盖率**:
当前精读中已读完的 Reading Chunk 占该 Reading Plan 全部 Chunk 的比例。进入第一段后，Reading Status 可以是阅读中，精读覆盖率仍为零。
_Avoid_: Reading Status, understanding score

**Reading Review**:
对已读 Reading Chunk 的回看，可围绕所查看内容提问或继续打开下一段；在已读范围内不改变 Reading Cursor、不重复补记，也不改变完成状态。打开已完成的来源时展示全部段落并隐藏继续按钮。
_Avoid_: Second cursor, unread preview, reread from start

**Reading Preparation**:
一份 Reading Source 进入对话阅读与逐段精读前共用的准备过程。完整原文、适用的中文译文、Reading Plan 与全部 Reading Chunk 均就绪后，读者可以进入任一阅读方式。
准备就绪不代表已开始或已读完，也不改变 Reading Cursor。
_Avoid_: Reading progress, second cursor, automatic explanation
