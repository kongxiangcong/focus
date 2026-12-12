"""Read-only context, block validation and derived artifacts for close reading."""
import hashlib
import json
import re
from pathlib import Path

PROMPTS = Path(__file__).with_name('prompts')
CATALOG_SPEC = json.loads((PROMPTS / 'chunk_explanation_catalog.json').read_text(encoding='utf-8'))
MAX_BLOCK_BYTES = 16 * 1024


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


INSTRUCTIONS = (PROMPTS / 'chunk_explanation.md').read_text(encoding='utf-8') + '\n组件目录：\n' + canonical(CATALOG_SPEC)
PROMPT_VERSION = digest(INSTRUCTIONS)[:16]


def chunk_scope(chunk, version):
    if not chunk.get('bundleVersion') or chunk['presentationStatus'] == 'translation-required':
        return None
    return {**{k: chunk[k] for k in ('sourceId', 'planId', 'chunkId', 'bundleVersion')},
            'readingVersion': version,
            'contentRevision': digest([chunk[k] for k in ('sourceLines', 'sourceMarkdown', 'translation')])}


def _units(lines, first, last, prefix, role):
    index = {}

    def add(start, stop, kind):
        key = f'{prefix}.L{start}' + (f'-{stop}' if stop != start else '')
        index[key] = dict(lines=[start, stop], quote='\n'.join(lines[start-1:stop]), role=role, kind=kind)

    def table_start(number):
        line = lines[number-1].strip()
        if line.startswith('|'):
            return True
        return (number < last and '|' in line
                and re.fullmatch(r'[ |:\t-]+', lines[number]) is not None
                and '|' in lines[number] and '-' in lines[number])

    i = first
    while i <= last:
        start = i
        line = lines[i-1].strip()
        i += 1
        if not line:
            continue
        fence = re.match(r'^(`{3,}|~{3,})', line)
        if fence or line.startswith('$$'):
            marker = fence[1] if fence else '$$'
            if fence or line == '$$' or not line.endswith('$$'):
                while i <= last:
                    tail = lines[i-1].strip()
                    i += 1
                    if (tail.startswith(marker) if fence else tail.endswith(marker)):
                        break
            kind = 'code_block' if fence else 'math'
        elif re.match(r'<table\b', line, re.I):
            while i < last and '</table>' not in lines[i-1].lower():
                i += 1
            kind = 'table_whole'
        elif table_start(start):
            while i <= last and '|' in lines[i-1]:
                i += 1
            kind = 'table_whole'
            for row in range(start, i):
                if not re.fullmatch(r'[\s|:-]+', lines[row-1]):
                    add(row, row, 'table_row')
        elif line.startswith('#'):
            kind = 'heading'
        else:
            kind = 'prose'
            while (i <= last and (tail := lines[i-1].strip()) and not table_start(i)
                   and not tail.lower().startswith(('<table', '#', '```', '~~~', '$$'))):
                i += 1
        add(start, i-1, kind)
        if kind == 'prose' and i - start > 1:
            for row in range(start, i):
                if lines[row-1].strip().startswith('!['):
                    add(row, row, kind)
    return index


def build_context_pack(chunk, all_chunks, source_blocks, glossary, scope):
    position = next(i for i, item in enumerate(all_chunks) if item['chunk_id'] == chunk['chunkId'])
    first, last = chunk['sourceLines']
    if source_blocks.text(first, last) != chunk['sourceMarkdown']:
        raise ValueError('当前段原文版本已改变')
    lines = source_blocks.lines
    evidence = _units(lines, first, last, 'C', 'current')
    if position:
        start, stop = all_chunks[position-1]['source_lines']
        evidence.update(_units(lines, max(start, stop-19), stop, 'P', 'neighbor_prev'))
    if position+1 < len(all_chunks):
        start, stop = all_chunks[position+1]['source_lines']
        evidence.update(_units(lines, start, min(stop, start+19), 'N', 'neighbor_next'))
    content = chunk['sourceMarkdown'].casefold()
    pack = dict(scope=scope, sectionPath=chunk['sectionPath'], sourceMarkdown=chunk['sourceMarkdown'],
                translation=chunk['translation'], evidenceIndex=evidence,
                glossary=[term for term in glossary if term['source'].casefold() in content])
    return dict(pack, contextPackHash=digest(pack)[:16])


