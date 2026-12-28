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


# Alternate ABBA and BAAB. Sorting the four blocks yields two copies of each layout.
ORDER = "ABBA" + "BAAB" + "ABBA" + "BAAB"
# For every block A-sum = 2 and B-sum = 4, so each block yields log(2) and the
# reconstructed value is 100 * (exp(log(2)) - 1) = 100.
BLOCK_ABBA = [1, 2, 2, 1]
BLOCK_BAAB = [2, 1, 1, 2]
COUNTS = BLOCK_ABBA + BLOCK_BAAB + BLOCK_ABBA + BLOCK_BAAB
VALUE_STR = "100"


# Serialises an order string, per-position counts, and a group value into the single-line record
# format consumed by experiment.decode so tests can build inputs concisely.
def line(order=ORDER, counts=COUNTS, value=VALUE_STR):
    return " ".join([order, *(str(c) for c in counts), str(value)])


class DecodeProcessUnitTests(unittest.TestCase):
    """Independent process unit (public mode, single group)."""

    # Decodes a single well-formed public line and checks the reconstructed estimate is 100.0,
    # round-tripping the fixture value through the log-sum pipeline.
    def test_public_round_trip(self):
        self.assertAlmostEqual(experiment.decode("public", line()), 100.0, places=9)

    # If the replayed value header disagrees with the reconstruction from counts, decode must raise
    # ValueError so stale or tampered records are rejected.
    def test_value_replay_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            experiment.decode("public", line(value="42"))

    # Supplies two groups to the public decoder which expects exactly one and must raise ValueError,
    # pinning the single-group contract.
    def test_incomplete_process_record_rejected(self):
        # public expects exactly one group.
        with self.assertRaises(ValueError):
            experiment.decode("public", line() + "\n" + line())


class DecodeNestedReplicateTests(unittest.TestCase):
    """Nested replicates: '12' expects 48//12 = 4 subgroup replicates."""

    # Supplies four copies of the standard group and expects decode to return 100.0, confirming the
    # median across four replicates matches a single replicate.
    def test_median_across_four_replicates(self):
        raw = "\n".join([line()] * 4)
        self.assertAlmostEqual(experiment.decode("12", raw), 100.0, places=9)

    # Supply three zero replicates and one nonzero replicate to check that the median stays at zero
    # in this case.
    def test_group_outlier_has_one_vote(self):
        base = line(counts=[1] * 16, value=0)
        self.assertEqual(
            experiment.decode("12", "\n".join([base, base, line(), base])), 0
        )

    # Supplies three replicates where mode `12` expects four and expects ValueError, enforcing the
    # replicate count derived from the mode number.
    def test_replicate_count_mismatch_rejected(self):
        raw = "\n".join([line()] * 3)
        with self.assertRaises(ValueError):
            experiment.decode("12", raw)


