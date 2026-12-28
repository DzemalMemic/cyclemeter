import math
import unittest

import state_study as study


# Groups tests exercising match_group over four-quartet ABBABAAB schedules, covering minimum
# completeness, basis-point shifts, invalidation, and stratified rank matching.
class MatchGroupTests(unittest.TestCase):
    # Invalidates two quartets through a zero cycle count and an infinite probe so only two complete
    # quartets remain, falling below the three-quartet minimum and returning an empty list.
    def test_returns_empty_when_fewer_than_three_complete_quartets(self):
        order = "ABBABAAB" * 2
        counts = [100.01 if c == "B" else 100.0 for c in order]
        probes = [1] * 16
        # Invalidate quartets 0 and 1: only 2 complete remain.
        counts[0] = 0
        probes[5] = float("inf")
        self.assertEqual(study.match_group(order, counts, probes), [])

    # Sets B counts one basis point above A across two full schedules and expects eight paired log
    # ratios all equal to log(1.0001).
    def test_exact_b_shift_of_one_basis_point(self):
        order = "ABBABAAB" * 2
        counts = [100.01 if c == "B" else 100.0 for c in order]
        probes = [1] * 16
        result = study.match_group(order, counts, probes)
        expected = math.log(100.01 / 100.0)
        self.assertEqual(len(result), 8)
        for value in sorted(result):
            self.assertAlmostEqual(value, expected, places=12)

    # Marks one probe as NaN to drop the first quartet alone, leaving three complete quartets whose
    # matched pairs total six values of log(1.0001).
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

    # Vary reference ranks within each direction and scale all B counts by 1.0001 to check that the
    # pairing stays fixed and the log ratios shift uniformly.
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

    # Zeros one cycle count in the third quartet so only that quartet is removed, leaving three
    # intact quartets and six matched log ratios of log(1.0001).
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


# Groups tests that cover how choose_strategy picks between adjacent, conditioned, and matched
# trials given coverage and score inputs.
class ChooseStrategyTests(unittest.TestCase):
    # Feeds ten rejected trials to every strategy so none has nine valid scores and confirms
    # choose_strategy returns the sentinel string zero.
    def test_returns_zero_string_when_no_strategy_has_nine_valid(self):
        trials = {
            "adjacent": [(1.0, None)] * 10,
            "conditioned": [(1.0, None)] * 10,
            "matched": [(1.0, None)] * 10,
        }
        self.assertEqual(study.choose_strategy(trials), "0")

    # Supplies identical valid scores across all three strategies and expects choose_strategy to
    # pick adjacent as the deterministic tie-break winner.
    def test_prefers_adjacent_on_exact_tie(self):
        pairs = [(1.0, 0.1)] * 10
        trials = {
            "adjacent": list(pairs),
            "conditioned": list(pairs),
            "matched": list(pairs),
        }
        self.assertEqual(study.choose_strategy(trials), "adjacent")

    # Gives each strategy a different constant score with enough valid trials and verifies
    # choose_strategy picks the lowest-scoring one.
    def test_minimum_score_wins(self):
        trials = {
            "adjacent": [(1.0, 10.0)] * 10,
            "conditioned": [(1.0, 5.0)] * 10,
            "matched": [(1.0, 0.1)] * 10,
        }
        self.assertEqual(study.choose_strategy(trials), "matched")

    # Leaves adjacent with exactly nine valid zero-score trials and shows this minimum-valid
    # threshold still qualifies it to beat strategies with larger positive scores.
    def test_nine_valid_still_qualifies(self):
        trials = {
            "adjacent": [(1.0, None)] + [(1.0, 0.0)] * 9,
            "conditioned": [(1.0, 5.0)] * 10,
            "matched": [(1.0, 5.0)] * 10,
        }
        # adjacent has 9 valid zeros -> score 0 -> wins over any positive.
        self.assertEqual(study.choose_strategy(trials), "adjacent")

    # Lets adjacent have zero valid trials so it is excluded, leaving choose_strategy to pick
    # matched over conditioned on score among the remaining eligibles.
    def test_insufficient_single_strategy_is_excluded(self):
        trials = {
            "adjacent": [(1.0, None)] * 10,  # 0 valid, excluded.
            "conditioned": [(1.0, 5.0)] * 10,
            "matched": [(1.0, 0.5)] * 10,
        }
        self.assertEqual(study.choose_strategy(trials), "matched")

    # Checks that rejected trials inflate elapsed time through their time values and that the
    # upper-quartile selector uses nearest-rank so the matched strategy wins over cheaper but
    # noisier conditioned trials.
    def test_rejections_cost_time_and_upper_quartile_uses_nearest_rank(self):
        trials = {
            "adjacent": [(1, 0.1)] * 9 + [(100, None)],
            "conditioned": [(1, 0.01)] * 7 + [(1, 1.0)] * 3,
            "matched": [(1, 0.2)] * 8 + [(1, 1.0)] * 2,
        }
        self.assertEqual(study.choose_strategy(trials), "matched")


