"""Regression tests for the adaptive window benchmark.

Pure-Python unit coverage for decode() and summarize(). Intentionally avoids
session()/collect() because those require the ./windows binary. median_interval
is patched where its concrete output matters so the harness contract alone is
under test.
"""

import math
import unittest
from unittest import mock

import experiment


# Four blocks pre-sorted as [ABBA, ABBA, BAAB, BAAB]; concatenation order is
# arbitrary provided the sorted layout rule still holds.
ORDER = "ABBA" + "BAAB" + "ABBA" + "BAAB"
# For every block A-sum = 2 and B-sum = 4, so each block yields log(2) and the
# reconstructed value is 100 * (exp(log(2)) - 1) = 100.
BLOCK_ABBA = [1, 2, 2, 1]
BLOCK_BAAB = [2, 1, 1, 2]
COUNTS = BLOCK_ABBA + BLOCK_BAAB + BLOCK_ABBA + BLOCK_BAAB
VALUE_STR = "100"


def line(order=ORDER, counts=COUNTS, value=VALUE_STR):
    return " ".join([order, *(str(c) for c in counts), str(value)])


class DecodeProcessUnitTests(unittest.TestCase):
    """Independent process unit (public mode, single group)."""

    def test_public_round_trip(self):
        self.assertAlmostEqual(experiment.decode("public", line()), 100.0, places=9)

    def test_value_replay_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            experiment.decode("public", line(value="42"))

    def test_incomplete_process_record_rejected(self):
        # public expects exactly one group.
        with self.assertRaises(ValueError):
            experiment.decode("public", line() + "\n" + line())


class DecodeNestedReplicateTests(unittest.TestCase):
    """Nested replicates: '12' expects 48//12 = 4 subgroup replicates."""

    def test_median_across_four_replicates(self):
        raw = "\n".join([line()] * 4)
        self.assertAlmostEqual(experiment.decode("12", raw), 100.0, places=9)

    def test_group_outlier_has_one_vote(self):
        base = line(counts=[1] * 16, value=0)
        self.assertEqual(
            experiment.decode("12", "\n".join([base, base, line(), base])), 0
        )

    def test_replicate_count_mismatch_rejected(self):
        raw = "\n".join([line()] * 3)
        with self.assertRaises(ValueError):
            experiment.decode("12", raw)


