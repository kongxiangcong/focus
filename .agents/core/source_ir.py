"""Build and serialize the ordered, source-anchored Parser Bundle representation."""
import html
import re
from collections import Counter

from .pdf_layout import archive_layout, project_pdf_layout
from .pdf_text_regions import verified_layout
from .source_ir_document import IR_FILE, IR_VERSION, IRSerializer, load_source_ir, project_source_blocks
from .source_markdown import MARKDOWN_IMAGE_RE, MarkdownBlocks
from .source_provenance import SOURCE_ORIGINALS, bundle_fingerprint, file_digest, quote_fingerprint
from .workspace_documents import replace_text, write_document
from .workspace_lifecycle import require_write


def _block_kind(markdown, is_heading):
    text = markdown.lstrip()
    if is_heading:
        return 'heading'
    if MARKDOWN_IMAGE_RE.search(text):
        return 'image'
    if text.startswith(('$$', '\\[')):
        return 'equation'
    if text.startswith(('```', '~~~')):
        return 'code'
    if re.match(r'<table\b', text, re.I) or re.search(r'^\s*\|?[\s:\-]+\|[\s:\-]+', text, re.M):
        return 'table'
    if re.match(r'(?:[-*+] |\d+[.)] )', text):
        return 'list'
    return 'paragraph'


def _plain_text(markdown, kind):
    if kind == 'code':
        rows = markdown.split('\n')
        if re.fullmatch(r'\s*(?:`{3,}|~{3,})\s*', rows[-1]):
            rows.pop()
        return ' '.join(' '.join(rows[1:]).split())
    if kind == 'heading' and '\n' in markdown:
        markdown = markdown.rsplit('\n', 1)[0]
    text = re.sub(r'^ {0,3}(?:#{1,6}\s+|>\s*)', '', markdown, flags=re.M)
    text = re.sub(r'!?\[([^\[\]]*)\]\((?:[^()]|\([^()]*\))*\)', r'\1', text)
    text = re.sub(r'(\*\*\*|___|\*\*|__|\*|_|~~|`+|\$\$|\$)(?=\S)([^\n]+?)(?<=\S)\1', r'\2', text)
    if kind == 'table':
        text = re.sub(r'</?(?:table|thead|tbody|tfoot|tr|th|td)\b[^>]*>', ' ', text, flags=re.I)
    if kind == 'equation':
        text = text.removeprefix('$$').removesuffix('$$').removeprefix('\\[').removesuffix('\\]')
    return ' '.join(html.unescape(text).split())


def _pdf_anchor(fragments, start, end):
    regions = []
    for fragment in fragments:
        left, right = fragment['offsets']
        if left >= end or right <= start:
            continue
        regions.append({'page_index': fragment['page'] - 1, 'bboxes': fragment['bboxes'],
                        'raw_block_ref': fragment['blockId'],
                        'char_span': {'start': max(start, left), 'end': min(end, right)}})
    if not regions:
        return None
    first = regions[0]['page_index']
    has_boxes = any(region['bboxes'] for region in regions)
    return {'page_index': first, 'page_number': first + 1, 'regions': regions,
            'coord_space': 'normalized_top_left' if has_boxes else None,
            'confidence': 'exact_ir' if has_boxes else 'page'}


