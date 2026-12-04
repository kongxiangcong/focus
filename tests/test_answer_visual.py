import unittest
from host.answer_visual import validate_visual, VisualRejected

SCOPE = dict(sourceId='paper', bundleVersion='v', discussionId='d', messageId='m', answerRevision='r')
PAPER = "Condition: ImageNet validation\n\n| Model | Top-1 (%) |\n| --- | --- |\n| A | １,２３４.５０ |\n| B | — |"
POINT = dict(method='A', metric='Top-1', unit='%', value='1234.50', row='A', column='Top-1 (%)', evidenceId='a')

def evidence(key, line, quote):
    return dict(**SCOPE, evidenceId=key, sourceLines=[line, line], quote={'exact': quote}, relation='supports')

def chart(points):
    return dict(schemaVersion=1, blocks=[dict(type='chart', id='c', title='Accuracy', chartType='bar',
        condition='ImageNet validation', series=[dict(name='Top-1', points=points)])])

class AnswerVisualTests(unittest.TestCase):
    def test_table_points_require_exact_cited_cells_unit_condition_and_metric(self):
        refs = [evidence('a', 5, '| A | １,２３４.５０ |'), evidence('b', 6, '| B | — |')]
        submission = chart([POINT, dict(POINT, row='B', method='B', value=None, evidenceId='b')])
        self.assertEqual(submission['blocks'], validate_visual(SCOPE, submission, refs, PAPER)['blocks'])
        for change in [dict(value='1234.51'), dict(column='Top-2'), dict(unit='ms'), dict(method='B'),
                       dict(metric='Top-2'), dict(evidenceId='b'), dict(action='open')]:
            with self.subTest(change=change), self.assertRaises(VisualRejected):
                validate_visual(SCOPE, chart([dict(POINT, **change)]), refs, PAPER)

class SubmissionTests(unittest.TestCase):
    def test_only_tool_submission_not_assistant_text_can_publish(self):
        import queue
        from host.candidates import CandidateTurns
        from host.answer_visual import TOOL
        class Backend:
            closed = False
            def __init__(self):
                self.events = queue.Queue()
            def open_session(self, *args, **kwargs): pass
            def start_turn(self, **kwargs):
                self.events.put({'id': 1, 'method': 'tool/call', 'params': {'tool': TOOL['name'], 'arguments': {'schemaVersion': 1, 'blocks': []}}})
                self.events.put({'method': 'message/completed', 'params': {'itemId': 'm', 'text': '{"blocks":["invented"]}'}})
                self.events.put({'method': 'turn/completed', 'params': {'status': 'completed'}})
            def close(self): self.closed = True
            def send(self, reply): pass
        result = CandidateTurns(lambda **kwargs: Backend()).run_submission('q', instructions='i', tool=TOOL, scope='s', timeout=1)
        self.assertEqual(({'schemaVersion': 1, 'blocks': []}, None), result)

class FlowTests(unittest.TestCase):
    def test_direction_and_support_quote_are_required_even_when_all_labels_exist(self):
        quote = 'We adopt the second nonlinearity after the addition'
        nodes = [dict(id='a', label='addition'), dict(id='b', label='second nonlinearity')]
        edge = {'from': 'a', 'to': 'b', 'relation': 'after', 'evidenceId': 'e'}
        flow = dict(type='flow', id='f', title='Method', arrowMeaning='precedes', nodes=nodes, edges=[edge])
        submission = dict(schemaVersion=1, blocks=[flow])
        refs = [evidence('e', 1, quote)]
        self.assertTrue(validate_visual(SCOPE, submission, refs, quote)['blocks'])
        for change in [{'from': 'b', 'to': 'a'}, {'relation': 'adopt'}, {'evidenceId': 'other'}]:
            with self.subTest(change=change), self.assertRaises(VisualRejected):
                validate_visual(SCOPE, dict(submission, blocks=[dict(flow, edges=[dict(edge, **change)])]), refs, quote)


class TableBoundaries(unittest.TestCase):
    def test_cross_page_footnoted_categorical_line_and_conditional_subgroup_fall_back(self):
        refs = [evidence('a', 5, '| A | １,２３４.５０ |')]
        for paper, submission, locations in [
            (PAPER, chart([POINT]), [(3, 4, 1), (5, 6, 2)]),
            (PAPER + '\n\nNote: A uses a different split.', chart([POINT]), []),
            (PAPER, {**chart([POINT]), 'blocks': [dict(chart([POINT])['blocks'][0], chartType='line')]}, []),
            (PAPER.replace(' | Top-1 (%) |', ' | Top-1 (%) | Split |').replace('| --- | --- |', '| --- | --- | --- |')
                  .replace(' | １,２３４.５０ |', ' | １,２３４.５０ | train |').replace(' | — |', ' | — | test |'),
             chart([POINT]), []),
        ]:
            with self.subTest(paper=paper), self.assertRaises(VisualRejected):
                validate_visual(SCOPE, submission, refs, paper, pages=locations)


