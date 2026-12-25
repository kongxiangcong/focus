"""Canonical Source Library registration and Topic membership seam."""

from __future__ import annotations

import filecmp
import os
import re
import shutil
import unicodedata
import urllib.parse
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

from .source_provenance import SOURCE_ORIGINALS, reuse_bundle_reads
from .workspace_documents import read_document_bytes
from .reading_workspace import (
    WorkspaceError,
    _read_document,
    _restore,
    _slug,
    _validate_parser_bundle,
    _write_document,
    has_started_reading,
    validate_source_id,
    validate_topic_id,
)


WINDOWS_EQUIVALENTS = str.maketrans(
    {"<": "＜", ">": "＞", ":": "：", '"': "＂", "/": "／", "\\": "＼", "|": "｜", "?": "？", "*": "＊"}
)
GENERIC_SHORT_NAMES = {"paper", "article", "论文", "论文阅读", "文章", "ai 文章", "reading"}


def normalize_short_name(value: str) -> str:
    if not isinstance(value, str):
        raise WorkspaceError("source_short_name_invalid", "Source Short Name is invalid")
    value = unicodedata.normalize("NFC", value).translate(WINDOWS_EQUIVALENTS)
    value = "".join(character for character in value if unicodedata.category(character) != "Cc")
    value = re.sub(r"\s+", " ", value).strip(" .")
    if not value or value.casefold() in GENERIC_SHORT_NAMES:
        raise WorkspaceError("source_short_name_invalid", "Source Short Name is empty or too generic")
    if len(value) > 80:
        value = value[:80].rstrip(" .")
    if not value:
        raise WorkspaceError("source_short_name_invalid", "Source Short Name is invalid")
    return value


def canonical_article_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WorkspaceError("source_url_invalid", "Article source URL is invalid")
    host = parsed.hostname.casefold() if parsed.hostname else ""
    port = parsed.port
    netloc = host if port is None else f"{host}:{port}"
    path = urllib.parse.quote(urllib.parse.unquote(parsed.path or "/"), safe="/%:@")
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query = [(key, val) for key, val in query if not key.casefold().startswith(("utm_", "spm"))]
    return urllib.parse.urlunsplit((parsed.scheme.casefold(), netloc, path, urllib.parse.urlencode(query), ""))


def deletion_cleanup_target(workspace: Path, source_id: str, relative: str) -> Path:
    """Only source-owned paths recorded by the canonical delete transaction."""
    validate_source_id(source_id)
    if not isinstance(relative, str):
        raise WorkspaceError('deletion_path_invalid', 'Invalid deletion receipt path')
    target = workspace / relative
    parts = Path(relative).parts
    valid = (len(parts) == 2 and parts[0] == 'sources' and
             re.fullmatch(r'\.' + re.escape(source_id) + r'\.[0-9a-f]{32}\.deleting', parts[1]))
    valid = valid or (len(parts) == 3 and parts[:2] == ('blog', 'candidates') and
                     re.fullmatch(re.escape(source_id) + r'-[0-9a-f]{32}', parts[2]))
    if len(parts) == 3 and parts[0] == 'inbox' and parts[2] != 'item.json':
        item = _read_document(workspace / 'inbox' / parts[1] / 'item.json')
        valid = (item.get('deleted') is True and item.get('deleted_source_id') == source_id
                 and item.get('status') == 'cancelled')
    if (not valid or not target.resolve().is_relative_to(workspace)
            or target.resolve() != target.absolute()):
        raise WorkspaceError('deletion_path_invalid', 'Deletion receipt exceeds its Source scope')
    return target


class LibraryOverviewIndex:
    """One disposable generation of presentation rows per Host."""

    def __init__(self):
        self.rows = {}


