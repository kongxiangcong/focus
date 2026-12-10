# 06 合并 PDF 暂存读取

Status: ready-for-agent
Priority: P0
Blocked by: none

## 当前行为

**大文件导入**。新 PDF 的 HTTP 收件写入后和 Core 检查签名时各有一次整文件 read_bytes()[:4]。Core 还为 identity、fingerprint 分别 SHA-256 一次，最后复制文件。1 MiB 测试输入（只有 PDF 签名，未解析）执行真实 stage_file 进入 awaiting_confirmation，用计数代理包裹 read_bytes、file_fingerprint、copy2，三者对源的逻辑读取分别 1、2、1 MiB。HTTP 额外一次来自代码审计。文件上限 200 MiB，整文件读取产生同量级瞬时分配。（[host/server.py:348–362](../../../host/server.py#L348)、[.agents/core/ingestion.py:76,366](../../../.agents/core/ingestion.py#L76)）

## 验收

流式取文件头并计算摘要，消除相同资产在同一阶段的重复哈希；校验实际落盘字节防止读取与拷贝间变更。以 1/50/190 MiB 文件测 RSS、应用层读字节、吞吐、重复上传和损坏文件结果。保留发布与恢复边界独立校验。
