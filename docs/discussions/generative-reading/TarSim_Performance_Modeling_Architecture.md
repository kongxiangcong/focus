# TarSim 性能建模架构与仿真机制

**面向芯片架构工程师的技术参考文档**  
**版本：2026-12-04 · 三轮项目研究整合版**  
**状态：现状说明与研究证据汇编，非生产规格冻结稿**

> 本文面向需要理解 TarSim 实现、判断模型可信度、使用仿真结果分析架构性能的工程师。主线是硬件执行如何投影为软件模型、模型如何推进时间、哪些行为被显式保留、哪些行为被抽象，以及实际 RTL 证据能够支持什么结论。演进建议仅作为最后一章的展望。
>
> 本文基于三轮项目内部报告整理：R1（源码及 RTL 差异审计）、R2（建模取舍与消融研究）、R3（隔离数据流原型实验）。后轮报告对前轮报告的证据边界修正优先。本文未独立访问项目仓库、RTL 波形、PoC 脚本或原始 `results.json`，也未重新运行仿真。涉及代码行号与实测数据均为报告所载快照，不代表后续分支状态。文中「现有模型」指报告中的生产 TarSim，「PoC」指尚未集成的隔离实验，不将两者混称。

## 阅读导航

| 章节 | 主要回答的问题 |
|---|---|
| 1. 系统定位与硬件基线 | TarSim 模拟的究竟是什么，目标硬件有哪些资源？ |
| 2. 整体架构与输入契约 | Descriptor 如何变成可执行计划？各软件层如何衔接？ |
| 3. 时序推进与执行生命周期 | EventKernel、Controller、DMA、计算如何协作？ |
| 4. 硬件模块建模实现 | DDR、DMA、VMEM、TMU、VPU、MXU、BSE、CSM 各自怎么模拟？ |
| 5. 预报、资源日历与竞争 | 为什么提前预演？竞争如何修改执行时间？哪些因果链没有闭合？ |
| 6. 算子建模与执行实例 | Mul、GEMM、归约、RoPE、Transpose 如何落到真实数据通路？ |
| 7. 性能结果与 RTL 对齐 | 九组结果、三代 RTL、时序差异及校准证据如何解读？ |
| 8. 仿真器效率与工程取舍 | 模拟器自身耗时在哪里？缓存、压缩、重算是否有收益？ |
| 9. 能力边界与最小充分状态 | 哪些机制可信，哪些缺失，哪些精度仍待验证？ |
| 10. 隔离 PoC 与实验结论 | 动态数据流、流式抽象与安全跳跃获得了什么证据？ |
| 11. 后续演进展望 | 如何在保留现有骨架的同时渐进演进？ |
| 附录 | 源码导航、证据索引与术语 |

## 核心认识

- **架构：** TarSim 在给定 WorkPlan 上使用解析下界、稀疏事件钟、局部流控预演与资源占用日历；其内部已具备数据流和有限缓冲模型，不是简单的总延迟计算器。
- **准确性：** 现有 `target_rtl` 与最新 RTL 存在硬件代际、工作量、算子时序及双向仲裁语义差异。总周期接近不能代替接口因果验证。
- **效率：** 仿射压缩对规则重复计算有效，但大量短段 DMA 仍然昂贵。C009 双策略约 41 秒，SD3.5 历史运行约 131 分钟。
- **实验：** 单核 Mul 的隔离在线数据流原型对六组样本外 Job 时间的误差约 −3.9% 至 +5.9%，且安全跳跃在长流有效、短段密集时反而变慢。此结果仅支持局部可行性，不代表现有生产模型精度。

阅读当前实现优先关注第 2–6 章；分析仿真可信度优先关注第 7–9 章；第 10–11 章用于了解研究原型与后续方向。

---

# 1. 系统定位与硬件基线

## 1.1 TarSim 的基本定义

TarSim 是面向已准入执行计划的 **Performance-only Timing Simulator（仅性能时序仿真器）**。它不执行算子的数值运算，也不替代编译器决定算子切分和张量分配；它评估给定的执行计划在绑定硬件资源、执行约束和实现时序下，需要多少周期才能完成。

与单纯的 Roofline/Cost Model 不同，TarSim 显式维护 DMA 共享所有权、VMEM Bank 访问、FIFO 与 Credit、输入输出槽位及跨核依赖。与 RTL 仿真不同，它不模拟寄存器传输、电路逻辑和张量数值，而是用较高层的时序行为替代这些实现。

其当前架构可概括为：

**解析下界 + 宏观稀疏离散事件 + 局部数据流微仿真预演 + 仿射资源日历及局部重算。**

| 层次 | 建模对象 | 典型时间粒度 | 作用 |
|---|---|---|---|
| 解析层 | 计算量、数据量、计划依赖 | 整算子、Entry | 计算架构与计划下界 |
| 全局执行层 | Controller、共享 DMA、同步 | Entry、Sublayer、Plane、Job | 决定执行顺序、资源分配及唤醒 |
| 局部时序层 | 数据传输、FIFO、Credit、引擎消费与产出 | Segment、Row、K-step、Beat、Cycle | 求解局部流水线与流控时序 |
| 资源日历层 | VMEM Bank 占用、预报窗口、局部重算 | 仿射窗口与必要的 Beat 级仲裁 | 表达不同数据流之间的竞争 |

注意三个概念并不相同：**时间表示精度**（整数 cycle）、**模拟推进粒度**（事件、Beat 或区间）、**RTL 行为预测精度**（是否正确复现真实时序）。TarSim 的前两者具有细粒度能力，但第三者目前尚未普遍达到周期对齐。

## 1.2 本文对应的硬件参考配置

以下参数来自三轮报告审计的冻结 RTL 与 `inputs/hardware/tars/` 配置，不能自动推广到其他 TARS 架构规格或未来硬件版本。尤其本报告对象为 **32×32 MXU、32-lane VPU** 的参考实现，并非以更早讨论中的其他阵列规格代替实际绑定配置。

| 项目 | 报告所述参考硬件 | TarSim 当前抽象 |
|---|---|---|
| Cluster | 双核；每核独立控制器、计算及 VMEM | 每核独立队列与局部资源，共享 DMA 与 CSM |
| DDR 接口 | 256 bit，32 B/cycle；RTL 对照使用理想 DDR BFM（d0/d2） | 带宽、方向切换、段交接，未建真实 DRAM 行/刷新 |
| DMA | 多通道共享一个 AGU，整 Plane 持有；读/写 FIFO 各 128 beats | 单 Plane 锁 + 等效单级 128-beat Bridge + 信用/分段 |
| VMEM | 4 MB/核；8 Banks，每 Bank 32 B，组成 4 个宽访问 Pair | 8-Bank 仿射日历及仲裁模型 |
| TMU | 地址生成、8 FCU 信用、ACT/WGT 返回与 OUT 数据通路 | 局部 Beat 级队列、地址序列、返回延迟 |
| MXU | 32×32 Weight Stationary；双累加器 | K-step 串行外壳 + TMU 流控 + 简化结果延迟 |
| VPU | 32 lanes；URN、归约及特殊函数路径 | 行级循环、单遍/多遍、统一 II 与 L |
| BSE | bypass、32×32 转置封页等数据重排路径 | 页封存、释放窗口、有限缓冲 |
| CSM | 每有向边 4-bit 序列号，最多 15 信用 | Entry 级依赖与信用阻塞 |
| RTL 仿真时钟 | 报告中的对照采用 100 MHz（10 ns/cycle）单时钟域 | 整数周期，比较不依赖频率换算 |

RTL 中 DMA AGU 独占与数据响应/控制器退休并不是同一事件。以上是逻辑资源关系而非一张完整的 RTL 接线图。

```mermaid
flowchart TB
    DDR[DDR / AXI BFM] <--> DMA[Cluster Shared DMA / AGU]
    subgraph C0[Core 0]
      CTRL0[CoreController]
      MEM0[VMEM: 8 Banks / 4 Pairs]
      TMU0[TMU: ACT / WGT / OUT / PARAM]
      MX0[MXU]
      VP0[VPU]
      BS0[BSE / Output Path]
      CTRL0 -. Job .-> TMU0
      MEM0 <--> TMU0
      TMU0 --> MX0
      TMU0 --> VP0
      MX0 --> BS0
      VP0 --> BS0
      BS0 --> MEM0
    end
    subgraph C1[Core 1]
      CTRL1[CoreController]
      MEM1[VMEM: 8 Banks / 4 Pairs]
      TMU1[TMU: ACT / WGT / OUT / PARAM]
      MX1[MXU]
      VP1[VPU]
      BS1[BSE / Output Path]
      CTRL1 -. Job .-> TMU1
      MEM1 <--> TMU1
      TMU1 --> MX1
      TMU1 --> VP1
      MX1 --> BS1
      VP1 --> BS1
      BS1 --> MEM1
    end
    DMA <--> MEM0
    DMA <--> MEM1
    CTRL0 -. Plane .-> DMA
    CTRL1 -. Plane .-> DMA
    CTRL0 <--> SYNC[CSM / Cross-Core Sync]
    CTRL1 <--> SYNC
```

*图 1-1：硬件与主要数据流逻辑关系。实线表示数据路径，虚线表示任务控制；BSE 在不同算子中采用不同模式。*

## 1.3 使用目标及当前边界

目前最合适的用途是分析静态执行计划的搬运量、理论下界、执行重叠、资源使用区间、调度限制和候选瓶颈，并为 RTL 对齐提供可诊断的时序模型。当前生产模型还不应被当作已经校准完成的通用 Cycle-accurate RTL 替身。

项目历史还包含 TarSched 候选打分的 1–5 ms 目标。快速编译搜索与详细 RTL 时序对齐属于不同精度/成本目标：前者强调排序与吞吐，后者强调时序因果、资源竞争和误差定位。本报告中的运行速度并未证明已经满足这一毫秒级目标。

---

# 2. 整体架构与输入契约

## 2.1 从 Descriptor 到性能结果

入口为 `simulate()`（`simulation.py:32–59,121–135`）。原生 Descriptor 0x9 与调用方内存构建的 WorkPlan 使用同一评估路径。原生入口由 `frontends/descriptor_v9.py:_admit_native_case` 解析并结合物理内存计划恢复张量身份、地址与依赖。

```mermaid
flowchart TD
    A[Descriptor 0x9: core hex / config / 物理内存计划] --> B[前端投影与静态准入]
    W[内存 WorkPlanIR] --> B
    H[BoundHardwareModel / Hardware YAML] --> B
    I[WindowContract / InitialState] --> B
    B --> P[规范化 WorkPlanIR + 同步计划 + 初始驻留裁剪]
    P --> LB[Analytical Bounds: arch_LB / plan_LB]
    P --> S[spec_ideal: 理想策略实例]
    P --> T[target_rtl: 目标策略实例]
    S --> K[同一 TarsCluster / EventKernel 实现]
    T --> K
    K --> R[Controller / DMA / VMEM / TMU / VPU / MXU / BSE / CSM]
    R --> O[SimulationRun: 周期 / 区间 / 里程碑 / 事件计数]
    LB --> C[不变量检查及差距归因]
    O --> C
    C --> F[SimResult / Report / Workbench]
```

*图 2-1：整体软件数据流。两条策略分别创建独立集群实例，复用同一实现，并非把两次执行混在同一个事件队列中。*

## 2.2 计划的层次组织

```text
WorkPlanIR
├── CoreQueuePlan[core_id]
│   └── EntryPlan                         每核有序执行单元
│       ├── SublayerSpec[sl_idx]           执行切分与局部生命周期
│       │   ├── DmaPlaneSpec (Load/Store)  地址、字节、步长、段/beat 几何
│       │   └── HardwareJobSpec           引擎、算子、Tile/Job 数及操作数
│       ├── IterationSpec / VmemAllocation
│       └── ResidencySkip                 计划中的驻留跳过
└── SyncEdge / SynchronizationPlan         跨核依赖与信号边
```

以上为概念层次，实际字段及归属以 `ir/work_plan.py:467–506` 为准。WorkPlanIR 不保存张量元素；它保存的是足以驱动时序模型的执行几何与资源需求。

| 表达层 | 主要保留的信息 | 当前省略或折叠的信息 |
|---|---|---|
| Descriptor / PhysicalMemoryPlanIR | 原生字段、物理地址与分配、stream 血缘、同步 mask | CPU/MMIO 启动上下文与固定辅助预载并非完整体现在计划中 |
| WorkPlanIR | 核、Entry、SL、Job、Plane、驻留、别名、地址步长与几何 | LUT/Desc Fetch；CSR 字级写入差异；部分算子微操作码；Transpose 微 Job 以计数折叠 |
| PhaseResourceRequest | `duration`、`windows`、`completions`、`vmem_accesses`、`barrier_reasons` | 将内部执行状态压缩为未来时序；发射后宽端口计算通常不再感知外部竞争 |
| SimulationRun / SimResult | 时间窗口、里程碑、结果周期、事件计数、同步状态、告警 | 非详细模式省略部分 FIFO 与逐行/逐步观测；压缩统计并非全量原始 Trace |