def build_source_ir(bundle, markdown, *, source_kind, html_spans=()):
    """Build v1 with 1-based inclusive lines and half-open Markdown character bounds.

    Converted HTML spans are in Markdown order with selectors for the archived DOM.
    Separators preserve Markdown whitespace between the authored blocks.
    """
    markdown = markdown.replace('\r\n', '\n').replace('\r', '\n')
    pdf = verified_layout(bundle, markdown, archive_layout(bundle, markdown)) if source_kind == 'paper_pdf' else None
    source = MarkdownBlocks(markdown, pdf=pdf)
    fragments = sorted(pdf['blocks'], key=lambda item: item['offsets']) if pdf else []
    blocks, sections = [], {}
    counts = Counter()
    cursor = fragment_index = html_index = 0
    for block in source.blocks:
        start, end = block['offsets']
        # A PDF caption can be separated from its image by a hard line
        # break. Archive that LF in the next separator, not in the image.
        if pdf and end > start and markdown[end - 1] == '\n':
            end = start + len(markdown[start:end].rstrip('\n'))
            if end == start:
                continue
        first, last = source.line_span(start, end)
        base_id = block['block_id']
        counts[base_id] += 1
        block_id = base_id if counts[base_id] == 1 else f'{base_id}/{counts[base_id]}'
        section_ids = source.section_ids[first - 1]
        section_path = source.section_paths[first - 1]
        while fragment_index < len(fragments) and fragments[fragment_index]['offsets'][1] <= start:
            fragment_index += 1
        fragment_end = fragment_index
        while fragment_end < len(fragments) and fragments[fragment_end]['offsets'][0] < end:
            fragment_end += 1
        while html_index < len(html_spans) and html_spans[html_index][1] <= start:
            html_index += 1
        html_end = html_index
        while html_end < len(html_spans) and html_spans[html_end][0] < end:
            html_end += 1
        selectors = list(dict.fromkeys(selector for _, _, selector in html_spans[html_index:html_end]))
        for depth, section_id in enumerate(section_ids):
            if section_id not in sections:
                heading_line = int(section_id.removeprefix('section-'))
                heading = source.headings[heading_line]
                sections[section_id] = {
                    'section_id': section_id, 'parent_id': section_ids[depth - 1] if depth else None,
                    'level': heading.level, 'title': section_path[depth],
                    'source_lines': [heading_line, last], 'block_ids': [],
                }
            sections[section_id]['source_lines'][1] = last
            sections[section_id]['block_ids'].append(block_id)
        text = markdown[start:end]
        kind = _block_kind(text, section_ids[-1:] == (f'section-{first}',))
        blocks.append({
            'block_id': block_id, 'order': len(blocks) + 1, 'kind': kind,
            'section_id': section_ids[-1] if section_ids else None, 'section_path': list(section_path),
            'markdown': text, 'separator_before': markdown[cursor:start],
            'plain_text': _plain_text(text, kind), 'quote_hash': quote_fingerprint(text),
            'anchors': {
                'markdown': {'source_lines': [first, last], 'char_span': {'start': start, 'end': end}},
                'pdf': _pdf_anchor(fragments[fragment_index:fragment_end], start, end),
                'html': {'parser': 'lxml', 'selectors': selectors} if selectors else None,
            },
        })
        cursor = end
    pages = [
        {'page_index': page['page'] - 1, 'page_number': page['page'], 'unit': 'pt',
         **{key: page[key] for key in ('width', 'height', 'rotation') if key in page}}
        for page in pdf['pages']
    ] if pdf else []
    ir = {
        'ir_version': IR_VERSION, 'source_kind': source_kind,
        'source_version': file_digest(bundle / SOURCE_ORIGINALS[source_kind]),
        'layout_version': None, 'coord_standard': 'normalized_top_left_v1' if pdf else None,
        'pages': pages, 'sections': list(sections.values()), 'blocks': blocks,
        'trailing_separator': markdown[cursor:],
    }
    ir['bundle_version'] = bundle_fingerprint(bundle, markdown=IRSerializer.markdown(ir).encode('utf-8'))
    if pdf:
        ir['layout_version'] = project_pdf_layout(bundle, ir, markdown)['version']
    return ir


def publish_source_ir(bundle, ir):
    """Materialize canonical Markdown and its IR in the unregistered candidate."""
    content = bundle / 'content.md'
    require_write(content)
    replace_text(content, IRSerializer.markdown(ir), newline="\n")
    write_document(bundle / IR_FILE, ir)


def publish_pdf_source_ir(bundle):
    content = bundle / 'content.md'
    markdown = content.read_bytes().decode('utf-8')
    ir = load_source_ir(bundle, markdown)
    if ir is None or ir['source_kind'] != 'paper_pdf':
        publish_source_ir(bundle, build_source_ir(bundle, markdown, source_kind='paper_pdf'))
