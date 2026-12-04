"""The real Runtime adapter returns candidates for guarded Core commits."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from host.blog_runtime import AgentBlogRuntime, READING_BLOG_SCHEMA


class RecordingAgentBlogRuntime(AgentBlogRuntime):
    def __init__(self):
        self.calls = []

    def _run(self, prompt, *, cwd, schema=None, scope=None):
        self.calls.append((prompt, cwd, schema))
        if schema is READING_BLOG_SCHEMA:
            return {"evidence_map": "# 原文证据", "blog": "# 带读博客"}
        raise AssertionError("Unexpected Runtime schema")


class BlogRuntimeTests(unittest.TestCase):
    def test_returns_structured_articles_without_model_file_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            bundle = base / "bundle"
            bundle.mkdir()
            (bundle / "content.md").write_text("## 1 Method\nFigure 1 shows the design.", encoding="utf-8")
            candidate = base / "candidate"
            (candidate / "assets").mkdir(parents=True)
            (candidate / "assets" / "image-001.png").write_bytes(b"fixture")
            (candidate / "evidence").mkdir()
            (candidate / "evidence" / "evidence-map.md").write_text("# 共享证据", encoding="utf-8")
            runtime = RecordingAgentBlogRuntime()

            reading = runtime.write_artifact(
                artifact="reading_blog", bundle=bundle, candidate=candidate,
                network=False,
            )


            self.assertEqual({"evidence/evidence-map.md", "blog.md"}, set(reading["files"]))
            self.assertFalse((candidate / "blog.md").exists())
            self.assertIn("Figure 1 shows the design", runtime.calls[0][0])
            self.assertIn("image-001.png", runtime.calls[0][0])
            for prompt, _, _ in runtime.calls:
                self.assertIn("**专业术语**", prompt)
                self.assertIn("==关键结论或因果关系==", prompt)
                self.assertIn("不跳级", prompt)
                self.assertIn("保留条件、否定和不确定性", prompt)
                self.assertIn("文内 [n]", prompt)
                self.assertIn("## 参考文献", prompt)
                self.assertNotIn("文内以作者／团队与年份", prompt)
                self.assertNotIn("两篇正文", prompt)


if __name__ == "__main__":
    unittest.main()