class SourceLibrary:
    """Install each Parser Bundle once and own all ordered Topic references."""

    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        if not self.workspace.is_dir():
            raise WorkspaceError("workspace_missing", "Workspace does not exist")
        self._recover_deletions()

    def _recover_deletions(self) -> None:
        state_path = self.workspace / 'state.json'
        state = _read_document(state_path, {})
        for source_id, tombstone in state.get('deleted_sources', {}).items():
            if not tombstone.get('pending_cleanup'):
                continue
            try:
                for relative in tombstone['cleanup_paths']:
                    target = deletion_cleanup_target(self.workspace, source_id, relative)
                    if target.is_symlink() or target.is_file():
                        target.unlink()
                    elif target.is_dir():
                        shutil.rmtree(target)
                tombstone['pending_cleanup'] = False
                _write_document(state_path, state)
            except OSError:
                # Canonical references are gone; retry file cleanup on the next open.
                continue

    def sources(self) -> list[dict[str, Any]]:
        sources: list[dict[str, Any]] = []
        staging = {p for t in self.deleted_sources().values() if t.get('pending_cleanup')
                   for p in t.get('cleanup_paths', [])}
        for source_path in sorted((self.workspace / "sources").glob("*/source.yaml")):
            # Registration becomes visible only after the atomic directory rename.
            # A concurrent reader must not open staging metadata (including on
            # Windows, where that open can prevent the rename or its cleanup).
            if re.fullmatch(r"\..+\.[0-9a-f]{32}\.staging", source_path.parent.name):
                continue
            if source_path.parent.relative_to(self.workspace).as_posix() in staging:
                continue
            source = _read_document(source_path)
            self._validate_source(source, source_path.parent.name)
            sources.append(source)
        return sources

    @staticmethod
    def _validate_source(source: dict[str, Any], expected_source_id: str) -> None:
        required = {"source_id", "source_kind", "title", "short_name", "identity"}
        optional = {"published_at", "source_url", "uploader", "venue", "display_title"}
        if (
            not required.issubset(source)
            or not set(source).issubset(required | optional)
            or source.get("source_id") != expected_source_id
            or source.get("source_kind") not in SOURCE_ORIGINALS
            or any(not isinstance(source.get(key), str) or not source[key].strip() for key in required - {"source_id", "source_kind"})
        ):
            raise WorkspaceError("source_invalid", f"Reading Source is invalid: {expected_source_id}")
        validate_source_id(expected_source_id)
        normalize_short_name(source["short_name"])
        if "published_at" in source and not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", source["published_at"]):
            raise WorkspaceError("source_invalid", f"Reading Source is invalid: {expected_source_id}")
        for key in ("venue", "uploader"):
            if key in source and (not isinstance(source[key], str) or not source[key].strip() or len(source[key]) > 200):
                raise WorkspaceError("source_invalid", f"Invalid {key}")
        if "display_title" in source and (
            not isinstance(source["display_title"], str) or
            not source["display_title"].strip() or
            len(source["display_title"].strip()) > 1000
        ):
            raise WorkspaceError("source_invalid", f"Invalid display_title: {expected_source_id}")
        if "source_url" in source:
            canonical_article_url(source["source_url"])

    def get(self, source_id: str) -> dict[str, Any]:
        source_id = validate_source_id(source_id)
        path = self.workspace / "sources" / source_id / "source.yaml"
        if not path.is_file():
            raise WorkspaceError("source_missing", f"Reading Source does not exist: {source_id}")
        source = _read_document(path)
        self._validate_source(source, source_id)
        return source

    def find(self, identity: str) -> dict[str, Any] | None:
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 500:
            raise WorkspaceError("source_identity_invalid", "Source identity is invalid")
        matches = [source for source in self.sources() if source.get("identity") == identity]
        if len(matches) > 1:
            raise WorkspaceError("source_identity_conflict", "Source identity is registered more than once")
        return matches[0] if matches else None

    def find_original(self, source: Path, *, source_kind: str) -> dict[str, Any] | None:
        original_name = SOURCE_ORIGINALS.get(source_kind)
        if original_name is None or not source.is_file():
            raise WorkspaceError("source_identity_invalid", "Source identity is invalid")
        for registered in self.sources():
            if registered.get("source_kind") != source_kind:
                continue
            candidate = self.workspace / "sources" / registered["source_id"] / "parser-bundle" / original_name
            if candidate.is_file() and filecmp.cmp(source, candidate, shallow=False):
                return registered
        return None

    def _allocate_id(self, short_name: str, source_kind: str, published_at: str | None) -> str:
        suffix = "paper" if source_kind == "paper_pdf" else "article"
        used = {source["source_id"] for source in self.sources()}
        used.update(self.deleted_sources())
        base = f"{short_name}-{suffix}"
        if base not in used:
            return validate_source_id(base)
        if published_at:
            match = re.match(r"^(\d{4})(?:-(\d{2})-(\d{2}))?", published_at)
            if not match:
                raise WorkspaceError("source_published_at_invalid", "Source publication date is invalid")
            date_part = match.group(1)
            dated = f"{short_name}-{date_part}-{suffix}"
            if dated not in used:
                return validate_source_id(dated)
        number = 2
        while f"{short_name}-{number}-{suffix}" in used:
            number += 1
        return validate_source_id(f"{short_name}-{number}-{suffix}")

    def register(
        self,
        parser_bundle: Path,
        *,
        source_kind: str,
        title: str,
        short_name: str,
        identity: str,
        published_at: str | None = None,
        topic_title: str | None = None,
        topic_id: str | None = None,
        source_url: str | None = None,
    ) -> dict[str, Any]:
        parser_bundle = parser_bundle.resolve()
        metadata = _validate_parser_bundle(parser_bundle)
        if source_kind not in SOURCE_ORIGINALS or metadata.get("source_kind") != source_kind:
            raise WorkspaceError("parser_bundle_invalid", "Parser Bundle source kind does not match registration")
        if not isinstance(title, str) or not title.strip():
            raise WorkspaceError("source_title_missing", "A trustworthy Source Title is required")
        title = title.strip()
        short_name = normalize_short_name(short_name)
        if published_at is not None and (not isinstance(published_at, str) or not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", published_at)):
            raise WorkspaceError("source_published_at_invalid", "Source publication date is invalid")
        if source_url is not None:
            source_url = canonical_article_url(source_url)
        existing = self.find(identity)
        if existing is not None:
            shutil.rmtree(parser_bundle, ignore_errors=True)
            if topic_title is not None or topic_id is not None:
                attached = self.attach(existing["source_id"], topic_title=topic_title, topic_id=topic_id)
            else:
                attached = None
            return {"ok": True, "status": "source_reused", "source_id": existing["source_id"], "topic_id": attached, "reused": True}

        source_id = self._allocate_id(short_name, source_kind, published_at)
        sources_root = self.workspace / "sources"
        sources_root.mkdir(parents=True, exist_ok=True)
        source_root = sources_root / source_id
        if source_root.exists():
            raise WorkspaceError("source_exists", f"Reading Source already exists: {source_id}")
        state_path = self.workspace / "state.json"
        state = _read_document(state_path, {"current_source_id": None, "current_topic_id": None, "sources": {}})
        source_states = state.get("sources")
        if not isinstance(source_states, dict):
            raise WorkspaceError("workspace_state_invalid", "Workspace state is invalid")
        state.setdefault("current_topic_id", None)
        if not state.get("current_source_id"):
            state["current_source_id"] = source_id
        source_states[source_id] = {"current_plan_id": None, "current_chunk_id": None}
        source = {
            "source_id": source_id,
            "source_kind": source_kind,
            "title": title,
            "short_name": short_name,
            "identity": identity,
        }
        if published_at is not None:
            source["published_at"] = published_at
        if source_url is not None:
            source["source_url"] = source_url

        topic_path: Path | None = None
        topic: dict[str, Any] | None = None
        resolved_topic_id: str | None = None
        if topic_title is not None or topic_id is not None:
            resolved_topic_id, topic_path, topic = self._prepare_topic(
                topic_title=topic_title,
                topic_id=topic_id if topic_title is not None else None,
                existing_topic_id=topic_id if topic_title is None else None,
            )
            if source_id not in topic["sources"]:
                topic["sources"].append(source_id)

        registration = sources_root / f".{source_id}.{uuid.uuid4().hex}.staging"
        snapshots = {state_path: read_document_bytes(state_path) if state_path.is_file() else None}
        if topic_path is not None:
            snapshots[topic_path] = read_document_bytes(topic_path) if topic_path.is_file() else None
        installed = False
        try:
            registration.mkdir()
            shutil.copytree(parser_bundle, registration / "parser-bundle")
            _write_document(registration / "source.yaml", source)
            registration.replace(source_root)
            installed = True
            _write_document(state_path, state)
            if topic_path is not None and topic is not None:
                _write_document(topic_path, topic)
            shutil.rmtree(parser_bundle)
        except Exception:
            for path, snapshot in snapshots.items():
                _restore(path, snapshot)
            if installed:
                shutil.rmtree(source_root, ignore_errors=True)
            shutil.rmtree(registration, ignore_errors=True)
            raise
        return {"ok": True, "status": "source_registered", "source_id": source_id, "topic_id": resolved_topic_id, "reused": False}

    def _prepare_topic(
        self,
        *,
        topic_title: str | None = None,
        topic_id: str | None = None,
        existing_topic_id: str | None = None,
    ) -> tuple[str, Path, dict[str, Any]]:
        if existing_topic_id is not None:
            resolved = validate_topic_id(existing_topic_id)
            path = self.workspace / "topics" / resolved / "topic.yaml"
            if not path.is_file():
                raise WorkspaceError("topic_missing", f"Topic does not exist: {resolved}")
            topic = _read_document(path)
        else:
            if not isinstance(topic_title, str) or not topic_title.strip():
                raise WorkspaceError("topic_invalid", "Topic title is empty or invalid")
            title = topic_title.strip()
            if not topic_id:
                for candidate in (self.workspace / 'topics').glob('*/topic.yaml'):
                    if _read_document(candidate).get('title', '').casefold() == title.casefold():
                        return self._prepare_topic(existing_topic_id=candidate.parent.name)
            resolved = validate_topic_id(topic_id) if topic_id else _slug(title, "topic")
            if not topic_id:
                base, number = resolved, 2
                while (self.workspace / 'topics' / resolved / 'topic.yaml').exists():
                    resolved = f'{base}-{number}'
                    number += 1
            path = self.workspace / "topics" / resolved / "topic.yaml"
            topic = _read_document(path, {"topic_id": resolved, "title": topic_title.strip(), "description": "", "sources": []})
        if topic.get("topic_id") != resolved or not isinstance(topic.get("sources"), list):
            raise WorkspaceError("topic_invalid", f"Topic is invalid: {resolved}")
        return resolved, path, topic

    def attach(
        self,
        source_id: str,
        *,
        topic_title: str | None = None,
        topic_id: str | None = None,
        existing_topic_id: str | None = None,
    ) -> str:
        source_id = validate_source_id(source_id)
        source_root = self.workspace / "sources" / source_id
        source = self.get(source_id)
        bundle = source_root / "parser-bundle"
        if not bundle.is_dir():
            raise WorkspaceError("parser_bundle_missing", f"Parser Bundle does not exist: {source_id}")
        _validate_parser_bundle(bundle)
        resolved, topic_path, topic = self._prepare_topic(
            topic_title=topic_title,
            topic_id=topic_id if topic_title is not None else None,
            existing_topic_id=existing_topic_id or (topic_id if topic_title is None else None),
        )
        if source_id not in topic["sources"]:
            topic["sources"].append(source_id)
            _write_document(topic_path, topic)
        return resolved

    def create_topic(self, title: str, *, topic_id: str | None = None) -> dict[str, Any]:
        """Create or reuse the minimal Topic manifest without copying Source assets."""
        resolved, path, topic = self._prepare_topic(topic_title=title, topic_id=topic_id)
        if not path.is_file():
            _write_document(path, topic)
        return {"topicId": resolved, "title": topic["title"], "sourceIds": list(topic["sources"])}

    def rename_topic(self, topic_id: str, title: str) -> None:
        resolved, path, topic = self._prepare_topic(existing_topic_id=topic_id)
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
            raise WorkspaceError('topic_invalid', '专题名称无效。')
        title = title.strip()
        if any(t['topicId'] != resolved and t['title'].strip().casefold() == title.casefold() for t in self.topics()):
            raise WorkspaceError('topic_name_conflict', '已有同名专题，请选择其他名称。')
        topic['title'] = title
        _write_document(path, topic)

    def rename_source(self, source_id: str, title: str, *, display_title: str | None = None) -> None:
        root = self._safe_root(source_id)
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 1000:
            raise WorkspaceError('source_title_invalid', '来源原题无效。')
        # Legacy callers that change the original title also update the visible heading.
        display_title = title.strip() if display_title is None else display_title.strip()
        if not display_title or len(display_title) > 1000:
            raise WorkspaceError('source_display_title_invalid', '知识库显示标题无效。')
        source = self.get(source_id)
        source['title'] = title.strip()
        source['display_title'] = display_title
        _write_document(root / 'source.yaml', source)

    def reorder_topic(self, topic_id: str, source_ids: list[str]) -> None:
        _, path, topic = self._prepare_topic(existing_topic_id=topic_id)
        if not isinstance(source_ids, list) or not all(isinstance(s, str) for s in source_ids) or len(source_ids) != len(set(source_ids)) or set(source_ids) != set(topic['sources']):
            raise WorkspaceError('topic_order_invalid', '排序必须包含专题内全部来源且不重复。')
        topic['sources'] = list(source_ids)
        _write_document(path, topic)

    def detach(self, topic_id: str, source_id: str) -> None:
        self.get(source_id)
        _, path, topic = self._prepare_topic(existing_topic_id=topic_id)
        topic['sources'] = [s for s in topic['sources'] if s != source_id]
        self._update_topic_references(path, topic, topic_id=topic_id, detached=source_id)

    def delete_topic(self, topic_id: str) -> None:
        _, path, _ = self._prepare_topic(existing_topic_id=topic_id)
        self._update_topic_references(path, None, topic_id=topic_id)

    def _update_topic_references(self, path, topic, *, topic_id, detached=None):
        state_path = self.workspace / 'state.json'
        state = _read_document(state_path, {'current_source_id': None, 'current_topic_id': None, 'sources': {}})
        if state.get('current_topic_id') == topic_id and (detached is None or state.get('current_source_id') == detached):
            state['current_topic_id'] = None
        snapshots = {p: p.read_bytes() if p.exists() else None for p in (state_path, path)}
        try:
            _write_document(state_path, state)
            if topic is None:
                path.unlink()
            else:
                _write_document(path, topic)
        except Exception:
            for target, snapshot in snapshots.items():
                _restore(target, snapshot)
            raise

    def _safe_root(self, source_id: str) -> Path:
        self.get(source_id)
        return self._scan_source(source_id)

    def _scan_source(self, source_id: str, *, stamp=None) -> Path:
        """Check the tree after get() or sources() validated the Source metadata."""
        root = self.workspace / 'sources' / source_id
        resolved = root.resolve()
        if root.is_symlink() or resolved.parent != (self.workspace / 'sources').resolve() or not resolved.is_relative_to(self.workspace):
            raise WorkspaceError('source_invalid', 'Source directory escapes the Workspace')
        # Keep the complete link check, using directory entry metadata instead
        # of a second stat for every image, backup and reading record.
        pending = [(root, False)]
        while pending:
            directory, tracked = pending.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.is_symlink() or (hasattr(entry, 'is_junction') and entry.is_junction()):
                        raise WorkspaceError('source_invalid', 'Source contains symbolic links')
                    # Scan every path for links, but derivative caches and blog
                    # outputs are not inputs to the reading overview.
                    relevant = stamp is not None and (tracked or (
                        directory == root and entry.name.casefold() in ('source.yaml', 'parser-bundle', 'reading')))
                    if entry.is_dir(follow_symlinks=False):
                        pending.append((entry.path, relevant))
                        # Track directory membership, not timestamp noise from
                        # transient SQLite journals created between scans.
                        if relevant:
                            stamp[entry.path] = None
                    elif relevant:
                        stat = entry.stat(follow_symlinks=False)
                        stamp[entry.path] = (stat.st_mode, stat.st_dev, stat.st_ino, stat.st_size,
                                             stat.st_mtime_ns, stat.st_ctime_ns)
        return root

    def topics(self) -> list[dict[str, Any]]:
        result = []
        for path in sorted((self.workspace / 'topics').glob('*/topic.yaml')):
            _, _, topic = self._prepare_topic(existing_topic_id=path.parent.name)
            result.append({'topicId': topic['topic_id'], 'title': topic['title'], 'sourceIds': topic['sources']})
        return result

    def _check_layout(self):
        if any((self.workspace / 'papers').glob('*/parser-bundle')):
            raise WorkspaceError('legacy_workspace_layout', '旧 papers/ 目录需要先迁移到 sources/；未自动移动或复制资产。')

    def source_titles(self) -> list[dict[str, Any]]:
        """Snapshot consumers need source identities and labels, not per-plan records."""
        self._check_layout()
        result = []
        for source in self.sources():
            sid = source['source_id']
            self._scan_source(sid)
            result.append({'sourceId': sid, 'title': source['title'], 'shortName': source['short_name']})
        return result

    @reuse_bundle_reads()
    def overview(self, *, index: LibraryOverviewIndex | None = None) -> list[dict[str, Any]]:
        from .reading_workspace import WorkspaceCore, _read_chunk_records, _read_reading_record
        self._check_layout()
        state_path = self.workspace / 'state.json'
        state = _read_document(state_path, {'sources': {}})
        topics = self.topics()
        previous = index.rows if index is not None else {}
        updated = {}
        result = []
        for source in self.sources():
            sid = source['source_id']
            stamp = {} if index is not None else None
            root = self._scan_source(sid, stamp=stamp)
            selected = state.get('sources', {}).get(sid, {})
            topic_ids = tuple(t['topicId'] for t in topics if sid in t['sourceIds'])
            key = (root, source, topic_ids, selected, state.get('reading_versions', {}).get(sid), stamp)
            cached = previous.get(sid)
            if cached is not None and cached[0] == key:
                updated[sid] = cached
                result.append(deepcopy(cached[1]))
                continue
            error = None
            try:
                _validate_parser_bundle(root / 'parser-bundle')
            except WorkspaceError as exc:
                error = str(exc)
            plan, cursor = selected.get('current_plan_id'), selected.get('current_chunk_id')
            total = completed = 0
            reading_status = 'unplanned'
            if plan:
                from .reading_workspace import _identifier
                chunks = _read_chunk_records(root / 'reading/plans' / _identifier(plan, 'reading_plan') / 'chunks.jsonl')
                total = len(chunks)
                if cursor is None:
                    completed = total
                    reading_status = 'completed'
                else:
                    ids = [c['chunk_id'] for c in chunks]
                    if cursor not in ids:
                        raise WorkspaceError('workspace_state_invalid', 'Cursor is absent from its Plan')
                    completed = ids.index(cursor)
                    reading_status = 'reading' if has_started_reading(selected) else 'ready'
            notes = sum(len(_read_reading_record(p, p.stem, use_translation=False)['notes'])
                        for p in (root / 'reading/plans').glob('*/records/*.json'))
            result.append({'sourceId': sid, 'title': source['title'],
                           'displayTitle': source.get('display_title'),
                           'kind': 'paper' if source['source_kind'] == 'paper_pdf' else 'article',
                           'format': {'paper_pdf': 'PDF', 'article_html': 'HTML', 'article_markdown': 'Markdown'}[source['source_kind']],
                           'shortName': source['short_name'], 'publishedAt': source.get('published_at'),
                           'venue': source.get('venue'), 'uploader': source.get('uploader'),
                           'readingStatus': reading_status,
                           'parseStatus': 'invalid' if error else 'ready', 'error': error,
                           'progress': {'completed': completed, 'total': total, 'planId': plan, 'chunkId': cursor},
                           'preparation': (WorkspaceCore(self.workspace).preparation_status(source_id=sid) if not error else None),
                           'noteCount': notes, 'topicIds': list(topic_ids)})
            if index is not None and not error:
                # Avoid retaining results across a concurrent edit or transient read failure.
                verified = {}
                self._scan_source(sid, stamp=verified)
                if stamp == verified:
                    updated[sid] = (key, deepcopy(result[-1]))
        # Replace, never mutate, the generation shared with other snapshot readers.
        if index is not None and state == _read_document(state_path, {'sources': {}}):
            index.rows = updated
        return result

    def describe(self, source_id: str, *, uploader: str | None = None,
                 venue: str | None = None, published_at: str | None = None) -> None:
        """Update descriptive metadata without changing identity or reading assets."""
        root = self._safe_root(source_id)
        source = self.get(source_id)
        for key, value in {"uploader": uploader, "venue": venue, "published_at": published_at}.items():
            if value is not None:
                if not isinstance(value, str) or not value.strip() or len(value) > 200:
                    raise WorkspaceError("source_metadata_invalid", f"Invalid {key}")
                source[key] = value.strip()
        self._validate_source(source, source_id)
        _write_document(root / "source.yaml", source)

    def start_reading(self, source_id: str) -> None:
        self._safe_root(source_id)
        path = self.workspace / "state.json"
        state = _read_document(path)
        selected = state['sources'][source_id]
        if not selected['current_plan_id']:
            raise WorkspaceError('reading_plan_missing', 'Source has no Reading Plan')
        selected['reading_started'] = True
        _write_document(path, state)

    def restart_reading(self, source_id: str) -> None:
        """Start again using the same Plan, translations and Notes."""
        from .reading_workspace import _read_chunk_records, _identifier
        root = self._safe_root(source_id)
        path = self.workspace / 'state.json'
        state = _read_document(path)
        selected = state['sources'][source_id]
        if selected.get('current_plan_id'):
            chunks = _read_chunk_records(root / 'reading/plans' / _identifier(selected['current_plan_id'], 'plan_id') / 'chunks.jsonl')
            selected['current_chunk_id'] = chunks[0]['chunk_id']
            selected['reading_started'] = False
        state['current_source_id'] = source_id
        state['current_topic_id'] = None
        _write_document(path, state)

    def unselect_plan(self, source_id: str) -> None:
        """Explicit replan preserves old Plans, translations and Notes."""
        self._safe_root(source_id)
        path = self.workspace / 'state.json'
        state = _read_document(path)
        state['sources'][source_id] = {'current_plan_id': None, 'current_chunk_id': None}
        state['current_source_id'] = source_id
        state['current_topic_id'] = None
        _write_document(path, state)

    def reset_reading(self, source_id: str) -> None:
        """Explicit Library reread: preserve Bundle/translations, erase all Notes and selection."""
        from .reading_workspace import _read_reading_record
        root = self._safe_root(source_id)
        state_path = self.workspace / 'state.json'
        state = _read_document(state_path)
        state.setdefault('current_topic_id', None)
        state['sources'][source_id] = {'current_plan_id': None, 'current_chunk_id': None}
        state['current_source_id'] = source_id
        state['current_topic_id'] = None
        updates = {state_path: state}
        for path in (root / 'reading/plans').glob('*/records/*.json'):
            record = _read_reading_record(path, path.stem)
            record['notes'] = []
            updates[path] = record
        snapshots = {p: p.read_bytes() for p in updates}
        try:
            for path, value in updates.items():
                _write_document(path, value)
        except Exception:
            for path, snapshot in snapshots.items():
                _restore(path, snapshot)
            raise

    def deleted_sources(self) -> dict:
        return _read_document(self.workspace / 'state.json', {}).get('deleted_sources', {})

    def deletion_impact(self, source_id: str) -> dict:
        root = self._safe_root(source_id)
        state = _read_document(self.workspace / 'state.json', {})
        return {'sourceId': source_id, 'title': self.get(source_id)['title'],
                'topics': [t for t in self.topics() if source_id in t['sourceIds']],
                'assets': {'bundle': (root / 'parser-bundle').exists(), 'blog': (root / 'blog').exists(),
                           'notes': (root / 'notes').exists() or any((root / 'reading').glob('plans/*/records/*')),
                           'plans': len(list((root / 'reading/plans').glob('*'))),
                           'progress': source_id in state.get('sources', {})}}

    def delete(self, source_id: str) -> None:
        """Detach references before permanently removing the one authoritative directory."""
        root = self._safe_root(source_id)
        state_path = self.workspace / 'state.json'
        state = _read_document(state_path)
        source = self.get(source_id)
        state.setdefault('deleted_sources', {})[source_id] = {'title': source['title'], 'identity': source['identity']}
        progress_ids = {key for key, value in state.get('reading_progress', {}).items() if value.get('source_id') == source_id}
        state['reading_progress'] = {k: v for k, v in state.get('reading_progress', {}).items() if k not in progress_ids}
        state['progress_requests'] = {k: v for k, v in state.get('progress_requests', {}).items() if v.get('input', {}).get('progress_id') not in progress_ids}
        state['reading_requests'] = {k: v for k, v in state.get('reading_requests', {}).items() if v.get('input', {}).get('source_id') != source_id}
        state.get('pending_reading_resets', {}).pop(source_id, None)
        state.get('reading_plan_numbers', {}).pop(source_id, None)
        state.get('reading_versions', {}).pop(source_id, None)
        state.get('reading_view_bookmarks', {}).pop(source_id, None)
        state['reading_version_resets'] = {key: value for key, value in state.get('reading_version_resets', {}).items()
                                           if value['sourceId'] != source_id}
        state.setdefault('current_topic_id', None)
        state['sources'].pop(source_id, None)
        if state.get('current_source_id') == source_id:
            state['current_source_id'] = None
            state['current_topic_id'] = None
        updates = {state_path: state}
        fingerprint = source['identity'].removeprefix('paper-original:') if source['identity'].startswith('paper-original:') else None
        deleted_items = []
        for path in (self.workspace / 'inbox').glob('*/item.json'):
            item = _read_document(path)
            if (item.get('source_id') != source_id and item.get('identity') != source['identity']
                    and (fingerprint is None or item.get('fingerprint') != fingerprint)):
                continue
            item.update(deleted=True, deleted_source_id=source_id, source_id=None, status='cancelled', confirmation=None)
            for step in (item.get('run') or {}).get('steps', {}).values():
                for attempt in step.get('attempts', []):
                    attempt['commit_allowed'] = False
            updates[path] = item
            deleted_items.append(path.parent.name)
        processing = self.workspace / 'ingestion/processing.json'
        if processing.is_file():
            updates[processing] = {k: v for k, v in _read_document(processing).items() if k not in deleted_items}
        for core_path in (self.workspace / 'ingestion/core.json', self.workspace / 'blog/core.json'):
            if core_path.is_file():
                core_state = _read_document(core_path)
                core_state['requests'] = {k: v for k, v in core_state.get('requests', {}).items() if v.get('source_id') != source_id}
                core_state['version'] = core_state.get('version', 0) + 1
                updates[core_path] = core_state
        runs_path = self.workspace / 'blog/runs.json'
        if runs_path.is_file():
            updates[runs_path] = {k: v for k, v in _read_document(runs_path).items() if k != source_id}
        for topic in self.topics():
            path = self.workspace / 'topics' / topic['topicId'] / 'topic.yaml'
            value = _read_document(path)
            value['sources'] = [s for s in value['sources'] if s != source_id]
            updates[path] = value
        removing = root.with_name(f'.{root.name}.{uuid.uuid4().hex}.deleting')
        cleanup_paths = [removing.relative_to(self.workspace).as_posix()]
        cleanup_paths.extend(p.relative_to(self.workspace).as_posix()
                             for p in (self.workspace / 'blog/candidates').glob('*')
                             if p.name.rsplit('-', 1)[0] == source_id)
        for item_id in deleted_items:
            cleanup_paths.extend(p.relative_to(self.workspace).as_posix()
                                 for p in (self.workspace / 'inbox' / item_id).iterdir() if p.name != 'item.json')
        state['deleted_sources'][source_id].update(pending_cleanup=True, cleanup_paths=cleanup_paths)
        snapshots = {p: p.read_bytes() for p in updates}
        root.replace(removing)
        try:
            for path, value in updates.items():
                _write_document(path, value)
        except Exception:
            removing.replace(root)
            for path, snapshot in snapshots.items():
                _restore(path, snapshot)
            raise
        self._recover_deletions()
        if self.deleted_sources()[source_id]['pending_cleanup']:
            raise WorkspaceError('deletion_cleanup_pending', 'Source references removed; file cleanup will retry when the knowledge base opens')


from .workspace_lifecycle import guard_workspace_class
SourceLibrary = guard_workspace_class(SourceLibrary)
