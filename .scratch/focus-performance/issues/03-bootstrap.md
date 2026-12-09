# 03 合并首屏重复刷新

Status: ready-for-agent
Priority: P0
Blocked by: none

## 当前行为

挂载时 `refreshBackendConfiguration`、SSE 初始基线和四路库刷新可重叠。配置刷新会发布新世代并组装完整窗口；前端接到 SSE 后会忽略迟到的配置响应，但服务端已执行快照组装。[WorkspaceApp.tsx:227–305](../../../ui/apps/standalone/src/WorkspaceApp.tsx#L227)、[host/service.py:2410](../../../host/service.py#L2410)、[host/server.py:519](../../../host/server.py#L519)。

## 验收

以首个有效 SSE 基线为首选，引入限时 GET 兜底；核实配置文件外部修改的刷新语义后再移除或合并刷新命令。按“首次可操作”的关键路径测试健康、断流和重新配置三种场景。
