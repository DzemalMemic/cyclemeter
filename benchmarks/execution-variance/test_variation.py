"""Replayed window-level diagnostics. Excluded observations never change a verdict."""

import unittest

import numpy as np

from variation import metrics


# Groups window-dispersion checks against variation.metrics, covering constant-work paired CPI, work
# changes with equal CPI, and rejection of nonpositive instruction counts.
class Dispersion(unittest.TestCase):
    # Builds pairs with identical instruction counts but a 1.25x CPI jump, checks
    # instructions_span_pct is zero, paired_cpi_pct is 25, cpi_span_pct matches the 0.5/2.25 ratio,
    # and the input array is untouched.
    def test_constant_instruction_count_with_variable_cpi(self):
        data = np.array([[[[100, 50, 0, 0], [125, 50, 1, 1]] * 4]], dtype=float)
        counts = data.copy()
        out = metrics(data, np.ones(data.shape[:3], bool))
        self.assertEqual(out["instructions_span_pct"], 0)
        self.assertAlmostEqual(out["paired_cpi_pct"], 25)
        self.assertAlmostEqual(out["cpi_span_pct"], 100 * 0.5 / 2.25)
        np.testing.assert_array_equal(data, counts)

    # Masks two windows and feeds a pair where B scales both counts by two, checking paired CPI
    # stays zero while paired_instructions_pct and paired_cycles_pct hit 100 and only two windows
    # survive.
    def test_equal_cpi_when_work_changes(self):
        data = np.array(
            [[[[100, 50, 0, 0], [200, 100, 1, 1], [0, 0, 0, 0], [999999, 1, 4, 6]]]],
            dtype=float,
        )
        out = metrics(data, np.array([[[True, True, False, False]]]))
        self.assertEqual(out["windows"], 2)
        self.assertEqual(out["paired_cpi_pct"], 0)
        self.assertEqual(out["cpi_span_pct"], 0)
        self.assertAlmostEqual(out["paired_instructions_pct"], 100)
        self.assertAlmostEqual(out["paired_cycles_pct"], 100)

    # Supplies a pair whose first window has zero instructions and expects metrics to raise
    # ValueError mentioning a positive instruction count.
    def test_missing_instructions_fail_the_diagnostic(self):
        data = np.array([[[[100, 0, 0, 0], [150, 50, 1, 1]]]], dtype=float)
        with self.assertRaisesRegex(ValueError, "positive instruction count"):
            metrics(data, np.ones(data.shape[:3], bool))