`PhaseResourceRequest`（`kernel/requests.py:35–59`）尤其重要：它既表达硬件局部服务行为，又承载依赖当前环境的未来执行预测。不能将其全部视为物理硬件的不可变时序契约。

## 2.3 编译静态决策与仿真动态决策

| 编译器及前端确定 | TarSim 运行时确定 |
|---|---|
| Task/SL/Tile 切分、核绑定、遍历顺序（如 `reuse_wgt`） | 各核何时推进 Entry、SL、Job 或 Plane |
| DDR/VMEM 物理基址、Pitch、Mirror Step、对齐与布局 | 共享 DMA 轮转胜者、方向切换及完成时间 |
| 逻辑依赖、同步 mask、驻留跳过 | 依赖信用、1-SL 预取、槽位冲突及别名阻塞 |
| DMA 的 2D 行/段几何、地址序列 | 局部 FIFO/Credit 流控、Bank 冲突、部分日历重算 |
| 引擎选择与执行工作量 | 运行时里程碑、资源释放与退休 |

由此可见，TarSim 不是一个自动选择最优 Tiling 或 Mapping 的搜索器，而是给定计划的性能执行器。当前前端还会对 `task_persistent` 作静态驻留折算；若 RTL 的实际开关不同（如 `OPT5=OFF`），即使 Descriptor 相同，真实搬运量也可能不同。

## 2.4 四种性能结果的含义

记数据搬运量为 $B$、通道峰值为 $R_{\mathrm{DMA}}$、计算量为 $W$、相应资源峰值为 $P$。解析架构下界的基本原理是对强制工作量与峰值能力的比值取最大值，并根据资源与核数计算对应约束。

$$
T_{\mathrm{actual}} \ge T_{\mathrm{LB}}=\max\left(\left\lceil \frac{B}{R_{\mathrm{DMA}}}\right\rceil,\left\lceil\frac{W}{P}\right\rceil\right)
$$

这里公式表达下界原理（右侧为理想工作量下界），而非 `analytical.py` 的逐字段复写。严格地说，实际完成时间不小于所构造的下界；只有工作量与峰值资源假设成立时，该下界才有效。

| 结果 | 定义及实现 | 如何使用 |
|---|---|---|
| `arch_LB` | 理想峰值能力与最少必要工作量构造的架构下界 | 分析架构能力上限与最基本的访存/计算限制 |
| `plan_LB` | 在给定 WorkPlan 上增加计划工作量、同 SL 串行与 Entry/CSM 依赖 | 分离 Mapping 造成的额外约束 |
| `spec_ideal` | 同一事件内核，理想时序与较宽松复用策略 | 分析理想执行参考，不等于准确 RTL，也不一定是现实硬件下界 |
| `target_rtl` | 同一内核，目标实现参数与当前硬编码策略 | 目标 RTL 时序预测；需要与同版本真实硬件校准 |

`plan_LB` 据报告取全计划 DMA 总拍数、单核引擎理想计算拍数、Entry 级 CSM 关键链等约束的最大值；单 Entry 内考虑最大 SL 的 `Load + Compute + Store`、Entry 内引擎工作量与 DMA 工作量。其有效性依赖同 SL 串行语义、工作量和资源能力的正确性，不假定跨 SL 全串行。

程序检查：

$$
\mathrm{arch\_LB}\leq\mathrm{plan\_LB}\leq\min(T_{\mathrm{ideal}},T_{\mathrm{target}})
$$

这只是一个有用的内部数值不变量，不能单独证明工作量守恒、没有漏掉依赖、每个 Beat 因果正确，更不能证明与 RTL 一致。需另外检查实际流量及接口事件。

两个策略共享 `TarsCluster`，但不是单纯不同延迟值，存在行为分支：

| 时序/策略项 | `spec_ideal` | `target_rtl`（报告基线） |
|---|---|---|
| 调用方 Implementation | 使用理想配置，强覆盖部分传入项 | 使用目标配置 |
| Controller 握手/编程 | 理想为 0 | 参数化；九组基线实为 0 |
| TMU VMEM 读响应 | 1 cycle | 4 cycles（基线配置） |
| OUT 接收间隔 | 1 cycle | 2 cycles（硬编码） |
| 双 OUT 重叠 | 条件满足且槽位安全时允许 | 当前硬编码禁用 |
| 输入槽释放 | 可在 `input_captured` 后提前释放 | 在较保守的 promote/退休条件释放 |
| DMA/FIFO 实现 | 理想延迟、较宽松同拍流控 | 目标信用、交接、寄存流控 |

`target_rtl` 不一定比 `spec_ideal` 更接近真实 RTL。它还可能代表旧硬件实现的时序与策略，版本变化后需要重新核验。

---

# 3. 时序推进与执行生命周期

## 3.1 全局整数事件钟

`EventKernel`（`kernel/event_loop.py`）通过最小堆 `_pending` 管理 `(cycle, phase, sequence, callback)`，将模拟时间直接推进至下一已登记事件，而不是对所有模块每拍轮询。

同一拍内按以下固定阶段处理：

| Phase | 优先级 | 主要工作 |
|---|---:|---|
| RELEASE | 0 | 完成响应、释放资源所有权、DMA/计算退休、同步更新 |
| WAKEUP | 1 | 唤醒被释放事件解除阻塞的 Controller 或依赖等待者 |
| ARBITRATE | 2 | 集中决定计算发布、共享 DMA 授权、CSM 信用等 |
| ISSUE | 3 | 正式发射，记录边沿并登记后续完成事件 |

因此在零控制延迟的模型中，同拍可以出现「旧任务释放 → 新任务唤醒 → 获准 → 发射」。真实 RTL 的寄存时序、同通道 DMA 状态机切换和 CSR 编程可能使这一链路多出周期，必须以实际握手边界判断。

`EventKernel.cancel()` 支持撤销尚未触发的未来事件，用于在途 DMA 重新预测后重排退休时间，以及 PARAM 计算预测修订。它不是对真实历史的全局回滚机制。

## 3.2 一个 Sublayer 的生命周期

```mermaid
sequenceDiagram
    participant C as CoreController
    participant S as CSM
    participant D as Shared DMA
    participant E as Compute Engine
    participant M as VMEM Calendar
    C->>S: consume dependency credits
    S-->>C: dependencies ready
    C->>D: submit Load Plane
    D-->>C: Load retired
    C->>E: prepare / forecast Job
    E->>M: publish VMEM accesses
    Note over E,M: 当前模型预演并冻结大部分计算窗口
    C->>D: optional next-SL prefetch
    D->>M: query Bank availability / replay flow
    E-->>C: input captured / output committed / job retired
    C->>D: submit Store Plane
    D-->>C: Store retired
    C->>S: signal when Entry completion permits
    Note over C,S: 下一 SL 可按槽位、别名与策略提前推进
```

*图 3-1：代表性的 SL 生命周期。预取可与计算或在途 Store 交叠；实际触发顺序由 Controller 状态、依赖与策略决定。*

Controller 使用 `_entry_cursor`、`_cursor`、`_stages`、`_stores`、`_programming`、`_waits` 等状态管理宏观执行。关键点不只是 Load/Compute/Store，而是这三个阶段是否可以跨 SL 重叠，以及输入/输出槽何时释放。

- `_lookahead` 实现 1-SL 预取；`_load_blocker` 与 `_entry_alias_safe` 判断 VMEM 槽及 DDR 别名安全。
- `_offer_job`/`job_request()` 在计算准入后进行局部预报，通常在 ISSUE 前完成。
- Compute 完成并不意味着结果已回 DDR；Store 请求、数据传输、写响应及资源退休需要分别表达。
- `target_rtl` 中保守 Store 屏障使后续计算等待前 Store 组退休；`spec_ideal` 在可证明输出槽分离时允许交叠。
- Entry 结束后依照同步计划发信号；全部任务与尾部资源完成后记录 `cluster_drained`。

## 3.3 仿真中的三类时间

| 类型 | 典型来源 | 是否运行时变化 |
|---|---|---|
| 固定逻辑依赖与工作量 | WorkPlanIR 的几何和执行约束 | 一次运行内通常不变 |
| 局部未来预测 | `replay_flow`、`replay_vector_pass`、`gemm_transfer`、BSE 预演 | DMA 及 PARAM 部分可重算；宽端口计算多在发布时冻结 |
| 宏观实际推进 | EventKernel 的当前时刻、授权、退休、槽位与同步 | 根据当前事件动态更新 |

这就是 TarSim 与全局逐拍模拟的区别：局部求解器可以逐 Beat 或逐拍推演，但不必把每个 Beat 都提交为全局事件。一个 Job 可以提前产生数千拍的压缩资源区间，由外层只登记少量关键边沿。

## 3.4 输出指标与统计语义

`SimulationRun.cycles`（`cluster.py:158`）定义为：

$$
T=\max(t_{\mathrm{store\_retired}})-\min(t_{\mathrm{entry\_accepted}})
$$

`cluster_drained` 可能晚于最后 Store 退休，因此结束锚点必须明确。`report/attribution.py:154–174` 默认观察窗口为 `[first_entry_accepted, cluster_drained)`，对同 `(core_id, module)` 的 busy/wait 区间分别取时间并集，再计算利用率。不同模块的忙碌时间可重叠，不能相加当作端到端耗时；同一模块的不同原因等待也可能重叠。

报告的三个差距字段：

- `mapping_gap_cycles = plan_LB - arch_LB`
- `specification_schedule_gap_cycles = spec_ideal.cycles - plan_LB`
- `implementation_gap_cycles = target_rtl.cycles - spec_ideal.cycles`

它们是模型层次间的差值，不等于真实 RTL 的独立因果开销分解。`TraceInterval` 支持 `repeat/stride`，`TraceMilestone` 记录事件边沿。详细探针开关影响可观测性，不能把局部推进次数直接当成实际硬件活动拍数。

---

# 4. 硬件模块的具体建模实现

这一章以硬件职责为起点，但重点是软件如何复现其对性能的影响。以下深度和参数均指当前生产实现，不包含 PoC 的改造结果。

## 4.1 CoreController：宏观调度与生命周期

**源码：** `hw_units/controller.py`。

Controller 不模拟完整 RISC-V 或 RTL 寄存器传输，而是维护 Entry、SL、Plane、Job 和同步的状态机。其调度粒度是执行阶段，不是每一条硬件指令。

| 行为 | 实现方式 | 当前取舍 |
|---|---|---|
| Entry 进入与退出 | 有序队列、依赖信用、完成回调 | 忽略真实取指和部分前端启动成本 |
| Load/Compute/Store | 准入检查、阶段推进、资源完成通知 | 保留依赖与实际运行顺序 |
| 预取 | `_lookahead`、输入槽位、DDR 别名检查 | 1-SL 前瞻，非任意乱序调度 |
| 输入/输出 Buffer | 槽位锁、`input_owned`、Store 队列 | 理想与目标策略的释放规则不同 |
| 编程开销 | `ControllerTiming` 与串行 `_programming` | 基线参数全为 0；未完整表达影子 CSR 跳写及后台预写 |
| 微 Job | `job_count` 等计数 | 部分微 Job 折叠进一个 Job，派发间隙可能被丢失 |

实际硬件允许的 overlap 需要由资源生命周期而非算子名称决定。例如 OUT0 Store 尚未完成，但 OUT1 可用且别名安全时，下一计算可能启动。当前 `controller.py:244,257` 中的目标策略限制了这一行为，造成与优化后 R4 双 OUT RTL 不一致。

## 4.2 DDR 与共享 DMA：分段、所有权与局部流控

**源码：** `hw_units/shared_dma.py`、`hw_units/channel.py`（`channel.replay_flow`）、`cluster.py`、`inputs/hardware/tars/dma.yaml`。

DMA 的输入是 `DmaRequest`/`DmaPlaneSpec`，包含源/目的地址、有效字节、2D 行与步长。前端按 4KB 页与 2KB 段上限生成分段几何；连续行合并还受当前实现限制。整 Plane 获共享通道授权后，局部求解器预演从源读取、缓冲到目的写入及信用回收的过程。

```mermaid
flowchart LR
    S[Source: DDR 或 VMEM] --> P[Segment / Beat 读取]
    P --> F[128-beat 等效 Bridge FIFO]
    F --> W[Segment / Beat 写入]
    W --> T[Destination: VMEM 或 DDR]
    T -. response / credit .-> P
    A[VMEM Bank availability / admission] -. 许可 .-> P
    A -. 许可 .-> W
    C[Plane owner / DDR direction / handoff] -. 控制 .-> P
```

*图 4-1：DMA 的局部流控模型。Load 与 Store 的源和目的相反。真实 RTL 的读写独立 FIFO、AXI 队列及本地桥在此被部分等效化。*

局部 `replay_flow` 在其求解过程中维护段游标、FIFO 占用、在途返回、信用、源/目的可发射时间以及 admission 条件。这些状态决定下一 Beat 是继续执行、因端口受限等待，还是因 FIFO 满空或信用不足而阻塞。重复状态允许被折叠为 `BeatRun`，不需要生成大量全局事件。