def _matches(value, rule, evidence):
    if 'enum' in rule:
        return value in rule['enum']
    kind = rule['type']
    if kind == 'object':
        fields = rule['properties']
        return (isinstance(value, dict) and value.keys() <= fields.keys()
                and all(key in value for key in rule['required'])
                and all(_matches(v, fields[k], evidence) for k, v in value.items())
                and all(key in evidence for key in value.get('evidence', [])))
    if kind == 'array':
        return (isinstance(value, list) and rule['minItems'] <= len(value) <= rule.get('maxItems', len(value))
                and all(_matches(v, rule['items'], evidence) for v in value))
    if kind == 'string':
        return isinstance(value, str) and bool(value.strip()) and len(value) <= rule.get('maxLength', len(value))
    if kind == 'boolean':
        return type(value) is bool
    return (type(value) in ((int,) if kind == 'integer' else (int, float))
            and rule['minimum'] <= value <= rule['maximum'])


def validate_block(block, evidence_index, seen_ids):
    if not isinstance(block, dict) or not isinstance(kind := block.get('type'), str) or kind not in CATALOG_SPEC:
        return False
    if not _matches(block, CATALOG_SPEC[kind], evidence_index):
        return False
    if len(canonical(block).encode()) > MAX_BLOCK_BYTES or block['id'] in seen_ids:
        return False
    if block.get('illustrative') and not block.get('assumptions'):
        return False
    if kind == 'text' and re.search(r'^\s*(?:`{3,}|~{3,})\s*mermaid\b', block['markdown'], re.I | re.M):
        return False
    if kind == 'flowgraph':
        nodes = {n['id'] for n in block['nodes']}
        groups = {g['id'] for g in block.get('groups', [])}
        if (len(nodes) != len(block['nodes']) or len(groups) != len(block.get('groups', []))
                or any('group' in n and n['group'] not in groups for n in block['nodes'])
                or any(e['from'] == e['to'] or not {e['from'], e['to']} <= nodes for e in block['edges'])):
            return False
    if kind == 'scale' and any(t['start'] >= t['end'] for t in block['tracks']):
        return False
    if kind == 'matrix' and any(len(row['cells']) != len(block['subjects']) for row in block['rows']):
        return False
    if kind in ('sourceTable', 'sourceFigure'):
        quote = evidence_index[block['evidence'][0]]['quote'].strip()
        if kind == 'sourceTable' and re.search(r'!\[|<(?:img|svg|iframe|script)\b', quote, re.I):
            return False
        if kind == 'sourceTable' and not (re.fullmatch(r'<table\b[^>]*>.*</table>', quote, re.I | re.S)
                                          or re.fullmatch(r'\|[^\n]+\|[ \t]*\r?\n[| :\t-]+\|(?:[ \t]*\r?\n[ \t]*\|[^\n]+\|)+', quote)):
            return False
        if kind == 'sourceFigure' and '..' in quote:
            return False
        if kind == 'sourceFigure' and not re.fullmatch(r'!\[[^\]]*\]\((?:\./)?images/[\w. /-]+\)', quote):
            return False
    if kind == 'formula' and any(re.search(r'[\r\n$]', part) for part in [block['latex'], *(t['symbol'] for t in block['terms'])]):
        return False
    seen_ids.add(block['id'])
    return True


