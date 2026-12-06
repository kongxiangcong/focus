// Supplied TarSim passage, grouped by source heading for evidence navigation.
export const titles = ["全局整数事件钟", "一个 Sublayer 的生命周期", "仿真中的三类时间", "输出指标与统计语义"];
export const phases = [
  ["RELEASE","完成响应、释放资源所有权、DMA/计算退休、同步更新"],
  ["WAKEUP","唤醒被释放事件解除阻塞的 Controller 或依赖等待者"],
  ["ARBITRATE","集中决定计算发布、共享 DMA 授权、CSM 信用等"],
  ["ISSUE","正式发射，记录边沿并登记后续完成事件"]
];
export const messages = [
  ["CoreController","CSM","consume dependency credits"],["CSM","CoreController","dependencies ready"],
  ["CoreController","Shared DMA","submit Load Plane"],["Shared DMA","CoreController","Load retired"],
  ["CoreController","Compute Engine","prepare / forecast Job"],["Compute Engine","VMEM Calendar","publish VMEM accesses"],
  ["CoreController","Shared DMA","optional next-SL prefetch"],["Shared DMA","VMEM Calendar","query Bank availability / replay flow"],
  ["Compute Engine","CoreController","input captured / output committed / job retired"],["CoreController","Shared DMA","submit Store Plane"],
  ["Shared DMA","CoreController","Store retired"],["CoreController","CSM","signal when Entry completion permits"]
];
export const sources = [
  ["EventKernel（kernel/event_loop.py）通过最小堆 _pending 管理 (cycle, phase, sequence, callback)，将模拟时间直接推进至下一已登记事件，而不是对所有模块每拍轮询。",
  "同一拍内按以下固定阶段处理：\n"+phases.map(([p,d],i)=>p+" · "+i+" · "+d).join("\n"),
  "因此在零控制延迟的模型中，同拍可以出现「旧任务释放 → 新任务唤醒 → 获准 → 发射」。真实 RTL 的寄存时序、同通道 DMA 状态机切换和 CSR 编程可能使这一链路多出周期，必须以实际握手边界判断。",
  "EventKernel.cancel() 支持撤销尚未触发的未来事件，用于在途 DMA 重新预测后重排退休时间，以及 PARAM 计算预测修订。它不是对真实历史的全局回滚机制。"],
  [messages.map(([a,b,c],i)=>a+" → "+b+" · "+c+(i===5?"\n当前模型预演并冻结大部分计算窗口":"")).join("\n")+"\n下一 SL 可按槽位、别名与策略提前推进。",
  "图 3-1：代表性的 SL 生命周期。预取可与计算或在途 Store 交叠；实际触发顺序由 Controller 状态、依赖与策略决定。",
  "Controller 使用 _entry_cursor、_cursor、_stages、_stores、_programming、_waits 等状态管理宏观执行。关键点不只是 Load/Compute/Store，而是这三个阶段是否可以跨 SL 重叠，以及输入/输出槽何时释放。",
  "_lookahead 实现 1-SL 预取；_load_blocker 与 _entry_alias_safe 判断 VMEM 槽及 DDR 别名安全。",
  "_offer_job/job_request() 在计算准入后进行局部预报，通常在 ISSUE 前完成。",
  "Compute 完成并不意味着结果已回 DDR；Store 请求、数据传输、写响应及资源退休需要分别表达。",
  "target_rtl 中保守 Store 屏障使后续计算等待前 Store 组退休；spec_ideal 在可证明输出槽分离时允许交叠。",
  "Entry 结束后依照同步计划发信号；全部任务与尾部资源完成后记录 cluster_drained。"],
  ["固定逻辑依赖与工作量　WorkPlanIR 的几何和执行约束　一次运行内通常不变",
  "局部未来预测　replay_flow、replay_vector_pass、gemm_transfer、BSE 预演　DMA 及 PARAM 部分可重算；宽端口计算多在发布时冻结",
  "宏观实际推进　EventKernel 的当前时刻、授权、退休、槽位与同步　根据当前事件动态更新",
  "这就是 TarSim 与全局逐拍模拟的区别：局部求解器可以逐 Beat 或逐拍推演，但不必把每个 Beat 都提交为全局事件。一个 Job 可以提前产生数千拍的压缩资源区间，由外层只登记少量关键边沿。"],
  ["SimulationRun.cycles（cluster.py:158）定义为：T = max(t_store_retired) − min(t_entry_accepted)。",
  "cluster_drained 可能晚于最后 Store 退休，因此结束锚点必须明确。report/attribution.py:154–174 默认观察窗口为 [first_entry_accepted, cluster_drained)，对同 (core_id, module) 的 busy/wait 区间分别取时间并集，再计算利用率。不同模块的忙碌时间可重叠，不能相加当作端到端耗时；同一模块的不同原因等待也可能重叠。",
  "mapping_gap_cycles = plan_LB - arch_LB\nspecification_schedule_gap_cycles = spec_ideal.cycles - plan_LB\nimplementation_gap_cycles = target_rtl.cycles - spec_ideal.cycles",
  "它们是模型层次间的差值，不等于真实 RTL 的独立因果开销分解。TraceInterval 支持 repeat/stride，TraceMilestone 记录事件边沿。详细探针开关影响可观测性，不能把局部推进次数直接当成实际硬件活动拍数。"]
];
export const questions=["同一拍怎样完成任务交接？","下一 SL 何时可以开始计算？","数千拍的工作如何压缩成几个事件？","端到端周期和利用率各量到哪一刻？"];
export const intros=["最小堆把全局时钟带到下一个事件。同一 cycle 内，phase 给旧任务释放资源和新任务获得授权排好顺序。","Controller 检查同步信用、VMEM 槽位和 DDR 别名。允许提前 Load 与允许提前 Compute，是两项不同的判断。","局部求解器可以逐 Beat 预测资源区间。全局核只在授权、退休和同步等关键边沿更新状态。","两个窗口从首次 Entry 接受开始。最后 Store 退休后若还有尾部资源待排空，这段时间只进入资源归因窗口。"];
