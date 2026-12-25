"""The translated Source Document and its canonical Markdown locations."""
from bisect import bisect_right

from .reading_workspace import WorkspaceError, _read_document, _write_document
from .source_blocks import projected_blocks
from .source_provenance import cached_bundle_read
from .source_markdown import (
    MATH_RE, image_targets, normalize_translation_spacing, protected_source_ranges, source_headings, source_lines,
    translation_text_bounds, trim_translation, verbatim_ranges,
)


_MARKUP_LABELS = {'image': '图片链接', 'inline_math': '行内公式',
                  'block_math': '块级公式', 'verbatim': '原样保留的内容'}


@cached_bundle_read
def _protected(markdown):
    spans = []
    cursor = 0
    for start, end in sorted(verbatim_ranges(markdown), key=lambda span: (span[0], -span[1])) + [(len(markdown), len(markdown))]:
        if start < cursor:
            continue
        spans.extend((match.start(), match.end(), 'block_math' if match['block'] else 'inline_math', match[0])
                     for match in MATH_RE.finditer(markdown, cursor, start))
        if start < end:
            token = markdown[start:end]
            spans.append((start, end, 'block_math' if token.lstrip().startswith(('$$', '\\[')) else 'verbatim', token))
        cursor = end
    spans.extend((start, end, 'image', target) for start, end, target in image_targets(markdown))
    result = []
    cursor = 0
    for start, end, category, token in sorted(spans, key=lambda part: (part[0], -part[1])):
        if start >= cursor:
            result.append((category, token))
            cursor = end
    return tuple(result)


def _sequence_differences(expected, actual):
    if expected == actual:
        return []
    rows, columns = len(expected), len(actual)
    # Prefer the fewest edits, then preserve the most exactly matching tokens.
    # A replacement pairs tokens of the same kind only.
    edit = rows + columns + 1
    scores = [[0] * (columns + 1) for _ in range(rows + 1)]
    for i in range(rows, -1, -1):
        for j in range(columns, -1, -1):
            if i == rows:
                scores[i][j] = (columns - j) * edit
            elif j == columns:
                scores[i][j] = (rows - i) * edit
            else:
                score = edit + min(scores[i + 1][j], scores[i][j + 1])
                if expected[i][0] == actual[j][0]:
                    cost = -1 if expected[i] == actual[j] else edit
                    score = min(score, cost + scores[i + 1][j + 1])
                scores[i][j] = score
    differences = []
    indexes = dict.fromkeys(_MARKUP_LABELS, 0)
    i = j = 0
    while i < rows or j < columns:
        left = expected[i] if i < rows else (None, None)
        right = actual[j] if j < columns else (None, None)
        paired = i < rows and j < columns and left[0] == right[0]
        if paired and left == right and scores[i][j] == scores[i + 1][j + 1] - 1:
            indexes[left[0]] += 1
            i += 1
            j += 1
            continue
        if paired and scores[i][j] == edit + scores[i + 1][j + 1]:
            category, change, old, new = left[0], 'replaced', left[1], right[1]
            i += 1
            j += 1
        elif i < rows and scores[i][j] == edit + scores[i + 1][j]:
            category, change, old, new = left[0], 'missing', left[1], None
            i += 1
        else:
            category, change, old, new = right[0], 'added', None, right[1]
            j += 1
        differences.append({'category': category, 'change': change, 'index': indexes[category],
                            'expected': old, 'actual': new})
        if old is not None:
            indexes[category] += 1
    return differences


def _markup_differences(expected, actual):
    if expected == actual:
        return []
    ordered = []
    for category in _MARKUP_LABELS:
        positions = [index for index, item in enumerate(expected) if item[0] == category]
        before = [expected[index] for index in positions]
        after = [item for item in actual if item[0] == category]
        for difference in _sequence_differences(before, after):
            index = difference['index']
            position = positions[index] if index < len(positions) else len(expected)
            ordered.append((position, difference))
    return [difference for _, difference in sorted(ordered, key=lambda item: item[0])]


def _segment(source, blocks, start, end, *, original=False, coarse=False):
    ids = list(dict.fromkeys(block['block_id'] for block in blocks if block['offsets'][0] < end))
    return {
        'id': f'md-{start}-{end}',
        'blockIds': ids,
        'sourceLines': source.line_span(start, end),
        'sourceOffsets': [start, end],
        'granularity': 'source' if original else 'group' if coarse else 'block',
    }