# Groups tests for study.lag_correlation covering trivial correlation, degenerate inputs, and
# preservation of positional offsets under missing values.
class LagCorrelationTests(unittest.TestCase):
    # Reference Pearson correlation written out explicitly so lag_correlation can be compared
    # against a computation that uses no shortcuts.
    @staticmethod
    def _pearson(xs, ys):
        n = len(xs)
        mx = sum(xs) / n
        my = sum(ys) / n
        num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
        dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
        dy = math.sqrt(sum((y - my) ** 2 for y in ys))
        return num / (dx * dy)

    # Uses a strictly increasing arithmetic series so the lag-one pairs are themselves linearly
    # related, yielding correlation 1.0.
    def test_perfect_positive_correlation_at_lag_one(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertAlmostEqual(study.lag_correlation(values, 1), 1.0, places=12)

    # Passes a four-element flat series so the variance of each lagged side is zero, lag_correlation
    # cannot normalize, and it returns None.
    def test_constant_series_returns_none(self):
        self.assertIsNone(study.lag_correlation([3.0, 3.0, 3.0, 3.0], 1))

    # Asks for lag two on a three-element series, leaving a single usable pair which is below the
    # minimum, so lag_correlation returns None.
    def test_too_few_usable_pairs_returns_none(self):
        self.assertIsNone(study.lag_correlation([1.0, 2.0, 3.0], 2))

    # Makes every lag-one pair contain a None so no usable pairs survive the filter and
    # lag_correlation returns None.
    def test_all_missing_pairs_returns_none(self):
        values = [1.0, None, 3.0, None, 5.0]
        self.assertIsNone(study.lag_correlation(values, 1))

    # Check lag two against the original index pairs so any accidental compaction of the series
    # becomes visible.
    def test_lag_uses_true_positional_offset_without_compression(self):
        values = [1.0, 10.0, 2.0, 20.0, 3.0, 30.0]
        expected = self._pearson([1.0, 10.0, 2.0, 20.0], [2.0, 20.0, 3.0, 30.0])
        self.assertAlmostEqual(study.lag_correlation(values, 2), expected, places=12)

    # Drops a single entry and confirms the remaining lag-one pairs still come from original
    # adjacent indices, so a None does not slide later samples into earlier slots.
    def test_missing_entries_do_not_shift_alignment(self):
        values = [1.0, 2.0, 3.0, 4.0, None, 6.0, 12.0]
        # Lag-1 usable pairs preserve original indices: (1,2),(2,3),(3,4),(6,12).
        expected = self._pearson([1.0, 2.0, 3.0, 6.0], [2.0, 3.0, 4.0, 12.0])
        self.assertAlmostEqual(study.lag_correlation(values, 1), expected, places=12)


if __name__ == "__main__":
    unittest.main()
