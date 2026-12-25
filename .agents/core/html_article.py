"""Offline article extraction from a complete saved HTML; no publisher adapters."""
from __future__ import annotations

import base64
import copy
import io
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from .reading_workspace import WorkspaceError, _write_document
from .source_ir import build_source_ir, publish_source_ir
from .source_provenance import file_fingerprint


MODEL_VERSION = "local-html-v1"
MAX_HTML_BYTES = 200 * 1024 * 1024
MAX_IMAGE_BYTES = 30 * 1024 * 1024
NOISE = re.compile(r"(?:^|[-_\s])(?:comments?|replies|advertisement|advert|ads?|recommendations?|related|sidebar|share|social|toolbar|prevnext|pagination|entry-footer|post-footer|article-footer|popup|modal|paywall|login|cookie|avatar)(?:$|[-_\s])", re.I)
ATOMIC_BLOCKS = frozenset("a p h1 h2 h3 h4 h5 h6 ol ul dl pre table blockquote figcaption img hr".split())
BLOCK_CONTAINERS = frozenset("article body div figure header main section".split())


def _clean(soup):
    # An inert preview beside actual source code contains no archived content.
    # Retain a notice instead of silently presenting it as a working demo.
    for frame in soup.select('iframe[src="about:blank"]:not([srcdoc])'):
        if (not frame.get_text(strip=True) and frame.find_previous("pre")
                and re.search(r"sample|example|demo|preview", " ".join(frame.get("class", [])), re.I)):
            frame.replace_with("（交互示例请在原网页查看。）")
    # Structural UI signals only: prose mentioning comments/advertising is content.
    for node in list(soup.find_all(True)):
        if node.parent is None:
            continue
        identity = " ".join([node.get("id", ""), *node.get("class", [])])
        identity = re.sub(r"([a-z])([A-Z])", r"\1-\2", identity)
        style = re.sub(r"\s+", "", node.get("style", "")).lower()
        if (node.name in {"script", "style", "noscript", "nav", "aside", "footer", "form", "button", "input", "select", "textarea"}
            or node.get("role") in {"dialog", "navigation", "complementary", "banner"}
            or node.has_attr("hidden") or node.get("aria-hidden") == "true"
            or "sf-hidden" in node.get("class", []) or "display:none" in style
            or ("visibility:hidden" in style and "visibility:visible" not in str(node))
            or (node.name not in {"html", "body"} and NOISE.search(identity))):
            node.decompose()


def _element_positions(soup):
    # Selectors use the archived document's lxml tree before cleaning removes siblings.
    positions = {}
    siblings = Counter()
    for node in soup.find_all(True):
        parent = id(node.parent)
        siblings[parent] += 1
        positions[id(node)] = (parent, siblings[parent])
    return positions


def _original_selector(node, positions):
    parts = []
    key = id(node)
    while key in positions:
        key, index = positions[key]
        parts.append(f":nth-child({index})")
    return " > ".join([":root", *reversed(parts[:-1])])


