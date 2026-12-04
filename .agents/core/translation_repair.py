"""Durable candidate budget for one Reading Version and its canonical ranges."""
import uuid

from .workspace_errors import WorkspaceError


PROBLEM_ATTEMPTS = 3
CHUNK_ATTEMPTS = 6


def repair_scope(run, chunk):
    first, last = chunk['source_lines']
    return f"{run['bundle']}:{run['reading_version']}:{first}-{last}"


def _progress(run, chunk, issue, *, attempts, chunk_attempts, disposition, rejection):
    return {'source_id': run['source_id'], 'bundle': run['bundle'], 'reading_version': run['reading_version'],
            'chunk_id': chunk['chunk_id'], 'source_lines': issue['source_lines'], 'category': issue['category'],
            **({'segment_id': chunk['segment_id']} if chunk.get('segment_id') else {}),
            'severity': 'blocking', 'attempts': attempts,
            'remaining': max(0, min(PROBLEM_ATTEMPTS - attempts, CHUNK_ATTEMPTS - chunk_attempts)),
            'chunk_remaining': CHUNK_ATTEMPTS - chunk_attempts,
            'disposition': disposition, 'message': issue['message'],
            'differences': rejection.get('differences', [])}


def _set_progress(run, progress):
    run['translation_repair'] = progress
    run.setdefault('translation_repairs', {})[progress['chunk_id']] = progress
    if progress.get('segment_id'):
        run.setdefault('translation_segment_repairs', {})[progress['segment_id']] = progress


def reserve_repair(run, chunk, baseline, *, scope=None, issues=None):
    chunk_scope = repair_scope(run, chunk)
    ledgers = run.setdefault('repair_ledger', {})
    ledger = ledgers.setdefault(scope or chunk_scope, {'entries': [], 'baselines': {}})
    entries = ledger['entries']
    original_issues = issues if issues is not None else run['check']['blocking'][chunk['chunk_id']]
    saved = ledger['baselines'].setdefault(baseline, {'original_issues': original_issues})
    rejection = saved.get('last_rejection', {})
    # A targeted review can find another issue. The original report stays bound
    # to the live baseline until a candidate passes review and is published.
    issue = rejection.get('next_issue') or saved['original_issues'][0]
    problem = [issue['category']] if scope else [issue['category'], *issue['source_lines']]
    if entries and entries[-1]['disposition'] == 'dispatched':
        if entries[-1]['attempt'] == run['attempt']:
            raise WorkspaceError('reading_repair_busy', '此小段已有一份修订稿正在生成或复核。')
        entries[-1]['disposition'] = 'interrupted'
    attempts = sum(entry['baseline'] == baseline and entry['problem'] == problem for entry in entries)
    chunk_attempts = sum(entry.get('chunk_scope', key) == chunk_scope for key, saved_ledger in ledgers.items()
                         for entry in saved_ledger['entries'])
    if attempts >= PROBLEM_ATTEMPTS or chunk_attempts >= CHUNK_ATTEMPTS:
        _set_progress(run, _progress(run, chunk, issue, attempts=attempts, chunk_attempts=chunk_attempts,
                                    disposition='exhausted', rejection=rejection))
        return None
    progress = _progress(run, chunk, issue, attempts=attempts + 1, chunk_attempts=chunk_attempts + 1,
                         disposition='dispatched', rejection=rejection)
    dispatch = {'id': uuid.uuid4().hex, 'attempt': run['attempt'], 'baseline': baseline, 'problem': problem,
                'disposition': 'dispatched', 'progress': progress, 'chunk_scope': chunk_scope}
    entries.append(dispatch)
    _set_progress(run, progress)
    # This payload is only sent through the repair Runtime path.
    return {**dispatch, 'feedback': {
        'source_id': run['source_id'], 'bundle': run['bundle'], 'reading_version': run['reading_version'],
        'chunk_id': chunk['chunk_id'], 'source_lines': chunk['source_lines'],
        'original_issues': saved['original_issues'], 'issue': issue,
        'rejected_text': rejection.get('text'), 'differences': rejection.get('differences', []),
        'validation_issue': rejection.get('validation_issue'), 'rejected_review': rejection.get('review'),
        'review_error': rejection.get('review_error'),
    }}


def active_repair(run, chunk, baseline, dispatch, *, scope=None):
    ledger = run.get('repair_ledger', {}).get(scope or repair_scope(run, chunk), {})
    entries = ledger.get('entries', [])
    entry = entries[-1] if entries else {}
    if (not dispatch or entry.get('id') != dispatch.get('id') or entry.get('attempt') != run['attempt']
            or entry.get('baseline') != baseline or entry.get('disposition') != 'dispatched'):
        raise WorkspaceError('reading_repair_changed', '小段修订的版本、基线或派发已变化。')
    return ledger, entry


def finish_repair(run, ledger, entry, disposition, *, rejection=None):
    entry['disposition'] = disposition
    progress = {**entry['progress'], 'disposition': disposition}
    if rejection is not None:
        ledger['baselines'][entry['baseline']]['last_rejection'] = rejection
        progress.update(differences=rejection.get('differences', []), message=rejection['message'])
    elif disposition == 'accepted':
        progress.update(differences=[], message='修订已通过结构校验和语义复核。')
    entry['progress'] = progress
    _set_progress(run, progress)
