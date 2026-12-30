"""Deterministic regression tests for the miss-contrast vote and its guard."""

import unittest

import numpy as np

from miss_contrast import contrast, guarded
from phase_audit import decisions, score
from walsh import critical_indices


def capture(n=6, cycles=100000.0, branch=0.0, cache=0.0, shift_b_pct=0.0):
    """Build groups with both orientations of the crossover."""
    signs = np.tile([-1, 1] * 4 + [1, -1] * 4, (n, 48, 1))
    events = np.zeros((n, 48, 16, 4), dtype=np.float64)
    events[..., 0] = cycles
    events[..., 1] = cycles  # instructions placeholder
    events[..., 2] = branch
    events[..., 3] = cache
    events[..., 0][signs > 0] *= 1.0 + shift_b_pct / 100.0
    return events, signs


class ContrastContracts(unittest.TestCase):
    def test_branch_votes_are_percent_and_lag_independent(self):
        events, signs = capture(shift_b_pct=0.5, branch=200.0)
        plain, plain_misses = contrast(events, signs, "branch", None)
        with_lags, with_lag_misses = contrast(events, signs, "branch", np.full(6, 9.9))
        self.assertIsNotNone(plain)
        np.testing.assert_allclose(plain, with_lags)
        np.testing.assert_allclose(plain_misses, with_lag_misses)
        np.testing.assert_allclose(plain, 0.5, atol=1e-10)

    def test_memory_withholds_without_lag_input(self):
        events, signs = capture(shift_b_pct=0.5, cache=300.0)
        self.assertIsNone(contrast(events, signs, "memory", None)[0])
        votes, _ = contrast(events, signs, "memory", np.full(6, 0.5))
        self.assertIsNotNone(votes)
        np.testing.assert_allclose(votes, np.full(6, 0.5), atol=1e-10)
        events[..., 3][signs > 0] += 2
        votes, deltas = contrast(events, signs, "memory", np.zeros(6))
        expected = 100 * np.expm1((np.log1p(0.005) - 2 * 0.000060) / 2)
        np.testing.assert_allclose(votes, expected, atol=1e-10)
        np.testing.assert_array_equal(deltas, np.full(6, 2))

    def test_uniform_replay_matches_recomputing_nonconstant_windows(self):
        events, signs = capture()
        rng = np.random.default_rng(42)
        events[..., 0] += rng.normal(0, 850, signs.shape)
        events[..., 2:] = rng.integers(50, 80, events[..., 2:].shape)
        lags = np.linspace(-0.05, 0.04, len(events))
        for work in ("branch", "memory"):
            prior, _ = contrast(events, signs, work, lags)
            for factor in (1.0001, 0.9999):
                changed = events.copy()
                changed[..., 0][signs > 0] *= factor
                moved_lags = (100 + lags) * factor - 100
                moved, _ = contrast(changed, signs, work, moved_lags)
                np.testing.assert_allclose(
                    moved, (100 + prior) * factor - 100, atol=1e-10, rtol=0
                )

    def test_uniform_miss_translation_leaves_vote_invariant(self):
        events, signs = capture(shift_b_pct=0.5, branch=1000.0)
        base, _ = contrast(events, signs, "branch", None)
        shifted = events.copy()
        shifted[..., 2] += 42.0  # artificial uniform branch-miss shift
        after, _ = contrast(shifted, signs, "branch", None)
        np.testing.assert_allclose(base, after)

    def test_delta_misses_report_b_minus_a(self):
        events, signs = capture()
        events[..., 2][signs < 0] = 10.0
        events[..., 2][signs > 0] = 15.0
        votes, deltas = contrast(events, signs, "branch", None)
        np.testing.assert_allclose(deltas, 5.0)
        np.testing.assert_allclose(votes, 100 * np.expm1(-0.000170 * 5))

    def test_inputs_never_mutated(self):
        events, signs = capture(shift_b_pct=0.3, branch=7.0, cache=3.0)
        events_snapshot = events.copy()
        signs_snapshot = signs.copy()
        contrast(events, signs, "branch", None)
        contrast(events, signs, "memory", np.full(6, 0.2))
        np.testing.assert_array_equal(events, events_snapshot)
        np.testing.assert_array_equal(signs, signs_snapshot)

    def test_invalid_quartet_is_dropped_without_mutation(self):
        events, signs = capture(shift_b_pct=0.4, branch=200.0)
        events[0, 0, [0, 3], 0] = 0.0
        events[0, 0, 1, 2] = 100000  # Inside the incomplete quartet.
        snapshot = events.copy()
        votes, deltas = contrast(events, signs, "branch", None)
        np.testing.assert_array_equal(events, snapshot)
        np.testing.assert_allclose(votes, 0.4, atol=1e-10)
        np.testing.assert_allclose(deltas, 0)


