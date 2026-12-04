"""Project preparation findings without including candidate bodies or review quotes."""
from .translation_quality import SEVERITIES
from .workspace_errors import WorkspaceError


class ReadingPreparationError(WorkspaceError):
    def __init__(self, status):
        super().__init__(status.get('error_id') or 'translation_failed',
                         status.get('error') or '阅读准备未完成，可重试未完成步骤。')
        self.diagnostics = status.get('diagnostics', [])


def preparation_diagnostics(run):
    scope = {key: run.get(key) for key in ('source_id', 'bundle', 'reading_version')}
    findings = []
    check = run.get('check') or {}
    repairs = run.get('translation_repairs', {})
    for severity in SEVERITIES:
        for chunk_id, issues in check.get(severity, {}).items():
            progress = repairs.get(chunk_id, {}) if severity == 'blocking' else {}
            for issue in issues:
                findings.append({**scope, 'chunk_id': chunk_id,
                    'stage': 'repair' if progress else 'check', 'source_lines': issue['source_lines'],
                    'category': issue['category'], 'severity': severity, 'message': issue['message'][:500],
                    'attempts': progress.get('attempts', 0),
                    'disposition': progress.get('disposition') or ('unresolved' if severity == 'blocking' else 'recorded')})
    for finding in run.get('translation_recovery', {}).values():
        findings.append({**scope, 'attempts': 0, **finding})
    for chunk_id, progress in repairs.items():
        differences = progress.get('differences', [])
        if not differences:
            continue
        category = differences[0]['category']
        findings.append({**scope, 'chunk_id': chunk_id, 'stage': 'repair',
                         'source_lines': progress['source_lines'], 'category': category, 'severity': 'blocking',
                         'attempts': progress['attempts'], 'disposition': 'structure_rejected',
                         'message': f'最近一份候选译文有 {len(differences)} 项受保护内容不匹配。'})
    issue = run.get('translation_issue')
    if issue:
        segment_id = issue.get('segment_id', '')
        findings.append({**scope, 'stage': run['step'], 'category': issue['category'], 'severity': 'blocking',
                         'chunk_id': segment_id if segment_id.startswith('chunk-') else None,
                         'source_lines': issue.get('source_lines'), 'attempts': 0, 'disposition': 'structure_rejected',
                         'message': '候选译文未通过结构校验。'})
    if not findings and run.get('error'):
        findings.append({**scope, 'stage': run['step'], 'category': run.get('error_id') or run['status'],
                         'severity': 'blocking', 'attempts': 0, 'disposition': 'unresolved', 'message': run['error']})
    return findings
