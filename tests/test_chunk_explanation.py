"""Close reading contract and task lifecycle through the production Host."""
import json
import queue
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from reading_fixture import ReadingFixture
from workspace_fixture import HostService
from host import chunk_explanation as ce
from core.source_blocks import SourceBlocks

CONTRACT = json.loads((Path(__file__).parent / 'fixtures/chunk-explanation-contract.json').read_text())


class ContractTests(unittest.TestCase):
    def test_shared_examples(self):
        seen = set()
        for block in CONTRACT['valid']:
            self.assertTrue(ce.validate_block(block, CONTRACT['evidenceIndex'], seen))
            self.assertFalse(ce.validate_block(block, CONTRACT['evidenceIndex'], seen))
        for block in CONTRACT['invalid']:
            self.assertFalse(ce.validate_block(block, CONTRACT['evidenceIndex'], set()), block)
        huge = dict(CONTRACT['valid'][0], markdown='文' * 6000)
        self.assertFalse(ce.validate_block(huge, CONTRACT['evidenceIndex'], set()))

    def test_framing_and_partial_recovery(self):
        blocks = []
        framer = ce.NdjsonLineFramer(CONTRACT['evidenceIndex'], blocks.append)
        lines = ['```json', '', json.dumps(CONTRACT['valid'][0]), 'bad', 'x'*18000,
                 json.dumps(CONTRACT['invalid'][0]), json.dumps(CONTRACT['valid'][1]), '```']
        stream = '\r\n'.join(lines)
        for i in range(0, len(stream), 17):
            framer.feed(stream[i:i+17])
        framer.finish()
        self.assertEqual(CONTRACT['valid'][:2], blocks)
        self.assertEqual(3, framer.rejected)

    def test_context_boundaries_hash_and_glossary(self):
        markdown = '# Title\n\nterm A\n\n```mermaid\ngraph TD\n```\n$$\nx+y\n$$\n| A | B |\n|---|---|\n| x | y |'
        source = SourceBlocks(None, '\n'.join(['prev']*30 + markdown.splitlines() + ['next']*30))
        end = 30+len(markdown.splitlines())
        chunks = [dict(chunk_id=k, source_lines=r) for k, r in [('p',[1,30]),('c',[31,end]),('n',[end+1,end+30])]]
        chunk = dict(chunkId='c', sourceLines=[31,end], sourceMarkdown=markdown, translation=None, sectionPath=['Title'])
        terms = [dict(source=t, translation=t) for t in ('Term','missing')]
        pack = ce.build_context_pack(chunk, chunks, source, terms, {})
        self.assertEqual(pack, ce.build_context_pack(chunk, chunks, source, terms, {}))
        self.assertEqual([terms[0]], pack['glossary'])
        self.assertEqual(16, len(pack['contextPackHash']))
        index = pack['evidenceIndex']
        self.assertEqual(set(e['kind'] for e in index.values()), {'code_block','math','table_whole','table_row','heading','prose'})
        self.assertEqual([11,30], index['P.L11-30']['lines'])
        self.assertEqual([end+1,end+20], index[f'N.L{end+1}-{end+20}']['lines'])
        for value in index.values():
            self.assertEqual(source.text(*value['lines']), value['quote'])