# Groups adjacent-mode tests that exercise the paired-ratio decoder and compare it with alternative
# locality modes that reduce the same quartet data.
class DecodeAdjacentModeTests(unittest.TestCase):
    # Both orders give adjacent B/A ratios of 2 and 4, but a quartet ratio of 3.
    abba = [1, 2, 4, 1]
    baab = [2, 1, 1, 4]
    group = line(counts=(abba + baab) * 2, value=200)
    paired_change = 100 * (math.sqrt(2 * 4) - 1)

    # 48 identical quartet groups must give adjacent mode the paired-change constant from the
    # geometric mean of 2 and 4, while mode `1` returns the replayed 200, so both estimators coexist
    # on the same payload.
    def test_adjacent_pairs_keep_both_directions_and_one_process_estimate(self):
        raw = "\n".join([self.group] * 48)
        self.assertAlmostEqual(experiment.decode("adjacent", raw), self.paired_change)
        self.assertAlmostEqual(experiment.decode("1", raw), 200)

    # 44 valid quartets plus 4 unavailable groups meets the coverage boundary and must return
    # paired_change, while 43 valid groups falls below and must return None, so rejected groups
    # never leak their counts into the median.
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

    # The fourth block has counts [1000, 1, 0, 1] so its zero poisons the block even though the
    # leading pair is numerically intact, and adjacent decode must still return paired_change from
    # the three clean blocks.
    def test_incomplete_quartet_excludes_even_its_intact_pair(self):
        group = line(
            counts=self.abba + self.baab + self.abba + [1000, 1, 0, 1], value=200
        )
        raw = "\n".join([group] * 48)
        self.assertAlmostEqual(experiment.decode("adjacent", raw), self.paired_change)

    # Freezes the public tuples LOCALITY_MODES and MODES so additions, removals, or reorderings of
    # registered modes become explicit changes.
    def test_locality_modes_registered_and_legacy_modes_intact(self):
        self.assertEqual(
            experiment.LOCALITY_MODES,
            ("adjacent", "quartet", "group", "primed", "adaptive"),
        )
        self.assertEqual(
            experiment.MODES,
            ("public", "48", "12", "4", "1", "adjacent", "adaptive"),
        )

    # For 48 identical quartet groups the quartet, group, and primed modes must all return the same
    # estimate as adjacent, confirming they are equivalent reductions of the paired ratio.
    def test_quartet_group_primed_agree_with_adjacent(self):
        raw = "\n".join([self.group] * 48)
        expected = experiment.decode("adjacent", raw)
        self.assertNotAlmostEqual(expected, 200)
        for mode in ("quartet", "group", "primed"):
            with self.subTest(mode=mode):
                self.assertAlmostEqual(experiment.decode(mode, raw), expected)

    # The last quartet of every group is zeroed so three complete quartets remain per group across
    # all 48 groups, and every locality mode must still return paired_change, confirming the
    # three-quartet minimum.
    def test_three_complete_quartets_still_contribute(self):
        # One of four quartets invalidated as a unit: three remain, boundary met.
        invalidated = line(
            counts=self.abba + self.baab + self.abba + [0, 0, 0, 0], value=200
        )
        raw = "\n".join([invalidated] * 48)
        for mode in ("adjacent", "quartet", "group", "primed"):
            with self.subTest(mode=mode):
                self.assertAlmostEqual(experiment.decode(mode, raw), self.paired_change)

    # Replays the 43/44 valid-group boundary against every locality mode and expects None at 43 and
    # paired_change at 44, confirming the shared coverage rule.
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


# Covers the conditioned and matched modes that replay probe values alongside the main record to
# cancel the common offset across label A and label B measurements.
class StateReplayTests(unittest.TestCase):
    # Label B counts exceed label A by one and each group carries 16 probe fields of 42, so
    # conditioned and matched modes must return the 0.01 shift exactly because matched pairing
    # cancels the common offset.
    def test_known_shift_retained_with_tied_probes(self):
        counts = [10001 if label == "B" else 10000 for label in ORDER]
        group = line(counts=counts, value=0.01) + " 42" * 16
        for mode in ("conditioned", "matched"):
            self.assertAlmostEqual(
                experiment.decode(mode, "\n".join([group] * 48)), 0.01, places=10
            )

    # A group whose last probe is zero while the measurement is present must raise ValueError
    # `without valid reference` in matched mode, enforcing that every measurement needs a matching
    # probe.
    def test_no_measurement_is_valid_without_its_probe(self):
        group = line() + " 42" * 15 + " 0"
        with self.assertRaisesRegex(ValueError, "without valid reference"):
            experiment.decode("matched", "\n".join([group] * 48))