### DMA 服务时间与信用约束

对于 N 个等长 Beat、固定带宽 R、每拍工作量 b，理想服务时间的量级为 $\lceil Nb/R\rceil$。实际 Plane 还包含首拍延迟、段间隙、读写流水、尾部排空与响应。不能直接把所有局部延迟相加：源/目的并行时可能被流水隐藏。

在简化的非竞争信用模型中，若最大在途数量为 C、有效信用往返时间为 RTT，则长期服务速率受端口 II 与信用窗口共同限制：

$$
R_{\mathrm{beats}}\leq\min\left(\frac{1}{II_{\mathrm{port}}},\frac{C}{RTT}\right)
$$

基线 `max_outstanding_requests=1` 且 `vmem_dma_read_credit_cycles=8`，使 Store 在对应模型条件下近似每 8 cycles 服务一个 Beat。对一个 64-beat Store，模型给出 512 cycles；这不是 DDR 峰值带宽本身，而是信用与服务策略造成的低有效带宽。

### Whole-Plane 仲裁与四种释放时刻

报告确认 `dma_top.sv:648–661` 的共享 AGU 由 `ch_serving` 持有至 `agu_done`，多核不会在同一 Plane 的 AGU 内随意交错 Burst。TarSim 的整 Plane 仲裁在这个意义上有结构依据。但是以下四个事件需要分开：

| 事件 | RTL 语义 | TarSim 当前行为/差距 |
|---|---|---|
| AGU 所有权 | `ch_serving`，直到 `agu_done` | 共享 DMA 获准后持有至预测退休 |
| 最后数据传输 | DDR R/W、local W 等握手 | 局部流控记录不同端口的最后 Beat |
| 目的端完成/响应 | 末次 B、`dma_store_b_ok`、`wr_done_evt` | `flow.drained + dma_response_cycles` 退休；未完整区分提前 OUT 槽释放 |
| 下个 Plane 获准 | 不同通道可 `agu_handoff_accept`；同通道有状态切换 | 零 CSR/response 时可能错误允许同通道 0 拍连发 |

P17 历史 RTL 实测：最后 DDR R 位于 11032，local W 位于 11137，local B 位于 11142，相差约 110–112 拍。可见总线上最后一拍数据返回不代表 DMA 已经释放；尾部 FIFO 排空可能处于关键路径上。

`DdrChannel` 维护方向与最近结束时刻，提供读写切换保护。当前 RTL 对照使用理想 BFM，不含真实 DRAM Bank、Row Miss、刷新及控制器调度；不能据此认定生产 SoC 上的 DDR 性能已被准确建模。

## 4.3 VMEM：结构资源与 Bank 仲裁

**源码：** `hw_units/vmem.py`、`hw_units/bank.py`、`narrow_grants.py`；RTL `vmem_arbitration.sv`、`vmem_axi_bridge.sv`。

VMEM 是性能建模中的结构资源，而非单一总带宽。8 个 32 B Bank 构成 4 个相邻 Bank Pair。ACT/WGT/OUT 等 64 B 宽访问与 DMA/PARAM 等 32 B 窄访问可以因地址映射发生冲突。

```text
Bank Pair     P0         P1         P2         P3
Bank        B0  B1     B2  B3     B4  B5     B6  B7

Case A      [ ACT ]                 DMA             不相交，可同拍授权
Case B      [ ACT ]                                 同 Pair，需仲裁
               DMA
```

即使理论总 Bank 带宽仍有剩余，宽端口要求对应两 Bank 同时授权，不能任意借用其他空闲 Bank。地址步长与 VMEM 分配会改变访问相位，因此相同数据量可能导致不同吞吐。

现有 `VmemUnit` 的主要状态：

| 状态 | 作用 |
|---|---|
| `_windows[8]`、`_published` | 各 Bank 的未来访问窗口与发布记录 |
| `_boundaries`、`_temporal_period` | 查询及周期重复边界 |
| `BankArbiter` 宽/窄 RR 游标 | 局部竞争顺序与尾态 |
| `_held`、保留窗口 `keep_from` | 在途任务重算时保持必要资源状态与历史视界 |

当前模型采用 IWO（ACT/WGT/OUT）优先于 PD（PARAM/DMA）的宽窄组规则，并在组内轮转。它能表达大量地址相关竞争，但没有完整实现 RTL Stage-1 的 `dma_pair_waiting` 公平保护：真实硬件可以在 DMA 有资格访问某 Pair 时抑制宽端口请求。这个差别改变竞争方向，详见第 5 章。

## 4.4 TMU：请求、返回、信用及计算供数

**源码：** `hw_units/tmu.py`、`vector_feedback.py`、`gemm_transfer`；RTL `dtu_act_path`、`dtu_wgt_path`、`dtu_param_path` 等。

TMU 是 VMEM 与计算引擎之间的主要数据流节点。它的性能不只取决于理论读带宽，还取决于读请求、Bank 授权、返回时刻、输入握手和 OUT 路径是否拥堵。

```mermaid
flowchart LR
    A[Address stream] --> R[Read requests / FCU]
    R --> M[VMEM Bank Grant]
    M --> Q[Return FIFO]
    Q --> E[VPU or MXU input consume]
    E --> L[Compute timing model]
    L --> O[OUT data / address FIFO]
    O --> B[BSE / VMEM write]
    Q -. full / credit .-> R
    O -. backpressure .-> E
```

| 当前局部状态 | 基线模型参数 |
|---|---|
| TMU FCU | 8 credits |
| ACT Return FIFO | 6 entries |
| WGT Return FIFO | 8 entries |
| OUT 数据 FIFO | 128 entries |
| OUT 地址 FIFO | 4 entries |
| TMU VMEM 响应 | ideal 1c；target 4c（C017 历史测量约 6c，未完成一致校准） |
| OUT 间隔 | ideal 1c；target 2c（硬编码） |

`read_joined`、`gemm_transfer`、`replay_vector_pass` 在局部求解中可以表达请求配对、返回队列、信用阻塞、消费饥饿和 OUT 满反压。但这些状态通常在单次 Job/Pass 求解内部存在，对外通过 `PhaseResourceRequest` 发布未来区间，而不是持续作为全局活体状态。

必须区分以下时间：

$$
t_{\mathrm{accept}}\rightarrow t_{\mathrm{grant}}\rightarrow t_{\mathrm{return}}\rightarrow t_{\mathrm{consume}}
$$

它们分别对应请求进入端口、Bank 实际授权、数据返回、计算输入真正接受。前三者之间的等待不一定推迟计算完成，因为 Return FIFO 可能吸收局部气泡。OUT 同样需区分结果生成、接口握手、物理写入和退休。

真实 `dtu_wgt_path` 的广播标量 `replay_word` 可在首次读取后片内复用，但当前前端/向量模型在部分情形每行从 VMEM 重读同一标量，导致伪 Bank 竞争。该缺失在短行 Mul 上尤其明显。

## 4.5 VPU：以行、Pass 和时序参数代替数值计算

**源码：** `hw_units/vpu.py:155–228,329–458`、`vector_feedback.py`。

VPU 当前按照算子类型与行宽生成 `VectorOperation`、ACT/WGT/PARAM/OUT 需求，并进行局部读写与发射预演。计算内部一般采用全局统一的 `vpu_issue_interval_cycles` 与 `vpu_result_latency_cycles`（基线 II=1、L=1）。

对于无阻塞流水线的 N 次独立发射：

$$
T_{\mathrm{pipe}}=L+(N-1)II
$$

其中 L 是单次输入至对应结果的延迟，II 是可连续发射的最小间隔；整 Job 时间还需计入供数、输出、启动与排空。生产 TarSim 的 `clock += row.clock` 在每行结束后推进至该行完全结束再开始下一行，丢失连续跨行流水的可能性。

| 算子族 | 当前处理 |
|---|---|
| Mul/Add | 单遍行循环，操作数读取 + 发射 + 写回 |
| GELU/GEGLU | 相关单遍/局部反馈执行，依赖 `replay_vector_pass` |
| RMSNorm/LayerNorm/Softmax | 通用三阶段抽象：ACT 读入与发射、LocalBuffer 归约、后续操作数及输出 |
| RoPE | 半拆配对、PARAM 读取、两次发射；可与 DMA 做窄端口双向重放 |

当前模型省略 URN 内部电路是合理的抽象方向，但不同算子/Pass 的真实服务能力差异很大，不能仅使用同一对 II/L。RTL 的 Softmax 串行 max、RMSNorm 半宽 URN 与 LUT 加载均为具有外部可观测后果的计算时序约束，不是必须完全忽略的电路细节。

## 4.6 MXU：K-step 局部供数与阵列延迟

**源码：** `hw_units/mxu.py:81–221`、`tmu.py`。

当前 MXU 模型将矩阵乘划分为 K-step（参考 `k_block=32`）。一个典型步先读 WGT，再按拍消费 ACT，依靠 TMU 的返回队列模拟供数；相邻步通过 `offset += max(wgt.drained, act.drained)` 串行推进，末 K-step 再按固定结果延迟产生 OUT。对齐模型未实现完整阵列内部波前、影子权重与双累加器流水。

| 保留 | 简化/缺失 |
|---|---|
| M/K/N 与 Tile/Step 数、地址与 Bank 相位 | PE 实际 MAC 数值及移位寄存器 |
| WGT/ACT 的读取、配对与等待 | 权重传播 33c、对角切换约 65c 的完整时序表达 |
| TMU FIFO 和末步 OUT | 首尾波前延迟、跨步/Tile 重叠、双累加器生命周期 |
| 局部重复状态与 K-step 缓存 | 当前稳态步长可能与 RTL 巧合接近，但原因不同 |

对大 K GEMM，固定首尾开销被多个 K-step 摊薄；对小 K（C014），这类开销可能占计算大部分，不能靠调一个稳态速率同时拟合两者。

## 4.7 BSE：封页、释放与 Transpose

**源码：** `hw_units/bse.py`、`transpose.py:45–110`。

BSE 参与输出重排。`bypass` 可逐行释放，`transpose_wc` 需累计 32 行封页后再释放，报告所述硬件具有双页机制。当前模拟不保存 32×32 转置矩阵的实际数据值，而保留封页、容量与释放窗口。

Transpose 的 `HardwareJobSpec` 可以包含多个微 Job；当前 `TransposeUnit.request()` 对这些 Job 串行求解（`now += block.end`），但缺少每次微 Job 真实的计划构建、CSR 写入、START/SEAL/DONE 等间隔。对于 C025 的 2,048 个微 Job，此类固定开销成为主要矛盾；对于 C028 的 64 个较大微 Job，数据搬运和 BSE 封页相对更重要。

## 4.8 CSM 与跨核依赖

**源码：** `hw_units/sync.py`。

每条有向边使用 4-bit 生产者/消费者序列差表达最多 15 个信用。`consume(peers)` 在依赖满足后推进消费者序列，`signal(peers)` 在未满时推进生产者序列；每 peer 以 1 cycle 事务处理。队列满或依赖未就绪会阻塞并在相应事件释放时唤醒。

当前模型主要对应 Entry 级静态同步图。单算子基线无法覆盖复杂跨 Entry 多核 FFN/SDPA 的同步场景；实际 RTL 的控制器状态切换与组合可见性也可能有少量差异。

---

# 5. 核心仿真机制：预报、资源日历与竞争

## 5.1 为什么选择 Job Forecast？

R2 追溯到两项历史约束：旧 `src/PerfModel` 将 32 B Beat 展开为约 2,000 万 DAG 节点，原尺寸负载难以执行；同时项目沿袭 GSE `perf_v2` 的 `ResourceRequestV2` 资源偏置窗口范式，要求模块在发射时提交不可变持续时间与资源区间。因此 TarSim 选择局部求解、窗口压缩及宏观事件稀疏化。

这一机制的本质是 **先求解局部行为，再通过共享资源日历协调各局部时序**。它不是单纯的标量 Cost Model，也不是完全按照当前状态逐次授权推进的在线数据流模型。

## 5.2 从预报到发布、修订与提交

```mermaid
flowchart TD
    C[Controller: Job ready] --> E[Engine request: 局部预演]
    E --> P[PhaseResourceRequest: duration / windows / completions / vmem_accesses]
    P --> A[Cluster ARBITRATE]
    A --> V[VMEM publish: 未来计算窗口]
    V --> I{存在落入视界的在途 DMA?}
    I -->|否| X[继续仲裁 / 发射]
    I -->|普通 IWO-DMA| D[refresh: 重新求解 DMA Plane]
    I -->|适用 PARAM-DMA| J[_join: 双向窄端口重放]
    D --> R[取消未触发退休事件并重新排程]
    J --> R
    R --> X
    X --> F[ISSUE / RELEASE / Trace Commit]
```

*图 5-1：报告中的主要路径，省略例外与告警分支。关键代码 `cluster.py:187–257,312,343,394`，`shared_dma.py:132–308`。*

