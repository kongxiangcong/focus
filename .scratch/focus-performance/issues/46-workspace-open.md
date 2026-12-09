# 46 减少打开工作区的重复扫描

Status: ready-for-agent
Priority: P3
Blocked by: none

## 当前行为

无现有 .focus.lock 文件时，WorkspaceLease 在创建锁前及取得锁后分别跑 validate_workspace_data，每遍递归遍历全库、解析业务文档，复制 SQLite 主库及 WAL 到私有目录并 quick_check。已有锁文件时路径不同。[.agents/core/workspace_lifecycle.py:100,117,214,238](../../../.agents/core/workspace_lifecycle.py#L100)。

## 验收

分别测首次打开副本与日常重开的遍历次数、DB/WAL 复制字节。先合并单遍内冗余目录遍历，研究在双阶段间只重验变化对象的机制；必须保留坏库只读拒绝及获取锁过程中的并发变化检查。
