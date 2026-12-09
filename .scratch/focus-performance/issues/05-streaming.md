# 05 减少流式回答写入放大

Status: ready-for-agent
Priority: P0
Blocked by: none

## 当前行为

**流式长回答**。每 delta 在 Host 锁内两次定位消息，拼接全文，遍历整条回答查证据标记、重算 SHA-256，保存完整活动消息和 run。首次结构变化才写完整 session。固定长度碎片的累计全文扫描/编码量随碎片数平方增长。服务端约按 16 ms 合并 SSE 帧，协议仍发绝对消息文本。（[host/service.py:3083,3129,498](../../../host/service.py#L3083)、[host/store.py:79,99](../../../host/store.py#L79)、[host/server.py:241](../../../host/server.py#L241)）

## 验收

先增量维护消息索引、可复制的 hash 状态和证据解析游标（保留跨碎片标记尾部），再评估已确认序号的 SQLite 增量日志和 SSE 补丁，保留断线完整基线、权威 completed 替换、逐片耐久性。固定回答长度，改变切片数、多客户端数，记锁内时间、数据库写字节、帧体积及恢复一致性。
