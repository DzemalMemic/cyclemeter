"""Regression tests for the adaptive window benchmark.

Pure-Python unit coverage for decode() and summarize(). Intentionally avoids
session()/collect() because those require the ./windows binary. median_interval
is patched where its concrete output matters so the harness contract alone is
under test.
"""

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


# Formats one A/B-schedule group as the whitespace-separated record that decode() consumes,
# defaulting to the canonical ABBA/BAAB layout, log(2) ratio, and matching 100% value.
def line(order=ORDER, counts=COUNTS, value=VALUE_STR):
    return " ".join([order, *(str(c) for c in counts), str(value)])


class DecodeProcessUnitTests(unittest.TestCase):
    """Independent process unit (public mode, single group)."""

    # Feeds the canonical line into public mode and asserts it round-trips to the reported 100%
    # ratio, pinning down the median-of-log-ratios path.
    def test_public_round_trip(self):
        self.assertAlmostEqual(experiment.decode("public", line()), 100.0, places=9)

    # Supplies counts whose log ratio does not match the stated "42" value and asserts decode
    # raises, guarding the per-group replay check.
    def test_value_replay_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            experiment.decode("public", line(value="42"))

    # Passes two groups when public mode expects exactly one and asserts decode raises, enforcing
    # the group-count framing rule.
    def test_incomplete_process_record_rejected(self):
        # public expects exactly one group.
        with self.assertRaises(ValueError):
            experiment.decode("public", line() + "\n" + line())


class DecodeNestedReplicateTests(unittest.TestCase):
    """Nested replicates: '12' expects 48//12 = 4 subgroup replicates."""

    # Gives four identical canonical groups to mode "12" and asserts the median across replicates
    # recovers 100%, pinning the nested aggregation.
    def test_median_across_four_replicates(self):
        raw = "\n".join([line()] * 4)
        self.assertAlmostEqual(experiment.decode("12", raw), 100.0, places=9)

    # Mixes one 100% group with three zeros under mode "12" and asserts the median collapses to
    # zero, showing one odd group cannot sway the result.
    def test_group_outlier_has_one_vote(self):
        base = line(counts=[1] * 16, value=0)
        self.assertEqual(
            experiment.decode("12", "\n".join([base, base, line(), base])), 0
        )

    # Supplies only three groups when mode "12" expects four and asserts decode raises, enforcing
    # the expected replicate count.
    def test_replicate_count_mismatch_rejected(self):
        raw = "\n".join([line()] * 3)
        with self.assertRaises(ValueError):
            experiment.decode("12", raw)


class DecodeTrimmedTests(unittest.TestCase):
    """Regression coverage for experiment.decode(..., trimmed=True)."""

    # With four replicates (under ten) the trimmed path should fall back to the plain median, so
    # both calls must agree on the canonical input.
    def test_below_ten_matches_untrimmed_median(self):
        raw = "\n".join([line()] * 4)  # mode "12" -> 4 replicates (<10)
        self.assertAlmostEqual(
            experiment.decode("12", raw, trimmed=True),
            experiment.decode("12", raw),
            places=9,
        )

    # Twelve groups split as eight zeros and four 100s give median 0 but a 20% trim drops two zeros
    # on each end, yielding the analytic 100*(2**0.25-1).
    def test_asymmetric_tails_trimmed_differs_from_median(self):
        zeros = line(counts=[1] * 16, value="0")
        hundreds = line()  # per-group estimate log(2) -> value 100
        raw = "\n".join([zeros] * 8 + [hundreds] * 4)  # mode "4" -> 12 groups
        self.assertAlmostEqual(experiment.decode("4", raw), 0.0, places=9)
        self.assertAlmostEqual(
            experiment.decode("4", raw, trimmed=True),
            100.0 * (2**0.25 - 1),  # floor(12/5)=2 trim keeps 6 zeros + 2*log2
            places=9,
        )

    # With uniform ±0.01% shifts across twelve groups the trimmed mean must equal the shift exactly
    # for both signs, ruling out any directional bias.
    def test_both_signs_and_uniform_small_shifts(self):
        for step in (-1, 1):
            counts = [10000 if side == "A" else 10000 + step for side in ORDER]
            raw = "\n".join([line(counts=counts, value=0.01 * step)] * 12)
            self.assertAlmostEqual(
                experiment.decode("4", raw, trimmed=True), 0.01 * step, places=10
            )

    # Eleven valid groups plus one unavailable clears the 90% rule so decode returns a value, while
    # ten valid plus two unavailable falls below it and must return None.
    def test_coverage_boundary_missing_samples(self):
        missing = line(counts=[1, 1, 1, 0] * 4, value="unavailable")
        ok = "\n".join([line()] * 11 + [missing])
        bad = "\n".join([line()] * 10 + [missing] * 2)
        self.assertIsNotNone(experiment.decode("4", ok, trimmed=True))
        self.assertIsNone(experiment.decode("4", bad, trimmed=True))

    # prefer_trimmed is True when the trimmed 75th-percentile error beats the median's by 20%, False
    # below nine trials, False on constant pilots, and False for sizes outside {1,4}.
    def test_pilot_preserves_median_on_ties_or_insufficient_evidence(self):
        zero = line(counts=[1] * 16, value="0")
        negative = line(counts=[2 if side == "A" else 1 for side in ORDER], value="-50")
        raw = "\n".join([negative] * 5 + [line()] * 7)
        trials = [[1, i, experiment.decode("4", raw), raw] for i in range(10)]
        self.assertTrue(experiment.prefer_trimmed("4", trials))
        self.assertFalse(experiment.prefer_trimmed("4", trials[:8]))
        flat = [[1, i, 0, "\n".join([zero] * 12)] for i in range(10)]
        self.assertFalse(experiment.prefer_trimmed("4", flat))
        self.assertFalse(experiment.prefer_trimmed("12", trials))


