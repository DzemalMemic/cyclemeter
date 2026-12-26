import math
import unittest

import state_study as study


class MatchGroupTests(unittest.TestCase):
    def test_returns_empty_when_fewer_than_three_complete_quartets(self):
        order = "ABBABAAB" * 2
        counts = [100.01 if c == "B" else 100.0 for c in order]
        probes = [1] * 16
        # Invalidate quartets 0 and 1: only 2 complete remain.
        counts[0] = 0
        probes[5] = float("inf")
        self.assertEqual(study.match_group(order, counts, probes), [])

    def test_exact_b_shift_of_one_basis_point(self):
        order = "ABBABAAB" * 2
        counts = [100.01 if c == "B" else 100.0 for c in order]
        probes = [1] * 16
        result = study.match_group(order, counts, probes)
        expected = math.log(100.01 / 100.0)
        self.assertEqual(len(result), 8)
        for value in sorted(result):
            self.assertAlmostEqual(value, expected, places=12)

    def test_three_complete_quartets_survive_one_incomplete(self):
        order = "ABBABAAB" * 2
        counts = [100.01 if c == "B" else 100.0 for c in order]
        probes = [1] * 16
        probes[1] = float("nan")  # Removes quartet 0 only.
        result = study.match_group(order, counts, probes)
        expected = math.log(100.01 / 100.0)
        self.assertEqual(len(result), 6)
        self.assertEqual(
            sorted(f"{v:.12f}" for v in result),
            sorted([f"{expected:.12f}"] * 6),
        )

    def test_rank_matching_is_stable_and_independent_of_outcome(self):
        order = "ABBABAAB" * 2
        counts = list(range(1, 17))
        probes = [1] * 16
        # Reverse two B ranks only in the AB stratum. All other ties retain time order.
        probes[1] = 2
        expected = [8 / 1, 10 / 7, 16 / 9, 2 / 15, 3 / 4, 5 / 6, 11 / 12, 13 / 14]
        values = study.match_group(order, counts, probes)
        for actual, ratio in zip(sorted(values), sorted(expected), strict=True):
            self.assertAlmostEqual(actual, math.log(ratio))
        shifted = [v * 1.0001 if side == "B" else v for v, side in zip(counts, order)]
        after = study.match_group(order, shifted, probes)
        for a, b in zip(sorted(values), sorted(after), strict=True):
            self.assertAlmostEqual(b - a, math.log(1.0001))

    def test_nonpositive_cycle_removes_whole_quartet(self):
        order = "ABBABAAB" * 2
        counts = [100.01 if c == "B" else 100.0 for c in order]
        probes = [1] * 16
        counts[10] = 0  # Removes quartet 2 only; 3 remain.
        result = study.match_group(order, counts, probes)
        expected = math.log(100.01 / 100.0)
        self.assertEqual(len(result), 6)
        for value in sorted(result):
            self.assertAlmostEqual(value, expected, places=12)


class ChooseStrategyTests(unittest.TestCase):
    def test_returns_zero_string_when_no_strategy_has_nine_valid(self):
        trials = {
            "adjacent": [(1.0, None)] * 10,
            "conditioned": [(1.0, None)] * 10,
            "matched": [(1.0, None)] * 10,
        }
        self.assertEqual(study.choose_strategy(trials), "0")

    def test_prefers_adjacent_on_exact_tie(self):
        pairs = [(1.0, 0.1)] * 10
        trials = {
            "adjacent": list(pairs),
            "conditioned": list(pairs),
            "matched": list(pairs),
        }
        self.assertEqual(study.choose_strategy(trials), "adjacent")

    def test_minimum_score_wins(self):
        trials = {
            "adjacent": [(1.0, 10.0)] * 10,
            "conditioned": [(1.0, 5.0)] * 10,
            "matched": [(1.0, 0.1)] * 10,
        }
        self.assertEqual(study.choose_strategy(trials), "matched")

    def test_nine_valid_still_qualifies(self):
        trials = {
            "adjacent": [(1.0, None)] + [(1.0, 0.0)] * 9,
            "conditioned": [(1.0, 5.0)] * 10,
            "matched": [(1.0, 5.0)] * 10,
        }
        # adjacent has 9 valid zeros -> score 0 -> wins over any positive.
        self.assertEqual(study.choose_strategy(trials), "adjacent")

    def test_insufficient_single_strategy_is_excluded(self):
        trials = {
            "adjacent": [(1.0, None)] * 10,  # 0 valid, excluded.
            "conditioned": [(1.0, 5.0)] * 10,
            "matched": [(1.0, 0.5)] * 10,
        }
        self.assertEqual(study.choose_strategy(trials), "matched")

    def test_rejections_cost_time_and_upper_quartile_uses_nearest_rank(self):
        trials = {
            "adjacent": [(1, 0.1)] * 9 + [(100, None)],
            "conditioned": [(1, 0.01)] * 7 + [(1, 1.0)] * 3,
            "matched": [(1, 0.2)] * 8 + [(1, 1.0)] * 2,
        }
        self.assertEqual(study.choose_strategy(trials), "matched")


class LagCorrelationTests(unittest.TestCase):
    @staticmethod
    def _pearson(xs, ys):
        n = len(xs)
        mx = sum(xs) / n
        my = sum(ys) / n
        num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
        dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
        dy = math.sqrt(sum((y - my) ** 2 for y in ys))
        return num / (dx * dy)

    def test_perfect_positive_correlation_at_lag_one(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertAlmostEqual(study.lag_correlation(values, 1), 1.0, places=12)

    def test_constant_series_returns_none(self):
        self.assertIsNone(study.lag_correlation([3.0, 3.0, 3.0, 3.0], 1))

    def test_too_few_usable_pairs_returns_none(self):
        self.assertIsNone(study.lag_correlation([1.0, 2.0, 3.0], 2))

    def test_all_missing_pairs_returns_none(self):
        values = [1.0, None, 3.0, None, 5.0]
        self.assertIsNone(study.lag_correlation(values, 1))

    def test_lag_uses_true_positional_offset_without_compression(self):
        values = [1.0, 10.0, 2.0, 20.0, 3.0, 30.0]
        expected = self._pearson([1.0, 10.0, 2.0, 20.0], [2.0, 20.0, 3.0, 30.0])
        self.assertAlmostEqual(study.lag_correlation(values, 2), expected, places=12)

    def test_missing_entries_do_not_shift_alignment(self):
        values = [1.0, 2.0, 3.0, 4.0, None, 6.0, 12.0]
        # Lag-1 usable pairs preserve original indices: (1,2),(2,3),(3,4),(6,12).
        expected = self._pearson([1.0, 2.0, 3.0, 6.0], [2.0, 3.0, 4.0, 12.0])
        self.assertAlmostEqual(study.lag_correlation(values, 1), expected, places=12)


if __name__ == "__main__":
    unittest.main()
