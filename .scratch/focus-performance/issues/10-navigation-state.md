# 10 复用导航状态与回执

Status: ready-for-agent
Priority: P1
Blocked by: 02

## 当前行为

continue_cached 两次读取同一 requestId 回执，还另读选择状态；回顾路径也可能额外取整窗。[导航](../../../host/service.py#L1712) · [回执读取](../../../host/service.py#L1871)

## 验收

在锁内共享同一状态读取并传递已知修订；回顾和继续分别验证。回放、重复点击、旧游标、最后一段、取消和切库必须产生与现有操作相同的结果。