# Collects decode() rejection cases for malformed count vectors and schedules so that bad inputs are
# never silently coerced into a numeric estimate.
class DecodeInvalidVectorTests(unittest.TestCase):
    # Replaces one count with -1 and asserts decode raises, enforcing the non-negative count
    # constraint on counter samples.
    def test_negative_count_rejected(self):
        bad = list(COUNTS)
        bad[0] = -1
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=bad))

    # Replaces one count with positive infinity and asserts decode raises, enforcing the
    # finite-count constraint on counter samples.
    def test_non_finite_count_rejected(self):
        bad = list(COUNTS)
        bad[0] = float("inf")
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=bad))

    # Passes a four-character schedule when sixteen characters are required and asserts decode
    # raises, enforcing the fixed schedule length.
    def test_schedule_wrong_length_rejected(self):
        with self.assertRaises(ValueError):
            experiment.decode("public", line(order="ABBA"))

    # Uses four ABBA blocks whose sorted layout differs from the required [ABBA, ABBA, BAAB, BAAB]
    # and asserts decode raises on the schedule layout.
    def test_schedule_layout_rejected(self):
        # Four ABBA blocks: sorted layout != [ABBA, ABBA, BAAB, BAAB].
        with self.assertRaises(ValueError):
            experiment.decode("public", line(order="ABBA" * 4))


class DecodeZeroCrossingTests(unittest.TestCase):
    """Blocks touching zero counts must be dropped before the log is taken."""

    # Zeroing one of four blocks still leaves three usable logs, which meets the three-log floor and
    # lets decode report the canonical 100%.
    def test_single_zero_block_still_valid(self):
        # Zero out block 0 only; three remaining blocks give >=3 valid logs.
        counts = [0, 0, 0, 0] + COUNTS[4:]
        self.assertAlmostEqual(
            experiment.decode("public", line(counts=counts)), 100.0, places=9
        )

    # Leaving only one usable block while the record still claims the 100% value must raise, because
    # decode cannot have produced that value honestly.
    def test_too_few_logs_must_be_unavailable(self):
        # Only one usable block -> group must have been reported as unavailable.
        counts = [0] * 12 + COUNTS[12:]
        with self.assertRaises(ValueError):
            experiment.decode("public", line(counts=counts, value=VALUE_STR))

    # Supply an unavailable marker for a group with one usable block and check that decoding
    # produces no estimate.
    def test_unavailable_group_returns_none(self):
        counts = [0] * 12 + COUNTS[12:]
        self.assertIsNone(
            experiment.decode("public", line(counts=counts, value="unavailable"))
        )


class DecodeNinetyPercentRuleTests(unittest.TestCase):
    """Mode '1' expects 48 groups; 10*|estimates| must be >= 9*48 = 432."""

    # Builds a line with only one usable block and value unavailable so the group is skipped during
    # decode, used to pad records up to the 48-group count.
    def _unavailable(self):
        counts = [0] * 12 + COUNTS[12:]
        return line(counts=counts, value="unavailable")

    # Leave 43 of 48 groups valid and expect None because coverage falls below 90%.
    def test_below_threshold_returns_none(self):
        raw = "\n".join([line()] * 43 + [self._unavailable()] * 5)  # 43/48 < 0.9
        self.assertIsNone(experiment.decode("1", raw))

    # Keep 44 of 48 groups valid and check that the first eligible integer count still yields the
    # expected 100% change.
    def test_at_threshold_returns_value(self):
        raw = "\n".join([line()] * 44 + [self._unavailable()] * 4)  # 44/48 >= 0.9
        self.assertAlmostEqual(experiment.decode("1", raw), 100.0, places=9)


