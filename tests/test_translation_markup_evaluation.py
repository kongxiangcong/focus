"""Paired translations of paraphrases from Zhang et al., arXiv:2609.32114."""
from collections import Counter
import re
import unittest

from core.source_markdown import normalize_translation_spacing
from core.source_translation import SourceTranslation, TranslationIssue
from core.translation_quality import normalize_quality_report


STATE_SOURCE = ('At step $t$, $K_t$ and $V_t$ update the previous state $S_{t-1}$. '
                'The output uses $Q_t$ and the updated state $S_t$.')
COMPARISON_SOURCE = (r'On AFM-4.5B, HA-NPU speeds up requests by up to $2.03\times$ relative to vLLM-Ascend '
                     r'and up to $1.27\times$ relative to FlashQLA.')

# The semantic labels and finding text are human adjudications. Core receives
# the findings through the same structured-report validator used in preparation.
PAPER_CASES = (
    ('state-reordered', STATE_SOURCE,
     '先让 $K_t$ 和 $V_t$ 更新旧状态 $S_{t-1}$。在第 $t$ 步，输出由 $Q_t$ 与更新后的 $S_t$ 得到。',
     False, None),
    ('state-roles-reversed', STATE_SOURCE,
     '在第 $t$ 步，用 $K_t$ 和 $V_t$ 算出新状态 $S_{t-1}$，再把 $Q_t$ 与旧状态 $S_t$ 组合得到输出。',
     True, ('reversal', '译文交换了更新前后的状态，导致更新和输出引用了错误的状态。',
            'the previous state $S_{t-1}$', '新状态 $S_{t-1}$')),
    ('comparison-reordered', COMPARISON_SOURCE,
     r'在 AFM-4.5B 上，以 vLLM-Ascend 和 FlashQLA 为基线，HA-NPU 的加速上限分别是 $2.03\times$ 和 $1.27\times$。',
     True, None),
    ('comparison-direction-reversed', COMPARISON_SOURCE,
     r'在 AFM-4.5B 上，以 HA-NPU 为基线，vLLM-Ascend 和 FlashQLA 的加速上限分别是 $2.03\times$ 和 $1.27\times$。',
     True, ('comparison', '译文交换了 HA-NPU 与两个基线，反转了延迟对比方向。',
            'HA-NPU speeds up requests', '以 HA-NPU 为基线')),
)

CONTROL_SOURCE = 'Repeat $x$ and $x$.\n\n```python\nprint(1)\n```\n\n' r'Keep $\text{a b}$.'
CONTROL_TRANSLATION = '重复 $x$ 和 $x$。\n\n```python\nprint(1)\n```\n\n' r'保留 $\text{a b}$。'
CONTROL_CASES = (
    ('retained', CONTROL_TRANSLATION, [], Counter({'$x$': 2, r'$\text{a b}$': 1})),
    ('missing-repeat', CONTROL_TRANSLATION.replace(' 和 $x$', ''),
     [('inline_math', 'missing', '$x$', None)], Counter({'$x$': 1, r'$\text{a b}$': 1})),
    ('extra-repeat', CONTROL_TRANSLATION.replace(' 和 $x$', '、$x$ 和 $x$'),
     [('inline_math', 'added', None, '$x$')], Counter({'$x$': 3, r'$\text{a b}$': 1})),
    ('changed-code', CONTROL_TRANSLATION.replace('print(1)', 'print(2)'),
     [('verbatim', 'replaced', '```python\nprint(1)\n```', '```python\nprint(2)\n```')],
     Counter({'$x$': 2, r'$\text{a b}$': 1})),
    ('changed-tex-space', CONTROL_TRANSLATION.replace('a b', 'ab'),
     [('inline_math', 'replaced', r'$\text{a b}$', r'$\text{ab}$')], Counter({'$x$': 2, r'$\text{ab}$': 1})),
)


def markup_differences(source, candidate):
    try:
        SourceTranslation.validate_markup(source, candidate)
    except TranslationIssue as exc:
        return [(item['category'], item['change'], item['expected'], item['actual'])
                for item in exc.issue['differences']]
    return []


def formula_counts(text):
    # All paper and control examples use one-line dollar math without literal dollars.
    return Counter(re.findall(r'\$[^$\n]+\$', text))


def adjudicated_report(source, candidate, finding):
    chunk = {'chunk_id': 'example', 'status': 'translated', 'source_lines': [1, 1],
             'source_text': source, 'translation': candidate}
    findings = {}
    if finding:
        category, message, source_quote, translation_quote = finding
        findings['example'] = [{'category': category, 'message': message,
                                'source_quote': source_quote, 'translation_quote': translation_quote}]
    # Verify that Core treats the grounded category as blocking even if a
    # caller submits the finding in the advisory group.
    return normalize_quality_report({'coverage': ['example'], 'blocking': {}, 'advisory': findings}, [chunk])


class TranslationMarkupEvaluationTests(unittest.TestCase):
    def test_paper_pairs_distinguish_ordered_markup_from_adjudicated_meaning(self):
        discrepancies = []
        for name, source, candidate, expected_structural_pass, finding in PAPER_CASES:
            with self.subTest(example=name):
                structural_pass = not markup_differences(source, candidate)
                self.assertEqual(expected_structural_pass, structural_pass)
                self.assertEqual(formula_counts(source), formula_counts(candidate))
                review = adjudicated_report(source, candidate, finding)
                self.assertEqual(finding is None, review['passed'])
                if finding:
                    self.assertEqual(finding[0], review['blocking']['example'][0]['category'])
                if structural_pass != review['passed']:
                    discrepancies.append(name)
        self.assertEqual(['state-reordered', 'state-roles-reversed', 'comparison-direction-reversed'], discrepancies)

    def test_indented_and_blockquote_code_stays_byte_exact(self):
        for block in ('    value = "甲  乙"', '> ```\n> value = "甲  乙"\n> ```'):
            with self.subTest(block=block):
                original = f'English prose.\n\n{block}'
                translated = f'中文  正文。\n\n{block}'
                SourceTranslation.validate_markup(original, translated)
                self.assertEqual('verbatim', markup_differences(original, translated.replace('甲  乙', '甲乙'))[0][0])
                self.assertEqual(f'中文正文。\n\n{block}', normalize_translation_spacing(translated))

    def test_images_may_move_relative_to_math(self):
        source = '![Architecture](images/a.png) relates to $x$.'
        translated = '$x$ 对应 ![Architecture](images/a.png)。'
        self.assertEqual([], markup_differences(source, translated))

    def test_repeat_count_code_and_meaningful_tex_space_remain_strict(self):
        for name, candidate, differences, counts in CONTROL_CASES:
            with self.subTest(example=name):
                self.assertEqual(differences, markup_differences(CONTROL_SOURCE, candidate))
                self.assertEqual(counts, formula_counts(candidate))
