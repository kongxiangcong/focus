"""Shared Reading Application for preparation and navigation.

Runtime returns candidates; only ReadingCore commits reading assets. Host
starts a task and projects its status without owning the business sequence.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from .reading_workspace import (
    WorkspaceCore, WorkspaceError, _effective_reading_record, _identifier, _needs_translation,
    _read_chunk_records, _read_document, _read_glossary, _read_reading_record,
    _reading_plan_records, _source_bundle_at_version, _source_heading_paths, _protected_source_ranges, _validate_parser_bundle, _write_document,
    _last_plan_number, has_started_reading, validate_source_id,
)
from .source_library import SourceLibrary
from .source_provenance import reuse_bundle_reads
from .source_markdown import source_lines, trim_translation
from .source_translation import SourceTranslation, TranslationIssue
from .translation_quality import SEVERITIES, normalize_quality_report, quality_report, replace_chunk_review, saved_quality_findings
from .translation_repair import active_repair, finish_repair, repair_scope, reserve_repair
from .reading_diagnostics import preparation_diagnostics
from .reading_progress import enqueue
from .reading_structure import validate_structure
from .reading_versions import (pending_reset, plan_reading_version, selected_version, translation_path,
                               version_bundle, version_cursor, version_metadata, version_reading_directory)

METHOD_VERSION = "focus-reading-v0.2"
_LOCK = threading.RLock()


def _reference_heading(heading: str) -> bool:
    return re.fullmatch(r"(?:\d+(?:\.\d+)*[.)、]?\s*)?(?:references|bibliography|参考文献|参考资料|参考来源)",
                        heading.strip(), re.I) is not None


def _digest(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class ReadingRuntime(Protocol):
    """Produce candidates without writing Workspace assets."""

    def context(self, *, source_id: str, ranges: list[dict], previous: dict | None) -> dict: ...
    def plan(self, *, source_id: str, ranges: list[dict], context: dict) -> dict: ...
    def translate(self, *, source_id: str, chunk: dict, context: dict,
                  glossary: list[dict], neighbors: list[dict], issue: str | None) -> str: ...
    def check(self, *, source_id: str, chunks: list[dict],
              context: dict, glossary: list[dict]) -> dict: ...
    def cancel(self, source_id: str | None = None) -> None: ...


class ReadingCore:
    """The write boundary for a single Source's candidate preparation."""

    def __init__(self, workspace: Path, *, writer_id: str):
        self.workspace = Path(workspace).resolve()
        self.writer_id = writer_id
        self.core = WorkspaceCore(self.workspace)

    def _root(self, source_id: str) -> Path:
        source_id = validate_source_id(source_id)
        SourceLibrary(self.workspace).get(source_id)
        return self.workspace / "sources" / source_id

    def _path(self, source_id: str, reading_version=None) -> Path:
        state = _read_document(self.workspace / 'state.json')
        return version_reading_directory(self._root(source_id), state, source_id, reading_version) / 'preparation.json'

    def _bundle(self, source_id: str, reading_version=None):
        state = _read_document(self.workspace / 'state.json')
        return version_bundle(self._root(source_id), state, source_id, reading_version)

    def _bundle_version(self, source_id: str, reading_version=None) -> str:
        return self._bundle(source_id, reading_version)[1]

    def _reading_version(self, source_id: str, state=None) -> int:
        state = state if state is not None else _read_document(self.workspace / "state.json")
        return selected_version(state, source_id)

    def plan_belongs_to_version(self, source_id, plan_id, *, reading_version=None):
        state = _read_document(self.workspace / 'state.json')
        if reading_version is None:
            reading_version = selected_version(state, source_id)
        owner = plan_reading_version(self._root(source_id), state, source_id, plan_id)
        return owner == reading_version or (owner is None and not version_metadata(state, source_id, reading_version))

    def source_language(self, source_id: str, *, reading_version=None) -> str:
        metadata = _validate_parser_bundle(self._bundle(source_id, reading_version)[0])
        language = metadata.get("source_language", metadata["language"]).lower().replace("_", "-").split("-")[0]
        return "zh" if language in ("zh", "ch") else language

    def _source_translation(self, source_id, bundle, reading_version, *, source=None, plan_id=None, candidate=False):
        root = self._root(source_id)
        path = _source_bundle_at_version(root, bundle)
        state = _read_document(self.workspace / 'state.json')
        translation = translation_path(root, state, source_id, reading_version, plan_id, candidate=candidate)
        return SourceTranslation(root, path, source_id, bundle, reading_version, source=source, path=translation)

    def _read(self, source_id: str, reading_version=None) -> dict | None:
        path = self._path(source_id, reading_version)
        return _read_document(path) if path.is_file() else None

    def _write(self, source_id: str, run: dict) -> None:
        _write_document(self._path(source_id, run.get("reading_version")), run)

    @staticmethod
    def _request_input(entry: dict) -> dict:
        return entry.get("input", entry)

    def request_result(self, source_id: str, request_id: str) -> dict | None:
        run = self._read(source_id)
        entry = (run or {}).get("requests", {}).get(request_id)
        return entry.get("result") if isinstance(entry, dict) else None

    def _find_run(self, state, source_id, run_id):
        selected = self._reading_version(source_id, state)
        versions = state.get("reading_versions", {}).get(source_id, {})
        for reading_version in dict.fromkeys([selected, *map(int, versions)]):
            run = self._read(source_id, reading_version)
            if run and run["run_id"] == run_id and run.get("reading_version", reading_version) == reading_version:
                return {**run, "reading_version": reading_version}
        return None

    def _guard(self, source_id: str, run_id: str, attempt: str, bundle: str) -> dict:
        state = _read_document(self.workspace / "state.json")
        run = self._find_run(state, source_id, run_id)
        if not run or run["attempt"] != attempt:
            raise WorkspaceError("reading_attempt_changed", "Preparation attempt is stale")
        reading_version = run["reading_version"]
        if version_metadata(state, source_id, reading_version).get("revoked_preparation") == run_id:
            raise WorkspaceError("reading_attempt_changed", "Preparation attempt is stale")
        reset_id = pending_reset(state, source_id, reading_version)
        if reset_id and run.get("reset_request_id") != reset_id:
            raise WorkspaceError("reading_attempt_changed", "Preparation attempt is stale")
        if run["status"] != "running":
            raise WorkspaceError("reading_attempt_closed", "Preparation cannot commit")
        if run["writer_id"] != self.writer_id:
            raise WorkspaceError("reading_writer_changed", "Another writer owns preparation")
        if run["bundle"] != bundle or self._bundle_version(source_id, reading_version) != bundle:
            raise WorkspaceError("reading_bundle_changed", "Parser Bundle changed")
        if run.get("plan_id") and run.get("plan_revision"):
            root = self._root(source_id) / "reading" / "plans" / run["plan_id"]
            if _digest(_read_chunk_records(root / "chunks.jsonl")) != run["plan_revision"]:
                raise WorkspaceError("reading_plan_changed", "Candidate Reading Plan changed")
            if run.get('structure_revision') and (not (root / 'structure.json').is_file()
                    or _digest(_read_document(root / 'structure.json')) != run['structure_revision']):
                raise WorkspaceError('reading_plan_changed', 'Candidate Article Structure changed')
            if run.get("glossary_revision") and _digest(_read_glossary(root / "glossary.tsv")) != run["glossary_revision"]:
                raise WorkspaceError("reading_glossary_changed", "Plan Glossary changed")
        return run

    def _guard_candidate(self, source_id: str, run_id: str, attempt: str, bundle: str,
                         step: str, candidate: Any) -> dict:
        try:
            return self._guard(source_id, run_id, attempt, bundle)
        except WorkspaceError as exc:
            if exc.error_id in ("reading_bundle_changed", "reading_plan_changed", "reading_glossary_changed"):
                path = self._root(source_id) / "reading" / "conflicts" / f"{run_id}-{uuid.uuid4().hex}.json"
                _write_document(path, {"source_id": source_id, "run_id": run_id, "attempt": attempt,
                                       "bundle": bundle, "step": step, "candidate": candidate,
                                       "reason": exc.error_id})
            raise

    def begin(self, source_id: str, *, request_id: str, rebuild: bool = False,
              runtime: dict | None = None, reading_version=None) -> dict:
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
            raise WorkspaceError("reading_request_invalid", "Unique request ID required")
        with _LOCK:
            state = _read_document(self.workspace / "state.json")
            if reading_version is None:
                reading_version = self._reading_version(source_id, state)
            bundle = self._bundle_version(source_id, reading_version)
            old = self._read(source_id, reading_version)
            if old and version_metadata(state, source_id, reading_version).get("revoked_preparation") == old["run_id"]:
                old = {**old, "status": "cancelled", "error": "已重新阅读，旧准备已取消。"}
            request_payload = {"operation": "rebuild" if rebuild else "begin", "source_id": source_id}
            requests = dict(old.get("requests", {})) if old else {}
            if request_id in requests:
                if self._request_input(requests[request_id]) != request_payload:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return old
            if old and old["bundle"] == bundle:
                if old["status"] in ("running", "ready") and not rebuild:
                    if old["status"] == "running" and old["writer_id"] != self.writer_id:
                        raise WorkspaceError("reading_writer_changed", "Another writer owns preparation")
                    if old["status"] == "ready" and not self._check_valid(source_id, old):
                        raise WorkspaceError("reading_ready_invalid", "Ready content has changed; rebuild explicitly")
                    old.setdefault("requests", {})[request_id] = {"input": request_payload,
                        "result": {"operation": "begin", "run_id": old["run_id"],
                                   "status": "reused", "source_id": source_id}}
                    self._write(source_id, old)
                    return old
                if old["status"] == "running":
                    raise WorkspaceError("reading_busy", "Preparation already running")
                if any(old.get(key) for key in ('translation_commit', 'document_repairs', 'recovery_candidates', 'recovery_missing', 'segment_recovery')):
                    raise WorkspaceError('reading_resume_required', '已有未完成的译文恢复，请从当前任务重试。')
            selected = version_cursor(state, source_id, reading_version)
            plan_id = None if rebuild or (old and old["bundle"] != bundle) else selected.get("current_plan_id")
            if plan_id and not (self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl").is_file():
                plan_id = None
            run = {
                "run_id": uuid.uuid4().hex, "request_id": request_id,
                "attempt": uuid.uuid4().hex, "writer_id": self.writer_id,
                "source_id": source_id, "bundle": bundle, "plan_id": plan_id,
                "reading_version": reading_version,
                "method": METHOD_VERSION, "runtime": runtime, "status": "running",
                "step": "context", "context": None, "context_revision": None,
                "glossary_revision": None, "plan_revision": None, "check": None, "repair_rounds": 0,
                "transport_retries": 0, "error": None, "timed_out": False, "rebuild": rebuild,
                "ready_plans": dict(old.get("ready_plans", {})) if old else {},
                "repair_ledger": old.get("repair_ledger", {}) if old and old['bundle'] == bundle else {},
                "requests": {**requests, request_id: {"input": request_payload,
                    "result": {"operation": request_payload["operation"], "run_id": None,
                               "status": "started", "source_id": source_id}}},
            }
            if old and old['bundle'] == bundle and old.get('segment_authority'):
                run['segment_authority'] = True
            if reset_id := pending_reset(state, source_id, reading_version):
                run["reset_request_id"] = reset_id
            run["requests"][request_id]["result"]["run_id"] = run["run_id"]
            self._write(source_id, run)
            return run

    def _version_run(self, state, source_id, reading_version):
        run = self._read(source_id, reading_version)
        reset_id = pending_reset(state, source_id, reading_version)
        if run is None or (reset_id and run.get("reset_request_id") != reset_id):
            return None
        return run

    def has_preparation(self, source_id: str) -> bool:
        """Check if auto-start is needed. Readiness still requires status()."""
        with _LOCK:
            state = _read_document(self.workspace / "state.json")
            version = self._reading_version(source_id, state)
            return self._version_run(state, source_id, version) is not None

    def status(self, source_id: str, *, reading_version=None) -> dict | None:
        with _LOCK, reuse_bundle_reads():
            state = _read_document(self.workspace / "state.json")
            if reading_version is None:
                reading_version = self._reading_version(source_id, state)
            run = self._version_run(state, source_id, reading_version)
            if run is None:
                return None
            run.setdefault('reading_version', reading_version)
            if version_metadata(state, source_id, reading_version).get("revoked_preparation") == run["run_id"]:
                run = {**run, "status": "cancelled", "error": "已重新阅读，旧准备已取消。"}
            selected = version_cursor(state, source_id, reading_version)
            selected_id = selected.get("current_plan_id")
            # The selected certificate and the current run may refer to
            # different plans. Share only identical reads within this lock.
            plan_status = cache(self._plan_status)
            selected_ready = bool(selected_id and self._plan_ready(
                source_id, selected_id, reading_version=reading_version, plan_status=plan_status))
            if run["bundle"] != self._bundle_version(source_id, reading_version):
                run.update(status='bundle_changed', error='准备对应的原文版本已变化。')
                return {**run, "ready": False, "diagnostics": preparation_diagnostics(run),
                        "selected_plan_id": selected_id, "selected_ready": selected_ready, "candidate": False}
            progress = plan_status(source_id, run["plan_id"], bundle=run["bundle"]) if run["plan_id"] else {
                "total": 0, "completed": 0, "pending": []}
            ready = run["status"] == "ready" and self._check_valid(source_id, run, plan_status=plan_status)
            resumable = run['status'] in ('failed', 'cancelled', 'interrupted')
            if run["status"] == "ready" and not ready:
                resumable = self._plan_revisions_match(source_id, run)
                run = {**run, "status": "commit_conflict", "error": "已准备的阅读内容发生变化，请重试。"}
            run.pop('repair_ledger', None)
            return {**run, **progress, 'diagnostics': preparation_diagnostics(run),
                    "ready": ready, 'resumable': resumable,
                    "selected_plan_id": selected_id, "selected_ready": selected_ready,
                    "candidate": bool(selected_id and run["plan_id"] != selected_id)}

    def note_plan(self, source_id, bundle, source, *, reading_version=None):
        """Return the prepared Plan and the canonical Markdown extent of each Chunk."""
        with _LOCK:
            run = self.status(source_id, reading_version=reading_version)
            return self._note_plan(source_id, bundle, source, run)

    def _note_plan(self, source_id, bundle, source, run):
        if not run or run['bundle'] != bundle:
            return None
        plan = run['selected_plan_id'] if run['selected_ready'] else run['plan_id'] if run['ready'] else None
        if plan is None:
            return None
        root = self._root(source_id) / 'reading' / 'plans' / plan
        chunks = []
        for chunk in _read_chunk_records(root / 'chunks.jsonl'):
            first, last = chunk['source_lines']
            chunks.append({'chunkId': chunk['chunk_id'],
                           'sourceOffsets': [source.starts[first - 1], source.starts[last] - 1]})
        return {'planId': plan, 'chunks': chunks}

    def document_reading(self, source_id, document, source, *, reading_version):
        """Project the plan and translation from the same preparation state."""
        with _LOCK:
            run = self.status(source_id, reading_version=reading_version)
            return (
                self._note_plan(source_id, document['bundleVersion'], source, run),
                self._shared_translation(source_id, document, source, reading_version, lambda: run),
            )

    def shared_translation(self, source_id, document, *, source=None, reading_version=None):
        with _LOCK:
            if reading_version is None:
                reading_version = self._reading_version(source_id)
            return self._shared_translation(source_id, document, source, reading_version,
                                            lambda: self.status(source_id, reading_version=reading_version))

    def _shared_translation(self, source_id, document, source, reading_version, preparation_status):
        translation = self._source_translation(source_id, document['bundleVersion'], reading_version, source=source)
        if self.source_language(source_id, reading_version=reading_version) == 'zh':
            return {**translation.result('not_applicable'), 'chunks': []}
        run = preparation_status()
        if not run or run['bundle'] != document['bundleVersion']:
            return {**translation.result('missing'), 'chunks': []}
        plan = run['selected_plan_id'] if run['selected_ready'] else run['plan_id'] if run['ready'] else None
        translation = self._source_translation(source_id, document['bundleVersion'], reading_version,
                                               source=source, plan_id=plan or run['plan_id'])
        asset = translation.load()
        if not plan:
            provisional = asset and not any(run.get(key) for key in (
                'translation_commit', 'document_repairs', 'recovery_missing', 'segment_recovery', 'translation_recovery_required'))
            return {**translation.result(run['status'], asset['segments'] if provisional else ()), 'chunks': []}
        result = self._public_translation(asset) if asset else translation.result(
            'ready', self._document_segments(source_id, plan, translation, keep_original=True))
        return {**result, 'planId': plan, 'chunks': self._translation_chunks(source_id, plan, document, translation, asset)}

    def _translation_chunks(self, source_id, plan, document, translation, asset):
        root = self._root(source_id) / 'reading' / 'plans' / plan
        lines = source_lines(document['markdown'])
        blocks = (document.get('pdf') or {}).get('blocks', [])
        metadata = _validate_parser_bundle(translation.bundle)
        chunks = []
        for chunk in _read_chunk_records(root / 'chunks.jsonl'):
            key = chunk['chunk_id']
            record = _effective_reading_record(root, chunk, metadata, translation if asset else None, asset)
            start, end = chunk['source_lines']
            chunks.append({'id': key, 'sourceLines': [start, end],
                           'blockIds': list(dict.fromkeys(b['blockId'] for b in blocks
                                                         if b['sourceLines'][0] <= end and start <= b['sourceLines'][1])),
                           'text': record['translation'] or '\n'.join(lines[start - 1:end])})
        return chunks

    @staticmethod
    def _public_translation(asset):
        return {key: asset[key] for key in ("status", "bundleVersion", "readingVersion", "segments")}

    def _document_segments(self, source_id, plan, translation, *, keep_original=False, use_records=True):
        root = self._root(source_id) / 'reading' / 'plans' / plan
        metadata = _validate_parser_bundle(translation.bundle)
        segments = []
        cursor = 0
        def add_unplanned(start, end):
            for segment in translation.segments(start, end, original=True):
                first, last = segment["sourceLines"]
                # A bibliography entry stays in the original. Its title and
                # any readable text omitted by historical plans may be translated.
                references = all(any(_reference_heading(heading) for heading in path)
                                 for path in translation.source.section_paths[first - 1:last])
                if not keep_original and (not references or first in translation.source.headings):
                    left, right = segment["sourceOffsets"]
                    segments.extend(translation.segments(left, right))
                else:
                    segments.append(segment)

        for chunk in _read_chunk_records(root / 'chunks.jsonl'):
            key = chunk['chunk_id']
            stored = _read_reading_record(root / 'records' / f'{key}.json', key)['translation'] if use_records else None
            start, end = translation.interval(chunk['source_lines'])
            add_unplanned(cursor, start)
            segments.extend(translation.segments(start, end, translated=stored,
                original=keep_original or not _needs_translation(metadata, chunk)))
            cursor = end
        add_unplanned(cursor, len(translation.source.markdown))
        return segments

    def begin_document_translation(self, source_id, run_id, attempt, bundle):
        with _LOCK:
            run = self._guard(source_id, run_id, attempt, bundle)
            run["step"] = "document"
            self._write(source_id, run)
            return run

    def document_batch_progress(self, identity, progress, *, checkpoint=None):
        with _LOCK:
            run = self._guard(*identity)
            if checkpoint is not None:
                path = self._document_batches(run)
                _write_document(path / f"{progress['index']}.json", checkpoint)
            run["document_batch"] = {**progress, "last_progress_at": datetime.now(timezone.utc).isoformat()}
            self._write(identity[0], run)

    def _document_batches(self, run):
        return self._root(run['source_id']) / 'reading' / 'translations' / f"{run['reading_version']}.batches"

    def commit_document_translation(self, source_id, run_id, attempt, bundle, segments):
        with _LOCK:
            run = self._guard(source_id, run_id, attempt, bundle)
            translation = self._source_translation(source_id, bundle, run['reading_version'], plan_id=run['plan_id'])
            asset = translation.load()
            if not asset:
                target = self._source_translation(source_id, bundle, run['reading_version'], plan_id=run['plan_id'], candidate=True)
                if run.get('segment_authority'):
                    segments = [{**segment, 'revised': True} if segment['granularity'] != 'source' else segment
                                for segment in segments]
                asset = target.save(segments, run_id=run_id)
            drafts = self._document_batches(run)
            if drafts.is_dir():
                shutil.rmtree(drafts)
            run.pop("document_batch", None)
            run['mapped_translation'] = True
            run['segment_authority'] = True
            self._write(source_id, run)
            return asset

    @staticmethod
    def _merge_document_repair(document, segments, chunk_id, lines, text, *, mark_revised=True):
        start, end = document.interval(lines)
        document.validate_segment({'id': chunk_id, 'sourceLines': lines, 'sourceOffsets': [start, end]}, text)
        before = [segment for segment in segments if segment['sourceOffsets'][1] <= start]
        after = [segment for segment in segments if segment['sourceOffsets'][0] >= end]
        replacement = document.segments(start, end, translated=text)[0]
        prior = next((segment for segment in segments if segment['id'] == replacement['id']), None)
        if mark_revised and (not prior or prior.get('revised') or prior['text'] != text):
            replacement['revised'] = True
        merged = [*before, replacement, *after]
        document.validate_segments(merged)
        return merged

    def open_ready(self, source_id: str, *, request_id: str) -> dict:
        """Activate the first ready Plan, or reopen the already selected Plan."""
        with _LOCK:
            if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
                raise WorkspaceError("reading_request_invalid", "Unique request ID required")
            state_path = self.workspace / "state.json"
            state = _read_document(state_path)
            previous = state.get("reading_requests", {}).get(request_id)
            if previous:
                if previous.get("input") != {"operation": "open", "source_id": source_id}:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return previous["result"]
            selected = state["sources"][source_id]
            ready = self.status(source_id)
            selected_plan = selected.get("current_plan_id")
            if selected_plan:
                if not self._plan_ready(source_id, selected_plan):
                    raise WorkspaceError("reading_not_ready", "Selected Plan is not ready for this Bundle")
                plan_id = selected_plan
            elif ready and ready["ready"]:
                plan_id = ready["plan_id"]
            else:
                raise WorkspaceError("reading_not_ready", "Reading Plan is not ready")
            changed = state.get("current_source_id") != source_id
            if selected_plan is None:
                chunks = _read_chunk_records(self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl")
                selected.update(current_plan_id=plan_id, current_chunk_id=chunks[0]["chunk_id"])
                changed = True
                selected.setdefault('reading_pass', 1)
            elif selected.get('reading_pass') is None:
                selected['reading_pass'] = 1
            selected["reading_started"] = has_started_reading(selected)
            state["current_source_id"] = source_id
            if changed:
                state["reading_revision"] = int(state.get("reading_revision", 0)) + 1
            result = {"operation": "open", "source_id": source_id, "plan_id": plan_id,
                      "chunk_id": selected["current_chunk_id"],
                      "reading_revision": int(state.get("reading_revision", 0))}
            state.setdefault("reading_requests", {})[request_id] = {
                "input": {"operation": "open", "source_id": source_id}, "result": result}
            _write_document(state_path, state)
            return result

    def enter_reset_reading(self, source_id: str, *, run_id: str, select_source: bool, reading_version=None) -> bool:
        """Activate the ready Plan exactly once for the confirmed reset."""
        with _LOCK:
            path = self.workspace / "state.json"
            state = _read_document(path)
            current_version = self._reading_version(source_id, state)
            if reading_version is None:
                reading_version = current_version
            reset_id = pending_reset(state, source_id, reading_version)
            if not reset_id:
                return False
            run = self.status(source_id, reading_version=reading_version)
            if not run or not run["ready"] or run["run_id"] != run_id or run.get("reset_request_id") != reset_id:
                return False
            plan_id = run["plan_id"]
            chunks = _read_chunk_records(self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl")
            bound = version_metadata(state, source_id, reading_version)
            selected = (state["sources"][source_id] if current_version == reading_version else
                        bound.setdefault("cursor", {"reading_version": reading_version, "reading_pass": 1}))
            selected.update(current_plan_id=plan_id, current_chunk_id=chunks[0]["chunk_id"], reading_started=True)
            bound.pop("pending_reset", None)
            if state.get("pending_reading_resets", {}).get(source_id) == reset_id:
                del state["pending_reading_resets"][source_id]
            if select_source and reading_version == current_version:
                state["current_source_id"] = source_id
                state["reading_revision"] = int(state.get("reading_revision", 0)) + 1
            _write_document(path, state)
            return True

    def restart_after_clear(self, source_id: str, request_id: str) -> str | None:
        """Invalidate the old Plan and leave a durable receipt for fresh preparation."""
        with _LOCK:
            path = self.workspace / "state.json"
            state = _read_document(path)
            reading = self._root(source_id) / "reading"
            resets = state.setdefault("source_resets", {})
            if request_id not in resets:
                selected = state["sources"][source_id]
                selected.update(current_plan_id=None, current_chunk_id=None, reading_started=False,
                                reading_pass=int(selected.get("reading_pass", 1)) + 1,
                                reading_version=self._reading_version(source_id, state) + 1)
                state.setdefault("reading_plan_numbers", {})[source_id] = _last_plan_number(reading / "plans", state, source_id)
                state.setdefault("pending_reading_resets", {})[source_id] = request_id
                self._clear_progress(state, source_id)
                state["reading_requests"] = {
                    key: value for key, value in state.get("reading_requests", {}).items()
                    if value.get("input", {}).get("source_id") != source_id}
                resets[request_id] = source_id
                _write_document(path, state)
            # A crash after the state update can replay the asset deletions.
            for file in ("preparation.json", "overview.json"):
                (reading / file).unlink(missing_ok=True)
            for directory in ("plans", "conflicts"):
                target = reading / directory
                if target.exists():
                    shutil.rmtree(target)
            return state.get("current_source_id")

    def rewind_after_clear(self, source_id: str, request_id: str, *, reading_version=None) -> None:
        """Reset the legacy cursor while retaining the currently selected Plan."""
        with _LOCK:
            path = self.workspace / "state.json"
            state = _read_document(path)
            if request_id in state.get("source_resets", {}):
                return
            selected = (state["sources"][source_id] if reading_version is None
                        else version_cursor(state, source_id, reading_version))
            plan_id = selected.get("current_plan_id")
            chunks = _read_chunk_records(self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl") if plan_id else []
            selected.update(current_chunk_id=chunks[0]["chunk_id"] if chunks else None,
                            reading_started=False, reading_pass=int(selected.get("reading_pass", 1)) + 1)
            # Old receipts may replay a stale result but can never mutate this new pass.
            self._clear_progress(state, source_id, reading_version=reading_version)
            state.setdefault("source_resets", {})[request_id] = source_id
            _write_document(path, state)

    @staticmethod
    def _clear_progress(state, source_id, *, reading_version=None):
        removed = {key for key, value in state.get("reading_progress", {}).items()
                   if value["source_id"] == source_id
                   and (reading_version is None or value.get("reading_version", 1) == reading_version)}
        state["progress_requests"] = {key: value for key, value in state.get("progress_requests", {}).items()
                                      if value.get("input", {}).get("progress_id") not in removed}
        state["reading_progress"] = {key: value for key, value in state.get("reading_progress", {}).items() if key not in removed}
        state["reading_revision"] = int(state.get("reading_revision", 0)) + 1

    def activate_candidate(self, source_id: str, *, plan_id: str, reading_revision: int,
                           request_id: str) -> dict:
        source_id = validate_source_id(source_id)
        plan_id = _identifier(plan_id, "plan_id")
        if type(reading_revision) is not int or reading_revision < 0:
            raise WorkspaceError("reading_receipt_invalid", "Expected reading revision is required")
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
            raise WorkspaceError("reading_request_invalid", "Unique request ID required")
        payload = {"operation": "activate", "source_id": source_id,
                   "plan_id": plan_id, "reading_revision": reading_revision}
        with _LOCK:
            path = self.workspace / "state.json"
            state = _read_document(path)
            old = state.get("reading_requests", {}).get(request_id)
            if old:
                if old["input"] != payload:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return old["result"]
            if int(state.get("reading_revision", 0)) != reading_revision:
                raise WorkspaceError("cursor_changed", "阅读位置已改变，请刷新后重试。")
            run = self.status(source_id)
            if not run or not run["ready"] or run["plan_id"] != plan_id or not run["candidate"]:
                raise WorkspaceError("reading_candidate_not_ready", "Candidate Plan is not ready")
            chunks = _read_chunk_records(self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl")
            state["sources"][source_id].update(current_plan_id=plan_id,
                current_chunk_id=chunks[0]["chunk_id"], reading_started=False, reading_pass=1)
            state["current_source_id"] = source_id
            state["reading_revision"] = reading_revision + 1
            result = {"operation": "activate", "source_id": source_id, "plan_id": plan_id,
                      "chunk_id": chunks[0]["chunk_id"], "reading_revision": state["reading_revision"]}
            state.setdefault("reading_requests", {})[request_id] = {"input": payload, "result": result}
            _write_document(path, state)
            return result

    def revise_candidate_glossary(self, source_id: str, *, plan_id: str,
                                  expected_glossary_revision: str, terms: list[dict],
                                  request_id: str) -> dict:
        """Explicitly revise only an unselected candidate and recheck it."""
        source_id = validate_source_id(source_id)
        plan_id = _identifier(plan_id, "plan_id")
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
            raise WorkspaceError("reading_request_invalid", "Unique request ID required")
        if not isinstance(terms, list) or any(not isinstance(t, dict) or set(t) != {"source", "translation"}
                or any(not isinstance(t[k], str) or not t[k].strip() or any(c in t[k] for c in "\t\r\n")
                       for k in ("source", "translation")) for t in terms):
            raise WorkspaceError("reading_glossary_invalid", "Glossary terms are invalid")
        if len({t["source"].casefold() for t in terms}) != len(terms):
            raise WorkspaceError("reading_glossary_invalid", "Glossary terms are duplicated")
        payload = {"operation": "revise_glossary", "source_id": source_id, "plan_id": plan_id,
                   "expected_glossary_revision": expected_glossary_revision, "terms": terms}
        with _LOCK:
            run = self._read(source_id)
            if not run or run.get("plan_id") != plan_id or not run.get("rebuild"):
                raise WorkspaceError("reading_candidate_missing", "No rebuild candidate exists")
            prior = run.get("requests", {}).get(request_id)
            if prior:
                if self._request_input(prior) != payload:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return run
            selected = _read_document(self.workspace / "state.json")["sources"][source_id]
            if selected.get("current_plan_id") == plan_id:
                raise WorkspaceError("reading_candidate_selected", "Selected Plan cannot be edited")
            if run["writer_id"] != self.writer_id or run["status"] == "running":
                raise WorkspaceError("reading_busy", "Candidate must be idle before glossary revision")
            if run["bundle"] != self._bundle_version(source_id) or run.get("glossary_revision") != expected_glossary_revision:
                raise WorkspaceError("reading_glossary_changed", "Candidate glossary version changed")
            root = self._root(source_id) / "reading" / "plans" / plan_id
            old_terms = _read_glossary(root / "glossary.tsv")
            old_map = {t["source"].casefold(): t["translation"] for t in old_terms}
            new_map = {t["source"].casefold(): t["translation"] for t in terms}
            changed = {term for term in old_map.keys() | new_map.keys() if old_map.get(term) != new_map.get(term)}
            lines = source_lines((self._bundle(source_id)[0] / "content.md").read_text(encoding="utf-8"))
            affected = []
            for chunk in _read_chunk_records(root / "chunks.jsonl"):
                start, end = chunk["source_lines"]
                source_text = "\n".join(lines[start - 1:end]).casefold()
                if any(term in source_text for term in changed):
                    affected.append(chunk["chunk_id"])
            (root / "glossary.tsv").write_text("".join(f'{t["source"]}\t{t["translation"]}\n' for t in terms), encoding="utf-8")
            document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=plan_id)
            asset = document.load()
            if asset:
                run['glossary_segments'] = [segment['id'] for segment in asset['segments']
                    if segment['granularity'] != 'source' and any(term in document.source.markdown[
                        slice(*segment['sourceOffsets'])].casefold() for term in changed)]
                run['glossary_revised'] = True
            else:
                for chunk_id in affected:
                    path = root / 'records' / f'{chunk_id}.json'
                    record = _read_reading_record(path, chunk_id)
                    record['translation'] = None
                    record.pop('translation_meta', None)
                    _write_document(path, record)
            run["glossary_revision"] = _digest(_read_glossary(root / "glossary.tsv"))
            run["check"] = None
            run["status"] = "running"
            run["step"] = "translate" if affected else "check"
            run["attempt"] = uuid.uuid4().hex
            run["request_id"] = request_id
            run["error"] = None
            run.setdefault("ready_plans", {}).pop(plan_id, None)
            run.setdefault("requests", {})[request_id] = {"input": payload, "result": {
                "operation": "revise_glossary", "source_id": source_id, "plan_id": plan_id,
                "affected": affected, "status": "started", "run_id": run["run_id"]}}
            self._write(source_id, run)
            return run

    def commit_glossary_translation(self, identity, revision, candidates):
        with _LOCK:
            run = self._guard(*identity)
            source_id = run['source_id']
            document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
            asset = document.load()
            if not asset or self._document_revision(document, asset) != revision:
                raise WorkspaceError('reading_repair_changed', '术语重译期间有效译段版本发生变化。')
            if asset.get('glossaryRevision') != run['glossary_revision']:
                segments = [dict(segment) for segment in asset['segments']]
                selected = set(run['glossary_segments'])
                document.add_candidates([segment for segment in segments if segment['id'] in selected], candidates, revising=True)
                target = self._source_translation(source_id, run['bundle'], run['reading_version'],
                                                  plan_id=run['plan_id'], candidate=True)
                asset = target.save(segments, run_id=run['run_id'], glossary_revision=run['glossary_revision'])
            run.pop('glossary_segments')
            run.pop('document_batch', None)
            self._write(source_id, run)
            return run, asset

    def _plan_ready(self, source_id: str, plan_id: str, *, reading_version=None, plan_status=None) -> bool:
        run = self._read(source_id, reading_version) or {}
        certificate = run.get("ready_plans", {}).get(plan_id)
        if certificate is None and run.get("status") == "ready" and run.get("plan_id") == plan_id:
            certificate = run
        if not certificate or certificate.get("bundle") != self._bundle_version(source_id, reading_version):
            return False
        try:
            root = self._root(source_id) / "reading" / "plans" / plan_id
            return ((run.get('plan_id') != plan_id or not any(run.get(key) for key in ('translation_commit',
                     'document_repairs', 'recovery_candidates', 'recovery_missing', 'segment_recovery', 'glossary_segments')))
                    and certificate.get("plan_revision") == _digest(_read_chunk_records(root / "chunks.jsonl"))
                    and certificate.get("glossary_revision") == _digest(_read_glossary(root / "glossary.tsv"))
                    and not (plan_status or self._plan_status)(source_id, plan_id, bundle=certificate["bundle"])["pending"]
                    and certificate.get("content_revision") == self._content_revision(source_id, certificate)
                    and self._checked_document(source_id, certificate, reading_version, certificate))
        except WorkspaceError:
            return False

    def start_body(self, *, source_id: str, plan_id: str, chunk_id: str,
                   reading_revision: int, request_id: str) -> dict:
        return self._navigation('start', source_id=source_id, plan_id=plan_id,
            chunk_id=chunk_id, reading_revision=reading_revision, request_id=request_id)

    def _navigation(self, operation: str, *, source_id: str, plan_id: str, chunk_id: str | None,
                    reading_revision: int, request_id: str) -> dict:
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
            raise WorkspaceError("reading_request_invalid", "Unique request ID required")
        if type(reading_revision) is not int or reading_revision < 0:
            raise WorkspaceError("reading_receipt_invalid", "Reading revision is required")
        source_id = validate_source_id(source_id)
        plan_id = _identifier(plan_id, "plan_id")
        chunk_id = _identifier(chunk_id, "chunk_id") if chunk_id is not None else None
        payload = {"operation": operation, "source_id": source_id, "plan_id": plan_id,
                   "chunk_id": chunk_id, "reading_revision": reading_revision}
        with _LOCK:
            state_path = self.workspace / "state.json"
            state = _read_document(state_path)
            previous = state.get("reading_requests", {}).get(request_id)
            if previous:
                if previous.get("input") != payload:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return previous["result"]
            selected = state["sources"].get(source_id)
            if (state.get("current_source_id") != source_id or not selected
                or selected.get("current_plan_id") != plan_id
                or int(state.get("reading_revision", 0)) != reading_revision):
                raise WorkspaceError("cursor_changed", "阅读位置已改变，请刷新后重试。")
            if not self._plan_ready(source_id, plan_id):
                raise WorkspaceError("reading_not_ready", "Reading Plan is not ready")
            if operation == 'start':
                if has_started_reading(selected) or selected.get('current_chunk_id') != chunk_id or chunk_id is None:
                    raise WorkspaceError('cursor_changed', '阅读位置已改变，请刷新后重试。')
                selected['reading_started'] = True
                state['reading_revision'] = reading_revision + 1
                result = {'operation': 'start', 'source_id': source_id, 'plan_id': plan_id,
                          'chunk_id': chunk_id, 'reading_revision': reading_revision + 1}
                state.setdefault('reading_requests', {})[request_id] = {'input': payload, 'result': result}
                _write_document(state_path, state)
                return result
            if not has_started_reading(selected):
                raise WorkspaceError('reading_not_started', '请先进入正文。')
            chunks = _read_chunk_records(self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl")
            ids = [chunk["chunk_id"] for chunk in chunks]
            frontier = selected.get("current_chunk_id")
            if operation == "continue" and chunk_id in ids and (frontier is None or ids.index(chunk_id) < ids.index(frontier)):
                if chunk_id == ids[-1]:
                    raise WorkspaceError("reading_completed", "本篇已读完")
                result = {"operation": "browse", "source_id": source_id, "plan_id": plan_id,
                          "chunk_id": ids[ids.index(chunk_id) + 1], "reading_revision": reading_revision}
                state.setdefault("reading_requests", {})[request_id] = {"input": payload, "result": result}
                _write_document(state_path, state)
                return result
            if frontier != chunk_id:
                raise WorkspaceError("cursor_changed", "阅读位置已改变，请刷新后重试。")
            if operation == "continue":
                if chunk_id not in ids or chunk_id == ids[-1]:
                    raise WorkspaceError("reading_last_requires_finish", "Use Finish on the final Chunk")
                next_chunk = ids[ids.index(chunk_id) + 1]
            elif operation == "finish":
                if chunk_id != ids[-1]:
                    raise WorkspaceError("reading_finish_early", "Only the final Chunk may finish the Source")
                next_chunk = None
            elif operation == "reread":
                next_chunk = ids[0]
            else:
                raise WorkspaceError("reading_operation_invalid", "Unknown Reading operation")
            selected["current_chunk_id"] = next_chunk
            reading_pass = int(selected.get('reading_pass', 1))
            if operation == 'reread':
                selected['reading_pass'] = reading_pass + 1
                selected['reading_started'] = False
            else:
                enqueue(state, request_id=request_id, operation=operation,
                        source_id=source_id, bundle=self._bundle_version(source_id),
                        plan_id=plan_id, chunk_id=chunk_id, reading_pass=reading_pass)
            state["reading_revision"] = reading_revision + 1
            result = {"operation": operation, "source_id": source_id, "plan_id": plan_id,
                      "previous_chunk_id": chunk_id, "chunk_id": next_chunk,
                      "reading_revision": state["reading_revision"],
                      "reading_pass": reading_pass + 1 if operation == 'reread' else reading_pass}
            if operation != 'reread':
                result['progress_id'] = request_id
            state.setdefault("reading_requests", {})[request_id] = {"input": payload, "result": result}
            _write_document(state_path, state)
            return result

    def continue_reading(self, **kwargs) -> dict:
        return self._navigation("continue", **kwargs)

    def finish_reading(self, **kwargs) -> dict:
        return self._navigation("finish", **kwargs)

    def reread(self, **kwargs) -> dict:
        return self._navigation("reread", **kwargs)

    def review(self, *, source_id: str, plan_id: str, chunk_id: str) -> dict:
        """Return an already read Chunk without storing a second Cursor."""
        with _LOCK:
            state = _read_document(self.workspace / "state.json")
            selected = state["sources"].get(source_id)
            if state.get("current_source_id") != source_id or not selected or selected.get("current_plan_id") != plan_id:
                raise WorkspaceError("cursor_changed", "阅读位置已改变，请刷新后重试。")
            chunks = _read_chunk_records(self._root(source_id) / "reading" / "plans" / plan_id / "chunks.jsonl")
            ids = [chunk["chunk_id"] for chunk in chunks]
            current = selected.get("current_chunk_id")
            if not has_started_reading(selected) or chunk_id not in ids or (current is not None and ids.index(chunk_id) > ids.index(current)):
                raise WorkspaceError("reading_review_unread", "Only already read Chunks may be reviewed")
            return self.core.preparation_chunk(source_id=source_id, plan_id=plan_id, chunk_id=chunk_id,
                                               bundle_version=self._bundle_version(source_id))

    def _plan_status(self, source_id: str, plan_id: str, *, bundle=None) -> dict:
        source_root = self._root(source_id)
        root = source_root / "reading" / "plans" / _identifier(plan_id, "plan_id")
        parser = _source_bundle_at_version(source_root, bundle)
        metadata = _validate_parser_bundle(parser)
        state = _read_document(self.workspace / 'state.json')
        document, asset = self.core._plan_translation(state, source_root, source_id, plan_id, parser, bundle)
        chunks = _read_chunk_records(root / "chunks.jsonl")
        pending = []
        for chunk in chunks:
            record = _effective_reading_record(root, chunk, metadata, document, asset)
            if _needs_translation(metadata, chunk) and not record["translation"]:
                pending.append(chunk["chunk_id"])
        return {"total": len(chunks), "completed": len(chunks) - len(pending), "pending": pending}

    def _content_revision(self, source_id: str, run: dict, *, exclude_chunk=None, segment_authority=None) -> str:
        root = self._root(source_id) / "reading" / "plans" / run["plan_id"]
        chunks = _read_chunk_records(root / "chunks.jsonl")
        if segment_authority is None:
            segment_authority = run.get('segment_authority')
        records = 'segments' if segment_authority else [
            self._record_revision(root, chunk['chunk_id']) for chunk in chunks if chunk['chunk_id'] != exclude_chunk]
        content = [run["bundle"], run["plan_id"], run["context_revision"],
                   run["glossary_revision"], chunks, records]
        if (root / 'structure.json').is_file():
            content.append(validate_structure(_read_document(root / 'structure.json'), chunks))
        return _digest(content)

    @staticmethod
    def _record_revision(root: Path, chunk_id: str) -> dict:
        record = _read_reading_record(root / "records" / f"{chunk_id}.json", chunk_id)
        return {"translation": record["translation"], "translation_meta": record.get("translation_meta")}

    def _document_revision(self, document, asset):
        if asset:
            return _digest(asset['segments'])
        return 'invalid' if document.path.is_file() else None

    def _check_basis(self, source_id, run, *, segment_authority=None):
        document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
        return (self._content_revision(source_id, run, segment_authority=segment_authority),
                self._document_revision(document, document.load()))

    def _checked_document(self, source_id, run, reading_version, certificate):
        document = self._source_translation(source_id, run['bundle'], reading_version or self._reading_version(source_id),
                                            plan_id=run['plan_id'])
        asset = document.load()
        revision = self._document_revision(document, asset)
        if revision == 'invalid' or (certificate.get('segment_authority') and not asset):
            return False
        if 'document_revision' in certificate:
            return certificate['document_revision'] == revision
        if asset is None:
            return True
        # Older certificates only bind the Chunk records. Reuse them when
        # those same records corroborate the wording of the saved mapping.
        try:
            document.validate_segments(asset['segments'])
        except WorkspaceError:
            return False
        return self._records_match_document(source_id, run['plan_id'], document, asset)

    def _records_match_document(self, source_id, plan_id, document, asset):
        root = self._root(source_id) / 'reading' / 'plans' / plan_id
        for chunk in _read_chunk_records(root / 'chunks.jsonl'):
            record = self._record_revision(root, chunk['chunk_id'])
            if record['translation'] is not None and record['translation'] != document.render(
                    asset['segments'], *document.interval(chunk['source_lines'])):
                return False
        return True

    def _plan_revisions_match(self, source_id, run):
        root = self._root(source_id) / 'reading' / 'plans' / run['plan_id']
        return (run.get('plan_revision') == _digest(_read_chunk_records(root / 'chunks.jsonl'))
                and run.get('glossary_revision') == _digest(_read_glossary(root / 'glossary.tsv'))
                and (not run.get('structure_revision') or ((root / 'structure.json').is_file()
                    and run['structure_revision'] == _digest(_read_document(root / 'structure.json')))))

    def _check_valid(self, source_id: str, run: dict, *, plan_status=None) -> bool:
        if not self._plan_revisions_match(source_id, run):
            return False
        return bool(not any(run.get(key) for key in ('translation_commit', 'document_repairs',
                                                     'recovery_candidates', 'recovery_missing', 'segment_recovery'))
                    and run["check"] and run["check"].get("passed") is True
                    and not run['check'].get('blocking')
                    and run['check'].get('bundle', run['bundle']) == run['bundle']
                    and run['check'].get('reading_version', run.get('reading_version')) == run.get('reading_version')
                    and not (plan_status or self._plan_status)(source_id, run["plan_id"], bundle=run["bundle"])["pending"]
                    and run["check"].get("content_revision") == self._content_revision(
                        source_id, run, segment_authority=bool(run['check'].get('segment_authority')))
                    and self._checked_document(source_id, run, run.get('reading_version'), run['check']))

    def resume(self, source_id: str, *, request_id: str, reading_version=None) -> dict:
        with _LOCK:
            reading_version = self._reading_version(source_id) if reading_version is None else reading_version
            run = self._read(source_id, reading_version)
            if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
                raise WorkspaceError("reading_request_invalid", "Unique request ID required")
            request_payload = {"operation": "resume", "source_id": source_id}
            if run and request_id in run.get("requests", {}):
                if self._request_input(run["requests"][request_id]) != request_payload:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return run
            if run is None or (run['status'] not in ('failed', 'cancelled', 'interrupted')
                    and not (run['status'] == 'ready' and self._plan_revisions_match(source_id, run)
                             and not self._check_valid(source_id, run))):
                raise WorkspaceError("reading_resume_invalid", "No interrupted preparation")
            from .workspace_lifecycle import writer_authorized
            if not writer_authorized(self.workspace, self.writer_id, run["writer_id"]):
                raise WorkspaceError("reading_writer_changed", "Another writer owns preparation")
            if run["bundle"] != self._bundle_version(source_id, reading_version):
                raise WorkspaceError("reading_bundle_changed", "Parser Bundle changed")
            if run["request_id"] == request_id:
                raise WorkspaceError("reading_request_reused", "Resume requires a new request ID")
            run.setdefault("attempt_history", []).append({
                "attempt": run["attempt"], "status": run["status"],
                "repair_rounds": run["repair_rounds"], "error": run.get("error")})
            run.pop('error_id', None)
            run.update(request_id=request_id, attempt=uuid.uuid4().hex, writer_id=self.writer_id,
                       reading_version=reading_version,
                       status="running", error=None, timed_out=False, repair_rounds=0, transport_retries=0)
            run.setdefault("requests", {})[request_id] = {"input": request_payload,
                "result": {"operation": "resume", "source_id": source_id,
                           "run_id": run["run_id"], "attempt": run["attempt"], "status": "started"}}
            self._write(source_id, run)
            return run

    def interrupt_running(self) -> None:
        with _LOCK:
            for path in (self.workspace / "sources").glob("*/reading/**/preparation.json"):
                run = _read_document(path)
                from .workspace_lifecycle import writer_authorized
                if run.get("status") == "running" and writer_authorized(self.workspace, self.writer_id, run.get("writer_id")):
                    run.update(status="interrupted", error="Host restarted; resume explicitly")
                    _write_document(path, run)

    def cancel(self, source_id: str, *, request_id: str) -> dict:
        with _LOCK:
            if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
                raise WorkspaceError("reading_request_invalid", "Unique request ID required")
            run = self._read(source_id)
            if run is None:
                raise WorkspaceError("reading_run_missing", "No preparation task")
            if run["writer_id"] != self.writer_id:
                raise WorkspaceError("reading_writer_changed", "Another writer owns preparation")
            input_value = {"operation": "cancel", "source_id": source_id}
            old_request = run.get("requests", {}).get(request_id)
            if old_request:
                if self._request_input(old_request) != input_value:
                    raise WorkspaceError("reading_request_reused", "Request ID has different reading input")
                return run
            if run["status"] == "running":
                run.update(status="cancelled", error="Cancelled by reader")
            run.setdefault("requests", {})[request_id] = {"input": input_value,
                "result": {"operation": "cancel", "source_id": source_id, "run_id": run["run_id"],
                           "status": run["status"]}}
            self._write(source_id, run)
            return run

    def fail(self, source_id: str, run_id: str, attempt: str, bundle: str, message: str, *,
             timed_out: bool = False, translation_issue=None, error_id=None) -> None:
        with _LOCK:
            try:
                run = self._guard(source_id, run_id, attempt, bundle)
            except WorkspaceError as exc:
                if exc.error_id not in ("reading_bundle_changed", "reading_plan_changed", "reading_glossary_changed"):
                    return
                run = self._find_run(_read_document(self.workspace / "state.json"), source_id, run_id)
                if not run or run["run_id"] != run_id or run["attempt"] != attempt or run["status"] != "running" or run["writer_id"] != self.writer_id:
                    return
                run.update(status="commit_conflict", error=f"{exc.error_id}: {str(exc)}")
                self._write(source_id, run)
                return
            run.update(status="failed", error=message[:500], timed_out=timed_out, error_id=error_id)
            if translation_issue is not None:
                run['translation_issue'] = translation_issue
            self._write(source_id, run)

    @staticmethod
    def valid_context(context):
        return (isinstance(context, dict) and bool(context.get("structure"))
                and all(isinstance(context.get(key), list) for key in ("terms", "symbols", "references")))

    def save_context_progress(self, source_id, run_id, attempt, bundle, context, coverage, total):
        with _LOCK:
            run = self._guard(source_id, run_id, attempt, bundle)
            if run["context"] is not None or not self.valid_context(context):
                raise WorkspaceError("reading_context_invalid", "全文分析结果不完整，请重试。")
            run["context_checkpoint"] = {"coverage": coverage, "context": context,
                                         "revision": _digest([coverage, context])}
            run["context_batch"] = {"completed": len(coverage), "total": total}
            self._write(source_id, run)

    def commit_context(self, source_id: str, run_id: str, attempt: str, bundle: str,
                       context: dict, coverage: list[list[int]]) -> dict:
        with _LOCK:
            run = self._guard_candidate(source_id, run_id, attempt, bundle, "context", {"context": context, "coverage": coverage})
            path = _source_bundle_at_version(self._root(source_id), bundle)
            total = len(source_lines((path / "content.md").read_text(encoding="utf-8")))
            if not self.valid_context(context):
                raise WorkspaceError("reading_context_invalid", "Whole-source context is incomplete")
            if not coverage or coverage[0][0] != 1 or coverage[-1][1] != total \
                    or any(a[1] + 1 != b[0] for a, b in zip(coverage, coverage[1:])):
                raise WorkspaceError("reading_context_coverage", "Whole-source context did not cover the Bundle")
            run.pop("context_checkpoint", None)
            run.pop("context_batch", None)
            run.update(context={**context, "coverage": coverage}, context_revision=_digest([context, coverage]),
                       step="plan")
            self._write(source_id, run)
            return run

    def commit_plan(self, source_id: str, run_id: str, attempt: str, bundle: str, draft: dict) -> dict:
        with _LOCK:
            run = self._guard_candidate(source_id, run_id, attempt, bundle, "plan", draft)
            if run["context"] is None or run["plan_id"] is not None:
                raise WorkspaceError("reading_plan_conflict", "A Plan already exists or context is absent")
            source_root = self._root(source_id)
            excluded = draft.get("excluded_ranges", []) if isinstance(draft, dict) else None
            if not isinstance(excluded, list) or any(not isinstance(item, list) or len(item) != 2
                or any(type(number) is not int for number in item) for item in excluded):
                raise WorkspaceError("reading_plan_invalid", "Excluded reference ranges are invalid")
            path = _source_bundle_at_version(source_root, bundle)
            records, glossary = _reading_plan_records(path, draft, excluded_ranges=excluded)
            lines = source_lines((path / "content.md").read_text(encoding="utf-8"))
            heading_paths = _source_heading_paths(lines)
            claimed = set()
            for start, end in excluded:
                if start < 1 or end < start or end > len(lines):
                    raise WorkspaceError("reading_plan_invalid", "Excluded reference range is outside source")
                if any(not any(_reference_heading(heading)
                               for heading in heading_paths[number - 1]) for number in range(start, end + 1)):
                    raise WorkspaceError("reading_plan_invalid", "Only reference lists may be excluded")
                if any(re.search(r"!\[[^\]]*\]\(", lines[number - 1]) for number in range(start, end + 1)):
                    raise WorkspaceError("reading_plan_invalid", "Reference exclusions cannot hide figures or appendices")
                claimed.update(range(start, end + 1))
            reference_entries = {number for number, line in enumerate(lines, 1)
                if re.match(r"^\s*(?:\[\d+\]|\d+[.)]|[-+*])\s+\S", line)
                and any(_reference_heading(heading)
                        for heading in heading_paths[number - 1])}
            if not reference_entries.issubset(claimed):
                raise WorkspaceError("reading_plan_invalid", "Exclude bibliography entries from reading chunks; keep following appendices")
            for item in records:
                start, end = item["source_lines"]
                if claimed.intersection(range(start, end + 1)):
                    raise WorkspaceError("reading_plan_invalid", "Reading Chunks overlap exclusions")
                claimed.update(range(start, end + 1))
            if claimed != set(range(1, len(lines) + 1)):
                raise WorkspaceError("reading_plan_invalid", "Reading Plan omits source lines")
            structure = validate_structure(draft.get('structure'), records)
            plans = source_root / "reading" / "plans"
            state = _read_document(self.workspace / "state.json")
            plan_id = f"plan-{_last_plan_number(plans, state, source_id) + 1:03d}"
            root = plans / plan_id
            archive = source_root / "reading" / "bundles" / bundle
            if not archive.is_dir():
                shutil.copytree(path, archive)
            root.mkdir(parents=True)
            try:
                (root / "chunks.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in records),
                                                   encoding="utf-8")
                (root / "glossary.tsv").write_text("".join(f"{a}\t{b}\n" for a, b in glossary), encoding="utf-8")
                _write_document(root / 'structure.json', structure)
                for c in records:
                    _write_document(root / "records" / f"{c['chunk_id']}.json",
                                    {"chunk_id": c["chunk_id"], "translation": None, "notes": []})
                provenance = {"source_id": source_id, "bundle": bundle, "method": METHOD_VERSION,
                              "reading_version": run['reading_version'],
                              "context_revision": run["context_revision"], "runtime": run["runtime"],
                              "excluded_ranges": excluded}
                if 'guide' in draft:
                    from .article_overview import validate_guide
                    try:
                        provenance['plannedGuide'] = validate_guide(draft['guide'])
                        provenance['guideStructureRevision'] = _digest(structure)
                    except WorkspaceError:
                        pass  # A rejected guide can be generated separately from the accepted plan.
                _write_document(root / "provenance.json", provenance)
                run.update(plan_id=plan_id, plan_revision=_digest(_read_chunk_records(root / "chunks.jsonl")),
                           structure_revision=_digest(structure),
                           glossary_revision=_digest(_read_glossary(root / "glossary.tsv")), step="translate")
                self._write(source_id, run)
            except Exception:
                shutil.rmtree(root, ignore_errors=True)
                raise
            return run

    def _validated_chunk_translation(self, run, chunk, translation):
        if not isinstance(translation, str) or not translation.strip():
            raise TranslationIssue('empty_text', '译文不能为空。',
                                   {'id': chunk['chunk_id'], 'sourceLines': chunk['source_lines']})
        document = self._source_translation(run['source_id'], run['bundle'], run['reading_version'])
        start, end = document.interval(chunk['source_lines'])
        document.validate_segment({'id': chunk['chunk_id'], 'sourceLines': chunk['source_lines'],
                                   'sourceOffsets': [start, end]}, trim_translation(translation))

    def _repair_chunk(self, run, chunk_id, *, legacy=False):
        chunks = self._prepared_chunks(run, legacy=legacy, chunk_id=chunk_id)
        if not chunks:
            raise WorkspaceError('reading_chunk_missing', 'Chunk does not exist in this Plan')
        return chunks[0]

    @staticmethod
    def _repair_target(chunk, issue):
        first, last = issue['source_lines']
        quote = issue['source_quote'].strip()
        targets = [segment for segment in chunk.get('translation_segments', ())
                   if segment['granularity'] != 'source' and first <= segment['sourceLines'][1]
                   and segment['sourceLines'][0] <= last
                   and (not issue.get('segment_id') or segment['id'] == issue['segment_id'])
                   and quote and issue['source_quote'] in segment['source_text']
                   and issue['translation_quote'] in segment['text']]
        return targets[0] if len(targets) == 1 else None

    def _repair_baseline(self, run, chunk_id):
        root = self._root(run['source_id']) / 'reading' / 'plans' / run['plan_id']
        return _digest(self._record_revision(root, chunk_id))

    def reserve_repair(self, identity, chunk_id):
        with _LOCK:
            run = self._guard(*identity)
            if (chunk_id not in run['check']['blocking']
                    or not self._quality_matches(run)):
                raise WorkspaceError('reading_repair_invalid', '修订需要与有效译文匹配的阻断意见。')
            chunk = self._repair_chunk(run, chunk_id)
            if run.get('segment_authority') and chunk_id not in run.get('recovery_missing', {}):
                targets = {}
                for issue in run['check']['blocking'][chunk_id]:
                    target = self._repair_target(chunk, issue)
                    if target is not None:
                        targets.setdefault(target['id'], (target, []))[1].append(issue)
                dispatch = None
                for target, issues in targets.values():
                    scope = f"{run['bundle']}:{run['reading_version']}:{target['id']}"
                    dispatch = reserve_repair(run, {**chunk, 'segment_id': target['id']}, _digest(target), scope=scope, issues=issues)
                    if dispatch:
                        dispatch.update(segment_id=target['id'], ledger_scope=scope,
                                        document_revision=run['check']['document_revision'])
                        dispatch['feedback']['segment'] = target
                        break
            else:
                dispatch = reserve_repair(run, chunk, self._repair_baseline(run, chunk_id))
            if dispatch:
                run['repair_rounds'] = max(run.get('repair_rounds', 0), dispatch['progress']['attempts'])
            self._write(run['source_id'], run)
            return dispatch

    def reserve_issue_localization(self, identity, chunk_id):
        with _LOCK:
            run = self._guard(*identity)
            if not run.get('segment_authority') or chunk_id in run.get('recovery_missing', {}):
                return None
            chunk = self._repair_chunk(run, chunk_id)
            issues = [issue for issue in run['check']['blocking'][chunk_id] if self._repair_target(chunk, issue) is None]
            spent = run.setdefault('issue_localizations', {})
            pending = {_digest([chunk_id, issue['category'], issue['source_lines'], issue['source_quote']]): issue
                       for issue in issues}
            pending = {key: issue for key, issue in pending.items() if key not in spent}
            if not pending:
                return None
            spent.update(dict.fromkeys(pending, True))
            self._write(run['source_id'], run)
            return {**chunk, 'localize_issues': list(pending.values())}, self._check_basis(run['source_id'], run)

    def commit_issue_localization(self, identity, chunk, basis, report):
        with _LOCK:
            run = self._guard(*identity)
            if basis != self._check_basis(run['source_id'], run):
                raise WorkspaceError('reading_repair_changed', '定位质检意见期间有效译文发生变化。')
            chunk_id = chunk['chunk_id']
            report = normalize_quality_report(report, [chunk])
            localized = [issue for issue in report['blocking'].get(chunk_id, ())
                         if issue.get('segment_id') and self._repair_target(chunk, issue) is not None]
            issues = run['check']['blocking'][chunk_id]
            for original in chunk['localize_issues']:
                matches = [issue for issue in localized if issue['category'] == original['category']
                           and issue['message'] == original['message']
                           and issue['source_quote'] in original['source_quote']
                           and issue['translation_quote'] in original['translation_quote']
                           and original['source_lines'][0] <= issue['source_lines'][0]
                           and issue['source_lines'][1] <= original['source_lines'][1]]
                if matches:
                    index = issues.index(original)
                    issues[index:index + 1] = matches
            run['check'] = quality_report(run['check'], run['check']['coverage'])
            self._write(run['source_id'], run)
            return run

    def validate_repair(self, identity, chunk_id, candidate, dispatch):
        with _LOCK:
            run = self._guard(*identity)
            chunk = self._repair_chunk(run, chunk_id)
            if dispatch.get('segment_id'):
                document, revised, _, _ = self._validate_segment_repair(run, chunk, candidate, dispatch)
                proposed = self._prepared_chunks(run, document=document, asset={'segments': revised})
                return [item for item in proposed if any(segment['id'] == dispatch['segment_id']
                            for segment in item.get('translation_segments', ()))]
            active_repair(run, chunk, self._repair_baseline(run, chunk_id), dispatch)
            self._validated_chunk_translation(run, chunk, candidate)
            return {**chunk, 'translation': trim_translation(candidate)}

    def reject_repair(self, identity, chunk_id, candidate, dispatch, *, issue=None, review=None, error=None):
        with _LOCK:
            run = self._guard(*identity)
            chunk = self._repair_chunk(run, chunk_id)
            if dispatch.get('segment_id'):
                _, _, ledger, entry = self._validate_segment_repair(run, chunk, None, dispatch, validate=False)
            else:
                ledger, entry = active_repair(run, chunk, self._repair_baseline(run, chunk_id), dispatch)
            rejection = {'text': candidate if isinstance(candidate, str) else None}
            if issue is not None:
                disposition = 'structure_rejected'
                rejection.update(validation_issue=issue.issue, differences=issue.issue.get('differences', []),
                                 message=str(issue))
            elif review is not None:
                disposition = 'semantic_rejected'
                next_issue = next(iter(review['blocking'].values()))[0]
                rejection.update(review=review, next_issue=next_issue, message=next_issue['message'])
            elif getattr(error, 'error_id', None) == 'reading_check_invalid':
                disposition = 'review_invalid'
                rejection.update(review_error=str(error), message=str(error))
            else:
                finish_repair(run, ledger, entry, 'dispatch_failed')
                run['translation_repair']['message'] = str(error)
                self._write(run['source_id'], run)
                return
            finish_repair(run, ledger, entry, disposition, rejection=rejection)
            self._write(run['source_id'], run)

    def _validate_segment_repair(self, run, chunk, text, dispatch, *, validate=True):
        document = self._source_translation(run['source_id'], run['bundle'], run['reading_version'], plan_id=run['plan_id'])
        asset = document.load()
        if not asset or _digest(asset['segments']) != dispatch['document_revision'] or not self._quality_matches(run):
            raise WorkspaceError('reading_repair_changed', '修订期间有效译段版本发生变化。')
        target = next((segment for segment in chunk['translation_segments'] if segment['id'] == dispatch['segment_id']), None)
        ledger, entry = active_repair(run, chunk, _digest(target), dispatch, scope=dispatch['ledger_scope'])
        revised = document.revised_segments(asset, dispatch['segment_id'], text) if validate else None
        return document, revised, ledger, entry

    def commit_segment_repair(self, identity, chunk_id, candidate, dispatch, report):
        with _LOCK:
            run = self._guard_candidate(*identity, 'segment_translation', {'id': dispatch['segment_id'], 'text': candidate})
            chunk = self._repair_chunk(run, chunk_id)
            document, revised, _, entry = self._validate_segment_repair(run, chunk, candidate, dispatch)
            affected = [item for item in self._prepared_chunks(run, document=document, asset={'segments': revised})
                        if any(segment['id'] == dispatch['segment_id'] for segment in item.get('translation_segments', ()))]
            review, rejected = self._segment_review(run, report, affected, dispatch['segment_id'])
            if rejected['blocking']:
                raise WorkspaceError('reading_repair_invalid', '修订尚有阻断阅读的质检意见。')
            adjusted = next(segment for segment in revised if segment['id'] == dispatch['segment_id'])
            run['translation_commit'] = {
                'kind': 'segment', **{key: run[key] for key in ('source_id', 'bundle', 'reading_version', 'plan_id', 'attempt')},
                'chunk_id': chunk_id, 'segment_id': adjusted['id'], 'candidate': adjusted['text'],
                'document_baseline': dispatch['document_revision'], 'document_candidate': _digest(revised),
                'content_revision': self._content_revision(run['source_id'], run), 'review': review,
                'dispatch_id': entry['id'], 'ledger_scope': dispatch['ledger_scope'], 'mark_revised': True,
            }
            self._write(run['source_id'], run)
            self._complete_translation_commit(run)
            return run

    def _segment_review(self, run, report, affected, segment_id):
        review = normalize_quality_report(report, affected)
        current = {item['chunk_id']: item for item in self._prepared_chunks(run)}
        carried = {severity: {} for severity in SEVERITIES}
        rejected = {}
        issue_key = ('category', 'source_lines', 'source_quote', 'translation_quote')
        for item in affected:
            chunk_id = item['chunk_id']
            for severity in SEVERITIES:
                untouched = []
                for issue in run['check'][severity].get(chunk_id, ()):
                    target = self._repair_target(current[chunk_id], issue)
                    if severity == 'source_issues' or target is None or target['id'] != segment_id:
                        untouched.append(issue)
                for issue in review[severity].get(chunk_id, ()):
                    if any(all(issue[key] == previous[key] for key in issue_key) for previous in untouched):
                        continue
                    target = self._repair_target(item, issue)
                    if severity == 'blocking' and (target is None or target['id'] == segment_id):
                        rejected.setdefault(chunk_id, []).append(issue)
                    else:
                        untouched.append(issue)
                if untouched:
                    carried[severity][chunk_id] = untouched
        return (quality_report(carried, review['coverage']),
                quality_report({**review, 'blocking': rejected}, review['coverage']))

    def commit_translation(self, source_id: str, run_id: str, attempt: str, bundle: str,
                           chunk_id: str, translation: str, *, repair: bool = False, dispatch=None,
                           review=None) -> dict:
        with _LOCK:
            run = self._guard_candidate(source_id, run_id, attempt, bundle, "translation",
                                        {"chunk_id": chunk_id, "translation": translation, "repair": repair})
            if not run["plan_id"] or not run["context_revision"]:
                raise WorkspaceError("reading_preparation_order", "Plan and context are required")
            chunk = self._repair_chunk(run, chunk_id)
            if chunk["status"] == "source_ready":
                raise WorkspaceError("translation_not_applicable", "Chinese content does not need translation")
            if chunk["translation"] and not repair:
                return run
            self._validated_chunk_translation(run, chunk, translation)
            if repair:
                _, entry = active_repair(run, chunk, self._repair_baseline(run, chunk_id), dispatch)
                if (not run['check'] or chunk_id not in run['check']['blocking']
                        or not self._quality_matches(run)):
                    raise WorkspaceError('reading_repair_invalid', '修订意见不适用于当前有效译文。')
                review = normalize_quality_report(review, [{**chunk, 'translation': trim_translation(translation)}])
                if review['blocking']:
                    raise WorkspaceError('reading_repair_invalid', '修订尚有阻断阅读的质检意见。')
            record_path = self._root(source_id) / "reading" / "plans" / run["plan_id"] / "records" / f"{chunk_id}.json"
            record = _read_reading_record(record_path, chunk_id)
            record["translation"] = trim_translation(translation)
            record["translation_meta"] = self._translation_meta(run, chunk)
            if repair:
                self._start_translation_commit(run, chunk, record, review=review, dispatch_id=entry['id'])
            else:
                _write_document(record_path, record)
                run.update(step='translate', check=None)
                self._write(source_id, run)
            return run

    @staticmethod
    def _translation_meta(run, chunk):
        return {
            **{key: run[key] for key in ('source_id', 'bundle', 'plan_id', 'context_revision',
                                        'glossary_revision', 'method', 'runtime')},
            'chunk_id': chunk['chunk_id'], 'source_lines': chunk['source_lines'],
            'source_hash': _digest(chunk['source_text']), 'revision': uuid.uuid4().hex,
        }

    def _start_translation_commit(self, run, chunk, record, *, review=None, dispatch_id=None,
                                  update_document=True, recovered=False):
        chunk_id = chunk['chunk_id']
        source_id = run['source_id']
        root = self._root(source_id) / 'reading' / 'plans' / run['plan_id']
        document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
        asset = document.load()
        baseline = self._document_revision(document, asset)
        replacement = baseline
        if asset and update_document:
            segments = self._merge_document_repair(document, asset['segments'], chunk_id,
                                                   chunk['source_lines'], record['translation'])
            replacement = _digest(segments)
        candidate = {key: record[key] for key in ('translation', 'translation_meta')}
        run['translation_commit'] = {
            'source_id': source_id, 'bundle': run['bundle'], 'reading_version': run['reading_version'],
            'plan_id': run['plan_id'], 'chunk_id': chunk_id, 'source_lines': chunk['source_lines'],
            'attempt': run['attempt'], 'dispatch_id': dispatch_id, 'review': review, 'candidate': candidate,
            'recovered': recovered, 'mark_revised': True,
            'record_baseline': _digest(self._record_revision(root, chunk_id)), 'record_candidate': _digest(candidate),
            'document_baseline': baseline, 'document_candidate': replacement,
            'other_records': self._content_revision(source_id, run, exclude_chunk=chunk_id),
        }
        self._write(source_id, run)
        self._complete_translation_commit(run)

    def _complete_translation_commit(self, run):
        intent = run['translation_commit']
        if intent.get('kind') == 'segment':
            return self._complete_segment_commit(run, intent)
        source_id = run['source_id']
        chunk_id = intent['chunk_id']
        chunk = self._repair_chunk(run, chunk_id)
        root = self._root(source_id) / 'reading' / 'plans' / run['plan_id']
        record_revision = _digest(self._record_revision(root, chunk_id))
        document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
        asset = document.load()
        full_revision = self._document_revision(document, asset)
        if intent['document_baseline']:
            run['mapped_translation'] = True
        candidate = intent['candidate']
        scope = ('source_id', 'bundle', 'reading_version', 'plan_id')
        conflict = (any(intent[key] != run[key] for key in scope) or intent['source_lines'] != chunk['source_lines']
                    or _digest(candidate) != intent['record_candidate']
                    or record_revision not in (intent['record_baseline'], intent['record_candidate'])
                    or full_revision not in (intent['document_baseline'], intent['document_candidate']))
        segments = None
        if not conflict and full_revision != intent['document_candidate']:
            try:
                segments = self._merge_document_repair(document, asset['segments'], chunk_id,
                                                       chunk['source_lines'], candidate['translation'],
                                                       mark_revised=intent.get('mark_revised', False))
                conflict = _digest(segments) != intent['document_candidate']
            except WorkspaceError:
                conflict = True
        if conflict:
            self._quarantine_translation(run, chunk, candidate['translation'], 'commit_conflict',
                                         '修订提交时目标版本已变化，已隔离修订稿并重新核查译文。')
            run['check'] = None
            run['translation_recovery_required'] = chunk_id
            run.get('recovery_candidates', {}).pop(chunk_id, None)
        else:
            if record_revision != intent['record_candidate']:
                path = root / 'records' / f'{chunk_id}.json'
                record = _read_reading_record(path, chunk_id)
                _write_document(path, {**record, **candidate})
            if segments is not None:
                document.save(segments, run_id=run['run_id'])
            if intent['review'] is not None and run.get('check'):
                if intent.get('other_records') == self._content_revision(source_id, run, exclude_chunk=chunk_id):
                    run['check'] = self._versioned_check(run, replace_chunk_review(run['check'], chunk_id, intent['review']))
                else:
                    run['check'] = None
            if intent['recovered']:
                run['recovery_candidates'].pop(chunk_id)
                run.get('recovery_opinions', {}).pop(chunk_id, None)
                run['translation_recovery'][chunk_id].update(
                    disposition='verified', message='历史修订已通过结构校验和语义复核。')
            if intent['dispatch_id']:
                run.get('recovery_missing', {}).pop(chunk_id, None)
        if intent['dispatch_id']:
            ledger = run['repair_ledger'][repair_scope(run, chunk)]
            entry = next(entry for entry in ledger['entries'] if entry['id'] == intent['dispatch_id'])
            disposition = 'commit_conflict' if conflict else 'accepted'
            finish_repair(run, ledger, entry, disposition)
        run.pop('translation_commit')
        self._write(source_id, run)

    def _complete_segment_commit(self, run, intent):
        source_id = run['source_id']
        document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
        asset = document.load()
        current = self._document_revision(document, asset)
        scope = ('source_id', 'bundle', 'reading_version', 'plan_id')
        conflict = (any(intent[key] != run[key] for key in scope) or not asset
                    or intent['content_revision'] != self._content_revision(source_id, run)
                    or current not in (intent['document_baseline'], intent['document_candidate']))
        if not conflict and current != intent['document_candidate']:
            try:
                revised = document.revised_segments(asset, intent['segment_id'], intent['candidate'],
                                                    mark_revised=intent.get('mark_revised', False))
                conflict = _digest(revised) != intent['document_candidate']
            except WorkspaceError:
                conflict = True
            if not conflict:
                target = self._source_translation(source_id, run['bundle'], run['reading_version'],
                                                  plan_id=run['plan_id'], candidate=True)
                target.save(revised, run_id=run['run_id'])
        if conflict:
            chunk = self._repair_chunk(run, intent['chunk_id'])
            self._quarantine_translation(run, chunk, intent['candidate'], 'commit_conflict',
                                         '修订提交时译段版本已变化，已隔离修订稿并重新核查译文。')
            run['check'] = None
        else:
            report = run['check']
            review = intent['review']
            for chunk_id in review['coverage']:
                keyed = {severity: {chunk_id: review[severity][chunk_id]} if chunk_id in review[severity] else {}
                         for severity in SEVERITIES}
                report = replace_chunk_review(report, chunk_id, keyed)
            run['check'] = self._versioned_check(run, report)
        ledger = run['repair_ledger'][intent['ledger_scope']]
        entry = next(entry for entry in ledger['entries'] if entry['id'] == intent['dispatch_id'])
        finish_repair(run, ledger, entry, 'commit_conflict' if conflict else 'accepted')
        run.pop('translation_commit')
        self._write(source_id, run)

    def _quarantine_translation(self, run, chunk, text, category, message, *, segment_id=None):
        scope = {key: run[key] for key in ('source_id', 'run_id', 'bundle', 'reading_version', 'plan_id')}
        data = {**scope, 'chunk_id': chunk['chunk_id'], 'source_lines': chunk['source_lines'],
                'text': text, 'reason': category}
        if segment_id:
            data['segment_id'] = segment_id
        root = self._root(run['source_id']) / 'reading' / 'conflicts'
        _write_document(root / f"translation-{_digest(data)}.json", data)
        run.setdefault('translation_recovery', {})[segment_id or chunk['chunk_id']] = {
            'chunk_id': chunk['chunk_id'], 'source_lines': chunk['source_lines'], 'stage': 'repair',
            **({'segment_id': segment_id} if segment_id else {}),
            'severity': 'blocking', 'category': category, 'disposition': 'quarantined', 'message': message}

    def reconcile_translations(self, identity):
        """Replay the current intent and reconcile records written by older Hosts."""
        with _LOCK:
            run = self._guard(*identity)
            if run.get('translation_commit'):
                self._complete_translation_commit(run)
            if self.source_language(run['source_id'], reading_version=run['reading_version']) == 'zh':
                return run
            source_id = run['source_id']
            document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
            asset = document.load(validate_markup=False)
            valid_asset = False
            if asset:
                try:
                    document.validate_segments(asset['segments'])
                    valid_asset = True
                except TranslationIssue:
                    pass
            queued = run.get('document_repairs', {})
            recovering = run.get('translation_recovery_required')
            if run.get('segment_authority') and not queued and not recovering:
                if run.get('segment_recovery') or (asset and not valid_asset):
                    self._reconcile_segment_recovery(run, document, asset)
                return run
            mapped = bool(asset or document.path.is_file() or queued or run.get('mapped_translation')
                          or (run.get('check') or {}).get('document_revision'))
            for chunk in self._prepared_chunks(run, legacy=True):
                chunk_id = chunk['chunk_id']
                if chunk['status'] == 'source_ready' or chunk_id in run.get('recovery_missing', {}):
                    continue
                saved = chunk['translation']
                start, end = document.interval(chunk['source_lines'])
                projected = document.render(asset['segments'], start, end) if asset else None
                unqueued = chunk_id not in queued and chunk_id != recovering
                if unqueued and (saved is None or (saved == projected and valid_asset)):
                    continue
                issue = self._structural_issue(run, chunk, saved)
                if unqueued and not issue and (not mapped or saved == projected):
                    continue
                # A projection spanning an older Plan boundary can still be
                # displayed by that Plan. A recovery baseline must match the
                # exact canonical extent of the damaged record.
                baseline_issue = self._structural_issue(run, chunk, projected)
                if asset and any(
                    document.source.markdown[first:start].strip() or document.source.markdown[end:last].strip()
                    for first, last in (segment['sourceOffsets'] for segment in asset['segments'])
                    if first < end and start < last
                ):
                    baseline_issue = {'category': 'source_range'}
                candidate = queued.get(chunk_id, (chunk['source_lines'], saved))
                if chunk_id == recovering:
                    candidate = (chunk['source_lines'], None)
                if chunk_id in queued or asset or issue or chunk_id == recovering:
                    self._inspect_legacy_candidate(run, chunk, document, asset, candidate)
                if projected is None and not asset and issue is None and chunk_id not in queued and chunk_id != recovering:
                    continue
                if baseline_issue:
                    if asset and baseline_issue['category'] == 'source_range':
                        run['recover_mapping'] = True
                    # Keep coverage while generating just this range through
                    # the durable repair budget. It cannot be certified until
                    # an actual replacement passes targeted review.
                    projected = trim_translation(chunk['source_text'])
                    run.setdefault('recovery_missing', {})[chunk_id] = {
                        'category': 'meaning', 'message': '缺少可验证的基线译文，需要重新翻译这个小段。',
                        'source_lines': chunk['source_lines'], 'source_quote': projected[:160],
                        'translation_quote': projected[:160],
                    }
                    run.get('recovery_candidates', {}).pop(chunk_id, None)
                if projected != saved:
                    self._start_translation_commit(run, chunk,
                        {'translation': projected, 'translation_meta': self._translation_meta(run, chunk)},
                        update_document=False)
                if chunk_id in queued:
                    queued.pop(chunk_id)
                if chunk_id == recovering:
                    run.pop('translation_recovery_required', None)
                self._write(source_id, run)
            if mapped and (not asset or run.get('recover_mapping')):
                # Persist the recovery decision before replacing an unavailable
                # mapping. Existing good records supply its unaffected ranges.
                run['mapped_translation'] = True
                self._write(source_id, run)
                segments = self._document_segments(source_id, run['plan_id'], document, keep_original=True)
                document.save(segments, run_id=run['run_id'])
                run.pop('recover_mapping', None)
                self._write(source_id, run)
            if not queued and 'document_repairs' in run:
                run.pop('document_repairs')
                self._write(source_id, run)
            if (valid_asset or mapped) and not run.get('recovery_missing') and not run.get('recovery_candidates'):
                run['segment_authority'] = True
                self._write(source_id, run)
            return run

    def _segment_recovery_chunk(self, run, document, segment):
        chunks = _read_chunk_records(
            self._root(run['source_id']) / 'reading' / 'plans' / run['plan_id'] / 'chunks.jsonl')
        first, last = segment['sourceLines']
        chunk_id = next((chunk['chunk_id'] for chunk in chunks
                         if first <= chunk['source_lines'][1] and chunk['source_lines'][0] <= last), segment['id'])
        source = document.source.markdown[slice(*segment['sourceOffsets'])]
        return {'chunk_id': chunk_id, 'source_lines': [first, last], 'source_text': source,
                'status': 'translated', 'translation': segment['text'], 'segment_id': segment['id']}

    def _reconcile_segment_recovery(self, run, document, asset):
        revision = self._document_revision(document, asset)
        recovery = run.get('segment_recovery')
        if recovery and recovery.get('candidate_revision') == revision:
            for segment_id in recovery['segments']:
                run['translation_recovery'][segment_id].update(
                    disposition='verified', severity='advisory', message='损坏译段已恢复并通过复核。')
            run.pop('segment_recovery')
            self._write(run['source_id'], run)
            return
        if recovery and recovery['baseline'] == revision:
            return
        run['check'] = None
        run.pop('segment_recovery', None)
        damaged = {}
        for segment in asset['segments'] if asset else ():
            try:
                document.validate_segment(segment, segment['text'])
            except TranslationIssue as issue:
                chunk = self._segment_recovery_chunk(run, document, segment)
                key = segment['id']
                self._quarantine_translation(run, chunk, segment['text'], issue.issue['category'],
                                             str(issue), segment_id=key)
                damaged[key] = {'category': issue.issue['category'], 'message': str(issue),
                                'source_lines': segment['sourceLines'], 'differences': issue.issue.get('differences', [])}
                if segment['granularity'] == 'source':
                    damaged[key]['candidate'] = {**segment, 'text': chunk['source_text']}
        if damaged:
            run.update(step='repair', segment_recovery={'baseline': revision, 'segments': damaged})
        self._write(run['source_id'], run)

    def reserve_segment_recovery(self, identity, segment_id):
        with _LOCK:
            run = self._guard(*identity)
            document = self._source_translation(run['source_id'], run['bundle'], run['reading_version'], plan_id=run['plan_id'])
            asset = document.load(validate_markup=False)
            recovery = run['segment_recovery']
            if not asset or recovery['baseline'] != self._document_revision(document, asset):
                raise WorkspaceError('reading_repair_changed', '恢复期间全文译段版本发生变化。')
            segment = next(part for part in asset['segments'] if part['id'] == segment_id)
            chunk = self._segment_recovery_chunk(run, document, segment)
            data = recovery['segments'][segment_id]
            if 'candidate' in data:
                return None
            previous_text = chunk['translation'] if isinstance(chunk['translation'], str) else ''
            issue = {**data, 'severity': 'blocking', 'source_quote': chunk['source_text'].strip()[:160],
                     'translation_quote': previous_text.strip()[:160]}
            scope = f"{run['bundle']}:{run['reading_version']}:{segment_id}"
            dispatch = reserve_repair(run, chunk, _digest(segment), scope=scope, issues=[issue])
            if dispatch:
                dispatch.update(ledger_scope=scope, segment_id=segment_id)
                dispatch['feedback']['differences'] = dispatch['feedback']['differences'] or data['differences']
                if dispatch['feedback']['rejected_text'] is None:
                    dispatch['feedback']['rejected_text'] = previous_text
            self._write(run['source_id'], run)
            return (chunk, dispatch) if dispatch else None

    def _segment_recovery_candidate(self, run, chunk, dispatch, candidate=None):
        document = self._source_translation(run['source_id'], run['bundle'], run['reading_version'], plan_id=run['plan_id'])
        asset = document.load(validate_markup=False)
        if not asset or run['segment_recovery']['baseline'] != self._document_revision(document, asset):
            raise WorkspaceError('reading_repair_changed', '恢复期间全文译段版本发生变化。')
        key = dispatch['segment_id']
        target = next(part for part in asset['segments'] if part['id'] == key)
        ledger, entry = active_repair(run, chunk, _digest(target), dispatch, scope=dispatch['ledger_scope'])
        if candidate is None:
            return ledger, entry, None
        revised = next(part for part in document.revised_segments(asset, key, candidate) if part['id'] == key)
        return ledger, entry, revised

    def review_segment_recovery(self, identity, chunk, dispatch, candidate):
        with _LOCK:
            run = self._guard(*identity)
            if not isinstance(candidate, str):
                raise TranslationIssue('empty_text', '恢复译文须为 Markdown 文本。')
            _, _, revised = self._segment_recovery_candidate(run, chunk, dispatch, candidate)
            return {**chunk, 'translation': revised['text'],
                    'translation_segments': [{**revised, 'source_text': chunk['source_text']}]}

    def record_segment_recovery(self, identity, chunk, dispatch, *, candidate=None, review=None, error=None):
        with _LOCK:
            run = self._guard(*identity)
            ledger, entry, revised = self._segment_recovery_candidate(run, chunk, dispatch, candidate if not error else None)
            if error is not None:
                issue = error.issue if isinstance(error, TranslationIssue) else {}
                rejection = {'text': candidate if isinstance(candidate, str) else None,
                             'message': str(error), 'validation_issue': issue,
                             'differences': issue.get('differences', [])}
                disposition = 'structure_rejected' if issue else 'review_invalid'
            elif review['blocking']:
                rejection = {'text': candidate, 'message': review['blocking'][chunk['chunk_id']][0]['message'],
                             'review': review}
                disposition = 'semantic_rejected'
            else:
                run['segment_recovery']['segments'][dispatch['segment_id']]['candidate'] = revised
                rejection = None
                disposition = 'accepted'
            finish_repair(run, ledger, entry, disposition, rejection=rejection)
            self._write(run['source_id'], run)
            return run

    def finish_segment_recovery(self, identity):
        with _LOCK:
            run = self._guard(*identity)
            recovery = run['segment_recovery']
            replacements = {key: item.get('candidate') for key, item in recovery['segments'].items()}
            if any(segment is None for segment in replacements.values()):
                raise WorkspaceError('reading_translation_missing', '损坏译段仍缺少通过复核的替代译文。')
            source_id = run['source_id']
            document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=run['plan_id'])
            asset = document.load(validate_markup=False)
            if not asset or recovery['baseline'] != self._document_revision(document, asset):
                raise WorkspaceError('reading_repair_changed', '恢复期间全文译段版本发生变化。')
            revised = [replacements.get(segment['id'], segment) for segment in asset['segments']]
            recovery['candidate_revision'] = _digest(revised)
            self._write(source_id, run)
            target = self._source_translation(source_id, run['bundle'], run['reading_version'],
                                              plan_id=run['plan_id'], candidate=True)
            asset = target.save(revised, run_id=run['run_id'], glossary_revision=asset.get('glossaryRevision'))
            self._reconcile_segment_recovery(run, target, asset)
            return run

    def _structural_issue(self, run, chunk, text):
        try:
            self._validated_chunk_translation(run, chunk, text)
        except TranslationIssue as issue:
            return issue.issue
        return None

    def _inspect_legacy_candidate(self, run, chunk, document, asset, candidate):
        chunk_id = chunk['chunk_id']
        lines, text = candidate
        if text is None:
            return
        saved_check = run.get('check') or {}
        issues = [item['message'] for _, _, item in saved_quality_findings(saved_check, chunk_id=chunk_id)]
        if issues:
            run.setdefault('recovery_opinions', {}).setdefault(chunk_id, issues)
        issue = self._structural_issue(run, chunk, text)
        if lines != chunk['source_lines']:
            issue = {'category': 'source_range', 'message': '历史修订的原文范围与当前小段不符。'}
        if not issue and asset:
            try:
                self._merge_document_repair(document, asset['segments'], chunk_id, lines, text)
            except WorkspaceError:
                issue = {'category': 'source_range', 'message': '历史修订跨越已有译段的原文范围。'}
        if issue:
            labels = {'inline_math': '行内公式', 'block_math': '块级公式', 'image': '图片引用',
                      'verbatim': '逐字保留内容', 'heading_level': '标题层级'}
            label = labels.get(issue['category'], '源译对齐')
            self._quarantine_translation(run, chunk, text, issue['category'],
                                         f'历史修订的{label}校验未通过，已隔离。')
            return
        run.setdefault('recovery_candidates', {})[chunk_id] = {'translation': text}
        run.setdefault('translation_recovery', {})[chunk_id] = {
            'chunk_id': chunk_id, 'source_lines': lines, 'stage': 'repair', 'severity': 'advisory',
            'category': 'legacy_candidate', 'disposition': 'pending_review', 'message': '历史修订已通过结构校验，等待语义复核。'}

    @staticmethod
    def _legacy_opinions(run, chunk):
        key = chunk['chunk_id']
        messages = run.get('recovery_opinions', {}).get(key, [])
        return normalize_quality_report(
            {'passed': not messages, 'issues': {key: messages}, 'coverage': [key]}, [chunk])

    def commit_recovered_translation(self, identity, chunk_id, stored, report, *, basis):
        with _LOCK:
            run = self._guard(*identity)
            if run.get('recovery_candidates', {}).get(chunk_id) != stored or basis != self._check_basis(run['source_id'], run):
                raise WorkspaceError('reading_repair_changed', '复核历史修订期间有效译文发生变化。')
            chunk = self._repair_chunk(run, chunk_id)
            proposed = {**chunk, 'translation': stored['translation']}
            review = normalize_quality_report(report, [proposed])
            if review['blocking']:
                self._quarantine_translation(run, chunk, stored['translation'], review['blocking'][chunk_id][0]['category'],
                                             '历史修订的语义复核未通过，已隔离。')
                run['recovery_candidates'].pop(chunk_id)
                self._write(run['source_id'], run)
            else:
                self._start_translation_commit(run, chunk,
                    {'translation': proposed['translation'], 'translation_meta': self._translation_meta(run, chunk)},
                    review=review, recovered=True)
            return run, self._repair_chunk(run, chunk_id)

    def begin_check(self, identity):
        with _LOCK:
            run = self._guard(*identity)
            run.pop('translation_issue', None)
            run['step'] = 'check'
            self._write(run['source_id'], run)
            return run, self._prepared_chunks(run), self._check_basis(run['source_id'], run)

    def save_check_progress(self, identity, key, reports, total):
        with _LOCK:
            run = self._guard(*identity)
            if run['step'] != 'check':
                raise WorkspaceError("reading_attempt_changed", "质检阶段已结束。")
            run['check_checkpoint'] = {'revision': _digest([key, reports]), 'reports': reports}
            run['check_batch'] = {'completed': len(reports), 'total': total}
            self._write(run['source_id'], run)

    def _prepared_chunks(self, run, *, legacy=False, document=None, asset=None, chunk_id=None):
        source_id, plan = run['source_id'], run['plan_id']
        root = self._root(source_id) / 'reading' / 'plans' / plan
        chunks = _read_chunk_records(root / 'chunks.jsonl')
        bundle = _source_bundle_at_version(self._root(source_id), run['bundle'])
        metadata = _validate_parser_bundle(bundle)
        if not legacy and document is None:
            document = self._source_translation(source_id, run['bundle'], run['reading_version'], plan_id=plan)
            asset = document.load()
            if not (asset or document.path.is_file() or run.get('segment_authority') or run.get('mapped_translation')):
                document = None
        result = []
        for chunk in chunks:
            if chunk_id is not None and chunk['chunk_id'] != chunk_id:
                continue
            item = self.core._preparation_chunk(bundle, root, source_id, plan, chunk, len(chunks), metadata, document, asset)
            if asset and item['translation']:
                start, end = document.interval(chunk['source_lines'])
                item['translation_segments'] = [{**segment, 'source_text': document.source.markdown[slice(*segment['sourceOffsets'])]}
                    for segment in document.overlapping_segments(asset['segments'], start, end)]
            result.append(item)
        return result

    def commit_check(self, source_id: str, run_id: str, attempt: str, bundle: str, report: dict,
                     *, basis: tuple) -> dict:
        with _LOCK:
            run = self._guard_candidate(source_id, run_id, attempt, bundle, "check", report)
            if self._plan_status(source_id, run["plan_id"], bundle=run["bundle"])["pending"]:
                raise WorkspaceError("reading_translation_missing", "Required translations are missing")
            if basis != self._check_basis(source_id, run):
                raise WorkspaceError('reading_repair_changed', '质检期间有效译文发生变化。')
            prepared = self._prepared_chunks(run)
            normalized = normalize_quality_report(report, prepared)
            for chunk in prepared:
                key = chunk['chunk_id']
                if key not in run.get('recovery_opinions', {}):
                    continue
                original = self._legacy_opinions(run, chunk)
                for severity in ('advisory', 'source_issues'):
                    if original[severity].get(key) and key not in normalized[severity]:
                        normalized[severity][key] = original[severity][key]
                if key not in run.get('recovery_candidates', {}):
                    run['recovery_opinions'].pop(key)
            for chunk_id, issue in run.get('recovery_missing', {}).items():
                if chunk_id not in normalized['blocking']:
                    normalized['blocking'][chunk_id] = [{**issue, 'severity': 'blocking'}]
            run['check'] = self._versioned_check(run, quality_report(normalized, normalized['coverage']))
            run.pop('check_checkpoint', None)
            run.pop('check_batch', None)
            run['step'] = 'repair'
            if run['check']['passed'] and not run.get('recovery_candidates'):
                self._publish_check(source_id, run)
            self._write(source_id, run)
            return run

    def _versioned_check(self, run, report):
        content, document = self._check_basis(run['source_id'], run)
        return {**report, 'bundle': run['bundle'], 'reading_version': run['reading_version'],
                'segment_authority': bool(run.get('segment_authority')),
                'content_revision': content, 'document_revision': document}

    def _quality_matches(self, run):
        return (run['check']['content_revision'], run['check'].get('document_revision')) == self._check_basis(
            run['source_id'], run, segment_authority=bool(run['check'].get('segment_authority')))

    def _publish_check(self, source_id, run):
        bundle = run['bundle']
        document = self._source_translation(source_id, bundle, run['reading_version'], plan_id=run['plan_id'])
        asset = document.load()
        if not asset:
            if run['check'].get('document_revision') == 'invalid' or run.get('mapped_translation') or run.get('segment_authority'):
                raise WorkspaceError('reading_translation_missing', '缺少同一阅读版本的全文译文。')
            if self.source_language(source_id, reading_version=run['reading_version']) != 'zh':
                # Older Runtime adapters deliver verified Chunk drafts. Import each draft as one
                # coarse Segment because those adapters do not establish a finer correspondence.
                segments = self._document_segments(source_id, run['plan_id'], document, keep_original=True)
                document = self._source_translation(source_id, bundle, run['reading_version'],
                                                    plan_id=run['plan_id'], candidate=True)
                asset = document.save(segments, run_id=run['run_id'])
        if asset:
            document.validate_segments(asset['segments'])
            if not run.get('segment_authority') and not self._records_match_document(source_id, run['plan_id'], document, asset):
                raise WorkspaceError('reading_repair_changed', '全文译文与对应小段发生变化，需重新核查。')
            if not run.get('segment_authority'):
                run['segment_authority'] = True
                run['check'] = self._versioned_check(run, run['check'])
        root = self._root(source_id)
        provenance = root / 'reading' / 'plans' / run['plan_id'] / 'provenance.json'
        if not provenance.is_file():
            _write_document(provenance, {'source_id': source_id, 'bundle': bundle, 'method': run['method'],
                                         'context_revision': run['context_revision'], 'runtime': run['runtime']})
        archive = root / 'reading' / 'bundles' / bundle
        if not archive.is_dir():
            shutil.copytree(root / 'parser-bundle', archive)
        run.setdefault('ready_plans', {})[run['plan_id']] = {
            'bundle': bundle, 'plan_id': run['plan_id'], 'plan_revision': run['plan_revision'],
            'glossary_revision': run['glossary_revision'], 'context_revision': run['context_revision'],
            'content_revision': run['check']['content_revision'],
            'document_revision': run['check']['document_revision'],
            'segment_authority': bool(run['check'].get('segment_authority')),
            'translation_asset': document.path.name if asset else None,
            'has_quality_findings': bool(run['check']['advisory'] or run['check']['source_issues'])}
        run.update(status='ready', step='ready')

    def complete_repairs(self, identity):
        with _LOCK:
            run = self._guard(*identity)
            source_id = run['source_id']
            if not self._quality_matches(run):
                raise WorkspaceError('reading_repair_changed', '质检之后有效译文发生变化。')
            if run['check']['blocking']:
                messages = []
                for chunk_id, issues in run['check']['blocking'].items():
                    first, last = issues[0]['source_lines']
                    messages.append(f"{chunk_id}（{first}–{last} 行）{issues[0]['message']}")
                run.update(status='failed', error=('译文仍有阻断阅读的问题。' + '；'.join(messages))[:500])
            else:
                self._publish_check(source_id, run)
            self._write(source_id, run)
            return run

    def mark_transport_retry(self, source_id: str, run_id: str, attempt: str, bundle: str) -> int:
        with _LOCK:
            run = self._guard(source_id, run_id, attempt, bundle)
            run["transport_retries"] += 1
            self._write(source_id, run)
            return run["transport_retries"]


class ReadingExternalError(RuntimeError):
    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


class ReadingApplication:
    """One bounded, resumable sequence for a single Source."""

    def __init__(self, workspace: Path, *, runtime: ReadingRuntime, writer_id: str):
        self.core = ReadingCore(workspace, writer_id=writer_id)
        self.runtime = runtime

    def status(self, source_id: str, *, reading_version=None) -> dict | None:
        return self.core.status(source_id, reading_version=reading_version)

    def continue_reading(self, **kwargs) -> dict:
        return self.core.continue_reading(**kwargs)

    def finish_reading(self, **kwargs) -> dict:
        return self.core.finish_reading(**kwargs)

    def reread(self, **kwargs) -> dict:
        return self.core.reread(**kwargs)

    def review(self, **kwargs) -> dict:
        return self.core.review(**kwargs)

    def begin(self, source_id: str, *, request_id: str, rebuild: bool = False, reading_version=None) -> dict:
        runtime = getattr(self.runtime, "provenance", {"adapter": type(self.runtime).__name__})
        return self.core.begin(source_id, request_id=request_id, rebuild=rebuild, runtime=runtime,
                               reading_version=reading_version)

    def resume(self, source_id: str, *, request_id: str, reading_version=None) -> dict:
        return self.core.resume(source_id, request_id=request_id, reading_version=reading_version)

    def cancel(self, source_id: str, *, request_id: str) -> dict:
        result = self.core.cancel(source_id, request_id=request_id)
        if result["status"] == "cancelled":
            self.runtime.cancel(source_id)
        return result

    def _call(self, run: dict, operation, **kwargs):
        while True:
            try:
                return operation(**kwargs)
            except ReadingExternalError as exc:
                if not exc.transient:
                    raise
                count = self.core.mark_transport_retry(run["source_id"], run["run_id"],
                                                       run["attempt"], run["bundle"])
                if count > 2:
                    raise

    def _ranges(self, source_id: str, *, reading_version=None) -> list[dict]:
        bundle, _ = self.core._bundle(source_id, reading_version)
        lines = source_lines((bundle / "content.md").read_text(encoding="utf-8"))
        if not lines:
            raise WorkspaceError("reading_source_empty", "Source has no readable content")
        paths = _source_heading_paths(lines)
        protected = _protected_source_ranges(lines)
        return [{"source_lines": [start + 1, min(start + 500, len(lines))],
                 "source_text": "\n".join(lines[start:start + 500]),
                 "heading_paths": [{"line": i + 1, "path": list(paths[i])}
                                   for i in range(start, min(start + 500, len(lines)))
                                   if i == start or paths[i] != paths[i - 1]],
                 "protected_ranges": [list(unit) for unit in protected
                                      if unit[0] <= start + 500 and unit[1] > start]}
                for start in range(0, len(lines), 500)]

    def _check_translations(self, identity, run, chunks, glossary, basis, notify):
        split = getattr(self.runtime, 'check_batches', None)
        batches = split(chunks) if callable(split) else [chunks]
        def review(batch):
            self.core._guard(*identity)
            return self._call(run, self.runtime.check, source_id=run['source_id'], chunks=batch,
                              context=run['context'], glossary=glossary)
        if len(batches) <= 1:
            return review(chunks)
        # Reuse a prefix only for the identical review input, including the
        # translation, plan, segment mappings and each batch boundary.
        key = _digest([run['bundle'], run['plan_id'], basis, run['context'], glossary, batches])
        saved = run.get('check_checkpoint')
        reports = saved.get('reports') if isinstance(saved, dict) else None
        if (not isinstance(reports, list) or len(reports) > len(batches)
                or saved.get('revision') != _digest([key, reports])):
            reports = []
        try:
            reports = [normalize_quality_report(report, batch) for report, batch in zip(reports, batches)]
        except WorkspaceError:
            reports = []
        self.core.save_check_progress(identity, key, reports, len(batches))
        notify()
        for batch in batches[len(reports):]:
            reports.append(normalize_quality_report(review(batch), batch))
            self.core.save_check_progress(identity, key, reports, len(batches))
            notify()
        # commit_check independently validates full coverage and live revisions.
        combined = {severity: {} for severity in SEVERITIES}
        combined['coverage'] = []
        for report in reports:
            for severity in SEVERITIES:
                combined[severity].update(report[severity])
            combined['coverage'].extend(report['coverage'])
        return combined

    def _prepare_document(self, source_id, run, glossary, notify):
        reading_version = run.get("reading_version", self.core._reading_version(source_id))
        if self.core.source_language(source_id, reading_version=reading_version) == "zh":
            return None, None
        bundle = run["bundle"]
        document = self.core._source_translation(source_id, bundle, reading_version, plan_id=run['plan_id'])
        asset = document.load()
        if asset:
            if run.get("document_batch") and not run.get('glossary_segments'):
                self.core.commit_document_translation(source_id, run["run_id"], run["attempt"], bundle, asset["segments"])
            return document, asset

        translate = getattr(self.runtime, "translate_document", None)
        if translate is None:
            if not run.get('segment_authority'):
                return None, None
            translate = self._translate_rebuilt_segments
        identity = (source_id, run["run_id"], run["attempt"], bundle)
        self.core.begin_document_translation(*identity)
        notify()
        segments = self.core._document_segments(source_id, run["plan_id"], document,
                                                use_records=not run.get('segment_authority'))
        batches = []
        size = 0
        for segment in segments:
            if segment["text"] is not None:
                continue
            start, end = segment["sourceOffsets"]
            if not batches or len(batches[-1]) == 24 or size + end - start > 10000:
                batches.append([])
                size = 0
            batches[-1].append(segment)
            size += end - start
        manifest = _digest([source_id, reading_version, bundle, run["run_id"], run["plan_id"],
                            run["context"], glossary, run["method"], run["runtime"], segments,
                            document.source.markdown, [[s["id"] for s in batch] for batch in batches]])
        for index, batch in enumerate(batches, 1):
            path = self.core._document_batches(run) / f"{index}.json"
            if path.is_file():
                try:
                    saved = _read_document(path)
                    if saved.get("manifest") == manifest:
                        document.add_candidates(batch, saved.get("candidates"))
                        continue
                except WorkspaceError as exc:
                    # A damaged draft can be regenerated from the canonical source.
                    if exc.error_id not in ("translation_invalid", "workspace_object_invalid", "workspace_object_missing"):
                        raise
            progress = {"index": index, "total": len(batches), "completed": index - 1,
                        "source_lines": [batch[0]["sourceLines"][0], batch[-1]["sourceLines"][1]]}
            candidates = self._translate_document_batch(run, document, translate, glossary, batch,
                                                        identity, progress, notify)
            self.core.document_batch_progress(identity, {**progress, "completed": index, "action": "saved"},
                checkpoint={"manifest": manifest, "attempt": run["attempt"], "candidates": candidates})
            notify()
        asset = self.core.commit_document_translation(*identity, segments)
        notify()
        return document, asset

    def _translate_rebuilt_segments(self, *, source_id, segments, context, glossary, feedback):
        candidates = []
        for segment in segments:
            issue = (feedback.get('issue') or {}).get('segment_id') if feedback else None
            guidance = feedback if issue == segment['id'] else None
            chunk = {**segment, 'chunk_id': segment['id'], 'segment_id': segment['id'], 'translation': None,
                     **({'translation_repair': guidance} if guidance else {})}
            text = self.runtime.translate(source_id=source_id, chunk=chunk, context=context, glossary=glossary,
                                          neighbors=[], issue=guidance['message'] if guidance else None)
            candidates.append({'id': segment['id'], 'text': text})
        return candidates

    def _reuses_checked_translation(self, source_id, run, document, asset):
        if (asset is None or asset.get("preparationId") == run["run_id"]
                or not run.get("rebuild") or not run.get("ready_plans") or run.get('glossary_revised')):
            return False
        # A ready Plan certifies the saved wording. A replan can move Chunk
        # boundaries through those segments while reusing that same wording.
        with _LOCK:
            revision = self.core._document_revision(document, asset)
            return any(
                not certificate.get('has_quality_findings')
                and certificate.get('glossary_revision') == run['glossary_revision']
                and certificate.get('context_revision') == run['context_revision']
                and self.core._plan_ready(source_id, plan, reading_version=run['reading_version'])
                and (certificate.get('document_revision') == revision or
                     ('document_revision' not in certificate and self.core._records_match_document(source_id, plan, document, asset)))
                for plan, certificate in run['ready_plans'].items())

    def _revise_glossary_segments(self, identity, run, document, asset, glossary, notify):
        selected = set(run['glossary_segments'])
        candidates = []
        if asset.get('glossaryRevision') != run['glossary_revision']:
            targets = [dict(segment) for segment in asset['segments'] if segment['id'] in selected]
            translate = getattr(self.runtime, 'translate_document', None)
            if translate is not None:
                batches = [targets[index:index + 24] for index in range(0, len(targets), 24)]
                for index, batch in enumerate(batches, 1):
                    progress = {'index': index, 'total': len(batches), 'completed': index - 1,
                                'source_lines': [batch[0]['sourceLines'][0], batch[-1]['sourceLines'][1]]}
                    candidates.extend(self._translate_document_batch(run, document, translate, glossary, batch,
                                                                     identity, progress, notify))
            else:
                for segment in targets:
                    chunk = {'chunk_id': segment['id'], 'source_lines': segment['sourceLines'],
                             'source_text': document.source.markdown[slice(*segment['sourceOffsets'])],
                             'translation': segment['text']}
                    text = self._call(run, self.runtime.translate, source_id=run['source_id'], chunk=chunk,
                                      context=run['context'], glossary=glossary, neighbors=[], issue=None)
                    candidates.append({'id': segment['id'], 'text': text})
        return self.core.commit_glossary_translation(identity, self.core._document_revision(document, asset), candidates)

    def _translate_document_batch(self, run, document, translate, glossary, segments, identity, progress, notify):
        pending = list(segments)
        approved = {}
        feedback = None
        for retry in range(3):
            state = {**progress, "retry_count": retry, "action": "retry" if retry else "generate"}
            if feedback:
                state["issue"] = feedback["issue"]
                state["message"] = feedback["message"]
            self.core.document_batch_progress(identity, state)
            notify()
            batch = [{"id": segment["id"], "block_ids": segment["blockIds"],
                      "source_lines": segment["sourceLines"],
                      "source_text": document.source.markdown[slice(*segment["sourceOffsets"])]}
                     for segment in pending]
            result = None
            try:
                result = self._call(run, translate, source_id=run["source_id"], segments=batch,
                                    context=run["context"], glossary=glossary, feedback=feedback)
                if isinstance(result, list) and len(result) == len(pending) and all(
                        isinstance(item, dict) and item.get("id") == part["id"] for part, item in zip(pending, result)):
                    # Keep validated siblings in memory. Only a complete batch becomes a durable checkpoint.
                    rejected = []
                    first_error = None
                    for part, item in zip(pending, result):
                        try:
                            document.add_candidates([dict(part)], [item])
                        except TranslationIssue as issue:
                            rejected.append(part)
                            if first_error is None:
                                first_error = issue
                        else:
                            approved[part["id"]] = item
                    if first_error is not None:
                        pending = rejected
                        raise first_error
                    candidates = [approved[part["id"]] for part in segments]
                    document.add_candidates(segments, candidates)
                    return [{"id": s["id"], "text": s["text"]} for s in segments]
                # Shape and order errors cannot be assigned to a segment safely.
                document.add_candidates(pending, result)
            except TranslationIssue as exc:
                feedback = {"issue": exc.issue, "message": str(exc)}
                if isinstance(result, list):
                    segment_id = exc.issue.get("segment_id")
                    rejected_item = next((c for c in result if isinstance(c, dict) and c.get("id") == segment_id), None)
                    if rejected_item:
                        feedback["rejected_text"] = rejected_item.get("text")
                if retry == 2:
                    self.core.document_batch_progress(identity, {**state, "action": "failed",
                                                      "issue": exc.issue, "message": str(exc)})
                    raise

    def _review_recovered_translations(self, identity, run, prepared, glossary, notify):
        for index, chunk in enumerate(prepared):
            key = chunk['chunk_id']
            candidate = run.get('recovery_candidates', {}).get(key)
            if candidate is None:
                continue
            original = self.core._legacy_opinions(run, chunk)
            basis = self.core._check_basis(run['source_id'], run)
            proposed = {**chunk, 'translation': candidate['translation'],
                        'repair_review': {'original_issues': [issue for severity in SEVERITIES
                                                              for issue in original[severity].get(key, [])],
                                          'baseline_translation': chunk['translation']}}
            review = self._call(run, self.runtime.check, source_id=run['source_id'],
                                chunks=[proposed], context=run['context'], glossary=glossary)
            run, prepared[index] = self.core.commit_recovered_translation(identity, key, candidate, review, basis=basis)
            notify()
        return run

    def _recover_canonical_segments(self, identity, run, glossary, notify):
        for segment_id in run['segment_recovery']['segments']:
            while reserved := self.core.reserve_segment_recovery(identity, segment_id):
                chunk, dispatch = reserved
                feedback = dispatch['feedback']
                notify()
                candidate = None
                try:
                    candidate = self.runtime.translate(source_id=run['source_id'],
                        chunk={**chunk, 'translation': None, 'translation_repair': feedback},
                        context=run['context'], glossary=glossary, neighbors=[], issue=feedback['issue']['message'])
                    proposed = self.core.review_segment_recovery(identity, chunk, dispatch, candidate)
                    proposed['repair_review'] = {'original_issues': feedback['original_issues'],
                                                 'baseline_translation': chunk['translation']}
                    review = self._call(run, self.runtime.check, source_id=run['source_id'],
                                        chunks=[proposed], context=run['context'], glossary=glossary)
                    review = normalize_quality_report(review, [proposed])
                except (TranslationIssue, ReadingExternalError) as error:
                    self.core.record_segment_recovery(identity, chunk, dispatch, candidate=candidate, error=error)
                except WorkspaceError as error:
                    if error.error_id != 'reading_check_invalid':
                        raise
                    self.core.record_segment_recovery(identity, chunk, dispatch, candidate=candidate, error=error)
                else:
                    self.core.record_segment_recovery(identity, chunk, dispatch, candidate=candidate, review=review)
                    if not review['blocking']:
                        break
                notify()
        run = self.core.finish_segment_recovery(identity)
        notify()
        return run

    def _repair_translations(self, run, prepared, glossary, notify):
        identity = (run['source_id'], run['run_id'], run['attempt'], run['bundle'])
        for index in range(len(prepared)):
            chunk = prepared[index]
            chunk_id = chunk['chunk_id']
            if chunk_id not in run['check']['blocking']:
                continue
            neighbors = [other for other in prepared[max(0, index - 1):index + 2] if other['chunk_id'] != chunk_id]
            while chunk_id in run['check']['blocking']:
                dispatch = self.core.reserve_repair(identity, chunk_id)
                if not dispatch:
                    localization = self.core.reserve_issue_localization(identity, chunk_id)
                    if not localization:
                        break
                    target_chunk, basis = localization
                    try:
                        report = self._call(run, self.runtime.check, source_id=run['source_id'],
                                            chunks=[target_chunk], context=run['context'], glossary=glossary)
                        run = self.core.commit_issue_localization(identity, target_chunk, basis, report)
                    except WorkspaceError as error:
                        if error.error_id != 'reading_check_invalid':
                            raise
                    except ReadingExternalError:
                        pass  # Preserve the grounded report when it cannot be narrowed.
                    continue
                notify()
                feedback = dispatch['feedback']
                target = feedback.get('segment')
                translation_input = {**chunk, 'translation_repair': feedback}
                if target:
                    translation_input.update(source_text=target['source_text'], translation=target['text'],
                                             source_lines=target['sourceLines'], segment_id=target['id'])
                candidate = None
                try:
                    # A dispatch itself is counted before the model turn. A transport
                    # retry must take another reservation, even across a restart.
                    candidate = self.runtime.translate(source_id=run['source_id'],
                        chunk=translation_input,
                        context=run['context'], glossary=glossary, neighbors=neighbors,
                        issue=feedback['issue']['message'])
                    proposed = self.core.validate_repair(identity, chunk_id, candidate, dispatch)
                except TranslationIssue as issue:
                    self.core.reject_repair(identity, chunk_id, candidate, dispatch, issue=issue)
                    notify()
                    continue
                except ReadingExternalError as error:
                    self.core.reject_repair(identity, chunk_id, candidate, dispatch, error=error)
                    notify()
                    if not error.transient or self.core.mark_transport_retry(*identity) > 2:
                        raise
                    continue
                try:
                    affected = proposed if target else [proposed]
                    issues = run['check']['blocking']
                    report = self._call(run, self.runtime.check, source_id=run['source_id'],
                        chunks=[{**item, 'repair_review': {'original_issues': issues.get(item['chunk_id'], []),
                                  'baseline_translation': next(c['translation'] for c in prepared if c['chunk_id'] == item['chunk_id'])}}
                                for item in affected],
                        context=run['context'], glossary=glossary)
                    if target:
                        _, review = self.core._segment_review(run, report, affected, target['id'])
                    else:
                        review = normalize_quality_report(report, affected)
                except WorkspaceError as error:
                    if error.error_id != 'reading_check_invalid':
                        raise
                    self.core.reject_repair(identity, chunk_id, candidate, dispatch, error=error)
                    notify()
                    continue
                except ReadingExternalError as error:
                    self.core.reject_repair(identity, chunk_id, candidate, dispatch, error=error)
                    notify()
                    raise
                if review['blocking']:
                    self.core.reject_repair(identity, chunk_id, candidate, dispatch, review=review)
                    notify()
                    continue
                if target:
                    run = self.core.commit_segment_repair(identity, chunk_id, candidate, dispatch, report)
                    prepared = self.core._prepared_chunks(run)
                    chunk = prepared[index]
                    neighbors = [other for other in prepared[max(0, index - 1):index + 2] if other['chunk_id'] != chunk_id]
                else:
                    run = self.core.commit_translation(*identity, chunk_id, candidate, repair=True, dispatch=dispatch, review=review)
                    prepared[index] = proposed
                notify()
            notify()
        self.core.complete_repairs(identity)
        notify()

    def process(self, source_id: str, *, run_id: str, attempt: str, on_progress=None, reading_version=None) -> dict:
        """Run without a long write lock; every result is fenced at Core commit."""
        reading_version = self.core._reading_version(source_id) if reading_version is None else reading_version
        run = self.core.status(source_id, reading_version=reading_version)
        if not run or run["run_id"] != run_id or run["attempt"] != attempt or run["status"] != "running":
            raise WorkspaceError("reading_attempt_changed", "Preparation attempt is stale")
        bundle = run["bundle"]
        def notify():
            if on_progress is not None:
                on_progress()
        try:
            ranges = self._ranges(source_id, reading_version=reading_version)
            draft = None
            if run["context"] is None:
                coverage = [part["source_lines"] for part in ranges]
                joint = getattr(self.runtime, 'context_and_plan', None)
                if joint and run['plan_id'] is None and len(ranges) == 1:
                    proposal = self._call(run, joint, source_id=source_id, ranges=ranges)
                    if isinstance(proposal, dict) and 'context' in proposal:
                        try:
                            run = self.core.commit_context(source_id, run_id, attempt, bundle,
                                                           proposal['context'], coverage)
                        except WorkspaceError as exc:
                            if exc.error_id != 'reading_context_invalid':
                                raise
                        else:
                            draft = {k: v for k, v in proposal.items() if k != 'context'}
                if run['context'] is None:
                    saved = run.get("context_checkpoint")
                    context, completed = None, 0
                    if isinstance(saved, dict) and isinstance(saved.get("coverage"), list):
                        prefix = saved["coverage"]
                        if (0 < len(prefix) < len(ranges) and prefix == coverage[:len(prefix)]
                                and self.core.valid_context(saved.get("context"))
                                and saved.get("revision") == _digest([prefix, saved["context"]])):
                            context, completed = saved["context"], len(prefix)
                    for index, part in enumerate(ranges[completed:], completed + 1):
                        self.core._guard(source_id, run_id, attempt, bundle)
                        context = self._call(run, self.runtime.context, source_id=source_id,
                                             ranges=[part], previous=context)
                        if index < len(ranges):
                            self.core.save_context_progress(source_id, run_id, attempt, bundle,
                                                            context, coverage[:index], len(ranges))
                            notify()
                    run = self.core.commit_context(source_id, run_id, attempt, bundle, context, coverage)
                notify()
            if run["plan_id"] is None:
                planning_context = run["context"]
                for planning_attempt in range(3):
                    if draft is None or planning_attempt:
                        draft = self._call(run, self.runtime.plan, source_id=source_id, ranges=ranges,
                                           context=planning_context)
                    try:
                        run = self.core.commit_plan(source_id, run_id, attempt, bundle, draft)
                        break
                    except WorkspaceError as exc:
                        if exc.error_id != "reading_plan_invalid" or planning_attempt == 2:
                            raise
                        self.core._guard(source_id, run_id, attempt, bundle)
                        planning_context = {**run["context"], "plan_feedback": {
                            "rejected_candidate": draft, "validation_error": str(exc)}}
                notify()
            if run["glossary_revision"] is None:
                # Existing Plan, prepared before this workflow: preserve valid
                # saved translations while establishing a current context/check.
                root = self.core._root(source_id) / "reading" / "plans" / run["plan_id"]
                with _LOCK:
                    current = self.core._guard(source_id, run_id, attempt, bundle)
                    current["glossary_revision"] = _digest(_read_glossary(root / "glossary.tsv"))
                    current["plan_revision"] = _digest(_read_chunk_records(root / "chunks.jsonl"))
                    current["step"] = "translate"
                    self.core._write(source_id, current)
                    run = current
                notify()
            root = self.core._root(source_id) / "reading" / "plans" / run["plan_id"]
            chunks = _read_chunk_records(root / "chunks.jsonl")
            glossary = _read_glossary(root / "glossary.tsv")
            identity = (source_id, run_id, attempt, bundle)
            run = self.core.reconcile_translations(identity)
            if run.get('segment_recovery'):
                run = self._recover_canonical_segments(identity, run, glossary, notify)
            document, asset = self._prepare_document(source_id, run, glossary, notify)
            if asset and run.get('glossary_segments'):
                run, asset = self._revise_glossary_segments(identity, run, document, asset, glossary, notify)
                notify()
            pending = self.core._plan_status(source_id, run["plan_id"], bundle=bundle)["pending"]
            for chunk_id in pending:
                chunk = self.core.core.preparation_chunk(source_id=source_id, plan_id=run["plan_id"],
                                                         chunk_id=chunk_id, bundle_version=bundle)
                index = next(i for i, c in enumerate(chunks) if c["chunk_id"] == chunk_id)
                neighbors = [self.core.core.preparation_chunk(source_id=source_id, plan_id=run["plan_id"],
                             chunk_id=c["chunk_id"], bundle_version=bundle) for c in chunks[max(0, index - 1):index + 2]
                             if c["chunk_id"] != chunk_id]
                if asset:
                    raise WorkspaceError("reading_translation_misaligned", "精读段落跨越已有译段的边界。")
                translation = self._call(run, self.runtime.translate, source_id=source_id, chunk=chunk,
                                         context=run["context"], glossary=glossary, neighbors=neighbors, issue=None)
                run = self.core.commit_translation(source_id, run_id, attempt, bundle, chunk_id, translation)
                notify()
            if self.core._check_valid(source_id, run) and not run.get('recovery_candidates'):
                self.core.complete_repairs(identity)
                notify()
                return self.core.status(source_id, reading_version=reading_version)
            run, prepared, basis = self.core.begin_check(identity)
            notify()
            if not run.get('recovery_candidates') and not run.get('recovery_missing') and self._reuses_checked_translation(
                    source_id, run, document, asset):
                self.core.commit_check(source_id, run_id, attempt, bundle,
                                       {"passed": True, "issues": {}, "coverage": [chunk["chunk_id"] for chunk in chunks]},
                                       basis=basis)
                notify()
                return self.core.status(source_id, reading_version=reading_version)
            check_chunks = []
            for chunk in prepared:
                original = self.core._legacy_opinions(run, chunk)
                issues = [issue for severity in SEVERITIES for issue in original[severity].get(chunk['chunk_id'], [])]
                check_chunks.append({**chunk, 'repair_review': {'original_issues': issues,
                                                                 'baseline_translation': chunk['translation']}}
                                    if issues else chunk)
            report = self._check_translations(identity, run, check_chunks, glossary, basis, notify)
            run = self.core.commit_check(*identity, report, basis=basis)
            notify()
            if run['status'] != 'ready':
                run = self._review_recovered_translations(identity, run, prepared, glossary, notify)
                self._repair_translations(run, prepared, glossary, notify)
            return self.core.status(source_id, reading_version=reading_version)
        except Exception as exc:
            self.core.fail(source_id, run_id, attempt, bundle, str(exc),
                           timed_out=isinstance(exc, TimeoutError) or isinstance(exc.__cause__, TimeoutError),
                           translation_issue=exc.issue if isinstance(exc, TranslationIssue) else None,
                           error_id=getattr(exc, 'error_id', None))
            raise


from .workspace_lifecycle import guard_workspace_class
ReadingCore = guard_workspace_class(ReadingCore)
ReadingApplication = guard_workspace_class(ReadingApplication)
