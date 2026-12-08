"""Reading recovery through the Host upload, restart, and resume entry points."""
from contextlib import closing
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

import reading_fixture
from core import reading_application, source_translation
from core.workspace_errors import WorkspaceError
from test_stage4_reading import RepairingRuntime
from workspace_fixture import HostService


class MappedRepair(RepairingRuntime):
    def translate_document(self, *, segments, **kwargs):
        self.calls.append('document')
        return [{'id': part['id'], 'text': part['source_text']} for part in segments]

    def translate(self, *, chunk, **kwargs):
        self.calls.append('translate')
        return chunk['source_text'] + '\n\n已复核的局部译文。'

    def check(self, *, chunks, **kwargs):
        self.calls.append('check')
        blocking = {} if self.calls.count('check') != 1 else {'chunk-002': [{
            'category': 'terminology', 'source_lines': [9, 9], 'source_quote': 'Relocation resolves',
            'translation_quote': 'Relocation resolves', 'message': '术语译法不一致'}]}
        return {'coverage': [chunk['chunk_id'] for chunk in chunks], 'blocking': blocking, 'advisory': {}}


class InterruptedCommit(BaseException):
    pass


class TranslationCommitTests(unittest.TestCase):
    def test_historical_quality_findings_remain_readable(self):
        from core.reading_diagnostics import preparation_diagnostics
        run = {'check': {'issues': {'a': ['漏译了结论']},
                         'source_issues': {'b': '原文存在 OCR 错误'}}}
        findings = preparation_diagnostics(run)
        self.assertEqual([(f['severity'], f['message'], f['source_lines']) for f in findings],
                         [('blocking', '漏译了结论', None), ('source_issues', '原文存在 OCR 错误', None)])

    def test_resume_completes_writes_at_each_interruption_without_another_candidate(self):
        for boundary in ('intent', 'document'):
            with self.subTest(boundary=boundary):
                fixture = reading_fixture.ReadingFixture()
                fixture.setUp()
                try:
                    self.check_interruption(fixture, boundary)
                finally:
                    fixture.tearDown()

    def test_unknown_full_target_is_checked_before_it_can_replace_the_intent(self):
        fixture = reading_fixture.ReadingFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.check_interruption(fixture, 'intent', unknown_full=True)

    def check_interruption(self, fixture, boundary, *, unknown_full=False):
        workspace = fixture._workspace()[0]
        source_id = 'fixture-paper'
        base = workspace / 'sources' / source_id / 'reading'
        runtime = MappedRepair()
        host = HostService(workspace, fixture.root / 'host', reading_runtime=runtime)
        stopped = threading.Event()
        write = reading_application._write_document
        phase = 'before'

        def interrupt(path, value):
            nonlocal phase
            write(path, value)
            path = Path(path)
            if path.name == 'preparation.json' and value.get('translation_commit'):
                phase = 'intent'
            elif phase == 'intent' and path.parent.name == 'translations':
                phase = 'document'
            if phase == boundary:
                stopped.set()
                raise InterruptedCommit()

        failures = []
        try:
            with patch.object(reading_application, '_write_document', interrupt), \
                    patch.object(source_translation, '_write_document', interrupt), \
                    patch.object(threading, 'excepthook', lambda args: failures.append(args.exc_value)):
                host.prepare_reading(source_id, request_id='prepare-durable-repair')
                host.reading_workers[source_id].join(5)
            self.assertTrue(stopped.is_set(), host.snapshot()['preparations'][source_id])
            self.assertIsInstance(failures[0], InterruptedCommit)
            pending = host.source_document(source_id)['translation']
            self.assertNotEqual('ready', pending['status'])
            self.assertFalse(host.snapshot()['preparations'][source_id]['ready'])
        finally:
            host.close()

        record_path = base / 'plans/plan-001/records/chunk-002.json'
        sibling_path = record_path.with_name('chunk-001.json')
        sibling = sibling_path.read_bytes()
        note = {'kind': 'thought', 'origin': 'user', 'content': '恢复时保留的笔记。'}
        target = json.loads(record_path.read_text())
        detached = {**target, 'notes': [note], 'translation': '过期的小段记录。'}
        record_path.write_text(json.dumps(detached))
        if unknown_full:
            document_path = base / 'translations/1.json'
            document = json.loads(document_path.read_text())
            segment = next(part for part in document['segments'] if part['text'].startswith('Relocation resolves'))
            segment['text'] = '第三方写入的有效译文。'
            document_path.write_text(json.dumps(document))

        host = HostService(workspace, fixture.root / 'host', reading_runtime=runtime)
        try:
            host.resume_preparation(source_id, request_id='resume-durable-repair')
            host.reading_workers[source_id].join(5)
            status = host.snapshot()['preparations'][source_id]
            self.assertTrue(status['ready'], status)
            translation = host.source_document(source_id)['translation']
            self.assertEqual('ready', translation['status'])
            expected = '第三方写入的有效译文。' if unknown_full else '已复核的局部译文。'
            self.assertIn(expected, translation['chunks'][1]['text'])
            self.assertTrue(any(expected in part['text'] for part in translation['segments']))
            self.assertIn('The alias address keeps source order.', translation['chunks'][0]['text'])
            if unknown_full:
                self.assertNotIn('已复核的局部译文。', str(translation))
                self.assertEqual(['commit_conflict'], [finding['category'] for finding in status['diagnostics']])
            self.assertEqual(3 if unknown_full else 2, runtime.calls.count('check'))
            self.assertEqual(1, runtime.calls.count('translate'))
            self.assertEqual(sibling, sibling_path.read_bytes())
            self.assertEqual(detached, json.loads(record_path.read_text()))
            self.assertNotIn('过期的小段记录。', str(translation))
            stored = json.loads((base / 'preparation.json').read_text())
            self.assertNotIn('translation_commit', stored)
        finally:
            host.close()

    def test_local_repair_keeps_unresolved_and_adjacent_quality_findings(self):
        class Runtime(MappedRepair):
            def check(self, *, chunks, **kwargs):
                self.calls.append('check')
                coverage = [chunk['chunk_id'] for chunk in chunks]
                if self.calls.count('check') != 1:
                    return {'coverage': coverage, 'blocking': {}, 'advisory': {}, 'source_issues': {}}
                first = chunks[0]
                cross_segment = {
                    'category': 'comparison', 'source_lines': [1, 4],
                    'source_quote': '\n'.join(first['source_text'].split('\n')[:4]), 'translation_quote': first['translation'],
                    'message': '跨译段的比较方向尚未核实。'}
                local = {
                    'category': 'terminology', 'source_lines': [4, 4],
                    'source_quote': 'alias address', 'translation_quote': 'alias address',
                    'message': '别名地址需要复核。'}
                adjacent = {'source_lines': [1, 1], 'source_quote': 'Fixture Paper', 'message': '标题措辞建议。'}
                source_issue = {**adjacent, 'category': 'source_ocr', 'message': '标题需要核对 OCR。'}
                return {'coverage': coverage, 'blocking': {'chunk-001': [cross_segment, local]},
                        'advisory': {'chunk-001': [adjacent]}, 'source_issues': {'chunk-001': [source_issue]}}

        fixture = reading_fixture.ReadingFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        runtime = Runtime()
        source_id = 'fixture-paper'
        with closing(HostService(fixture._workspace()[0], fixture.root / 'host', reading_runtime=runtime,
                                 backend_factory=lambda: None)) as host:
            host.prepare_reading(source_id, request_id='prepare-cross-segment-findings')
            host.reading_workers[source_id].join(5)
            status = host.snapshot()['preparations'][source_id]
            self.assertEqual('failed', status['status'], status)
            self.assertEqual(1, runtime.calls.count('translate'), status)
            findings = {item['category'] for item in status['diagnostics']}
            self.assertTrue({'comparison', 'source_ocr', 'other'} <= findings, status)
            self.assertNotIn('terminology', [item['category'] for item in status['diagnostics']
                                            if item['disposition'] == 'unresolved'])
            for version in ({}, {'readingVersion': 1}):
                with self.subTest(version=version):
                    with self.assertRaisesRegex(WorkspaceError, '当前轮次仍在准备'):
                        host.start({'requestId': 'discuss-blocked-segment', 'sourceId': source_id,
                                    'content': '核对比较方向', **version})

    def test_resume_rebuilds_only_the_structurally_invalid_segment(self):
        self.check_corrupted_segment()

    def test_resume_replays_an_interrupted_structural_rebuild_without_dispatch(self):
        self.check_corrupted_segment(interrupt=True)

    def check_corrupted_segment(self, *, interrupt=False):
        fixture = reading_fixture.ReadingFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        workspace = fixture._workspace()[0]
        source_id = 'fixture-paper'

        class Runtime(MappedRepair):
            def check(self, *, chunks, **kwargs):
                self.calls.append('check')
                return {'coverage': [chunk['chunk_id'] for chunk in chunks], 'blocking': {}, 'advisory': {}}

        runtime = Runtime()
        path = workspace / 'sources' / source_id / 'reading/translations/1.json'
        with closing(HostService(workspace, fixture.root / 'host', reading_runtime=runtime)) as host:
            host.prepare_reading(source_id, request_id='prepare-authoritative-segments')
            host.reading_workers[source_id].join(5)
            original = json.loads(path.read_text())
            target = next(segment for segment in original['segments'] if segment['text'].startswith('# Fixture Paper'))
            broken = json.loads(path.read_text())
            next(segment for segment in broken['segments'] if segment['id'] == target['id'])['text'] = '坏掉的标题。'
            path.write_text(json.dumps(broken))
            invalid = host.source_document(source_id)['translation']
            self.assertNotEqual('ready', invalid['status'])
            self.assertNotIn('坏掉的标题。', str(invalid))
            if interrupt:
                write = source_translation._write_document
                failures = []

                def stop_after_document(path, value):
                    write(path, value)
                    if any(segment.get('revised') for segment in value.get('segments', [])):
                        raise InterruptedCommit()

                with patch.object(source_translation, '_write_document', stop_after_document), \
                        patch.object(threading, 'excepthook', lambda args: failures.append(args.exc_value)):
                    host.resume_preparation(source_id, request_id='interrupt-authoritative-recovery')
                    host.reading_workers[source_id].join(5)
                self.assertEqual(1, len(failures))
                self.assertIsInstance(failures[0], InterruptedCommit)
                self.assertFalse(host.snapshot()['preparations'][source_id]['ready'])
        with closing(HostService(workspace, fixture.root / 'host', reading_runtime=runtime)) as host:
            host.resume_preparation(source_id, request_id='resume-authoritative-segments')
            host.reading_workers[source_id].join(5)
            status = host.snapshot()['preparations'][source_id]
            self.assertTrue(status['ready'], status)
            self.assertEqual(1, runtime.calls.count('document'))
            self.assertEqual(1, runtime.calls.count('translate'))
            recovered = json.loads(path.read_text())
            self.assertEqual([part for part in original['segments'] if part['id'] != target['id']],
                             [part for part in recovered['segments'] if part['id'] != target['id']])
            self.assertIn('已复核的局部译文。', str(recovered))

    def test_late_candidate_cannot_overwrite_an_independent_segment_revision(self):
        class Runtime(MappedRepair):
            reviewing = threading.Event()
            release = threading.Event()

            def check(self, *, chunks, **kwargs):
                if chunks[0].get('repair_review'):
                    self.reviewing.set()
                    if not self.release.wait(5):
                        raise TimeoutError('Test did not release candidate')
                return super().check(chunks=chunks, **kwargs)

        fixture = reading_fixture.ReadingFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        workspace = fixture._workspace()[0]
        runtime = Runtime()
        source_id = 'fixture-paper'
        host = HostService(workspace, fixture.root / 'host', reading_runtime=runtime)
        try:
            host.prepare_reading(source_id, request_id='prepare-with-independent-record')
            self.assertTrue(runtime.reviewing.wait(5))
            path = workspace / 'sources' / source_id / 'reading/translations/1.json'
            independent = json.loads(path.read_text())
            target = next(part for part in independent['segments'] if part['text'].startswith('Relocation resolves'))
            target['text'] = '已保存的新版本。'
            path.write_text(json.dumps(independent))
            runtime.release.set()
            host.reading_workers[source_id].join(5)
            self.assertEqual(independent, json.loads(path.read_text()))
            status = host.snapshot()['preparations'][source_id]
            self.assertEqual('failed', status['status'])
            self.assertFalse(status['ready'])
            self.assertNotIn('已复核的局部译文。', str(host.source_document(source_id)['translation']))
        finally:
            runtime.release.set()
            host.close()

    def test_record_only_damage_is_replaced_by_the_trusted_projection_before_quality_check(self):
        self.check_record_only_damage()

    def test_record_only_damage_without_a_full_baseline_regenerates_only_that_range(self):
        self.check_record_only_damage(missing_document=True)

    def test_invalid_certified_record_recovers_in_the_same_reading_plan(self):
        self.check_record_only_damage(certified=True)

    def check_record_only_damage(self, *, missing_document=False, certified=False):
        fixture = reading_fixture.ReadingFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        workspace = fixture._workspace()[0]
        source_id = 'fixture-paper'
        root = workspace / 'sources' / source_id / 'reading'

        class Runtime(MappedRepair):
            seed = True
            checked = []

            def check(self, *, chunks, **kwargs):
                if self.seed:
                    raise RuntimeError('stop after saving initial translations')
                self.checked.extend(chunk['translation'] for chunk in chunks)
                return {'passed': True, 'issues': {}, 'coverage': [chunk['chunk_id'] for chunk in chunks]}

        runtime = Runtime()
        runtime.seed = not certified
        host = HostService(workspace, fixture.root / 'host', reading_runtime=runtime)
        try:
            host.prepare_reading(source_id, request_id='seed-record-only-damage')
            host.reading_workers[source_id].join(5)
            old = host.snapshot()['preparations'][source_id]
            self.assertEqual('ready' if certified else 'failed', old['status'])
            # Emulate the former dual-representation layout before overwriting a detached record.
            for chunk_id in ('chunk-001', 'chunk-002', 'chunk-003'):
                path = root / 'plans/plan-001/records' / f'{chunk_id}.json'
                raw = json.loads(path.read_text())
                view = host.core.reference({'sourceId': source_id, 'planId': 'plan-001', 'chunkId': chunk_id})
                path.write_text(json.dumps({**raw, 'translation': view['translation']}))
            path = root / 'preparation.json'
            run = json.loads(path.read_text())
            run.pop('segment_authority')
            if certified:
                content = host.reading_app.core._content_revision(source_id, run)
                for certificate in (run['check'], run['ready_plans']['plan-001']):
                    certificate.pop('segment_authority')
                    certificate['content_revision'] = content
            path.write_text(json.dumps(run))
        finally:
            host.close()
        path = root / 'plans/plan-001/records/chunk-002.json'
        record = json.loads(path.read_text())
        trusted = record['translation']
        damaged = trusted.replace('## Runtime', '# Runtime')
        self.assertNotEqual(trusted, damaged)
        path.write_text(json.dumps({**record, 'translation': damaged}))
        if missing_document:
            (root / 'translations/1.json').unlink()
        runtime.seed = False
        runtime.checked.clear()
        host = HostService(workspace, fixture.root / 'host', reading_runtime=runtime)
        try:
            if certified:
                self.assertEqual('commit_conflict', host.snapshot()['preparations'][source_id]['status'])
            host.resume_preparation(source_id, request_id='repair-record-only-damage')
            host.reading_workers[source_id].join(5)
            result = host.source_document(source_id)['translation']
            self.assertEqual('ready', result['status'])
            self.assertEqual(old['plan_id'], result['planId'])
            current = result['chunks'][1]['text']
            if missing_document:
                self.assertEqual(trusted, current.split('已复核的局部译文。')[0].rstrip())
                self.assertTrue(current.endswith('已复核的局部译文。'))
            else:
                self.assertEqual(trusted, current)
            self.assertIn(current, runtime.checked)
            self.assertNotIn(damaged, runtime.checked)
            self.assertEqual(1, runtime.calls.count('document'))
            self.assertEqual(int(missing_document), runtime.calls.count('translate'))
        finally:
            host.close()


