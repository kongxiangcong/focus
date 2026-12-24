# 解析流程与 Core 调试

本文仅供开发、诊断 Parser / Core 工作流。日常使用请按 [README](../README.md) 打开网页；不要在网页 Host 正写入同一 `knowledge-base/` 时，另开进程修改该目录。

## 解析来源

链接导入通过网页「知识库 → 上传」使用当前 Backend 完成核验。离线文件调试命令不发起链接导入。

`.agents/core/article_parser.py` 负责来源注册与 Parser Bundle 生成。PDF 远端解析凭据从根目录 `.env` 的 `MINERU_API_TOKEN` 读取（本机 MinerU 4.2.3 可用时无需 Token）；本地 SingleFile HTML 提取还依赖仓库根目录的 Python（`host/requirements.txt`）与 Node.js 依赖（`pnpm install --frozen-lockfile`，见 [README](../README.md#本地部署)）。

`article-parser` 会校验目标目录是否为有效工作区（未初始化路径会返回 `workspace_format_invalid`）。先初始化一个隔离的调试工作区，再执行解析：

```bash
python -B -X utf8 -c "import sys; from pathlib import Path; sys.path.insert(0, '.agents'); from core.workspace_lifecycle import create_workspace; create_workspace(Path('./knowledge-base-debug'))"
python -B -X utf8 .agents/core/article_parser.py parse-file ./paper.pdf \
  --workspace ./knowledge-base-debug --topic "端侧 NPU" --topic-id edge-npu
```

记下返回的 `source_id`。

## 阅读计划与阅读状态

已删除的 `focus-map` / `focus-read` CLI 不再提供；阅读计划、Cursor 和 Source Notes 由 `core.WorkspaceCore` 直接驱动（网页 Host 走的也是同一个模块；需通过 `open_command_workspace` 取得单进程租约，并传入 `pathlib.Path`）。在仓库根目录执行：

```bash
python -B -X utf8 -c "import sys, json; from pathlib import Path; sys.path.insert(0, '.agents'); from core import WorkspaceCore; from core.workspace_lifecycle import open_command_workspace; ws = Path('./knowledge-base-debug'); lease = open_command_workspace(ws); print(json.dumps(WorkspaceCore(ws).preparation_status(source_id='<source_id>'), ensure_ascii=False, indent=2)); lease and lease.close()"
```

若该工作区已经创建过阅读计划（存在 `state.json`），可将上式中的 `preparation_status(source_id='<source_id>')` 替换为 `get_reading_state()` 查看当前阅读游标与状态。

需要新建或重建计划时调用 `WorkspaceCore.map_reading_plan(source_id, draft=...)`，草案结构见 `tests/test_reading_plan.py`。阅读推进、译文和笔记分别使用 `continue_reading`、`retranslate_current_chunk` 与 `append_note`；这些方法不会替你生成计划草案。

调试完后检查 `knowledge-base-debug/` 的数据，勿将论文、笔记或密钥提交到仓库。
