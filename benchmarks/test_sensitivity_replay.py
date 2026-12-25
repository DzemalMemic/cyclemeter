import unittest

from sensitivity_replay import replay


def control(**overrides):
    row = dict(case="aa", low_pct="-0.005", high_pct="0.004", pairs="27", attempted="30", elapsed_s="18")
    row.update(overrides)
    return row


class ReplayTest(unittest.TestCase):
    def test_exact_coverage_and_budget_are_eligible(self):
        self.assertEqual(replay(control()), "DETECTED")
        self.assertEqual(replay(control(pairs="24", attempted="24")), "DETECTED")

    def test_shift_multiplies_the_ratio(self):
        self.assertEqual(replay(control(low_pct="-0.009999")), "DETECTED")
        self.assertEqual(replay(control(low_pct="-0.0099991")), "INCONCLUSIVE")

    def test_invalid_control_or_missing_evidence_remains_inconclusive(self):
        for overrides in (
            dict(low_pct="0.001"),
            dict(high_pct="-0.001"),
            dict(low_pct=""),
            dict(high_pct=""),
            dict(low_pct="NaN"),
            dict(high_pct="Infinity"),
            dict(pairs="23", attempted="23"),
            dict(pairs="26"),
            dict(elapsed_s="17.99"),
        ):
            with self.subTest(**overrides):
                self.assertEqual(replay(control(**overrides)), "INCONCLUSIVE")

    def test_rejects_physical_positive_control(self):
        with self.assertRaises(ValueError):
            replay(control(case="0.01"))


if __name__ == "__main__":
    unittest.main()
