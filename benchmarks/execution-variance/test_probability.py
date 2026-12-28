import itertools
import math
import unittest

from compare_reports import median_interval
from experiment import FAMILY
from probability import analyze, probability


# Groups tests that probe how sensitive the median_interval and analyze helpers are to sign flips
# and scale changes when the population median sits near zero.
class ConditionalSensitivity(unittest.TestCase):
    # Enumerates every sign assignment over twelve nonzero logs and asserts the fraction whose
    # median interval straddles zero within one shift matches probability(24, 4, 12), validating the
    # combinatorial reference.
    def test_exact_agreement_with_all_label_flips_including_zero_and_ties(self):
        # Logs exactly on the shift boundary stay nonpositive when negative.
        magnitudes = [1, 1, 1, 1, 2, 2, 2, 3, 3, 3, 3, 3] + [0] * 12
        hits = 0
        for signs in itertools.product([-1, 1], repeat=12):
            x = [a * b for a, b in zip(magnitudes, signs)] + [0] * 12
            lo, _, hi = median_interval(x, FAMILY)
            hits += lo <= 0 <= hi and lo + 2 > 0
        self.assertGreater(hits, 0)
        self.assertLess(hits, 2**12)
        self.assertEqual(hits / 2**12, probability(24, 4, 12))

    # Negate the log shifts and check that both results are unchanged, the threshold stays below
    # 0.01 and all-zero inputs return probability one and threshold zero.
    def test_symmetric_sign_and_scale_threshold(self):
        x = [0.00004, 0.00009, 0.0003, 0.00001] * 50
        a = analyze([100 * math.expm1(t) for t in x])
        b = analyze([100 * math.expm1(-t) for t in x])
        self.assertAlmostEqual(a[0], b[0])
        self.assertAlmostEqual(a[1], b[1])
        self.assertLess(a[1], 0.01)
        self.assertEqual(analyze([0.0] * 100), (1.0, 0.0))
