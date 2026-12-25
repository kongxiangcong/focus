"""Choose a human title from the document, independently of its staging path."""
import html
import json
import re
import unicodedata

from .workspace_errors import WorkspaceError


def clean_title(value):
    if not isinstance(value, str) or len(value) > 4096:
        return ""
    value = unicodedata.normalize("NFC", value).replace("\u200b", "").replace("\ufeff", "")
    value = re.sub(r"^#{1,6}\s+|\s+#+$", "", " ".join(value.split()))
    value = re.sub(r"(?<!!)\[([^\[\]]+)\]\((?:[^()]|\([^()]*\))+\)", r"\1", value)
    value = re.sub(r"&(?:#\d+|#x[\da-f]+|[a-z]+);", lambda m: html.unescape(m[0]), value, flags=re.I)
    value = re.sub(r"^\[(?:arXiv:)?\d{4}\.\d{4,5}(?:v\d+)?\]\s*", "", value, flags=re.I)
    value = re.sub(r"(?<!\w)(\*\*|__|\x60)(\S(?:.*?\S)?)\1(?!\w)", r"\2", value).strip()
    value = re.sub(r"^(?:Title|标题)\s*[:：]\s*", "", value, flags=re.I)
    candidate = re.split(r"\s+[|–—-]\s+", value, maxsplit=1)[0].strip(' "\'“”‘’❝❞')
    if (len(value) > 500 or not any(c.isalpha() for c in value)
            or any(unicodedata.category(c) in {"Cc", "Cs"} for c in value)
            or re.match(r"^(?:[a-z]:[\\/]|[/\\]|!\[|<\w+>|Microsoft (?:Word|PowerPoint)\s*[-–])", value, re.I)
            or re.search(r"\S+@\S+\.\w+", value)
            or re.search(r"^(?:https?(?::|%3a)(?:/|%2f){2}|www\.|file:)|"
                         r"\.(?:md|markdown|html?|pdf|docx?|pptx?|tex)(?:\s*[\(（]\d+[\)）])?(?:[?#]\S*)?$", candidate, re.I)
            or re.fullmatch(r"(?:[\w-]+\.)+(?:[a-z]{2,}[/?#]\S*|com|org|edu|gov|cn|io|dev|co|net)", candidate, re.I)
            or re.fullmatch(r"(?:\d+(?:\.\d+)*[.)]?|[IVX]+\.)\s*(?:abstract|introduction|references|摘要|引言|参考文献)", value, re.I)
            or re.fullmatch(r"(?:page\s*\d+\s*(?:/|of)\s*\d+|第\s*\d+\s*页(?:\s*共\s*\d+\s*页)?|"
                            r"200 ok|404 not found|403 forbidden|access denied|just a moment[. …]*)", candidate, re.I)
            or re.fullmatch(r"(?:untitled(?: document)?|(?:(?:page|paper|article|document) )?title|document|download|source|paper|article|reading|abstract|introduction|file|new document|"
                            r"contents|table of contents|references|home(?: ?page)?|index|blog|pdf|pdf\.js viewer|arxiv|(?:无标题|未命名)(?:文档|文件|文章|论文)?|"
                            r"下载|论文|论文阅读|AI 文章|文章|首页|摘要(?:\s*abstract)?|目录|引言|正文(?:内容)?|(?:文章|论文|默认)?标题|文档|新建文档)"
                            r"(?:[\s_-]*[(（]?\d+[)）]?)?", candidate, re.I)
            or re.fullmatch(r"(?:arxiv:\s*)?\d{4}\.\d{4,5}(?:v\d+)?(?:\s+\[.*\].*)?", value, re.I)
            or re.fullmatch(r"[a-f0-9-]{24,}", value, re.I)):
        return ""
    return value


def require_title(*values):
    for value in values:
        if title := clean_title(value):
            return title
    raise WorkspaceError("source_title_missing", "无法从正文确认标题，请补充文档标题后重新导入。")


