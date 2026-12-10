# 36 合并同身份冷探测

Status: ready-for-agent
Priority: P2
Blocked by: none

## 当前行为

**冷探测重复**。verify 在执行前查已通过集合、在成功后写回；中间探测在锁外，同一配置的两个首次请求可能各自跑一遍原文读回。（[host/backend_verification.py:42–78](../../../host/backend_verification.py#L42)、[host/service.py:2422](../../../host/service.py#L2422)）

## 验收

同一探测身份合并在途请求。冷启动同时提交两个受控任务，统计探测调用数；覆盖取消单个等待者、手动强制重测、凭据/配置变更和故障重试。
