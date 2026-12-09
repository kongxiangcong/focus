# 41 缩小讨论上下文组装

Status: ready-for-agent
Priority: P2
Blocked by: none

## 当前行为

**输入预算和摘要**。讨论对整个 Host state deepcopy 再筛 source/discussion；inline_context 尝试序列化全部未覆盖历史判断是否超预算。预算使用 48,000 个字符的代理并预留 1,200 个字符，后加图示摘要、导读、绑定元数据。预摘要在有 pending 时启动，等待 250ms 后按 30,000 字符批次压缩，取消可能浪费已提交工作。（[host/service.py:2533,2632](../../../host/service.py#L2533)、[.agents/core/discussions.py:36,62](../../../.agents/core/discussions.py#L36)、ADR 0024）

## 验收

锁内只取该讨论的不可变字段，以实际最终 prompt 的组成统计字符/token，分 backend 测量超预算率、前台同步压缩次数、预摘要命中与取消浪费；复用已验证 summaryThrough、保留完整历史及覆盖顺序。