class TaskDeadlineTests(unittest.TestCase):
    def test_timeout_includes_factory_setup_and_late_backend_is_closed(self):
        import threading
        import time
        from host.candidates import CandidateTurns
        from host.answer_visual import TOOL
        release, closed = threading.Event(), threading.Event()
        class Runtime:
            def close(self): closed.set()
        def slow_factory(**kwargs):
            release.wait(2)
            return Runtime()
        turns = CandidateTurns(slow_factory)
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            turns.run_submission('q', instructions='i', tool=TOOL, scope='slow', timeout=.1)
        self.assertLess(time.monotonic() - started, .8)
        release.set()
        self.assertTrue(closed.wait(1))

class QuantitativeSourceTests(unittest.TestCase):
    def test_unit_cannot_be_taken_from_digits_and_rows_with_different_batch_sizes_cannot_be_pooled(self):
        for header, rows, changes in [
            ('Score', ['| A | 95 |'], dict(metric='Score', column='Score', unit='5', value='9')),
            ('Score (%) | Batch size', ['| A | 95 | 32 |', '| B | 97 | 256 |'],
             dict(metric='Score', column='Score (%)', unit='%', value='95')),
        ]:
            paper = '\n'.join(['Condition: ImageNet validation', '', '| Model | ' + header + ' |',
                                '| --- |' + ' --- |' * len(header.split('|')), *rows])
            points = [dict(POINT, **changes)]
            if len(rows) > 1:
                points.append(dict(points[0], method='B', row='B', value='97', evidenceId='b'))
            refs = [evidence(key, i + 5, row) for i, (key, row) in enumerate(zip('ab', rows))]
            with self.subTest(header=header), self.assertRaises(VisualRejected):
                validate_visual(SCOPE, chart(points), refs, paper)

class EndpointSemanticsTests(unittest.TestCase):
    def test_published_edges_connect_both_endpoints_and_explain_verified_direction(self):
        for quote, source, target, orphan in [
            ('Encoder no longer feeds Decoder', 'Encoder', 'Decoder', False),
            ('Stage A feeds a buffer and is independent of Stage B', 'Stage A', 'Stage B', False),
            ('Encoder feeds PreDecoder', 'Encoder', 'Decoder', False),
            ('Encoder feeds Decoder', 'Encoder', 'Decoder', True),
            ('Encoder feeds Decoder', 'Encoder', 'Decoder', False),
        ]:
            nodes = [dict(id='a', label=source), dict(id='b', label=target)]
            if orphan:
                nodes.append(dict(id='c', label='Invented'))
            edge = {'from': 'a', 'to': 'b', 'relation': 'feeds', 'evidenceId': 'e'}
            flow = dict(type='flow', id='f', title='Data flow', arrowMeaning='The target feeds the source',
                        nodes=nodes, edges=[edge])
            def validate():
                return validate_visual(SCOPE, dict(schemaVersion=1, blocks=[flow]), [evidence('e', 1, quote)], quote)
            with self.subTest(quote=quote, orphan=orphan):
                if quote == 'Encoder feeds Decoder' and not orphan:
                    self.assertEqual('Input flows from source to target', validate()['blocks'][0]['arrowMeaning'])
                else:
                    with self.assertRaises(VisualRejected):
                        validate()

class SharedContractTests(unittest.TestCase):
    def test_shared_structural_cases(self):
        import json
        from pathlib import Path
        cases = json.loads((Path(__file__).parent / 'fixtures/answer-visual-contract.json').read_text())
        for case in cases:
            scope, record = dict(SCOPE), chart([POINT])
            field = case['field']
            (scope if field in scope else record['blocks'][0])[field] = case['value']
            ref = dict(evidence('a', 5, '| A | １,２３４.５０ |'), **scope)
            with self.subTest(case=case):
                try:
                    validate_visual(scope, record, [ref], PAPER)
                    valid = True
                except VisualRejected:
                    valid = False
                self.assertEqual(case['valid'], valid)

class MultiMetricTests(unittest.TestCase):
    def test_accuracy_and_latency_in_one_table_support_two_independent_charts(self):
        rows = ['| A | 95 | 8 |', '| B | 91 | 6 |']
        paper = '\n'.join(['Condition: ImageNet validation', '', '| Model | Accuracy (%) | Latency (ms) |',
                            '| --- | --- | --- |', *rows])
        refs = [evidence(key, i + 5, row) for i, (key, row) in enumerate(zip('ab', rows))]
        blocks = []
        for metric, unit, values in [('Accuracy', '%', ['95', '91']), ('Latency', 'ms', ['8', '6'])]:
            points = [dict(POINT, row=m, method=m, metric=metric, unit=unit, column=f'{metric} ({unit})',
                           value=v, evidenceId=m.lower()) for m, v in zip('AB', values)]
            blocks.append(dict(chart(points)['blocks'][0], id=metric))
        self.assertEqual(blocks, validate_visual(SCOPE, dict(schemaVersion=1, blocks=blocks), refs, paper)['blocks'])