# Groups tests that confirm malformed count vectors and schedule strings are rejected before any
# statistics are produced.
class DecodeInvalidVectorTests(unittest.TestCase):
    # Replaces the first count with -1 and expects ValueError, rejecting non-physical negative
    # counts before they can enter a log-sum.
    def test_negative_count_rejected(self):
        bad = list(COUNTS)
        bad[0] = -1
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=bad))

    # Replaces the first count with positive infinity and expects ValueError, rejecting non-finite
    # counts before they propagate through the reconstruction.
    def test_non_finite_count_rejected(self):
        bad = list(COUNTS)
        bad[0] = float("inf")
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=bad))

    # A four-character order string paired with 16 counts must raise ValueError because the order
    # length and counts length disagree.
    def test_schedule_wrong_length_rejected(self):
        with self.assertRaises(ValueError):
            experiment.decode("public", line(order="ABBA"))

    # Four consecutive ABBA blocks violate the required sorted layout of two ABBA then two BAAB
    # blocks and must raise ValueError.
    def test_schedule_layout_rejected(self):
        # Four ABBA blocks: sorted layout != [ABBA, ABBA, BAAB, BAAB].
        with self.assertRaises(ValueError):
            experiment.decode("public", line(order="ABBA" * 4))


class DecodeZeroCrossingTests(unittest.TestCase):
    """Blocks touching zero counts must be dropped before the log is taken."""

    # Zeroes only block 0 and expects decode to still return 100.0 because the three remaining
    # blocks give enough valid logs.
    def test_single_zero_block_still_valid(self):
        # Zero out block 0 only; three remaining blocks give >=3 valid logs.
        counts = [0, 0, 0, 0] + COUNTS[4:]
        self.assertAlmostEqual(
            experiment.decode("public", line(counts=counts)), 100.0, places=9
        )

    # Leave a single usable block and supply a numeric replay estimate to check that the
    # inconsistent record raises ValueError.
    def test_too_few_logs_must_be_unavailable(self):
        # Only one usable block -> group must have been reported as unavailable.
        counts = [0] * 12 + COUNTS[12:]
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=counts, value=VALUE_STR))

    # The same under-covered input with replay value `unavailable` must return None, letting the
    # caller mark the group as missing without raising.
    def test_unavailable_group_returns_none(self):
        counts = [0] * 12 + COUNTS[12:]
        self.assertIsNone(
            experiment.decode("public", line(counts=counts, value="unavailable"))
        )


class DecodeNinetyPercentRuleTests(unittest.TestCase):
    """Mode '1' expects 48 groups; 10*|estimates| must be >= 9*48 = 432."""

    # Returns a group line whose counts leave only one usable block and whose value header is
    # `unavailable`, used to simulate rejected groups in coverage tests.
    def _unavailable(self):
        counts = [0] * 12 + COUNTS[12:]
        return line(counts=counts, value="unavailable")

    # 43 valid groups plus 5 unavailable groups fall below the 90 percent rule and must decode to
    # None.
    def test_below_threshold_returns_none(self):
        raw = "\n".join([line()] * 43 + [self._unavailable()] * 5)  # 43/48 < 0.9
        self.assertIsNone(experiment.decode("1", raw))

    # 44 of 48 groups are valid, about 91.7%. This is the smallest whole count meeting the 90%
    # requirement. The four unavailable groups do not change the recovered 100% increase.
    def test_at_threshold_returns_value(self):
        raw = "\n".join([line()] * 44 + [self._unavailable()] * 4)  # 44/48 >= 0.9
        self.assertAlmostEqual(experiment.decode("1", raw), 100.0, places=9)


