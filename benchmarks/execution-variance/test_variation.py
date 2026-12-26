"""Replayed window-level diagnostics. Excluded observations never change a verdict."""

import unittest

import numpy as np

from variation import metrics


class Dispersion(unittest.TestCase):
    def test_constant_instruction_count_with_variable_cpi(self):
        data = np.array([[[[100, 50, 0, 0], [125, 50, 1, 1]] * 4]], dtype=float)
        counts = data.copy()
        out = metrics(data, np.ones(data.shape[:3], bool))
        self.assertEqual(out["instructions_span_pct"], 0)
        self.assertAlmostEqual(out["paired_cpi_pct"], 25)
        self.assertAlmostEqual(out["cpi_span_pct"], 100 * 0.5 / 2.25)
        np.testing.assert_array_equal(data, counts)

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

    def test_missing_instructions_fail_the_diagnostic(self):
        data = np.array([[[[100, 0, 0, 0], [150, 50, 1, 1]]]], dtype=float)
        with self.assertRaisesRegex(ValueError, "positive instruction count"):
            metrics(data, np.ones(data.shape[:3], bool))
