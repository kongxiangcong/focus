# Focus 性能与调用链调研

2026-12-08 · Windows · 代码基线 ae0d716，含 PR #39 的精读翻段优化。

## 投入顺序

| 顺序 | 建议优先做的改变 | 为什么 | 判断是否推广的指标 |
|---|---|---|---|
| 1 | 打开原文时，在一次请求内共享 Bundle 读取和准备状态 | 同一文档组装做了两次完整准备检查；受控对照从 756 降到 178 ms，静态输入返回值逐字段相等 | 默认对话页正文可见时间、每请求校验次数，及替换原件和译文时的正确性 |
| 2 | 将阅读快照与全库概览分开计算 | 仅把未做精读的短材料从 1 增到 32 篇，锁内快照从 25 增到 437 ms | 无关来源增加时，当前论文翻段的目录遍历、文件读取和锁内时间 |
| 3 | 缩短 Workbench 锁占用，合并首屏重复请求 | 状态查询空闲时为 0.04 ms，与文档读取重叠时要等约 758 ms；知识库打开时四个列表接口各发了两次 | 多标签排队时间、首屏请求数、切库时的旧实例拒绝 |
| 4 | 长回答按增量处理，保留可靠恢复 | 64 个碎片组成 4 KiB 正文，SQLite 写入的逻辑 JSON 累计 165,154 B | 每个输出字符的 CPU 和写入字节、首字延迟、重启恢复一致性 |
| 5 | 大 PDF 上传只读必要字节，复用同阶段摘要 | 1 MiB 输入仅在 Core 暂存阶段就产生 4 MiB 逻辑读取，HTTP 入口还会整文件读取一次来检查签名 | 大文件峰值内存、读字节、吞吐、重复上传和损坏检测 |

