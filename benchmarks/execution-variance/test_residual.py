"""Regression tests for the residual study.

Covers the two pure functions of ``residual.py``:

* ``contrasts(order, counts)`` collapses a length-16 ABBA/BAAB schedule into
  within-quartet ``log(B/A)`` pairs, plus any opposite-label boundary pair
  between two adjacent complete quartets; invalid quartets (any count <= 0)
  are dropped and never bridged across.
* ``location(logs)`` returns a natural-log center via the median seed
  followed by exactly five Cauchy-weighted means (scale 0.015).
"""

import math
import statistics
import unittest

from residual import contrasts, location


# Strips spaces from the readable schedule pattern and returns the remaining ABBA/BAAB characters as
# a list suitable for passing into contrasts.
def _schedule(pattern: str) -> list:
    return list(pattern.replace(" ", ""))


# Exercises residual.contrasts over ABBA/BAAB quartet schedules to check within-pair counts,
# boundary eligibility, and rejection of invalid quartets.
class ContrastsTests(unittest.TestCase):
    # Uses four pure ABBA quartets so every boundary is A adjacent to A, confirming only the two
    # opposite-label pairs inside each quartet contribute, totalling eight log(2) values.
    def test_pure_abba_has_no_boundary_pairs(self):
        order = _schedule("ABBA ABBA ABBA ABBA")
        counts = [10, 20, 20, 10] * 4
        logs = contrasts(order, counts)
        # Within each quartet two opposite-label adjacencies; boundaries are A|A.
        self.assertEqual(len(logs), 8)
        for value in logs:
            self.assertAlmostEqual(value, math.log(2.0))

    # Mixes two ABBA quartets with two BAAB quartets so exactly one adjacent complete boundary
    # becomes A next to B, yielding eight within-pairs plus one eligible boundary pair.
    def test_one_eligible_boundary(self):
        order = _schedule("ABBA ABBA BAAB BAAB")
        counts = [1, 2, 2, 1, 1, 2, 2, 1, 2, 1, 1, 2, 2, 1, 1, 2]
        logs = contrasts(order, counts)
        # 2 within-pairs per quartet (= 8), plus the one opposite A|B boundary.
        self.assertEqual(len(logs), 9)

    # Supplies a schedule whose last two quartets each have zero counts, leaving fewer than the
    # required complete quartets, so contrasts returns an empty list.
    def test_too_few_complete_quartets_returns_empty(self):
        order = _schedule("ABBA ABBA ABBA ABBA")
        counts = [1, 2, 2, 1, 1, 2, 2, 1, 0, 1, 1, 1, 0, 1, 1, 1]
        self.assertEqual(contrasts(order, counts), [])

    # Invalidates the second quartet so the three remaining complete quartets contribute two
    # within-pairs each and the adjacent A-to-A boundary adds nothing, totalling six logs.
    def test_invalid_quartet_excluded(self):
        order = _schedule("ABBA ABBA ABBA ABBA")
        counts = [1, 2, 2, 1, 0, 1, 1, 1, 1, 2, 2, 1, 1, 2, 2, 1]
        logs = contrasts(order, counts)
        # Three valid quartets contribute 2 within-pairs each; the only
        # adjacent complete-complete boundary is A|A, so no boundary pair.
        self.assertEqual(len(logs), 6)

    # Marks the second quartet invalid and verifies quartets one and three cannot bridge across the
    # gap, while the still-adjacent q3 and q4 boundary (B next to A) contributes one pair.
    def test_no_gap_compression(self):
        order = _schedule("ABBA BAAB BAAB ABBA")
        counts = [1, 2, 2, 1, 0, 1, 1, 1, 2, 1, 1, 2, 1, 2, 2, 1]
        logs = contrasts(order, counts)
        # Valid q1, q3, q4 => six within-pairs; only the q3|q4 boundary is
        # adjacent-complete and opposite (B|A). The q1|q3 boundary spans the
        # gap left by invalid q2 and must not produce a pair.
        self.assertEqual(len(logs), 7)

    # Feeds identical counts under ABBA and BAAB label schedules and checks every resulting log(B/A)
    # in the flipped run is the exact negation of the forward run.
    def test_reversing_labels_negates_each_pair(self):
        order = _schedule("ABBA ABBA ABBA ABBA")
        flipped = _schedule("BAAB BAAB BAAB BAAB")
        counts = [1, 3, 3, 1] * 4
        forward = contrasts(order, counts)
        reverse = contrasts(flipped, counts)
        self.assertEqual(len(forward), len(reverse))
        for a, b in zip(forward, reverse):
            self.assertAlmostEqual(a, -b, places=12)


# Exercises residual.location to verify the median-seeded Cauchy-weighted mean behaves as advertised
# under equality, additive shift, sign reversal, and single outliers.
class LocationTests(unittest.TestCase):
    # Confirms that four identical values return that value, showing the iterative reweighting
    # converges trivially when the input has no spread.
    def test_all_equal_values(self):
        self.assertAlmostEqual(location([0.3, 0.3, 0.3, 0.3]), 0.3)

    # Reproduces location by hand with statistics.median followed by five iterations of Cauchy
    # reweighting at scale 0.015 and asserts bit-close agreement.
    def test_matches_independent_five_step_calculation(self):
        sample = [0.002, 0.004, 0.006, 0.008, 0.050]
        center = statistics.median(sample)
        for _ in range(5):
            weights = [1.0 / (1.0 + ((x - center) / 0.015) ** 2) for x in sample]
            center = sum(w * x for w, x in zip(weights, sample)) / sum(weights)
        self.assertAlmostEqual(location(sample), center, places=12)

    # Add one distant observation to a near-zero series and verify that it retains a small influence
    # on the weighted center.
    def test_outlier_contributes_nonzero(self):
        near = [0.000, 0.001, -0.001, 0.0005, -0.0005]
        with_outlier = near + [0.5]
        self.assertNotAlmostEqual(location(with_outlier), location(near), places=10)

    # Shifts every input by log(1.0001) and checks the resulting center shifts by the same additive
    # constant, confirming equivariance of location under multiplicative scaling of the underlying
    # ratios.
    def test_multiplicative_scaling_shifts_by_log(self):
        base = [0.01, 0.02, -0.01, 0.015, 0.0, 0.005]
        shift = math.log(1.0001)
        shifted = [x + shift for x in base]
        self.assertAlmostEqual(location(shifted) - location(base), shift, places=12)

    # Negates every sample value and checks the returned center is the negation of the original,
    # confirming the estimator is odd-symmetric.
    def test_sign_reversal_negates_location(self):
        sample = [0.012, -0.004, 0.009, 0.001, -0.006, 0.003]
        self.assertAlmostEqual(
            location(sample), -location([-x for x in sample]), places=12
        )


if __name__ == "__main__":
    unittest.main()
