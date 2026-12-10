# 35 度量与复用候选会话传输

Status: ready-for-agent
Priority: P2
Blocked by: none

## 当前行为

**候选会话启动**。每次 context/plan/translate/check 经 CandidateTurns 新建临时目录、创建 backend、open_session(None)、启动 turn、finally close。Codex 启 RPC 并检查账号，ACP 的 initialize、session/new、模型选择独立发生。已成功后端探测有内存回执，不能把每个任务都记作一次探测。（[host/candidates.py:143](../../../host/candidates.py#L143)、[host/backends/codex.py:113](../../../host/backends/codex.py#L113)、[host/backends/acp.py:98](../../../host/backends/acp.py#L98)、[host/backend_verification.py:42](../../../host/backend_verification.py#L42)）

## 验收

先按 Backend 分解冷启动、握手、首 token、生成和清理时间；若握手占比高，探索仅复用受控传输或在同任务内合批，保持每次候选无历史、工具绑定一致、超时与取消互不串扰。严禁跨用户讨论复用有历史会话。
