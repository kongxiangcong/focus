# 45 缩小修复后的段落重算

Status: ready-for-agent
Priority: P2
Blocked by: 08

## 当前行为

**恢复/修复细粒度计算**。修复某个 segment 成功后会重建 prepared 的整个段列表，常规 pending 路径还线性查 chunk_id 并重新取得相邻段；在恢复、多处修复、特定旧 Runtime 才会明显。（[.agents/core/reading_application.py:2157,2233,2304](../../../.agents/core/reading_application.py#L2157)）

## 验收

用含多个 blocking/重分段案例记录 preparation_chunk 与完整 projected chunks 次数，建立一次性 id→index 定位并按受影响范围更新邻接投影，保留段落交叉引用与质量报告依据。
