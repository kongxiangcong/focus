"""Verify merged columns and misassigned captions using the original PDF text layer."""
import json
import re
import subprocess
import sys
import unicodedata
from contextlib import closing
from functools import lru_cache
from pathlib import Path


def _letters(value):
    # For matching only. Never change the archived text, math or quote offsets.
    for match in re.finditer(r'\\[a-zA-Z]+|[^\W_]', value):
        token = match[0]
        if token.startswith('\\'):
            if token[1:] in {'leq', 'geq', 'sim', 'mathcal', 'mathbb', 'mathrm', 'mathbf'}:
                continue
            try:
                token = unicodedata.lookup('GREEK SMALL LETTER ' + token[1:].upper())
            except KeyError:
                pass
        for char in unicodedata.normalize('NFKC', token).casefold():
            if char.isalnum():
                yield char, match.start()


def _boundary(value, left, right):
    # A blank MinerU block is not proof of a continuation. Require an
    # unambiguous join across two substantial, independently read text runs.
    if len(value) > 20000:
        return None
    before = ''.join(c for c, _ in _letters(left))[-32:]
    after = ''.join(c for c, _ in _letters(right))[:32]
    if min(len(before), len(after)) < 24:
        return None
    chars = list(_letters(value))
    text = ''.join(c for c, _ in chars)
    anchor = before + after
    i = text.find(anchor)
    if i < 0 or text.find(anchor, i + 1) >= 0:
        return None
    return chars[i + len(before)][1]


def _caption_box(text, value, width, height):
    # Number alone is not unique: articles often refer to their figures.
    with closing(text.search(value[:24], match_case=True)) as search:
        head = search.get_next()
        if not head or search.get_next():
            return None
    # PDFium's search start and character indices can differ on pages with
    # ligatures. Compare the returned character indices in a bounded window.
    with closing(text.search(value[-20:].strip(), match_case=True)) as search:
        ends = []
        for _ in range(64):
            tail = search.get_next()
            if not tail or tail[0] > head[0] + 1.5 * len(value):
                break
            length = tail[0] + tail[1] - head[0]
            if tail[0] >= head[0] and .65 * len(value) <= length <= 1.5 * len(value):
                ends.append(length)
        if len(ends) != 1:
            return None
        length = ends[0]
    count = text.count_rects(head[0], length)
    if not 0 < count <= 256:
        return None
    x, y, r, b = zip(*(text.get_rect(i) for i in range(count)))
    box = [min(x) / width, 1 - max(b) / height, max(r) / width, 1 - min(y) / height]
    if 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1 and box[3] - box[1] < .25:
        return [round(v, 7) for v in box]
    return None


def _probe(pdf, requests):
    import pypdfium2 as pdfium
    results = []
    with closing(pdfium.PdfDocument(pdf)) as doc:
        for index, box, caption in requests:
            value = None
            if 0 <= index < len(doc):
                with closing(doc[index]) as page, closing(page.get_textpage()) as text:
                    w, h = page.get_size()
                    if w > 0 and h > 0 and not page.get_rotation() and page.get_bbox() == (0, 0, w, h):
                        if caption:
                            value = _caption_box(text, caption, w, h)
                        else:
                            x, y, r, b = box
                            value = text.get_text_bounded(x*w-1, (1-b)*h-1, r*w+1, (1-y)*h+1)
                            if len(value) > 20000:
                                value = None
            results.append(value)
    return results


def _area(row):
    box, index = row.get('bbox'), row.get('page_idx')
    if (type(index) is int and index >= 0 and isinstance(box, list) and len(box) == 4
            and all(type(v) is int for v in box)
            and 0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000):
        return index, tuple(v / 1000 for v in box)
    return None


@lru_cache(maxsize=24)
def _candidates(path, list_hash):
    rows = json.loads(path.read_bytes())
    if not isinstance(rows, list):
        return {}
    previous, probes = None, {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        area = _area(row)
        if row.get('type') == 'text':
            value = row.get('text')
            if (area and value == '' and previous and 0 <= area[0] - previous[0][0] <= 1
                    and area != previous[0]):
                probes[previous] = area
            previous = (area, value) if area and isinstance(value, str) and 48 <= len(value) <= 20000 else None
        elif area and row.get('type') in ('image', 'chart'):
            captions = row.get(row['type'] + '_caption')
            if (isinstance(captions, list) and 1 < len(captions) <= 12
                    and all(isinstance(c, str) and 24 <= len(c) <= 2000 for c in captions)
                    and re.match(r'^(?:Fig(?:ure)?\.?|图)\s*\d+', captions[0], re.I)):
                for caption in captions:
                    probes[area, caption] = None
        if len(probes) > 128:
            return {}
    return probes


@lru_cache(maxsize=24)
def _evidence(pdf, pdf_hash, probes):
    # Only unmatched regions need a native reader. Newly published IR already
    # has the verified geometry. Older Bundles share the result by input hash.
    requests = []
    for (area, value), continuation in probes:
        if continuation is None:
            requests.append((*area, value))
        else:
            requests.extend([(*area, None), (*continuation, None)])
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-X', 'utf8', str(Path(__file__).resolve()), str(pdf)],
            input=json.dumps(requests).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=4, check=True)
        values = iter(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError):
        values = iter([None] * len(requests))
    verified = {}
    for key, continuation in probes:
        if continuation is None:
            # Distinct captions cannot safely inherit a single chart box.
            verified[key] = (None, next(values))
        else:
            first, second = next(values), next(values)
            split = _boundary(key[1], first, second) if first and second else None
            if split:
                verified[key] = (split, continuation)
    return verified


def verified_layout(bundle, markdown, layout):
    """Refine proven regions without changing block IDs, text or saved reading state."""
    from .source_provenance import file_digest, text_fingerprint
    path = bundle / 'mineru/content_list.json'
    try:
        if not layout['blocks'] or not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
            return layout
        candidates = _candidates(path, file_digest(path))
    except (OSError, ValueError, RecursionError):
        return layout
    if not candidates:
        return layout

    def key(block):
        return (block['page'] - 1, tuple(block['bbox'] or ())), markdown[slice(*block['offsets'])]

    pending = {key(b): candidates[key(b)] for b in layout['blocks']
               if len(b['bboxes']) == 1 and key(b) in candidates}
    if not pending:
        return layout
    evidence = _evidence(bundle / 'source.pdf', layout['pdfHash'], tuple(pending.items()))
    blocks = []
    for block in layout['blocks']:
        start, stop = block['offsets']
        correction = evidence.get(key(block)) if len(block['bboxes']) == 1 else None
        if not correction:
            blocks.append(block)
            continue
        split, target = correction
        if split is None:
            blocks.append({**block, 'bbox': target, 'bboxes': [target] if target else []})
        else:
            page, box = target
            if page >= len(layout['pages']):
                blocks.append(block)
                continue
            mid = start + split
            first, last = block['sourceLines']
            line = first + markdown.count('\n', start, mid)
            blocks.append({**block, 'offsets': [start, mid], 'sourceLines': [first, line - int(markdown[mid-1] == '\n')]})
            blocks.append({**block, 'page': page + 1, 'offsets': [mid, stop], 'sourceLines': [line, last],
                           'bbox': list(box), 'bboxes': [list(box)]})
    if blocks == layout['blocks']:
        return layout
    version = text_fingerprint(json.dumps([layout['version'], blocks], sort_keys=True, separators=(',', ':')))
    return {**layout, 'version': version, 'blocks': blocks}


if __name__ == '__main__':
    print(json.dumps(_probe(sys.argv[1], json.load(sys.stdin))))
