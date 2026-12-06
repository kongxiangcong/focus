"""Read-only visual requests through the normal host and snapshot interfaces."""
import json
import os
import queue
import threading
import time
import unittest
from unittest.mock import patch

from reading_fixture import ReadingFixture
from workspace_fixture import HostService
from core.article_blog import bundle_fingerprint


class ChunkVisualTests(ReadingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.workspace, source, plan = self._workspace()
        paper = source / 'parser-bundle' / 'content.md'
        markdown = paper.read_text().replace('The alias address keeps source order.', 'We adopt the second nonlinearity after the addition.')
        lines = markdown.splitlines()
        lines[6:10] = ['', 'Condition: ImageNet validation', '| Model | Top-1 (%) |', '| --- | --- |', '| A | １,２３４.５０ |']
        paper.write_text('\n'.join(lines) + '\n')
        chunks_file = plan / 'chunks.jsonl'
        chunks = [json.loads(line) for line in chunks_file.read_text().splitlines()]
        chunks[1]['source_lines'] = [7, 11]
        chunks[2]['source_lines'] = [12, 13]
        chunks_file.write_text(''.join(json.dumps(c) + '\n' for c in chunks))
        provenance = plan / 'provenance.json'
        provenance.write_text(json.dumps(dict(json.loads(provenance.read_text()), bundle=bundle_fingerprint(paper.parent))))
        for path in (plan / 'records').glob('*.json'):
            path.write_text(json.dumps(dict(json.loads(path.read_text()), translation='已完成译文')))
        self.seal_preparation(self.workspace)
        self.ready = threading.Event()
        self.events = queue.Queue()
        self.prompts = []
        self.open_host()
        view = self.host.snapshot()
        chunk = view['navigationCurrent']
        self.view = self.host.continue_cached(dict(beginBody=True, requestId='start-reading', receipt={
            **chunk, 'readingRevision': view['readingRevision']}))

    def open_host(self):
        with patch.dict(os.environ):
            os.environ.pop('FOCUS_ANSWER_VISUALS', None)
            self.host = HostService(self.workspace, self.root / 'host', backend_factory=self.factory)

    def factory(self, *args, **kwargs):
        owner = self
        class Candidate:
            closed = False
            events = owner.events
            def open_session(self, *args, **kwargs): pass
            def start_turn(self, *, prompt, **kwargs):
                owner.prompts.append(json.loads(prompt))
                owner.ready.set()
            def send(self, *args):
                self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})
            def close(self): self.closed = True
            def interrupt(self): self.close()
        return Candidate()

    def submit(self):
        evidence = next(e for e in self.prompts[-1]['evidence'] if 'after the addition' in e['quote'])
        flow = dict(type='flow', id='he', title='加法与第二个非线性操作的顺序', arrowMeaning='箭头由先执行的操作指向后执行的操作；after 表示目标在来源之后执行。',
            nodes=[dict(id='a', label='addition'), dict(id='b', label='second nonlinearity')],
            edges=[{'from': 'a', 'to': 'b', 'relation': 'after', 'evidenceId': evidence['evidenceId']}])
        self.events.put({'id': 2, 'method': 'tool/call', 'params': {'tool': 'submit_answer_visual',
            'arguments': {'schemaVersion': 1, 'blocks': [flow]}}})
        deadline = time.monotonic() + 4
        while self.host.visual_tasks.active and time.monotonic() < deadline:
            time.sleep(.01)

    def test_visual_is_scoped_to_completed_chunk_and_survives_reopening_without_advancing(self):
        chunk = self.view['current']
        request = dict(planId=chunk['planId'], chunkId=chunk['chunkId'], readingVersion=self.view['readingVersion'],
                       answerRevision=chunk['answerRevision'])
        before = (self.workspace / 'state.json').read_bytes()
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertTrue(self.ready.wait(3))
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertNotIn('visual', self.host.snapshot()['current'])
        self.assertEqual('已完成译文', self.prompts[0]['answer'])
        self.assertNotIn('Top-1', str(self.prompts[0]))
        self.submit()
        self.assertEqual('he', self.host.snapshot()['current']['visual']['blocks'][0]['id'])
        self.host.close()
        self.open_host()
        restored = self.host.snapshot()['timeline'][0]['chunk']
        self.assertEqual('he', restored['visual']['blocks'][0]['id'])
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertEqual(1, len(self.prompts))
        self.assertEqual(before, (self.workspace / 'state.json').read_bytes())
        self.host.close()
        with patch.dict('os.environ', {'FOCUS_ANSWER_VISUALS': '0'}):
            self.host = HostService(self.workspace, self.root / 'host', backend_factory=self.factory)
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertNotIn('visual', self.host.snapshot()['current'])
        self.assertEqual(1, len(self.prompts))

    def test_next_validates_bundle_once_and_detects_changes_on_next_request(self):
        from core import reading_workspace

        def advance(view, request_id):
            return self.host.continue_cached(dict(requestId=request_id, receipt={
                **view['current'], 'readingRevision': view['readingRevision']}))

        with patch.object(reading_workspace, 'MARKDOWN_IMAGE_RE', wraps=reading_workspace.MARKDOWN_IMAGE_RE) as images:
            with patch.object(self.host, '_start_progress'):
                second = advance(self.view, 'first-advance')
            self.assertEqual(1, images.finditer.call_count)
        self.assertEqual(2, second['current']['index'])
        validation = self.workspace / 'sources' / second['current']['sourceId'] / 'parser-bundle' / 'validation.json'
        validation.write_text('{"ok": false}', encoding='utf-8')
        with self.assertRaises(reading_workspace.WorkspaceError):
            advance(second, 'second-advance')
        state = json.loads((self.workspace / 'state.json').read_text(encoding='utf-8'))
        self.assertEqual(second['readingRevision'], state['reading_revision'])

    def test_write_failure_keeps_the_reading_cursor_body_and_controls_available(self):
        chunk = self.view['current']
        before = (self.workspace / 'state.json').read_bytes()
        self.host.request_chunk_visual(chunk['sourceId'], dict(planId=chunk['planId'], chunkId=chunk['chunkId'],
            readingVersion=1, answerRevision=chunk['answerRevision']))
        self.assertTrue(self.ready.wait(3))
        with patch('host.service.write_document', side_effect=OSError):
            self.submit()
        self.assertEqual('storage', self.host.visual_tasks.recent[-1]['reason'])
        self.assertEqual(chunk, self.host.snapshot()['current'])
        self.assertEqual(before, (self.workspace / 'state.json').read_bytes())

    def test_same_selection_can_retry_after_failed_write(self):
        chunk = self.view['current']
        request = dict(planId=chunk['planId'], chunkId=chunk['chunkId'], readingVersion=1, answerRevision=chunk['answerRevision'])
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertTrue(self.ready.wait(3))
        with patch('host.service.write_document', side_effect=OSError):
            self.submit()
        self.ready.clear()
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertTrue(self.ready.wait(1))
        self.submit()
        self.assertEqual('he', self.host.snapshot()['current']['visual']['blocks'][0]['id'])

    def test_same_selection_gets_only_one_retry_after_repeated_timeouts(self):
        chunk = self.view['current']
        request = dict(planId=chunk['planId'], chunkId=chunk['chunkId'], readingVersion=1, answerRevision=chunk['answerRevision'])
        with patch.object(self.host.visual_tasks.turns, 'run_submission', side_effect=TimeoutError) as call:
            for _ in range(4):
                self.host.request_chunk_visual(chunk['sourceId'], request)
                deadline = time.monotonic() + 3
                while self.host.visual_tasks.active and time.monotonic() < deadline:
                    time.sleep(.01)
            self.assertEqual(2, call.call_count)

    def test_pending_generation_is_discarded_after_advancing_and_can_be_requested_for_history(self):
        chunk = self.view['current']
        request = dict(planId=chunk['planId'], chunkId=chunk['chunkId'], readingVersion=1, answerRevision=chunk['answerRevision'])
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertTrue(self.ready.wait(3))
        advanced = self.host.continue_cached(dict(requestId='advance-once', receipt={**chunk, 'readingRevision': self.view['readingRevision']}))
        self.submit()
        self.assertEqual('scope', self.host.visual_tasks.recent[-1]['reason'])
        self.assertNotIn('visual', self.host.snapshot()['history'][0])
        self.ready.clear()
        self.host.request_chunk_visual(chunk['sourceId'], request)
        self.assertTrue(self.ready.wait(3))
        self.submit()
        restored = self.host.snapshot()
        self.assertEqual(advanced['readingRevision'], restored['readingRevision'])
        self.assertEqual('he', restored['history'][0]['visual']['blocks'][0]['id'])
        self.assertNotIn('visual', restored['current'])

    def test_reading_table_retains_exact_unit_decimal_and_cited_row(self):
        from test_answer_visual import POINT, chart
        advanced = self.host.continue_cached(dict(requestId='open-table', receipt={
            **self.view['current'], 'readingRevision': self.view['readingRevision']}))
        for worker in list(self.host.progress_workers.values()):
            worker.join(5)
            self.assertFalse(worker.is_alive())
        chunk = advanced['current']
        before = (self.workspace / 'state.json').read_bytes()
        self.host.request_chunk_visual(chunk['sourceId'], dict(planId=chunk['planId'], chunkId=chunk['chunkId'],
            readingVersion=1, answerRevision=chunk['answerRevision']))
        self.assertTrue(self.ready.wait(3))
        row = next(e for e in self.prompts[-1]['evidence'] if e['quote'].startswith('| A |'))
        self.assertNotIn('nonlinearity', str(self.prompts[-1]['evidence']))
        self.events.put({'id': 3, 'method': 'tool/call', 'params': {'tool': 'submit_answer_visual',
            'arguments': chart([dict(POINT, evidenceId=row['evidenceId'])])}})
        deadline = time.monotonic() + 4
        while self.host.visual_tasks.active and time.monotonic() < deadline:
            time.sleep(.01)
        restored = self.host.snapshot()['current']
        point = restored['visual']['blocks'][0]['series'][0]['points'][0]
        self.assertEqual(('1234.50', '%'), (point['value'], point['unit']))
        self.assertEqual({'line': 11, 'quote': '| A | １,２３４.５０ |'}, restored['visualEvidence'][point['evidenceId']])
        self.assertEqual(before, (self.workspace / 'state.json').read_bytes())

    def test_switching_versions_restores_only_the_matching_passage(self):
        from test_stage4_reading import PlanningRuntime, Stage4NavigationTests
        chunk = self.view['current']
        source = chunk['sourceId']
        request = dict(planId=chunk['planId'], chunkId=chunk['chunkId'], readingVersion=1, answerRevision=chunk['answerRevision'])
        self.host.request_chunk_visual(source, request)
        self.assertTrue(self.ready.wait(3))
        self.submit()
        self.host.reading_app.runtime = PlanningRuntime(Stage4NavigationTests.rebuild_draft(self))
        self.host.reset_source_reading(source, dict(requestId='new-visual-round', confirmed=True))
        self.host.reading_workers[source].join(4)
        second = self.host.snapshot()
        self.assertEqual(2, second['readingVersion'])
        self.assertFalse(any('visual' in c for c in second['history'] + [second['current'] or {}]))
        self.host.request_chunk_visual(source, request)
        self.assertEqual(1, len(self.prompts))
        first = self.host.switch_reading_version(source, 1)
        self.assertEqual('he', first['current']['visual']['blocks'][0]['id'])

    def tearDown(self):
        self.host.close()
        super().tearDown()
