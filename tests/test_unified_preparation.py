"""Unified preparation through the production upload and reading HTTP routes."""
import http.client
import json
import threading
import time
import unittest

from test_stage4_reading import QuestionRuntime, ReadingRuntimeDouble, with_structure
import test_stage5_ingestion as ingestion
from test_html_ingestion import saved_html
from core.source_markdown import MARKDOWN_IMAGE_RE
from core.source_translation import SourceTranslation, TranslationIssue


class TranslationMarkupTests(unittest.TestCase):
    def test_large_quality_review_checks_coverage_for_each_batch(self):
        from unittest.mock import Mock
        from host.reading_runtime import AgentReadingRuntime
        from core.reading_workspace import WorkspaceError
        runtime = AgentReadingRuntime(None, None)
        chunks = [{'chunk_id': key, 'source_text': 'x' * 52000} for key in ('first', 'second')]
        def review(source_id, batch, context, glossary):
            return {'coverage': [part['chunk_id'] for part in batch], 'blocking': {}, 'advisory': {}}
        runtime._check_batch = Mock(side_effect=review)
        result = runtime.check(source_id='source', chunks=chunks, context={}, glossary=[])
        self.assertEqual(['first', 'second'], result['coverage'])
        self.assertEqual(2, runtime._check_batch.call_count)
        runtime._check_batch = Mock(return_value=review('source', [], {}, []))
        with self.assertRaises(WorkspaceError):
            runtime.check(source_id='source', chunks=chunks, context={}, glossary=[])

    def test_one_missing_formula_and_one_replaced_image_do_not_shift_matching_content(self):
        original = ('Use $x$ and $y$.\n![Figure](images/right.png)\n\n'
                    '$$\na=b+c\n$$\n\n`print(x)` and $z$.')
        rejected = ('使用 $y$。\n![图](images/wrong.png)\n\n'
                    '$$\na=b+c\n$$\n\n`print(x)` 和 $z$。')
        with self.assertRaises(TranslationIssue) as error:
            SourceTranslation.validate_markup(original, rejected)
        issue = error.exception.issue
        self.assertEqual(('inline_math', '$x$', None),
                         (issue['category'], issue['expected'], issue['actual']))
        self.assertEqual([('missing', 'inline_math', '$x$', None),
                          ('replaced', 'image', 'images/right.png', 'images/wrong.png')],
                         [(d['change'], d['category'], d['expected'], d['actual']) for d in issue['differences']])

    def test_math_after_literal_code_and_duplicate_protected_tokens_are_checked(self):
        original = '```text\n# $$ is literal\n```\n\nThen $$\na + b\n$$. Keep `x` and `x`.'
        rejected = '```text\n# $$ is literal\n```\n\n然后 $$\na - b\n$$. 保留 `x`。'
        with self.assertRaises(TranslationIssue) as error:
            SourceTranslation.validate_markup(original, rejected)
        self.assertEqual([('block_math', 'replaced'), ('verbatim', 'missing')],
                         [(d['category'], d['change']) for d in error.exception.issue['differences']])


class PausedReading(ReadingRuntimeDouble):
    def __init__(self, *, fail_once=False):
        super().__init__()
        self.context_started = threading.Event()
        self.continue_context = threading.Event()
        self.check_started = threading.Event()
        self.continue_check = threading.Event()
        self.fail_once = fail_once

    def context(self, **kwargs):
        self.context_started.set()
        if not self.continue_context.wait(10):
            raise TimeoutError('Context was not released')
        return super().context(**kwargs)

    def plan(self, *, ranges, **kwargs):
        start, end = ranges[0]['source_lines']
        path = ranges[0]['heading_paths'][0]['path']
        images = list(dict.fromkeys(MARKDOWN_IMAGE_RE.findall(ranges[0]['source_text'])))
        return with_structure({'chunks': [
            {'section_path': path, 'source_lines': [start, end], 'images': images}], 'glossary': []})

    def translate_document(self, *, segments, **kwargs):
        self.calls.append('document')
        if self.fail_once:
            self.fail_once = False
            raise TimeoutError('Translation interrupted')
        dictionary = {'# Demonstration': '# 演示', 'An independent translation.': '独立译文。'}
        return [{'id': segment['id'], 'text': dictionary.get(segment['source_text'],
                  segment['source_text'].replace('Scheduling article', '调度文章').replace('Stored Paper', '论文'))}
                for segment in segments]

    def check(self, **kwargs):
        self.check_started.set()
        if not self.continue_check.wait(10):
            raise TimeoutError('Check was not released')
        return super().check(**kwargs)


