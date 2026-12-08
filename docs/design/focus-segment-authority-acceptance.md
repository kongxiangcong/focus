# Segment 权威译文验收

## 正常阅读与重新切分

- `test_replanning_across_a_saved_translation_segment_preserves_the_translation` 通过 Host 准备入口修订一个跨两行的 Segment。模型仅收到目标 Segment 的原文，修订沿用原 ID、行范围和相邻边界。重切后两个相交小段均显示修订后的完整 Segment，旧 Plan 引用读取同一译文。
- `test_mapped_glossary_revision_keeps_the_selected_plan_until_activation` 核对候选术语重译仅处理两个受影响 Segment。激活前读者继续使用原 Plan，激活后旧 Plan 引用与全文读取新译文。再次重切沿用已通过的译文，历史版本和备份仍能读取修订结果。
- `bilingual_notes_browser.py` 通过真实 HTTP Host 和构建后的 Workbench 核对原文与译文选文、小段笔记、句内备注和重点。旧 Plan 的可见条目仍保留，重切后的 Plan 能显示保存的译文选文及批注。同一轮换 tab 不推进精读进度。
- `source-evidence.test.tsx` 用经原文引用校验的 canonical offsets 定位修订后的 Segment，换到不同 Parser Bundle 的轮次后结果不可用。历史 Bundle 的讨论与引用继续由现有 Host/HTTP 测试覆盖。

## 恢复与兼容

- `test_translation_recovery` 在写入 Segment 提交意图及原子替换 Segment 资产后中断，通过现有恢复入口继续，无须再次派发已接受的候选。独立 Segment 修订使迟到候选失效，分离的小段缓存及笔记不会覆盖 Segment 资产。原有预算限制仍按每问题三次和每小段六次执行。
- 历史双写记录与 `document_repairs` 仍可恢复。离线重放九条历史队列样本中六条通过复核，三条隔离，Parser Bundle 和已发布博客保持原样（样本来源与原现场验收缺口见 [.scratch/focus-translation-recovery-and-methods-refactor/acceptance.md](../../.scratch/focus-translation-recovery-and-methods-refactor/acceptance.md#L19) 与第 02 票 [02-recovery-diagnostics.md](../../.scratch/focus-translation-recovery-and-methods-refactor/issues/02-recovery-diagnostics.md)：其中论文原件经过核对，历史坏稿、Bundle 文本与运行记录由测试构造，原现场一致性副本验证尚未关闭）。新的 Segment 修订不向该队列写入。
- 旧适配器通过质检的译文按原小段导入粗粒度 Segment，保留其已知原文范围。早期已保存的译文选文缺少可靠引文时，保留关联笔记，避免在变更的译文上标出不确定文字。
