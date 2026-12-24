import type { ReadingPreparation, ReadingPreparationDiagnostic } from "@focus/reader-contracts";

const steps: Record<string, string> = {
  context: "正在分析全文", plan: "正在生成计划", document: "正在翻译正文", translate: "正在翻译", check: "正在检查译文", repair: "正在修订译文",
};
const failures: Record<string, string> = {
  failed: "准备失败", interrupted: "准备已中断", cancelled: "准备已取消", bundle_changed: "原件已变化", commit_conflict: "提交冲突",
};

export function selectedReadingReady(preparation?: ReadingPreparation) {
  return !!(preparation?.selected_ready || (preparation?.ready && !preparation.candidate));
}

export function preparationStageCount(preparation?: ReadingPreparation) {
  const batch = preparation?.step === "document" ? preparation.document_batch :
    preparation?.step === "check" ? preparation.check_batch :
    preparation?.step === "context" ? preparation.context_batch : undefined;
  const units = batch ?? (preparation?.step === "translate" ? preparation : undefined);
  if (!units || units.total <= 0) return undefined;
  return { completed: units.completed, total: units.total, unit: batch ? "批" : "段" };
}

export function preparationStepText(step: string) {
  return steps[step] ?? "正在准备";
}

export function preparationFailed(preparation: ReadingPreparation | undefined) {
  return !!preparation && Object.hasOwn(failures, preparation.status);
}

export function preparationResumable(preparation: ReadingPreparation) {
  return preparation.resumable ?? ["failed", "cancelled", "interrupted"].includes(preparation.status);
}

export function preparationText(preparation: ReadingPreparation, subject = preparation.candidate ? "新计划" : "阅读") {
  const batch = preparation.step === "document" && preparation.document_batch;
  if (batch) {
    const [first, last] = batch.source_lines;
    const actions = { generate: "正在翻译", retry: `校验重试 ${batch.retry_count}/2`, saved: "已保存", failed: "校验失败" };
    const stopped = preparation.timed_out ? "准备超时" : failures[preparation.status];
    const action = preparation.status === "running" ? actions[batch.action] : stopped;
    const detail = preparation.status === "running" ? batch.message : preparation.error;
    const updated = new Date(batch.last_progress_at).toLocaleTimeString();
    return `${action} · 第 ${batch.index}/${batch.total} 批（原文第 ${first}–${last} 行） · 已保存 ${batch.completed} 批 · 最近进展 ${updated}${detail ? ` · ${detail}` : ""}`;
  }
  if (preparation.timed_out) return "准备超时";
  if (preparation.status === "running") {
    const step = preparationStepText(preparation.step);
    const count = preparationStageCount(preparation);
    const progress = count ? ` · ${count.completed}/${count.total} ${count.unit}` : "";
    return `${subject}准备中 · ${step}${progress}`;
  }
  const status = failures[preparation.status] ?? "准备未完成";
  return `${subject}${status}${preparation.error ? ` · ${preparation.error}` : ""}`;
}

const diagnosticStages: Record<string, string> = {
  context: "全文分析", plan: "精读计划", document: "正文翻译", translate: "小段翻译", check: "译文质检", repair: "译文修订",
};
const diagnosticCategories: Record<string, string> = {
  omission: "漏译", comparison: "比较关系", reversal: "方向颠倒", number: "数字错译", meaning: "语义问题",
  format: "排版", wording: "措辞", terminology: "术语", source_ocr: "OCR 问题", source_conflict: "原文冲突",
  inline_math: "行内公式", block_math: "块级公式", image: "图片引用", verbatim: "逐字保留内容",
  heading_level: "标题层级", source_range: "原文范围", commit_conflict: "提交冲突",
};
const dispositions: Record<string, string> = {
  exhausted: "已用完修订次数", quarantined: "已隔离", pending_review: "待语义复核",
  verified: "已通过复核", structure_rejected: "结构校验未通过",
};

export function preparationDiagnosticText(finding: ReadingPreparationDiagnostic) {
  const severity = finding.disposition === "quarantined" ? "候选稿问题" :
    { blocking: "阻断阅读", advisory: "建议", source_issues: "原文问题" }[finding.severity];
  const location = finding.source_lines ? `原文 ${finding.source_lines[0]}–${finding.source_lines[1]} 行` : null;
  return [diagnosticStages[finding.stage] ?? "阅读准备", severity, diagnosticCategories[finding.category], finding.chunk_id, location,
    finding.attempts > 0 ? `${finding.attempts} 次` : null,
    finding.remaining !== undefined ? `剩余 ${finding.remaining} 次` : null,
    dispositions[finding.disposition], finding.message].filter(Boolean).join(" · ");
}
