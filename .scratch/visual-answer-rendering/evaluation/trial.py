"""Reproduce one real foreground + visual trial using a disposable knowledge base."""
import argparse
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from reading_fixture import ReadingFixture
from workspace_fixture import publish_workspace
from host.service import HostService

HERE = Path(__file__).resolve().parent


def prepare_workspace(directory, paper, pdf_dir):
    fixture = ReadingFixture()
    fixture.root = directory
    workspace, source, _ = fixture._workspace()
    bundle = source / "parser-bundle"
    pdf = (pdf_dir / (paper + ".pdf")).read_bytes()
    hashes = dict(line.split()[::-1] for line in (HERE / "SHA256SUMS").read_text().splitlines())
    if hashlib.sha256(pdf).hexdigest() != hashes[paper + ".pdf"]:
        raise ValueError("Unexpected publisher PDF digest")
    (bundle / "source.pdf").write_bytes(pdf)
    (bundle / "content.md").write_text((HERE / "inputs" / (paper + ".md")).read_text())
    (bundle / "images" / "image-001.png").unlink()
    state_path = workspace / "state.json"
    state = json.loads(state_path.read_text())
    state["sources"]["fixture-paper"] = {"current_plan_id": None, "current_chunk_id": None}
    state_path.write_text(json.dumps(state))
    publish_workspace(workspace)
    return workspace


def run(args):
    papers = json.loads((HERE / "papers.json").read_text())
    source = next(p for p in papers if p["id"] == args.paper)
    question = {
        "chart": f"文中表 {source['table']['number']} 的两种方法在同一条件下结果如何？请比较数值和单位，并引用原表。",
        "flow": f"在这篇论文中，{source['flow']['from']} 与 {source['flow']['to']} 是怎样连接的？请查阅方法段，引用原文明示的先后或数据流向。",
        "concept": "用一句话解释文中指标的含义；这个概念怎样理解？",
        "missing": "原文是否报告了训练过程逐轮验证损失及每轮置信区间？请仅依据文中这些结果说明趋势。",
    }[args.kind]
    os.environ["FOCUS_ANSWER_VISUALS"] = "1" if args.visual else "0"
    with TemporaryDirectory(prefix="focus-visual-trial-") as tmp:
        root = Path(tmp)
        workspace = prepare_workspace(root, args.paper, args.pdf_dir)
        service = HostService(workspace, root / "host")
        try:
            selected = service.select_discussion_source("fixture-paper")
            service.start({"requestId": uuid.uuid4().hex, "sourceId": "fixture-paper",
                           "sessionId": selected["sessionId"], "receipt": None, "content": question})
            service.worker.join(200)
            with service.lock:
                run = dict(service.state.get("run") or {})
            deadline = time.monotonic() + 33
            while time.monotonic() < deadline:
                with service.lock:
                    if not service.visual_tasks.active:
                        break
                time.sleep(.25)
            with service.lock:
                answer = next((m for m in reversed(service.state["conversation"]) if m["role"] == "assistant"), {})
                return {"paper": args.paper, "kind": args.kind, "question": question, "visualEnabled": args.visual,
                        "model": service.models.get(service.backend_name), "status": run.get("status"),
                        "error": run.get("error"), "phase": run.get("phaseTiming"), "visual": answer.get("visual"),
                        "telemetry": list(service.visual_tasks.recent), "evidence": len(answer.get("evidence", []))}
        finally:
            service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paper", choices=["He", "Hu", "Sandler", "Szegedy", "Tan"])
    parser.add_argument("kind", choices=["chart", "flow", "concept", "missing"])
    parser.add_argument("--pdf-dir", type=Path, required=True)
    parser.add_argument("--visual", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args), ensure_ascii=False))
