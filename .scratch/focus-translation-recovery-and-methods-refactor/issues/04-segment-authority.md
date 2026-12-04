# 04: 按 Segment 单一权威提交与退出延迟合并

**What to build:** 局部修订直接更新具体 Segment，切换历史版本或重新切分 Reading Plan 后仍能找到对应译文、证据与笔记。

**Blocked by:** 03

Status: resolved

- [x] SourceTranslation 中带版本的 Segment 是唯一有效译文记录。质检可使用小段和全文上下文，小段记录按版本引用或从 Segment 重建。
- [x] 修改单个 Segment 后读取全文与小段，核对目标译文更新、相邻边界和原文行范围保持正确，单次修订不会把整个小段合并为粗粒度记录。
- [x] 通过旧 Plan、历史阅读版本及重切后的 Plan 验证译文与原文证据定位、句内重点及备注、小段笔记投影一致，留存验收记录。
- [x] 投影兼容验证通过后移除 document_repairs 延迟合并队列，使用现有恢复和阅读入口复验历史数据与新修订。

## Answer

版本化 Segment 权威记录、局部修订、恢复和旧版本投影已合入。重切 Plan 的浏览器回归验证了保存的译文选文及批注。历史队列保留读取和迁移兼容。 [验收记录](../acceptance.md)
