# 项目目录结构

本文说明仓库里每个目录的职责、哪些是生成物、以及从哪里开始读文档。运行方式见 [README](../README.md)。

## 运行时链路

```text
浏览器
  -> host/server.py            HTTP/SSE、静态 dist、访问口令
  -> host/service.py           HostService：任务、状态、单写者约束
  -> host/core_bridge.py       进程内调用确定性 Core
  -> .agents/core/             来源库、阅读计划、Cursor、笔记、讨论、入库
  -> host/backends/            Codex / DeepSeek / Antigravity / Cursor 后端适配
```

前端是独立的 `ui/` 工作区：`reader-ui` 提供组件与样式，`standalone` 提供入口与 Host 适配器。构建产物落在 `ui/apps/standalone/dist/`，由 Host 直接托管。

## 源码目录

| 目录 | 职责 | 备注 |
|---|---|---|
| `host/` | 本地 Web Host、HTTP 服务、AI Backend 适配、工作区生命周期 | `python -m host --network` 启动 |
| `.agents/core/` | 确定性 Core：Source Library、Reading Plan、Cursor、Notes、Discussion、Ingestion、Blog，以及同目录下的 PDF/HTML 解析适配器（`mineru.py`、`local_mineru.py`、`html_article.py`） | 确定性业务规则不依赖 UI 与网络凭据；PDF 解析适配器读取本机 MinerU 配置及 `.env` 中的 `MINERU_API_TOKEN`（后端机器自动选择，见 ADR 0032） |
| `host/public_web.py`、`host/link_import.py` | 公开链接获取、模型核验、正文快照及配图归档，之后进入文件共用的 Inbox |
| `.agents/core/article_parser.py` | 文件解析调试命令，入口见 `docs/FOCUS_Debug_CLI.md` |
| `host/prompts/` | 带读博客与来源讨论的固定指令 | Web Host 按模块路径加载，DSH 共用博客指令 |
| `.agents/core/assets/katex/` | 离线公式渲染所需的 CSS、JS 和字体 | Core 生成单文件博客 HTML 时内嵌 |
| `ui/` | pnpm 工作区：`packages/reader-ui`、`packages/reader-contracts`、`packages/answer-visual`、`apps/standalone` | 依赖方向固定为 Host → Adapter → ReaderHost → Reader UI |
| `integrations/` | DSH 插件（`dsh-focus`）与 Linux 启动脚本 | 可选集成，不属于网页主路径 |
| `tests/` | Python Core/Host 测试、浏览器验收脚本、`probes/` 探针 | 见“测试”一节 |
| `docs/` | 规范、ADR、设计与验收记录 | 入口见“文档入口” |
| `research/` | 选型与调研记录 | 历史材料，不是运行时配置 |
| `.scratch/` | 议题（issue）、spec 与本地验收证据 | 多数文件被忽略，只有评审过的文档入库 |

## 生成物与本地数据（不入库）

| 路径 | 内容 | 处理方式 |
|---|---|---|
| 当前绑定的工作区目录（默认建议名 `knowledge-base/`，位置由首次启动时用户在后端机器自选） | 用户阅读数据（来源、专题、译文、笔记、进度、Blog 与 `<workspace>/discussions/host.sqlite3` 讨论库） | **唯一需要备份的数据**；备份前先退出所有持有该工作区的 FOCUS 进程，再完整复制目录（见 ADR 0020）；不要删除 |
| `workspace/` | 旧格式数据目录 | 新版本不读取，确认无用后可自行清理 |
| `ui/apps/standalone/dist/` | 前端构建产物，Host 的静态入口 | `pnpm reader:build` 生成；改前端后必须重新构建 |
| `tmp/` | 测试临时工作区（`tmp/test-runs/`）、本地脚本、日志与验收副本 | 已结束的测试夹具可清理；其他文件按用途确认 |
| `.scratch/` 未跟踪部分 | 本地截图、日志与运行证据 | 按用途核对后清理；用 `git ls-files .scratch` 查看已入库材料 |
| `.focus-runtime/` | 历史自动下载的 Runtime 目录（现行版本使用本机已安装的 CLI，不再内置/自动下载） | 历史残留目录，确认无用后可清理 |
| `.focus-host-*/` | 历史按工作区隔离的库外 Host 数据库（已由工作区内的 `<workspace>/discussions/host.sqlite3` 取代） | 仅作旧版本历史数据参照，不再是现行讨论备份或恢复位置 |
| 机器本地设置（如 `%LOCALAPPDATA%/FOCUS/settings.json` 或 `FOCUS_SETTINGS_FILE` 指向路径） | 工作区绑定路径、Backend 与模型偏好、用户自定义 `backends/` Manifest | 随机器保存，独立于工作区备份 |
| `.venv/`、`node_modules/` | 依赖 | 由部署步骤生成 |
| `external/` | 第三方参考仓库 | 可重新获取 |

## 测试

- Python：`python -m pytest tests`（需要 `.venv`；Core 与 Host 用真实模块，模型与 MinerU 用替身）。
- 前端：`pnpm reader:typecheck`、`pnpm reader:test`、`pnpm reader:build`。
- 浏览器验收脚本是 `tests/*_browser.py`（启动 Host 与 Chromium）与配套的 `*.mjs`（页面内步骤）。
- 结构约束由 `tests/test_repository_boundaries.py` 守护：不得入库凭据、私有工作区文件或已退役模式。

## 文档入口

| 想了解 | 从哪里开始 |
|---|---|
| 产品术语与业务契约 | [CONTEXT.md](../CONTEXT.md) |
| 历史阶段路线（v0.2 多宿主计划，已由后续 ADR 与设计文档演进取代） | [FOCUS_Shared_Workflow_MultiHost_Plan_v0.2.md](../FOCUS_Shared_Workflow_MultiHost_Plan_v0.2.md)、[docs/requirements](requirements/v0.2/README.md) |
| 已接受的决策 | [docs/adr](adr/) |
| UI 设计与验收 | [docs/design/README.md](design/README.md)（当前设计索引） |
| 开发调试 | [FOCUS_Debug_CLI.md](FOCUS_Debug_CLI.md) |
