"""Host discussion exercises the public snapshot/start boundary with real Core."""
import json
import queue
import shutil
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import reading_fixture
from core.source_library import SourceLibrary
from core.reading_workspace import _read_document, _write_document
from core.reading_workspace import WorkspaceError
from workspace_fixture import HostService
from host.core_bridge import TOOL


class CandidateRuntime:
    def __init__(self, workspace, *, paused=False, **kwargs):
        self.events = queue.Queue()
        self.closed = False
        self.replies = []
        self.paused = paused
        self.prompt = ""

    def open_session(self, resume_key, *, instructions, skills=()):
        self.instructions = instructions
        return "discussion-thread"

    def start_turn(self, *, prompt, skills=()):
        self.prompt = prompt
        if not self.paused:
            self.release()

    def release(self):
        # A real model can only select actions advertised by the backend schema.
        if 'source_note' not in TOOL['inputSchema']['properties']['action']['enum']:
            self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})
            return
        self.events.put({'id': 42, 'method': 'tool/call', 'params': {'tool': 'focus', 'arguments': {
            'action': 'source_note', 'arguments': json.dumps({'content': 'An example and conclusion.',
                'kind': 'conclusion', 'origin': 'dialogue', 'evidence_role': 'explanation'})}}})

    def send(self, message):
        self.replies.append(message)
        self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})

    def close(self):
        self.closed = True

    def interrupt(self):
        self.events.put({'method': 'turn/completed', 'params': {'status': 'interrupted'}})


