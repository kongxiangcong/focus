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
    repairs = {key: progress for key, progress in run.get('translation_repairs', {}).items()
               if not progress.get('segment_id')}
    repairs.update(run.get('translation_segment_repairs', {}))
    for severity in SEVERITIES:
        for chunk_id, issues in check.get(severity, {}).items():
            for issue in issues:
                progress = next((item for item in repairs.values()
                    if severity == 'blocking' and item['chunk_id'] == chunk_id
                    and item['category'] == issue['category'] and item['source_lines'] == issue['source_lines']
                    and item['disposition'] != 'accepted'), {})
                findings.append({**scope, 'chunk_id': chunk_id,
                    **({'segment_id': issue['segment_id']} if issue.get('segment_id') else {}),
                    **({'remaining': progress['remaining']} if 'remaining' in progress else {}),
                    'stage': 'repair' if progress else 'check', 'source_lines': issue['source_lines'],
                    'category': issue['category'], 'severity': severity, 'message': issue['message'][:500],
                    'attempts': progress.get('attempts', 0),
                    'disposition': progress.get('disposition') or ('unresolved' if severity == 'blocking' else 'recorded')})
    for key, finding in run.get('translation_recovery', {}).items():
        progress = repairs.get(key, {})
        findings.append({**scope, 'attempts': progress.get('attempts', 0), **finding,
                         **({'remaining': progress['remaining']} if 'remaining' in progress else {})})
    for progress in repairs.values():
        differences = progress.get('differences', [])
        if not differences:
            continue
        category = differences[0]['category']
        findings.append({**scope, 'chunk_id': progress['chunk_id'], 'stage': 'repair',
                         **({'segment_id': progress['segment_id']} if progress.get('segment_id') else {}),
                         'remaining': progress['remaining'], 'source_lines': progress['source_lines'], 'category': category, 'severity': 'blocking',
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