# Covers summarize over tuples of elapsed seconds and per-pair percentage changes, exercising the
# gating thresholds and the four possible status labels.
class SummarizeTests(unittest.TestCase):
    # Builds `pairs` rows with the given per-row change and pads to `attempts` rows with None
    # changes, so a test can specify both the valid-pair count and the total attempt count.
    @staticmethod
    def _records(pairs, attempts=None, elapsed=1.0, change=1.5):
        attempts = attempts if attempts is not None else pairs
        rows = [(elapsed, change) for _ in range(pairs)]
        rows += [(elapsed, None) for _ in range(attempts - pairs)]
        return rows

    # 27 pairs in 30 attempts satisfy the 90 percent rule and 30 s of elapsed clears the budget, yet
    # zero changes make low_pct equal 0.0 so status stays INCONCLUSIVE because the interval only
    # touches zero.
    def test_exact_coverage_and_zero_lower_endpoint(self):
        rows = self._records(27, attempts=30, change=0.0)
        result = experiment.summarize(rows, 10001)
        self.assertEqual(result["low_pct"], 0.0)
        self.assertEqual(result["status"], "INCONCLUSIVE")

    # 23 pairs falls under the 24-pair minimum for case 10000, so summarize must return INCONCLUSIVE
    # without needing to consult the budget or the interval.
    def test_inconclusive_when_too_few_pairs(self):
        rows = self._records(pairs=23, elapsed=1.0)  # 23 < 24, attempts=23
        self.assertEqual(experiment.summarize(rows, 10000)["status"], "INCONCLUSIVE")

    # 30 pairs across 3 s elapsed miss the 18 s budget, so status is INCONCLUSIVE and no width_pp
    # field is reported.
    def test_inconclusive_when_budget_unmet(self):
        rows = self._records(pairs=30, elapsed=0.1)  # total=3.0 < BUDGET=18
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertNotIn("low_pct", result)

    # 24 pairs out of 30 attempts fail the 10*pairs >= 9*attempts coverage rule, so summarize
    # returns INCONCLUSIVE and omits width_pp.
    def test_inconclusive_when_ninety_percent_rule_fails(self):
        # pairs=24 but attempts=30 -> 10*24=240 < 9*30=270.
        rows = self._records(pairs=24, attempts=30, elapsed=1.0)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertNotIn("width_pp", result)

    # Median_interval of (0.5, 1.0, 1.5) over 24 pairs across 18 s in A/A case 10000 must yield
    # status `A/A OUTSIDE ZERO` with width_pp 1.0 and pairs 24, because a strictly positive interval
    # in an A/A run signals bias.
    @mock.patch("experiment.median_interval")
    def test_aa_outside_zero_flagged(self, interval):
        interval.return_value = (0.5, 1.0, 1.5)
        rows = self._records(pairs=24, elapsed=0.75)  # total=18.0 exactly
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "A/A OUTSIDE ZERO")
        self.assertAlmostEqual(result["width_pp"], 1.0)
        self.assertEqual(result["pairs"], 24)

    # An A/A interval (-0.5, 0.1, 0.5) straddling zero must keep status INCONCLUSIVE and still
    # report low_pct and high_pct for diagnostics.
    @mock.patch("experiment.median_interval")
    def test_aa_spanning_zero_stays_inconclusive(self, interval):
        interval.return_value = (-0.5, 0.1, 0.5)
        rows = self._records(pairs=24, elapsed=0.75)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertAlmostEqual(result["low_pct"], -0.5)
        self.assertAlmostEqual(result["high_pct"], 0.5)

    # For true A/B case 10001 a strictly positive interval (0.1, 1.0, 2.0) with 24 pairs over 18 s
    # must be labelled DETECTED, confirming the detection path.
    @mock.patch("experiment.median_interval")
    def test_detected_when_interval_strictly_positive(self, interval):
        interval.return_value = (0.1, 1.0, 2.0)
        rows = self._records(pairs=24, elapsed=0.75)
        self.assertEqual(experiment.summarize(rows, 10001)["status"], "DETECTED")

    # Case 10001 with interval (-0.1, 0.5, 1.0) still spans zero and must stay INCONCLUSIVE despite
    # a positive median, because the lower endpoint is negative.
    @mock.patch("experiment.median_interval")
    def test_shift_covering_zero_stays_inconclusive(self, interval):
        interval.return_value = (-0.1, 0.5, 1.0)
        rows = self._records(pairs=24, elapsed=0.75)
        self.assertEqual(experiment.summarize(rows, 10001)["status"], "INCONCLUSIVE")

    # Checks that summarize reports attempts, pairs, and elapsed_s derived from the row count and
    # sum of elapsed values regardless of the interval verdict.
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