def _front_matter(content):
    """Recognize a bounded metadata header, never evaluate YAML tags or aliases."""
    front = re.match(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", content[:16001], re.S)
    if not front or front.end() > 16000:
        return "", 0
    rows = front[1].splitlines()
    if not any(re.match(r"^(?:title|layout|date|author|tags|categories|draft):", row, re.I) for row in rows):
        return "", 0
    if any(row and not re.match(r"(?:\s|#|-\s|[\w.-]+:(?:\s|$))", row) for row in rows):
        return "", 0  # Markdown horizontal rules around ordinary paragraphs
    for i, row in enumerate(rows):
        if not re.match(r"^title:", row, re.I):
            continue
        value = row.split(":", 1)[1].strip()
        if re.fullmatch(r"[|>][-+]?(?:\s+#.*)?", value):
            lines = []
            for part in rows[i+1:]:
                if part and not part[0].isspace():
                    break
                lines.append(part.strip())
            value = " ".join(lines)
        elif value.startswith('"'):
            try:
                value, _ = json.JSONDecoder().raw_decode(value)
            except ValueError:
                value = ""
        elif value.startswith("'"):
            quoted = re.fullmatch(r"'((?:[^']|'')*)'(?:\s+#.*)?", value)
            value = quoted[1].replace("''", "'") if quoted else ""
        elif value.startswith(("!", "&", "*", "{", "[", "#")):
            value = ""
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0]
        return clean_title(value), front.end()
    return "", front.end()


def markdown_body(content):
    title, offset = _front_matter(content)
    if not offset:
        return content
    body = content[offset:]
    if not body.strip():
        raise WorkspaceError("source_markdown_empty", "Markdown 只有文档信息，缺少正文。")
    # Keep every body line at its original number for citations. The original
    # bytes, including all metadata, remain available in source.md.
    existing = re.match(r"\s*(?:#\s+|[^\n]+\n=+\s*(?:\n|$))", body)
    heading = "# " + title if title and not existing else ""
    return heading + "\n" * content.count("\n", 0, offset) + body


def markdown_title(content, *, pdf=None):
    title, offset = _front_matter(content)
    if title:
        return title
    sample = content[offset:offset+16000].lstrip()
    sample = re.sub(r"(?ms)^ {0,3}(\x60{3,}|~{3,}).*?^\1[ \t]*$|<!--.*?-->", "", sample)
    lines = [line.strip() for line in sample.splitlines()][:60]
    # A PDF may put copyright or conference notices before the title. Look
    # for the first explicit title, stopping at the beginning of the paper.
    heading = ""
    for i, line in enumerate(lines):
        if re.fullmatch(r"(?:#{1,6}\s*)?(?:abstract|摘要|(?:1[. ]*)?introduction|引言)[:：]?", line, re.I):
            break
        if re.match(r"^#{2,6}\s+", line):
            break
        if re.match(r"^#\s+", line) or (i + 1 < len(lines) and re.fullmatch(r"=+", lines[i+1])):
            heading = clean_title(line)
            if heading or pdf is not None:
                break
    # A plain title or a lower-level heading must be the opening line. Never
    # turn a byline or the first sentence of a paragraph into a missing title.
    plain = ""
    for i, line in enumerate(lines):
        if not line or line.startswith(("![", "<!--", "---", "arXiv:")):
            continue
        if (line.startswith((">", "|", "* ", "- ", "+ ", "<", "# ", "\x60\x60\x60", "~~~", "$$"))
                or re.match(r"^(?:by|作者|date|日期|abstract|摘要)(?:\s|[:：])", line, re.I)):
            break
        if re.match(r"^#{2,6}\s+", line):
            plain = clean_title(line)
        elif (len(line) <= 240 and not re.search(r"[。.!?！？]\s+\S|[。.]$", line)
              and (pdf is not None or i + 1 == len(lines) or not lines[i+1] or lines[i+1].startswith("#"))):
            plain = clean_title(line)
        break
    if heading and (pdf is None or not heading.isupper()):
        return heading
    if pdf is not None:
        try:
            from pypdf import PdfReader
            with pdf.open("rb") as stream:
                metadata = PdfReader(stream, strict=False).metadata
                if metadata and (title := clean_title(metadata.title)):
                    compact = lambda text: "".join(c for c in text.casefold() if c.isalnum())
                    if (compact(title) in compact(sample)
                            and (not heading or compact(heading) == compact(title))):
                        return title
        except Exception:
            pass  # The validated parser output can still contain the title.
    return require_title(heading, plain)
