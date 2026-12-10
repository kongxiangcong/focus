# 04 缩短工作台请求临界区

Status: ready-for-agent
Priority: P0
Blocked by: 02

## 当前行为

正常 Workbench 中普通业务 HTTP 从进入 `_business_api` 直到发送响应都在同一把工作台锁里，SSE 单独处理。[host/server.py:210–218](../../../host/server.py#L210)、[host/workbench.py:91–102](../../../host/workbench.py#L91)。列表在浏览器并行发四个请求，服务端仍竞争这把锁。下载大 PDF 或客户端慢读时，发送时间也落入临界区。

## 验收

用真实 Workbench 测大文件慢读同时翻段的排队时间，区分锁等待、计算与写 socket。先将私有响应数据的 socket 写出移到锁外，再评估只读业务锁；工作区切换需有实例校验与租约，存储写入继续单写。相同输入对比直接测试 Host 与生产 Workbench；两者不能互作等价基准。
