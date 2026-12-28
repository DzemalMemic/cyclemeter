"""Regression tests for the Walsh median-interval diagnostic."""

import math
import unittest

import numpy as np

from experiment import FAMILY, summarize
from walsh import critical_indices, diagnose, interval, process_shape, resolution


def signed_rank_counts(n):
    """Count subsets with each possible rank sum using arbitrary-precision integers."""
    counts = [1]
    for rank in range(1, n + 1):
        counts.extend([0] * rank)
        for total in range(len(counts) - 1, rank - 1, -1):
            counts[total] += counts[total - rank]
    return counts


class CriticalIndicesTests(unittest.TestCase):
    """Validate the eligibility window and the exact family-adjusted cutoff."""

    def test_table_matches_dp_at_n24_and_above_60(self):
        """n=24 and n=64 cutoffs match an independent DP convolution."""
        table = critical_indices([24, 64])
        for n in (24, 64):
            counts = signed_rank_counts(n)
            k = table[n]
            tail = sum(counts[: k + 1])
            self.assertLessEqual(40 * FAMILY * tail, 2**n)
            self.assertGreater(40 * FAMILY * (tail + counts[k + 1]), 2**n)

    def test_ineligible_process_counts_omitted(self):
        """Counts strictly below 24 or strictly above 2048 are not tabled."""
        table = critical_indices([1, 23, 24, 2049, 4096])
        self.assertNotIn(1, table)
        self.assertNotIn(23, table)
        self.assertNotIn(2049, table)
        self.assertNotIn(4096, table)
        self.assertIn(24, table)


