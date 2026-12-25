"""Stage 4 user operations through HostService with real Workspace assets."""
import http.client
import json
import queue
import shutil
import threading
import unittest
import uuid
from unittest.mock import Mock, patch

import reading_fixture
from workspace_fixture import HostService
from host.server import Server
from core.reading_workspace import WorkspaceError, _reading_plan_records, _source_heading_paths
from core.reading_application import ReadingExternalError
from core.source_notes import SourceNotes


class SourceHeadingTests(unittest.TestCase):
    def test_joint_generation_requires_one_short_codex_range(self):
        from host.reading_runtime import AgentReadingRuntime
        runtime = AgentReadingRuntime(None, lambda: {'adapter': 'codex'})
        runtime._candidate = Mock(return_value={'context': {}})
        part = {'source_text': 'text', 'source_lines': [1, 1]}
        for ranges in ([part, part], [{**part, 'source_text': 'a' * 6001}]):
            self.assertIsNone(runtime.context_and_plan(source_id='paper', ranges=ranges))
        runtime._candidate.assert_not_called()
        runtime.context_and_plan(source_id='paper', ranges=[part])
        runtime._candidate.assert_called_once()
        self.assertIn('context, chunks', runtime._candidate.call_args.args[0])

    def test_code_comments_do_not_change_source_section_paths(self):
        for opening, closing in [('```python', '```'), ('~~~~python', '~~~~')]:
            with self.subTest(opening=opening):
                lines = ['# Article', '## Code', opening, '# example.py', '### comment',
                         closing, 'Explanation', '## Next', 'Text']
                paths = _source_heading_paths(lines)
                self.assertEqual(paths[2:7], [('Article', 'Code')] * 5)
                self.assertEqual(paths[7:], [('Article', 'Next')] * 2)


class ReadingRuntimeDouble:
    def __init__(self):
        self.calls = []

    def context(self, **kwargs):
        self.calls.append("context")
        return {"structure": "Method, Runtime, Results", "terms": [], "symbols": [], "references": []}

    def plan(self, **kwargs):
        self.calls.append("plan")
        raise AssertionError("The existing Plan should be reused")

    def translate(self, **kwargs):
        self.calls.append("translate")
        return kwargs['chunk']['source_text'] + '\n\n已准备的译文'

    def check(self, **kwargs):
        self.calls.append("check")
        return {"passed": True, "issues": {}, "coverage": [chunk["chunk_id"] for chunk in kwargs["chunks"]]}

    def cancel(self, source_id=None):
        self.calls.append("cancel")


class WaitingRuntime(ReadingRuntimeDouble):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def translate(self, **kwargs):
        self.entered.set()
        if not self.release.wait(3):
            raise AssertionError("test did not release Runtime")
        return super().translate(**kwargs)


def with_structure(draft):
    from core.reading_structure import legacy_structure
    import copy
    draft = copy.deepcopy(draft)
    if 'structure' not in draft:
        tree = legacy_structure(draft['chunks'])
        for node in tree['nodes']:
            node['description'] = '介绍本部分的内容及其作用。'
        draft['structure'] = tree
    return draft


def enter_body(host):
    view = host.snapshot()
    current = view['navigationCurrent']
    return host.continue_cached({'beginBody': True, 'receipt': {
        'sourceId': current['sourceId'], 'planId': current['planId'],
        'chunkId': current['chunkId'], 'readingRevision': view['readingRevision']},
        'requestId': uuid.uuid4().hex})


class PlanningRuntime(ReadingRuntimeDouble):
    def __init__(self, draft):
        super().__init__()
        self.draft = with_structure(draft)

    def plan(self, **kwargs):
        self.calls.append("plan")
        return self.draft


class RepairingRuntime(ReadingRuntimeDouble):
    def __init__(self, *, always_fail=False):
        super().__init__()
        self.always_fail = always_fail

    def check(self, **kwargs):
        self.calls.append("check")
        coverage = [chunk["chunk_id"] for chunk in kwargs["chunks"]]
        if self.always_fail or self.calls.count("check") == 1:
            return {"passed": False, "issues": {"chunk-002": "术语译法不一致"}, "coverage": coverage}
        return {"passed": True, "issues": {}, "coverage": coverage}


class TransientRuntime(ReadingRuntimeDouble):
    def __init__(self, failures):
        super().__init__()
        self.failures = failures

    def context(self, **kwargs):
        self.calls.append("context")
        if self.calls.count("context") <= self.failures:
            raise ReadingExternalError("temporary", transient=True)
        return {"structure": "Method, Runtime, Results", "terms": [], "symbols": [], "references": []}


