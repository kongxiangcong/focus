---
status: superseded
superseded_by: docs/adr/0035-close-reading-completion-and-reset.md
---

# Bind Inbox confirmation to the available processing scope

> 注：本决定中“阶段 1 仅入库 / 完整版为解析后生成博客”的分阶段确认范围已被现行统一阅读准备流程（上传即启动完整阅读准备，见 [ADR 0035](0035-close-reading-completion-and-reset.md) 与 [设计文档 04 §1](../design/20261122-refactor/04-conversation-reading-bilingual-view.md#1-上传翻译与重新阅读)）取代。

The v0.2 Inbox stores a selected file without authorizing external processing. Explicit confirmation identifies the services, purpose and scope: the complete product covers parsing followed by blog generation in one confirmation, while stage 1 authorizes ingestion only. Bundle publication completes ingestion independently of blog success. Questions, intensive reading and Continue Reading remain separately triggered.

This decision replaces the immediate-processing authorization of ADR 0008/0009 for the new Inbox entry point and the upload-success dependency on planning and full preparation in ADR 0010 for the new ingestion flow. ADR 0003's authorization for an explicit direct Parser invocation is unchanged. One confirmation avoids repetitive prompts for a declared workflow without granting permission for unrelated reading actions. This records the agreed target behavior, not implementation or acceptance evidence.

On 2026-09-22, stage 1 grill Q1 and Q4 clarified that ingestion does not require images or AI review. Core publishes after programmatic validation of the original, nonempty content, metadata and references; referenced images must exist, but a paper without images is valid. Runtime capability verification remains separate, and Codex unavailability does not block this ingestion flow. These clarified requirements still need implementation verification.
