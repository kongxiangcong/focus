"""Validate model quality reports against the source and translation under review."""
import re

from .workspace_errors import WorkspaceError


SEVERITIES = ('blocking', 'advisory', 'source_issues')
BLOCKING_CATEGORIES = {'omission', 'comparison', 'reversal', 'number', 'meaning'}
ADVISORY_CATEGORIES = {'format', 'wording'}
SOURCE_CATEGORIES = {'source_ocr', 'source_conflict', 'source_other'}
CATEGORIES = (BLOCKING_CATEGORIES | ADVISORY_CATEGORIES | SOURCE_CATEGORIES
              | {'terminology', 'reference', 'continuity', 'other'})


def _invalid(message):
    return WorkspaceError('reading_check_invalid', message)


def _legacy_category(message):
    if re.search(r'^(?:原文|来源|source\b).*(?:OCR|冲突|矛盾|拼写错误|conflict|typo)', message, re.I):
        return 'source_ocr' if 'ocr' in message.lower() else 'source_conflict'
    for category, pattern in (
        ('omission', r'漏译|未译|缺失|omission|untranslated'),
        ('reversal', r'反转|颠倒|倒置|revers'),
        ('comparison', r'比较对象|比较方向|comparis'),
        ('number', r'数字译错|数值有误|wrong number'),
        ('format', r'空格|标点|排版|spacing|punctuation'),
        ('wording', r'措辞|润色|更流畅|wording|stylistic'),
        ('terminology', r'术语|terminolog'),
    ):
        if re.search(pattern, message, re.I):
            return category
    return 'other'


def _severity(category, proposed):
    if category in SOURCE_CATEGORIES:
        return 'source_issues'
    if category in BLOCKING_CATEGORIES:
        return 'blocking'
    if proposed == 'source_issues':
        return 'source_issues'
    if category in ADVISORY_CATEGORIES:
        return 'advisory'
    return proposed


def _issue(value, chunk, proposed):
    legacy = isinstance(value, str)
    if legacy:
        value = {'message': value, 'category': _legacy_category(value)}
    message = value.get('message') if isinstance(value, dict) else None
    if not isinstance(message, str) or not message.strip():
        raise _invalid('译文质检意见缺少具体原因。')
    category = value.get('category', 'other')
    if not isinstance(category, str) or category not in CATEGORIES:
        category = 'other'
    severity = _severity(category, proposed)
    if chunk['status'] == 'source_ready' and severity != 'source_issues':
        raise _invalid('直接阅读原文的小段只能记录原文问题。')
    lines = value.get('source_lines', chunk['source_lines'])
    first, last = chunk['source_lines']
    if (not isinstance(lines, list) or len(lines) != 2 or any(type(line) is not int for line in lines)
            or not first <= lines[0] <= lines[1] <= last):
        raise _invalid('译文质检意见未定位到小段内的原文行范围。')
    original = '\n'.join(chunk['source_text'].split('\n')[lines[0] - first:lines[1] - first + 1])
    translation = chunk['translation'] or ''
    source_quote = value.get('source_quote', original.strip()[:160] if legacy else '')
    translation_quote = value.get('translation_quote', translation.strip()[:160] if legacy else '')
    if (not isinstance(source_quote, str) or source_quote not in original
            or not isinstance(translation_quote, str) or translation_quote not in translation):
        raise _invalid('译文质检意见的引文与小段原文或译文不符。')
    if severity == 'blocking' and (not source_quote.strip() or not translation_quote.strip()):
        raise _invalid('阻断阅读的质检意见须同时定位原文和译文。')
    issue = {'category': category, 'severity': severity, 'source_lines': lines,
             'source_quote': source_quote, 'translation_quote': translation_quote, 'message': message.strip()}
    segment_id = value.get('segment_id')
    if segment_id is not None:
        if not isinstance(segment_id, str) or not any(
                segment['id'] == segment_id and lines[0] <= segment['sourceLines'][1]
                and segment['sourceLines'][0] <= lines[1] and source_quote in segment['source_text']
                for segment in chunk.get('translation_segments', ())):
            raise _invalid('译文质检意见未定位到匹配的原文译段。')
        issue['segment_id'] = segment_id
    return severity, issue


def saved_quality_findings(check, *, chunk_id=None):
    """Read both historical text opinions and current structured findings."""
    for severity in SEVERITIES:
        group = 'issues' if severity == 'blocking' and 'blocking' not in check else severity
        for key, items in check.get(group, {}).items():
            if chunk_id is not None and key != chunk_id:
                continue
            for item in items if isinstance(items, list) else [items]:
                if isinstance(item, str):
                    item = {'category': _legacy_category(item), 'message': item, 'source_lines': None}
                yield severity, key, item


def quality_report(groups, coverage):
    blocking = groups['blocking']
    return {**groups, 'coverage': coverage, 'passed': not blocking,
            'issues': {key: items[0]['message'] for key, items in blocking.items()}}


def normalize_quality_report(report, chunks):
    """Require complete coverage and let Core derive readiness from classified issues."""
    if not isinstance(report, dict):
        raise _invalid('译文质检报告格式无效。')
    by_id = {chunk['chunk_id']: chunk for chunk in chunks}
    coverage = report.get('coverage')
    if (not isinstance(coverage, list) or len(coverage) != len(by_id)
            or any(not isinstance(key, str) for key in coverage) or set(coverage) != by_id.keys()):
        raise _invalid('译文质检未覆盖全部指定小段。')
    structured = 'blocking' in report and 'advisory' in report
    if not structured and (type(report.get('passed')) is not bool or not isinstance(report.get('issues'), dict)
                           or (not report['passed'] and not any(report.get(group) for group in
                                                               ('issues', 'advisory', 'source_issues')))):
        raise _invalid('译文质检报告缺少可分类的结果。')
    normalized = {severity: {} for severity in SEVERITIES}
    for proposed in SEVERITIES:
        name = 'issues' if proposed == 'blocking' and not structured else proposed
        group = report.get(name, {})
        if not isinstance(group, dict) or group.keys() - by_id.keys():
            raise _invalid('译文质检意见的小段身份无效。')
        for key, items in group.items():
            for item in items if isinstance(items, list) else [items]:
                severity, issue = _issue(item, by_id[key], proposed)
                normalized[severity].setdefault(key, []).append(issue)
    return quality_report(normalized, coverage)


def replace_chunk_review(report, chunk_id, review):
    groups = {severity: {**report[severity]} for severity in SEVERITIES}
    for severity, group in groups.items():
        group.pop(chunk_id, None)
        group.update(review[severity])
    return quality_report(groups, report['coverage'])
