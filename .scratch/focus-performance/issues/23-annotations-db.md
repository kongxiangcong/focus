# 23 合并标注数据库读取

Status: ready-for-agent
Priority: P1
Blocked by: none

## 当前行为

标注 SQLite。`_connect → _open` 每次都打开连接并执行 WAL、建表及多次 PRAGMA table_info；快照中多次读 generation、notes、highlights。冲突检测检索并解析 bundle 下大量活跃标注，再在 Python 过滤 plan/chunk/layer/range。[.agents/core/source_notes.py:80,86,128,133,229](../../../.agents/core/source_notes.py#L80)、[.agents/core/source_highlights.py:28](../../../.agents/core/source_highlights.py#L28)、[host/service.py:329,399](../../../host/service.py#L329)附近。

## 验收

单次快照合并读取同一版本内的列表和 generation；迁移按 DB/schema 身份管理，保持可关闭和备份；冲突筛选先收窄到同段同层，按 EXPLAIN 决定索引。验证并发相交、完全同范围跨实体、撤销、旧 schema 与清除后代数。
