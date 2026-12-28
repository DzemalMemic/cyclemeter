import unittest

from sensitivity_replay import replay


# Builds a canonical eligible A/A row with 27 pairs out of 30 attempts over 18 s and a tight
# interval, letting each test override only the fields it needs.
def control(**overrides):
    row = dict(case="aa", low_pct="-0.005", high_pct="0.004", pairs="27", attempted="30", elapsed_s="18")
    row.update(overrides)
    return row


# Covers the replay() helper for the sensitivity analysis, pinning down eligibility edges, the exact
# scaling of the lower bound, and rejection of positive controls.
class ReplayTest(unittest.TestCase):
    # The canonical control and the minimum-eligible 24/24 variant must both be DETECTED because the
    # shifted lower bound is strictly positive in each case.
    def test_exact_coverage_and_budget_are_eligible(self):
        self.assertEqual(replay(control()), "DETECTED")
        self.assertEqual(replay(control(pairs="24", attempted="24")), "DETECTED")

    # A low_pct of -0.009999 still clears zero after the 1.0001 times low plus 0.01 shift
    # (DETECTED), while -0.0099991 falls just short and must stay INCONCLUSIVE.
    def test_shift_multiplies_the_ratio(self):
        self.assertEqual(replay(control(low_pct="-0.009999")), "DETECTED")
        self.assertEqual(replay(control(low_pct="-0.0099991")), "INCONCLUSIVE")

    # Vary sign, coverage, budget and endpoint validity to check that ineligible controls all remain
    # inconclusive.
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

    # Passing a row whose case is not aa must raise because replay is defined only on the null
    # controls and refuses physical positive inputs.
    def test_rejects_physical_positive_control(self):
        with self.assertRaises(ValueError):
            replay(control(case="0.01"))


if __name__ == "__main__":
    unittest.main()