1. 计算 Job 在 WAKEUP/发射前生成完整未来访问时序。
2. ARBITRATE 阶段发布宽端口计算 VMEM 窗口，通常视为不可动摇的占用计划。
3. 若新窗口影响已在途 DMA，`refresh(now)` 从 Plane 起点重新进行流控预演。保留旧窗口并限制新窗口不进入过去，以尽可能保证历史前缀不变。
4. 若为适用范围内的 PARAM 与 DMA 竞争，`_join()` 查找碰撞、限制败者对应的拍、迭代重放并可能修订计算 Job。
5. DMA 的预测区间在最终退休时提交；普通宽端口 Compute 在 ISSUE 时就将整个预报写入结果 Trace。这是两者不同的提交语义。

必须区分：逻辑资源需求（Plan）、未来资源预留（Forecast/Reservation）、实际时序提交（Committed Observation）。当计算发射后其外部条件仍可能变化时，提前将预测视为最终行为会引入因果缺口。

## 5.3 仿射窗口压缩

重复访问使用起始地址、地址步长、起始周期、时间步长和重复次数表达。局部求解器检测足以影响后续行为的状态是否重复，在重复且不越过已知边界时批量推进。例如：

```text
第 i 次访问： address_i = address_0 + i × address_stride
              cycle_i   = cycle_0   + i × cycle_stride

访问序列：  [t0,a0], [t0+Δt,a0+Δa], ...
压缩表示：  (t0, a0, Δt, Δa, repeat)
```

| 压缩位置 | 状态键/条件（报告摘要） |
|---|---|
| `channel.py:231–287` | 段位置、相对就绪时刻、FIFO、返回/信用队列相对时间、admission 周期相位 |
| `vpu.py:341–357` | 操作数地址模 Bank 周期、宽游标；PARAM admission 非空时关闭折叠 |
| `mxu.py:120–133` | ACT/WGT 基址模 Bank 周期、宽游标等重复状态 |

R2 在 8 个实际算例（16 次策略运行）及 C009 SL0 关闭三处压缩后，对总周期、功能里程碑及端口 busy/wait 并集未发现差异。但压缩并非观测无损：折叠 K-step 的部分 Bank 区间被省略，局部推进计数低估（C009 SL0 `local_ticks` 40 vs 382；C017 81 vs 640）。这是有限测试的时序等价性证据，不是对任意外部事件及状态键充分性的数学证明。

## 5.4 当前竞争闭环的实际范围

| 竞争/背压链路 | 当前表达能力 |
|---|---|
| DMA 源 ↔ Bridge FIFO ↔ 目的 | 局部有限队列与信用闭环 |
| TMU Return FIFO ↔ 计算输入 | 单次局部求解中的饥饿、信用阻塞 |
| VPU OUT ↔ 输出 FIFO | 特定局部反馈模型可表达满反压 |
| Store 退休 ↔ Controller 槽位 ↔ 下一 SL | 宏观闭环 |
| PARAM ↔ DMA | 有条件的双向 `_join()` 重放 |
| IWO ↔ DMA | 多数情况下仅计算影响 DMA；缺少 DMA 反向抑制已发布计算 |
| 计算跨行、跨 K-step/微 Job | 当前人为串行边界，部分真实重叠丢失 |

### 5.4.1 `_join()` 的作用和限制

`shared_dma.py:153–238` 在单 PARAM Job 与并发 DMA、无其他复杂冲突的适用范围内，按照时间寻找首个碰撞，限制败者授权并重放两方。`L224–227` 检查已经过去的授权/接受前缀是否一致，未来里程碑不得重排到过去。

R2 发现 `conflict`、非适用 PARAM 宽度、`barrier_reasons` 可导致非耦合回退；四路竞争路径可能重新构造零游标仲裁器，且不是所有延迟计算的情况都触发计算重放。因此该机制不能视为一般多 Actor 的完整因果求解器。

### 5.4.2 IWO-DMA 单向耦合与真实硬件反馈

```mermaid
flowchart LR
    A[Compute future windows] --> B[VMEM calendar] --> C[DMA wait / retire]
    C --> D[Next SL readiness / Controller]
    D --> A
    C -. 缺失: 当前 Job 的反向竞争 .-> A
```

TarSim 在宏观上能处理 DMA 推迟导致**尚未发射**的下一 Job 晚启动；缺失的是已经发射的当前 Job 被 DMA 抢占后，内部供数和产出时序应随之改变的反馈。

真实 RTL（`vmem_arbitration.sv:264–375`）在 DMA 读/写候选符合 eligibility 条件时设置 `dma_pair_waiting`，可抑制同 Pair 上的 ACT/WGT/OUT；再通过 Stage-2 授权、read/write suppress、sole-candidate 等规则产生实际竞争结果。不能简单理解成无条件 DMA 优先。

```mermaid
flowchart TD
    D[DMA eligible request] --> S[Stage-1 pair_waiting / arbitration]
    S --> G[TMU grant timing changes]
    G --> Q[Return FIFO / OUT FIFO state changes]
    Q --> C[Compute consume / produce changes]
    C --> R[Job completion / buffer release changes]
    R --> N[Next Load / Store / Shared DMA order]
    N --> D
```

*图 5-2：真实硬件的潜在反馈闭环。局部被抑制拍数并不等于 Job 延迟，更不等于端到端开销。*

R2 引用历史 P9/P10 对照：放宽 DMA 写提前出队策略，在 Mul-01 上净加速 378c，却使 Transpose-05 慢 825c、GEMM-07 慢 1,675c。Transpose 的 OUT 受阻可通过 TMU 回压推迟下一 Job；Mul 的部分局部延迟则被非关键路径余量吸收。该证据说明竞争建模可能影响架构优化方向，而不只是误差百分比。它并不证明所有现役负载都存在同等影响，也未独立证明当前生产 TarSim 对每个案例的具体预测符号。

## 5.5 BarrierIsland 的意义

`BarrierIsland` 不是硬件同步屏障，也不增加模拟周期。它是当前日历耦合能力不足时的显式告警，例如预发布计算窗口重叠、局部仲裁推迟已发布宽端口计算。九组单算子基线计数为 0，但这不表示没有未建模的竞争：根本未纳入模型的 `dma_pair_waiting` 就不会因其自身触发此类告警。历史 FFN/SDPA 曾出现该标记；复杂图的行为仍需实际验证。

---

# 6. 代表性算子的端到端执行与 Cost Model

本章选取不同数据流结构的算子，以说明第 4、5 章的模块如何协同。周期均来自报告所载运行记录或 RTL Trace；示意图用于解释机制，不是新增实测。

## 6.1 单核流式 Mul（C017）

C017 原始执行计划为 `1×32×2560`，80 个 `32×32` SL，每行一个 32 元素向量。现行生产模型的逐行执行与实际连续流存在显著差异。

```text
生产 TarSim（当前抽象，逐行排空）
Row 0    [Read][Issue][Out/Drain]
Row 1                            [Read][Issue][Out/Drain]
Row 2                                                    [Read][Issue][Out/Drain]

真实连续流（示意，忽略具体停顿）
Read     R0 R1 R2 R3 R4 ...
Issue          I0 I1 I2 I3 I4 ...
Out                  O0 O1 O2 O3 O4 ...
```

R1/R2 对同一 80-SL 计划中 SL0 的比较：

| 阶段 | `spec_ideal`（R09） | `target_rtl`（R09） | 11/25 d2 RTL（同 80-SL） |
|---|---|---|---|
| SL0 Load | `[0,66)`，66c | `[0,101)`，101c | `[487,596)`，109c |
| SL0 Compute | `[66,234)`，168c | `[101,365)`，264c | `[602,670)`，68c |
| SL0 Store | 允许按策略交叠 | `[365,877)`，512c | `[710,789)`，79c |
| SL1 预取 Load | `[66,144)`，78c | 101c（局部耗时） | `[603,703)`，100c |
| 任务总周期 | 18,626 | 62,181 | 14,870 |

说明：RTL 含启动偏移及控制边界，不能直接按表中绝对时间戳相减作为模型误差。比较阶段跨度及同语义接口事件更合适。

### 现有模型为何慢

`vpu.py` 按行执行并排空，广播 WGT 标量还被建模为每行重新读取。32 行按每 4 行一组：

$$
T_{\mathrm{ideal,SL}}=8(5+5+5+6)=168c
$$

$$
T_{\mathrm{target,SL}}=8(8+8+8+9)=264c
$$

每四行的一拍附加等待来自报告所定位的 Bank Pair 0 伪冲突。真实 RTL 的 `replay_word` 在首次读取后复用标量，跨行则连续流式执行。RTL SL0 的 ACT 有效窗口为 `[616,659)`，宽 43c；OUT 对应窗口为 `[620,663)`，宽 43c。整 Compute 为 68c。

因此两个指标必须分开：ACT 窗口平均 `43/32 = 1.344 c/vec`；整 Job 平均 `68/32 = 2.125 c/vec`。不能将前者与 TarSim 的整 SL 平均 `168/32 = 5.25`、`264/32 = 8.25 c/vec` 直接比较。

## 6.2 双核 GEMM（C009）：共享 DMA 与跨 SL 重叠

C009 是 `MatMul_float16_1x32x2560_to_1x32x4096`，v9 执行计划为 2 核 × 64 SL，共 128 SL，每 SL 约 80 个 K-step。首个 ACT Plane 为 160 KiB（5,120 个 32 B beat），WGT Plane 同为 5,120 beat；后续相邻 SL 可在符合驻留条件时跳过 ACT 载入。以下时序来自 R06 的生产 TarSim 输出，是模型执行示例，不是最新 RTL 波形。

| Core 0 关键事件 | `spec_ideal` | `target_rtl` |
|---|---:|---:|
| 两核 Entry 接收 | 0 | 0 |
| SL0 ACT Load | 0–5,120 | 0–5,217 |
| SL0 WGT Load | 10,240–15,360 | 10,434–18,115 |
| SL0 Compute | 15,360–20,662（5,302c） | 18,115–23,688（5,573c） |
| SL1 WGT Load 完成 | 25,695 | 33,477 |
| SL0 Store 实际传输及退休 | 30,855–30,998 | 41,158–41,670 |
| SL1 Compute 开始 | 25,695 | 41,670 |
| SL1 WGT 就绪后额外等 Store | 0 | 8,193c |
| 总周期（两核） | 687,283 | 1,201,281 |

```mermaid
sequenceDiagram
    participant C0 as Core 0
    participant D as Shared DMA
    participant C1 as Core 1
    Note over C0,C1: spec_ideal 早期 SL，时间均为 TarSim R06
    C0->>D: ACT SL0 (0)
    D-->>C0: ACT done (5120)
    C1->>D: ACT SL0
    D-->>C1: ACT done (10240)
    C0->>D: WGT SL0
    D-->>C0: WGT done (15360)
    Note over C0: Compute SL0 15360–20662
    C0->>D: SL1 WGT prefetch (20480)
    D-->>C0: WGT ready (25695)
    Note over C0: SL1 Compute starts; previous OUT uses separate slot
    C0->>D: SL0 Store service (30855)
    D-->>C0: Store retired (30998)
```

两个机制解释目标策略膨胀：WGT Plane 含 2,560 个 2-beat 段，基线 `dma_segment_handoff_cycles=1` 使 5,120c 的有效服务增加约 2,560c，模型耗时达到 7,681c；此外，8× Store 信用限制与禁用双 OUT 将原本可重叠的 Store 等待放上计算关键路径。R1 报告中 `ctrl.blocked` 及 DDR 有效占比随策略变化，分别反映模型的累计阻塞与有效占用（ideal DDR 98.0%，target 56.1%）。这些是模型内统计，不等于真实 RTL 独立 Stall 归因。

## 6.3 小 K GEMM（C014）：固定波前延迟不可忽略

C014 的 v9 计划共 64 SL，每 SL 一个 K-step。生产 TarSim 单 SL Compute 为 ideal 69c、target 103c；12/04 RTL 仅有聚合 `CTRL_PERF`，Core 0 的平均 `tmu_compute = 6244/32 = 195.1c/SL`，Core 1 为 `6009/32 = 187.8c/SL`。

历史 11/25 d2 的 C014 **v8** 波形（非同一 v9 执行计划）提供机制参考：

| 历史 v8 Tile 0 事件 | 时间戳/区间 |
|---|---|
| WGT 流 | `[1084,1119)` |
| ACT 流 | `[1155,1187)` |
| MXU OUT | `[1254,1286)` |
| 下一 Tile WGT | `[1188,1220)` |

WGT 结束到 ACT 开始间隔 36c；ACT 首拍到 OUT 首拍约 99c；下一 Tile WGT 与前 Tile OUT 重叠，连续 ACT 步距约 69–70c。这支持保留首尾传播、波前与跨步重叠的抽象，但不能据此直接给出现役 v9 逐拍时序。C009 最新聚合均值约 `361512/64/80 = 70.6c/K-step`，与 TarSim target `5573/80 = 69.7c/K-step` 接近，并不意味着二者流水结构一致。

