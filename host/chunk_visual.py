"""Bind a completed close-reading passage and its original source spans to visual v1."""
import hashlib
import json
import re

from core.reading_workspace import _read_document, WorkspaceError

from .answer_visual import VisualRejected, table_at


def chunk_scope(chunk, version):
    if not chunk.get('bundleVersion') or chunk['presentationStatus'] == 'translation-required':
        return None
    output = [chunk['sourceLines'], chunk['sourceMarkdown'], chunk['translation']]
    revision = hashlib.sha256(json.dumps(output, ensure_ascii=False).encode()).hexdigest()
    return dict(sourceId=chunk['sourceId'], bundleVersion=chunk['bundleVersion'],
                discussionId=f"reading:{version}:{chunk['planId']}", messageId=chunk['chunkId'], answerRevision=revision)


def visual_path(workspace, chunk, version):
    return (workspace / 'sources' / chunk['sourceId'] / 'reading' / 'visuals' / str(version)
            / chunk['planId'] / (chunk['chunkId'] + '.json'))


def cached_visual(path, scope):
    try:
        cached = _read_document(path, default={})
    except (ValueError, WorkspaceError, OSError):
        return None
    visual, refs = cached.get('visual'), cached.get('visualEvidence')
    if (isinstance(visual, dict) and isinstance(refs, dict)
            and all(visual.get(k) == v for k, v in scope.items())
            and all(isinstance(r, dict) and type(r.get('line')) is int and isinstance(r.get('quote'), str) for r in refs.values())):
        return dict(visual=visual, visualEvidence=refs)
    return None


def chunk_inputs(chunk, scope, source):
    first, last = chunk['sourceLines']
    if source.text(first, last) != chunk['sourceMarkdown'] or source.starts[first - 1] != chunk['sourceOffset']:
        raise VisualRejected('evidence')
    refs = []
    lines = source.lines
    for i in range(first - 1, last):
        line = lines[i].strip()
        if not line or line.startswith(('#', '![')):
            continue
        if line.startswith('|'):
            try:
                start, rows, caption = table_at(lines, i)
                # Header, body and caption must all belong to this passage.
                _, _, local_caption = table_at(lines[first-1:last], i-first+1)
                if start < first-1 or start + len(rows) > last or caption != local_caption or i < start + 2:
                    continue
            except VisualRejected:
                continue
            quotes = [line]
        else:
            quotes = re.split(r'(?<=[.!?])\s+|(?<=[。！？])', line)
        for j, quote in enumerate(quotes):
            if quote.strip() and line.count(quote) == 1:
                refs.append(dict(**scope, evidenceId=f'L{i+1}.{j+1}', relation='supports', sourceLines=[i+1, i+1],
                                 quote={'exact': quote}))
    pages = [(*source.line_span(*fragment['offsets']), fragment['page']) for fragment in (source.pdf or {}).get('blocks', [])]
    return dict(scope=scope, question='Show only quantitative comparisons or explicit dependencies in this passage.',
                body=chunk['translation'] or chunk['sourceMarkdown'], evidence=refs, markdown=source.markdown, pages=pages)
