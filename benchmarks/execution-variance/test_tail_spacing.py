"""Regression coverage for Cyclemeter's offline spacing diagnostics."""

import unittest
from unittest.mock import patch

import numpy as np

import tail_spacing as scan
from compare_reports import median_interval


class SpacingCaptureTests(unittest.TestCase):
    """Preserve the complete-quartet mask and one vote per eligible process."""

    def test_discarded_group_and_incomplete_quartet_cannot_set_maximum(self):
        """Two missing quartets lose the entire group, one loses only that quartet."""
        events = np.ones((2, 48, 16, 4))
        signs = np.tile([-1, 1, 1, -1], (2, 48, 4))
        events[0, 0, :, 0] = 100
        events[0, 0, [0, 4], 0] = 0
        events[0, 1, :4, 0] = [0, 90, 80, 70]
        events[0, 1, 4:8, 0] = [5, 6, 7, 8]
        a, b, counts = scan.ordered_cycles(events, signs)
        np.testing.assert_array_equal(counts, [374, 384])
        np.testing.assert_array_equal(a[0, :2], [8, 5])
        np.testing.assert_array_equal(b[0, :2], [7, 6])
        np.testing.assert_array_equal(a[0, 374:], 0)
        np.testing.assert_array_equal(b[0, 374:], 0)
        signs[1, 1, 0] = 1
        with self.assertRaises(ValueError):
            scan.ordered_cycles(events, signs)
        with self.assertRaises(ValueError):
            scan.ordered_cycles(events * 0, signs)

    def test_corrected_sign_interval_matches_scalar_inversion_with_ties(self):
        """Each cut pays for every comparison, even when its observed votes tie."""
        votes = np.arange(120)[:, None] // 2 + np.arange(96)
        computed = scan.spacing_intervals(votes)
        self.assertEqual(len(computed), 96)
        for j, result in enumerate(computed):
            self.assertEqual(result, median_interval(votes[:, j].tolist(), 504 * 96))
        self.assertEqual(scan.spacing_intervals(votes[:18]), [None] * 96)

    def test_failed_time_gate_retains_all_rows_without_inference(self):
        """Missing A/A coverage cannot be repaired by a replay."""
        trials = [
            (mode, case, [], {"low_pct": None, "high_pct": None}, [])
            for mode in scan.CROSSOVER_ARMS
            for case in (10000, 10001)
        ]
        with patch.object(scan, "verified_conditions", return_value=trials):
            detail, costs = scan.session(scan.Path("intel"), "branch", 1, {})
        self.assertEqual(len(detail), 2 * 8 * 96)
        self.assertEqual(len(costs), 2 * 8)
        for row in detail + costs:
            self.assertEqual(row["status"], "INCONCLUSIVE")
            self.assertIsNone(row["low_pct"])

    def test_abrupt_and_gradual_delays_are_distinct(self):
        """A gradual increase must not manufacture a step at the eighth boundary."""
        a = np.full((1, 384), 10000.0)
        counts = np.array([384])
        eighth = scan.replay(a, counts, "eighth")
        tenth = scan.replay(a, counts, "tenth")
        ramp = scan.replay(a, counts, "ramp")
        self.assertEqual(np.count_nonzero(eighth > a), 48)
        self.assertEqual(np.count_nonzero(tenth > a), 39)
        np.testing.assert_allclose(ramp[0, :48], np.linspace(10016, 10000, 48))
        self.assertAlmostEqual(scan.spacing(a, eighth, counts)[0, 47], 0.08)
        self.assertAlmostEqual(scan.spacing(a, tenth, counts)[0, 38], 0.10)
        self.assertLess(scan.spacing(a, ramp, counts)[0, 47], 0.01)

    def test_wider_gap_can_accompany_lower_total_cost(self):
        """Protect the distinction between a shape warning and a regression."""
        a = np.full((1, 384), 1000.0)
        b = a.copy()
        b[:, 48:] *= 0.99
        self.assertLess(b.sum(), a.sum())
        self.assertGreater(scan.spacing(a, b, np.array([384]))[0, 47], 0)


class ConstantCostTests(unittest.TestCase):
    """Ensure a uniform change cannot create an artificial gap between equal costs."""

    def test_uniform_replay_keeps_constant_windows_tied_at_all_cuts(self):
        """Fractional scaled cycles must not accumulate false spacing along the tail."""
        cycles = np.full((100, 384), 72727.0)
        counts = np.full(100, 384)
        changed = scan.replay(cycles, counts, "uniform")
        votes = scan.spacing(cycles, changed, counts)
        for interval in scan.spacing_intervals(votes):
            self.assertEqual(interval, (0.0, 0.0, 0.0))


class SpacingTests(unittest.TestCase):
    """Regression tests for spacing, replay and spacing_status."""

    def test_spacing_ratio_at_cut_48(self):
        """Column 47 equals 100*(ratioB/ratioA-1) at k=ceil(count/8) for varying coverage."""
        rng = np.random.default_rng(0)
        counts = np.array([378, 384, 352], dtype=int)
        a = np.zeros((len(counts), 384))
        b = np.zeros((len(counts), 384))
        for i, c in enumerate(counts):
            a[i, :c] = np.sort(rng.uniform(1.0, 2.0, size=c))[::-1]
            b[i, :c] = np.sort(rng.uniform(1.0, 2.0, size=c))[::-1]
        out = scan.spacing(a, b, counts)
        self.assertEqual(out.shape, (3, 96))
        for i, k in enumerate((48, 48, 44)):
            ra = a[i, k - 3 : k].sum() / a[i, k : k + 3].sum()
            rb = b[i, k - 3 : k].sum() / b[i, k : k + 3].sum()
            self.assertAlmostEqual(out[i, 47], 100.0 * (rb / ra - 1.0), places=6)

    def test_replay_spike_adds_to_largest_no_mutation(self):
        """replay('spike') returns a copy adding 0.01% of each row total to its max."""
        counts = np.array([384, 378], dtype=int)
        b = np.zeros((len(counts), 384))
        b[0, :384] = np.linspace(10.0, 1.0, 384)
        b[1, :378] = np.linspace(20.0, 2.0, 378)
        original = b.copy()
        out = scan.replay(b, counts, "spike")
        np.testing.assert_array_equal(b, original)
        for i in range(2):
            delta = out[i] - original[i]
            self.assertAlmostEqual(delta[0], 0.0001 * original[i].sum(), places=9)
            delta[0] = 0.0
            np.testing.assert_allclose(delta, 0.0, atol=1e-12)

    def test_spacing_status_gate(self):
        """Require both A/A checks and a strictly positive trial lower endpoint."""
        self.assertEqual(
            scan.spacing_status(True, (-1.0, 0.0, 1.0), (0.1, 0.5, 1.0)), "WIDER"
        )
        self.assertEqual(
            scan.spacing_status(False, (-1.0, 0.0, 1.0), (0.1, 0.5, 1.0)),
            "INCONCLUSIVE",
        )
        self.assertEqual(
            scan.spacing_status(True, (0.1, 0.5, 1.0), (0.2, 0.5, 1.0)), "INCONCLUSIVE"
        )
        self.assertEqual(
            scan.spacing_status(True, (-1.0, 0.0, 1.0), (0.0, 0.5, 1.0)), "INCONCLUSIVE"
        )
        self.assertEqual(
            scan.spacing_status(True, None, (0.1, 0.5, 1.0)), "INCONCLUSIVE"
        )
        self.assertEqual(
            scan.spacing_status(True, (-1.0, 0.0, 1.0), None), "INCONCLUSIVE"
        )