class UnifiedPreparationTests(unittest.TestCase):
    setUp = ingestion.SingleIngestionTests.setUp
    tearDown = ingestion.SingleIngestionTests.tearDown
    start_host = ingestion.SingleIngestionTests.start_host
    stop_host = ingestion.SingleIngestionTests.stop_host
    request = ingestion.SingleIngestionTests.request

    def wait_ready(self, route):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            status = self.request('GET', route + '/preparation')
            if status and status['status'] != 'running':
                return status
            time.sleep(.01)
        self.fail(f'Reading preparation did not settle: {status}')

    def upload(self, name, original):
        item = self.request('POST', '/library/inbox?name=' + name, original)
        self.request('POST', '/library/batches', {'itemIds': [item['item_id']],
            'requestId': 'unified-' + name, 'generateBlog': False, 'prepareReading': True})
        self.assertTrue(self.reading.context_started.wait(8), 'An upload should start reading preparation')
        source, = self.request('GET', '/library/sources')
        return '/library/sources/' + source['sourceId']

    def use_runtime(self, runtime, **kwargs):
        self.stop_host()
        self.reading = runtime
        self.start_host(reading_runtime=runtime, **kwargs)
        self.addCleanup(runtime.continue_check.set)
        self.addCleanup(runtime.continue_context.set)

    def test_upload_keeps_mapped_translation_unready_until_both_reading_modes_can_open(self):
        self.use_runtime(PausedReading())
        try:
            route = self.upload('demonstration.md', b'# Demonstration\n\nAn independent translation.\n')
            selecting = {'selection': {'workbenchId': 'test-workbench', 'generation': 1}}
            pending = self.request('POST', route + '/discuss', selecting)
            source_id = pending['source']['sourceId']
            self.assertTrue(pending['unifiedPreparation'])
            self.assertFalse(pending['preparations'][source_id]['ready'])
            original = self.request('GET', route + '/document')
            self.assertIn('An independent translation.', original['markdown'])
            self.assertEqual([], original['translation']['segments'])
            self.reading.continue_context.set()
            self.assertTrue(self.reading.check_started.wait(8))
            translated = self.request('GET', route + '/document')
            self.assertEqual('running', translated['translation']['status'])
            heading, prose = translated['translation']['segments']
            self.assertEqual(('# 演示', '独立译文。'), (heading['text'], prose['text']))
            self.assertEqual([3, 3], prose['sourceLines'])
            self.assertEqual('block', prose['granularity'])
            self.assertEqual([translated['blocks'][1]['blockId']], prose['blockIds'])
            prep = self.request('GET', route + '/preparation')
            self.assertFalse(prep['ready'])
            self.reading.continue_check.set()
            self.assertTrue(self.wait_ready(route)['ready'])
            window = self.request('POST', route + '/open', {'requestId': 'open-prepared-source'})
            self.assertFalse(window['readingStarted'])
            self.assertEqual([], window['readingProgress'])
            self.assertEqual('独立译文。', self.request('GET', route + '/document')['translation']['segments'][1]['text'])
            self.assertEqual(1, self.reading.calls.count('document'))
            self.assertNotIn('translate', self.reading.calls)
        finally:
            self.reading.continue_context.set()
            self.reading.continue_check.set()

    def test_upload_cleans_spacing_only_in_translation_prose(self):
        protected = (
            '公式 $\\text{甲  乙}$，with an explanation，行内代码 `甲  乙`，'
            '图片 ![甲  乙](https://example.org/figure.png "甲  乙")，'
            '链接 [甲  乙](https://example.org/figure\\) "标题 )甲  乙")，'
            '高亮 ==甲  乙==，原样标记 <code data-label="甲  乙">甲  乙</code>。  \n'
            'The following sentence preserves the Markdown line break.\n\n'
            'An ambiguous link [paper](https://example.org/a(b(c)) "甲  乙").\n'
            '\n```python\nprint("甲  乙")\n```\n\n'
            '$$\n\\text{甲  乙}\n$$\n'
        )
        original = ('# Demonstration\n\nThe first paragraph demonstrates protected Markdown.\n\n'
                    'This is the English opening. ' + protected)

        class SpacingRuntime(PausedReading):
            def plan(self, **kwargs):
                draft = super().plan(**kwargs)
                draft['chunks'][0]['images'] = []
                return draft

            def translate_document(self, *, segments, **kwargs):
                self.calls.append('document')
                return [{'id': segment['id'], 'text': segment['source_text']
                         .replace('This is the English opening. ', '译文  开头。')
                         .replace('with an explanation', '紧接  说明')} for segment in segments]

        self.use_runtime(SpacingRuntime())
        route = self.upload('translation-spacing.md', original.encode())
        self.reading.continue_context.set()
        self.reading.continue_check.set()
        self.assertTrue(self.wait_ready(route)['ready'])
        document = self.request('GET', route + '/document')
        self.assertEqual(original, document['markdown'])
        expected = (original.replace('This is the English opening. ', '译文开头。')
                    .replace('with an explanation', '紧接说明'))
        actual = original
        for segment in reversed(document['translation']['segments']):
            first, last = segment['sourceOffsets']
            actual = actual[:first] + segment['text'] + actual[last:]
        self.assertEqual(expected, actual)

    def test_chinese_upload_waits_for_chunks_without_translating(self):
        self.use_runtime(PausedReading())
        try:
            route = self.upload('chinese.md', '# 论文示例\n\n这里说明研究方法。\n'.encode())
            document = self.request('GET', route + '/document')
            self.assertEqual('zh', document['language'])
            self.assertEqual('not_applicable', document['translation']['status'])
            self.assertFalse(self.request('GET', route + '/preparation')['ready'])
            self.reading.continue_context.set()
            self.assertTrue(self.reading.check_started.wait(8))
            self.assertFalse(self.request('GET', route + '/preparation')['ready'])
            self.reading.continue_check.set()
            self.assertTrue(self.wait_ready(route)['ready'])
            self.assertNotIn('translate', self.reading.calls)
            self.assertNotIn('document', self.reading.calls)
        finally:
            self.reading.continue_context.set()
            self.reading.continue_check.set()

    def test_failed_translation_can_retry_the_same_preparation(self):
        self.use_runtime(PausedReading(fail_once=True))
        try:
            route = self.upload('retry.md', b'# Demonstration\n\nAn independent translation.\n')
            self.reading.continue_context.set()
            failed = self.wait_ready(route)
            self.assertEqual('failed', failed['status'])
            self.assertFalse(failed['ready'])
            self.assertEqual([], self.request('GET', route + '/document')['translation']['segments'])
            self.request('POST', route + '/preparation/resume', {'requestId': 'retry-unified-reading'})
            self.assertTrue(self.reading.check_started.wait(8))
            self.reading.continue_check.set()
            ready = self.wait_ready(route)
            self.assertTrue(ready['ready'])
            self.assertEqual(failed['run_id'], ready['run_id'])
            self.assertEqual(failed['plan_id'], ready['plan_id'])
            self.assertEqual(['context', 'document', 'document', 'check'], self.reading.calls)
        finally:
            self.reading.continue_context.set()
            self.reading.continue_check.set()

    def test_retry_only_requests_invalid_segment(self):
        runtime = PausedReading()
        batches = []
        def translate(**kwargs):
            batch = runtime_translate(**kwargs)
            batches.append([part['source_text'] for part in kwargs['segments']])
            if len(batches) == 1:
                batch[-1]['text'] = '丢失公式'
            return batch
        runtime_translate = runtime.translate_document
        runtime.translate_document = translate
        self.use_runtime(runtime)
        route = self.upload('retry-segment.md', b'# Demonstration\n\nKeep $x$.')
        runtime.continue_context.set()
        runtime.continue_check.set()
        self.assertEqual('ready', self.wait_ready(route)['status'])
        self.assertEqual([['# Demonstration', 'Keep $x$.'], ['Keep $x$.']], batches)
        segments = self.request('GET', route + '/document')['translation']['segments']
        self.assertEqual(['# 演示', 'Keep $x$.'], [part['text'] for part in segments])

    def test_batch_retry_and_resume_after_host_restart(self):
        from core.reading_workspace import WorkspaceError
        from core.source_translation import TranslationIssue
        from host.backends.base import Backend
        from host.reading_runtime import AgentReadingRuntime

        feedback = []
        class WireBackend(Backend):
            def open_session(self, resume_key, *, instructions):
                pass

            def start_turn(self, *, prompt):
                data = json.loads(prompt)['input']
                feedback.append(data['feedback'])
                if len(feedback) == 1:
                    self.emit('_transport_error', {'message': 'network error'})
                    return
                result = json.dumps([{'id': part['id'], 'text': part['source_text']}
                                     for part in data['segments']])
                # Fail three content attempts on the second batch.
                if len(feedback) == 3:
                    result = '['
                elif len(feedback) in (4, 5):
                    result = result.replace('$x$', 'x')
                self.emit('message/completed', {'itemId': 'reply', 'text': result})
                self.emit('turn/completed', {'status': 'completed'})

        def backend_factory(*, workspace, purpose, tools):
            return WireBackend(workspace, tools=tools)

        runtime = PausedReading()
        runtime.translate_document = AgentReadingRuntime(backend_factory, lambda: {}).translate_document
        self.use_runtime(runtime)
        article = '# Demonstration\n\n' + ('first paragraph. ' * 575) + '\n\n' + ('second paragraph. ' * 60) + '$x$'
        route = self.upload('batch-resume.md', article.encode())
        runtime.continue_context.set()
        failed = self.wait_ready(route)
        self.assertEqual('failed', failed['status'])
        batch = failed['document_batch']
        self.assertEqual((2, 2, 1, 2), (batch['index'], batch['total'], batch['completed'], batch['retry_count']))
        self.assertEqual('inline_math', batch['issue']['category'])
        self.assertEqual([5, 5], batch['issue']['source_lines'])
        self.assertEqual([None, None, None], feedback[:3])
        self.assertEqual(['invalid_json', 'inline_math'], [f['issue']['category'] for f in feedback[3:]])
        run = self.host.reading_app.status(failed['source_id'])
        doc = self.host.reading_app.core._source_translation(failed['source_id'], run['bundle'], run['reading_version'])
        segments = doc.segments(0, len(doc.source.markdown))
        candidates = [{'id': s['id'], 'text': doc.source.markdown[slice(*s['sourceOffsets'])]} for s in segments]
        candidates[-1]['text'] = 'missing formula'
        with self.assertRaises(TranslationIssue):
            doc.add_candidates(segments, candidates)
        self.assertTrue(all(s['text'] is None for s in segments))
        self.assertEqual(1, run['transport_retries'])
        self.assertEqual([], self.request('GET', route + '/document')['translation']['segments'])
        self.stop_host()
        self.start_host(reading_runtime=runtime)
        self.request('POST', route + '/preparation/resume', {'requestId': 'resume-batch-from-disk'})
        self.assertTrue(runtime.check_started.wait(8))
        with self.assertRaises(WorkspaceError) as stale:
            self.host.reading_app.core.document_batch_progress(
                (failed['source_id'], failed['run_id'], failed['attempt'], run['bundle']), {})
        self.assertEqual('reading_attempt_changed', stale.exception.error_id)
        runtime.continue_check.set()
        self.assertTrue(self.wait_ready(route)['ready'])
        self.assertEqual(6, len(feedback))

    def test_batch_retry_keeps_public_original_and_blog_while_specific_translation_findings_change(self):
        class Review(PausedReading):
            advisory_only = False
            retry_started = threading.Event()
            continue_retry = threading.Event()
            proposed = '本轮候选译文仅能在修订执行路径内查看。'

            def check(self, *, chunks, **kwargs):
                coverage = [chunk['chunk_id'] for chunk in chunks]
                if self.advisory_only:
                    self.retry_started.set()
                    if not self.continue_retry.wait(8):
                        raise TimeoutError('Test did not release recovery')
                if self.advisory_only:
                    return {'passed': False, 'coverage': coverage, 'issues': {coverage[0]: '删掉多余空格。'}}
                quote = 'Table 1 reports throughput'
                segment = next(part for part in chunks[0]['translation_segments'] if quote in part['source_text'])
                return {'coverage': coverage, 'advisory': {}, 'blocking': {coverage[0]: [{
                    'category': 'reversal', 'message': '结论的方向颠倒了。', 'segment_id': segment['id'],
                    'source_lines': segment['sourceLines'], 'source_quote': quote, 'translation_quote': quote}]}}

            def translate(self, *, chunk, **kwargs):
                self.calls.append('repair')
                return chunk['source_text'] + '\n\n' + self.proposed

        runtime = Review()
        self.use_runtime(runtime, backend_factory=QuestionRuntime)
        try:
            original = b'%PDF translation recovery original'
            route = self.upload_pdf_with_blog(original)
            runtime.continue_context.set()
            batch, = self.request('GET', '/library/batches')
            item, = ingestion.SingleIngestionTests.wait_batch(self, batch['batchId'])['items']
            error = item['error']
            self.assertEqual('translation_failed', error['error_id'])
            self.assertTrue(error['diagnostics'], error)
            finding, = error['diagnostics']
            self.assertEqual(('repair', 'reversal', 'blocking', 3, 'exhausted'),
                tuple(finding[key] for key in ('stage', 'category', 'severity', 'attempts', 'disposition')))
            self.assertEqual(item['sourceId'], finding['source_id'])
            self.assertEqual(1, finding['reading_version'])
            self.assertEqual('chunk-001', finding['chunk_id'])
            self.assertNotIn(runtime.proposed, str(error))
            failed = self.request('GET', route + '/preparation')
            self.assertEqual(error['diagnostics'], failed['diagnostics'])
            self.assertFalse(failed['ready'] or failed['selected_ready'])
            self.assertNotEqual('ready', self.request('GET', route + '/document')['translation']['status'])
            self.request('POST', route + '/discuss', {'selection': {'workbenchId': 'diagnostic-http', 'generation': 1}})
            message = {'sourceId': item['sourceId'], 'readingVersion': failed['reading_version'], 'content': '解释这个段落'}
            refused = self.request('POST', '/reader/messages', {**message, 'requestId': 'before-translation-ready'},
                                   expected_status=400)
            self.assertIn('当前轮次仍在准备', refused['message'])
            self.assertEqual(original, self.asset(route + '/original'))
            blog = self.asset(route + '/blog/html')
            self.assertIn(b'<html', blog)
            blog_status = self.request('GET', route + '/blog')
            runtime.advisory_only = True
            self.request('POST', '/library/batches/' + batch['batchId'] + '/retry-item',
                         {'requestId': 'retry-specific-translation-finding', 'itemId': item['itemId']})
            self.assertTrue(runtime.retry_started.wait(8))
            restoring = self.request('GET', route + '/preparation')
            self.assertNotEqual(failed['attempt'], restoring['attempt'])
            for request_id in ('resume-during-batch', 'resume-during-batch', 'repeat-source-resume'):
                response = self.request('POST', route + '/preparation/resume', {'requestId': request_id})
                self.assertEqual(restoring['attempt'], response['preparations'][item['sourceId']]['attempt'])
            runtime.continue_retry.set()
            self.assertEqual('completed', ingestion.SingleIngestionTests.wait_batch(self, batch['batchId'])['status'])
            ready = self.request('GET', route + '/preparation')
            self.assertTrue(ready['ready'])
            self.assertEqual(['advisory'], [row['severity'] for row in ready['diagnostics']])
            self.assertEqual('ready', self.request('GET', route + '/document')['translation']['status'])
            opened = self.request('POST', route + '/open', {'requestId': 'open-advisory-only-reading'})
            self.assertTrue(opened['preparations'][item['sourceId']]['ready'])
            self.request('POST', '/reader/messages', {**message, 'requestId': 'after-translation-ready'})
            self.host.worker.join(8)
            self.assertIn('解释仅针对引用的段落。', str(self.request('GET', '/reader/window')['conversation']))
            self.assertEqual(original, self.asset(route + '/original'))
            self.assertEqual(blog, self.asset(route + '/blog/html'))
            self.assertEqual(blog_status, self.request('GET', route + '/blog'))
            self.assertEqual(1, runtime.calls.count('document'))
            self.assertEqual(3, runtime.calls.count('repair'))
            self.assertEqual(1, len(self.runtime.calls))
        finally:
            runtime.continue_context.set()
            runtime.continue_retry.set()

    def asset(self, route):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            connection.request('GET', route)
            response = connection.getresponse()
            self.assertEqual(200, response.status)
            return response.read()
        finally:
            connection.close()

    def upload_pdf_with_blog(self, content):
        item = self.request('POST', '/library/inbox?name=recovery.pdf', content)
        self.request('POST', '/library/batches', {'itemIds': [item['item_id']],
            'requestId': 'upload-diagnostics-recovery', 'generateBlog': True, 'prepareReading': True})
        self.assertTrue(self.reading.context_started.wait(8))
        source, = self.request('GET', '/library/sources')
        return '/library/sources/' + source['sourceId']

    def test_pdf_upload_uses_the_same_readiness_gate(self):
        self.assert_upload_ready('article.pdf', b'%PDF test original')

    def test_html_upload_uses_the_same_readiness_gate(self):
        self.assert_upload_ready('article.html', saved_html(image=False).encode())

    def assert_upload_ready(self, name, original):
        runtime = PausedReading()
        runtime.continue_check.set()
        self.use_runtime(runtime)
        try:
            route = self.upload(name, original)
            self.assertFalse(self.request('GET', route + '/preparation')['ready'])
            runtime.continue_context.set()
            status = self.wait_ready(route)
            self.assertTrue(status['ready'], status.get('error'))
            self.assertEqual('ready', self.request('GET', route + '/document')['translation']['status'])
            self.assertIn('document', runtime.calls)
        finally:
            runtime.continue_context.set()


