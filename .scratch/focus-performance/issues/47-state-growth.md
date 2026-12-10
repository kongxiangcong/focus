# 47 降低持久状态随回执增长的成本

Status: ready-for-agent
Priority: P3
Blocked by: 10

## 当前行为

全局 state.json 随 reading_requests、reading_progress 以及其他回执增长。翻段/补记等更新写整份缩进 JSON，经临时文件原子替换；ReadingProgress.list 遍历所有来源的 progress 再筛选。[.agents/core/reading_application.py:688](../../../.agents/core/reading_application.py#L688)、[.agents/core/reading_progress.py:17,46,68](../../../.agents/core/reading_progress.py#L17)附近、[.agents/core/workspace_documents.py:11](../../../.agents/core/workspace_documents.py#L11)。

## 验收

先把一次请求内的状态读次数与重写字节计出来，测 100/1,000/10,000 条已提交回执及重放；若格式成为瓶颈，考虑单事务 cursor+progress+去重回执的迁移方案。保留一个已读事实、重用 ID 拒错和掉电恢复，不能通过任意删除旧回执降低耗时。