def _document(source: Path):
    from bs4 import BeautifulSoup

    if not source.is_file() or source.stat().st_size > MAX_HTML_BYTES:
        raise WorkspaceError("source_html_invalid", "HTML is missing or exceeds 200 MB")
    data = source.read_bytes()
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        from bs4 import UnicodeDammit
        raw = UnicodeDammit(data, is_html=True).unicode_markup
        if not raw:
            raise WorkspaceError("source_html_invalid", "网页编码无法识别，请另存为 UTF-8。")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    soup = BeautifulSoup(raw, "lxml")
    def meta(key):
        node = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        return str(node.get("content", "")).strip() if node else ""
    from .source_titles import clean_title, require_title
    og = clean_title(meta("og:title"))
    site = meta("og:site_name")
    if site and og:
        og = re.sub(r"\s*(?:\||[-–—·])\s*" + re.escape(site) + "$", "", og, flags=re.I)
        if og.casefold() == site.casefold():
            og = ""
    document_title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if site and document_title.casefold() == site.casefold():
        document_title = ""
    headings = [clean_title(h.get_text(" ", strip=True)) for h in soup.select("h1")[:12]]
    if site:
        headings = [h for h in headings if h.casefold() != site.casefold()]
    # Some blogs reserve h1 for the site. Accept a header's h2 only when
    # the document title or Open Graph title independently confirms it.
    candidates = headings + [clean_title(h.get_text(" ", strip=True)) for h in soup.select("header h2")[:4]]
    labels = [" ".join(label.split()) for label in (og, document_title) if len(label) <= 4096]
    matched = next((h for h in sorted(candidates, key=len, reverse=True)
                    if h and any(re.search(r"(?:^| [|–—-] )" + re.escape(h) + r"(?: [|–—-] |$)", label, re.I)
                                 for label in labels)), "")
    article_heading = soup.select_one("article h1") or soup.select_one(".entry-title, .post-title")
    headline = clean_title(article_heading.get_text(" ", strip=True)) if article_heading else ""
    # A site masthead often matches both og:title and <title>. An explicit
    # article headline is stronger evidence, except for a fuller subtitle.
    if headline and re.match(re.escape(headline) + r"[:：]\s*\S", og, re.I):
        headline = og
    title = require_title(meta("citation_title"), headline, matched, og, document_title, *headings)
    url = meta("og:url")
    if not url:
        canonical = soup.find("link", rel="canonical")
        url = canonical.get("href", "") if canonical else ""
    if not url:
        match = re.search(r"\burl:\s*(https?://[^\s<>]+)", raw[:4096])
        url = match.group(1) if match else ""
    if url and not urlsplit(url).scheme:
        base = soup.find("base", href=True)
        url = urljoin(base["href"], url) if base else ""
    if url and urlsplit(url).scheme not in {"http", "https"}:
        raise WorkspaceError("source_url_invalid", "Saved article URL must be HTTP or HTTPS")
    return soup, {"title": title, "source_url": url, "author": meta("author")}


def _readability_markup(soup):
    # Readability selects DOM nodes, never decodes the archived images. Sending
    # multi-megabyte data URLs through JSON, jsdom and back can time out. Keep
    # their nodes, dimensions and captions, then use the original byte payloads.
    originals = []
    try:
        for node in soup.select("img, source"):
            for key in ("src", "srcset", "data-src", "data-original", "data-srcset"):
                value = node.get(key)
                if isinstance(value, str) and len(value) > 1024 and value[:11].lower() == "data:image/":
                    originals.append((node, key, value))
                    node[key] = f"focus-embedded-{node['data-focus-node']}.png"
        return str(soup)
    finally:
        for node, key, value in originals:
            node[key] = value


def _with_article_lead(soup, body, nodes, title):
    """Keep adjacent introductions and epigraphs with verifiable boundaries."""
    original = nodes[body["data-focus-node"]]
    previous = original.find_previous_sibling()
    if previous is None or not original.parent.has_attr("data-focus-node"):
        return body
    leads = []
    if previous.name in {"div", "header", "section"}:
        # Documentation layouts often split a single title/definition
        # section from the larger body chosen by Readability.
        titles = previous.find_all(["h1", "h2"])
        if (len(titles) != 1 or previous.find("article")
                or titles[0].get_text(" ", strip=True).casefold() != title.casefold()):
            return body
        for paragraph in previous.find_all("p"):
            if paragraph.find_previous(["h1", "h2"]) is not titles[0]:
                continue
            text = paragraph.get_text(" ", strip=True)
            linked = sum(len(a.get_text(" ", strip=True)) for a in paragraph.find_all("a"))
            if len(text) - linked >= 24 and 2 * linked < len(text):
                leads.append(copy.deepcopy(paragraph))
    elif previous.name == "p" and {"author", "byline"}.intersection(previous.get("class", [])):
        heading = previous.find_previous_sibling()
        if (heading and heading.name in {"h1", "h2"}
                and heading.get_text(" ", strip=True).casefold() == title.casefold()
                and len(previous.get_text(" ", strip=True)) <= 320):
            leads.append(copy.deepcopy(previous))
    elif previous.name in {"table", "blockquote"}:
        # Old essay sites use a one-cell layout table for an opening quote.
        # Never merge an adjacent advertisement or a table of data.
        text = previous.get_text(" ", strip=True)
        if (24 <= len(text) <= 600 and text.startswith(('"', '“', '「', '‘', '«'))
                and not previous.select_one("img, a, svg, th, td + td, tr + tr, pre, iframe")):
            quote = copy.deepcopy(previous)
            if quote.name == "table":
                quote.name = "blockquote"
                quote.clear()
                quote.append(text)
            leads.append(quote)
    if not leads:
        return body
    existing = " ".join(body.get_text(" ", strip=True).split())
    leads = [lead for lead in leads if " ".join(lead.get_text(" ", strip=True).split()) not in existing]
    if not leads:
        return body
    # Keep the original node markers for every copied paragraph. A wrapper
    # avoids nesting a blockquote inside a paragraph, which would split it.
    group = soup.new_tag("section")
    group["data-focus-node"] = original.parent["data-focus-node"]
    for lead in leads:
        group.append(lead)
    group.append(body)
    return group


