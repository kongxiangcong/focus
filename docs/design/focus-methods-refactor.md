# FOCUS methods/ 目录重构方案

2026-12-04 · 迁移方案 · 实施及离线验收已记录。 [验收记录](../../.scratch/focus-translation-recovery-and-methods-refactor/acceptance.md)

## 目标与范围

移除顶层 `methods/`，把模型提示词放回使用它的 Host，把博客输入准备、HTML 渲染和离线资源放回 Core。保持现有 Web 入口、后端调用协议、博客发布与历史产物读取方式不变。本次不引入 Skill 加载机制，不重构其他阅读提示词，不涉及译文修订和失败恢复。

## 目标结构

```text
.agents/core/
  article_blog.py           # 博客产物契约、确定性校验、metadata、发布
  blog_application.py       # 准备、生成、校验、发布的编排
  blog_renderer.py          # 注册素材准备与 HTML 渲染
  assets/katex/             # 离线公式渲染资源
  discussion_application.py # 确定性的来源绑定与范围校验
host/
  blog_runtime.py           # 加载提示词、构造候选输出 Schema、调用 Backend
  service.py                # 加载讨论规则，按当前讨论上下文组装指令
  prompts/
    reading_blog.md
    source_discussion.md
```

## 迁移步骤

1. **迁移博客渲染。** 从 `methods/article-blog/scripts/article2blog.py` 提取现用的素材准备和渲染逻辑到 `blog_renderer.py`，搬迁 KaTeX 资产。使用普通模块导入与明确的函数接口，去掉 Application 的动态导入、`method_dir` 和旧脚本的 `sys.path` 注入。保留对外的产物路径、校验和 Core 单写者发布流程。不迁移无人使用的旧脚本入口；删除前搜索调用、部署脚本和测试。
2. **收拢博客提示词。** 将写作规则、阅读格式及仅面向模型的文字约束合并为 `host/prompts/reading_blog.md`，由 Host 按模块所在路径读取。正文统一用 `[n]`，在 `## 参考文献` 下给出编号条目；删除“作者／团队＋年份”和“两篇正文”的旧要求。继续生成一篇用户可见的博客，内部证据映射按现有契约保留。Host 持有模型响应 Schema，Core 继续独立校验候选；提示词是写作指导，不替代结构校验。
3. **收拢来源讨论提示词。** 将旧 `METHOD.md` 与讨论的固定规则合并到 `host/prompts/source_discussion.md`，删除 Core 的 `DiscussionApplication.method()`。运行时仍按原条件绑定讨论范围、区分绑定材料与外部证据、处理显式笔记要求及视觉辅助，不把动态上下文写进静态文件。
4. **迁移 DSH 后删除旧目录。** 将 `integrations/dsh-focus/worker.py` 的 `liveContext` 改为读取同一份博客提示词，并保留现有调用方依赖的响应形状，不维护第二份规则。如果另行决定下线 DSH，则先明确移除其入口和相关测试，本次默认保留。迁移检查通过后删除 `methods/` 及旧 `SKILL.md`，把依赖旧路径的测试改成验证新路径与实际行为。
5. **整理设计文档和版本。** 将重复的博客写作指南与格式文档改为指向运行时提示词的索引；历史 ADR 保留。继续由博客产物契约维护并写入现有 `article-blog-v2` 版本标记，旧版产物仍按既有兼容规则读取。本次不新增 Prompt 哈希、通用资源加载器或新的发布机制。

## 验收

- 从不含 `methods/` 的干净检出启动，博客生成和来源讨论能走通；不同启动工作目录下仍能加载提示词和资源。
- 生成一篇带编号引文、图片和行内／块级公式的博客，确认产物通过 Core 校验，离线打开 HTML 时图片和 KaTeX 公式实际渲染，而不只是返回成功。
- 用已有博客覆盖历史读取及 HTML 重渲染，验证不会改写已发布的 Markdown、证据映射或版本元数据。
- 验证来源讨论的证据范围、笔记约束与视觉条件保持不变；保留 DSH 时直接验证 `liveContext` 能从新位置返回现有客户端可用的响应。
- 检查代码、测试、部署入口无运行时旧路径依赖。历史 ADR 中作为变更记录出现的旧路径不需要抹除。