class DecodeAdjacentModeTests(unittest.TestCase):
    # Both orders give adjacent B/A ratios of 2 and 4, but a quartet ratio of 3.
    abba = [1, 2, 4, 1]
    baab = [2, 1, 1, 4]
    group = line(counts=(abba + baab) * 2, value=200)
    paired_change = 100 * (math.sqrt(2 * 4) - 1)

    def test_adjacent_pairs_keep_both_directions_and_one_process_estimate(self):
        raw = "\n".join([self.group] * 48)
        self.assertAlmostEqual(experiment.decode("adjacent", raw), self.paired_change)
        self.assertAlmostEqual(experiment.decode("1", raw), 200)

    def test_group_coverage_boundary_and_no_pairs_from_rejected_groups(self):
        # Two complete quartets are insufficient. Leaking their high ratios would shift the median.
        rejected = line(
            counts=[1, 1000, 1000, 1, 1000, 1, 1, 1000] + [0] * 8, value="unavailable"
        )
        for valid in (43, 44):
            with self.subTest(valid=valid):
                raw = "\n".join([self.group] * valid + [rejected] * (48 - valid))
                result = experiment.decode("adjacent", raw)
                if valid == 43:
                    self.assertIsNone(result)
                else:
                    self.assertAlmostEqual(result, self.paired_change)

    def test_incomplete_quartet_excludes_even_its_intact_pair(self):
        group = line(
            counts=self.abba + self.baab + self.abba + [1000, 1, 0, 1], value=200
        )
        raw = "\n".join([group] * 48)
        self.assertAlmostEqual(experiment.decode("adjacent", raw), self.paired_change)

    def test_locality_modes_registered_and_legacy_modes_intact(self):
        self.assertEqual(
            experiment.LOCALITY_MODES,
            ("adjacent", "quartet", "group", "primed", "adaptive"),
        )
        self.assertEqual(
            experiment.MODES,
            ("public", "48", "12", "4", "1", "adjacent", "adaptive"),
        )

    def test_quartet_group_primed_agree_with_adjacent(self):
        raw = "\n".join([self.group] * 48)
        expected = experiment.decode("adjacent", raw)
        self.assertNotAlmostEqual(expected, 200)
        for mode in ("quartet", "group", "primed"):
            with self.subTest(mode=mode):
                self.assertAlmostEqual(experiment.decode(mode, raw), expected)

    def test_three_complete_quartets_still_contribute(self):
        # One of four quartets invalidated as a unit: three remain, boundary met.
        invalidated = line(
            counts=self.abba + self.baab + self.abba + [0, 0, 0, 0], value=200
        )
        raw = "\n".join([invalidated] * 48)
        for mode in ("adjacent", "quartet", "group", "primed"):
            with self.subTest(mode=mode):
                self.assertAlmostEqual(experiment.decode(mode, raw), self.paired_change)

    def test_forty_four_group_boundary_shared_by_all_locality_modes(self):
        invalidated = line(counts=[0] * 16, value="unavailable")
        for valid in (43, 44):
            raw = "\n".join([self.group] * valid + [invalidated] * (48 - valid))
            for mode in ("adjacent", "quartet", "group", "primed"):
                with self.subTest(mode=mode, valid=valid):
                    result = experiment.decode(mode, raw)
                    if valid == 43:
                        self.assertIsNone(result)
                    else:
                        self.assertAlmostEqual(result, self.paired_change)


class StateReplayTests(unittest.TestCase):
    def test_known_shift_retained_with_tied_probes(self):
        counts = [10001 if label == "B" else 10000 for label in ORDER]
        group = line(counts=counts, value=0.01) + " 42" * 16
        for mode in ("conditioned", "matched"):
            self.assertAlmostEqual(
                experiment.decode(mode, "\n".join([group] * 48)), 0.01, places=10
            )

    def test_no_measurement_is_valid_without_its_probe(self):
        group = line() + " 42" * 15 + " 0"
        with self.assertRaisesRegex(ValueError, "without valid reference"):
            experiment.decode("matched", "\n".join([group] * 48))


class DecodeInvalidVectorTests(unittest.TestCase):
    def test_negative_count_rejected(self):
        bad = list(COUNTS)
        bad[0] = -1
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=bad))

    def test_non_finite_count_rejected(self):
        bad = list(COUNTS)
        bad[0] = float("inf")
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=bad))

    def test_schedule_wrong_length_rejected(self):
        with self.assertRaises(ValueError):
            experiment.decode("public", line(order="ABBA"))

    def test_schedule_layout_rejected(self):
        # Four ABBA blocks: sorted layout != [ABBA, ABBA, BAAB, BAAB].
        with self.assertRaises(ValueError):
            experiment.decode("public", line(order="ABBA" * 4))


class DecodeZeroCrossingTests(unittest.TestCase):
    """Blocks touching zero counts must be dropped before the log is taken."""

    def test_single_zero_block_still_valid(self):
        # Zero out block 0 only; three remaining blocks give >=3 valid logs.
        counts = [0, 0, 0, 0] + COUNTS[4:]
        self.assertAlmostEqual(
            experiment.decode("public", line(counts=counts)), 100.0, places=9
        )

    def test_too_few_logs_must_be_unavailable(self):
        # Only one usable block -> group must have been reported as unavailable.
        counts = [0] * 12 + COUNTS[12:]
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=counts, value=VALUE_STR))

    def test_unavailable_group_returns_none(self):
        counts = [0] * 12 + COUNTS[12:]
        self.assertIsNone(
            experiment.decode("public", line(counts=counts, value="unavailable"))
        )


