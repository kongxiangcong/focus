from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents" / "skills"


def is_git_ignored(candidate: Path) -> bool:
    completed = subprocess.run(
        ["git", "check-ignore", "--quiet", str(candidate)],
        cwd=ROOT,
        check=False,
    )
    return completed.returncode == 0


class RepositoryBoundaryTests(unittest.TestCase):
    @staticmethod
    def _tracked_paths():
        return subprocess.run(
            ["git", "ls-files"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()

    def test_article_parser_has_no_publisher_or_capture_adapter(self) -> None:
        script = (SKILLS / "article-parser" / "scripts" / "article_parser.py").read_text(encoding="utf-8")
        prohibited = re.compile(r"zhihu|wechat|weixin|mhtml|playwright|selenium|print[-_ ]?pdf", re.IGNORECASE)
        self.assertIsNone(prohibited.search(script))

    def test_private_workspace_root_is_ignored(self) -> None:
        for candidate in (
            ROOT / "workspace" / "state.json",
            ROOT / "knowledge-base" / "focus-workspace.json",
            ROOT / ".focus-host" / "host.sqlite3",
            ROOT / ".focus-runtime" / "runtime.bin",
            ROOT / "ui" / "apps" / "standalone" / "dist-fixture" / "index.html",
        ):
            self.assertTrue(is_git_ignored(candidate), f"Expected {candidate} to be git-ignored")

    def test_private_workspace_artifacts_are_not_tracked(self) -> None:
        tracked = self._tracked_paths()
        private_filenames = {"state.json", "chunks.jsonl", "glossary.tsv", "focus-workspace.json"}
        prohibited = [
            path
            for path in tracked
            if path.startswith(("workspace/", "knowledge-base/", ".focus-host/", ".focus-runtime/"))
            or re.match(r"^(?:knowledge-base-[^/]+|\.focus-host-[^/]+)/", path)
            or path.startswith(("ui/apps/standalone/dist/", "ui/apps/standalone/dist-fixture/"))
            or (path.lower().endswith(".pdf") and not path.startswith("tests/fixtures/"))
            or re.search(r"(^|/)(?:papers|sources)/[^/]+/(parser-bundle|blog|reading)(/|$)", path)
            or Path(path).name in private_filenames
            or Path(path).name == ".env"
            or Path(path).suffix.lower() in {".pem", ".key", ".p12", ".pfx"}
        ]

        self.assertEqual([], prohibited)

    def test_tracked_text_contains_no_live_credentials_or_signed_urls(self) -> None:
        findings = []
        long_token = re.compile(r"(?:MINERU_API_TOKEN|DEEPSEEK_API_KEY|OPENAI_API_KEY)\s*=\s*[A-Za-z0-9_.-]{24,}")
        signed_url = re.compile(
            r"https://(?![^/]*(?:example|example\.test)(?:/|$))[^\s\"']+"
            r"(?:X-Amz-Signature|signature|token)=[A-Za-z0-9%_-]{16,}",
            re.IGNORECASE,
        )
        for relative in self._tracked_paths():
            path = ROOT / relative
            if not path.is_file():
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if long_token.search(content) or signed_url.search(content):
                findings.append(relative)
        self.assertEqual([], findings)

    def test_active_surface_contains_no_retired_modes_learning_or_hash_runtime(self) -> None:
        retired_names = (
            "focus" + "-guide",
            "focus" + "-explain",
            "Explanation" + "WorkspaceCore",
            "current" + "_explanation_id",
            "Continue" + " Explanation",
            "Explanation" + " Session",
        )
        retired = re.compile(
            r"\b(?:" + "|".join(re.escape(name) for name in retired_names) + r")\b",
            re.IGNORECASE,
        )
        python_only = re.compile(
            r"\b(?:Scout|Study|Mastery|assessment|cognitive[_ -]?profile|retention|"
            r"ask-paper|paper-study|paper-assess|content[_ -]?hash|hashlib|sha256)\b",
            re.IGNORECASE,
        )
        findings = []
        roots = (ROOT / ".agents", ROOT / "tests", ROOT / "README.md", ROOT / "CONTEXT.md")
        for root in roots:
            paths = root.rglob("*") if root.is_dir() else (root,)
            for path in paths:
                if not path.is_file() or path.suffix.lower() not in {".py", ".md", ".yaml"}:
                    continue
                if path.name == "test_repository_boundaries.py":
                    continue
                content = path.read_text(encoding="utf-8")
                python_matches = list(python_only.finditer(content)) if path.suffix.lower() == ".py" else []
                # Hashing is only allowed where it binds a published asset to the
                # original or Bundle it was derived from, never as a reading runtime.
                if path.relative_to(ROOT).as_posix() in {
                    ".agents/core/article_blog.py",
                    ".agents/core/reading_application.py",
                    # Reading backups and historical PDF links verify the original bytes.
                    ".agents/core/reading_versions.py",
                    "tests/test_source_reading_http.py",
                    # Local and cloud MinerU evidence binds Bundle bytes.
                    ".agents/core/source_provenance.py",
                    # Evidence IDs bind the accepted quote to its discussion request.
                    ".agents/core/source_reading.py",
                    ".agents/core/local_mineru.py",
                    ".agents/core/mineru.py",
                    # Parser identity binds the published Source to its original.
                    ".agents/skills/article-parser/scripts/article_parser.py",
                    # Editorial reference auditing fingerprints inspected files.
                    ".agents/skills/editorial-ui/scripts/audit_reference.py",
                    ".agents/skills/editorial-ui/scripts/build_starters.py",
                    ".agents/skills/editorial-ui/tests/test_reference_audit.py",
                    # The clear test fingerprints workspace files to prove no mutation.
                    "tests/test_status_clear_host.py",
                }:
                    python_matches = [m for m in python_matches if m.group(0).lower() not in {"hashlib", "sha256"}]
                if retired.search(content) or python_matches:
                    findings.append(path.relative_to(ROOT).as_posix())
        self.assertEqual([], findings)

    def test_synthetic_fixtures_remain_trackable(self) -> None:
        candidate = ROOT / "tests" / "fixtures" / "synthetic-paper.pdf"
        self.assertFalse(is_git_ignored(candidate))

    def test_replaced_source_and_mapping_contracts_have_no_legacy_surface(self) -> None:
        tracked_surface = [
            *ROOT.joinpath(".agents").rglob("*.py"),
            *ROOT.joinpath(".agents").rglob("SKILL.md"),
            *ROOT.joinpath(".agents").rglob("*.yaml"),
            *ROOT.joinpath("docs").rglob("*.md"),
        ]
        forbidden = (
            "--authorize-" + "upload",
            "--authorize-" + "cloud-fetch",
            "--" + "draft",
            '"topics": [',
        )
        findings = []
        for path in tracked_surface:
            text = path.read_text(encoding="utf-8")
            if any(value in text for value in forbidden):
                findings.append(path.relative_to(ROOT).as_posix())
        self.assertEqual([], findings)


if __name__ == "__main__":
    unittest.main()