class HistoricalPreparationTests(unittest.TestCase):
    def test_a_legacy_translation_is_reused_as_a_source_line_group(self):
        import test_source_reading_http as reader

        host = reader.SourceReadingHTTPTests()
        host.setUp()
        self.addCleanup(host.doCleanups)
        fixture = host.fixture
        fixture.core(host.workspace).save_prepared_translation(
            source_id='fixture-paper', plan_id='plan-001', chunk_id='chunk-001',
            translation='# 论文\n\n## 方法\n\n![架构图](images/image-001.png)\n旧的译文保留在这里。')
        runtime = PausedReading()
        runtime.continue_check.set()
        runtime.continue_context.set()
        route = '/library/sources/fixture-paper'
        with host.serve(reading_runtime=runtime) as port:
            host.value(port, route + '/discuss', {'selection': {'workbenchId': 'legacy-workbench', 'generation': 1}})
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                preparation = host.value(port, route + '/preparation')
                if preparation['status'] != 'running':
                    break
                time.sleep(.01)
            self.assertTrue(preparation['ready'], preparation)
            self.assertEqual('plan-001', preparation['plan_id'])
            document = host.value(port, route + '/document')
            first, second, *_ = document['translation']['segments']
            self.assertEqual('group', first['granularity'])
            self.assertEqual([1, 6], first['sourceLines'])
            self.assertIn('旧的译文保留在这里。', first['text'])
            self.assertEqual('block', second['granularity'])
            self.assertEqual(['context', 'document', 'check'], runtime.calls)
