# 13 复用阅读段落传输实体

Status: ready-for-agent
Priority: P1
Blocked by: 02, 09

## 当前行为

同段可出现在 current、navigationCurrent、history 或 timeline。末尾 JSON 往返复制，事件基线及发送阶段还有复制/编码。[快照](../../../host/service.py#L335) · [发送](../../../host/server.py#L40)

## 验收

比较结构共享或实体表加引用；保留同段多次显示的独立 eventId、旧版引用和客户端不可变性。分别计序列化 CPU、响应字节、首绘。