class NdjsonLineFramer:
    def __init__(self, evidence, accept):
        self.evidence = evidence
        self.accept = accept
        self.seen = set()
        self.rejected = 0
        self.pending = ''
        self.overflow = False

    def feed(self, delta):
        parts = delta.split('\n')
        for i, part in enumerate(parts):
            if not self.overflow:
                self.pending += part
                if len(self.pending) > MAX_BLOCK_BYTES:
                    self.overflow = True
                    self.pending = ''
            if i < len(parts)-1:
                self.finish()

    def finish(self):
        line = self.pending.strip()
        self.pending = ''
        if self.overflow:
            self.overflow = False
            self.rejected += 1
            return
        if not line or re.fullmatch(r'```(?:json|ndjson|jsonl)?', line, re.I):
            return
        try:
            block = json.loads(line)
            if validate_block(block, self.evidence, self.seen):
                self.accept(block)
                return
        except (ValueError, RecursionError):
            pass
        self.rejected += 1


def cache_path(workspace, scope):
    return (workspace / 'sources' / scope['sourceId'] / 'reading' / 'explanations' / str(scope['readingVersion'])
            / scope['planId'] / (scope['chunkId'] + '.json'))


def cached_record(path, pack, question=None):
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        seen = set()
        if (isinstance(record, dict) and record.get('schemaVersion') == 2 and record.get('scope') == pack['scope']
                and record.get('contextPackHash') == pack['contextPackHash'] and record.get('promptVersion') == PROMPT_VERSION
                and record['question'] == question and record['evidenceIndex'] == pack['evidenceIndex']
                and isinstance(record['completedAt'], str) and isinstance(record['blocks'], list) and record['blocks']
                and all(validate_block(b, pack['evidenceIndex'], seen) for b in record['blocks'])):
            return record
    except (OSError, KeyError, ValueError, RecursionError):
        pass
    return None


# Discussion illustrations use the same vocabulary, but only citations issued
# for this turn may bind them. No generated Markdown, URLs or measured axes.
DISCUSSION_KINDS = ('matrix', 'decision', 'timeline', 'formula', 'sourceTable', 'sourceFigure', 'layers')
ILLUSTRATE = dict(name='focus_illustrate',
    description='Compose one static explanation after citing supporting passages. Use the returned markers in the following answer paragraph.',
    inputSchema=dict(type='object', required=['block'], additionalProperties=False,
                     properties={'block': {'anyOf': [CATALOG_SPEC[k] for k in DISCUSSION_KINDS]}}))


def register_illustration(discussion, candidate):
    block = candidate.get('block') if isinstance(candidate, dict) else None
    pending = discussion.setdefault('illustrations', [])
    refs = {k: dict(quote=r['quote']['exact']) for k, r in discussion.get('evidence', {}).items()
            if r['relation'] == 'supports' and r['sourceId'] == discussion['sourceId']
            and r['bundleVersion'] == discussion['bundle']}
    if (len(pending) >= 4 or not isinstance(block, dict) or block.get('type') not in DISCUSSION_KINDS
            or not validate_block(block, refs, {entry['block']['id'] for entry in pending})):
        raise ValueError('Invalid illustration or missing supporting citation. Keep the answer readable in plain text.')

    def citations(value):
        if isinstance(value, list):
            for child in value:
                yield from citations(child)
        elif isinstance(value, dict):
            yield from value.get('evidence', [])
            for child in value.values():
                yield from citations(child)

    ids = list(dict.fromkeys(citations(block)))
    pending.append(dict(block=block, ids=ids))
    return dict(markers=[discussion['evidence'][key]['marker'] for key in ids])


def attach_illustrations(message, discussion):
    message.pop('illustrations', None)
    order = {ref['evidenceId']: i for i, ref in enumerate(message['evidence'])}
    for item in discussion.get('illustrations', []):
        if all(key in order for key in item['ids']):
            message.setdefault('illustrations', []).append(dict(
                after=max(item['ids'], key=order.get), block=item['block'], revision=message['answerRevision']))