class DecodeNinetyPercentRuleTests(unittest.TestCase):
    """Mode '1' expects 48 groups; 10*|estimates| must be >= 9*48 = 432."""

    def _unavailable(self):
        counts = [0] * 12 + COUNTS[12:]
        return line(counts=counts, value="unavailable")

    def test_below_threshold_returns_none(self):
        raw = "\n".join([line()] * 43 + [self._unavailable()] * 5)  # 43/48 < 0.9
        self.assertIsNone(experiment.decode("1", raw))

    def test_at_threshold_returns_value(self):
        raw = "\n".join([line()] * 44 + [self._unavailable()] * 4)  # 44/48 >= 0.9
        self.assertAlmostEqual(experiment.decode("1", raw), 100.0, places=9)


class SummarizeTests(unittest.TestCase):
    @staticmethod
    def _records(pairs, attempts=None, elapsed=1.0, change=1.5):
        attempts = attempts if attempts is not None else pairs
        rows = [(elapsed, change) for _ in range(pairs)]
        rows += [(elapsed, None) for _ in range(attempts - pairs)]
        return rows

    def test_exact_coverage_and_zero_lower_endpoint(self):
        rows = self._records(27, attempts=30, change=0.0)
        result = experiment.summarize(rows, 10001)
        self.assertEqual(result["low_pct"], 0.0)
        self.assertEqual(result["status"], "INCONCLUSIVE")

    def test_inconclusive_when_too_few_pairs(self):
        rows = self._records(pairs=23, elapsed=1.0)  # 23 < 24, attempts=23
        self.assertEqual(experiment.summarize(rows, 10000)["status"], "INCONCLUSIVE")

    def test_inconclusive_when_budget_unmet(self):
        rows = self._records(pairs=30, elapsed=0.1)  # total=3.0 < BUDGET=18
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertNotIn("low_pct", result)

    def test_inconclusive_when_ninety_percent_rule_fails(self):
        # pairs=24 but attempts=30 -> 10*24=240 < 9*30=270.
        rows = self._records(pairs=24, attempts=30, elapsed=1.0)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertNotIn("width_pp", result)

    @mock.patch("experiment.median_interval")
    def test_aa_outside_zero_flagged(self, interval):
        interval.return_value = (0.5, 1.0, 1.5)
        rows = self._records(pairs=24, elapsed=0.75)  # total=18.0 exactly
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "A/A OUTSIDE ZERO")
        self.assertAlmostEqual(result["width_pp"], 1.0)
        self.assertEqual(result["pairs"], 24)

    @mock.patch("experiment.median_interval")
    def test_aa_spanning_zero_stays_inconclusive(self, interval):
        interval.return_value = (-0.5, 0.1, 0.5)
        rows = self._records(pairs=24, elapsed=0.75)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertAlmostEqual(result["low_pct"], -0.5)
        self.assertAlmostEqual(result["high_pct"], 0.5)

    @mock.patch("experiment.median_interval")
    def test_detected_when_interval_strictly_positive(self, interval):
        interval.return_value = (0.1, 1.0, 2.0)
        rows = self._records(pairs=24, elapsed=0.75)
        self.assertEqual(experiment.summarize(rows, 10001)["status"], "DETECTED")

    @mock.patch("experiment.median_interval")
    def test_shift_covering_zero_stays_inconclusive(self, interval):
        interval.return_value = (-0.1, 0.5, 1.0)
        rows = self._records(pairs=24, elapsed=0.75)
        self.assertEqual(experiment.summarize(rows, 10001)["status"], "INCONCLUSIVE")

    @mock.patch("experiment.median_interval")
    def test_counts_and_elapsed_are_reported(self, interval):
        interval.return_value = (-1.0, 0.0, 1.0)
        rows = self._records(pairs=24, elapsed=0.75)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["attempts"], 24)
        self.assertEqual(result["pairs"], 24)
        self.assertAlmostEqual(result["elapsed_s"], 18.0)


if __name__ == "__main__":
    unittest.main()
