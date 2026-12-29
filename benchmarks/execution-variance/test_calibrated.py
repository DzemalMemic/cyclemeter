"""Tests for the offline precision diagnostic feature construction and fitting."""

import unittest
from unittest.mock import patch

import numpy as np

import calibrated

from calibrated import calibration, features, fit


def _balanced_signs(process_count):
    """Return a ``(n, 48, 16)`` sign array with two A and two B inside every quartet."""
    pattern = np.array([-1, 1, -1, 1], dtype=int)
    return np.tile(pattern, (process_count, 48, 4)).copy()


def _uniform_events(process_count, a_cycles, b_cycles):
    """Return ``(n, 48, 16, 4)`` events with constant per-side cycle counts."""
    events = np.zeros((process_count, 48, 16, 4))
    pattern = np.array([a_cycles, b_cycles, a_cycles, b_cycles], dtype=float)
    events[..., 0] = np.tile(pattern, (process_count, 48, 4))
    return events


class FeaturesTests(unittest.TestCase):
    """Behavior of the feature matrix produced by ``features``."""

    def test_uniform_ratio_drives_power_mean_column(self):
        """A uniform ``B/A`` ratio puts ``log(ratio)`` into column 2 exactly."""
        events = _uniform_events(4, a_cycles=1000.0, b_cycles=1100.0)
        result = features(events, _balanced_signs(4), np.zeros(4), work="branch")
        self.assertEqual(result.shape, (4, 3))
        np.testing.assert_allclose(result[:, 0], 0.0)
        np.testing.assert_allclose(result[:, 1], 0.75 * np.log(1.1))
        np.testing.assert_allclose(result[:, 2], np.log(1.1), atol=1e-9)

    def test_extreme_magnitudes_remain_finite(self):
        """Very small and very large cycle counts never produce overflow."""
        for cycles in (1e-9, 1e12):
            events = _uniform_events(2, a_cycles=cycles, b_cycles=cycles * 1.05)
            signs = _balanced_signs(2)
            for work in ("branch", "memory"):
                result = features(events, signs, np.zeros(2), work=work)
                np.testing.assert_allclose(result[:, 2], np.log(1.05), atol=1e-12)

    def test_memory_and_branch_exponents_differ(self):
        """``memory`` and ``branch`` select distinct negative power exponents."""
        events = _uniform_events(2, a_cycles=1000.0, b_cycles=1000.0)
        # Half the B observations are 1% slower. A has constant cost.
        events[:, :, 1::4, 0] = 1010.0
        for work, power in (("branch", -100), ("memory", -1000)):
            result = features(events, _balanced_signs(2), np.zeros(2), work)
            expected = np.log((1 + 1.01**power) / 2) / power
            np.testing.assert_allclose(result[:, 2], expected, atol=1e-12)

    def test_empty_input_rejected(self):
        """An empty event block raises ``ValueError``."""
        with self.assertRaises(ValueError):
            features(
                np.zeros((0, 48, 16, 4)),
                np.zeros((0, 48, 16), dtype=int),
                np.zeros(0),
                work="branch",
            )

    def test_unbalanced_process_rejected(self):
        """Unequal A and B counts inside a process raises ``ValueError``."""
        events = _uniform_events(1, a_cycles=1000.0, b_cycles=1000.0)
        signs = _balanced_signs(1)
        signs[0, 0, 0] = 1  # Produces three B and one A inside this quartet.
        with self.assertRaises(ValueError):
            features(events, signs, np.zeros(1), work="branch")

    def test_incomplete_quartets_and_groups_are_excluded(self):
        """Ignore an incomplete quartet, and a whole group losing two quartets."""
        events = _uniform_events(1, 1000, 1000)
        events[0, 0, 0, 0] = 0
        events[0, 0, 1, 0] = 1
        events[0, 1, (0, 4), 0] = 0
        events[0, 1, 9, 0] = 1
        result = features(events, _balanced_signs(1), [0.0], "memory")
        np.testing.assert_allclose(result, 0, atol=1e-12)

    def test_no_complete_group_rejected(self):
        """Two complete quartets per group do not qualify."""
        events = _uniform_events(1, 1000, 1000)
        events[:, :, (0, 4), 0] = 0
        with self.assertRaises(ValueError):
            features(events, _balanced_signs(1), [0.0], "branch")

    def test_raw_dispersion_separates_processes_from_windows(self):
        """Within-process scatter is 1%, between-process scatter is 10%."""
        events = _uniform_events(3, 99, 101)
        events[..., 0] *= np.array([9, 10, 11])[:, None, None]
        events[:, 0, 0, 0] = 0
        result = calibrated.spread(events)
        self.assertEqual(result["median_cycles"], 1000)
        self.assertAlmostEqual(result["within_mad_pct"], 1)
        self.assertAlmostEqual(result["between_mad_pct"], 10)

    def test_uniform_shift_and_slow_window_cost_remain_distinct(self):
        """A faster band cannot veto a cost increase concentrated in slow windows."""
        events = _uniform_events(1, 100000, 100010)
        signs = _balanced_signs(1)
        weights = np.array([0.2, 0.5, 0.3])
        result = calibrated.channels(events, signs, [0.01], "branch", weights)
        for value in result.values():
            np.testing.assert_allclose(value, 0.01, atol=1e-10)
        events = _uniform_events(1, 100000, 100000)
        events[:, ::8, 1::2, 0] += 80
        result = calibrated.channels(
            events, signs, [0.0], "memory", np.array([0, 0, 1])
        )
        np.testing.assert_allclose(result["total"], 0.01)
        np.testing.assert_allclose(result["slow"], 0.08)

    def test_failed_primary_control_blocks_diagnostic_hits(self):
        """Without a centered A/A even a narrow positive diagnostic stays inconclusive."""
        events = _uniform_events(1, 1000, 1000)
        signs = _balanced_signs(1)
        rows = [(1.0, 0.0, events[0], signs[0])]
        record = dict(low_pct=0.02, median_pct=0.03, high_pct=0.04, width_pp=0.02)
        trials = [
            ("crossover", 10000, rows, record, []),
            ("crossover", 10001, rows, record, []),
        ]

        def limited_interval(values, indices):
            """Supply a tight interval even when the primary A/A has failed."""
            return dict(
                low_pct=-0.001 if values is None or values[0] == 0 else 0.002,
                center_pct=0.0,
                high_pct=0.004,
                width_pp=0.005,
            )

        with (
            patch.object(calibrated, "verified_conditions", return_value=trials),
            patch.object(calibrated, "bounds", side_effect=limited_interval),
        ):
            _, results = calibrated.session(
                None, "branch", 1, {}, np.array([1.0, 0.0, 0.0])
            )
        self.assertTrue(results)
        for r in results:
            self.assertEqual(r["status"], "INCONCLUSIVE")
            if r["condition"] == "aa":
                self.assertEqual(
                    (r["plus"], r["minus"]), ("INCONCLUSIVE", "INCONCLUSIVE")
                )


class FitTests(unittest.TestCase):
    """Behavior of the integer-tenths simplex fit."""

    def test_equal_session_weight_and_grid(self):
        """The mean covariance has diagonal [3,2,1] and a unique grid optimum."""
        result = fit([np.diag([5, 1, 1]), np.diag([1, 3, 1])])
        np.testing.assert_allclose(result, [0.2, 0.3, 0.5])

    def test_correlated_estimates_are_not_independent(self):
        """A perfect anticorrelation gives a zero-variance mix."""
        result = fit([[[1, -1, 0], [-1, 1, 0], [0, 0, 1]]])
        np.testing.assert_allclose(result, [0.5, 0.5, 0])

    def test_reject_missing_or_invalid_training(self):
        """Invalid inputs must not silently select a default set of weights."""
        for broken in ([], [np.eye(2)], [np.full((3, 3), np.nan)]):
            with self.assertRaises(ValueError):
                fit(broken)
        with self.assertRaises(ValueError):
            calibration([], "amd", "branch")


if __name__ == "__main__":
    unittest.main()