class IntervalTests(unittest.TestCase):
    """Cover log-space pseudomedian construction and all rejection paths."""

    def setUp(self):
        """Prepare the n=24 cutoff and a benign sample of 24 vote percentages."""
        self.indices = critical_indices([24])
        rng = np.random.default_rng(20261228)
        self.votes = rng.uniform(0.2, 3.0, 24).tolist()

    def test_rejects_zero_nonfinite_and_below_minus_hundred(self):
        """Any zero, non-finite, or v<=-100 vote disables the interval."""
        for bad in (0.0, -100.0, -150.0, float("inf"), float("nan")):
            votes = list(self.votes)
            votes[3] = bad
            self.assertIsNone(interval(votes, self.indices))

    def test_rejects_duplicate_absolute_log(self):
        """Reciprocal pairs collide in |log1p(v/100)| and must be rejected."""
        votes = list(self.votes)
        votes[0] = 100.0
        votes[1] = -50.0
        self.assertIsNone(interval(votes, self.indices))
        votes[1] = votes[0]
        self.assertIsNone(interval(votes, self.indices))

    def test_median_uses_upper_triangle_including_diagonal(self):
        """Pseudomedian averages the two middle log-pair means over i<=j."""
        logs = np.log1p(np.asarray(self.votes) / 100.0)
        pairs = sorted(
            0.5 * (logs[i] + logs[j]) for i in range(24) for j in range(i, 24)
        )
        self.assertEqual(len(pairs), 24 * 25 // 2)
        half = len(pairs) // 2
        expected = 0.5 * (pairs[half - 1] + pairs[half])
        lo, mid, hi = interval(self.votes, self.indices)
        self.assertAlmostEqual(mid, 100.0 * math.expm1(expected), places=9)

        k = self.indices[24]
        self.assertAlmostEqual(lo, 100.0 * math.expm1(pairs[k]), places=9)
        self.assertAlmostEqual(hi, 100.0 * math.expm1(pairs[-1 - k]), places=9)

    def test_sign_reciprocity_under_log_negation(self):
        """Mirroring votes via v'=-100v/(100+v) inverts the interval endpoints."""
        lo, mid, hi = interval(self.votes, self.indices)
        mirror = [-100.0 * v / (100.0 + v) for v in self.votes]
        lo2, mid2, hi2 = interval(mirror, self.indices)
        self.assertAlmostEqual(lo2, -100.0 * hi / (100.0 + hi), places=9)
        self.assertAlmostEqual(mid2, -100.0 * mid / (100.0 + mid), places=9)
        self.assertAlmostEqual(hi2, -100.0 * lo / (100.0 + lo), places=9)

    def test_ineligible_count_returns_none(self):
        """Samples of size 23 have no tabled cutoff and yield None."""
        votes = list(np.linspace(0.1, 2.3, 23))
        self.assertIsNone(interval(votes, critical_indices([23])))


class ResolutionTests(unittest.TestCase):
    """Verify the strict two-sided boundary and the max() aggregation."""

    def test_centering_includes_zero_endpoints(self):
        """A/A can touch zero, but an interval strictly on one side fails."""
        self.assertEqual(resolution(0.0, 1.0), 100 / 101)
        self.assertEqual(resolution(-1.0, 0.0), 100 / 99)
        self.assertIsNone(resolution(0.2, 1.0))
        self.assertIsNone(resolution(-1.0, -0.2))

    def test_missing_interval_returns_none(self):
        """None endpoints propagate to a None resolution."""
        self.assertIsNone(resolution(None, None))

    def test_reports_worse_of_two_directions(self):
        """Resolution is the larger of -100L/(100+L) and 100H/(100+H)."""
        low, high = -0.5, 2.0
        expected = max(-100.0 * low / (100.0 + low), 100.0 * high / (100.0 + high))
        self.assertAlmostEqual(resolution(low, high), expected, places=12)


class DiagnoseTests(unittest.TestCase):
    """Confirm diagnose honours summarize gates without altering primary verdicts."""

    def test_elapsed_gate_crossed_exactly_at_budget(self):
        """The final attempt can reach the budget exactly at 24 valid processes."""
        votes = [0.5 + 0.01 * i for i in range(24)]
        indices = critical_indices({24})
        under_budget = [((18.0 - 0.1) / 24, v) for v in votes]
        at_budget = [(18.0 / 24, v) for v in votes]

        self.assertIsNone(diagnose(under_budget, 10001, indices)["low_pct"])

        reached = diagnose(at_budget, 10001, indices)
        self.assertIsNotNone(reached["low_pct"])
        self.assertIsNotNone(reached["median_pct"])
        self.assertIsNotNone(reached["high_pct"])
        self.assertAlmostEqual(
            reached["width_pp"], reached["high_pct"] - reached["low_pct"]
        )
        self.assertLessEqual(reached["low_pct"], reached["median_pct"])
        self.assertLessEqual(reached["median_pct"], reached["high_pct"])

        # Pair gate: exactly 23 stays INCONCLUSIVE, exactly 24 passes, with
        # elapsed well above 18 s so only the pair count is at issue.
        records = [(1.0, v) for v in votes]
        below_pair_gate = summarize(records[:23], 10001)
        at_pair_gate = summarize(records, 10001)
        self.assertEqual(below_pair_gate["status"], "INCONCLUSIVE")
        self.assertNotIn("low_pct", below_pair_gate)
        self.assertIn("low_pct", at_pair_gate)

    def test_coverage_gate_crossed_exactly_at_ninety_percent(self):
        """Keep discarded processes in the denominator for the 90% gate."""
        pairs = [0.4 + 0.013 * i for i in range(27)]
        indices = critical_indices({26, 27})
        just_short = [(1.0, v) for v in pairs[:26]] + [(1.0, None)] * 4
        at_ninety = [(1.0, v) for v in pairs] + [(1.0, None)] * 3

        short_result = diagnose(just_short, 10001, indices)
        self.assertIsNone(short_result["low_pct"])
        self.assertIsNone(short_result["median_pct"])
        self.assertIsNone(short_result["high_pct"])
        self.assertIsNone(short_result["width_pp"])

        passed = diagnose(at_ninety, 10001, indices)
        self.assertIsNotNone(passed["low_pct"])
        self.assertIsNotNone(passed["high_pct"])
        self.assertIsNotNone(passed["median_pct"])
        self.assertGreater(passed["high_pct"], passed["low_pct"])
        self.assertAlmostEqual(
            passed["width_pp"], passed["high_pct"] - passed["low_pct"]
        )

    def test_diagnostic_cannot_promote_primary_inconclusive(self):
        """An asymmetric sample can make the diagnostic look more decisive."""
        votes = [-0.001 * i for i in range(1, 5)] + [
            0.01 + 0.001 * i for i in range(20)
        ]
        records = [(1.0, vote) for vote in votes]
        primary = summarize(records, 10001)
        self.assertEqual(primary["status"], "INCONCLUSIVE")
        self.assertGreater(
            diagnose(records, 10001, critical_indices([24]))["low_pct"], 0
        )
        self.assertEqual(summarize(records, 10001), primary)


class ProcessShapeTests(unittest.TestCase):
    """Check descriptive diagnostics independently of inference."""

    def test_order_affects_lag_but_not_symmetry(self):
        """Use symmetric log ratios in two orders and skip an ineligible process."""
        rows = [(1, 100 * math.expm1(i / 100)) for i in (-2, -1, 1, 2)]
        ordered = process_shape([*rows[:2], (1, None), *rows[2:]])
        alternating = process_shape([rows[i] for i in (0, 3, 1, 2)])
        for shape in (ordered, alternating):
            self.assertAlmostEqual(shape["aa_log_asymmetry"], 0)
        self.assertGreater(ordered["aa_log_lag_one"], 0)
        self.assertLess(alternating["aa_log_lag_one"], 0)

    def test_missing_or_constant_votes_do_not_imply_independence(self):
        """An undefined correlation or quantile ratio stays unavailable."""
        for rows in ([], [(1, None)], [(1, 0.1)] * 24):
            self.assertEqual(
                process_shape(rows), dict(aa_log_lag_one=None, aa_log_asymmetry=None)
            )