## 6.4 Softmax（C023）：归约依赖主导而非数据量主导

C023 有 4 SL，每 SL 64 行 × 32 元素。当前 VPU 将其统一按三阶段、II=1、L=1 的模型处理。真实 RTL `max_block.sv` 的逐 Lane 串行比较及后续指数/归约阶段显著增加每行服务时间。

```mermaid
flowchart LR
    A[ACT 输入] --> B[REDUCE_MAX: 32-lane 串行比较]
    B --> C[ST0: EXP / SUM]
    C --> D[Scalar log / 归约依赖]
    D --> E[ST1: Normalize / EXP]
    E --> O[OUT]
    C -. local buffer .-> E
```

*图 6-1：真实归约行为的时序约束抽象；非具体 RTL 微操作序列表。*

| 同一 SL | `spec_ideal` | `target_rtl` | 11/25 d2 RTL |
|---|---:|---:|---:|
| Load | 128c | 193c | 147c |
| Compute | 448c | 640c | 4,326c |
| Store | 128c | 1,024c | 206c |
| Compute 平均每行 | 7c | 10c | 稳态输出步距 67c/行，另有启动/排空 |

RTL SL0 Compute `[518,4844)`，首 ACT `549`，第二遍 ACT `582`，首 OUT `615`，后续 OUT `682,749,…,4836`。输出步距 67c；报告以 `64×67+38=4326c` 表达整段等效时间（不是逐行首尾时刻的唯一分解）。12/04 聚合数据中计算阶段仍约占总耗时 94%。当前 target 的慢 Store 反向掩盖计算低估，不能只依据总周期调大或调小全局 VPU II。

## 6.5 RMSNorm 与 RoPE：算子特殊约束与工作量一致性

| 算子 | 当前生产模型 | RTL 证据与主要差距 |
|---|---|---|
| C019 RMSNorm | 三阶段共享 II/L；LocalBuffer；静态跳过部分 GAMMA Load | `PROC_ST1` 半宽 `urn_mode=1`（历史 R8 OPT6 后 II≈3），含 LUT/PARA_LOAD、scalar_log 等；报告中 Compute 344c vs 约 600c/SL；`OPT5=OFF` 仍重读 GAMMA |
| C031 RoPE | split-half 配对；两次发射；PARAM/DMA `_join`；静态驻留 | 历史 RTL 内部 8 行流约 191c（24c/行），有 21–50c 启动及约 8c 排空；target 内部流约 224c（28c/行），却缺启动排空；总 Compute 接近可能是误差抵消，非全程小于 5% |

两者 Descriptor SHA-256 虽与最新 RTL 一致，但当前前端将 `task_persistent` 折算为跳过 7/8 次 PARAM/GAMMA 加载。TarSim C019 读 33,280 B，RTL 36,864 B + 512 B aux；C031 分别 49,152 B 和 65,536 B + 512 B aux。必须先统一实际工作量，再比较时间。

## 6.6 Transpose（C025 与 C028）：相同带宽下界、不同执行几何

| 对比项 | C025 `perm=[0,2,1,3]` | C028 `perm=[0,1,3,2]` |
|---|---:|---:|
| DDR 读 + 写 | 131,072 + 131,072 B | 131,072 + 131,072 B |
| `arch_LB = plan_LB` | 8,192c | 8,192c |
| SL 数 | 32 | 8 |
| Load 组织 | 1,024 笔 128 B 小 Load | 8 笔 16 KB Load |
| BSE 路径 | bypass | transpose_wc |
| 微 Job | 2,048 个 | 64 个 |
| 11/25 d2 RTL 暴露控制开销（报告口径） | 22,737c | 约 2,050c |
| 真实 TMU 微 Job 计算汇总（报告口径） | 45,088c（约 22c/job） | 5,687c（约 89c/job） |
| 12/04 RTL 总周期 | 84,283 | 14,085 |
| `target_rtl` | 49,344 | 39,777 |

C025 实际数据量并不大，但每个微 Job 的控制、启动与排空成本占比很高。C028 通过较大粒度封页降低派发次数，又受益于 12/04 连续源读合并。这是「总数据量与峰值带宽相同，不代表系统性能相同」的直接实例。

---

# 7. 仿真结果、RTL 对齐与误差证据

## 7.1 三代 RTL 基线与版本错位

| 参考基线 | 报告所述版本及主要特征 | 可用于哪些比较 |
|---|---|---|
| 10/29 `rtl_perf_campaign_20261029` | `ac07f6ab`，d0；优化前 DMA、无主要重叠改进 | 解释旧目标参数的历史背景；部分同描述符阶段对齐 |
| 11/25 `tars_rtl_premerge_20261125` | `4f33bb82`，d2；R1–R9 优化，包括 R4 双 OUT、AR 队列、写合并、FIX_A 等 | 有 `capture.sqlite`；C017 80-SL、C023 等可做细粒度比较；GEMM 为旧 v8 |
| 12/04 `mul01-1204` | `00492f42`，d2；追加连续 VMEM→DDR 源读合并；GEMM 使用 v9；Mul 使用 P3 重切分与偏移优化 | 最新聚合结果；只有重切分 Mul 具有逐拍 CSV，其他八例缺同代详细 Trace |

10/29 到 12/04 期间真实硬件已发生多次性能优化，生产 `target_rtl` 基线仍保留早期的段交接、低 Store 信用及保守缓冲策略。不能将所有差距解释为当前硬件的 Cost Model 数值偏差；它同时包含**代际语义差异**。

| Case | Descriptor/执行口径注意事项 |
|---|---|
| C009/C011/C014 | TarSim v9 与 12/04 一致；10/29、11/25 使用旧 v8（SL 分别 12/2/16，TarSim v9 为 128/80/64） |
| C017 | TarSim、11/25 为 80 SL；12/04 为 10 SL，SHA 不同。应使用 14,870c 作为当前 80-SL 公平参考，而非 12,448c |
| C019/C031 | 同二进制但 `OPT5` 驻留工作量不一致 |
| C023/C025/C028 | 报告确认主要 Descriptor 与执行工作量一致；仍需处理 aux、取指与计时边界 |

### 计时边界

TarSim 从第一次 `entry_accepted` 到最后一次 `store_retired`；10/29 采用 `start_accept → last_output_B+1`；11/25 和 12/04 聚合 `CTRL_PERF.total` 还包含前端启动等成本。R1 估计单核约 365–500c、双核约 580–840c 暴露控制相关开销，但不是所有案例可统一扣同一常数。

建议保留完整任务时间与稳态任务执行窗口两个不同口径，匹配同一语义锚点后再比较。不应通过简单减去一个全局时间偏移来消除真实的阶段差异。

## 7.2 九组基线数据

单位均为 cycles。TarSim 使用 R06–R14，默认 `TargetImplementation`、ControllerTiming 为 0；星号表示该历史/最新结果存在描述符切分差异。C019/C031 的驻留与计时差异另见 7.1。

| Case | 算子 | 活跃核 | 架构下界 | 计划下界 | spec_ideal | target_rtl | 10/29 RTL | 11/25 d2 | 12/04 RTL |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| C009 | MatMul | 0,1 | 668,672 | 673,792 | 687,283 | 1,201,281 | 3,052,810* | 823,712* | 701,142 |
| C011 | MatMul | 0,1 | 46,592 | 47,104 | 50,947 | 104,443 | 212,698* | 69,068* | 53,059 |
| C014 | Batch MatMul | 0,1 | 8,704 | 9,216 | 9,280 | 40,528 | 56,236* | 11,944* | 12,405 |
| C017 | Mul | 0 | 10,241 | 10,242 | 18,626 | 62,181 | 76,278 | 14,870 | 12,448* |
| C019 | RMSNorm | 0 | 2,064 | 2,064 | 3,152 | 11,099 | 22,526 | 6,993 | 6,945 |
| C023 | Softmax | 0 | 1,024 | 1,024 | 2,432 | 6,849 | 23,439 | 18,698 | 18,450 |
| C025 | Transpose 0213 | 0 | 8,192 | 8,192 | 14,464 | 49,344 | 448,268 | 85,243 | 84,283 |
| C028 | Transpose 0132 | 0 | 8,192 | 8,192 | 10,604 | 39,777 | 59,958 | 17,557 | 14,085 |
| C031 | RoPE | 0 | 2,560 | 2,560 | 3,142 | 10,672 | 23,554 | 4,900 | 4,852 |

有符号相对误差定义：

$$
e=100\%\times\frac{T_{\mathrm{sim}}-T_{\mathrm{RTL}}}{T_{\mathrm{RTL}}}
$$

| Case | 参考 RTL | spec_ideal 误差 | target_rtl 误差 | target - ideal |
|---|---|---:|---:|---:|
| C009 | 12/04 | -2.0% | +71.3% | +513,998c |
| C011 | 12/04 | -4.0% | +96.8% | +53,496c |
| C014 | 12/04 | -25.2% | +226.7% | +31,248c |
| C017 | 11/25 d2（80-SL） | +25.3% | +318.2% | +43,555c |
| C019 | 12/04（驻留不同） | -54.6% | +59.8% | +7,947c |
| C023 | 12/04 | -86.8% | -62.9% | +4,417c |
| C025 | 12/04 | -82.8% | -41.5% | +34,880c |
| C028 | 12/04 | -24.7% | +182.4% | +29,173c |
| C031 | 12/04（驻留不同） | -35.2% | +120.0% | +7,530c |

C017 如果不作口径修正而直接比较 12/04，ideal/target 分别为 +49.6%/+399.5%；这些数值只展示原始表中的跨切分差异，不作为模型精度指标。

从这组数据不能合理计算一个代表生产 TarSim 普遍精度的 MAPE（混入不同口径、不同硬件代际与驻留工作量）。可以确认的是：target 所引入的策略使所有算子更慢，却在 7 个案例中扩大了绝对误差；Softmax 与 Transpose 0213 仍显著低估。C009/C011 的 ideal 总周期接近不等于内部行为正确。

## 7.3 误差来源如何区分

| 类别 | 代表性表现 | 证据强度 |
|---|---|---|
| 比较对象不一致 | C017 重切分、旧 v8 GEMM、计时窗口 | 报告已核对版本和 Descriptor |
| 执行工作量不一致 | C019/C031 驻留跳过 vs OPT5 关闭 | 同二进制实际读字节不同 |
| 目标配置/行为过时 | Store 信用、handoff、双 OUT 关闭、DMA 合并缺失 | 源码、历史优化日志、阶段证据 |
| 计算流抽象不足或错误 | C017 行排空与标量伪重读；C023 串行 max；C019 半宽 URN | 同描述符历史 RTL 事件及源码 |
| 固定控制开销缺失 | C025 微 Job 派发；启动与 CSR | 历史阶段 Trace、聚合计数 |
| 阵列波前与重叠缺失 | C014 小 K、C009 稳态结构差异 | 聚合证据与旧 v8 波形支持；缺同代 v9 逐拍 |
| 动态反馈缺失 | `dma_pair_waiting` 反向抑制 IWO | RTL 规则、历史 P9/P10、隔离 PoC 支持 |

以上原因会耦合并发生异号抵消，不应把各项模型阶段差值直接相加得到精确端到端归因。尤其 C023 计算不足与慢 Store、C031 内部流慢与启动缺失均可互相抵消。

## 7.4 FastDMA 参数消融：正向误差消除后暴露其他问题

R2 在不改生产代码的情况下，固定 WorkPlanIR，使用现有参数接口试验 `FastDMA`（报告记法 `handoff=0, credit=1, vmem_rd_rsp=1`；`credit=1` 为报告原始简写，未附完整参数键和值，不能据此认定物理在途信用数量已改变），另测试关闭预取 `NoPF`。下表保留报告原始结果。

| Case | 参考 RTL | 默认 target（误差） | FastDMA（误差） | NoPF 相对默认周期变化 |
|---|---:|---:|---:|---:|
| C011 | 53,059 | 104,443 (+96.8%) | 57,507 (+8.4%) | −798 |
| C014 | 12,405 | 40,528 (+226.7%) | 9,541 (−23.1%) | +192 |
| C017 | 14,870 | 62,181 (+318.2%) | 26,470 (+78.0%) | +7,663 |
| C019 | 6,945 | 11,099 (+59.8%) | 3,940 (−43.3%) | +959 |
| C023 | 18,450 | 6,849 (−62.9%) | 3,210 (−82.6%) | +579 |
| C025 | 84,283 | 49,344 (−41.5%) | 20,736 (−75.4%) | +5,952 |
| C028 | 14,085 | 39,777 (+182.4%) | 11,090 (−21.3%) | +3,815 |
| C031 | 4,852 | 10,672 (+120.0%) | 3,482 (−28.2%) | +953 |

FastDMA 同时改变多项参数，不是单因素实验，也不代表精确实现了新版 DMA。C009 未提供本次消融数据。结果说明 DMA 参数不是唯一问题；在 C023/C025 中，改善模拟的 DMA 服务反而使端到端误差扩大，暴露原有计算/控制低估。R1 提出的「修复可消除 80%–90% 误差」尚无支持这一量级的完整实验。

