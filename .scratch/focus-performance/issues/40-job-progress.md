# 40 减少后台状态刷新放大

Status: ready-for-agent
Priority: P2
Blocked by: 14

## 当前行为

**恢复和进度写入**。每个翻译批生成前/完成后都更新持久状态并 notify；Host 回调持锁调用 changed，进而保存会话并使窗口失效。解析状态轮询也会触发 checkpoint；本机 MinerU 默认 2 秒轮询，即使进度内容重复亦可走 read item / update / write（云路径依回调支持情况）。（[.agents/core/reading_application.py:1979,2054](../../../.agents/core/reading_application.py#L1979)、[host/service.py:694,215](../../../host/service.py#L694)、[.agents/core/local_mineru.py:44,226](../../../.agents/core/local_mineru.py#L44)、[.agents/core/ingestion.py:743](../../../.agents/core/ingestion.py#L743)）

## 验收

保持接收远端 reference 和完成批的即时耐久性；只在展示字段改变时发布进度事件，拆开持久状态与显示刷新。统计每批/每轮询写入、触发的快照和锁占用，在崩溃及取消恢复实验中核对正确性。