class ExplanationHostTests(ReadingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.workspace, source, plan = self._workspace()
        for path in (plan/'records').glob('*.json'):
            path.write_text(json.dumps(dict(json.loads(path.read_text()), translation='别名地址保留原文顺序。')))
        self.seal_preparation(self.workspace)
        self.backends = queue.Queue()
        self.host = HostService(self.workspace, self.root/'host', backend_factory=self.backend)
        view = self.host.snapshot()
        view = self.host.continue_cached(dict(beginBody=True, requestId='start-reading',
            receipt={**view['navigationCurrent'], 'readingRevision':view['readingRevision']}))
        self.chunk = view['current']
        self.source = self.chunk['sourceId']
        self.request = {k:self.chunk[k] for k in ('planId','chunkId','contentRevision')}
        self.request['readingVersion'] = view['readingVersion']

    def tearDown(self):
        self.host.close()
        super().tearDown()

    def backend(self, workspace, **options):
        self.assertEqual([], options['tools'])
        events = queue.Queue()
        backend = SimpleNamespace(events=events, closed=False)
        backend.open_session = lambda *args, **kwargs: None
        backend.start_turn = lambda **kwargs: self.backends.put(backend)
        backend.close = backend.interrupt = lambda: setattr(backend, 'closed', True)
        return backend

    def start(self, **extra):
        return self.host.request_chunk_explanation(self.source, dict(self.request, **extra))

    def wait_event(self, kind, task_id):
        def matches():
            return next((e for e in self.host.explanation_events if e['kind']==kind and e['taskId']==task_id), None)
        with self.host.condition:
            self.assertTrue(self.host.condition.wait_for(matches, 5), list(self.host.explanation_events))
            return matches()

    def test_no_delta_cache_projection_and_invalidation(self):
        state = (self.workspace/'state.json').read_bytes()
        result = self.start()
        backend = self.backends.get(timeout=3)
        self.assertTrue(backend.bounded_submission)
        backend.events.put(dict(method='message/completed',params=dict(itemId='1',text=json.dumps(CONTRACT['valid'][0]))))
        backend.events.put(dict(method='turn/completed',params=dict(status='completed')))
        record = self.wait_event('completed', result['taskId'])['record']
        self.assertEqual(dict(cached=True,record=record), self.start())
        self.assertEqual(record, self.host.snapshot()['current']['explanation'])
        self.assertEqual(state, (self.workspace/'state.json').read_bytes())
        pack = self.host._explanation_pack(self.chunk, result['scope'])
        path = ce.cache_path(self.workspace, result['scope'])
        self.assertIsNone(ce.cached_record(path, pack, 'different'))
        for k, value in [('promptVersion','old'),('schemaVersion',1),('contextPackHash','old'),('scope',{})]:
            path.write_text(json.dumps(dict(record, **{k:value})))
            self.assertIsNone(ce.cached_record(path,pack))

    def test_live_blocks_survive_bad_lines_and_failed_turns_do_not_publish(self):
        for success in (False, True):
            task = self.start(force=True)
            backend = self.backends.get(timeout=3)
            raw = json.dumps(CONTRACT['valid'][0]) + '\nnot a block\n'
            backend.events.put(dict(method='message/delta', params=dict(itemId='answer', delta=raw)))
            self.wait_event('block', task['taskId'])
            path = ce.cache_path(self.workspace, task['scope'])
            self.assertFalse(path.exists())
            backend.events.put(dict(method='message/completed', params=dict(itemId='answer', text=raw)))
            backend.events.put(dict(method='turn/completed', params=dict(status='completed' if success else 'failed')))
            event = self.wait_event('completed' if success else 'failed', task['taskId'])
            self.assertEqual(success, path.exists())
            self.assertEqual(1, sum(e['kind'] == 'block' and e['taskId'] == task['taskId']
                                    for e in self.host.explanation_events))
            if success:
                self.assertEqual(1, event['rejected'])
                self.assertEqual(CONTRACT['valid'][:1], event['record']['blocks'])

    def test_retry_and_cancel_ignore_late_callbacks(self):
        runs = queue.Queue()
        release = threading.Event()
        def delayed(prompt, *, on_delta, **kwargs):
            runs.put(on_delta)
            release.wait(5)
        with patch.object(self.host.explanation_turns,'run_streaming',delayed):
            try:
                old = self.start()
                emit_old = runs.get(timeout=2)
                new = self.start(force=True)
                emit_new = runs.get(timeout=2)
                emit_old(json.dumps(CONTRACT['valid'][0])+'\n')
                emit_new(json.dumps(CONTRACT['valid'][1])+'\n')
                self.wait_event('block',new['taskId'])
                self.host.cancel_chunk_explanation(self.source,new['taskId'])
                emit_new(json.dumps(CONTRACT['valid'][0])+'\n')
                self.assertEqual(['started','cancelled'],[e['kind'] for e in self.host.explanation_events if e['taskId']==old['taskId']])
                self.assertEqual(['started','block','cancelled'],[e['kind'] for e in self.host.explanation_events if e['taskId']==new['taskId']])
            finally:
                release.set()
        self.assertFalse(ce.cache_path(self.workspace,new['scope']).exists())


class StaticIllustrationTests(unittest.TestCase):
    def test_turn_scope_and_partial_message(self):
        ref = dict(relation='supports', sourceId='s', bundleVersion='v', quote=dict(exact='first'), marker='[[e:a]]')
        scope = dict(sourceId='s', bundle='v', evidence={'a':ref, 'b':dict(ref, marker='[[e:b]]')})
        block = dict(type='timeline', id='t', title='Events', events=[
            dict(when='Start', action='read', evidence=['a']), dict(when='End', action='close', evidence=['b'])])
        self.assertEqual(['[[e:a]]','[[e:b]]'], ce.register_illustration(scope,dict(block=block))['markers'])
        msg = dict(answerRevision='rev', evidence=[dict(evidenceId='a')])
        ce.attach_illustrations(msg,scope)
        self.assertNotIn('illustrations',msg)
        msg['evidence'].append(dict(evidenceId='b'))
        ce.attach_illustrations(msg,scope)
        self.assertEqual('b',msg['illustrations'][0]['after'])
        for change in [dict(relation='context'), dict(sourceId='other'),dict(bundleVersion='other')]:
            with self.assertRaises(ValueError):
                ce.register_illustration(dict(scope, illustrations=[], evidence={'a':ref,'b':dict(ref,**change)}),dict(block=block))

    def test_table_and_figure_must_come_from_source(self):
        valid = dict(type='sourceFigure',id='f',title='Fig',notes=['Read left'],evidence=['e'])
        for quote,ok in [('![fig](images/a.png)',True),('![fig](https://example.com)',False),
                         ('![fig](images/../data)',False),('plain',False)]:
            self.assertEqual(ok,ce.validate_block(valid, {'e':dict(quote=quote)},set()))
        table = dict(type='sourceTable',id='s',title='Comparison',evidence=['e'])
        self.assertTrue(ce.validate_block(table,{'e':dict(quote='|A|B|\n|---|---|\n|1|2|')},set()))
        self.assertFalse(ce.validate_block(table,{'e':dict(quote='1 → 2')},set()))