第 1 项可独立实施。第 2、3 项分别处理工作量和排队，应独立对照。第 4、5 项针对不同负载，各项收益不能相乘。现有证据不支持 100 倍全流程提升。[Host 快照](../host/service.py#L284) · [工作区锁](../host/workbench.py#L91) · [流式保存](../host/store.py#L96) · [暂存](../.agents/core/ingestion.py#L366)

## 实际调用关系

~~~text
浏览器 → 工作区绑定 → 配置刷新 / SSE 基线 / 资料库列表
  知识库 → sources + topics + inbox + batches → SourceLibrary.overview
  对话阅读 → document → Bundle / 原文块 / PDF 区域 / 阅读计划 / 译文 / 书签
           → opening；缺失时可另行启动导读
  精读继续 → requestId 与 Cursor 校验 → 就绪校验 → 提交位置和进度
           → Host 快照 → 当前段 + 历史 + 时间线 + 准备/库/任务状态 → 浏览器渲染
  讨论 → Backend 准入 / 历史和证据 / 必要时摘要 → 模型 → delta
       → Host 更新活动消息及 SQLite → SSE → 客户端合并并渲染
  上传确认 → 暂存和去重 → 解析 → 发布 Bundle → 按已选任务准备精读或生成博客
~~~

SSE 有完整基线与文本更新两条分支，正式统一阅读入口共享阅读会话。已准备段落的“继续”不需要重新生成翻译。[HTTP 分发](../host/server.py#L183) · [翻段](../host/service.py#L1712) · [SSE](../host/server.py#L229) · [统一阅读](../ui/packages/reader-ui/src/FocusReader.tsx#L1077)

## 测量结果

### 样本和口径

在临时目录复制已有阅读库的论文、计划和游标，共两个来源。当前论文 48,010 个字符、325 行，游标位于第 3 段。旧验收副本的 Host 会话库缺少有效的 state 表，因此各轮新建测试会话。长讨论另用受控碎片测试。未调用真实模型或 MinerU。

Host 方法在受限工作进程中测量；Chrome 与生产 Workbench 在获准访问本机回环的环境测量。各项倍率均在同一组条件内计算。Host 方法使用单调时钟，连续 5 次取中位数，另跑 cProfile。累计时间含子调用，不能相加。返回 JSON 字节按 UTF-8 重新序列化计。浏览器使用 Chrome、正式 dist、Workbench + Server 和新的浏览器上下文，关闭可选回答图示，后端为离线替身。独立浏览器上下文仍可能共享操作系统文件缓存。浏览器 JS/CSS 按 encodedBodySize 求和，与包含响应头的网络传输量口径不同。[W3C Resource Timing](https://www.w3.org/TR/resource-timing/)

| Host 路径 | 中位耗时 | 返回 JSON | 解读 |
|---|---:|---:|---|
| 资料库来源概览 | 179.29 ms | 1,504 B | 返回很小仍耗时，优先查目录和验证 |
| CoreBridge 阅读窗口 | 78.12 ms | 26,117 B | 当前段、历史与大纲，尚未组装整个工作台 |
| 来源导读状态 | 53.66 ms | 191 B | 状态探测本身有成本 |
| 单来源准备状态 | 291.66 ms | 32,649 B | 包含所选计划、候选计划与资产就绪核验 |
| 完整 Source Document | 862.33 ms | 146,703 B | 单来源打开的首要调查对象 |
| 来源读取第 1–3 行 | 19.34 ms | 682 B | 极短的证据读取也有固定成本 |
| 锁内 Host 快照 | 219.59 ms | 80,641 B | 首次 919.09 ms，后续可复用部分结果 |
| 命中一秒内 SSE 基线缓存 | 3.05 ms | 80,641 B | 仍有版本检查与复制，不含网络编码和传输 |

临时库启动 Host 的一次观察为 1,112 ms。快照内 timeline 占 23,425 B，history 占 13,705 B，preparations 占 9,111 B，current 与 navigationCurrent 各占 8,752 B。页面、历史和时间线需要不同的语义，但协议有机会只传一次段落实体。命中缓存的 3 ms 不能代表推进游标后刷新。[窗口字段](../host/service.py#L284) · [事件快照命中与失效](../host/service.py#L454)

### 原文打开的消融对照

同一个临时 Host、同一论文和游标，预读文档后，正向、反向、正向执行四种组合，各 3 次。实验仅临时替换内存中的调用，复用范围止于单次请求。四组返回对象均与基准逐字段相等。

| 一次 source_document 调用里的处理 | 三次耗时（ms） | 中位数 | 相对同组基线 |
|---|---|---:|---:|
| 当前代码 | 756 / 742 / 770 | 756 ms | 1.00× |
| 只启用已有的 Bundle 读取复用上下文 | 323 / 290 / 281 | 290 ms | 2.61× |
| 只复用同参数的准备状态 | 495 / 470 / 492 | 492 ms | 1.54× |
| 同时复用两者 | 178 / 200 / 161 | 178 ms | 4.25× |

一次独立文档 profile 中，note_plan 和 shared_translation 各进入一次 status，合计约 565 ms；整次请求执行 39 次 Parser Bundle 验证、29 次 Bundle 指纹计算、1,305 次 stat 和 619 次文件打开。SourceReading.document 在读前和读后核对版本。正式实现需保留独立的末端检查或使用可验证的只读版本，避免实验缓存掩盖请求中途的文件替换。静态输入等价尚未验证该并发场景。[文档组装](../host/service.py#L726) · [计划与译文](../.agents/core/reading_application.py#L267) · [版本复核](../.agents/core/source_reading.py#L23) · [已有复用机制](../.agents/core/source_provenance.py#L16)

### 浏览器首屏与请求数

计时从导航开始到自动化观察到指定元素可见。知识库观察首个进度条，精读观察第 3 段，对话阅读观察有布局且可见文本超过 500 字符的原文区域。以下各路由一次观察，再保留两秒记录后台请求。请求次数不能折算成顺次等待时间。

| 页面 | 可见标记 | 观察到的调用 |
|---|---:|---|
| 知识库 | 708 ms | sources、topics、inbox、batches 各 2 次；workspace 3 次；配置刷新与 SSE 各 1 次 |
| 精读 | 605 ms | 四个库端点各 1 次；workspace 3 次；配置刷新与 SSE 各 1 次 |
| 默认对话阅读 | 1,478 ms | 四个库端点各 1 次；workspace 4 次；配置刷新与 SSE 各 1 次；document 1 次、opening GET 2 次及 POST 1 次 |

三种页面实际加载的 JS 编码正文均为 1,208,502 B，CSS 为 191,210 B。五个可选中文字体在 dist 合计 53,054,674 B，浏览器按所选字体与字重加载；这个文件总量不能算作每页下载量。[页面刷新](../ui/apps/standalone/src/WorkspaceApp.tsx#L227) · [工作区轮询](../ui/apps/standalone/src/App.tsx#L24) · [静态文件](../host/server.py#L110)

### 规模、排队与写入放大

| 实验 | 结果 | 解释 |
|---|---|---|
| 依次导入 1 / 8 / 32 篇不同的短 Markdown，各档 3 次取中位 | 来源概览 14 / 125 / 449 ms；锁内快照 25 / 149 / 437 ms | 无长文历史时已出现明显的来源数成本；不能线性外推至上万篇 |
| 一次真实翻段的 profile | 快照累计 486 ms，投影 478 ms；读取 JSON 文档函数 378 次，stat 926 次；全库概览 119 ms | 当前版本已经去掉一次窗口组装；单次投影仍夹带无关来源的数据和准备状态 |
| 两个线程分别走生产 Workbench.operation 的真实文档调用与 app.status | 状态查询空闲 0.04 ms；文档持有操作锁时为 706 / 765 / 758 ms | 便宜的请求也会排队。实验测工作台锁，不含网络慢读 |
| 临时 SQLite 添加 0 / 100 / 1,000 条约 1 KiB 的已结束执行记录；各 5 次 | expire_logs 中位数 0.02 / 1.10 / 12.14 ms | 小库优先级低；每次公开快照均运行维护，成本随历史增长 |
| 单条消息，64 个 64 B ASCII 碎片，无引用、SSE 客户端和 completed 事件 | 最终正文 4,096 B；各次累计正文长度合计 133,120 B；SQLite 写入的 value 逻辑长度合计 165,154 B | 40.3 倍指逻辑 JSON 长度；物理磁盘写入、WAL 页数、实际 SSE 流量仍待测 |
| 1 MiB 带 PDF 签名的测试输入，暂存至待确认，不进入解析 | Core 整读源文件 1 MiB、两次指纹 2 MiB、复制读取 1 MiB；HTTP 签名检查在此之外 | 可先合并同阶段的读取；尚未测真实 PDF 的解析吞吐 |

此前 Chrome 翻段实验为 477 → 391 ms，每版各 3 次，中位数提速 1.22 倍。该测试用 Server 直接连接 HostService；本报告的 Workbench 首屏、Host 方法与受控写入回答的是不同问题。[PR #39](https://github.com/kongxiangcong/focus/pull/39) · [日志清理](../host/store.py#L143) · [消息更新](../host/service.py#L3083)

### 浏览器对照验证

在每轮新的临时工作区副本、Workbench 和 Chrome 上下文中，交替运行当前代码与“仅在文档请求内复用两项结果”的内存实验，执行顺序为原版、实验、实验、原版、原版、实验。默认对话阅读均加载同一篇论文。指标为从导航开始到可见原文区域包含超过 500 字符，与上面的默认页首屏观察相同。

| 默认对话阅读 | 三次耗时 | 中位数 |
|---|---|---:|
| 当前实现 | 1,644 / 1,491 / 1,493 ms | 1,493 ms |
| 单请求复用实验 | 1,015 / 1,083 / 1,085 ms | 1,083 ms |

正文出现早了 **410 ms（27.5%，1.38×）**。文档加载次数均为一次，JS/CSS 字节和测得的 DOM 数量相同。三个样本足以支持实施验证，不能给出稳定尾延迟。Host 方法的 4.25× 与页面的 1.38× 分别是局部与端到端结果。

## 模型到底被调用几次

阅读准备的常规路径是按原文范围提取上下文、全文规划、需要时分批翻译，再做覆盖和质量检查，必要时定位、修复、复检及生成导读。在全新准备、无重试、无复用、无修复、文档翻译完整覆盖计划的条件下，常规模型轮数为 **R + 1 + T + Q**，另加实际缺失的导读候选轮。R 是非空上下文范围数，T 是待译批数，Q 是质量检查批数。中文来源可跳过文档翻译，已有计划或旧 Backend 能力会走其他分支。每个候选任务通常还承担打开会话、握手、提交、等待和关闭的固定成本。[准备流程](../.agents/core/reading_application.py#L1915) · [质量检查分批](../host/reading_runtime.py#L151) · [候选任务](../host/candidates.py#L143)

受控计数使用已有计划、三段的夹具和 ReadingRuntimeDouble；该替身不实现整篇译文和导读。一次 prepare_reading 到 ready 共 5 次候选调用，分别为 context 1、逐段 translate 3、check 1。用相同 requestId 重放，累计仍为 5。正式模型的网络延迟、token、费用、超时重试率与每份成功产出的总成本均**未取得**。候选调用计数与供应商请求计数需按实际 Backend 对齐。[夹具](../tests/test_stage4_reading.py#L122) · [讨论阶段记录](../host/service.py#L2577)

## 优化清单

下列 48 项按代码区域编号，排序依据见开头五项。除测量章节明确列出的证据，其余条目均为源码审查：可以指出工作发生在哪里及如何随规模变化，尚不能赋予各项独立提速倍数。多个条目可能覆盖同一段时间。

### Host 快照与会话

| 编号 | 当前调用与成本 | 改进方向和验证条件 |
|---|---|---|
| H01 | 精读推进后同时投影资料库、博客、工作项和其他来源的准备状态，计时见规模实验。[快照](../host/service.py#L403) | 先按变更域更新读模型；游标事务仅刷新受影响来源。保留上传、后台失败、取消和其他标签的及时可见性。以无关来源数对翻段成本的斜率验收。 |
| H02 | 同段可出现在 current、navigationCurrent、history 或 timeline。末尾 JSON 往返复制，事件基线及发送阶段还有复制/编码。[快照](../host/service.py#L335) · [发送](../host/server.py#L40) | 比较结构共享或实体表加引用；保留同段多次显示的独立 eventId、旧版引用和客户端不可变性。分别计序列化 CPU、响应字节、首绘。 |
| H03 | 页面缓存命中前读整份 state、解析并逐来源枚举译文时间戳；未命中时完成后重读再验。并发消费者还可能同时构造同一代基线。[事件快照](../host/service.py#L454) | 对同实例、同修订合并在途投影，失败或发生结构变化时唤醒等待者重取；在支持外部修改检测的前提下减少全库探测。测 1/3 个 SSE 客户端、重连与持续输出。 |
| H04 | 普通 snapshot 会先做恢复、日志清理、删除对账；expire_logs 扫描并解码历史 run 后才判断到期。[维护入口](../host/service.py#L243) · [清理](../host/store.py#L143) | 将诊断过期检查按到期时间调度；保留业务恢复屏障，区分在查询前必须完成与可后台完成的维护。以旧记录清理时效和 1,000 次历史执行后的刷新延迟验收。 |
| H05 | continue_cached 两次读取同一 requestId 回执，还另读选择状态；回顾路径也可能额外取整窗。[导航](../host/service.py#L1712) · [回执读取](../host/service.py#L1871) | 在锁内共享同一状态读取并传递已知修订；回顾和继续分别验证。回放、重复点击、旧游标、最后一段、取消和切库必须产生与现有操作相同的结果。 |

### Core 与持久化数据

| 编号 | 当前调用与成本 | 改进方向和验证条件 |
|---|---|---|
| C01 | 全库概览与安全扫描。每次 `SourceLibrary.overview` 都对每个来源调用 `_safe_root`，后者对整个来源树逐项检查符号链接，包含旧计划、备份和图片。随后逐源验证 parser bundle、遍历所有计划的 records 统计旧式笔记数、再扫描所选计划计算准备状态。来源越多，每个来源的历史越深，单次翻段夹带的无关 I/O 越多。[.agents/core/source_library.py:424,440](../.agents/core/source_library.py#L424)、[.agents/core/reading_workspace.py:1271](../.agents/core/reading_workspace.py#L1271)、[host/service.py:404](../host/service.py#L404)附近。 | 拆出列表必需的轻量字段，按来源请求或重算详情，事件按来源刷新派生概览。单次读取可共享已验证的元数据，删除和目录操作仍在操作点执行完整安全校验。以 1/10/100 来源和新旧多计划对照目录遍历数、JSON 打开数、列表字段逐项相等；测篡改符号链接、孤立记录和删除中的来源。 |
| C02 | 一次准备状态有多次全计划核算。`status` 计算 selected_ready、progress、ready；对应的 `_plan_ready`、`_plan_status`、`_check_valid` 可重复进 `_plan_status`、`_content_revision`、`_checked_document`。已激活且准备就绪的同一计划与“旧计划 + 新候选”两种场景的重叠不同。[.agents/core/reading_application.py:233,664,795,811,838,873](../.agents/core/reading_application.py#L233)。 | 先在同次只读调用内按来源/阅读轮次/计划/证书参数共享已验证输入与扫描产物，随后才考虑跨请求重用。逐计数 records、chunks、glossary 和 translation 的打开与解析，同一份输入结果应一致。覆盖旧证书、修订译段、候选计划、更换 Bundle 与重置冲突。 |
| C03 | 进入原文时相同 `status` 在 `note_plan` 和 `shared_translation` 可各执行一次；Core `SourceReading.document` 已取两次版本做变更检测，Host 再解析一次 Bundle 并读语言与书签。[host/service.py:726](../host/service.py#L726)附近、[.agents/core/reading_application.py:268,285](../.agents/core/reading_application.py#L268)附近、[.agents/core/source_reading.py:24](../.agents/core/source_reading.py#L24)。 | 传递同次不可变的 source、plan/status 和文档身份，仅合并同一读视图的重复工作。若将快照构造移出锁，发布前仍须核对源版本。记录首开 PDF/Markdown 的阶段时间、不同阅读轮次、准备中转 ready 与原文件替换。 |
| C04 | `reading_window` 从第 1 段逐个重建至游标，完成时重建整篇；每段读取 record 和 glossary，每个术语在循环中对正文再次 casefold，并调用全体 block 线性相交查询。当前已在窗口内重用一个 SourceBlocks 和一份翻译资产。[.agents/core/reading_workspace.py:537,598,1065](../.agents/core/reading_workspace.py#L537)、[.agents/core/source_blocks.py:25](../.agents/core/source_blocks.py#L25)。 | 低风险先把词表/规范化词项移到请求或计划层，每段正文仅 casefold 一次；块范围使用有序区间索引。进一步分页/复用历史段需保留时间线事件、review、重开已完成来源和旧计划定位。测第 1/中间/末段、同版已读段与最新段的返回体和打开数。 |
| C05 | Bundle 身份计算读取 content.md 和按序的所有图片完整字节，单请求已有 ContextVar memo。无参和显式 markdown bytes 是不同 key，一次调用链可能两次计算。通用 file_digest 已有按 stat 身份的 LRU，但它算的是单文件摘要，不能直接拼出既有 Bundle SHA。[.agents/core/source_provenance.py:16,29,49,62](../.agents/core/source_provenance.py#L16)、[.agents/core/source_ir_document.py:19](../.agents/core/source_ir_document.py#L19)、[.agents/core/reading_workspace.py:386](../.agents/core/reading_workspace.py#L386)。 | 优先传递已计算且语义一致的身份，在版本发布/受控变更点发放可验证证书；CRLF 文本规范化与原始字节可能不同，不能盲目合并两种 key。测图集字节和读取次数，更换同名图片、重命名、删除、旧 Bundle、带 CRLF 与冷/热读，保留字节级版本与篡改拒绝。 |
| C06 | `SourceBlocks` 每次构造读取并验证 source-ir.json、重建完整 Markdown 比较、扫描块锚点，再创建块/章节投影。IR PDF 重建每个 region 与 layout 指纹。已有 legacy PDF 页/归档 layout 缓存各 16 项、文件摘要缓存 256 项。[.agents/core/source_blocks.py:10](../.agents/core/source_blocks.py#L10)、[.agents/core/source_ir_document.py:19,53,66](../.agents/core/source_ir_document.py#L19)、[.agents/core/pdf_layout.py:334,381,408,432,447](../.agents/core/pdf_layout.py#L334)。 | 请求内共享只读 SourceBlocks；跨请求时按工作区实例、原文/IR/PDF/几何输入身份约束和按字节限额，测试同一 markdown、不同版几何以及失配 IR 的无坐标退化。若主要延迟在首次解析，缓存只能改善复访。 |
| C07 | 整篇译文 `SourceTranslation.load` 做 JSON 解析、覆盖与身份检查并逐译段验证 markup；在准备状态、原文打开和归档历史的组合中可重复。`_covering_blocks` 与 `overlapping_segments` 已有二分实现。[.agents/core/source_translation.py:137,157,165,263](../.agents/core/source_translation.py#L137)、[.agents/core/reading_application.py:838](../.agents/core/reading_application.py#L838)。 | 复用同一版本已验证的不可变资产与验证结果，并绑定校验模式；仍在写入、恢复与资源变更时全检。对比 markup 验证调用数、一次修改后失效和修复中间态，评估热内存容量。 |
| C08 | `_translation_chunks` 对每个计划段筛完整 PDF blocks 得 blockIds，最坏为段数 × PDF 区域数；`SourceBlocks.headers` 每个搜索命中扫描所有 blocks，其 `selected_blocks` 对每次 ID 查询全扫描。[.agents/core/reading_application.py:305](../.agents/core/reading_application.py#L305)、[.agents/core/source_blocks.py:25,34,58](../.agents/core/source_blocks.py#L25)、[.agents/core/reading_workspace.py:1417,1467](../.agents/core/reading_workspace.py#L1417)。 | 为有序 span 构建区间索引、ID → 多片段索引；跨页同一块、相交段、重复 ID、分离引用的原顺序均需逐字段对照。测 100/1,000/10,000 块的访问次数、建索引成本。 |
| C09 | `search_source` 和 `search_topic` 对每个词重新 casefold 当前行，后者按专题顺序打开每篇全文并求 heading path。对命中少或无命中的查询扫描更深；已有 limit 命中后早停。[.agents/core/reading_workspace.py:1417,1610](../.agents/core/reading_workspace.py#L1417)。 | 每行归一化一次；根据真实查询频率决定是否为每个版本缓存 folded 行/heading。保留子串、Unicode、顺序、原始行号与早停，分别测首命中、末命中和无命中，避免用 FTS 分词改变既有匹配。 |
| C10 | 引用核验：`SourceReading.cite` 调 `document`、再次解析 SourceBlocks、收集所有重叠匹配位置判断唯一；再扫描全部 PDF region 确认几何。[.agents/core/source_reading.py:120](../.agents/core/source_reading.py#L120)附近、[.agents/core/source_blocks.py:25,55](../.agents/core/source_blocks.py#L25)。 | 文档/块索引与引用定位共用；找到两个满足 prefix/suffix 的位置即可判歧义。对重复引文、跨段 quote、表格、旧版本 PDF 坐标、非连续 block_ids 做差分验证，测高频短引文与较长唯一引文。 |
| C11 | 标注 SQLite。`_connect → _open` 每次都打开连接并执行 WAL、建表及多次 PRAGMA table_info；快照中多次读 generation、notes、highlights。冲突检测检索并解析 bundle 下大量活跃标注，再在 Python 过滤 plan/chunk/layer/range。[.agents/core/source_notes.py:80,86,128,133,229](../.agents/core/source_notes.py#L80)、[.agents/core/source_highlights.py:28](../.agents/core/source_highlights.py#L28)、[host/service.py:329,399](../host/service.py#L329)附近。 | 单次快照合并读取同一版本内的列表和 generation；迁移按 DB/schema 身份管理，保持可关闭和备份；冲突筛选先收窄到同段同层，按 EXPLAIN 决定索引。验证并发相交、完全同范围跨实体、撤销、旧 schema 与清除后代数。 |
| C12 | 全局 state.json 随 reading_requests、reading_progress 以及其他回执增长。翻段/补记等更新写整份缩进 JSON，经临时文件原子替换；ReadingProgress.list 遍历所有来源的 progress 再筛选。[.agents/core/reading_application.py:688](../.agents/core/reading_application.py#L688)、[.agents/core/reading_progress.py:17,46,68](../.agents/core/reading_progress.py#L17)附近、[.agents/core/workspace_documents.py:11](../.agents/core/workspace_documents.py#L11)。 | 先把一次请求内的状态读次数与重写字节计出来，测 100/1,000/10,000 条已提交回执及重放；若格式成为瓶颈，考虑单事务 cursor+progress+去重回执的迁移方案。保留一个已读事实、重用 ID 拒错和掉电恢复，不能通过任意删除旧回执降低耗时。 |
| C13 | SourceLibrary 构造时会读 state 并处理未完成删除；Core 各处短命构造实例会重复触发恢复探测。topicIds 对每个来源扫描专题的来源数组。Markdown 去重导入按同类型来源顺序打开候选（`filecmp` 可先按大小快速排除）。[.agents/core/source_library.py:86,92,111,173,440](../.agents/core/source_library.py#L86)、[.agents/core/ingestion.py:679](../.agents/core/ingestion.py#L679)。 | 复用请求内 SourceLibrary 或已扫描的输入，保留公开入口恢复未完成删除的责任；概览用单次倒置 topic membership；Markdown 批量导入按大小/指纹找候选再确认原件。验证 staging 隐身、待清理状态、专题顺序和不同文件名的相同内容。 |
| C14 | 无现有 .focus.lock 文件时，WorkspaceLease 在创建锁前及取得锁后分别跑 validate_workspace_data，每遍递归遍历全库、解析业务文档，复制 SQLite 主库及 WAL 到私有目录并 quick_check。已有锁文件时路径不同。[.agents/core/workspace_lifecycle.py:100,117,214,238](../.agents/core/workspace_lifecycle.py#L100)。 | 分别测首次打开副本与日常重开的遍历次数、DB/WAL 复制字节。先合并单遍内冗余目录遍历，研究在双阶段间只重验变化对象的机制；必须保留坏库只读拒绝及获取锁过程中的并发变化检查。 |
| C15 | 重新阅读/恢复历史版本在 Core 锁内复制整个 Bundle/计划、备份标注、核对文件摘要和还原快照。磁盘耗时随图像、原件及归档总量增长。[.agents/core/reading_versions.py:188,221,273,314](../.agents/core/reading_versions.py#L188)。 | 对大论文测锁等待、复制/哈希字节，并将读取/复制与短事务提交分阶段，提交前重检版本；去重只针对经证明不可变的资产，保留完整可携备份。覆盖恢复过程中终止、旧版校验失败及并发重读。 |

### 浏览器、工作台与 HTTP

| 编号 | 当前调用与成本 | 改进方向和验证条件 |
|---|---|---|
| W01 | 正常 Workbench 中普通业务 HTTP 从进入 `_business_api` 直到发送响应都在同一把工作台锁里，SSE 单独处理。[host/server.py:210–218](../host/server.py#L210)、[host/workbench.py:91–102](../host/workbench.py#L91)。列表在浏览器并行发四个请求，服务端仍竞争这把锁。下载大 PDF 或客户端慢读时，发送时间也落入临界区。 | 用真实 Workbench 测大文件慢读同时翻段的排队时间，区分锁等待、计算与写 socket。先将私有响应数据的 socket 写出移到锁外，再评估只读业务锁；工作区切换需有实例校验与租约，存储写入继续单写。相同输入对比直接测试 Host 与生产 Workbench；两者不能互作等价基准。 |
| W02 | 已绑定工作区的标签每秒轮询 `/reader/workspace`，无显式隐藏页降频或在途互斥；快速响应且未受浏览器节流时约 60 次/分钟/标签。服务端取同一工作台锁。SSE 已有实例变化事件，动作另有实例校验。[ui/apps/standalone/src/App.tsx:28–35](../ui/apps/standalone/src/App.tsx#L28)、[host/workbench.py:79–96](../host/workbench.py#L79)、[host/server.py:246–249](../host/server.py#L246)。 | 用 SSE 或连接失效作为唤醒信号，失联、标签重新可见时再做短探测与退避兜底。保留切库时草稿隔离、过期实例拒绝，验证旧 Host 关闭后仅收到 EOF 的路径。分别计量三标签空闲连接和请求。 |
| W03 | 挂载时 `refreshBackendConfiguration`、SSE 初始基线和四路库刷新可重叠。配置刷新会发布新世代并组装完整窗口；前端接到 SSE 后会忽略迟到的配置响应，但服务端已执行快照组装。[WorkspaceApp.tsx:227–305](../ui/apps/standalone/src/WorkspaceApp.tsx#L227)、[host/service.py:2410](../host/service.py#L2410)、[host/server.py:519](../host/server.py#L519)。 | 以首个有效 SSE 基线为首选，引入限时 GET 兜底；核实配置文件外部修改的刷新语义后再移除或合并刷新命令。按“首次可操作”的关键路径测试健康、断流和重新配置三种场景。 |
| W04 | 有处理中的上传或批次时，1.2 秒触发一次含来源、专题、Inbox、批次的刷新。活动任务或断线还每次完成后等 1.5 秒再取整个窗口；运行中的博客额外每 1.5 秒逐来源取状态；导读运行中也有专属 1.5 秒检查。库刷新已有在途合并；应度量触发条件重叠。[WorkspaceApp.tsx:227–274,304–351](../ui/apps/standalone/src/WorkspaceApp.tsx#L227)、[ConversationReader.tsx:403–425](../ui/packages/reader-ui/src/ConversationReader.tsx#L403)。 | 用业务状态版本订阅变更域；在 SSE 健康时跳过冗余轮询，对缺乏推送的外部进度保留低频 watchdog。分别计一项任务和多项任务每分钟各端点次数、响应字节、状态可见延迟和断线恢复。 |
| W05 | 对话和精读证据分别取完整 Source Document。精读仅在可见且有证据时请求；对话在选中计划和准备状态等改变时重新取。适配器每次直接读 document，无在途合并。[FocusReader.tsx:329–344](../ui/packages/reader-ui/src/FocusReader.tsx#L329)、[ConversationReader.tsx:427–439](../ui/packages/reader-ui/src/ConversationReader.tsx#L427)、[http-reader-host.ts:393–395](../ui/apps/standalone/src/adapters/http-reader-host.ts#L393)。 | 共用按实例/来源/Bundle/阅读版本/翻译就绪度隔离的请求，拆分不变正文/块索引与可变译文、书签。切换模式后验证文档请求数、迟到应答、重新翻译与版本回切。 |
| W06 | 经过某模式后仍将其隐藏挂载，离开阅读页也保留阅读子树，以保存状态。隐藏 DOM 本身不会阻止所有选择器和 React 更新。正式挂载下有共享 readingSession，各子组件受 managed guard 保护，不能把兼容模式的 subscribe 算作额外生产 SSE。[WorkspaceApp.tsx:915,960–965](../ui/apps/standalone/src/WorkspaceApp.tsx#L915)、[FocusReader.tsx:252,1130,1231–1245](../ui/packages/reader-ui/src/FocusReader.tsx#L252)、[ConversationReader.tsx:95](../ui/packages/reader-ui/src/ConversationReader.tsx#L95)。 | 用 React Profiler 记录聊天输出时未显示面板的 commits；暂停隐藏面的昂贵派生与导读/文档加载，保留草稿、选择、滚动和历史位置。以预热切换延迟与 CPU 同时验收。 |
| W07 | Host SSE 文本最多每约 16ms 合并为一次绝对文本替换；适配器逐帧 parse 并通知整个窗口。mergeText 会遍历会话和查时间线，阅读面会重算分组、证据，渲染循环再次处理消息。[host/server.py:241–266](../host/server.py#L241)、[text-stream.ts:4–23](../ui/apps/standalone/src/adapters/text-stream.ts#L4)、[http-reader-host.ts:751](../ui/apps/standalone/src/adapters/http-reader-host.ts#L751)、[ConversationReader.tsx:521–535,1122–1144](../ui/packages/reader-ui/src/ConversationReader.tsx#L521)。 | 区分网络帧、React 提交与实际 paint；同一会话按消息 ID 和内容修订缓存历史派生，只提交帧内最新绝对文本。保持严格 baseRevision 顺序、最后文本、断线重建、批准事件；不能直接丢弃需要相邻基线的传输帧。 |
| W08 | 对话正文在每次 scroll 更新 PDF 页号、当前章节、手动书签；PDF 分支重复调用 blockAtReadingLine，内部每次 querySelectorAll 全部正文块后才二分几何。页号映射过滤 PDF blocks；书签每次同步读写 localStorage，远端只合并在途请求。[ConversationReader.tsx:51,453–476,628–640,1071–1077](../ui/packages/reader-ui/src/ConversationReader.tsx#L51)、[source-position.ts:16–29](../ui/packages/reader-ui/src/source-position.ts#L16)、[http-reader-host.ts:396–413](../ui/apps/standalone/src/adapters/http-reader-host.ts#L396)。 | 每动画帧采样一次并共享选中块，缓存按版本更新的节点列表和行到页索引；本地/远端书签按停滚与离开时合并。核验跨页、键盘、切中英、隐藏/恢复、证据跳转不改手动书签，记录掉帧与 POST 数。 |
| W09 | 同一正文有多条原文标注时，permanentMarks 逐项调用 projectSourceAnnotation；原始树已有缓存，但每条又执行 renderedSource 重建文字索引。证据投影与 Markdown 插件还分别调用 resolve，插件树会被修改。[ConversationReader.tsx:548–561](../ui/packages/reader-ui/src/ConversationReader.tsx#L548)、[source-evidence.ts:117–187](../ui/packages/reader-ui/src/source-evidence.ts#L117)。 | 优先按文档构建共享只读文本映射并批量定位，以 0、100、1000 个标注分层记录耗时与堆。仅共享不可变索引，保留重复引文歧义、CRLF、公式及块回退语义。 |
| W10 | 精读/对话全文与历史消息直接渲染；历史增长时 DOM 数量、完整基线和几何查询一起增加。原文 Markdown、对话消息已有部分 memo。[FocusReader.tsx:905](../ui/packages/reader-ui/src/FocusReader.tsx#L905)、[ConversationReader.tsx:1087–1092,1122](../ui/packages/reader-ui/src/ConversationReader.tsx#L1087)、[MarkdownContent.tsx](../ui/packages/reader-ui/src/MarkdownContent.tsx)。 | 先量 10/100/1000 段的 DOM、堆和焦点跳转，再对历史消息与非活动节尝试分段延迟渲染。验证原生查找、复制选区、屏幕阅读器、证据定位与焦点归还；避免仅凭风险大范围虚拟化。 |
| W11 | 知识库 UI 每次上层重新渲染都过滤来源、拼接标题、统计；选专题后 sort 比较器内线性 indexOf；专题完成数通过 sources.filter 与 ids.includes 计算，同一行 title 和内容各调用一次。状态筛选按钮按各状态逐次扫描，在选题呈现行又 indexOf。[WorkspaceApp.tsx:537–548](../ui/apps/standalone/src/WorkspaceApp.tsx#L537)（搜索 completedCount）、[library/LibraryPage.tsx:169–171](../ui/apps/standalone/src/library/LibraryPage.tsx#L169)。 | 用源 ID 到顺序/状态的 Map 与按域 memo 一次归集，查询词只归一化一次，隐藏路由跳过。以 100/1000/10000 条来源比较输入延迟，确保拖排次序、未分组计数及可见故障不变。 |
| W12 | 当前 dist HTML 直接引用主 JS 1,207,656 B、CSS 191,210 B。主机按指纹缓存但不协商压缩。Mermaid 和 VisualBlocks 已动态导入；不能把整个 assets 目录当首屏下载。[ui/apps/standalone/dist/index.html](../ui/apps/standalone/dist/index.html)、[host/server.py:110–126](../host/server.py#L110)、[MermaidDiagram.tsx:37](../ui/packages/reader-ui/src/MermaidDiagram.tsx#L37)、[AnswerVisual.tsx:3](../ui/packages/answer-visual/src/AnswerVisual.tsx#L3)。 | 用新浏览器上下文记录冷加载不同路由的实际传输、JS 解析 CPU、首帧。按实际首包模块图决定按阅读/设置路由拆包和预压缩文本。保留离线使用与 CSP，分别测本机和局域网。 |
| W13 | 五个可选中文字体文件合计 53,054,674 B，单文件 7,518,568–13,542,336 B。[reading-fonts.css:1–28](../ui/apps/standalone/src/reading-fonts.css#L1) 用稳定的 /fonts 路径；Host 只给匹配 /assets/ 指纹的路径长期缓存，其余发 no-store。浏览器按所用字族字重拉取，有 font-display:swap 与特定 local 回退。[host/server.py:119–124](../host/server.py#L119)。 | 版本化字体 URL 后开启 immutable，按语言/字重尝试 unicode-range；分别测首次与重新打开、实际选用字体、汉字覆盖和布局跳移。53 MB 是五个产物总量，不能当每次打开流量。 |
| W14 | 大 PDF 原版下载路径整文件 read_bytes，有 pdfHash 时再对数据 SHA-256，当前路径无 HTTP Range。上传成本另见 M01。见 [host/server.py:465](../host/server.py#L465)。 | 先测首字节、峰值 RSS 和慢读对其他操作的影响，再做分块发送与范围响应；保留完整文件身份验证、私有访问和 HTML sandbox。 |
| W15 | 精读 figure 合并中同一 Chunk 的 chunkFigures 分别用于 mergeFigures 和 localized，两次扫描；Mermaid 图每个实例侦听主题并进入全局串行运行队列。[FocusReader.tsx:363–371](../ui/packages/reader-ui/src/FocusReader.tsx#L363)、[MermaidDiagram.tsx:7,34–55](../ui/packages/reader-ui/src/MermaidDiagram.tsx#L7)。 | 复用一次图提取结果，在多图文章测；可进一步按图源码与主题缓存已清理的渲染结果，仅在可见时排队。保留主题一致性、严格 Mermaid 模式、失败显示源码。 |

### 模型调用、准备与后台任务

| 编号 | 当前调用与成本 | 改进方向和验证条件 |
|---|---|---|
| M01 | **大文件导入**。新 PDF 的 HTTP 收件写入后和 Core 检查签名时各有一次整文件 read_bytes()[:4]。Core 还为 identity、fingerprint 分别 SHA-256 一次，最后复制文件。1 MiB 测试输入（只有 PDF 签名，未解析）执行真实 stage_file 进入 awaiting_confirmation，用计数代理包裹 read_bytes、file_fingerprint、copy2，三者对源的逻辑读取分别 1、2、1 MiB。HTTP 额外一次来自代码审计。文件上限 200 MiB，整文件读取产生同量级瞬时分配。（[host/server.py:348–362](../host/server.py#L348)、[.agents/core/ingestion.py:76,366](../.agents/core/ingestion.py#L76)）|流式取文件头并计算摘要，消除相同资产在同一阶段的重复哈希；校验实际落盘字节防止读取与拷贝间变更。以 1/50/190 MiB 文件测 RSS、应用层读字节、吞吐、重复上传和损坏文件结果。保留发布与恢复边界独立校验。|
| M02 | **流式长回答**。每 delta 在 Host 锁内两次定位消息，拼接全文，遍历整条回答查证据标记、重算 SHA-256，保存完整活动消息和 run。首次结构变化才写完整 session。固定长度碎片的累计全文扫描/编码量随碎片数平方增长。服务端约按 16 ms 合并 SSE 帧，协议仍发绝对消息文本。（[host/service.py:3083,3129,498](../host/service.py#L3083)、[host/store.py:79,99](../host/store.py#L79)、[host/server.py:241](../host/server.py#L241)）|先增量维护消息索引、可复制的 hash 状态和证据解析游标（保留跨碎片标记尾部），再评估已确认序号的 SQLite 增量日志和 SSE 补丁，保留断线完整基线、权威 completed 替换、逐片耐久性。固定回答长度，改变切片数、多客户端数，记锁内时间、数据库写字节、帧体积及恢复一致性。|
| M03 | **候选会话启动**。每次 context/plan/translate/check 经 CandidateTurns 新建临时目录、创建 backend、open_session(None)、启动 turn、finally close。Codex 启 RPC 并检查账号，ACP 的 initialize、session/new、模型选择独立发生。已成功后端探测有内存回执，不能把每个任务都记作一次探测。（[host/candidates.py:143](../host/candidates.py#L143)、[host/backends/codex.py:113](../host/backends/codex.py#L113)、[host/backends/acp.py:98](../host/backends/acp.py#L98)、[host/backend_verification.py:42](../host/backend_verification.py#L42)）|先按 Backend 分解冷启动、握手、首 token、生成和清理时间；若握手占比高，探索仅复用受控传输或在同任务内合批，保持每次候选无历史、工具绑定一致、超时与取消互不串扰。严禁跨用户讨论复用有历史会话。|
| M04 | **冷探测重复**。verify 在执行前查已通过集合、在成功后写回；中间探测在锁外，同一配置的两个首次请求可能各自跑一遍原文读回。（[host/backend_verification.py:42–78](../host/backend_verification.py#L42)、[host/service.py:2422](../host/service.py#L2422)）|同一探测身份合并在途请求。冷启动同时提交两个受控任务，统计探测调用数；覆盖取消单个等待者、手动强制重测、凭据/配置变更和故障重试。|
| M05 | **上下文断点与规划**。每 500 行一次上下文调用，不看字节量；整轮范围结束后才 commit_context。规划接收全篇带行号原文，校验失败还会附上整个失败草稿，最多 3 次。长行与晚期失败会放大重读。（[.agents/core/reading_application.py:1927,2257](../.agents/core/reading_application.py#L1927)、[host/reading_runtime.py:51](../host/reading_runtime.py#L51)）|按原文/上下文方法/模型标识存渐进覆盖游标和中间上下文，恢复后只补缺口；对单个长行、长表格按结构和输入预算分段。规划重试先测试只发送错误定位与必要字段，逐段与参考文献覆盖、树结构和导读质量不下降。|
| M06 | **翻译与检查合批**。翻译批上限 24 段、按源偏移合计约 10,000 字符（超长单段可超过）；每批携整个 context+glossary。质量检查按 chunk JSON 累计 96,000 UTF-8 字节切分（超长单块也可超过），不计固定 instruction/context/glossary，且逐批串行。（[.agents/core/reading_application.py:1965,2054](../.agents/core/reading_application.py#L1965)、[host/reading_runtime.py:119,151](../host/reading_runtime.py#L119)）|按最终序列化请求估算输入与输出余量，模型支持时收集真实 usage。仅并行无相互依赖的候选批，保持覆盖/顺序与跨批边界一致性检查；以长短段混排、双语和跨批术语验证质量与取消、多候选晚到。|
| M07 | **批次失败重复**。文档批成功兄弟片段目前在同一次任务内已复用；只有整批完成才有磁盘 checkpoint。质量检查多批的结果累积在内存，若后批遇可重试传输错，外层 _call 重调 runtime.check，成功的早批可能再次出网。（[.agents/core/reading_application.py:1915,1980,2054,2330](../.agents/core/reading_application.py#L1915)、[host/reading_runtime.py:151](../host/reading_runtime.py#L151)）|先在批内处理传输错误或为各质量批保存输入摘要+报告，覆盖重试、取消、模型/方法变更与重启；对于翻译，仅在错误或大批时保存已验证兄弟片段，实测节约工作量与额外落盘成本。|
| M08 | **恢复和进度写入**。每个翻译批生成前/完成后都更新持久状态并 notify；Host 回调持锁调用 changed，进而保存会话并使窗口失效。解析状态轮询也会触发 checkpoint；本机 MinerU 默认 2 秒轮询，即使进度内容重复亦可走 read item / update / write（云路径依回调支持情况）。（[.agents/core/reading_application.py:1979,2054](../.agents/core/reading_application.py#L1979)、[host/service.py:694,215](../host/service.py#L694)、[.agents/core/local_mineru.py:44,226](../.agents/core/local_mineru.py#L44)、[.agents/core/ingestion.py:743](../.agents/core/ingestion.py#L743)）|保持接收远端 reference 和完成批的即时耐久性；只在展示字段改变时发布进度事件，拆开持久状态与显示刷新。统计每批/每轮询写入、触发的快照和锁占用，在崩溃及取消恢复实验中核对正确性。|
| M09 | **输入预算和摘要**。讨论对整个 Host state deepcopy 再筛 source/discussion；inline_context 尝试序列化全部未覆盖历史判断是否超预算。预算使用 48,000 个字符的代理并预留 1,200 个字符，后加图示摘要、导读、绑定元数据。预摘要在有 pending 时启动，等待 250ms 后按 30,000 字符批次压缩，取消可能浪费已提交工作。（[host/service.py:2533,2632](../host/service.py#L2533)、[.agents/core/discussions.py:36,62](../.agents/core/discussions.py#L36)、ADR 0024）|锁内只取该讨论的不可变字段，以实际最终 prompt 的组成统计字符/token，分 backend 测量超预算率、前台同步压缩次数、预摘要命中与取消浪费；复用已验证 summaryThrough、保留完整历史及覆盖顺序。|
| M10 | **批导入排队**。Host 用 batch_serial 序列执行不同批；单批已支持生成博客期间预解析至多一个后续材料，随后 wait()。并发增长还会竞争本机解析资源和模型配额。（[host/service.py:1452](../host/service.py#L1452)、[.agents/core/batch_application.py:203,236](../.agents/core/batch_application.py#L203)）|分别记录排队时间、解析、准备、博客、资源空闲；先评估串行串起不同资源时的空闲，再测试每资源限额及公平队列。必须保持单提交和 unknown acceptance 的人工续跑边界，不因超时自动重复提交云解析。|
| M11 | **讲解重复请求**。请求讲解在 Host 锁内 review、组 pack、取消同一段正在运行的生成，随后才判断缓存；两个相同的非 force 请求可能取消并重新提交。同段不同问题和强制重算本应互相替换。（[host/service.py:2827,2859](../host/service.py#L2827)）|按段落修订、版本、pack hash 和问题识别相同在途任务；让重试/多客户端附着同一任务并回放已发块，保留 force 和不同问题的替换语义。测试双请求、部分块已发送、切源、取消与迟到回执。|
| M12 | **后置图示成本**。讨论需要 evidence 且通过 text_only 等守卫才会派生图示；输入侧会再次取 SourceReading.document 和 SourceBlocks，结果有 30 秒预算、可用 usage 和最近 256 个诊断。后台任务可能与下一次前台操作争抢资源。（[host/service.py:2724,2729](../host/service.py#L2724)、[host/visual_tasks.py:21,28](../host/visual_tasks.py#L21)）|按接受/空/过期/取消分组，记录额外模型输入及前台排队。仅在测得竞争后对后台图示设优先级；缓存不可变原文块，每次发布仍验证当前绑定与修订。|
| M13 | **恢复/修复细粒度计算**。修复某个 segment 成功后会重建 prepared 的整个段列表，常规 pending 路径还线性查 chunk_id 并重新取得相邻段；在恢复、多处修复、特定旧 Runtime 才会明显。（[.agents/core/reading_application.py:2157,2233,2304](../.agents/core/reading_application.py#L2157)）|用含多个 blocking/重分段案例记录 preparation_chunk 与完整 projected chunks 次数，建立一次性 id→index 定位并按受影响范围更新邻接投影，保留段落交叉引用与质量报告依据。|

## 实施与验收

1. **先交付可独立验证的原文打开优化（C03）。** 在明确的只读作用域传递 Bundle、source、plan/status；在返回边界复核权威版本。验收四类输入：当前已准备、已选旧计划加新候选、无译文的中文来源、读取中替换原件或译文。既要对齐 document 全字段，也要重测正式 Workbench 默认阅读页。
2. **切开与当前请求无关的工作（H01、C01、W03）。** 在 1/8/32 来源、前中末段和后台任务三种负载下记录每次翻段的概览构造次数、文件打开数与库端点请求数。验证独立标签看得到任务完成、失败和重建计划，异常资产仍按原契约暴露。
3. **再处理排队和数据量（W01、H02、H03）。** 先拆计算与发送，后决定是否扩展读并发。使用一次大文档或 PDF 下载、另一个标签读状态、第三个标签尝试切换工作区；记录锁排队、持有、socket 写出和切库等待。失效实例不得跨工作区返回私有内容。
4. **并行安排独立的流式与入库对照（M01、M02）。** 固定回答长度，改变碎片数与客户端数；比较完整回答、重连、进程终止后的持久回复和重复 completed。固定 PDF 内容，测小/大文件、重复上传、流中断、原件被替换和解析失败。若试 HTTP Range，覆盖有效单范围、越界与版本不匹配；若改 SQLite 写入，分开统计逻辑 JSON、WAL 和恢复结果。[HTTP 范围请求](https://www.rfc-editor.org/rfc/rfc9110.html#name-range-requests) · [SQLite WAL](https://www.sqlite.org/wal.html)
5. **最后决定模型并发和数据迁移。** 给每个 backend、run、attempt、stage、batch 关联排队、握手、首输出、末输出、提交和取消的时间；有 usage 时记录输入/输出 token，缺失标“未取得”。按每份最终成功产出的全部调用统计成本，包含重试与取消；先用替身验证恢复，再比较真实供应商的耗时与质量。不得根据本地 CPU 实验推断模型提速。

### 可复测口径

- 当前 Python 入口可用 tests/test_reading_progress.py 的 ReadingProgressTests.setUp 创建隔离的已准备三段夹具。记录 HostService.source_document、library_sources、CoreBridge.window、snapshot 及 continue_cached 的墙钟时间，另用 cProfile 记录累计耗时与次数。每次导航从独立副本或同一已知游标开始，传新 requestId，断言返回的 chunkId，再等待进度 worker 完成。
- 文档消融：保存一份完整 document 作基准，分别在一次调用中使用 reuse_bundle_reads()、以相同参数复用 reading_app.core.status、同时使用两者；离开作用域即撤销，逐次断言返回值等于基准。不要给整个进程启用无限期缓存。库大小实验依次用 import_markdown 导入不同内容，分档复测列表与锁内快照。
- 浏览器必须明确使用 Server(Workbench) 还是真实 HTTP 直连 Server(HostService)，记录浏览器上下文、服务进程、文件缓存状态、可见元素和采样次数。资产基线只统计实际请求。正式验收宜每条件取得至少 30 次交替样本，再给中位和 P95，同时观察首次与复访、断线重连和布局稳定性。
- 所有比对按工作区实例、来源、Bundle、阅读版本、计划和修订关联。不记录正文、引文、消息或凭据。首屏正文、服务端持久化完成、模型首输出与后台全部完成分别计时。报告仅交付调研与可复验候选；生产代码仍是 ae0d716。
