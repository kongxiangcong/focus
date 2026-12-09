# 42 按资源安排批导入

Status: ready-for-agent
Priority: P2
Blocked by: 35, 40

## 当前行为

**批导入排队**。Host 用 batch_serial 序列执行不同批；单批已支持生成博客期间预解析至多一个后续材料，随后 wait()。并发增长还会竞争本机解析资源和模型配额。（[host/service.py:1452](../../../host/service.py#L1452)、[.agents/core/batch_application.py:203,236](../../../.agents/core/batch_application.py#L203)）

## 验收

分别记录排队时间、解析、准备、博客、资源空闲；先评估串行串起不同资源时的空闲，再测试每资源限额及公平队列。必须保持单提交和 unknown acceptance 的人工续跑边界，不因超时自动重复提交云解析。
