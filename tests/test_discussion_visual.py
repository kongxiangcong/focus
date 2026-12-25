"""Exercise the normal Host question, citation, snapshot and display-report boundaries."""
import json
import os
import queue
import threading
import time
import unittest
import uuid
from unittest.mock import patch

from reading_fixture import ReadingFixture
from workspace_fixture import HostService
from test_answer_visual import PAPER, POINT, chart


class DiscussionVisualTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ReadingFixture()
        self.fixture.setUp()
        self.workspace = self.fixture._workspace()[0]
        (self.workspace / 'sources/fixture-paper/parser-bundle/content.md').write_text(PAPER + '\n\n![Architecture](images/image-001.png)\n\nEnd.\n\nDone.')
        self.candidates = []
        self.prompts = []
        self.candidate_ready = threading.Event()
        self.create_host()

    def create_host(self):
        with patch.dict(os.environ):
            os.environ.pop('FOCUS_ANSWER_VISUALS', None)
            self.host = HostService(self.workspace, self.fixture.root / 'host', backend_factory=self.factory)
        self.window = self.host.select_discussion_source('fixture-paper')

    def tearDown(self):
        self.host.close()
        self.fixture.tearDown()

    def factory(self, workspace, purpose, **kwargs):
        owner = self
        class Runtime:
            closed = False
            def __init__(self):
                self.events = queue.Queue()
                self.message = uuid.uuid4().hex
            def open_session(self, key, **kwargs): pass
            def start_turn(self, *, prompt, **kwargs):
                if purpose == 'candidate':
                    self.prompt = json.loads(prompt)
                    owner.candidates.append(self)
                    owner.candidate_ready.set()
                else:
                    owner.prompts.append(prompt)
                    self.events.put({'id': 1, 'method': 'tool/call', 'params': {'tool': 'focus', 'arguments': {
                        'action': 'cite', 'arguments': json.dumps(dict(start=5, end=5, quote='| A | １,２３４.５０ |'))}}})
            def send(self, reply):
                if purpose != 'candidate':
                    evidence = json.loads(reply['result']['text'])
                    if getattr(owner, 'inline', False) and 'marker' in evidence:
                        ref = [evidence['evidenceId']]
                        block = dict(type='timeline', id='events', title='Example', events=[
                            dict(when='First', action='Read', evidence=ref),
                            dict(when='Next', action='Compare', evidence=ref)])
                        self.events.put(dict(id=2, method='tool/call', params=dict(
                            tool='focus_illustrate', arguments=dict(block=block))))
                        return
                    if 'markers' in evidence:
                        evidence = dict(marker=evidence['markers'][0])
                    self.events.put({'method': 'message/completed', 'params': dict(itemId=self.message, text='A recorded value. ' + evidence['marker'])})
                self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})
            def submit(self):
                ref = self.prompt['evidence'][0]['evidenceId']
                self.events.put({'id': 2, 'method': 'tool/call', 'params': {'tool': 'submit_answer_visual',
                    'arguments': chart([dict(POINT, evidenceId=ref)])}})
            def close(self): self.closed = True
            def interrupt(self): self.close()
        return Runtime()

    def ask(self, question):
        self.host.start(dict(requestId=uuid.uuid4().hex, content=question, receipt=None,
                             sourceId='fixture-paper', sessionId=self.window['sessionId']))
        self.host.worker.join(5)
        self.assertFalse(self.host.worker.is_alive())
        self.assertEqual('completed', self.host.state['run']['status'])

    def finish(self):
        self.candidates[-1].submit()
        deadline = time.monotonic() + 3
        while self.host.visual_tasks.active and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertFalse(self.host.visual_tasks.active)

    def test_inline_citation_survives_reload_without_an_extra_turn(self):
        self.inline = True
        self.ask('Show the timeline.')
        msg = self.host.snapshot()['conversation'][-1]
        self.assertEqual(msg['evidence'][0]['evidenceId'], msg['illustrations'][0]['after'])
        self.assertFalse(self.candidates)
        self.host.close()
        self.create_host()
        self.assertEqual(msg['illustrations'], self.host.snapshot()['conversation'][-1]['illustrations'])

    def test_body_can_be_followed_before_visual_then_displayed_summary_survives_reload_and_two_turns(self):
        self.ask('Compare results.')
        self.assertTrue(self.candidate_ready.wait(3))
        message = self.host.snapshot()['conversation'][-1]
        self.assertNotIn('visual', message)
        self.ask('Text only. Which item?')
        self.assertIn('ask the reader for its name', self.prompts[-1])
        self.assertEqual(1, len(self.candidates))
        self.finish()
        self.assertEqual('accepted', self.host.visual_tasks.recent[-1]['reason'])
        visual = self.host.snapshot()['conversation'][1]['visual']
        self.assertEqual('1234.50', visual['blocks'][0]['series'][0]['points'][0]['value'])
        self.assertEqual(message['answerRevision'], visual['answerRevision'])
        report = {**visual, 'blockId': 'c', 'mode': 'table'}
        self.host.acknowledge_visual('fixture-paper', report)
        with self.assertRaises(ValueError):
            self.host.acknowledge_visual('fixture-paper', dict(report, answerRevision='stale'))
        self.host.close()
        self.create_host()
        for question in ['Text only. Explain the first bar.', 'Text only. What was its unit?']:
            self.ask(question)
            summary = self.prompts[-1].split('[Displayed figures, in reader order; data]: ')[1].splitlines()[0]
            self.assertEqual([['Top-1', [['A', 'Top-1', '1234.50', '%']]]], json.loads(summary)[0]['blocks'][0]['items'])

    def test_late_submission_after_close_cannot_publish_on_restart(self):
        self.ask('Compare results.')
        self.assertTrue(self.candidate_ready.wait(3))
        self.host.close()
        self.candidates[0].submit()
        self.create_host()
        message = self.host.snapshot()['conversation'][-1]
        self.assertTrue(message['evidence'])
        self.assertNotIn('visual', message)

    def test_stop_after_body_completion_cancels_derived_figure(self):
        self.ask('Compare results.')
        self.assertTrue(self.candidate_ready.wait(3))
        self.host.stop()
        self.finish()
        self.assertNotIn('visual', self.host.snapshot()['conversation'][-1])
        self.assertEqual('completed', self.host.state['run']['status'])

    def test_switching_sources_discards_late_submission_even_after_return(self):
        import shutil
        second = self.workspace / 'sources/second-paper'
        shutil.copytree(self.workspace / 'sources/fixture-paper', second)
        metadata = second / 'source.yaml'
        metadata.write_text(json.dumps(dict(json.loads(metadata.read_text()), source_id='second-paper', identity='fixture:second')))
        self.ask('Compare results.')
        self.assertTrue(self.candidate_ready.wait(3))
        self.host.select_discussion_source('second-paper')
        self.host.select_discussion_source('fixture-paper')
        self.finish()
        self.assertNotIn('visual', self.host.snapshot()['conversation'][-1])

    def test_write_failure_keeps_body_and_evidence(self):
        self.ask('Compare results.')
        self.assertTrue(self.candidate_ready.wait(3))
        with patch.object(self.host.store, 'save', side_effect=OSError):
            self.finish()
        self.assertEqual('storage', self.host.visual_tasks.recent[-1]['reason'])
        self.host.close()
        self.create_host()
        answer = self.host.snapshot()['conversation'][-1]
        self.assertIn('A recorded value.', answer['content'])
        self.assertNotIn('visual', answer)
        self.assertEqual(1, len(answer['evidence']))

    def test_retry_replaces_pending_task_and_discards_its_late_submission(self):
        self.ask('Compare results.')
        self.assertTrue(self.candidate_ready.wait(3))
        first = self.candidates[0]
        self.candidate_ready.clear()
        with self.host.lock:
            binding = next(v['discussion'] for v in self.host.state['requests'].values() if 'discussion' in v)
            self.host._derive_discussion_visual(binding, self.host.state['run']['runId'])
        self.assertTrue(self.candidate_ready.wait(3))
        first.submit()
        self.assertNotIn('visual', self.host.snapshot()['conversation'][-1])
        self.finish()
        self.assertEqual('c', self.host.snapshot()['conversation'][-1]['visual']['blocks'][0]['id'])