# Exercises summarize() end to end including coverage, budget, 90% rule, and the three terminal
# statuses it assigns to A/A and A/B cases.
class SummarizeTests(unittest.TestCase):
    # Builds a list of (elapsed, change) pairs with the requested number of successful pairs and
    # None-padded attempts, used throughout to stage summarize() inputs.
    @staticmethod
    def _records(pairs, attempts=None, elapsed=1.0, change=1.5):
        attempts = attempts if attempts is not None else pairs
        rows = [(elapsed, change) for _ in range(pairs)]
        rows += [(elapsed, None) for _ in range(attempts - pairs)]
        return rows

    # Runs 27 pairs of zero change out of 30 attempts over 30 s, pins the sign-test lower bound at
    # zero, and confirms case 10001 stays INCONCLUSIVE when lo is not strictly positive.
    def test_exact_coverage_and_zero_lower_endpoint(self):
        rows = self._records(27, attempts=30, change=0.0)
        result = experiment.summarize(rows, 10001)
        self.assertEqual(result["low_pct"], 0.0)
        self.assertEqual(result["status"], "INCONCLUSIVE")

    # 23 successful pairs fall just below the hard floor of 24 so summarize must report INCONCLUSIVE
    # regardless of case or budget.
    def test_inconclusive_when_too_few_pairs(self):
        rows = self._records(pairs=23, elapsed=1.0)  # 23 < 24, attempts=23
        self.assertEqual(experiment.summarize(rows, 10000)["status"], "INCONCLUSIVE")

    # 30 pairs at 0.1 s each total 3 s which is far below the 18 s budget, so summarize returns
    # INCONCLUSIVE and omits the interval fields.
    def test_inconclusive_when_budget_unmet(self):
        rows = self._records(pairs=30, elapsed=0.1)  # total=3.0 < BUDGET=18
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertNotIn("low_pct", result)

    # With 24 pairs over 30 attempts the coverage check 10*24 < 9*30 fails, so summarize must stay
    # INCONCLUSIVE and omit width_pp.
    def test_inconclusive_when_ninety_percent_rule_fails(self):
        # pairs=24 but attempts=30 -> 10*24=240 < 9*30=270.
        rows = self._records(pairs=24, attempts=30, elapsed=1.0)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertNotIn("width_pp", result)

    # Patched sign-test interval (0.5, 1.0, 1.5) on an A/A case must flag A/A OUTSIDE ZERO with
    # width_pp = 1.0 because the interval misses zero entirely.
    @mock.patch("experiment.median_interval")
    def test_aa_outside_zero_flagged(self, interval):
        interval.return_value = (0.5, 1.0, 1.5)
        rows = self._records(pairs=24, elapsed=0.75)  # total=18.0 exactly
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "A/A OUTSIDE ZERO")
        self.assertAlmostEqual(result["width_pp"], 1.0)
        self.assertEqual(result["pairs"], 24)

    # Patched interval (-0.5, 0.1, 0.5) straddles zero so the A/A case remains INCONCLUSIVE and the
    # endpoints are passed through unchanged.
    @mock.patch("experiment.median_interval")
    def test_aa_spanning_zero_stays_inconclusive(self, interval):
        interval.return_value = (-0.5, 0.1, 0.5)
        rows = self._records(pairs=24, elapsed=0.75)
        result = experiment.summarize(rows, 10000)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertAlmostEqual(result["low_pct"], -0.5)
        self.assertAlmostEqual(result["high_pct"], 0.5)

    # Patched interval (0.1, 1.0, 2.0) on an A/B case clears zero on the low side and must be
    # labeled DETECTED.
    @mock.patch("experiment.median_interval")
    def test_detected_when_interval_strictly_positive(self, interval):
        interval.return_value = (0.1, 1.0, 2.0)
        rows = self._records(pairs=24, elapsed=0.75)
        self.assertEqual(experiment.summarize(rows, 10001)["status"], "DETECTED")

    # Patched interval (-0.1, 0.5, 1.0) on an A/B case still touches zero so summarize must return
    # INCONCLUSIVE, guarding against over-claiming a shift.
    @mock.patch("experiment.median_interval")
    def test_shift_covering_zero_stays_inconclusive(self, interval):
        interval.return_value = (-0.1, 0.5, 1.0)
        rows = self._records(pairs=24, elapsed=0.75)
        self.assertEqual(experiment.summarize(rows, 10001)["status"], "INCONCLUSIVE")

    # Verifies summarize propagates attempts, pairs, and the accumulated elapsed_s (24 rows at 0.75
    # s equals 18 s) regardless of the status verdict.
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
