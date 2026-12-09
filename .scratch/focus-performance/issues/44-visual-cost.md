# 44 度量和调度后置图示

Status: ready-for-agent
Priority: P2
Blocked by: 35

## 当前行为

**后置图示成本**。讨论需要 evidence 且通过 text_only 等守卫才会派生图示；输入侧会再次取 SourceReading.document 和 SourceBlocks，结果有 30 秒预算、可用 usage 和最近 256 个诊断。后台任务可能与下一次前台操作争抢资源。（[host/service.py:2724,2729](../../../host/service.py#L2724)、[host/visual_tasks.py:21,28](../../../host/visual_tasks.py#L21)）

## 验收

按接受/空/过期/取消分组，记录额外模型输入及前台排队。仅在测得竞争后对后台图示设优先级；缓存不可变原文块，每次发布仍验证当前绑定与修订。
