# 48 减少历史版本复制与锁占用

Status: ready-for-agent
Priority: P3
Blocked by: 15, 46

## 当前行为

重新阅读/恢复历史版本在 Core 锁内复制整个 Bundle/计划、备份标注、核对文件摘要和还原快照。磁盘耗时随图像、原件及归档总量增长。[.agents/core/reading_versions.py:188,221,273,314](../../../.agents/core/reading_versions.py#L188)。

## 验收

对大论文测锁等待、复制/哈希字节，并将读取/复制与短事务提交分阶段，提交前重检版本；去重只针对经证明不可变的资产，保留完整可携备份。覆盖恢复过程中终止、旧版校验失败及并发重读。