## 7.5 RTL 接口锚点与诊断方法

对齐前首先统一：RTL 提交与开关、Descriptor SHA、实际搬运字节和操作数布局、绑定硬件/时钟域及计时窗口。然后按 Core、SL、Job、Plane、Tile/Beat 序号匹配事务。若一个模拟事件与 RTL 信号不是同一语义，应保留两者并解释中间阶段，而非强行对齐。

| 锚点 | TarSim 侧 | RTL 侧候选事件 | 诊断价值 |
|---|---|---|---|
| A1 Entry 接收 | `entry_accepted` | `DSE_POLICY/task_begin`、`ctrl.cmd_accept` | 前端/启动与任务起点 |
| A2 DMA 获准 | `plane_granted` | `DSE_DMA/accept`、AGU ownership | 请求提交 vs 实际占有共享资源 |
| A3 DDR 数据交付 | `DDR/load`、`DDR/store` | AXI R/W/B `valid && ready`、LAST | 有效 beat、段间气泡、响应 |
| A4 VMEM DMA 提交 | `VMEM/load/store`、`load_retired` | local AXI W/B、`DSE_DMA_SEG/write_done` | 缓冲排空与物理写入，不能混为同一边沿 |
| A5 Compute 发射 | `compute_issued` | `execute_accept`、`tmu_start` | 派发、CSR、实际开始的差异 |
| A6 输入消费 | `TMU/*_stream`、VPU/MXU issue | ACT/WGT `dvld && drdy` | 供数、配对与流式吞吐 |
| A7 输出交付 | `compute_output` | `vpu.out_req.valid && ready`、`mxu_out_valid && ready` | 结果握手；若需区分内部产生须额外记录 valid/生成事件 |
| A8 输出写回/Job 退休 | `output_committed`、Job 完成 | OUT 写握手、`tmu_done`、`execute_result` | BSE、写回、退休各自的边界 |
| A9 Buffer 释放/Store 退休 | `input_slot_released`、`output_slot_released`、`store_retired` | `DSE_SCHED/*_release`、`dma_store_b_ok`、`dma_result` | Ping-Pong、早释放、后续阶段准入 |
| D1 按需：Bank 仲裁 | `VMEM.Bank/*`、`iwo_priority` | S1 candidates/pick、S2 grant | DMA 反向抑制与同 Pair 冲突 |
| D2 按需：读请求与返回 | `VMEM/*_act/wgt`、`TMU/*_ready` | `rd_vld && rdy`、`rt_vld && rdy` | 分开接受、授权、返回、消费 |
| D3 按需：Controller 开销 | `plan_build/tmu_csr/dma_csr` | `builder_busy`、`perf_*`、`DSE_SCHED` | 控制开销是暴露还是被隐藏 |
| D4 按需：DDR AR 交接 | DDR 段气泡 | `ar_owner_q`、`dma_ar_turn`、AR 握手 | 区分上游无请求与 BFM 阻塞 |

`valid` 表示结果或请求可用，不表示已被接受；`valid && ready` 才是握手。Bank 候选未获选不能自动等价为 DMA 抑制，需结合具体 `elig`、suppression、其他 IWO 竞争及流水阶段判断。局部抑制还须沿 FIFO、计算握手与关键路径追踪才能定量归因。

当前 `STANDARD_PROBES` 据报告已覆盖大部分 VMEM 仲裁边沿，但尚缺顶层 DDR 切换状态、双 OUT 槽位与 Store 早释放状态、RegBus 地址/数据以及 TMU 精确 FIFO 水位。`mul01-1204` 八个算子没有完整 `capture.sqlite`，不能声称已经完成最新 v9 多核逐拍对齐。

---

# 8. 仿真器自身效率、压缩与工程成本

## 8.1 实际运行规模及耗时

R2 的轻量剖析以冻结 WorkPlanIR、`detailed_probe=False`、双策略合计运行统计。`cache=T/F` 表示预报缓存打开/关闭；全局事件与 `ModAdv` 是模拟器工作计数，不是物理硬件忙碌周期。

| Case | SL / Seg | Cache 开/关耗时（ms，另标 m 为分钟） | target 周期 | 全局事件（双策略） | ModAdv（开/关） |
|---|---|---|---|---|---|
| **C009** | 128 / 344k | **41,265 / 40,229** | 1,201,281 | 5,017 | 1.38M / 2.05M |
| **C011** | 80 / 28k | 1,385 / 2,760 | 104,443 | 3,107 | 131k / 337k |
| **C014** | 64 / 3.9k | 240 / 485 | 40,528 | 2,616 | 15.5k / 64.6k |
| **C017** | 80 / 5.1k | 508 / 540 | 62,181 | 3,136 | 46.5k / 52.6k |
| **C019** | 8 / 65 | 65 / 71 | 11,099 | 328 | 2.8k / 3.8k |
| **C023** | 4 / 132 | 24 / 30 | 6,849 | 162 | 2.2k / 4.5k |
| **C025** | 32 / 2.2k | 462 / 504 | 49,344 | 11,110 | 39.8k / 55.9k |
| **C028** | 8 / 1.0k | 182 / 258 | 39,777 | 309 | 21.9k / 43.4k |
| **C031** | 8 / 152 | **526 / 585** | 10,672 | 328 | 12.6k / 13.5k |
| **SDPA** | 148 / 10.8k | 812 / 1,147 | 110,729 | 6,637 | 86.2k / 168.0k |
| **PLE** | 493 / 53.4k | 6,486 / 6,559 | 366,595 | 22,896 | 353.6k / 605.3k |
| **FFN / L5 / SD3.5** (`m2.md`) | 1k / 2.4k / 145k | **6.4m / 9.9m / 131m** | 9.3M / 13.2M / 209M | 45k / 107k / 8.0M | 13M / 18.5M / 167M |

| Case | Job 请求/命中 | DMA 预报/命中 | refresh / join | 关闭压缩后的推进量与耗时 |
|---|---|---|---|---|
| **C009** | 256 / 248 | 516 / 132 | **0 / 0** | SL0 MXU: `1,286→12,266` (**9.5×**); DMA 主导总耗时 |
| **C011** | 160 / 152 | 324 / 35 | **0 / 0** | `191.0k→191.7k` (**1.00×**), `2.76s→2.85s` (**1.03×**) |
| **C014** | 128 / 112 | 288 / 161 | **0 / 0** | `43.3k→43.3k` (**1.00×**), `381→386 ms` (**1.01×**) |
| **C017** | 160 / 0 | 322 / 32 | **0 / 0** | `37.4k→63.1k` (**1.69×**), `424→1,014 ms` (**2.39×**) |
| **C019** | 16 / 0 | 34 / 14 | **0 / 0** | `2.3k→8.7k` (**3.70×**), `58→151 ms` (**2.62×**) |
| **C023** | 8 / 0 | 16 / 6 | **0 / 0** | `3.4k→3.4k` (**1.00×**), `29→29 ms` (**1.00×**) |
| **C025** | 64 / 0 | 2,112 / 56 | **0 / 0** | —（无重复行/K 步） |
| **C028** | 16 / 0 | 32 / 14 | **0 / 0** | `30.5k→32.4k` (**1.06×**), `258→263 ms` (**1.02×**) |
| **C031** | **28** / 0 | **87** / 12 | **0 / 14** | `8.4k→14.3k` (**1.71×**), `477→672 ms` (**1.41×**) |
| **SDPA** | 296 / 124 | 768 / 233 | **0 / 0** | `108.6k→111.5k` (**1.03×**), `1.14→1.17 s` (**1.02×**) |
| **PLE** | 986 / 160 | 2,626 / 675 | **0 / 0** | — |
| **FFN / L5 / SD3.5** (`m2.md`) | — | — | — | RSS 峰值 `1.0 / 1.4 / 15.6 GiB` |


表末 FFN/L5/SD3.5 来自 `m2.md` 的历史原尺寸全流程记录，并非与单算子剖析完全相同运行条件；耗时中 `m` 指分钟。对应内存 RSS 峰值约 1.0/1.4/15.6 GiB，SD3.5 约 131 分钟。C009 约 41 秒，不能满足毫秒级候选打分。

## 8.2 主要 CPU 热点

C011 的 `cProfile` 报告：

| 热点 | CPU 时间占比 | 原因 |
|---|---:|---|
| `channel.replay_flow` | 59% | 大量短段 WGT，单段内重复状态折叠失效；有活动 VMEM 日历时缓存受限 |
| `narrow_grants.py:_count_before` | 17% | 为窄端口仲裁尾态重建而扫描历史授权（约 149 万次扫描调用） |
| 其他 | 24% | 段展开重复、VMEM 窗口线性查询、宏观事件及其他处理 |

热点随 Workload 变化。C009 MXU 请求 256 次、命中 248 次（96.9%），但开缓存 41.265s、关缓存 40.229s；这组测量表明计算预报不是该例唯一主瓶颈，不能断言缓存普遍负收益。C011 缓存明显有效（1.385s vs 2.760s）。

## 8.3 压缩与重算的真实收益及代价

- VPU 重复行（C017/C019）关闭压缩后约慢 2.39×/2.62×，C009 SL0 MXU 推进数约增 9.5×；这些数据表明稳定重复行为的压缩值得保留其思想。
- C011/C014/C028/SDPA 的整体压缩耗时收益较小（约 1.01–1.03×）。短 Segment 密集行为不能靠单段内部压缩解决。
- 11 个负载 × 两条策略中 `DMA.refresh=0`。这与当前执行策略限制并发有关；不能仅据这一结果删除重算能力。未来开放双 OUT 或改变预取后，事件关系可能不同。
- C031 仅 8 SL，14 次 `_join` 导致 87 次 DMA、28 次 VPU 预报（报告以 34 Plane、16 Job 基数折算约 2.56×/1.75×）。这说明双向竞争经整段重放表达时具有额外求解成本。

当前复杂度来自两部分：硬件所必需的运行时状态，以及为提前预报、发布与修订维护的影子状态。后一部分并非每项都没有价值，但需要根据实际触发场景、运行速度及因果保真收益判断。

---

# 9. 建模取舍、可信度与当前能力边界

## 9.1 为什么 TarSim 不做 RTL 级全量仿真

三轮报告揭示的核心建模原则是：抽象的目的不是删除所有模块内部状态，而是删除那些对选定性能问题没有额外解释能力的状态。计算数值、PE/ALU 内部数据通路和 SRAM 单元可以不模拟，但数据供给、依赖、可消费/可产出能力及资源释放语义不能因此消失。

如果 TMU 稳定向 VPU 提供 32 B/cycle，且 VPU 处理能力与输出接口均不构成瓶颈，稳定流吞吐可以由 TMU 限制。在计算能力为 Rcompute、输入输出速率为 Rin、Rout 的理想完全重叠条件下：

$$
R_{\mathrm{steady}}=\min(R_{\mathrm{in}},R_{\mathrm{compute}},R_{\mathrm{out}})
$$

速率需统一到相同工作量单位（例如向量或等效输入字节）。这个公式只描述稳定态，不能直接代替整 Job 完成时间；归约屏障、启动/排空、在途队列、输出背压和阶段重叠条件可能改变结果。C017、C023、C014 正好对应流式、归约和矩阵阵列三种不同的约束类型。

## 9.2 当前模型已具备的优势

| 机制 | 价值及证据 |
|---|---|
| WorkPlanIR 无数值契约 | 用物理地址、几何与依赖描述执行，不承担数值功能模拟；便于编译与性能分析解耦 |
| 宏观稀疏事件钟 | 不把全部 Beat 暴露为全局事件；Entry/SL/Plane/Job 生命周期明确 |
| 解析下界 | 低成本定位工作量与计划限制；内部数值门禁有助于发现部分不合理结果 |
| Whole-Plane 共享 AGU | 有真实硬件结构依据，保留双核共享搬运资源竞争 |
| 局部流控 | 已有 FIFO、Credit、输入输出槽、返回与背压概念，而非仅总延迟 |
| Bank 与地址布局 | 保留宽窄端口结构和地址相位，可表达部分 Bank 竞争 |
| 仿射压缩 | 在已测重复行、K-step 场景下显著减少求解工作量 |
| CSM 与 BSE | 有界序列信用、封页及释放粒度具有实际硬件语义 |
| Trace 输出 | 能记录资源区间及里程碑，支撑后续接口时序诊断 |

这些能力表明无需从零构建新的性能仿真器。当前问题更集中于局部模型的时序契约、版本差异、动态耦合边界以及仿真效率。

## 9.3 当前缺失分类

