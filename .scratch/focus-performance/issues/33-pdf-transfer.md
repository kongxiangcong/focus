# 33 流式提供已验证的原版 PDF

Status: ready-for-agent
Priority: P1
Blocked by: 04

## 当前行为

大 PDF 原版下载路径整文件 read_bytes，有 pdfHash 时再对数据 SHA-256，当前路径无 HTTP Range。上传成本另见 M01。见 [host/server.py:465](../../../host/server.py#L465)。

## 验收

先测首字节、峰值 RSS 和慢读对其他操作的影响，再做分块发送与范围响应；保留完整文件身份验证、私有访问和 HTML sandbox。
