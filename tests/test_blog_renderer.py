from __future__ import annotations

import json
import shutil
import subprocess
import unittest
import uuid
import zlib
from pathlib import Path

from core import (
    ARTICLE_BLOG_METHOD_VERSION,
    BlogCore,
    WorkspaceError,
    blog_root,
    blog_status,
    bundle_fingerprint,
    validate_blog_candidate,
    validate_blog_metadata,
)
from core.article_blog import STATUS_COMPLETED, STATUS_FAILED, STATUS_PENDING
from core.blog_renderer import BlogError, prepare_registered, render_html


ROOT = Path(__file__).resolve().parents[1]


def png_bytes(payload: bytes = b"figure") -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return len(body).to_bytes(4, "big") + kind + body + (zlib.crc32(kind + body) & 0xFFFFFFFF).to_bytes(4, "big")

    header = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(b"IHDR", (1).to_bytes(4, "big") + (1).to_bytes(4, "big") + bytes([8, 6, 0, 0, 0]))
    return header + ihdr + chunk(b"IDAT", zlib.compress(payload)) + chunk(b"IEND", b"")


BLOG_BODY = "\n".join(
    [
        "# 固件论文带读",
        "",
        "## 导语与问题背景",
        "",
        "本文要解决的是一个具体的吞吐瓶颈。" + "展开说明。" * 140,
        "",
        "## 方法与机制",
        "",
        "核心模块按输入、输出与设计原因展开；公式说明变量与约束。" + "机制细节。" * 140,
        "",
        "## 实验与证据",
        "",
        "表格说明指标方向、基线与决定性差异；消融支持哪个设计选择。" + "证据细节。" * 140,
        "",
        "![Figure 1](assets/image-001.png)",
        "",
        "## 局限与边界",
        "",
        "结果只在给定配置下成立。" + "边界说明。" * 90,
        "",
        "## 参考文献",
        "",
        "1. Fixture Authors. 2026. Fixture Paper. arXiv:0000.0000。",
    ]
)

EVIDENCE_BODY = "\n".join(
    [
        "# Evidence Map",
        "",
        "## 贡献与原文锚点",
        "",
        "| 贡献 | 原文锚点 | 报告的证据 | 假设与边界 |",
        "|---|---|---|---|",
        "| 提升吞吐 | 第 3 节 | Table 2 | 仅在单核配置下验证 |",
    ]
)