class Stage4PreparationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = reading_fixture.ReadingFixture()
        self.fixture.setUp()
        self.workspace = self.fixture._workspace()[0]
        self.runtime = ReadingRuntimeDouble()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)

    def tearDown(self):
        self.host.close()
        self.fixture.tearDown()

    def test_auto_start_check_distinguishes_existing_preparation_from_pending_reset(self):
        source = 'fixture-paper'
        core = self.host.reading_app.core
        self.assertFalse(core.has_preparation(source))
        self.host.prepare_reading(source, request_id=uuid.uuid4().hex)
        self.host.reading_workers[source].join(5)
        self.assertTrue(core.status(source)['ready'])
        with patch.object(core, '_plan_ready', side_effect=AssertionError('unexpected plan scan')):
            self.assertTrue(core.has_preparation(source))
        state = self.workspace / 'state.json'
        saved = state.read_bytes()
        try:
            value = json.loads(saved)
            value['pending_reading_resets'] = {source: 'new-reset'}
            state.write_text(json.dumps(value), encoding='utf-8')
            self.assertFalse(core.has_preparation(source))
            self.assertIsNone(core.status(source))
        finally:
            state.write_bytes(saved)

    def test_resume_skips_only_validated_context_ranges(self):
        app = self.host.reading_app
        source_id = "fixture-paper"
        original = app._ranges(source_id)[0]
        lines = original["source_text"].split("\n")
        ranges = [{"source_lines": [1, 2], "source_text": "\n".join(lines[:2])},
                  {"source_lines": [3, original["source_lines"][1]], "source_text": "\n".join(lines[2:])}]
        context = self.runtime.context()
        self.runtime.context = Mock(side_effect=[context, TimeoutError("late"), context])
        with patch.object(app, "_ranges", return_value=ranges):
            self.host.prepare_reading(source_id, request_id=uuid.uuid4().hex)
            self.host.reading_workers[source_id].join(8)
            failed = self.host.snapshot()["preparations"][source_id]
            self.assertEqual({"completed": 1, "total": 2}, failed["context_batch"])
            self.host.resume_preparation(source_id, request_id=uuid.uuid4().hex)
            self.host.reading_workers[source_id].join(8)
        ready = self.host.snapshot()["preparations"][source_id]
        self.assertTrue(ready["ready"], ready)
        self.assertNotIn("context_batch", ready)
        self.assertEqual(3, self.runtime.context.call_count)
        self.assertEqual(context, self.runtime.context.call_args.kwargs["previous"])
        self.assertEqual([ranges[1]], self.runtime.context.call_args.kwargs["ranges"])

    def _prepare_joint(self, *, bad_context=False, bad_plan=False):
        path = self.workspace / 'sources/fixture-paper/reading/plans/plan-001/chunks.jsonl'
        chunks = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        draft = with_structure({'chunks': [{k: c[k] for k in ('section_path', 'source_lines', 'images')}
                                          for c in chunks], 'glossary': []})
        context = {} if bad_context else ReadingRuntimeDouble().context()
        self.runtime.context_and_plan = Mock(return_value={
            'context': context, **({'chunks': []} if bad_plan else draft)})
        self.runtime.plan = Mock(return_value=draft)
        self.host.prepare_reading('fixture-paper', request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers['fixture-paper'].join(5)
        self.assertTrue(self.host.snapshot()['preparations']['fixture-paper']['ready'])
        self.runtime.context_and_plan.assert_called_once()
        self.assertIn('check', self.runtime.calls)

    def test_joint_preparation_keeps_validation_and_skips_separate_calls(self):
        self._prepare_joint()
        self.assertNotIn('context', self.runtime.calls)
        self.runtime.plan.assert_not_called()

    def test_invalid_joint_context_falls_back_to_independent_passes(self):
        self._prepare_joint(bad_context=True)
        self.assertIn('context', self.runtime.calls)
        self.runtime.plan.assert_called_once()

    def test_invalid_joint_plan_reuses_valid_context_with_feedback(self):
        self._prepare_joint(bad_plan=True)
        self.assertNotIn('context', self.runtime.calls)
        self.runtime.plan.assert_called_once()
        self.assertIn('plan_feedback', self.runtime.plan.call_args.kwargs['context'])

    def test_preparation_only_notifies_then_manual_open_starts_reading(self):
        before = json.loads((self.workspace / "state.json").read_text(encoding="utf-8"))
        prepare_id = uuid.uuid4().hex
        result = self.host.prepare_reading("fixture-paper", request_id=prepare_id)
        self.assertEqual("running", result["preparations"]["fixture-paper"]["status"])
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertFalse(self.host.reading_workers["fixture-paper"].is_alive())
        ready = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertTrue(ready["ready"])
        self.assertEqual(before, json.loads((self.workspace / "state.json").read_text(encoding="utf-8")))
        self.assertFalse(before["sources"]["fixture-paper"].get("reading_started", False))
        self.assertEqual(3, self.runtime.calls.count("translate"))
        repeated = self.host.prepare_reading("fixture-paper", request_id=prepare_id)
        self.assertEqual(result["readingOperation"], repeated["readingOperation"])
        self.assertEqual(3, self.runtime.calls.count("translate"))
        open_id = uuid.uuid4().hex
        opened = self.host.open_prepared_reading("fixture-paper", request_id=open_id)
        self.assertIsNone(opened["current"])
        self.assertTrue(opened["structureIntro"])
        self.assertEqual(3, self.runtime.calls.count("translate"))
        self.assertFalse(json.loads((self.workspace / "state.json").read_text(encoding="utf-8"))["sources"]["fixture-paper"]["reading_started"])
        replayed = self.host.open_prepared_reading("fixture-paper", request_id=open_id)
        self.assertEqual(opened["readingOperation"], replayed["readingOperation"])
        self.assertEqual(opened["readingOperation"]["reading_revision"],
                         json.loads((self.workspace / "state.json").read_text(encoding="utf-8")).get("reading_revision", 0))

    def test_replanning_across_a_saved_translation_segment_preserves_the_translation(self):
        from core.source_provenance import bundle_fingerprint

        source_id = "fixture-paper"
        source = self.workspace / "sources" / source_id
        bundle = source / "parser-bundle"
        markdown = bundle / "content.md"
        original = "The alias address keeps source order.\nThe second line explains why."
        markdown.write_text(markdown.read_text(encoding="utf-8").replace(
            "The alias address keeps source order.\n![Architecture](images/image-001.png)\nFigure 1: Architecture overview.",
            original + "\n![Architecture](images/image-001.png)"), encoding="utf-8")
        provenance = source / "reading/plans/plan-001/provenance.json"
        record = json.loads(provenance.read_text(encoding="utf-8"))
        provenance.write_text(json.dumps({**record, "bundle": bundle_fingerprint(bundle)}), encoding="utf-8")
        path = ["Fixture Paper", "Method"]
        draft = {"chunks": [
            {"source_lines": [1, 4], "section_path": path, "images": []},
            {"source_lines": [5, 6], "section_path": path, "images": ["images/image-001.png"]},
            {"source_lines": [7, 10], "section_path": ["Fixture Paper", "Runtime"], "images": []},
            {"source_lines": [11, 12], "section_path": ["Fixture Paper", "Results"], "images": []},
        ], "glossary": [["alias address", "别名地址"], ["array", "阵列"], ["unused term", "不应投影"]]}

        class Runtime(PlanningRuntime):
            def translate_document(self, *, segments, **kwargs):
                self.calls.append("document")
                return [{"id": part["id"], "text": part["source_text"].replace(original, "两行共用一份译文。")}
                        for part in segments]

            def check(self, **kwargs):
                if "plan" in self.calls:
                    raise AssertionError("Ordinary replanning reuses the verified wording")
                if "check" not in self.calls:
                    self.calls.append("check")
                    return {"coverage": [chunk["chunk_id"] for chunk in kwargs["chunks"]],
                            "advisory": {}, "blocking": {"chunk-001": [{
                                "category": "meaning", "source_lines": [4, 5],
                                "source_quote": original, "translation_quote": "两行共用一份译文。",
                                "segment_id": f"md-{source_text.index(original)}-{source_text.index(original) + len(original)}",
                                "message": "别名地址保留来源顺序的结论未译出。"}]}}
                return super().check(**kwargs)

            def translate(self, *, chunk, **kwargs):
                self.calls.append("repair")
                if chunk["source_text"] != original:
                    raise AssertionError("Repair input must contain only the targeted Segment")
                return "别名地址保留来源顺序。两行共用一份译文。"

        source_text = markdown.read_text(encoding="utf-8")
        runtime = Runtime(draft)
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading(source_id, request_id="prepare-shared-translation")
        self.host.reading_workers[source_id].join(3)
        before = self.host.source_document(source_id)["translation"]
        self.assertEqual("ready", before["status"], self.host.snapshot()["preparations"][source_id])
        self.assertIn("两行共用一份译文。", before["chunks"][0]["text"])
        corrected = next(segment for segment in before["segments"] if segment["sourceLines"] == [4, 5])
        self.assertEqual("别名地址保留来源顺序。两行共用一份译文。", corrected["text"])
        self.assertEqual([6, 6], before["segments"][before["segments"].index(corrected) + 1]["sourceLines"])
        detached = source / 'reading/plans/plan-001/records/chunk-001.json'
        saved = json.loads(detached.read_text())
        detached.write_text(json.dumps({**saved, 'translation': {'stale': True}, 'translation_meta': None}))
        self.assertEqual(before, self.host.source_document(source_id)['translation'])
        calls = runtime.calls.count("document")

        self.host.prepare_reading(source_id, request_id="replan-shared-translation", rebuild=True)
        self.host.reading_workers[source_id].join(3)
        view = self.host.snapshot()
        preparation = view["preparations"][source_id]
        self.assertTrue(preparation["ready"], preparation)
        self.host.activate_reading_candidate(source_id, {"planId": preparation["plan_id"],
            "readingRevision": view["readingRevision"], "requestId": "activate-shared-translation"})
        after = self.host.source_document(source_id)["translation"]
        self.assertEqual(before["segments"], after["segments"])
        self.assertTrue(all("两行共用一份译文。" in chunk["text"] for chunk in after["chunks"][:2]))
        self.assertIn(corrected["text"], self.host.core.reference({"sourceId": source_id,
            "planId": before["planId"], "chunkId": before["chunks"][0]["id"]})["translation"])
        self.assertEqual(1, runtime.calls.count("repair"))
        self.assertEqual(calls, runtime.calls.count("document"))

    def test_cancel_fences_late_translation_and_manual_resume_reuses_context(self):
        self.host.close()
        self.runtime = WaitingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertTrue(self.runtime.entered.wait(3))
        self.host.cancel_preparation("fixture-paper")
        self.runtime.release.set()
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertEqual("cancelled", self.host.snapshot()["preparations"]["fixture-paper"]["status"])
        self.assertEqual(0, self.host.snapshot()["preparations"]["fixture-paper"]["completed"])
        self.host.resume_preparation("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertTrue(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        self.assertEqual(1, self.runtime.calls.count("context"))

    def test_mapped_glossary_revision_keeps_the_selected_plan_until_activation(self):
        source = 'fixture-paper'
        plan_path = self.workspace / 'sources' / source / 'reading/plans/plan-001/chunks.jsonl'
        draft = {'chunks': [{key: item[key] for key in ('source_lines', 'section_path', 'images')}
                            for item in map(json.loads, plan_path.read_text().splitlines())]}

        class Runtime(PlanningRuntime):
            def translate_document(self, *, segments, glossary, **kwargs):
                self.calls.append([part['source_lines'] for part in segments])
                terms = {term['source']: term['translation'] for term in glossary}
                return [{'id': part['id'], 'text': part['source_text'].replace(
                    'alias address', terms.get('alias address', '入口地址'))} for part in segments]

        self.host.reading_app.runtime = runtime = Runtime(draft)
        self.host.prepare_reading(source, request_id='prepare-mapped-glossary')
        self.host.reading_workers[source].join(5)
        original = self.host.source_document(source)['translation']
        self.assertEqual('ready', original['status'])
        self.host.prepare_reading(source, request_id='replan-mapped-glossary', rebuild=True)
        self.host.reading_workers[source].join(5)
        candidate = self.host.snapshot()['preparations'][source]
        self.assertTrue(candidate['ready'], candidate)
        self.host.revise_candidate_glossary(source, {'planId': candidate['plan_id'],
            'expectedGlossaryRevision': candidate['glossary_revision'], 'requestId': 'revise-mapped-glossary',
            'terms': [{'source': 'alias address', 'translation': '按约定的别名地址'}]})
        self.host.reading_workers[source].join(5)
        view = self.host.snapshot()
        self.assertTrue(view['preparations'][source]['ready'], view['preparations'][source])
        self.assertEqual(original, self.host.source_document(source)['translation'])
        self.assertEqual([[4, 4], [9, 9]], [call for call in runtime.calls if isinstance(call, list)][-1])
        old_chunk = {'sourceId': source, 'planId': original['planId'], 'chunkId': original['chunks'][0]['id']}
        self.assertNotIn('按约定的别名地址', self.host.core.reference(old_chunk)['translation'])
        self.host.activate_reading_candidate(source, {'planId': candidate['plan_id'],
            'readingRevision': view['readingRevision'], 'requestId': 'activate-mapped-glossary'})
        revised = self.host.source_document(source)['translation']
        self.assertIn('按约定的别名地址', self.host.core.reference(old_chunk)['translation'])
        self.assertEqual([segment['id'] for segment in original['segments']], [segment['id'] for segment in revised['segments']])
        self.assertEqual(original['segments'][-1], revised['segments'][-1])

        self.host.prepare_reading(source, request_id='replan-approved-mapped-glossary', rebuild=True)
        self.host.reading_workers[source].join(5)
        newer = self.host.snapshot()
        plan = newer['preparations'][source]
        self.assertTrue(plan['ready'], plan)
        self.host.activate_reading_candidate(source, {'planId': plan['plan_id'],
            'readingRevision': newer['readingRevision'], 'requestId': 'activate-replan-approved-glossary'})
        replanned = self.host.source_document(source)['translation']
        self.assertEqual(revised['segments'], replanned['segments'])

        self.host.reset_source_reading(source, {'requestId': 'reread-mapped-glossary', 'confirmed': True})
        self.host.reading_workers[source].join(5)
        following = self.host.source_document(source)['translation']
        self.assertEqual(2, following['readingVersion'])
        self.assertNotIn('按约定的别名地址', following['chunks'][0]['text'])
        self.assertIn('按约定的别名地址', self.host.core.reference(old_chunk)['translation'])
        backup = self.host.reading_versions.recover(source, 1)
        self.assertIn('按约定的别名地址', backup['chunks'][0]['record']['translation'])
        self.host.switch_reading_version(source, 1)
        self.assertEqual(replanned, self.host.source_document(source)['translation'])

    def test_replan_with_new_glossary_checks_and_tracks_its_staged_translation(self):
        source = 'fixture-paper'
        reading = self.workspace / 'sources' / source / 'reading'
        plan_path = reading / 'plans/plan-001/chunks.jsonl'
        draft = {'chunks': [{key: item[key] for key in ('source_lines', 'section_path', 'images')}
                            for item in map(json.loads, plan_path.read_text().splitlines())],
                 'glossary': [['alias address', '新术语']]}

        class Runtime(PlanningRuntime):
            def translate_document(self, *, segments, **kwargs):
                return [{'id': part['id'], 'text': part['source_text']} for part in segments]

            def check(self, *, chunks, glossary, **kwargs):
                notice = any(term['translation'] == '新术语' for term in glossary)
                self.calls.append(('check', notice))
                return {'coverage': [chunk['chunk_id'] for chunk in chunks], 'blocking': {}, 'advisory': {}}

        self.host.reading_app.runtime = runtime = Runtime(draft)
        self.host.prepare_reading(source, request_id='prepare-before-new-glossary')
        self.host.reading_workers[source].join(5)
        original = self.host.source_document(source)['translation']
        self.host.prepare_reading(source, request_id='replan-new-glossary', rebuild=True)
        self.host.reading_workers[source].join(5)
        status = self.host.snapshot()['preparations'][source]
        self.assertTrue(status['selected_ready'] and status['ready'], status)
        self.assertIn(('check', True), runtime.calls)
        self.assertEqual(original, self.host.source_document(source)['translation'])

        # Revising a candidate writes its own asset. Invalidating that file
        # must invalidate the cached candidate while the selected Plan remains ready.
        self.host.revise_candidate_glossary(source, {'planId': status['plan_id'],
            'expectedGlossaryRevision': status['glossary_revision'], 'requestId': 'stage-private-glossary-asset',
            'terms': [{'source': 'alias address', 'translation': '另一个术语'}]})
        self.host.reading_workers[source].join(5)
        ready = self.host.snapshot()['preparations'][source]
        self.assertTrue(ready['selected_ready'] and ready['ready'], ready)
        staged = reading / 'translations' / f"1-{ready['plan_id']}.json"
        self.assertTrue(self.host.event_snapshot()[1]['preparations'][source]['ready'])
        staged.write_text('{}')
        invalid = self.host.event_snapshot()[1]['preparations'][source]
        self.assertFalse(invalid['ready'], invalid)
        self.assertTrue(invalid['selected_ready'], invalid)

    def test_first_entry_creates_complete_candidate_without_selecting_plan(self):
        self.host.close()
        plan_path = self.workspace / "sources/fixture-paper/reading/plans/plan-001/chunks.jsonl"
        chunks = [json.loads(line) for line in plan_path.read_text(encoding="utf-8").splitlines()]
        draft = {"chunks": [{key: chunk[key] for key in ("section_path", "source_lines", "images")}
                            for chunk in chunks], "glossary": [["alias address", "别名地址"]]}
        state_path = self.workspace / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["sources"]["fixture-paper"].update(current_plan_id=None, current_chunk_id=None, reading_started=False)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.runtime = PlanningRuntime(draft)
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        result = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertTrue(result["ready"], self.host.reading_app.status("fixture-paper"))
        self.assertEqual("plan-002", result["plan_id"])
        self.assertEqual(1, self.runtime.calls.count("plan"))
        self.assertIsNone(json.loads(state_path.read_text(encoding="utf-8"))["sources"]["fixture-paper"]["current_plan_id"])
        self.host.open_prepared_reading("fixture-paper", request_id=uuid.uuid4().hex)
        opened = self.host.snapshot()
        self.assertTrue(opened["structureIntro"])
        self.assertEqual("plan-002", opened["navigationCurrent"]["planId"])
        self.assertEqual("chunk-001", enter_body(self.host)["current"]["chunkId"])

    def test_invalid_plan_feedback_is_bounded_and_preserves_selected_assets(self):
        self.host.close()
        chunks_path = self.workspace / "sources/fixture-paper/reading/plans/plan-001/chunks.jsonl"
        original = chunks_path.read_bytes()
        chunks = [json.loads(line) for line in original.decode().splitlines()]
        draft = {"chunks": [{key: c[key] for key in ("section_path", "source_lines", "images")}
                            for c in chunks], "glossary": []}

        class CorrectingPlan(PlanningRuntime):
            def plan(self, **kwargs):
                self.calls.append("plan")
                self.feedback = kwargs["context"].get("plan_feedback")
                return {"chunks": [], "glossary": []} if self.calls.count("plan") == 1 else self.draft

        self.runtime = CorrectingPlan(draft)
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertTrue(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        self.assertEqual(2, self.runtime.calls.count("plan"))
        self.assertIn("invalid", self.runtime.feedback["validation_error"])
        self.assertEqual(original, chunks_path.read_bytes())
        self.assertEqual("plan-001", json.loads((self.workspace / "state.json").read_text(encoding="utf-8"))["sources"]["fixture-paper"]["current_plan_id"])
        self.runtime.draft = {"chunks": [], "glossary": []}
        self.runtime.calls.clear()
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertEqual("failed", self.host.snapshot()["preparations"]["fixture-paper"]["status"])
        self.assertEqual(3, self.runtime.calls.count("plan"))
        self.assertEqual(original, chunks_path.read_bytes())

    def test_mixed_bundle_requires_explicit_chunk_languages(self):
        bundle = self.workspace / "sources/fixture-paper/parser-bundle"
        metadata_path = bundle / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["language"] = "mixed"
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        chunks_path = self.workspace / "sources/fixture-paper/reading/plans/plan-001/chunks.jsonl"
        chunks = [json.loads(line) for line in chunks_path.read_text(encoding="utf-8").splitlines()]
        draft = {"chunks": [{key: chunk[key] for key in ("section_path", "source_lines", "images")}
                             for chunk in chunks], "glossary": []}
        with self.assertRaisesRegex(WorkspaceError, "requires each Chunk language"):
            _reading_plan_records(bundle, draft)
        draft["chunks"][0]["language"] = "zh"
        for chunk in draft["chunks"][1:]:
            chunk["language"] = "en"
        records, _ = _reading_plan_records(bundle, draft)
        self.assertEqual("zh", records[0]["language"])

    def test_only_affected_candidate_is_repaired_then_rechecked(self):
        self.host.close()
        self.runtime = RepairingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertTrue(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        self.assertEqual(4, self.runtime.calls.count("translate"))
        self.assertEqual(2, self.runtime.calls.count("check"))

    def test_bad_repair_feedback_reaches_the_model_before_the_valid_candidate_is_rechecked(self):
        from core.source_provenance import bundle_fingerprint
        from host.backends.base import Backend
        from host.reading_runtime import AgentReadingRuntime

        source = self.workspace / 'sources/fixture-paper'
        markdown = source / 'parser-bundle/content.md'
        markdown.write_text(markdown.read_text(encoding='utf-8').replace(
            'The alias address keeps source order.\n![Architecture](images/image-001.png)',
            'The alias address $x$ keeps source order $y$. ![Architecture](images/image-001.png)\n'), encoding='utf-8')
        provenance = source / 'reading/plans/plan-001/provenance.json'
        metadata = json.loads(provenance.read_text(encoding='utf-8'))
        provenance.write_text(json.dumps({**metadata, 'bundle': bundle_fingerprint(markdown.parent)}), encoding='utf-8')

        dispatches = []

        class WireBackend(Backend):
            def open_session(self, resume_key, *, instructions):
                pass

            def start_turn(self, *, prompt):
                payload = json.loads(prompt)['input']
                dispatches.append(payload)
                candidate = payload['chunk']['source_text'].replace('keeps source order', '保持原顺序')
                if len(dispatches) == 1:
                    candidate = candidate.replace('$x$ ', '').replace('image-001.png', 'wrong.png')
                self.emit('message/completed', {'itemId': 'reply', 'text': json.dumps(candidate)})
                self.emit('turn/completed', {'status': 'completed'})

        class Runtime(ReadingRuntimeDouble):
            def translate_document(self, *, segments, **kwargs):
                return [{'id': segment['id'], 'text': segment['source_text']} for segment in segments]

            def check(self, *, chunks, **kwargs):
                self.calls.append([chunk['chunk_id'] for chunk in chunks])
                blocking = {} if len(chunks) == 1 else {'chunk-001': [{
                    'category': 'omission', 'source_lines': [4, 4], 'source_quote': 'keeps source order',
                    'translation_quote': 'keeps source order', 'message': '未译出保持原顺序的结论。'}]}
                return {'blocking': blocking, 'advisory': {}, 'source_issues': {}, 'coverage': self.calls[-1]}

        runtime = Runtime()
        runtime.translate = AgentReadingRuntime(lambda *, workspace, purpose, tools: WireBackend(workspace, tools=tools),
                                               lambda: {}).translate
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(3)
        ready = self.host.snapshot()['preparations']['fixture-paper']
        self.assertTrue(ready['ready'], ready)
        self.assertEqual(['context', ['chunk-001', 'chunk-002', 'chunk-003'], ['chunk-001']], runtime.calls)
        self.assertEqual(2, len(dispatches))
        feedback = dispatches[1]['feedback']
        self.assertEqual(('chunk-001', [1, 6]), (feedback['chunk_id'], feedback['source_lines']))
        self.assertEqual('未译出保持原顺序的结论。', feedback['original_issues'][0]['message'])
        self.assertIn('wrong.png', feedback['rejected_text'])
        self.assertEqual(['inline_math', 'image'], [d['category'] for d in feedback['differences']])
        document = self.host.source_document('fixture-paper')['translation']
        self.assertIn('保持原顺序', document['chunks'][0]['text'])
        self.assertIn('保持原顺序', next(segment['text'] for segment in document['segments'] if segment['sourceLines'] == [4, 4]))

    def test_three_failed_repairs_do_not_claim_ready_or_reset_the_budget(self):
        self.host.close()
        self.runtime = RepairingRuntime(always_fail=True)
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        result = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertEqual("failed", result["status"])
        self.assertFalse(result["ready"])
        blocked = self.host.reading_app.status('fixture-paper')
        self.assertEqual(3, blocked['translation_repair']['attempts'])
        self.assertEqual('exhausted', blocked['translation_repair']['disposition'])
        self.host.resume_preparation('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(3)
        self.assertFalse(self.host.reading_app.status('fixture-paper')['ready'])
        self.assertEqual(6, self.runtime.calls.count('translate'))
        self.runtime.always_fail = False
        self.host.resume_preparation("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        recovered = self.host.reading_app.status("fixture-paper")
        self.assertTrue(recovered["ready"])
        self.assertEqual(0, recovered["repair_rounds"])
        self.assertEqual(3, recovered['attempt_history'][0]['repair_rounds'])
        self.assertEqual(6, self.runtime.calls.count('check'))

    def test_advisory_and_original_defect_findings_are_saved_without_repair(self):
        class Runtime(ReadingRuntimeDouble):
            def check(self, *, chunks, **kwargs):
                return {'passed': False, 'issues': {'chunk-002': '建议删除多余空格。'},
                        'source_issues': {'chunk-003': '原文 OCR 将数字 8 写成了 B。'},
                        'coverage': [chunk['chunk_id'] for chunk in chunks]}

        runtime = Runtime()
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(3)
        result = self.host.reading_app.status('fixture-paper')
        self.assertTrue(result['ready'], result)
        self.assertEqual(['chunk-001', 'chunk-002', 'chunk-003'], result['check']['coverage'])
        self.assertEqual('format', result['check']['advisory']['chunk-002'][0]['category'])
        self.assertEqual('source_ocr', result['check']['source_issues']['chunk-003'][0]['category'])
        self.assertEqual(3, runtime.calls.count('translate'))

    def test_category_changes_stop_at_six_dispatches_and_other_chunks_are_still_repaired(self):
        class Runtime(ReadingRuntimeDouble):
            categories = ('omission', 'comparison', 'reversal', 'number', 'terminology', 'continuity', 'meaning')

            def __init__(self):
                super().__init__()
                self.repairs = []

            def translate_document(self, *, segments, **kwargs):
                return [{'id': segment['id'], 'text': segment['source_text']} for segment in segments]

            def translate(self, *, chunk, **kwargs):
                self.repairs.append(chunk['chunk_id'])
                return chunk['source_text'] + '\n\n这是一轮修订。'

            def check(self, *, chunks, **kwargs):
                blocking = {}
                for chunk in chunks:
                    key = chunk['chunk_id']
                    if key == 'chunk-001' or (key == 'chunk-002' and len(chunks) > 1):
                        quote = chunk['source_text'].strip().split('\n')[0]
                        blocking[key] = [{'category': self.categories[self.repairs.count('chunk-001')],
                            'source_lines': chunk['source_lines'], 'source_quote': quote, 'translation_quote': quote,
                            'message': '此处仍未正确转述原文细节。'}]
                return {'coverage': [chunk['chunk_id'] for chunk in chunks], 'blocking': blocking,
                        'advisory': {}, 'source_issues': {}}

        runtime = Runtime()
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(3)
        result = self.host.reading_app.status('fixture-paper')
        self.assertFalse(result['ready'])
        self.assertEqual(['chunk-001'] * 6 + ['chunk-002'], runtime.repairs)
        self.assertEqual(['chunk-001'], list(result['check']['blocking']))
        self.assertEqual('exhausted', result['translation_repairs']['chunk-001']['disposition'])
        self.assertEqual(0, result['translation_repairs']['chunk-001']['chunk_remaining'])
        document = self.host.source_document('fixture-paper')['translation']
        self.assertEqual(1, sum('这是一轮修订。' in segment['text'] for segment in document['segments']))

    def test_restart_after_second_dispatch_can_send_only_one_more_candidate(self):
        class Runtime(RepairingRuntime):
            def __init__(self):
                super().__init__(always_fail=True)
                self.second = threading.Event()
                self.release = threading.Event()
                self.feedback = []

            def translate(self, *, chunk, **kwargs):
                if kwargs['issue'] is None:
                    return super().translate(chunk=chunk, **kwargs)
                self.feedback.append(chunk.get('translation_repair'))
                if len(self.feedback) == 2:
                    self.second.set()
                    self.release.wait(5)
                    return chunk['source_text'] + '\n\n迟到的修订稿。'
                return chunk['source_text'].replace('## Runtime', '# Runtime')

            def cancel(self, source_id=None):
                self.release.set()

        runtime = Runtime()
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading('fixture-paper', request_id=uuid.uuid4().hex)
        self.assertTrue(runtime.second.wait(3))
        second = self.host.reading_app.status('fixture-paper')['translation_repair']
        self.assertEqual((2, 'dispatched'), (second['attempts'], second['disposition']))
        self.host.close()
        self.host = HostService(self.workspace, self.fixture.root / 'host', reading_runtime=runtime)
        self.assertEqual('interrupted', self.host.reading_app.status('fixture-paper')['status'])
        self.host.resume_preparation('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(3)
        status = self.host.reading_app.status('fixture-paper')
        self.assertEqual('failed', status['status'])
        self.assertEqual(3, len(runtime.feedback))
        self.assertEqual('heading_level', runtime.feedback[-1]['validation_issue']['category'])
        self.assertIn('chunk-002', status['error'])
        self.assertEqual(0, status['translation_repair']['remaining'])

    def test_host_restart_interrupts_attempt_until_explicit_resume(self):
        self.host.close()
        self.runtime = WaitingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertTrue(self.runtime.entered.wait(3))
        closing = threading.Thread(target=self.host.close)
        closing.start()
        self.runtime.release.set()
        closing.join(3)
        self.assertFalse(closing.is_alive())
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.assertEqual("interrupted", self.host.snapshot()["preparations"]["fixture-paper"]["status"])
        self.assertEqual(1, self.runtime.calls.count("context"))
        self.host.resume_preparation("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertTrue(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        self.assertEqual(1, self.runtime.calls.count("context"))

    def test_public_http_reading_operations_keep_preparation_separate(self):
        self.host.close()
        self.runtime = WaitingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        server = Server(("127.0.0.1", 0), self.host)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            path = "/library/sources/fixture-paper/open"
            connection.request("POST", path, body=json.dumps({"requestId": uuid.uuid4().hex}),
                               headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(200, response.status)
            self.assertEqual("running", json.load(response)["value"]["preparations"]["fixture-paper"]["status"])
            self.runtime.release.set()
            self.host.reading_workers["fixture-paper"].join(3)
            connection.request("GET", "/reader/window")
            prepared = json.load(connection.getresponse())["value"]
            self.assertTrue(prepared["preparations"]["fixture-paper"]["ready"])
            self.assertFalse(json.loads((self.workspace / "state.json").read_text(encoding="utf-8"))["sources"]["fixture-paper"].get("reading_started", False))
            connection.request("POST", path, body=json.dumps({"requestId": uuid.uuid4().hex}),
                               headers={"Content-Type": "application/json"})
            opened = json.load(connection.getresponse())["value"]
            self.assertTrue(opened["structureIntro"])
            self.assertIsNone(opened["current"])
            receipt = {**{k: opened["navigationCurrent"][k] for k in ("sourceId", "planId", "chunkId")}, "readingRevision": opened["readingRevision"]}
            connection.request("POST", "/reader/continue", body=json.dumps({"receipt": receipt, "beginBody": True, "requestId": uuid.uuid4().hex}), headers={"Content-Type": "application/json"})
            self.assertEqual("chunk-001", json.load(connection.getresponse())["value"]["current"]["chunkId"])
        finally:
            connection.close()
            server.shutdown()
            server.server_close()

    def test_quality_review_retries_bad_quotes_without_weakening_validation(self):
        from host.reading_runtime import AgentReadingRuntime
        from core.workspace_errors import WorkspaceError
        runtime = AgentReadingRuntime(None, None)
        chunks = [{'chunk_id': 'one', 'source_lines': [1, 1], 'source_text': 'A small flower.',
                   'translation': '一朵小花。', 'status': 'translated'}]
        def issue(quote):
            return {'coverage': ['one'], 'blocking': {}, 'advisory': {'one': [
                {'category': 'wording', 'source_quote': quote, 'translation_quote': '小花', 'message': '措辞建议'}]}}
        runtime._candidate = Mock(side_effect=[issue('wrong'), issue('small')])
        result = runtime.check(source_id='paper', chunks=chunks, context={}, glossary=[])
        self.assertEqual('small', result['advisory']['one'][0]['source_quote'])
        self.assertIn('引文', runtime._candidate.call_args.args[1]['rejected_review'])
        runtime._candidate = Mock(return_value=issue('wrong'))
        with self.assertRaises(WorkspaceError):
            runtime.check(source_id='paper', chunks=chunks, context={}, glossary=[])
        self.assertEqual(2, runtime._candidate.call_count)

    def test_resume_skips_only_verified_review_batches_and_preserves_opinions(self):
        self.runtime.check_batches = lambda chunks: [chunks[:1], chunks[1:]]
        batches = []
        def review(**kwargs):
            ids = [chunk["chunk_id"] for chunk in kwargs['chunks']]
            batches.append(ids)
            if len(batches) == 2:
                raise ReadingExternalError('review interrupted')
            return {'coverage': ids, 'blocking': {}, 'advisory': {},
                    'source_issues': {ids[0]: '原文的拼写问题'} if len(batches) == 1 else {}}
        self.runtime.check = review
        self.host.prepare_reading('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(5)
        failed = self.host.snapshot()['preparations']['fixture-paper']
        self.assertEqual('failed', failed['status'])
        self.assertEqual({'completed': 1, 'total': 2}, failed['check_batch'])
        self.host.close()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.resume_preparation('fixture-paper', request_id=uuid.uuid4().hex)
        self.host.reading_workers['fixture-paper'].join(5)
        ready = self.host.reading_app.status('fixture-paper')
        self.assertTrue(ready['ready'], ready.get('error'))
        self.assertEqual([['chunk-001'], ['chunk-002', 'chunk-003'], ['chunk-002', 'chunk-003']], batches)
        self.assertIn('chunk-001', ready['check']['source_issues'])
        self.assertNotIn('check_checkpoint', ready)
        self.assertNotIn('check_batch', ready)

    def test_check_interruption_requires_resume_without_retranslating(self):
        class InterruptedCheck(ReadingRuntimeDouble):
            def check(self, **kwargs):
                self.calls.append("check")
                if self.calls.count("check") == 1:
                    raise ReadingExternalError("check interrupted")
                return {"passed": True, "issues": {},
                        "coverage": [chunk["chunk_id"] for chunk in kwargs["chunks"]]}

        self.host.close()
        self.runtime = InterruptedCheck()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        failed = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertEqual("failed", failed["status"])
        self.assertFalse(failed["ready"])
        self.assertEqual(failed["total"], failed["completed"])
        self.host.close()
        calls = list(self.runtime.calls)
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.assertEqual(calls, self.runtime.calls)
        self.assertFalse(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        self.host.resume_preparation("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertTrue(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        self.assertEqual(calls + ["check"], self.runtime.calls)

    def test_preparation_notifies_subscribers_before_runtime_finishes(self):
        class SteppedRuntime(ReadingRuntimeDouble):
            def __init__(self):
                super().__init__()
                self.entered = threading.Event()
                self.release = threading.Event()
                self.second = threading.Event()
                self.finish = threading.Event()

            def translate(self, **kwargs):
                if not self.entered.is_set():
                    self.entered.set()
                    self.release.wait(3)
                else:
                    self.second.set()
                    self.finish.wait(3)
                return super().translate(**kwargs)

        self.host.close()
        self.runtime = SteppedRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        try:
            self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
            self.assertTrue(self.runtime.entered.wait(3))
            generation = self.host.generation
            self.runtime.release.set()
            self.assertTrue(self.runtime.second.wait(3))
            self.assertEqual(1, self.host.snapshot()["preparations"]["fixture-paper"]["completed"])
            self.assertGreater(self.host.generation, generation)
        finally:
            self.runtime.release.set()
            self.runtime.finish.set()
            self.host.reading_workers["fixture-paper"].join(3)

    def test_request_identity_and_second_writer_cannot_replace_running_attempt(self):
        self.host.close()
        self.runtime = WaitingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        request_id = uuid.uuid4().hex
        self.host.prepare_reading("fixture-paper", request_id=request_id)
        self.assertTrue(self.runtime.entered.wait(3))
        with self.assertRaises(WorkspaceError):
            self.host.prepare_reading("fixture-paper", request_id=request_id, rebuild=True)
        try:
            with self.assertRaises(WorkspaceError):
                HostService(self.workspace, self.fixture.root / "other-host", reading_runtime=ReadingRuntimeDouble())
            self.assertEqual("running", self.host.reading_app.status("fixture-paper")["status"])
        finally:
            self.runtime.release.set()
            self.host.reading_workers["fixture-paper"].join(3)

    def test_glossary_version_conflict_does_not_publish_late_translation(self):
        self.host.close()
        self.runtime = WaitingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertTrue(self.runtime.entered.wait(3))
        glossary = self.workspace / "sources/fixture-paper/reading/plans/plan-001/glossary.tsv"
        glossary.write_text(glossary.read_text(encoding="utf-8") + "new term\t新术语\n", encoding="utf-8")
        self.runtime.release.set()
        self.host.reading_workers["fixture-paper"].join(3)
        status = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertEqual("commit_conflict", status["status"])
        record = json.loads((self.workspace / "sources/fixture-paper/reading/plans/plan-001/records/chunk-001.json").read_text(encoding="utf-8"))
        self.assertIsNone(record["translation"])
        conflicts = list((self.workspace / "sources/fixture-paper/reading/conflicts").glob("*.json"))
        self.assertEqual(1, len(conflicts))
        self.assertEqual("reading_glossary_changed", json.loads(conflicts[0].read_text(encoding="utf-8"))["reason"])

    def test_reference_exclusion_cannot_hide_following_appendix(self):
        self._assert_reference_exclusion("References", "[1] Citation.")

    def test_numbered_chinese_references_preserve_following_learning_path(self):
        self._assert_reference_exclusion("10.3 参考资料", "- Citation.")

    def test_article_reference_sources_preserve_following_learning_path(self):
        self._assert_reference_exclusion("参考来源", "- Citation.")

    def _assert_reference_exclusion(self, heading, entry):
        self.host.close()
        content = self.workspace / "sources/fixture-paper/parser-bundle/content.md"
        content.write_text(f"# X\n\n## Body\nA method.\n![Architecture](images/image-001.png)\nFigure 1: Architecture.\n## {heading}\n{entry}\n## Appendix\nThe derivation.\n", encoding="utf-8")
        state_path = self.workspace / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["sources"]["fixture-paper"].update(current_plan_id=None, current_chunk_id=None)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        draft = {"chunks": [
            {"section_path": ["X", "Body"], "source_lines": [1, 6], "images": ["images/image-001.png"]},
            {"section_path": ["X", "Appendix"], "source_lines": [9, 10], "images": []}],
            "excluded_ranges": [[7, 8]], "glossary": []}
        self.runtime = PlanningRuntime(draft)
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertTrue(self.host.snapshot()["preparations"]["fixture-paper"]["ready"])
        provenance = json.loads((self.workspace / "sources/fixture-paper/reading/plans/plan-002/provenance.json").read_text(encoding="utf-8"))
        self.assertEqual([[7, 8]], provenance["excluded_ranges"])
        self.runtime.draft = {"chunks": [
            {"section_path": ["X", "Body"], "source_lines": [1, 10], "images": ["images/image-001.png"]}],
            "glossary": []}
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        rejected = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertEqual("failed", rejected["status"])
        self.assertIn("Exclude bibliography", rejected["error"])

    def test_transport_retry_budget_is_persisted_separately_from_repairs(self):
        self.host.close()
        self.runtime = TransientRuntime(2)
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        run = self.host.reading_app.status("fixture-paper")
        self.assertTrue(run["ready"])
        self.assertEqual(2, run["transport_retries"])
        self.assertEqual(0, run["repair_rounds"])

    def test_source_a_ready_while_viewing_b_keeps_b_selected(self):
        self.host.close()
        source = self.workspace / "sources/fixture-paper"
        second = self.workspace / "sources/second-paper"
        shutil.copytree(source, second)
        metadata = second / "source.yaml"
        value = json.loads(metadata.read_text(encoding="utf-8"))
        value.update(source_id="second-paper", identity="fixture:second")
        metadata.write_text(json.dumps(value), encoding="utf-8")
        state_path = self.workspace / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["sources"]["second-paper"] = dict(state["sources"]["fixture-paper"])
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.runtime = WaitingRuntime()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertTrue(self.runtime.entered.wait(3))
        self.host.core.core.switch_source("second-paper")
        self.assertEqual("second-paper", self.host.snapshot()["source"]["sourceId"])
        self.runtime.release.set()
        self.host.reading_workers["fixture-paper"].join(3)
        snapshot = self.host.snapshot()
        self.assertTrue(snapshot["preparations"]["fixture-paper"]["ready"])
        self.assertEqual("second-paper", snapshot["source"]["sourceId"])


class Stage4NavigationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = reading_fixture.ReadingFixture()
        self.fixture.setUp()
        self.workspace = self.fixture._workspace()[0]
        self.runtime = ReadingRuntimeDouble()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.host.open_prepared_reading("fixture-paper", request_id=uuid.uuid4().hex)
        enter_body(self.host)

    def tearDown(self):
        self.host.close()
        self.fixture.tearDown()

    def receipt(self):
        view = self.host.snapshot()
        return {"sourceId": view["current"]["sourceId"], "planId": view["current"]["planId"],
                "chunkId": view["current"]["chunkId"], "readingRevision": view["readingRevision"]}

    def rebuild_draft(self):
        plan_path = self.workspace / "sources/fixture-paper/reading/plans/plan-001/chunks.jsonl"
        chunks = [json.loads(line) for line in plan_path.read_text(encoding="utf-8").splitlines()]
        return {"chunks": [{key: chunk[key] for key in ("section_path", "source_lines", "images")}
                           for chunk in chunks], "glossary": [["alias address", "别名地址"]]}

    def test_rebuild_keeps_old_reading_then_requires_versioned_activation(self):
        self.host.continue_cached({"receipt": self.receipt(), "requestId": uuid.uuid4().hex})
        old = self.host.snapshot()
        old_record = (self.workspace / "sources/fixture-paper/reading/plans/plan-001/records/chunk-001.json").read_bytes()
        candidate_runtime = PlanningRuntime(self.rebuild_draft())
        self.host.reading_app.runtime = candidate_runtime
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        preparation = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertTrue(preparation["ready"], preparation)
        self.assertTrue(preparation["candidate"])
        self.assertEqual("plan-002", preparation["plan_id"])
        self.assertEqual("chunk-002", self.host.snapshot()["current"]["chunkId"])
        reopened = self.host.open_prepared_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertEqual("plan-001", reopened["current"]["planId"])
        self.assertEqual("chunk-002", reopened["current"]["chunkId"])
        self.assertEqual(old_record, (self.workspace / "sources/fixture-paper/reading/plans/plan-001/records/chunk-001.json").read_bytes())
        self.assertNotIn('translate', candidate_runtime.calls)
        stale_revision = old["readingRevision"]
        self.host.continue_cached({"receipt": self.receipt(), "requestId": uuid.uuid4().hex})
        with self.assertRaises(WorkspaceError):
            self.host.activate_reading_candidate("fixture-paper", {"planId": "plan-002",
                "readingRevision": stale_revision, "requestId": uuid.uuid4().hex})
        revision = self.host.snapshot()["readingRevision"]
        request_id = uuid.uuid4().hex
        activated = self.host.activate_reading_candidate("fixture-paper", {"planId": "plan-002",
            "readingRevision": revision, "requestId": request_id})
        self.assertEqual("chunk-001", activated["navigationCurrent"]["chunkId"])
        self.assertEqual("plan-002", activated["navigationCurrent"]["planId"])
        again = self.host.activate_reading_candidate("fixture-paper", {"planId": "plan-002",
            "readingRevision": revision, "requestId": request_id})
        self.assertEqual(activated["readingOperation"], again["readingOperation"])
        with self.assertRaises(WorkspaceError):
            self.host.activate_reading_candidate("fixture-paper", {"planId": "plan-001",
                "readingRevision": revision, "requestId": request_id})
        self.assertEqual(old_record, (self.workspace / "sources/fixture-paper/reading/plans/plan-001/records/chunk-001.json").read_bytes())
        content = self.workspace / "sources/fixture-paper/parser-bundle/content.md"
        content.write_text(content.read_text(encoding="utf-8") + "\nVersion two.\n", encoding="utf-8")
        self.assertIn("旧版原文", self.host.snapshot()["readingUnavailable"])
        with self.assertRaises(WorkspaceError):
            self.host.continue_cached({"receipt": {"sourceId": "fixture-paper", "planId": "plan-002",
                "chunkId": "chunk-001", "readingRevision": self.host.snapshot()["readingRevision"]},
                "requestId": uuid.uuid4().hex})
        historical = self.host.core.reference({"sourceId": "fixture-paper", "planId": "plan-001", "chunkId": "chunk-001"})
        self.assertIn("alias address", historical["sourceMarkdown"])
        self.assertNotIn("Version two", historical["sourceMarkdown"])
        if historical["images"]:
            self.assertIn("historical-assets", historical["images"][0]["src"])
        archive = self.workspace / "sources/fixture-paper/reading/bundles"
        shutil.rmtree(next(archive.iterdir()))
        with self.assertRaisesRegex(ValueError, "原版本引用不可定位"):
            self.host.core.reference({"sourceId": "fixture-paper", "planId": "plan-001", "chunkId": "chunk-001"})

    def test_failed_candidate_does_not_block_selected_plan(self):
        runtime = PlanningRuntime({"chunks": [], "glossary": []})
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        self.assertEqual("failed", self.host.snapshot()["preparations"]["fixture-paper"]["status"])
        opened = self.host.library_read("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertEqual("plan-001", opened["current"]["planId"])
        self.assertEqual("chunk-001", opened["current"]["chunkId"])

    def test_cancelled_candidate_cannot_write_late_or_move_old_cursor(self):
        class BlockingPlanRuntime(PlanningRuntime):
            def __init__(self, draft):
                super().__init__(draft)
                self.entered = threading.Event()
                self.release = threading.Event()

            def plan(self, **kwargs):
                self.entered.set()
                self.release.wait(3)
                return super().plan(**kwargs)

        runtime = BlockingPlanRuntime(self.rebuild_draft())
        self.host.reading_app.runtime = runtime
        before = self.host.snapshot()
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.assertTrue(runtime.entered.wait(3))
        self.host.cancel_preparation("fixture-paper")
        runtime.release.set()
        self.host.reading_workers["fixture-paper"].join(3)
        after = self.host.snapshot()
        self.assertEqual(before["current"]["chunkId"], after["current"]["chunkId"])
        self.assertEqual(before["current"]["planId"], after["current"]["planId"])
        self.assertEqual("cancelled", after["preparations"]["fixture-paper"]["status"])
        candidate = self.workspace / 'sources/fixture-paper/reading/plans/plan-002'
        self.assertFalse(candidate.exists())

    def test_explicit_candidate_glossary_revision_retranslates_affected_only(self):
        runtime = PlanningRuntime(self.rebuild_draft())
        self.host.reading_app.runtime = runtime
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        ready = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertTrue(ready["ready"])
        plan_root = self.workspace / "sources/fixture-paper/reading/plans/plan-002"
        unaffected = (plan_root / "records/chunk-003.json").read_bytes()
        old_asset = (self.workspace / "sources/fixture-paper/reading/plans/plan-001/records/chunk-001.json").read_bytes()
        before_translations = runtime.calls.count("translate")
        self.host.revise_candidate_glossary("fixture-paper", {"planId": "plan-002",
            "expectedGlossaryRevision": ready["glossary_revision"],
            "terms": [{"source": "alias address", "translation": "地址别名"}],
            "requestId": uuid.uuid4().hex})
        self.host.reading_workers["fixture-paper"].join(3)
        revised = self.host.snapshot()["preparations"]["fixture-paper"]
        self.assertTrue(revised["ready"], revised)
        self.assertEqual(before_translations + 2, runtime.calls.count("translate"))
        self.assertEqual(unaffected, (plan_root / "records/chunk-003.json").read_bytes())
        self.assertEqual(old_asset, (self.workspace / "sources/fixture-paper/reading/plans/plan-001/records/chunk-001.json").read_bytes())
        with self.assertRaises(WorkspaceError):
            self.host.revise_candidate_glossary("fixture-paper", {"planId": "plan-002",
                "expectedGlossaryRevision": ready["glossary_revision"], "terms": [],
                "requestId": uuid.uuid4().hex})

    def test_one_continue_per_version_and_replay_returns_original_result(self):
        first = self.receipt()
        request = uuid.uuid4().hex
        result = self.host.continue_cached({"receipt": first, "requestId": request})
        self.assertEqual("chunk-002", result["current"]["chunkId"])
        self.assertEqual("chunk-002", result["readingOperation"]["chunk_id"])
        repeated = self.host.continue_cached({"receipt": first, "requestId": request})
        self.assertEqual(result["readingOperation"], repeated["readingOperation"])
        with self.assertRaises(WorkspaceError):
            self.host.continue_cached({"receipt": first, "requestId": uuid.uuid4().hex})
        with self.assertRaises(WorkspaceError):
            self.host.continue_cached({"receipt": {**first, "chunkId": "chunk-002"}, "requestId": request})
        self.assertEqual(3, self.runtime.calls.count("translate"))

    def test_restart_can_query_and_replay_committed_continue(self):
        first = self.receipt()
        request = uuid.uuid4().hex
        committed = self.host.continue_cached({"receipt": first, "requestId": request})["readingOperation"]
        self.host.close()
        self.host = HostService(self.workspace, self.fixture.root / "host", reading_runtime=self.runtime)
        self.assertEqual(committed, self.host.reading_request_result(request))
        replay = self.host.continue_cached({"receipt": first, "requestId": request})
        self.assertEqual(committed, replay["readingOperation"])
        self.assertEqual("chunk-002", replay["current"]["chunkId"])
        self.assertEqual(3, self.runtime.calls.count("translate"))

    def test_last_chunk_needs_finish_then_reread_invalidates_old_receipt(self):
        self.host.continue_cached({"receipt": self.receipt(), "requestId": uuid.uuid4().hex})
        self.host.continue_cached({"receipt": self.receipt(), "requestId": uuid.uuid4().hex})
        last = self.receipt()
        with self.assertRaises(WorkspaceError):
            self.host.continue_cached({"receipt": last, "requestId": uuid.uuid4().hex})
        self.assertEqual("reading", self.host.snapshot()["status"])
        finished = self.host.finish_reading({"receipt": last, "requestId": uuid.uuid4().hex})
        self.assertEqual("completed", finished["status"])
        self.assertIsNone(finished["current"])
        self.host.open_prepared_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.assertEqual("completed", self.host.snapshot()["status"])
        rereread = self.host.reread_reading({"receipt": {"sourceId": "fixture-paper", "planId": "plan-001",
            "chunkId": None, "readingRevision": self.host.snapshot()["readingRevision"]}, "requestId": uuid.uuid4().hex})
        self.assertTrue(rereread["structureIntro"])
        self.assertIsNone(rereread["current"])
        self.assertEqual("chunk-001", rereread["navigationCurrent"]["chunkId"])
        with self.assertRaises(WorkspaceError):
            self.host.continue_cached({"receipt": {**last, "chunkId": "chunk-001"}, "requestId": uuid.uuid4().hex})
        self.assertEqual(3, self.runtime.calls.count("translate"))

    def test_review_only_allows_prior_chunks_and_never_changes_cursor(self):
        with self.assertRaises(WorkspaceError):
            self.host.review_chunk("fixture-paper", "plan-001", "chunk-003")
        self.host.continue_cached({"receipt": self.receipt(), "requestId": uuid.uuid4().hex})
        before = self.host.snapshot()
        reviewed = self.host.review_chunk("fixture-paper", "plan-001", "chunk-001")
        self.assertEqual("chunk-001", reviewed["reviewChunk"]["chunkId"])
        self.assertEqual(before["readingRevision"], reviewed["readingRevision"])
        self.assertEqual("chunk-002", self.host.snapshot()["current"]["chunkId"])
        with self.assertRaises(WorkspaceError):
            self.host.review_chunk("fixture-paper", "plan-001", "chunk-003")


class QuestionRuntime:
    def __init__(self, workspace, **kwargs):
        self.workspace = workspace
        self.events = queue.Queue()
        self.prompts = []
        self.closed = False

    def open_session(self, resume_key, *, instructions, skills=()):
        return "question-thread"

    def start_turn(self, *, prompt, skills=()):
        self.prompts.append(prompt)
        if "记下来" in prompt:
            bundle = json.loads(prompt.split('[Bound Source discussion scope]: ', 1)[1])['bundle']
            self.events.put({'id': 42, 'method': 'tool/call', 'params': {'tool': 'focus', 'arguments': {
                'action': 'source_note', 'arguments': json.dumps({'content': '第 1 段说明别名地址。',
                    'kind': 'conclusion', 'origin': 'dialogue', 'evidence_role': 'explanation',
                    'anchor': {'sourceId': 'fixture-paper', 'bundle': bundle,
                               'sourceLines': [4, 4], 'quote': 'alias address'}})}}})
        else:
            self.events.put({'method': 'message/completed', 'params': {'itemId': uuid.uuid4().hex,
                'text': '解释仅针对引用的段落。'}})
            self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})

    def send(self, message):
        self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})

    def close(self):
        self.closed = True


class Stage4DiscussionIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = reading_fixture.ReadingFixture()
        self.fixture.setUp()
        self.workspace = self.fixture._workspace()[0]
        self.question_runtimes = []

        def factory(workspace, **kwargs):
            runtime = QuestionRuntime(workspace, **kwargs)
            self.question_runtimes.append(runtime)
            return runtime

        self.host = HostService(self.workspace, self.fixture.root / "host", backend_factory=factory,
                                reading_runtime=ReadingRuntimeDouble())
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex)
        self.host.reading_workers["fixture-paper"].join(3)
        self.host.open_prepared_reading("fixture-paper", request_id=uuid.uuid4().hex)
        enter_body(self.host)

    def tearDown(self):
        self.host.close()
        self.fixture.tearDown()

    def receipt(self):
        current = self.host.snapshot()["current"]
        return {"sourceId": current["sourceId"], "planId": current["planId"], "chunkId": current["chunkId"],
                "readingRevision": self.host.snapshot()["readingRevision"]}

    def test_review_question_keeps_original_reference_and_notes_survive_reread(self):
        first = self.receipt()
        self.host.continue_cached({"receipt": first, "requestId": uuid.uuid4().hex})
        reviewed = self.host.review_chunk("fixture-paper", "plan-001", "chunk-001")["reviewChunk"]
        self.assertEqual("chunk-001", reviewed["chunkId"])
        before = self.host.snapshot()["readingRevision"]
        self.host.start({"requestId": uuid.uuid4().hex, "sourceId": "fixture-paper",
            "receipt": first, "content": "解释这个例子"})
        self.host.worker.join(3)
        window = self.host.snapshot()
        self.assertEqual(before, window["readingRevision"])
        self.assertEqual("chunk-002", window["current"]["chunkId"])
        self.assertEqual("chunk-001", window["conversation"][-1]["reference"]["chunkId"])
        self.assertIn("alias address", self.question_runtimes[-1].prompts[0])
        self.host.start({"requestId": uuid.uuid4().hex, "sourceId": "fixture-paper",
            "receipt": first, "content": "记下来"})
        self.host.worker.join(3)
        note = self.host.snapshot()["sourceNotes"][0]
        self.assertEqual("fixture-paper", note["sourceId"])
        self.assertEqual("chunk-002", self.host.snapshot()["current"]["chunkId"])
        reread = self.host.reread_reading({"receipt": self.receipt(), "requestId": uuid.uuid4().hex})
        self.assertTrue(reread["structureIntro"])
        self.assertEqual("chunk-001", reread["navigationCurrent"]["chunkId"])
        self.assertEqual(note["noteId"], reread["sourceNotes"][0]["noteId"])
        changed = self.host.source_note_change("fixture-paper", note["noteId"],
            {"expectedRevision": note["revision"], "requestId": uuid.uuid4().hex,
             "content": "已更正"}, "edit")
        self.assertEqual("已更正", changed["sourceNotes"][0]["content"])
        plan = self.workspace / "sources/fixture-paper/reading/plans/plan-001/chunks.jsonl"
        chunks = [json.loads(line) for line in plan.read_text(encoding="utf-8").splitlines()]
        draft = {"chunks": [{key: chunk[key] for key in ("section_path", "source_lines", "images")}
                            for chunk in chunks], "glossary": []}
        self.host.reading_app.runtime = PlanningRuntime(draft)
        self.host.prepare_reading("fixture-paper", request_id=uuid.uuid4().hex, rebuild=True)
        self.host.reading_workers["fixture-paper"].join(3)
        candidate = self.host.snapshot()["preparations"]["fixture-paper"]
        self.host.activate_reading_candidate("fixture-paper", {"planId": candidate["plan_id"],
            "readingRevision": self.host.snapshot()["readingRevision"], "requestId": uuid.uuid4().hex})
        self.assertEqual(note["noteId"], self.host.snapshot()["sourceNotes"][0]["noteId"])
        content = self.workspace / "sources/fixture-paper/parser-bundle/content.md"
        content.write_text(content.read_text(encoding="utf-8").replace("alias address", "renamed address")
                           + "\nNew version.\n", encoding="utf-8")
        factory = self.host.backend_factory
        self.host.close()
        self.host = HostService(self.workspace, self.fixture.root / "host", backend_factory=factory,
                                reading_runtime=PlanningRuntime(draft))
        self.assertEqual("historical", self.host.snapshot()["sourceNotes"][0]["referenceStatus"])
        question_id = uuid.uuid4().hex
        self.host.start({"requestId": question_id, "sourceId": "fixture-paper",
                         "receipt": first, "content": "回看旧版例子"})
        self.host.worker.join(3)
        scope = self.host.state["requests"][question_id]["discussion"]
        self.assertNotEqual(self.host.source_notes.bundle_version("fixture-paper"), scope["bundle"])
        old_hits = self.host.discussion_app.candidate(scope, "search", {"query": "alias address"})
        self.assertTrue(old_hits["matches"])
        original = self.host.discussion_app.candidate(scope, "read_range", {"start": 4, "end": 4})
        self.assertIn("alias address", original["source_text"])
        new_hits = self.host.discussion_app.candidate(scope, "search", {"query": "renamed"})
        self.assertFalse(new_hits["matches"])


if __name__ == "__main__":
    unittest.main()