class TranslationIssue(WorkspaceError):
    def __init__(self, category, message, segment=None, **details):
        self.issue = {"category": category, **details}
        if segment:
            first, last = segment["sourceLines"]
            self.issue.update(segment_id=segment["id"], source_lines=[first, last])
            message = f"原文第 {first}–{last} 行：{message}"
        super().__init__("translation_invalid", message)


class SourceTranslation:
    def __init__(self, root, bundle, source_id, bundle_version, reading_version, *, source=None, path=None):
        self.bundle = bundle
        self.source = source if source is not None else projected_blocks(bundle)
        self.source_id = source_id
        self.bundle_version = bundle_version
        self.reading_version = reading_version
        self.path = path if path is not None else root / 'reading' / 'translations' / f'{reading_version}.json'
        self.ends = [block['offsets'][1] for block in self.source.blocks]

    def result(self, status, segments=()):
        return {'status': status, 'bundleVersion': self.bundle_version,
                'readingVersion': self.reading_version, 'segments': list(segments)}

    def load(self, *, validate_markup=True):
        if not self.path.is_file():
            return None
        try:
            value = _read_document(self.path)
        except WorkspaceError:
            return None
        if (value.get('sourceId') != self.source_id or value.get('status') != 'ready'
                or value.get('bundleVersion') != self.bundle_version
                or value.get('readingVersion') != self.reading_version
                or not self._valid(value.get('segments'))):
            return None
        if validate_markup:
            try:
                for segment in value['segments']:
                    self.validate_segment(segment, segment['text'])
            except TranslationIssue:
                return None
        return value

    def _covering_blocks(self, start, end):
        left = bisect_right(self.ends, start)
        for index in range(left, len(self.source.blocks)):
            block = self.source.blocks[index]
            if block['offsets'][0] >= end:
                break
            yield block

    def _valid(self, segments):
        if not isinstance(segments, list):
            return False
        cursor = 0
        for segment in segments:
            if not isinstance(segment, dict):
                return False
            bounds = segment.get('sourceOffsets')
            granularity = segment.get('granularity')
            if (not isinstance(bounds, list) or len(bounds) != 2 or any(type(n) is not int for n in bounds)
                    or 'text' not in segment or granularity not in ('block', 'group', 'source')):
                return False
            start, end = bounds
            if not (cursor <= start < end <= len(self.source.markdown)) or self.source.markdown[cursor:start].strip():
                return False
            blocks = list(self._covering_blocks(start, end))
            if granularity == 'block' and (len(blocks) != 1 or blocks[0]['offsets'] != bounds):
                return False
            expected = _segment(self.source, blocks, start, end,
                                original=granularity == 'source', coarse=granularity == 'group')
            if any(segment.get(key) != value for key, value in expected.items()):
                return False
            cursor = end
        return not self.source.markdown[cursor:].strip()

    def validate_segments(self, segments):
        if not self._valid(segments):
            raise WorkspaceError('translation_invalid', '译文及映射须覆盖有序、可验证的整篇原文范围。')
        for segment in segments:
            self.validate_segment(segment, segment['text'])

    def save(self, segments, *, run_id, glossary_revision=None):
        self.validate_segments(segments)
        value = {'sourceId': self.source_id, 'preparationId': run_id, **self.result('ready', segments)}
        if glossary_revision is not None:
            value['glossaryRevision'] = glossary_revision
        _write_document(self.path, value)
        return value

    def interval(self, lines):
        start, end = lines
        return self.source.starts[start - 1], self.source.starts[end] - 1

    def segments(self, start, end, *, translated=None, original=False):
        source = self.source
        blocks = self._covering_blocks(start, end)
        if translated is not None:
            return [{**_segment(source, blocks, start, end, coarse=True), 'text': translated}]
        result = []
        for block in blocks:
            first, last = block['offsets']
            low, high = max(first, start), min(last, end)
            text = source.markdown[low:high]
            if not text.strip():
                continue
            preserve = original or text.lstrip().startswith(('~~~', '```', '$$', '\\[', '|', '<table'))
            result.append({**_segment(source, [block], low, high, original=preserve,
                                      coarse=(low != first or high != last)),
                           'text': text if preserve else None})
        return result

    def render(self, segments, start, end):
        projection = self.project(segments, start, end)
        return projection[0] if projection is not None else None

    def revised_segments(self, asset, segment_id, text, *, mark_revised=True):
        target = next((segment for segment in asset['segments'] if segment['id'] == segment_id), None)
        if target is None or target['granularity'] == 'source':
            raise TranslationIssue('source_range', '修订须对应一个可翻译的原文译段。')
        revised = dict(target)
        self.add_candidates([revised], [{'id': segment_id, 'text': text}], revising=mark_revised)
        return [revised if segment['id'] == segment_id else segment for segment in asset['segments']]

    def project(self, segments, start, end):
        """Return the Chunk translation and each segment's offset within it."""
        pieces = []
        offsets = {}
        cursor = start
        length = 0
        for segment in self.overlapping_segments(segments, start, end):
            first, last = segment['sourceOffsets']
            # A new Plan can divide an existing translated segment. Keep its
            # whole text in every intersecting Chunk, with its original mapping.
            separator = self.source.markdown[cursor:first]
            if separator.strip():
                return None
            length += len(separator)
            offsets[segment['id']] = length
            pieces.extend([separator, segment['text']])
            length += len(segment['text'])
            cursor = last
        if not pieces or self.source.markdown[cursor:end].strip():
            return None
        text = ''.join(pieces)
        leading, end = translation_text_bounds(text)
        return text[leading:end], {segment_id: offset - leading for segment_id, offset in offsets.items()}

    @staticmethod
    def overlapping_segments(segments, start, end):
        left = bisect_right(segments, start, key=lambda segment: segment['sourceOffsets'][1])
        for index in range(left, len(segments)):
            segment = segments[index]
            if segment['sourceOffsets'][0] >= end:
                break
            yield segment

    def add_candidates(self, segments, candidates, *, revising=False):
        if not isinstance(candidates, list) or len(candidates) != len(segments):
            actual = len(candidates) if isinstance(candidates, list) else None
            raise TranslationIssue("batch_shape", f"须返回含 {len(segments)} 个译段的数组。",
                                   expected=len(segments), actual=actual)
        for segment, candidate in zip(segments, candidates):
            if not isinstance(candidate, dict) or candidate.get("id") != segment["id"]:
                raise TranslationIssue("segment_order", f"此处应返回译段 {segment['id']}。", segment,
                                       expected=segment["id"], actual=candidate.get("id") if isinstance(candidate, dict) else None)
            if not isinstance(candidate.get("text"), str) or not candidate["text"].strip():
                raise TranslationIssue("empty_text", "译文不能为空。", segment)
            self.validate_segment(segment, trim_translation(candidate['text']))
        for segment, candidate in zip(segments, candidates):
            text = trim_translation(normalize_translation_spacing(candidate['text']))
            if revising and text != segment['text']:
                segment['revised'] = True
            segment['text'] = text

    @staticmethod
    def validate_markup(original, text, segment=None):
        differences = _markup_differences(_protected(original), _protected(text))
        if differences:
            first = differences[0]
            category = first['category']
            message = (f"{len(differences)} 项受保护内容不匹配。首项为{_MARKUP_LABELS[category]}，"
                       f"期望 {(first['expected'] or '无')[:100]}，实际 {(first['actual'] or '无')[:100]}。")
            raise TranslationIssue(category, message, segment, index=first['index'],
                                   expected=first['expected'], actual=first['actual'], differences=differences)

    def validate_segment(self, segment, text):
        original = self.source.markdown[slice(*segment['sourceOffsets'])]
        if not isinstance(text, str) or not text.strip():
            raise TranslationIssue('empty_text', '译文不能为空。', segment)
        if original == text:
            return
        if segment.get('granularity') == 'source':
            raise TranslationIssue('verbatim', '直接阅读原文的译段必须与规范 Markdown 一致。', segment)
        self.validate_markup(original, text, segment)
        original_lines = source_lines(original)
        text_lines = source_lines(text)
        expected = [h.level for h in source_headings(original_lines, protected_source_ranges(original_lines, strict=False)).values()]
        actual = [h.level for h in source_headings(text_lines, protected_source_ranges(text_lines, strict=False)).values()]
        if actual != expected:
            index = next((i for i, (left, right) in enumerate(zip(expected, actual)) if left != right),
                         min(len(expected), len(actual)))
            raise TranslationIssue('heading_level', '译段必须保留原文标题层级。', segment,
                                   expected='#' * expected[index] if index < len(expected) else None,
                                   actual='#' * actual[index] if index < len(actual) else None)
