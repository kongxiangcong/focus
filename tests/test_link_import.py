"""Exercise the model gate, network boundary, staging and publication separately."""
import json
import gzip
import http.client
import io
import socket
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from workspace_fixture import HostService
from host.candidates import CandidateTurns
from host.server import Server
from host.link_import import prepare_link, document_url, classify, _download_document, _arxiv_title
from host.public_web import LinkError, _addresses, fetch, public_url
from host.workbench import Workbench
from core.source_titles import markdown_body, markdown_title, clean_title
from core.workspace_lifecycle import create_workspace
from core.reading_workspace import WorkspaceError, _validate_parser_bundle
from core.source_library import SourceLibrary


URL = "https://example.org/story"
TITLE = "Why do queues grow?"
PAGE = (f'<html><head><title>{TITLE} | Notes</title></head><body><nav>Ignore</nav>'
        f'<article><h1>{TITLE}</h1><p>' + "One queue can block the entire service. " * 15 +
        '</p><blockquote><pre>&lt;script type="module"&gt;\r\nlet x = 2;\r\n</pre></blockquote>'
        '<p>We test the service with two clients.</p></article></body></html>').encode()


def verdict(kind="article", title=TITLE):
    turns = Mock()
    turns.run_structured_json.return_value = ({"kind": kind, "title": title}, False)
    return turns


class LinkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_url_and_arxiv(self):
        for url in ["file:///tmp/doc", "https://localhost/", "http://example.org:8080/",
                    "https://user:pass@example.org/", "https://[::1]/", "http://a.org\\@b.org"]:
            with self.subTest(url=url), self.assertRaises(LinkError):
                public_url(url)
        self.assertEqual("https://arxiv.org/pdf/1706.03762v7",
                         document_url(" https://arxiv.org/abs/1706.03762v7#title "))
        self.assertEqual("https://arxiv.org/pdf/math/0309136",
                         document_url("https://arxiv.org/pdf/math/0309136.pdf"))
        self.assertEqual("https://example.org/abs/1706.03762", document_url("https://example.org/abs/1706.03762"))

    def test_denies_mixed_public_private_dns_and_redirects(self):
        with patch("host.public_web.socket.getaddrinfo", return_value=[
            (socket.AF_INET, 1, 0, "", (addr, 443)) for addr in ("8.8.8.8", "127.0.0.1")
        ]), self.assertRaisesRegex(LinkError, "内网"):
            _addresses("example.org", 443)
        with patch("host.public_web._connect") as dial:
            r = dial.return_value.getresponse.return_value.__enter__.return_value
            r.status = 302
            r.getheader.return_value = "https://localhost/"
            with self.assertRaises(LinkError):
                fetch(URL, deadline=time.monotonic() + 10)
            dial.assert_called_once()

    def test_a_stalled_resolver_can_be_cancelled_or_timed_out_before_connect(self):
        started, release = threading.Event(), threading.Event()
        def stalled(*args, **kwargs):
            started.set()
            release.wait(5)
            return []
        try:
            with patch("host.public_web.socket.getaddrinfo", side_effect=stalled), \
                    patch("host.public_web.socket.socket") as connect:
                with self.assertRaises(LinkError) as err:
                    fetch(URL, deadline=time.monotonic() + 1, cancelled=started.is_set)
                self.assertEqual("link_cancelled", err.exception.error_id)
                with self.assertRaises(LinkError) as err:
                    fetch(URL, deadline=time.monotonic() + .15)
                self.assertEqual("link_timeout", err.exception.error_id)
                connect.assert_not_called()
        finally:
            release.set()

    def test_access_denials_never_call_model_or_parser(self):
        for title, code in [("Just a moment...", "link_challenge"), ("Sign in to continue", "link_login")]:
            data = PAGE.replace(b"<title>", ("<title>" + title).encode())
            turns = verdict()
            with self.subTest(title=title), patch("host.link_import.fetch", return_value=(URL, "text/html", data)), \
                    patch("host.link_import.extract_article") as extract, self.assertRaises(LinkError) as err:
                prepare_link(URL, self.root, turns)
            self.assertEqual(code, err.exception.error_id)
            turns.run_structured_json.assert_not_called()
            extract.assert_not_called()

    def test_pdf_viewer_shells_are_not_misreported_as_logins(self):
        viewer = (b'<div id="viewerContainer"><div id="viewer" class="pdfViewer"></div></div>'
                  b'<dialog id="passwordDialog"><input type="password"></dialog>')
        for page, reason in [
            (viewer, "link_pdf_viewer"),
            (b'<embed type="application/pdf" src="paper.pdf">', "link_pdf_viewer"),
            (b'<title>Sign in to continue</title>' + viewer, "link_login"),
            (b'<form><input type="password"></form>', "link_login"),
            (b'<title>hCAPTCHA Demo</title><form></form>', "link_challenge"),
        ]:
            model = verdict()
            with self.subTest(page=page), patch("host.link_import.fetch", return_value=(URL, "text/html", page)), \
                    patch("host.link_import.extract_article") as extract, self.assertRaises(LinkError) as err:
                prepare_link(URL, self.root, model)
            self.assertEqual(reason, err.exception.error_id)
            if reason == "link_pdf_viewer":
                self.assertIn("PDF 原件链接", str(err.exception))
            model.run_structured_json.assert_not_called()
            extract.assert_not_called()

    def test_article_about_captcha_still_needs_a_model_verdict(self):
        title = "How CAPTCHAs work"
        data = PAGE.replace(TITLE.encode(), title.encode())
        model = verdict("article", title)
        with patch("host.link_import.fetch", return_value=(URL, "text/html", data)):
            _, link = prepare_link(URL, self.root, model)
        model.run_structured_json.assert_called_once()
        self.assertEqual(title, link["title"])

    def test_deadline_and_cancel_interrupt_blocked_headers_and_body(self):
        headers = b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\n"
        for initial in (headers[:15], headers):
            for cancel in (True, False):
                with self.subTest(header_done=initial == headers, cancel=cancel):
                    client, peer = socket.socketpair()
                    with client, peer:
                        client.settimeout(4)
                        conn = http.client.HTTPConnection("example.org")
                        conn.sock = client
                        peer.sendall(initial)
                        started = time.monotonic()

                        def stopped():
                            return cancel and time.monotonic() - started >= .08

                        deadline = started + (4 if cancel else .18)
                        with patch("host.public_web._connect", return_value=conn), self.assertRaises(LinkError) as err:
                            fetch(URL, deadline=deadline, cancelled=stopped)
                        self.assertEqual("link_cancelled" if cancel else "link_timeout", err.exception.error_id)
                        self.assertLess(time.monotonic() - started, 1.5)
                        self.assertIsNone(conn.sock)

    def test_slow_response_resumes_without_losing_buffered_bytes(self):
        client, peer = socket.socketpair()
        with client, peer:
            conn = http.client.HTTPConnection("example.org")
            conn.sock = client
            peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\nab")
            timer = threading.Timer(.4, peer.sendall, args=(b"cd",))
            timer.start()
            try:
                with patch("host.public_web._connect", return_value=conn):
                    result = fetch(URL, deadline=time.monotonic() + 3, cancelled=lambda: False)
                self.assertEqual(b"abcd", result[2])
            finally:
                timer.cancel()
                timer.join()

    def test_bounded_download_rejects_partial_compressed_or_aborted_content(self):
        compressed = gzip.compress(PAGE)
        with patch("host.public_web._connect") as dial:
            response = dial.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.length = None
            response.headers.get_content_type.return_value = "text/html"
            response.getheader.return_value = "gzip"
            response.read1.side_effect = [compressed[:32], compressed[32:], b""]
            deadline = time.monotonic() + 10
            self.assertEqual(PAGE, fetch(URL, deadline=deadline)[2])
            for data, code in [(compressed[:-3], "link_incomplete"), (gzip.compress(b"a" * 10000), "link_size"),
                               (b"invalid", "link_encoding")]:
                response.read1.side_effect = [data, b""]
                with self.subTest(code=code), self.assertRaises(LinkError) as err:
                    fetch(URL, deadline=deadline, limit=1024)
                self.assertEqual(code, err.exception.error_id)
            response.read1.side_effect = [compressed[:32], compressed[32:], b""]
            cancelled = Mock(side_effect=[False, False, True])
            with self.assertRaises(LinkError) as err:
                fetch(URL, deadline=deadline, cancelled=cancelled)
            self.assertEqual("link_cancelled", err.exception.error_id)
            dial.return_value.close.assert_called()

    def test_base_resolves_relative_media_and_links_but_preserves_article_identity(self):
        page = PAGE.replace(b"<head>", b'<head><base href="/assets/">').replace(
            b"</article>", b'<img src="graph.png"><a href="text">Supplement</a></article>')
        image_url = "https://example.org/assets/graph.png"
        data = io.BytesIO()
        Image.new("RGB", (12, 8)).save(data, "PNG")
        with patch("host.link_import.fetch", side_effect=[(URL, "text/html", page),
                (image_url, "image/png", data.getvalue())]) as request:
            path, link = prepare_link(URL, self.root, verdict())
        self.assertEqual(image_url, request.call_args.args[0])
        self.assertEqual(URL, link["url"])
        self.assertIn('href="https://example.org/assets/text"', path.read_text(encoding="utf8"))

    def test_broken_or_interactive_media_does_not_create_an_unusable_inbox_item(self):
        host = HostService(self.root / "work", self.root / "host")
        self.addCleanup(host.close)
        data = io.BytesIO()
        Image.new("RGB", (100, 100)).save(data, "JPEG")
        for markup, extra in [
            (b'<img src="body.jpg">', [(URL, "image/jpeg", data.getvalue()[:-25])]),
            (b'<img src="body.jpg">', [(URL, "image/jpeg", b"<html>Access denied</html>")]),
            (b'<img src="data:image/png;base64,Zm9v">', []),
            (b'<iframe src="https://example.org/interactive"></iframe>', []),
            (b'<svg viewBox="0 0 invalid height"><text>chart</text></svg>', []),
        ]:
            page = PAGE.replace(b"</article>", markup + b"</article>")
            with self.subTest(markup=markup), patch("host.link_import.fetch", side_effect=[(URL, "text/html", page), *extra]), \
                    patch.object(host, "link_turns", verdict()), self.assertRaises(LinkError) as exc:
                host.inbox_stage_link(URL)
            self.assertEqual("link_media", exc.exception.error_id)
        self.assertEqual([], host.ingestion.list_inbox())
        self.assertEqual([], SourceLibrary(host.workspace).overview())

    def test_model_rejection_or_invalid_title_leaves_no_inbox_or_source(self):
        host = HostService(self.root / "work", self.root / "host")
        self.addCleanup(host.close)
        for turns in [verdict("other", ""), verdict("login", ""), verdict("uncertain", ""),
                      verdict("article", "Invented headline"), verdict("article", "download.pdf")]:
            with patch("host.link_import.fetch", return_value=(URL, "text/html", PAGE)), \
                    patch("host.link_import.extract_article") as extract, patch.object(host, "link_turns", turns), \
                    self.assertRaises(LinkError):
                host.inbox_stage_link(URL, topic_title="Notes")
            extract.assert_not_called()
            turns.run_structured_json.assert_called_once()
        self.assertEqual([], host.ingestion.list_inbox())
        self.assertEqual([], SourceLibrary(host.workspace).overview())
        self.assertEqual([], SourceLibrary(host.workspace).topics())

    def test_partial_paywalled_article_never_reaches_model_or_parser(self):
        for prompt in [
            '<div class="paywall">Subscribe to continue reading</div>',
            '<form>登录后可查看全文</form>',
            '<script type="application/ld+json">{"isAccessibleForFree":false}</script>',
        ]:
            data = PAGE.replace(b"</article>", prompt.encode() + b"</article>")
            turns = verdict()
            with self.subTest(prompt=prompt), patch("host.link_import.fetch", return_value=(URL, "text/html", data)), \
                    patch("host.link_import.extract_article") as extract, self.assertRaises(LinkError) as err:
                prepare_link(URL, self.root, turns)
            self.assertEqual("link_login", err.exception.error_id)
            turns.run_structured_json.assert_not_called()
            extract.assert_not_called()

    def test_nested_entry_keeps_article_lead_and_ignores_newsletter(self):
        data = PAGE.replace(b"</h1>", b"</h1><p>Lead paragraph.</p><div class='entry-content'>").replace(
            b"</article>", b"</div><form>Subscribe to the newsletter</form></article>")
        with patch("host.link_import.fetch", return_value=(URL, "text/html", data)):
            path, _ = prepare_link(URL, self.root, verdict())
        self.assertIn("Lead paragraph.", path.read_text(encoding="utf-8"))
        self.assertNotIn("newsletter", path.read_text(encoding="utf-8"))

    def test_gate_then_article_with_code_and_confirmation(self):
        host = HostService(self.root / "work", self.root / "host")
        self.addCleanup(host.close)
        turns = verdict()
        with patch("host.link_import.fetch", return_value=(URL, "text/html", PAGE)), \
                patch.object(host, "link_turns", turns):
            item = host.inbox_stage_link(URL, topic_title="Reading")
        self.assertEqual("awaiting_confirmation", item["status"])
        self.assertEqual([], SourceLibrary(host.workspace).overview())
        evidence = json.loads(turns.run_structured_json.call_args.args[0])
        self.assertIn("queue can block", evidence["excerpt"])
        self.assertNotIn("Ignore", evidence["excerpt"])
        host.inbox_confirm(item["item_id"])
        with patch("core.html_article._select_article_body", side_effect=AssertionError("do not extract twice")):
            result = host.inbox_process(item["item_id"], request_id="verified")
        self.assertEqual("completed", result["status"], result.get("error"))
        source = SourceLibrary(host.workspace).get(result["source_id"])
        self.assertEqual((TITLE, URL), (source["title"], source["source_url"]))
        bundle = host.workspace / "sources" / result["source_id"] / "parser-bundle"
        md = (bundle / "content.md").read_text(encoding="utf8")
        self.assertIn('<script type="module">', md)
        with (bundle / "content.md").open("a", encoding="utf8") as stream:
            stream.write("\n<script>unsafe()</script>\n")
        with self.assertRaises(WorkspaceError):
            _validate_parser_bundle(bundle)

    def test_upload_allows_read_operations_but_pins_the_instance(self):
        ws = self.root / "work"
        create_workspace(ws)
        app = Workbench(workspace=ws, settings_path=self.root / "settings.json")
        self.addCleanup(app.close)
        instance = app.host.lease.instance_id
        listed = threading.Event()
        with app.upload_operation(instance):
            worker = threading.Thread(target=lambda: (app.status(), listed.set()), daemon=True)
            worker.start()
            self.assertTrue(listed.wait(2))
            with self.assertRaises(WorkspaceError) as exc:
                app.bind({"mode": "import", "path": str(ws)})
            self.assertEqual("workspace_busy", exc.exception.error_id)
        self.assertEqual(0, app.active_uploads)

    def test_transfer_progress_is_isolated_and_cleared_even_on_rejection(self):
        host = HostService(self.root / "work", self.root / "host")
        self.addCleanup(host.close)
        server = Server(("127.0.0.1", 0), host)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        entered, release = threading.Event(), threading.Event()
        token = str(uuid.uuid4())

        def classify_stub(*args, **kwargs):
            entered.set()
            release.wait(10)
            return {"kind": "other", "title": ""}, False

        def progress(key):
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request("GET", "/library/inbox/transfer", headers={"X-FOCUS-Transfer": key})
                response = conn.getresponse()
                self.assertEqual(200, response.status)
                return json.loads(response.read())["value"]
            finally:
                conn.close()

        conn = http.client.HTTPConnection(*server.server_address, timeout=10)
        self.addCleanup(conn.close)
        with patch("host.link_import.fetch", return_value=(URL, "text/html", PAGE)), \
                patch.object(host.link_turns, "run_structured_json", side_effect=classify_stub):
            conn.request("POST", "/library/inbox/link", json.dumps({"url": URL}),
                         headers={"Content-Type": "application/json", "X-FOCUS-Transfer": token})
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual({"stage": "model", "completed": 0, "total": 0}, progress(token))
                self.assertIsNone(progress(str(uuid.uuid4())))
                self.assertEqual([], host.ingestion.list_inbox())
            finally:
                release.set()
            response = conn.getresponse()
            self.assertEqual(422, response.status)
            self.assertEqual("link_other", json.loads(response.read())["error"]["code"])
        self.assertIsNone(progress(token))
        self.assertEqual({}, server.transfers)
        self.assertEqual([], host.ingestion.list_inbox())

    def test_title_sources(self):
        self.assertEqual("A real title", markdown_title("---\ntitle: 'A real title'\n---\n## Wrong"))
        self.assertEqual("The Long Road", markdown_title("The Long Road\n======\n\nNotes"))
        self.assertEqual("My test", markdown_title("# https://example.org\n# **My test**"))
        self.assertEqual("Queues & service times", markdown_title(
            "# [Queues](https://example.org/wiki/Queue_(data)) &amp; **service times**"))
        self.assertEqual("Node.js", clean_title("Node.js"))
        for title in ("article", "document.pdf", "未命名", "Untitled 3", "https://example.org/a",
                      "example.org/articles/123", "1. Introduction", "0123456", "arxiv.org", "Title",
                      "Untitled Document", "未命名文档 (3)", "download.pdf - Chrome", "首页 | Example Blog"):
            self.assertFalse(clean_title(title))
        with self.assertRaises(WorkspaceError):
            markdown_title("# Untitled\n\nhttps://example.org/download.pdf")

    def test_title_selection_does_not_use_prose_footer_or_website_branding(self):
        from core.html_article import _document
        for title in ("main.pdf (1)", "未命名文章", "Page 3 of 12", "第 12 页", "PDF.js viewer",
                      "论文标题", "Document Title", "https%3A%2F%2Fexample.org", "404 Not Found"):
            with self.subTest(title=title):
                self.assertFalse(clean_title(title))
        for source in ("# Untitled\n\nBody of an article.\n", "# 1.pdf\n\nFirst sentence. Another sentence.",
                       "# Abstract\n\nBody of a paper.\n\n# Introduction\n\n# Methods",
                       "> A quotation is not a title\n\nMore details."):
            with self.subTest(source=source), self.assertRaises(WorkspaceError):
                markdown_title(source)
        self.assertEqual("Why graphs matter", markdown_title("**Why graphs matter**\n\n## Motivation\n\nDetails."))
        self.assertEqual("Attention Is All You Need", markdown_title(
            "Permission to reproduce the tables and figures is granted.\n\n# Attention Is All You Need\n\nAuthors"))
        file = self.root / "save.html"
        for label in ("New language release | Rust Blog", "Rust Blog - New language release"):
            file.write_text(f'<title>{label}</title><main><header><h2>New language release</h2></header>'
                            '<h2>More information</h2></main>', encoding="utf-8")
            self.assertEqual("New language release", _document(file)[1]["title"])

    def test_model_title_requires_an_entire_heading_not_an_arbitrary_substring(self):
        for title in ("a", "queues", "Why do queues", "block the entire service"):
            with self.subTest(title=title), self.assertRaises(LinkError) as exc:
                classify(verdict(title=title), [TITLE], "One queue can block the entire service. " * 8, pdf=False)
            self.assertEqual("link_title", exc.exception.error_id)
        for label in [TITLE, TITLE + " | Systems Blog", "Systems Blog — " + TITLE]:
            self.assertEqual(TITLE, classify(verdict(), [label], "queue analysis " * 10, pdf=False))
        with self.assertRaises(LinkError):
            classify(verdict(title="Learning C++"), ["Learning C"], "C programming " * 10, pdf=False)
        with self.assertRaises(LinkError):
            classify(verdict("paper"), [], "Front page " * 600 + TITLE, pdf=True)

    def test_embedded_masthead_does_not_replace_article_title(self):
        from core.html_article import _document
        file = self.root / "untitled.html"
        for og, expected in [("Web Blog", "A long walk"), ("A long walk: day two", "A long walk: day two")]:
            file.write_text(f'<title>Web Blog</title><meta property="og:title" content="{og}">'
                            '<h1>Web Blog</h1><article><h1>A long walk</h1></article>', encoding="utf-8")
            self.assertEqual(expected, _document(file)[1]["title"])

    def test_old_blog_permalink_and_cancellation(self):
        moved = b'<meta http-equiv="refresh" content="0;URL=/new">'
        with patch("host.link_import.fetch", side_effect=[(URL, "text/html", moved),
                ("https://example.org/new", "text/html", PAGE)]) as get:
            self.assertEqual(PAGE, _download_document(URL, None)[2])
            self.assertEqual("https://example.org/new", get.call_args.args[0])
        with patch("host.link_import.fetch", return_value=(URL, "text/html", moved.replace(b"/new", b"//example.com"))), \
                self.assertRaises(LinkError):
            _download_document(URL, None)
        turns = verdict()
        with patch("host.link_import.fetch", return_value=(URL, "text/html", PAGE)), self.assertRaises(LinkError):
            prepare_link(URL, self.root, turns, cancelled=lambda: True)
        turns.run_structured_json.assert_not_called()

    def test_markdown_metadata_never_becomes_a_reader_section(self):
        from core.library_import import LocalMarkdownParser
        file = self.root / "untitled.md"
        text = '---\ntitle: "观察雨后的屋顶" # original\ndate: 2026-01-02\n---\n\n## 排水速度\n\n第一段。\n'
        raw = text.replace("\n", "\r\n").encode("utf-8-sig")
        file.write_bytes(raw)
        bundle = self.root / "bundle"
        self.assertEqual("观察雨后的屋顶", LocalMarkdownParser().parse(file, bundle)["title"])
        self.assertEqual(raw, (bundle / "source.md").read_bytes())
        document = (bundle / "content.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual("# 观察雨后的屋顶", document[0])
        self.assertEqual(text.splitlines()[4:], document[4:])
        ir = json.loads((bundle / "source-ir.json").read_bytes())
        self.assertEqual(["观察雨后的屋顶", "排水速度"], [s["title"] for s in ir["sections"]])
        self.assertEqual([8, 8], ir["blocks"][-1]["anchors"]["markdown"]["source_lines"])
        self.assertEqual("Title spanning two lines", markdown_title("---\ntitle: >-\n  Title spanning\n  two lines\n---\nBody"))
        self.assertEqual(1, markdown_body("---\ntitle: 'A reader''s guide'\n---\n# A reader's guide\n").count("guide"))
        prose = "---\nAn ordinary sentence.\n---\nBody\n"
        self.assertEqual(prose, markdown_body(prose))
        with self.assertRaises(WorkspaceError):
            markdown_body("---\ntitle: No body\n---\n")

    def test_preserve_verified_acronyms_and_discard_unrelated_metadata(self):
        data = b'<meta name="citation_title" content="Example (GELUs)">'
        with patch("host.link_import.fetch", return_value=("https://arxiv.org/abs/1606.08415", "text/html", data)):
            url = "https://arxiv.org/pdf/1606.08415"
            self.assertEqual("Example (GELUs)", _arxiv_title(url, "EXAMPLE (GELUS)"))
            self.assertEqual("SOMETHING ELSE", _arxiv_title(url, "SOMETHING ELSE"))

    def test_file_html_title_and_literal_code(self):
        from core.html_article import LocalHTMLParser
        file = self.root / "download.html"
        file.write_bytes(PAGE.replace(b"<title>", b'<meta property="og:title" content="Why do queues grow? | Notes"><title>')
                         .replace(b"let x = 2;", b"let x = 2;\\n![example](not-a-file.png)")
                         .replace(b"</article>", b'<iframe src="about:blank" class="example"></iframe>'
                                  b'<section class="article-footer"><svg viewBox="0 0 200 200"></svg></section></article>'))
        bundle = self.root / "candidate"
        result = LocalHTMLParser().parse(file, bundle)
        self.assertEqual(TITLE, result["title"])
        _validate_parser_bundle(bundle)
        md = (bundle / "content.md").read_text(encoding="utf8")
        self.assertIn("交互示例", md)
        self.assertIn("not-a-file.png", md)

    def test_empty_or_unverified_pdf_cannot_pass(self):
        with self.assertRaises(LinkError):
            classify(verdict("other"), [TITLE], "sample " * 100, pdf=True)
        with self.assertRaises(LinkError):
            classify(verdict("paper"), [TITLE], "", pdf=True)
        self.assertEqual(TITLE, classify(verdict("article"), [], TITLE + " sample" * 100, pdf=True))

    def test_model_deadline_covers_blocked_startup_and_does_not_leak_late_results(self):
        started, unblock, closed = threading.Event(), threading.Event(), threading.Event()
        backend = Mock()
        backend.close.side_effect = closed.set

        def start(**kwargs):
            started.set()
            unblock.wait(5)
            return backend

        turns = CandidateTurns(start)
        try:
            with self.assertRaises(TimeoutError):
                turns.run_structured_json("evidence", instructions="inspect", timeout=.3, cancelled=lambda: False)
            self.assertTrue(started.is_set())
        finally:
            unblock.set()
        self.assertTrue(closed.wait(3))
        backend.start_turn.assert_not_called()

    def test_invalid_model_output_can_be_retried_without_publishing(self):
        turns = verdict()
        for result in [None, {}, {"kind": [], "title": TITLE}, {"kind": "article", "title": TITLE, "extra": 1}]:
            turns.run_structured_json.return_value = result, False
            with self.subTest(result=result), self.assertRaises(LinkError) as exc:
                classify(turns, [TITLE], "sample " * 100, pdf=False)
            self.assertEqual("link_verdict", exc.exception.error_id)
            self.assertTrue(exc.exception.retryable)
        turns.run_structured_json.return_value = {"kind": "article", "title": TITLE}, False
        self.assertEqual(TITLE, classify(turns, [TITLE], "sample " * 100, pdf=False))