class BlogRendererTests(unittest.TestCase):
    def test_reading_emphasis_preserves_literal_regions(self):
        def render(text):
            (self.root / "blog.md").write_text(text, encoding="utf-8")
            render_html(self.root)
            return (self.root / "index.html").read_text(encoding="utf-8")

        output = render('# 主标题\n\n## 机制\n\n### 输入\n\n**术语**：==带条件的结论==。\n\n'
                        '- **模块**：==减少搬运==\n\n'
                        '| 对象 | 作用 |\n|---|---|\n| **缓存** | ==减少访问== |\n\n'
                        '> ==保留边界==')
        for fragment in ('<h1>主标题</h1>', '<h2>机制</h2>', '<h3>输入</h3>',
                         '<strong>术语</strong>', '<mark>带条件的结论</mark>',
                         '<td><strong>缓存</strong></td>', '<td><mark>减少访问</mark></td>',
                         '<blockquote><p><mark>保留边界</mark></p></blockquote>'):
            self.assertIn(fragment, output)
        protected = render('`==code== **literal**` $x==y$\n\n'
                           '```text\n==fenced== **literal**\n```\n\n'
                           '[**链接**](https://example.org/==path==)\n\n'
                           '![==图注==](assets/==figure==.png)\n\n'
                           r'\==escaped== <script>alert(1)</script>')
        self.assertNotIn('<mark>', protected)
        self.assertIn('<code>==code== **literal**</code>', protected)
        self.assertIn('data-tex="x==y"', protected)
        self.assertIn('href="https://example.org/==path=="><strong>链接</strong>', protected)
        self.assertIn('src="assets/==figure==.png"', protected)
        self.assertIn('&lt;script&gt;', protected)

    def setUp(self):
        runs = ROOT / "tmp" / "test-runs"
        runs.mkdir(parents=True, exist_ok=True)
        self.root = runs / f"article-blog-{uuid.uuid4().hex[:8]}"
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.root)

    @staticmethod
    def _snapshot(paths):
        return {path: path.read_bytes() for root in paths for path in root.rglob("*") if path.is_file()}

    def _registered_paper(self, *, valid_bundle: bool = True):
        workspace = self.root / "workspace"
        source_root = workspace / "sources" / "Fixture-paper"
        bundle = source_root / "parser-bundle"
        (bundle / "images").mkdir(parents=True)
        (source_root / "source.yaml").write_text(
            json.dumps(
                {
                    "source_kind": "paper_pdf",
                    "source_id": "Fixture-paper",
                    "title": "Fixture Paper",
                    "short_name": "Fixture",
                    "identity": "fixture:blog",
                }
            ),
            encoding="utf-8",
        )
        (bundle / "source.pdf").write_bytes(b"%PDF fixture")
        (bundle / "content.md").write_text(
            "# Fixture Paper\n\n## Method\nEvidence.\n\n![Figure](images/image-001.png)\n",
            encoding="utf-8",
        )
        (bundle / "metadata.json").write_text(
            '{"title": "Fixture Paper", "source_kind": "paper_pdf", "language": "en", "parser": "article-parser", "batch_id": "fixture-batch"}\n',
            encoding="utf-8",
        )
        (bundle / "validation.json").write_text(json.dumps({"ok": valid_bundle}) + "\n", encoding="utf-8")
        (bundle / "images" / "image-001.png").write_bytes(png_bytes())
        (workspace / "state.json").write_bytes(b"not blog input\n")
        reading = source_root / "reading"
        (reading / "plans" / "plan-001").mkdir(parents=True)
        (reading / "plans" / "plan-001" / "chunks.jsonl").write_bytes(b"private chunks\n")
        (reading / "plans" / "plan-001" / "glossary.tsv").write_bytes(b"private glossary\n")
        return workspace, source_root, bundle

    def test_prepare_builds_skeleton_and_core_publishes_blog_without_reading_access(self):
        workspace, source_root, bundle = self._registered_paper()
        protected_before = self._snapshot((bundle, source_root / "reading"))
        pointers_before = (workspace / "state.json").read_bytes()
        candidate = source_root / ".blog-candidate"

        prepared = prepare_registered(workspace, "Fixture-paper", candidate)

        self.assertTrue(prepared["ok"])
        self.assertFalse(blog_root(workspace, "Fixture-paper").exists())

        core = BlogCore(workspace)
        installed = core.install_prepared(
            source_id="Fixture-paper", candidate=candidate, writer_id="test-writer", request_id="req-1"
        )
        self.assertEqual("installed", installed["status"])

        blog = source_root / "blog"
        self.assertTrue((blog / "evidence" / "evidence-map.md").is_file())
        self.assertTrue((blog / "assets" / "image-001.png").is_file())
        self.assertTrue((blog / "metadata.json").is_file())
        self.assertFalse((blog / "source.pdf").exists())

        metadata = json.loads((blog / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual("Fixture-paper", metadata["source_id"])
        self.assertEqual("article-blog", metadata["method"])
        self.assertEqual(ARTICLE_BLOG_METHOD_VERSION, metadata["method_version"])
        self.assertEqual(bundle_fingerprint(bundle), metadata["bundle_fingerprint"])
        validate_blog_metadata(metadata, source_id="Fixture-paper", bundle=bundle)

        status = blog_status(workspace, "Fixture-paper")
        self.assertTrue(status["generated"])
        self.assertEqual(
            {"reading_blog": STATUS_PENDING, "html": STATUS_PENDING},
            {name: entry["status"] for name, entry in status["artifacts"].items()},
        )
        self.assertEqual(protected_before, self._snapshot((bundle, source_root / "reading")))
        self.assertEqual(pointers_before, (workspace / "state.json").read_bytes())

    def test_replayed_install_returns_the_recorded_result_without_republishing(self):
        workspace, source_root, _ = self._registered_paper()
        candidate = source_root / ".blog-candidate"
        prepare_registered(workspace, "Fixture-paper", candidate)
        core = BlogCore(workspace)
        first = core.install_prepared(
            source_id="Fixture-paper", candidate=candidate, writer_id="test-writer", request_id="req-1"
        )
        blog = source_root / "blog"
        (blog / "blog.md").write_text(BLOG_BODY, encoding="utf-8")
        before = self._snapshot((blog,))
        replay = core.install_prepared(
            source_id="Fixture-paper", candidate=blog, writer_id="test-writer", request_id="req-1"
        )
        self.assertEqual(first["version"], replay["version"])
        self.assertEqual(before, self._snapshot((blog,)))

    def test_a_second_writer_cannot_commit_blog_assets(self):
        workspace, source_root, _ = self._registered_paper()
        candidate = source_root / ".blog-candidate"
        prepare_registered(workspace, "Fixture-paper", candidate)
        core = BlogCore(workspace)
        core.install_prepared(
            source_id="Fixture-paper", candidate=candidate, writer_id="writer-a", request_id="req-1"
        )
        with self.assertRaises(WorkspaceError) as caught:
            core.commit(
                source_id="Fixture-paper",
                files={"blog.md": BLOG_BODY},
                statuses={"reading_blog": STATUS_COMPLETED},
                writer_id="writer-b",
                request_id="req-2",
            )
        self.assertEqual("writer_conflict", caught.exception.error_id)
        self.assertFalse((source_root / "blog" / "blog.md").exists())

    def test_commit_is_idempotent_and_records_status(self):
        workspace, source_root, _ = self._registered_paper()
        candidate = source_root / ".blog-candidate"
        prepare_registered(workspace, "Fixture-paper", candidate)
        core = BlogCore(workspace)
        core.install_prepared(
            source_id="Fixture-paper", candidate=candidate, writer_id="writer-a", request_id="req-1"
        )
        first = core.commit(
            source_id="Fixture-paper",
            files={"blog.md": BLOG_BODY},
            statuses={"reading_blog": STATUS_COMPLETED},
            writer_id="writer-a",
            request_id="req-2",
        )
        written = (source_root / "blog" / "blog.md").read_text(encoding="utf-8")
        (source_root / "blog" / "blog.md").write_text("tampered", encoding="utf-8")
        replay = core.commit(
            source_id="Fixture-paper",
            files={"blog.md": "other"},
            statuses={"reading_blog": STATUS_FAILED},
            writer_id="writer-a",
            request_id="req-2",
        )
        self.assertEqual(first["version"], replay["version"])
        self.assertEqual("tampered", (source_root / "blog" / "blog.md").read_text(encoding="utf-8"))
        status = blog_status(workspace, "Fixture-paper")
        self.assertEqual(STATUS_COMPLETED, status["artifacts"]["reading_blog"]["status"])
        self.assertEqual(written, BLOG_BODY)

    def test_prepare_rejects_an_invalid_bundle_without_touching_private_data(self):
        workspace, source_root, bundle = self._registered_paper(valid_bundle=False)
        protected_before = self._snapshot((bundle, source_root / "reading"))
        pointers_before = (workspace / "state.json").read_bytes()

        with self.assertRaises(BlogError) as caught:
            prepare_registered(workspace, "Fixture-paper", source_root / ".blog-candidate")

        self.assertEqual("parser_bundle_invalid", caught.exception.error_id)
        self.assertFalse(blog_root(workspace, "Fixture-paper").exists())
        self.assertEqual(protected_before, self._snapshot((bundle, source_root / "reading")))
        self.assertEqual(pointers_before, (workspace / "state.json").read_bytes())

    def test_prepare_and_check_a_blog_workspace(self):
        workspace, _, bundle = self._registered_paper()
        blog = self.root / "blog"

        prepared = prepare_registered(workspace, "Fixture-paper", blog)
        self.assertTrue(prepared["ok"])
        self.assertTrue((blog / "assets" / "image-001.png").is_file())
        self.assertFalse((blog / "source.pdf").exists())
        self.assertIn("Fixture Paper", (blog / "evidence" / "evidence-map.md").read_text(encoding="utf-8"))

        failed = validate_blog_candidate(blog, bundle=bundle)
        self.assertFalse(failed["ok"])
        self.assertIn("blog.md is missing or empty", failed["errors"])

        (blog / "evidence" / "evidence-map.md").write_text(EVIDENCE_BODY, encoding="utf-8")
        (blog / "blog.md").write_text(BLOG_BODY, encoding="utf-8")
        rendered = render_html(blog)
        self.assertTrue(rendered["ok"])
        html = (blog / "index.html").read_text(encoding="utf-8")
        self.assertIn("<h1>", html)
        # Self-contained by default: the referenced image is inlined, not linked.
        self.assertIn("data:image/png;base64,", html)
        self.assertNotIn('src="assets/image-001.png"', html)

        checked = validate_blog_candidate(blog, bundle=bundle, require_html=True)
        self.assertEqual([], checked["errors"])
        self.assertTrue(checked["ok"])

    def test_reading_html_omits_internal_diagnostics_without_changing_evidence(self):
        blog = self.root / "quiet-blog"
        (blog / "evidence").mkdir(parents=True)
        (blog / "blog.md").write_text("# Reading\n\n第 2 节解释了方法。\n", encoding="utf-8")
        metadata = {"warnings": ["审计证据与证据缺口"], "verification_level": "paper_reading"}
        (blog / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        evidence = blog / "evidence" / "evidence-map.md"
        evidence.write_text("原文锚点和内部审计证据", encoding="utf-8")
        protected = (blog / "metadata.json", evidence, blog / "blog.md")
        before = {path: path.read_bytes() for path in protected}
        render_html(blog)
        markup = (blog / "index.html").read_text(encoding="utf-8")
        self.assertIn("第 2 节解释了方法", markup)
        self.assertNotIn('<aside class="source-evidence">', markup)
        self.assertNotIn('href="#bundle-', markup)
        self.assertNotIn("<footer>", markup)
        for label in ("原文锚点", "证据缺口", "审计证据", "实现核查层级"):
            self.assertNotIn(label, markup)
        self.assertEqual(before, {path: path.read_bytes() for path in protected})

    def test_bundle_fingerprint_binding_detects_a_changed_bundle(self):
        workspace, source_root, bundle = self._registered_paper()
        candidate = source_root / ".blog-candidate"
        prepare_registered(workspace, "Fixture-paper", candidate)
        metadata = json.loads((candidate / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(bundle_fingerprint(bundle), metadata["bundle_fingerprint"])
        (bundle / "content.md").write_text("# Fixture Paper\n\nDifferent body.\n", encoding="utf-8")
        with self.assertRaises(WorkspaceError) as caught:
            validate_blog_metadata(metadata, source_id="Fixture-paper", bundle=bundle)
        self.assertEqual("blog_bundle_mismatch", caught.exception.error_id)


class ArticleBlogBoundaryTests(unittest.TestCase):
    @staticmethod
    def _tracked_paths():
        completed = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
        )
        return completed.stdout.splitlines()

    def test_active_surface_has_no_paper2blog_reference(self):
        allowed = {
            # The historical asset name is only defined where it is retired.
            "CONTEXT.md",
            "docs/adr/0013-article-blog-dual-artifacts-and-failure-semantics.md",
            "docs/requirements/v0.2/stage-2-blog.md",
            "tests/test_blog_renderer.py",  # This guard names the retired identifier itself.
        }
        findings = []
        for relative in self._tracked_paths():
            if relative in allowed or relative.startswith(".scratch/"):
                continue
            path = ROOT / relative
            if not path.is_file() or path.suffix.lower() not in {".py", ".md", ".yaml", ".json", ".ts", ".tsx"}:
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if "paper2blog" in content:
                findings.append(relative)
        self.assertEqual([], findings)

    def test_retired_methods_tree_is_absent(self):
        self.assertFalse((ROOT / "methods").exists())


if __name__ == "__main__":
    unittest.main()
