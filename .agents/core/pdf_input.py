"""Bounded validation of a PDF before submitting a new parsing task."""
import json
import subprocess
import sys
from pathlib import Path


def inspect_pdf(path: Path, *, excerpt=False) -> str:
    from .workspace_errors import WorkspaceError

    try:
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve()), str(path),
             "excerpt" if excerpt else "check"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=20, check=True,
        )
        return json.loads(result.stdout)
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 3:
            raise WorkspaceError("source_pdf_encrypted", "PDF 需要密码，请上传可直接打开的版本。") from None
        if exc.returncode == 4:
            raise WorkspaceError("source_pdf_dependency", "缺少 PDF 读取组件，请安装 Host 依赖。") from None
    except subprocess.TimeoutExpired:
        raise WorkspaceError("source_pdf_timeout", "PDF 检查超时，请检查文件或重新导出后再试。") from None
    except (OSError, ValueError):
        pass
    raise WorkspaceError("source_pdf_invalid", "PDF 损坏、缺少页面或下载不完整，请检查后重新上传。")


if __name__ == "__main__":
    # Read outside the Host process so a broken page cannot hold a worker
    # indefinitely. Scanned file uploads are valid even without a text layer.
    try:
        from pypdf import PdfReader
    except ImportError:
        sys.exit(4)
    with open(sys.argv[1], "rb") as stream:
        reader = PdfReader(stream)
        if reader.is_encrypted and not reader.decrypt(""):
            sys.exit(3)
        pages = reader.pages
        if not len(pages):
            sys.exit(2)
        text = ""
        if sys.argv[2] == "excerpt":
            indices = sorted({0, min(1, len(pages) - 1), len(pages) - 1})
            text = "\n".join(pages[i].extract_text()[:12000] for i in indices)
        print(json.dumps(text))