| 问题性质 | 具体内容 | 是否需要更细内部仿真 |
|---|---|---|
| **过时配置/策略** | Store 信用、handoff、OUT 间隔、双 OUT 关闭、初始 ControllerTiming | 多数先统一现役配置与行为，不意味着增加 RTL 级细节 |
| **工作量投影差异** | OPT5 驻留、标量 replay、aux/Desc Fetch、连续源/目的合并 | 需要恢复真实工作量与边界，而非仅调延迟 |
| **错误的串行化** | VPU 行排空、部分 K-step 与微 Job 折叠/重叠不足 | 优先保留真实流式依赖和资源生命周期 |
| **算子时序约束不足** | Softmax MAX、RMSNorm URN、MXU 波前、TMU 微 Job 启动排空 | 用 Pass/阶段参数、依赖、槽位与输出队列表达 |
| **跨模块反馈缺失** | VMEM `dma_pair_waiting`、部分四路竞争的计算重放 | 需要运行时耦合；仅修固定参数无法普遍表达 |
| **观测缺口** | 最新 v9 GEMM 波形、双 OUT 槽、RegBus、DDR 切换、精确 FIFO 水位 | 先针对关键假设补充必要锚点 |
| **软件复杂度与效率** | 历史日历、尾态重建、重复预报、缓存失效、短段密集展开 | 考虑更简单的执行机制，但须同语义验证速度与精度 |

## 9.4 候选最小充分状态：保留什么，为什么

以下是根据 R1/R2 的源码与 RTL 证据及 R3 的部分原型实验得到的候选抽象边界。它是用于理解现有模型和判断未来简化的参考，不是已经通过全算子验证的规格。

| 对象 | 为预测外部时序应保留的状态 | 可以省略或等效的细节 | 适用边界/证据 |
|---|---|---|---|
| DDR | 通道能力、方向、响应、在途限制与队列条件 | 当前理想 BFM 下物理 DRAM Bank/Row 时序 | 对 BFM 合理；真实 SoC 尚未验证 |
| DMA | Plane 所有权、段与地址几何、进度、有效 FIFO/信用、源/目的退休边界 | 数据值、正常路径以外的错误 FSM；部分队列可等效 | 大 Burst 稳态可能等效；尾排空与短段/写组边界须检验 |
| VMEM | 8 Bank/4 Pair 映射、仲裁游标、eligible/suppress、槽位 | SRAM bit；在线机制可不需要历史未来占空窗口 | 双向规则有 RTL/PoC 支持；复杂竞争须验证 |
| TMU | 读接受/返回/消费、有效在途容量、输入输出缓冲、标量复用、启动排空 | AGU 逐寄存器值；不影响行为的内部队列 | 信用足够时可等效速率，但须考虑返回阻塞与满空 |
| VPU 流式 | II、L、端口需求、连续消费/生产、标量复用、背压 | ALU/Lane 数值及内部流水级 | Mul 有跨宽度/地址的样本外支持 |
| VPU 归约 | 各 Pass 异构 II/L、LocalBuffer 屏障、LUT/归约开销 | 比较器、加法树数值与内部电路 | C023/C019 有历史阶段证据；尚无独立 PoC 验证 |
| MXU | WGT/ACT 配对、波前/传播、跨步重叠、双累加器槽、Bank 需求 | PE 数值运算、Skew 寄存器内容 | 旧 v8 波形支持方向；最新 v9 样本不足 |
| BSE | release_window、页容量、封页及整页释放 | 逐元素转置内容 | `bypass`/`transpose_wc` 有历史实证 |
| Controller | 预取、别名、槽位、派发与前端/微 Job 开销、退休 | CSR 具体数值（若不影响跳写/时序）、CRC 电路 | 需正确表达可见时序；跨核 RegBus 争用未量化 |
| CSM | 有向边序列差、15 信用及依赖解除 | 信号线级实现 | Entry 级同步图；全网验证不足 |

### 如何判断一项状态是否值得保留

1. 是否改变可观测的接口请求、授权、数据交付或资源释放？
2. 在改变 Mapping、FIFO 深度、DMA 速度或并发条件时，是否可能改变关键路径或性能排序？
3. 能否用更简单的等效容量、吞吐、延迟或依赖表达相同作用？

例如 $RTT \le C\cdot II$ 在无阻塞、稳定发射条件下意味着信用窗口足以支撑端口速率，此时可以不逐拍模拟信用消耗。但动态等待或回收受阻会改变有效 RTT，不能无条件省略信用状态。多级 FIFO 也不是简单相加容量即可保证等价，因为单级满空、在途回收和尾部排空会影响不同资源的释放时间。

## 9.5 哪些结论当前不能成立

- **全算子周期精确：** L3 报告尚无 `rtl_stage_aligned` Profile；当前大量比较仍有时序语义差距。
- **下界通过即因果正确：** 该内部不等式只说明数值关系成立，不能证明没有漏项。
- **BarrierIsland 为 0 即无冲突遗漏：** 未建模的硬件行为不会产生对应告警。
- **仿射折叠完全无损：** 已测试时序指标一致，但详细观测与计数有损；未证明所有状态等价。
- **Whole-Plane 锁与 RTL 完全一致：** AGU 独占有依据；同通道交接与早释放尚有差异。
- **修复几个问题即可消除 80%–90% 误差：** R2 的消融已揭露残差，缺完整同口径实验。
- **单核 Mul 成功即证明多核全算子有效：** R3 的结论只覆盖测试域，不能代替 C014/C009、归约与整网验证。

---

# 10. 第三轮隔离原型：数据流机制的实验验证

本章不是生产 TarSim 实现说明。R3 在 `poc/run_poc_experiments.py` 中构建隔离原型，输出 `poc/results.json`，未修改 `src/TarSim/tar_sim/`。本文保留原型的实现方法、实验条件、结果及反例，因为它们直接支持对当前建模取舍的理解。

## 10.1 原型对象与时序规则

```mermaid
flowchart LR
    D[LiveDmaActor: segment / FIFO / credit] -->|proposal| A[LiveVmemArbiter: 8 Bank / 4 Pair]
    V[LiveVpuActor: ACT/WGT/OUT / II / L] -->|proposal| A
    A -->|grants| D
    A -->|grants| V
    E[LiveDataflowEngine: step / safe jump] -. 时钟与外部事件 .-> D
    E -. 时钟与外部事件 .-> V
```

原型遵循「当前状态提出请求 → 现场仲裁 → 按授权推进 → 更新同一状态」。`LiveVmemArbiter` 维护宽窄游标及读写 suppress；`LiveDmaActor` 维护段进度、FIFO、在途/信用；`LiveVpuActor` 维护 ACT/WGT 返回队列、标量复用、计算 II/L 和 OUT 队列。无需提前生成整 Job 的固定未来资源日历。

| 可复用现有实现 | 需要重新表达或改造的实现 |
|---|---|
| WorkPlanIR、DmaPlaneSpec、BoundHardwareModel、TargetImplementation | `channel.replay_flow`、`VpuUnit`、`replay_vector_pass` 多为一次性阻塞式求解，缺增量推进边界 |
| BankArbiter、BankRequest 与容量常量 | `VmemUnit` 历史/未来日历、`DmaBankSchedule`、`refresh/_join` 的并发路径 |

报告的隔离原型约 863 行非空核心代码，加实验驱动约 447 行。这个数字仅描述 PoC 规模，不证明集成后的生产代码一定更少或更简单。

## 10.2 实验 A：先保持旧语义，再引入真实双向竞争

开启 `tarsim_iwo_first` 与 `row_drain=True`，重现旧 TarSim 的行为，与生产 `simulate()` 的 C017 SL0 Compute + SL1 Prefetch 局部结果比较：

| 策略 | SL0 Compute（旧/PoC） | SL1 Load（旧/PoC） | IWO 等待（旧/PoC） |
|---|---:|---:|---:|
| spec_ideal | 168 / 168 | 78 / 78 | 14 / 14 |
| target_rtl | 264 / 264 | 101 / 101 | 4 / 4 |

这说明在两个局部场景的已比对指标上，新推进方式能重现旧语义。它不是整网逐拍等价证明，也不意味着旧模型本身准确。

接下来测试 64 向量流式 Mul（`read_lat=4, vpu_lat=4, out_int=1`）的合成竞争工况：

| 场景 | VPU 退休 | DMA 退休 | DPW 抑制拍 | 计算饥饿/OUT 反压 |
|---|---:|---:|---:|---:|
| 无竞争 | 74 | — | 0 | 0 / 0 |
| 不同 Pair，单向/双向 | 74 / 74 | 67 / 67 | 0 | 0 / 0 |
| 同 Pair，旧 IWO 优先 | 74 | 128 | 0 | 0 / 0 |
| 同 Pair，RTL 保守写规则 | 135 | 128 | 61 | 61 / 0 |
| 同 Pair，P9 激进写规则 | 138 | 67 | 64 | 64 / 0 |
| FIFO 吸收：II=2，t=20 注入 4-beat DMA | 137（与该配置基线相同） | 25 | 4 | 0 / 0 |
| OUT 反压：OUT FIFO=8，DMA 占 OUT Pair | 138（基线 74） | 75 | 64 | 0 / 58 |

这些是隔离模型结果，不是六组新增 RTL 实测。其价值是展示反向抑制如何传递到真实计算消费或输出背压，以及为什么局部竞争并不总会推迟退休。

## 10.3 实验 B：安全区间跳跃

逐拍推进作为原型的内部参考，跳跃只在已知状态可稳定演化且不跨下一外部事件、段/Job 尾、FIFO/信用边界或新的 Bank 竞争时启用。当前无冲突只是必要条件之一，不能保证未来整个 Job 无冲突。

```text
Cycle 100: DMA 稳定运行
             |--------- 可安全批量推进 ---------|
Cycle 130: 新 Compute 请求到达，重新仲裁
             |--- 按当前状态推进竞争区间 ---|
竞争结束:    再次判断是否可批量推进
```

| 测试 | 总周期 | 逐拍步数 → 跳跃步数 | 跳过拍数 | 已比对边沿/状态 |
|---|---:|---:|---:|---|
| B1 长 VPU 512v | 522 | 522 → 22 | 500 | 一致 |
| B2 长 DMA 1024b | 1026 | 1026 → 6 | 1020 | 一致 |
| B3 VPU 执行中 t=150 注入 DMA | 586 | 586 → 162 | 424 | 一致 |
| B4 DMA 执行中 t=200 注入 VPU | 566 | 566 → 225 | 341 | 一致 |
| B5 跳跃→竞争→恢复跳跃 | 538 | 538 → 121 | 417 | 一致 |

原型初版曾因跳过 `first_out` 里程碑而失败，修复后五个场景通过。说明关闭跳跃的逐拍执行可作为低成本内部对照，但它也只证明原型定义和测试覆盖范围内的等价性。实际 EventKernel 集成后的外部唤醒边界仍需验证。

## 10.4 实验 C：流式计算节点的 RTL 样本外预测

以 C017 80-SL 中最后一个无预取 SL79（32 vectors）为主要标定样本，结合既有 TMU 响应测量，固定七项参数：

| 参数 | 值（cycles） | 含义 |
|---|---:|---|
| `read_lat` | 6 | 读响应延迟 |
| `vpu_ii` | 1 | 计算输入发射间隔 |
| `vpu_lat` | 4 | 计算流水延迟 |
| `out_int` | 1 | 输出接口间隔 |
| `startup` | 10 | 启动开销 |
| `out_commit` | 2 | 输出提交相关延迟 |
| `drain` | 3 | 尾部排空 |

加上标量 `replay_word`、有限缓冲及动态仲裁，固定参数不再调节，比较其他 SL、8 倍块宽（256 vectors）、不同 OUT 地址与 DMA 写策略。以下为报告原始预测值与 RTL 参考值；流窗是局部活动跨度，整 Job 包含启动/排空。

| 样本 | 类型 | 流窗 预测/RTL | 整 Job 预测/RTL | Job 相对误差 |
|---|---|---:|---:|---:|
| C017 SL79（32v，无预取） | 标定 | 32/32 | 60/58 | +3.4% |
| C017 SL0–78（并发预取） | 样本外 | 43/42 | 72/68 | +5.9% |
| P8 Tile9（256v，OUT@0x8080，无预取） | 样本外 | 257/256 | 284/288 | −1.4% |
| P8 Tile1–8（同地址，并发预取） | 样本外 | 314/307 | 342/344 | −0.6% |
| P5 Tile9（OUT@0x8000，同 Pair，无预取） | 样本外 | 417/400 | 444/432 | +2.8% |
| P5 Tile1–8（同 Pair，并发预取） | 样本外 | 596/616 | 623/648 | −3.9% |
| P9 Tile8（激进 DMA 写早弹出） | 样本外 | 340/315 | 367/352 | +4.3% |

六组样本外 Job 周期误差范围约 −3.9% 至 +5.9%，按组等权平均绝对误差约 3.12%（按表中原始周期计算；若用已四舍五入的误差百分比计算则约 3.15%；不是全 SL 加权或全网 MAPE）。P9 局部流窗误差仍达 +7.9%。R2 的 C017 SL0 ACT 窗口为 43c，而 R3 在上述聚合样本外对照表采用 42c；两者观测区间/聚合细节未在材料中完整说明，分别保留，不强行合并。

