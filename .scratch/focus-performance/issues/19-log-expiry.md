# 19 把日志过期移出快照

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

普通 snapshot 会先做恢复、日志清理、删除对账；expire_logs 扫描并解码历史 run 后才判断到期。[维护入口](../../../host/service.py#L243) · [清理](../../../host/store.py#L143)

## 验收

将诊断过期检查按到期时间调度；保留业务恢复屏障，区分在查询前必须完成与可后台完成的维护。以旧记录清理时效和 1,000 次历史执行后的刷新延迟验收。
