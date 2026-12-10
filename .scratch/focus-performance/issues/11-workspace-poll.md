# 11 降低空闲工作区轮询

Status: ready-for-agent
Priority: P1
Blocked by: 03

## 当前行为

已绑定工作区的标签每秒轮询 `/reader/workspace`，无显式隐藏页降频或在途互斥；快速响应且未受浏览器节流时约 60 次/分钟/标签。服务端取同一工作台锁。SSE 已有实例变化事件，动作另有实例校验。[ui/apps/standalone/src/App.tsx:28–35](../../../ui/apps/standalone/src/App.tsx#L28)、[host/workbench.py:79–96](../../../host/workbench.py#L79)、[host/server.py:246–249](../../../host/server.py#L246)。

## 验收

用 SSE 或连接失效作为唤醒信号，失联、标签重新可见时再做短探测与退避兜底。保留切库时草稿隔离、过期实例拒绝，验证旧 Host 关闭后仅收到 EOF 的路径。分别计量三标签空闲连接和请求。