class DiscussionTests(unittest.TestCase):
    def test_qualified_explicit_note_request_and_negation(self):
        for content, expected in [
            ('请保存为一条简短笔记', True),
            ('帮我记一下这个结论', True), ('记一下', True), ('帮我记录一下这个例子', True),
            ('不要保存为一条简短笔记', False), ('不要记一下，只解释', False),
            ('先不记一下', False), ('别把这个结论记一下', False),
            ('只解释这条笔记', False), ('我记得这个结论', False),
        ]:
            with self.subTest(content=content):
                scope = self.host.discussion_app.bind(source_id='fixture-paper', request_id='note-intent-test', content=content)
                self.assertEqual(expected, scope['saveIntent'])
    def setUp(self):
        self.fixture = reading_fixture.ReadingFixture()
        self.fixture.setUp()
        self.workspace = self.fixture._workspace()[0]
        old = self.workspace / 'sources' / 'fixture-paper'
        other = self.workspace / 'sources' / 'fixture-b-paper'
        shutil.copytree(old, other)
        source = _read_document(other / 'source.yaml')
        source.update(source_id='fixture-b-paper', title='Fixture B', identity='fixture:b')
        _write_document(other / 'source.yaml', source)
        state_path = self.workspace / 'state.json'
        state = _read_document(state_path)
        state['sources']['fixture-b-paper'] = {'current_plan_id': None, 'current_chunk_id': None}
        _write_document(state_path, state)
        SourceLibrary(self.workspace).unselect_plan('fixture-paper')
        self.runtime = None
        self.runtime_ready = threading.Event()
        self.pause_runtime = False

        def factory(workspace, **kwargs):
            self.runtime = CandidateRuntime(workspace, paused=self.pause_runtime, **kwargs)
            self.runtime_ready.set()
            return self.runtime

        self.host = HostService(self.workspace, self.fixture.root / 'host', backend_factory=factory)

    def tearDown(self):
        self.host.close()
        self.fixture.tearDown()

    def test_switch_does_not_project_the_previous_source_or_other_discussions(self):
        selected = self.host.select_discussion_source('fixture-paper')
        receipt = {'sourceId': 'fixture-paper', 'planId': 'plan-001', 'chunkId': 'chunk-001'}
        self.host.state['timeline'].append({'kind': 'reading', 'eventId': 'old-reading',
            'receipt': receipt, 'discussionId': selected['discussionId']})
        state_path = self.workspace / 'state.json'
        original = state_path.read_bytes()
        with patch.object(self.host.core, 'window', side_effect=AssertionError('unrelated reading window')), \
             patch.object(self.host.core, 'reference', side_effect=AssertionError('invisible reference')):
            other = self.host.select_discussion_source('fixture-b-paper')
        self.assertEqual('fixture-b-paper', other['source']['sourceId'])
        self.assertEqual([], other['timeline'])
        self.assertEqual([], other['unavailableReferences'])
        self.assertEqual(original, state_path.read_bytes())
        self.assertEqual(receipt, self.host.state['timeline'][0]['receipt'])
        # An unavailable receipt belongs to its original discussion and is
        # still reported when its owner is selected.
        with patch.object(self.host.core, 'reference', side_effect=ValueError) as resolve:
            returned = self.host.select_discussion_source('fixture-paper')
            resolve.assert_called_once_with(receipt)
        self.assertEqual('chunk-001', returned['unavailableReferences'][0]['chunkId'])
        self.assertEqual(original, state_path.read_bytes())

    def test_stale_close_reading_restore_keeps_the_selected_source(self):
        self.host.select_discussion_source('fixture-paper')
        selected = self.host.select_discussion_source('fixture-b-paper')
        with self.assertRaises(WorkspaceError) as stale:
            self.host.library_read('fixture-paper', request_id='stale-close-reading-restore', restore=True)
        self.assertEqual('cursor_changed', stale.exception.error_id)
        self.assertEqual(selected['source'], self.host.snapshot()['source'])
        self.assertEqual(selected['preparations'], self.host.snapshot()['preparations'])

    def test_late_workbench_selection_cannot_change_newer_discussion(self):
        workbench = {'workbenchId': 'workbench-test-001'}
        selected = self.host.select_discussion_source(
            'fixture-b-paper', selection={**workbench, 'generation': 2})
        with self.assertRaises(WorkspaceError) as stale:
            self.host.select_discussion_source(
                'fixture-paper', selection={**workbench, 'generation': 1})
        self.assertEqual('cursor_changed', stale.exception.error_id)
        self.assertEqual(selected['source'], self.host.snapshot()['source'])
        self.host.start({'requestId': 'question-after-select', 'sourceId': 'fixture-b-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': 'Explain the method.'})
        self.host.worker.join(3)
        self.assertEqual('Explain the method.', self.host.snapshot()['conversation'][0]['content'])

    def test_failed_chat_remains_in_tasks_after_another_source_succeeds(self):
        self.pause_runtime = True
        a = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'question-a-fails', 'sourceId': 'fixture-paper',
                         'sessionId': a['sessionId'], 'receipt': None, 'content': 'Explain A.'})
        self.assertTrue(self.runtime_ready.wait(3))
        self.runtime.events.put({'method': 'turn/completed', 'params': {'status': 'failed', 'error': 'A failed.'}})
        self.host.worker.join(3)
        failed, = [item for item in self.host.snapshot()['workItems'] if item['kind'] == 'chat']

        self.pause_runtime = False
        b = self.host.select_discussion_source('fixture-b-paper')
        self.host.start({'requestId': 'question-b-passes', 'sourceId': 'fixture-b-paper',
                         'sessionId': b['sessionId'], 'receipt': None, 'content': 'Explain B.'})
        self.host.worker.join(3)
        window = self.host.snapshot()
        self.assertIsNone(window['agent']['run'])
        self.assertEqual([failed], [item for item in window['workItems'] if item['kind'] == 'chat'])
        self.assertEqual('fixture-paper', failed['sourceId'])
        self.assertEqual('A failed.', self.host.execution_log(failed['targetId'])['error'])

        self.host.close()
        self.host = HostService(self.workspace, self.fixture.root / 'host', backend_factory=CandidateRuntime)
        window = self.host.snapshot()
        self.assertEqual([failed], [item for item in window['workItems'] if item['kind'] == 'chat'])
        self.host.clear_finished_statuses('clear-failed-chat', window['clearableStatusTokens'])
        self.assertTrue(next(item for item in self.host.snapshot()['workItems'] if item['id'] == failed['id'])['dismissed'])
        self.assertEqual('A failed.', self.host.execution_log(failed['targetId'])['error'])

        a = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'question-a-retries', 'sourceId': 'fixture-paper',
                         'sessionId': a['sessionId'], 'receipt': None, 'content': 'Try A again.'})
        self.host.worker.join(3)
        self.assertFalse(any(item['kind'] == 'chat' for item in self.host.snapshot()['workItems']))

    def test_no_plan_discussion_saves_only_explicit_note_and_replays(self):
        selected = self.host.select_discussion_source('fixture-paper')
        self.assertEqual('fixture-paper', selected['source']['sourceId'])
        self.assertIsNone(selected['current'])
        self.host.start({'requestId': 'request-1234', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '请记下来'})
        self.host.worker.join(3)
        self.assertFalse(self.host.worker.is_alive())
        notes = self.host.snapshot()['sourceNotes']
        self.assertEqual(1, len(notes))
        self.assertEqual('An example and conclusion.', notes[0]['content'])
        self.assertIsNone(notes[0]['placement'])
        self.assertIsNone(self.host.snapshot()['agent']['run'])
        self.host.start({'requestId': 'request-1234', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '请记下来'})
        self.assertEqual(1, len(self.host.snapshot()['sourceNotes']))
        with self.assertRaises(ValueError):
            self.host.start({'requestId': 'request-1234', 'sourceId': 'fixture-paper',
                             'sessionId': selected['sessionId'], 'receipt': None, 'content': '改成另一条，记下来'})

    def test_referenced_discussion_note_has_display_placement_without_evidence(self):
        selected = self.host.select_discussion_source('fixture-paper')
        payload = {'requestId': 'placement-host-save', 'sourceId': 'fixture-paper',
                   'sessionId': selected['sessionId'], 'content': '记一下',
                   'receipt': {'sourceId': 'fixture-paper', 'planId': 'plan-001', 'chunkId': 'chunk-001'}}
        self.host.start(payload)
        self.host.worker.join(3)
        note = self.host.snapshot()['sourceNotes'][0]
        self.assertIsNone(note['anchor'])
        self.assertEqual({'sourceId': 'fixture-paper', 'bundle': note['bundle'],
                          'sourceLines': [1, 6]}, note['placement'])
        self.host.start(payload)
        self.assertEqual([note], self.host.snapshot()['sourceNotes'])

    def test_evidence_anchor_has_priority_over_discussion_placement(self):
        app = self.host.discussion_app
        scope = app.bind(source_id='fixture-paper', request_id='anchored-reference', content='记一下')
        scope['reference'] = self.host.core.reference(
            {'sourceId': 'fixture-paper', 'planId': 'plan-001', 'chunkId': 'chunk-001'})
        anchor = {'sourceId': 'fixture-paper', 'bundle': scope['bundle'], 'sourceLines': [4, 4],
                  'quote': 'The alias address keeps source order.'}
        note = app.candidate(scope, 'source_note', {'content': 'A source claim.', 'kind': 'conclusion',
            'origin': 'dialogue', 'evidence_role': 'source_claim', 'anchor': anchor})['note']
        self.assertEqual(anchor, note['anchor'])
        self.assertIsNone(note['placement'])

    def test_historical_reference_is_rejected_and_cannot_create_placement(self):
        app = self.host.discussion_app
        scope = app.bind(source_id='fixture-paper', request_id='historical-reference', content='记一下')
        scope['reference'] = self.host.core.reference(
            {'sourceId': 'fixture-paper', 'planId': 'plan-001', 'chunkId': 'chunk-001'})
        path = self.workspace / 'sources' / 'fixture-paper' / 'parser-bundle' / 'content.md'
        path.write_text(path.read_text(encoding='utf-8') + '\nNew source.\n', encoding='utf-8')
        with self.assertRaises(WorkspaceError) as caught:
            app.candidate(scope, 'source_note', {'content': 'Old context.', 'kind': 'thought',
                'origin': 'dialogue', 'evidence_role': 'explanation'})
        self.assertEqual('source_bundle_changed', caught.exception.error_id)
        self.assertEqual([], app.notes.list('fixture-paper'))

    def test_model_cannot_supply_placement_or_sentence(self):
        app = self.host.discussion_app
        scope = app.bind(source_id='fixture-paper', request_id='model-position-invalid', content='记一下')
        for field in ('placement', 'sentence'):
            with self.subTest(field=field), self.assertRaises(WorkspaceError) as caught:
                app.candidate(scope, 'source_note', {'content': 'Candidate.', 'kind': 'thought',
                    'origin': 'dialogue', 'evidence_role': 'explanation', field: {}})
            self.assertEqual('note_invalid', caught.exception.error_id)

    def test_host_runtime_note_intent_scope_and_denial(self):
        selected = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'note-scope-positive', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None,
                         'content': '帮我记一下这个结论', 'saveIntent': False})
        self.host.worker.join(3)
        notes = self.host.snapshot()['sourceNotes']
        self.assertEqual(1, len(notes))
        self.assertEqual('An example and conclusion.', notes[0]['content'])
        expected_scope = self.host.discussion_app.bind(source_id='fixture-paper',
            request_id='note-scope-positive', content='帮我记一下这个结论')
        self.assertTrue(expected_scope['saveIntent'])
        for instruction in ('canonical `source_text`', '[[e:ID]]', 'external supplementary evidence',
                            'a compact Source Note candidate', 'saved result'):
            self.assertIn(instruction, self.runtime.instructions)
        self.assertIn('[Bound Source discussion scope]', self.runtime.prompt)
        for key, expected in [('sourceId', expected_scope['sourceId']),
                              ('bundle', expected_scope['bundle']),
                              ('requestId', 'note-scope-positive'), ('saveIntent', True)]:
            self.assertIn(json.dumps(key) + ': ' + json.dumps(expected), self.runtime.prompt)
        negative = self.host.discussion_app.bind(source_id='fixture-paper',
            request_id='note-scope-negative', content='不要记一下，只解释')
        self.assertFalse(negative['saveIntent'])
        with self.assertRaises(WorkspaceError) as caught:
            self.host.discussion_app.candidate(negative, 'source_note',
                {'content': 'Should not save', 'kind': 'conclusion',
                 'origin': 'dialogue', 'evidence_role': 'explanation', 'saveIntent': True})
        self.assertEqual('note_intent_missing', caught.exception.error_id)
        self.assertIn('Save authorization could not be confirmed', str(caught.exception))
        self.assertEqual(1, len(self.host.snapshot()['sourceNotes']))
        selected = self.host.select_discussion_source('fixture-b-paper')
        self.host.start({'requestId': 'note-negative-host', 'sourceId': 'fixture-b-paper',
                         'sessionId': selected['sessionId'], 'receipt': None,
                         'content': '不要记一下，只解释', 'saveIntent': True})
        self.host.worker.join(3)
        self.assertFalse(self.runtime.replies[0]['result']['success'])
        self.assertEqual([], self.host.snapshot()['sourceNotes'])
        self.assertIn('"saveIntent": false', self.runtime.prompt)
 
    def test_model_tool_call_without_user_intent_cannot_save(self):
        selected = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'request-4321', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释这个概念'})
        self.host.worker.join(3)
        self.assertEqual([], self.host.snapshot()['sourceNotes'])
        self.assertFalse(self.runtime.replies[0]['result']['success'])

    def test_switching_source_during_answer_does_not_rebind_save(self):
        self.pause_runtime = True
        a = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'request-a123', 'sourceId': 'fixture-paper',
                         'sessionId': a['sessionId'], 'receipt': None, 'content': '记下来'})
        b = self.host.select_discussion_source('fixture-b-paper')
        self.assertEqual([], b['sourceNotes'])
        self.assertTrue(self.runtime_ready.wait(3))
        self.runtime.release()
        self.host.worker.join(3)
        self.assertEqual([], self.host.snapshot()['sourceNotes'])
        self.assertEqual([], self.host.snapshot()['conversation'])
        self.host.start({'requestId': 'request-a123', 'sourceId': 'fixture-paper',
                         'sessionId': a['sessionId'], 'receipt': None, 'content': '记下来'})
        self.assertEqual([], self.host.snapshot()['sourceNotes'])
        a = self.host.select_discussion_source('fixture-paper')
        self.assertEqual(1, len(a['sourceNotes']))
        self.assertEqual('fixture-paper', a['conversation'][0]['sourceId'])

    def test_scoped_search_read_and_cancelled_candidate(self):
        app = self.host.discussion_app
        scope = app.bind(source_id='fixture-paper', request_id='request-scope', content='请记下来')
        match = app.candidate(scope, 'search', {'query': 'alias'})
        self.assertEqual('fixture-paper', match['source_id'])
        read = app.candidate(scope, 'read_range', {'start': 3, 'end': 4})
        self.assertIn('alias address', read['source_text'])
        for action, args in [('search', {'query': 'alias', 'source_id': 'fixture-b-paper'}),
                             ('read_range', {'start': 1, 'end': 2, 'bundle_version': 'wrong'})]:
            with self.assertRaises(WorkspaceError) as caught:
                app.candidate(scope, action, args)
            self.assertEqual('source_scope_invalid', caught.exception.error_id)
        app.cancel(scope)
        with self.assertRaises(WorkspaceError) as caught:
            app.candidate(scope, 'source_note', {'content': 'Late', 'kind': 'thought', 'origin': 'dialogue', 'evidence_role': 'explanation'})
        self.assertEqual('note_cancelled', caught.exception.error_id)
        self.assertEqual([], app.notes.list('fixture-paper'))

    def test_negative_note_request_is_not_authorization(self):
        scope = self.host.discussion_app.bind(source_id='fixture-paper', request_id='request-negate',
                                               content='先不要记下来，只解释')
        self.assertFalse(scope['saveIntent'])
        positive = self.host.discussion_app.bind(source_id='fixture-paper', request_id='request-pos123',
                                                 content='把别名地址的结论记下来')
        self.assertTrue(positive['saveIntent'])

    def test_host_note_edit_conflict_delete_and_reopen_undo(self):
        selected = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'request-edit', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '记下来'})
        self.host.worker.join(3)
        note = self.host.snapshot()['sourceNotes'][0]
        changed = self.host.source_note_change('fixture-paper', note['noteId'],
            {'requestId': 'edit-host1', 'expectedRevision': 1, 'content': 'My correction'}, 'edit')
        self.assertEqual('My correction', changed['sourceNotes'][0]['content'])
        conflict = self.host.source_note_change('fixture-paper', note['noteId'],
            {'requestId': 'edit-host2', 'expectedRevision': 1, 'content': 'Unsaved input'}, 'edit')
        self.assertEqual('conflict', conflict['noteOperation']['status'])
        self.assertEqual('Unsaved input', conflict['noteOperation']['attemptedContent'])
        self.assertEqual('My correction', conflict['noteOperation']['current']['content'])
        self.assertEqual(conflict['noteOperation']['attemptedContent'],
                         self.host.source_note_request('fixture-paper', 'edit-host2')['attemptedContent'])
        self.host.source_note_change('fixture-paper', note['noteId'],
            {'requestId': 'delete-h1', 'expectedRevision': 2}, 'delete')
        self.host.close()
        self.host = HostService(self.workspace, self.fixture.root / 'host', backend_factory=lambda workspace, **kwargs: CandidateRuntime(workspace, **kwargs))
        reopened = self.host.select_discussion_source('fixture-paper')
        self.assertTrue(reopened['sourceNotes'][0]['deleted'])
        restored = self.host.source_note_change('fixture-paper', note['noteId'],
            {'requestId': 'undo-host1', 'expectedRevision': 3}, 'undo')
        self.assertEqual('My correction', restored['sourceNotes'][0]['content'])
        self.assertEqual(4, restored['sourceNotes'][0]['revision'])


    def _seed_summary_history(self, *, count=16, length=3500):
        selected = self.host.select_discussion_source('fixture-paper')
        with self.host.lock:
            discussion_id = self.host.state['latestDiscussion']['fixture-paper']
            self.host.state['conversation'].extend({
                'messageId': f'summary-old-{i:03}', 'discussionId': discussion_id,
                'sourceId': 'fixture-paper', 'role': 'assistant' if i % 2 else 'user',
                'chunkId': '', 'content': f'history-{i:03} ' + ('x' * length),
            } for i in range(count))
            self.host.changed()
        return selected, discussion_id

    def test_slow_summary_exposes_stage_until_main_turn_submit(self):
        started, release = threading.Event(), threading.Event()
        selected, discussion_id = self._seed_summary_history()
        def slow(prompt, **kwargs):
            started.set()
            release.wait(3)
            return {'summary': 'Compact history of four older messages.'}
        self.host.discussion_summaries.run = slow
        self.host.start({'requestId': 'slow-summary-gate', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释设计'})
        self.assertTrue(started.wait(3))
        running = self.host.snapshot()['agent']['run']
        self.assertEqual('整理历史对话', running['progress']['label'])
        self.assertIn('summaryStart', running['phaseTiming'])
        self.assertNotIn('answerSubmitted', running['phaseTiming'])
        release.set()
        self.host.worker.join(6)
        self.assertIsNone(self.host.snapshot()['agent']['run'])
        finished = self.host.execution_log(running['runId'])
        self.assertEqual('completed', finished['status'])
        timing = finished['phaseTiming']
        self.assertLessEqual(timing['summaryStart'], timing['summaryEnd'])
        self.assertLessEqual(timing['summaryEnd'], timing['answerSubmitted'])
        self.assertGreater(timing['summaryInputChars'], 0)
        self.assertGreater(timing['summaryBatches'], 0)
        self.assertIsNotNone(self.host.state['discussions'][discussion_id]['summaryThrough'])

    def test_background_summary_does_not_block_new_question_or_restore_stale_prefix(self):
        started, release = threading.Event(), threading.Event()
        selected, discussion_id = self._seed_summary_history(length=300)
        def slow(prompt, **kwargs):
            started.set()
            release.wait(3)
            return {'summary': 'Old speculative answer that should never commit.'}
        self.host.early_discussion_summaries.run = slow
        self.host.start({'requestId': 'background-one', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释原文'})
        self.host.worker.join(3)
        self.assertFalse(self.host.worker.is_alive())
        self.assertTrue(started.wait(3))
        before = self.host.state['discussions'][discussion_id]['summaryThrough']
        selected = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'background-two', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '进一步解释'})
        self.host.worker.join(3)
        self.assertFalse(self.host.worker.is_alive())
        # Switching Source invalidates any new speculative attempt as well.
        self.host.select_discussion_source('fixture-b-paper')
        release.set()
        if self.host._summary_worker:
            self.host._summary_worker.join(5)
        self.assertEqual(before, self.host.state['discussions'][discussion_id]['summaryThrough'])

    def test_compaction_timeout_does_not_advance_coverage(self):
        selected, discussion_id = self._seed_summary_history()
        def fail(*args, **kwargs):
            raise TimeoutError('controlled summary timeout')
        self.host.discussion_summaries.run = fail
        self.host.start({'requestId': 'failed-summary', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释'})
        self.host.worker.join(5)
        self.assertEqual('failed', self.host.snapshot()['agent']['run']['status'])
        self.assertIsNone(self.host.state['discussions'][discussion_id]['summaryThrough'])

    def test_stop_during_summary_never_commits_late_result(self):
        started, release = threading.Event(), threading.Event()
        selected, discussion_id = self._seed_summary_history()
        def slow(prompt, **kwargs):
            started.set()
            release.wait(3)
            return {'summary': 'Late summary after stop'}
        self.host.discussion_summaries.run = slow
        self.host.start({'requestId': 'stop-summary', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释'})
        self.assertTrue(started.wait(3))
        self.host.stop(project=False)
        release.set()
        self.host.worker.join(5)
        self.assertIsNone(self.host.state['discussions'][discussion_id]['summaryThrough'])
        self.assertEqual('interrupted', self.host.snapshot()['agent']['run']['status'])

    def test_clear_source_during_prefetch_fences_writeback(self):
        started, release = threading.Event(), threading.Event()
        selected, discussion_id = self._seed_summary_history(length=300)
        def slow(prompt, **kwargs):
            started.set()
            release.wait(3)
            return {'summary': 'Cleared history must not be restored'}
        self.host.early_discussion_summaries.run = slow
        self.host.start({'requestId': 'prefetch-clear', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释'})
        self.host.worker.join(5)
        self.assertTrue(started.wait(3))
        self.host.clear_source('fixture-paper', {'requestId': 'clear-prefetch', 'confirmed': True})
        release.set()
        if self.host._summary_worker:
            self.host._summary_worker.join(5)
        self.assertNotIn(discussion_id, self.host.state['discussions'])


    def test_reuses_completed_summary_without_repeat_foreground_compaction(self):
        selected, discussion_id = self._seed_summary_history()
        calls = []
        def summarize(prompt, **kwargs):
            calls.append(prompt)
            return {'summary': 'All old discussion decisions were covered.'}
        self.host.discussion_summaries.run = summarize
        self.host.start({'requestId': 'summary-reuse-first', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '解释'})
        self.host.worker.join(5)
        self.assertIsNone(self.host.snapshot()['agent']['run'])
        self.assertEqual(1, len(calls))
        self.assertIsNotNone(self.host.state['discussions'][discussion_id]['summaryThrough'])
        selected = self.host.select_discussion_source('fixture-paper')
        self.host.start({'requestId': 'summary-reuse-second', 'sourceId': 'fixture-paper',
                         'sessionId': selected['sessionId'], 'receipt': None, 'content': '再解释'})
        self.host.worker.join(5)
        self.assertIsNone(self.host.snapshot()['agent']['run'])
        self.assertEqual(1, len(calls))


if __name__ == '__main__':
    unittest.main()