此实验支持：对于已测试流式 Mul，无需模拟 VPU 内部数值流水线即可较好预测不同切分、Bank Mapping 和竞争条件的 Job 时间，并能预测 P9 相较 P8 的局部 execute 变慢与 Load 提前的方向。但「样本外」仅指未参与参数确定的历史案例，并非未知未来负载或盲测全部算子；没有独立验证 Softmax、GEMM、RoPE 或多核整网。

## 10.5 补充性能基准：不同推进机制的墙钟速度

A 为生产 TarSim 对应局部路径，B 为原型逐拍动态推进，C 为同一原型启用安全跳跃。以下为 Python 中位耗时（ms），不是硬件 Cycle。前三项关闭旧 `_flow_cache`，工作量、硬件语义及观测口径一致；第四项的硬件语义不同，不能视为公平加速比较。

| 基准 | 硬件周期 A/B/C | 推进步 A/B/C | 耗时 A/B/C（ms） | 结论 |
|---|---|---|---|---|
| 短流 DMA（32×2b） | 66/66/66 | 66/66/66 | 0.426/0.827/0.857 | 短段跳跃无收益 |
| 长流 DMA（64×64b） | 4098/4098/4098 | 322/4098/258 | 2.842/52.320/3.791 | C 对 B 约 13.8×，仍略慢于 A |
| 短段密集（2560×2b） | 5122/5122/5122 | 5122/5122/5122 | 35.382/67.318/70.103 | C 对 A 慢约 1.98×，跳过 0 拍 |
| C017 竞争重叠 | 264/72/72 | 160/86/86 | 1.761/1.535/1.510 | A 与 B/C 的语义不同，不作速度优劣结论 |
| 长流 VPU（2048v） | —/2075/2075 | —/2070/27 | —/29.857/0.824 | C 对 B 约 36.2× |

实验揭示了两个重要事实：动态推进有利于表达竞争反馈，但不能自然解决短段密集访问的 Python 运行开销；稳定长流的批量推进可以显著节省模拟工作量，但跨段解析快路径还没有实际原型数据。不能把上述局部加速倍数外推至 C009、FFN 或 SD3.5 整网。

## 10.6 对研究假设的结论

| 假设 | 现有证据支持的范围 |
|---|---|
| H1 在线推进可表达双向竞争并避免整段重放 | 单核 Mul 原型已给出支持；多 Actor/多核、RoPE 尚未完整集成验证 |
| H2 安全跳跃兼顾效率与时序 | 五类内部对照及长流性能支持；短段密集反例推翻普遍优势 |
| H3 可复用现有框架 | IR/配置/仲裁数据结构在原型中复用；Controller、EventKernel 交接尚未生产验证 |
| H4 计算节点可使用最小充分时序状态 | 流式 Mul 的六组样本外支持；多 Pass 及 GEMM 未证明 |

---

# 11. 后续演进展望（非当前实现）

三轮研究已足以确定下一阶段的候选路线，不需要再次开展大范围源码调研。仍需以实际集成和同版本 RTL 为验收依据，而不是将研究原型直接视为生产实现。

## 11.1 推荐方向：保留宏观框架，改进局部竞争域

| 路线 | 主要收益与风险 |
|---|---|
| 保留现有预报日历，仅修参数和算子 | 改动小；可解决大量已知版本和局部错误，但反向反馈仍需解决 |
| **保留 WorkPlanIR / EventKernel / Controller 主体，局部采用在线数据流与解析推进** | 有单核原型和样本外证据；需验证局部状态与全局事件边界，避免双套模型 |
| 全局重构成统一细粒度数据流 | 可以研究，但短段密集性能反例及集成范围较大，目前缺乏必要性证据 |

推荐第二条作为渐进路线，不意味着必须保留每一个现有接口，也不意味着局部 Actor 原型可以原封不动地投产。

关键原则是**统一硬件语义与同一运行时状态**。所谓解析快路径应当是对状态转移的批量求解，而不是一套不同的硬件模型。外部新事件到达时，FIFO、Credit、地址游标、占用和关键里程碑必须已经推进至对应时刻，随后自然进入动态竞争。若不能证明某段等价，就使用普通推进；不要求开发复杂通用 Actor 框架或 DSL。

```mermaid
flowchart TD
    P[WorkPlanIR / Hardware Contract] --> E[Global EventKernel / Controller / DMA ownership / CSM]
    E --> S[Local execution state: FIFO / Credit / Cursor / Pipeline / Ownership]
    S --> Q{当前状态可安全批量推进?}
    Q -->|是| F[Analytical / batched transition]
    Q -->|否| D[Dynamic grant / step]
    F --> U[Update the same state and milestones]
    D --> U
    U --> S
    U -. 可观测事件 / 完成 .-> E
```

*图 11-1：候选机制原则图，非当前生产架构，也不要求按图引入新的接口类。*

## 11.2 最小开发与验证顺序

1. **先建立可复现的现役 RTL 对照：** 使用 `00492f42 + d2` 补采同 v9 C014 的 `capture.sqlite`，确认共享 DMA、Bank 反向抑制及 MXU 启动/排空边界；C017 使用同切分工作量。
2. **完成单核闭环：** 将 Mul + DMA + VMEM 的局部在线机制接入现有 Controller 与 EventKernel，先验证发射、状态接续、资源释放、最后写回和关键 Trace，再逐步修正已知过时策略。
3. **验证双核共享 DMA：** 以 C014/C011/C009 检验所有权、AGU 交接、OUT 生命周期、计算波前及跨核竞争顺序。不要仅通过端到端误差拟合。
4. **针对真实热点优化：** 测试短段密集 DMA 的跨段批量求解是否可行；保留同一状态语义，实际测量墙钟、内存与模拟指标。
5. **按需扩展算子并收敛：** Softmax/RMSNorm 的 Pass 级 II 与依赖、RoPE 的配对和 PARAM、Transpose 微 Job 控制。覆盖相应场景后再删除旧日历/重放及冗余实现。

采用小步、可对照的方式，不同时修改多项假设使误差来源不可分辨。验收应至少覆盖同一工作量、关键接口时序、竞争反馈、设计趋势和实际仿真开销。暂不以「所有算子统一 10%」或「整网达到某倍加速」作为已经成立的承诺。

## 11.3 面向两个使用目标

未来 TarSched 快速评估与 TarSim 高保真分析可以共享 WorkPlanIR、硬件规格、计算公式及一致的时序语义，在不同运行粒度或允许的近似条件下执行。前者重点验证搜索排序、候选筛选成本，后者重点验证接口因果与 RTL 对齐。是否需要独立快速入口、哪些约束可关闭，应由实际需求与实验决定，暂不新建多套仿真框架。

---

# 附录 A. 源码导航

以下为三轮报告中出现的定位信息（相对于 `src/TarSim/tar_sim/`，个别文件采用报告简称）。行号属于报告审计时的代码快照，应以实际 checkout 为准。

| 想了解的问题 | 主要源码/函数 |
|---|---|
| 模拟器入口与双策略 | `simulation.py:32–59,121–144`，`simulate()` |
| Descriptor 前端/驻留及标量投影 | `frontends/descriptor_v9.py:_admit_native_case`，约 244、283–285、306–313；`frontends/_native_storage.py` |
| WorkPlanIR 与合法性 | `ir/work_plan.py:467–506`，`validate_plan` |
| 解析下界 | `bounds/analytical.py:27–57`，`calculate_bounds` |
| 局部时序请求 | `kernel/requests.py:35–59`，`PhaseResourceRequest` |
| 事件时钟与撤销 | `kernel/event_loop.py`，`Phase`、`EventKernel.cancel` |
| 集群协调与计算发布 | `hw_units/cluster.py:158,187–266,312,343,394`，`_grant_ready`、`_schedule_dma_retirement`、`_revise_parameter` |
| SL/Job 生命周期、预取 | `hw_units/controller.py`，`_lookahead`、`_load_blocker`、`_entry_alias_safe`、`_offer_job`；约 244、257 |
| DMA 预演/刷新/耦合 | `hw_units/shared_dma.py:132–308,343,511`，`_forecast`、`refresh`、`_join`、`DdrChannel` |
| DMA 流控及压缩 | `channel.py:231–287`，`replay_flow` |
| Bank 日历与仲裁尾态 | `vmem.py:181,185–487`、`bank.py`、`narrow_grants.py:_count_before` |
| TMU 与返回/输出队列 | `tmu.py`（约 78–80 为策略相关 OUT 间隔）、`gemm_transfer`、`read_joined` |
| VPU 行/Pass/反馈 | `vpu.py:155–228,310,329–458`、`vector_feedback.py:112–135` |
| MXU 步进与压缩 | `mxu.py:81–221`，`_bank_reduction`、`_forecasts` |
| Transpose 与 BSE | `transpose.py:45–110`、`bse.py`、`replay_bse` |
| 跨核同步 | `sync.py`，`CrossCoreSyncUnit` |
| 输出与统计 | `ir/result.py:104–131`、`report/attribution.py:154–174` |
| 硬件规格 | `inputs/hardware/tars/*.yaml`（仓库相对路径） |

RTL 侧定位可从 `external/tars-npu-ctrl/rtl/` 下的 `dma_top.sv`、`dma_agu.sv`、`dma_seg_pipeline.sv`、`vmem_arbitration.sv`、`vmem_axi_bridge.sv`、`dtu_*_path.sv`、`vpu_ctrl.sv`、`max_block.sv`、`urn_handshake.sv`、`mxu_ctrl.sv`、`mxu_top.sv`、`acc_top.sv`、`dtu_bse.sv`、`tars_sublayer_scheduler.sv` 与 `tars_csm.sv` 入手。报告中的 RTL 路径和符号以对应版本为准。

# 附录 B. 证据来源与使用说明

| 编号 | 用户提供的报告 | 对本文的主要贡献 |
|---|---|---|
| R1 | 《TarSim 性能建模机制、抽象取舍与 RTL 时序差异深度调研》 (`粘贴的文本 (1)(9).txt`) | 整体架构、IR、模块细节、现有执行、九组周期、RTL 差异与源码索引 |
| R2 | 《TarSim 性能建模抽象取舍、最小充分状态与 RTL 因果对齐专题补充报告》 (`粘贴的文本 (1)(10).txt`) | 修正证据口径、性能剖析、FastDMA/NoPF、压缩对照、反馈链及锚点 |
| R3 | 《TarSim 第三轮研究：数据流执行机制最小原型与架构路线裁决》 (`粘贴的文本 (1)(20261204-095432).txt`) | PoC 代码复用、动态竞争、安全跳跃、Mul 样本外、性能反例和路线建议 |

报告中引用的进一步证据位置：`external/tars-cases/tarsim_runs/runs/R06`–`R14`、`run.json`、`timeline.sqlite`、`rtl_perf_campaign_20261029`、`tars_rtl_premerge_20261125` 及相关 `capture.sqlite`、`.archa/topics/mul01-d2/` 的 P5/P8/P9/P10/P17/P20 日志、`.scratch/tarsim/validation/l3.md` 与 `m2.md`、`supplements/mul01-1204`、`poc/run_poc_experiments.py`、`poc/results.json`。这些是来源报告所指向的仓库路径，不是本文附带的原始实验文件。

本文主要按主题去重重组，而非逐字拼接报告。涉及后轮已明确纠正的判断，以后轮证据为准；内部不等式、仿射无损性、整网提速等无充分验证的结论按条件性表述。未引用外部新文献或新的项目数据，以免混淆当前实现与通用建模建议。

# 附录 C. 术语速查

| 术语 | 在 TarSim 中的含义 |
|---|---|
| Entry / Sublayer (SL) | 每核有序执行单元及其局部切分 |
| Plane | DMA 的一项逻辑搬运事务及其分段/beat 几何；当前共享 AGU 的所有权粒度 |
| Job / Micro Job | 某引擎的一项计算/重排任务；部分细任务在模型中以计数折叠 |
| Beat / Segment | 传输节拍与由地址几何、Burst/页规则划出的段 |
| II / L | 发射间隔 / 结果延迟；二者不可混淆 |
| FCU / Credit | 有界在途请求及流控额度 |
| IWO / PD | ACT/WGT/OUT 宽端口组与 PARAM/DMA 窄端口组 |
| DPW | `dma_pair_waiting`，真实 RTL 对同 Pair IWO 的 DMA 公平保护相关信号 |
| Forecast / Calendar | 局部预演产生的未来时序与资源占用窗口 |
| BarrierIsland | 当前局部竞争耦合不足的告警，不是实际硬件屏障 |
| BFM | Bus Functional Model；报告中的理想 DDR 环境 |
| DSE | Design Space Exploration；不仅要求绝对误差，还关心改变设计后趋势与排序 |
| PoC | 隔离概念验证，尚未集成到生产执行机制 |

**总结：TarSim 已具备面向执行计划的混合粒度数据流时序模型。它的主要价值来自无数值的计划表达、宏观事件驱动及局部资源/流控建模；当前限制集中于硬件版本差异、计算时序约束、局部竞争反馈与大规模仿真效率。应首先理解这些实现及证据边界，再决定如何演进。**