class LegacyQueueTests(unittest.TestCase):
    def test_nine_queued_repairs_reclassify_every_opinion_and_preserve_the_published_source(self):
        from tempfile import TemporaryDirectory

        from test_blog_host import ControlledBlogRuntime, ParserDouble
        from test_stage4_reading import PlanningRuntime

        class Parser(ParserDouble):
            calls = 0

            def parse(self, source, candidate, **kwargs):
                self.calls += 1
                result = super().parse(source, candidate, **kwargs)
                content = candidate / 'content.md'
                added = '\n\n'.join(f'Case {i} uses $S_{{t - 1}}$.' for i in range(4, 11))
                content.write_text(content.read_text() + '\n\n' + added + '\n', encoding='utf-8')
                return result

        class Runtime(PlanningRuntime):
            def __init__(self):
                ranges = [(1, 6, '1 Introduction'), (7, 12, '2 Method'), (13, 15, '3 Experiments')]
                ranges.extend((2 * i + 8, 2 * i + 9, '3 Experiments') for i in range(4, 11))
                super().__init__({'chunks': [
                    {'source_lines': [first, last], 'section_path': ['Fixture Paper', section],
                     'images': ['images/image-001.png'] if section == '2 Method' else []}
                    for first, last, section in ranges]})
                self.seed = True
                self.reviews = []

            def translate_document(self, *, segments, **kwargs):
                self.calls.append('document')
                return [{'id': segment['id'], 'text': segment['source_text'].replace(' ', '  ', 1)}
                        if 'Case ' in segment['source_text'] else {'id': segment['id'], 'text': segment['source_text']
                            .replace('Figure 1 shows', 'Figure 1  shows').replace('Table 1 reports', 'Table 1  reports')}
                        for segment in segments]

            def check(self, *, chunks, **kwargs):
                if self.seed:
                    raise RuntimeError('interrupt after writing the baseline')
                self.reviews.append({chunk['chunk_id']: chunk.get('repair_review') for chunk in chunks})
                return super().check(chunks=chunks, **kwargs)

        with TemporaryDirectory() as directory:
            home = Path(directory)
            runtime = Runtime()
            parser = Parser()
            blog = ControlledBlogRuntime()

            def start():
                return HostService(home / 'knowledge-base', home / 'host', reading_runtime=runtime,
                                   ingestion_parser=parser, blog_runtime=blog)

            host = start()
            original = home / 'fixture.pdf'
            original.write_bytes(b'%PDF synthetic recovery fixture')
            try:
                item = host.inbox_stage_file(original)
                batch = host.batch_start([item['item_id']], request_id='upload-nine-legacy-repairs',
                                        generate_blog=True, prepare_reading=True)
                host.batch_workers[batch['batchId']].join(10)
                item, = host.batch_list()[0]['items']
                self.assertEqual('partial', item['status'])
                key = item['sourceId']
                published = host.blog_status(key)
                html = host.blog_html(key).read_bytes()
                base = host.workspace / 'sources' / key / 'reading'
            finally:
                host.close()

            path = base / 'preparation.json'
            run = json.loads(path.read_text())
            run.pop('segment_authority')
            plan = base / 'plans' / run['plan_id']
            rows = [json.loads(row) for row in (plan / 'chunks.jsonl').read_text().splitlines()]
            document = source_translation.SourceTranslation(base.parent, base.parent / 'parser-bundle',
                                                            key, run['bundle'], 1)
            asset = document.load()
            queue = {}
            issues = {}
            invalid = {'chunk-004', 'chunk-008', 'chunk-010'}
            for chunk in rows:
                chunk_id = chunk['chunk_id']
                record_path = plan / 'records' / f'{chunk_id}.json'
                record = {**json.loads(record_path.read_text()),
                          'translation': document.render(asset['segments'], *document.interval(chunk['source_lines']))}
                if chunk_id == rows[0]['chunk_id']:
                    record_path.write_text(json.dumps(record))
                    continue
                candidate = record['translation'].replace('  ', ' ', 1)
                if chunk_id in invalid:
                    candidate = candidate.replace('$S_{t - 1}$', '$t$')
                self.assertNotEqual(record['translation'], candidate)
                record_path.write_text(json.dumps({**record, 'translation': candidate}))
                queue[chunk_id] = [chunk['source_lines'], candidate]
                issues[chunk_id] = f'{chunk_id} 删掉多余空格。'
            run.update(document_repairs=queue,
                       check={'passed': False, 'coverage': [row['chunk_id'] for row in rows], 'issues': issues})
            path.write_text(json.dumps(run))
            runtime.seed = False
            host = start()
            try:
                host.batch_control(batch['batchId'], 'retry-item', request_id='retry-nine-legacy-repairs', item_id=item['itemId'])
                host.batch_workers[batch['batchId']].join(10)
                self.assertEqual('completed', host.batch_list()[0]['status'])
                prep = host.snapshot()['preparations'][key]
                self.assertTrue(prep['ready'], prep)
                dispositions = {finding['chunk_id']: finding['disposition']
                                for finding in prep['diagnostics'] if finding['stage'] == 'repair'}
                self.assertEqual(invalid, {key for key, result in dispositions.items() if result == 'quarantined'})
                self.assertEqual(6, sum(result == 'verified' for result in dispositions.values()))
                self.assertEqual(invalid, {finding['chunk_id'] for finding in prep['diagnostics']
                                           if finding['severity'] == 'advisory' and finding['category'] == 'format'})
                baseline, *targeted = runtime.reviews
                def assert_old_issue(key, review):
                    self.assertEqual([('format', issues[key])],
                        [(issue['category'], issue['message']) for issue in review['original_issues']])

                for chunk_id in issues:
                    assert_old_issue(chunk_id, baseline[chunk_id])
                self.assertEqual(6, len(targeted))
                for review in targeted:
                    (chunk_id, opinion), = review.items()
                    assert_old_issue(chunk_id, opinion)
                translation = host.source_document(key)['translation']
                self.assertEqual('ready', translation['status'])
                for chunk in translation['chunks']:
                    if chunk['id'] in invalid:
                        self.assertIn('$S_{t - 1}$', chunk['text'])
                replay = host.batch_control(batch['batchId'], 'retry-item',
                    request_id='retry-nine-legacy-repairs', item_id=item['itemId'])
                self.assertEqual('completed', replay['status'])
                self.assertEqual(translation, host.source_document(key)['translation'])
                self.assertEqual(original.read_bytes(), (base.parent / 'parser-bundle/source.pdf').read_bytes())
                self.assertEqual(html, host.blog_html(key).read_bytes())
                self.assertEqual(published, host.blog_status(key))
                self.assertEqual(1, parser.calls)
                self.assertEqual(1, len(blog.calls))
                self.assertEqual(1, runtime.calls.count('document'))
                self.assertNotIn('translate', runtime.calls)
            finally:
                host.close()