class GuardGates(unittest.TestCase):
    def test_insufficient_processes_or_invalid_data_withhold_the_interval(self):
        votes = np.linspace(-0.1, 0.2, 32)
        self.assertIsNone(guarded(votes[:23], np.zeros(23), {})[1])
        indices = critical_indices([32])
        for value, misses in (
            (votes, np.zeros(31)),
            (votes * np.nan, np.zeros(32)),
            (votes, np.full(32, np.nan)),
            (None, np.zeros(32)),
        ):
            interval, _ = guarded(value, misses, indices)
            self.assertIsNone(interval["low_pct"])
            self.assertIsNone(interval["high_pct"])

    def test_miss_shift_withholds_an_otherwise_clear_result(self):
        votes = np.linspace(0.01, 0.02, 32)
        indices = critical_indices([32])
        interval, _ = guarded(votes, np.zeros(32), indices)
        self.assertGreater(interval["low_pct"], 0)
        for shift in (-3, 3):
            interval, limits = guarded(votes, np.full(32, shift), indices)
            self.assertEqual(limits, (shift, shift, shift))
            self.assertIsNone(interval["low_pct"])
            self.assertIsNone(interval["high_pct"])

    def test_primary_aa_blocks_secondary_decisions(self):
        centered = None, dict(low_pct=-0.001, high_pct=0.001, width_pp=0.002)
        moved = None, dict(low_pct=0.01, high_pct=0.02, width_pp=0.01)
        data = {("conditional", "aa"): centered, ("conditional", "extra"): moved}
        for row in decisions(data, lags=True, misses=True):
            if row["channel"] == "conditional":
                self.assertEqual(row["status"], "INCONCLUSIVE")
                if row["condition"] == "aa":
                    self.assertEqual(row["plus"], "INCONCLUSIVE")
                    self.assertEqual(row["minus"], "INCONCLUSIVE")

    def test_burst_of_misses_keeps_the_raw_slowdown(self):
        for work, amount in (("branch", 100), ("memory", 225)):
            events, signs = capture(32)
            shifts = np.linspace(-0.001, 0.001, 32)
            events[..., 0] *= 1 + (signs > 0) * shifts[:, None, None] / 100
            indices = critical_indices([32])
            data = {}
            for label, factor in (("aa", 1), ("burst_replay", 1.0008)):
                changed = events.copy()
                changed[:, ::8, :, 0] *= np.where(signs[:, ::8] > 0, factor, 1)
                snapshot = changed.copy()
                score(
                    data,
                    label,
                    changed,
                    signs,
                    shifts,
                    work,
                    np.array([1, 0, 0]),
                    indices,
                    indices,
                    lags=True,
                    misses=True,
                )
                np.testing.assert_array_equal(changed, snapshot)
            rows = {
                (row["channel"], row["condition"]): row
                for row in decisions(data, lags=True, misses=True)
            }
            for label in ("miss_only", "miss_burst"):
                row = rows["conditional", label]
                self.assertEqual(row["miss_low"], amount / 8)
                self.assertEqual(row["status"], "INCONCLUSIVE")
            self.assertEqual(rows["total", "burst_replay"]["status"], "DETECTED")

    def test_conditional_diagnosis_never_promotes_an_uncertain_physical_change(self):
        centered = None, dict(low_pct=-0.001, high_pct=0.001, width_pp=0.002)
        moved = None, dict(low_pct=0.005, high_pct=0.012, width_pp=0.007)
        data = {
            ("sign", "aa"): centered,
            ("sign", "extra"): centered,
            ("sign", "periodic"): moved,
            ("conditional", "aa"): centered,
            ("conditional", "extra"): moved,
            ("conditional", "periodic"): moved,
        }
        rows = {
            (row["channel"], row["condition"]): row
            for row in decisions(data, lags=True, misses=True)
        }
        self.assertEqual(rows["conditional", "aa"]["plus"], "DETECTED")
        self.assertEqual(rows["conditional", "extra"]["status"], "INCONCLUSIVE")
        self.assertEqual(rows["conditional", "periodic"]["status"], "DETECTED")
        self.assertEqual(rows["sign", "extra"]["status"], "INCONCLUSIVE")
        self.assertEqual(rows["sign", "periodic"]["status"], "DETECTED")

    def test_small_miss_drift_can_imply_a_false_change_despite_the_miss_guard(self):
        events, signs = capture(32, branch=4800)
        # Keep the miss median at zero while the cycle residuals change.
        offsets = np.linspace(-2, 2, 32)[:, None, None]
        events[..., 2] += offsets * (signs > 0)
        shifts = np.linspace(-0.001, 0.001, 32)
        events[..., 0] *= np.exp(0.000170 * offsets * (signs > 0))
        events[..., 0] *= 1 + (signs > 0) * shifts[:, None, None] / 100
        indices = critical_indices([32])
        data = {}
        score(
            data,
            "aa",
            events,
            signs,
            shifts,
            "branch",
            np.array([1, 0, 0]),
            indices,
            indices,
            lags=True,
            misses=True,
        )
        rows = {
            row["condition"]: row
            for row in decisions(data, lags=True, misses=True)
            if row["channel"] == "conditional"
        }
        self.assertEqual(rows["aa"]["status"], "CENTERED")
        self.assertLess(rows["miss_drift"]["high_pct"], 0)
        self.assertGreater(rows["miss_drop"]["low_pct"], 0)
        for name in ("miss_drop", "miss_drift", "coupled_slowdown"):
            self.assertEqual(rows[name]["status"], "INCONCLUSIVE")
        self.assertAlmostEqual(
            rows["coupled_slowdown"]["center_pct"],
            (100 + rows["miss_drift"]["center_pct"]) * 1.0001 - 100,
        )