def _select_article_body(soup, url, title, nodes):
    from bs4 import BeautifulSoup

    try:
        completed = subprocess.run(
            ["node", str(Path(__file__).with_name("extract_article.cjs"))],
            input=json.dumps({"html": _readability_markup(soup), "url": url}), encoding="utf-8",
            capture_output=True, timeout=60, check=True,
        )
        extracted = json.loads(completed.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise WorkspaceError("html_extractor_unavailable", "Mozilla Readability could not run; install Node dependencies with pnpm install") from exc
    summary = BeautifulSoup(extracted.get("content", ""), "lxml")
    roots = [node for node in summary.select("[data-focus-node]")
             if not node.find_parent(attrs={"data-focus-node": True})]
    originals = [nodes[node["data-focus-node"]] for node in roots]
    # Readability may unwrap a single article into sibling blocks. Reunite
    # them only inside the same original article, never across a listing.
    selected = originals[0] if len(originals) == 1 else None
    if len(originals) > 1:
        article = originals[0].find_parent("article")
        if article and not article.find("article") and all(n.find_parent("article") is article for n in originals):
            selected = article
    if selected is None:
        raise WorkspaceError("article_boundary_ambiguous", "Could not isolate one article body; review the saved HTML")
    extracted_length = sum(len(node.get_text(" ", strip=True)) for node in roots)
    original_length = len(selected.get_text(" ", strip=True))
    if not title or extracted_length < 80 or original_length > max(extracted_length * 1.25, extracted_length + 100):
        raise WorkspaceError("article_boundary_ambiguous", "Article boundary or title needs review; no Bundle was published")
    body = copy.deepcopy(selected)
    _clean(body)
    # A Readability root can include the site masthead and adjacent navigation.
    # Keep the outer article, including figures and lead text outside nested
    # .entry-content wrappers. Never narrow an already selected article.
    articles = body.select("article, [itemprop=articleBody], .entry-content, .post-content")
    if articles and body.name != "article":
        substantial = [n for n in articles if len(n.get_text(" ", strip=True)) >= original_length * .70]
        if substantial and all(n is substantial[0] or substantial[0] in n.parents for n in substantial):
            outer = substantial[0]
            if outer.name == "article" or not any(outer not in n.parents for n in body.select("figure, img, pre, table, p")):
                body = outer
    return _with_article_lead(soup, body, nodes, title)


def extract_article(source: Path, *, include_selectors=False, verified_link=None):
    soup, info = _document(source)
    url, title = info["source_url"], info["title"]
    positions = _element_positions(soup) if include_selectors else {}
    _clean(soup)
    nodes = {}
    for index, node in enumerate(soup.find_all(True)):
        node["data-focus-node"] = str(index)
        nodes[str(index)] = node
    if verified_link is None:
        body = _select_article_body(soup, url, title, nodes)
    else:
        # The link gate already ran Readability on the full page. Running
        # it again on an isolated fragment can drop the lead or split the
        # body. Use only the confirmed Inbox binding, never a page attribute.
        body = soup.body
        if (url != verified_link.get("url") or not soup.title
                or soup.title.get_text(" ", strip=True) != verified_link.get("title")
                or not body or len(body.get_text(" ", strip=True)) < 80):
            raise WorkspaceError("article_snapshot_invalid", "链接快照与已核验的正文不一致，请重新导入。")
        title = info["title"] = verified_link["title"]
    headings = body.find_all(["h1", "h2"])
    for heading in headings:
        if heading.get_text(" ", strip=True).casefold() == title.casefold():
            for earlier in headings[:headings.index(heading)]:
                if earlier.find("a") and not earlier.find(["img", "svg"]):
                    earlier.decompose()
            heading.name = "h1"
            break
    selectors = {}
    if include_selectors:
        for node in [body, *body.find_all(ATOMIC_BLOCKS | BLOCK_CONTAINERS)]:
            marker = node["data-focus-node"]
            selectors[marker] = _original_selector(nodes[marker], positions)
    return body, info, selectors


def _article_markdown(body, title, selectors):
    from markdownify import MarkdownConverter

    marker_namespace = f"\ue000{uuid4().hex}:"

    class AnchoredConverter(MarkdownConverter):
        def process_tag(self, node, parent_tags=None):
            text = super().process_tag(node, parent_tags)
            marker = node.get("data-focus-node")
            if marker not in selectors or ATOMIC_BLOCKS.intersection(parent_tags or ()) or not text.strip():
                return text
            # Put provenance markers inside surrounding whitespace so Markdownify
            # still sees the same whitespace at sibling and parent boundaries.
            start = len(text) - len(text.lstrip())
            end = len(text.rstrip())
            return (text[:start] + f"{marker_namespace}{marker}+\ue001" + text[start:end]
                    + f"{marker_namespace}{marker}-\ue001" + text[end:])

    options = dict(heading_style="ATX", bullets="-", wrap=False,
                   keep_inline_images_in=["td", "th"], table_infer_header=True)
    html = str(body)
    canonical = MarkdownConverter(**options).convert(html).replace("\r\n", "\n").replace("\r", "\n").strip()
    marked = AnchoredConverter(**options).convert(html).replace("\r\n", "\n").replace("\r", "\n").strip()
    tokens = re.compile(re.escape(marker_namespace) + r"(\d+)([+-])\ue001")
    fragments, spans, stack = [], [], []
    offset = previous = 0
    for match in tokens.finditer(marked):
        text = marked[previous:match.start()]
        fragments.append(text)
        if stack and text.strip():
            spans.append((offset, offset + len(text), selectors[stack[-1]]))
        offset += len(text)
        previous = match.end()
        marker, operation = match.groups()
        if operation == "+":
            stack.append(marker)
        elif not stack or stack.pop() != marker:
            spans.clear()
            break
    # If a formatter rewrite consumed a marker, preserve the established
    # Markdown and leave the corresponding DOM provenance unavailable.
    if stack or "".join(fragments) + marked[previous:] != canonical:
        spans.clear()
    heading = "# " + title
    if canonical.split("\n", 1)[0] != heading:
        prefix = heading + "\n\n"
        canonical = prefix + canonical
        spans = [(start + len(prefix), end + len(prefix), selector) for start, end, selector in spans]
    return canonical.rstrip() + "\n", spans


def article_identity(source: Path) -> str:
    """Same canonical URL reuses the Source; URL-less snapshots use original bytes."""
    from .source_library import canonical_article_url
    _, info = _document(source)
    return ("url:" + canonical_article_url(info["source_url"]) if info["source_url"]
            else "article-original:" + file_fingerprint(source))


def prepare_article_media(body):
    """Trim decorative icons, and fail before committing an incomplete page."""
    for anchor in list(body.select("a")):
        if anchor.find("svg"):
            anchor.unwrap()
    for svg in list(body.select("svg")):
        box = svg.get("viewbox", svg.get("viewBox", "")).split()
        try:
            icon = len(box) == 4 and all(0 < float(side) <= 32 for side in box[2:])
        except ValueError:
            icon = False
        if not icon:
            raise WorkspaceError("article_media_unsupported", "正文含有无法完整保存的 SVG 图形，请改用完整 PDF。")
        svg.decompose()
    media = body.select_one("iframe,video,audio,canvas,math")
    if media:
        raise WorkspaceError("article_media_unsupported", f"正文含有无法离线还原的 {media.name} 内容，请改用完整 PDF。")
    if any("url(" in node.get("style", "").lower() for node in body.select("[style]")):
        raise WorkspaceError("article_media_unsupported", "正文含有无法完整保存的 CSS 图片，请改用完整 PDF。")


def image_extension(payload, index):
    """Validate the actual file, including pixel data beyond the HTTP/PNG headers."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(payload)) as image:
            width, height = image.size
            extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}.get(image.format)
            if (not extension or min(width, height) <= 1 or len(payload) > MAX_IMAGE_BYTES
                    or (Image.MAX_IMAGE_PIXELS and width * height > Image.MAX_IMAGE_PIXELS)):
                raise ValueError("unsupported or placeholder image")
            image.verify()
        # In particular, JPEG.verify() cannot detect a truncated scan.
        with Image.open(io.BytesIO(payload)) as image:
            image.load()
        return extension
    except (ValueError, SyntaxError, OSError, Image.DecompressionBombError) as exc:
        raise WorkspaceError("article_image_invalid", f"正文图片 {index} 损坏、不支持或只是占位图，未导入。") from exc


def embedded_image(src, index):
    match = re.fullmatch(r"data:image/[a-zA-Z0-9.+-]+;base64,([A-Za-z0-9+/=\s]+)", src)
    if not match or len(match.group(1)) > MAX_IMAGE_BYTES * 4 // 3 + 1024:
        raise WorkspaceError("article_image_missing", f"正文图片 {index} 未完整内嵌，请用 SingleFile 重新保存。")
    try:
        payload = base64.b64decode(re.sub(r"\s", "", match.group(1)), validate=True)
    except ValueError as exc:
        raise WorkspaceError("article_image_invalid", f"正文图片 {index} 编码损坏，未导入。") from exc
    return payload, image_extension(payload, index)


class LocalHTMLParser:
    model = MODEL_VERSION
    language = "auto"

    def __init__(self, *, verified_link=None):
        self.verified_link = verified_link

    def parse(self, source: Path, candidate: Path, *, checkpoint=None) -> dict:
        from .ingestion import persist_candidate_result

        body, info, selectors = extract_article(source, include_selectors=True, verified_link=self.verified_link)
        if candidate.exists() and any(candidate.iterdir()):
            raise WorkspaceError("parser_candidate_exists", "HTML candidate directory is not empty")
        candidate.mkdir(parents=True, exist_ok=True)
        images = list(body.select("img"))
        if len(images) > 300:
            raise WorkspaceError("article_media_limit", "Article has too many images")
        prepare_article_media(body)
        for index, img in enumerate(images, 1):
            payload, extension = embedded_image(str(img.get("src", "")), index)
            name = f"images/image-{index:03d}.{extension}"
            (candidate / "images").mkdir(exist_ok=True)
            (candidate / name).write_bytes(payload)
            alt = str(img.get("alt", "")).replace("[", "").replace("]", "").replace("\n", " ")
            img.attrs = {"src": name, "alt": alt, "data-focus-node": img["data-focus-node"]}
        for anchor in body.select("a"):
            href = urljoin(info["source_url"], anchor.get("href", ""))
            if urlsplit(href).scheme in {"http", "https", "mailto"}:
                anchor.attrs = {"href": href, "data-focus-node": anchor["data-focus-node"]}
            else:
                anchor.unwrap()
        tables = len(body.select("table"))
        code_blocks = len(body.select("pre"))
        headings = len(body.select("h1,h2,h3,h4,h5,h6"))
        title = info["title"]
        text, spans = _article_markdown(body, title, selectors)
        shutil.copy2(source, candidate / "source.html")
        ir = build_source_ir(candidate, text, source_kind="article_html", html_spans=spans)
        publish_source_ir(candidate, ir)
        metadata = {"source_kind": "article_html", "parser": "article-parser", "model_version": self.model,
                    "extractor": "@mozilla/readability@0.6.0",
                    "language": "zh" if re.search(r"[\u4e00-\u9fff]", title) else "en",
                    "image_count": len(images), "title": title}
        metadata.update({k: v for k, v in info.items() if v})
        _write_document(candidate / "metadata.json", metadata)
        _write_document(candidate / "validation.json", {"ok": True, "checks": {
            "content_markdown_nonempty": bool(text.strip()), "source_html_preserved": True,
            "article_boundary_selected": True, "embedded_images_decoded": True},
            "statistics": {"images": len(images), "tables": tables, "code_blocks": code_blocks, "headings": headings},
            "warnings": ["Body selection is heuristic; semantic completeness requires a source spot check."]})
        result = {"title": title, "short_name": title, "source_url": info["source_url"]}
        persist_candidate_result(candidate, result)
        return result
