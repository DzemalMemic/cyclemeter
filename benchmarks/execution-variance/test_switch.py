"""Regression tests for the new cyclemeter switch module (f827262)."""

import unittest

from switch import normalize, estimate

PHYS_A = "ABABABABBABABABA"
PHYS_B = "BABABABAABABABAB"
CANON_A = "ABBAABBABAABBAAB"


# Copy the 16 entries and swap the last two positions of each quartet, at zero-based indices 2 and
# 3, to mirror the permutation in normalize.
def _permute(seq):
    out = []
    for i in range(0, 16, 4):
        q = list(seq[i : i + 4])
        q[2], q[3] = q[3], q[2]
        out.extend(q)
    return out


# Produces forty-eight identical raw lines made of the given physical schedule, counts, and
# percentage field, for feeding into normalize and estimate.
def _build(schedule, counts, pct="50"):
    line = schedule + " " + " ".join(str(c) for c in counts) + " " + pct
    return "\n".join([line] * 48)


# Groups tests that normalize maps the two known physical ABAB-family schedules to the canonical
# ABBA form and rejects unknown or malformed input.
class NormalizeTests(unittest.TestCase):
    # Feeds PHYS_A with distinct integers one through sixteen, checks the first normalized line
    # renames the schedule to CANON_A, permutes the counts quartetwise, and keeps the percentage
    # field unchanged.
    def test_label_and_count_quartet_swap(self):
        counts = list(range(1, 17))
        first = normalize(_build(PHYS_A, counts)).splitlines()[0]
        expected_counts = _permute(counts)
        parts = first.split()
        self.assertEqual(parts[0], CANON_A)
        self.assertEqual([int(x) for x in parts[1:17]], expected_counts)
        self.assertEqual(parts[17], "50")

    # Passes an all-A schedule that matches no known physical order and expects normalize to raise
    # ValueError.
    def test_unknown_physical_order_raises(self):
        with self.assertRaises(ValueError):
            normalize(_build("AAAAAAAAAAAAAAAA", list(range(16))))

    # Truncate the record to four counts and check that normalization rejects an incomplete
    # schedule.
    def test_wrong_field_count_raises(self):
        raw = "\n".join([PHYS_A + " 1 2 3 4"] * 48)
        with self.assertRaises(ValueError):
            normalize(raw)


# Groups tests covering switch.estimate across both physical orders, label swaps, and invalidation
# of a quartet through extreme and zero counts.
class EstimateTests(unittest.TestCase):
    # Set B to 10001 and A to 10000 under PHYS_A and check that converting the log ratio back to a
    # percentage gives 0.01.
    def test_log_ratio_scaled_B_over_A_gives_positive_hundredth(self):
        counts = [10001 if ch == "B" else 10000 for ch in PHYS_A]
        self.assertAlmostEqual(estimate(_build(PHYS_A, counts)), 0.01, places=10)

    # Reciprocates the label-to-count mapping so A is 10001 and B is 10000, expecting estimate to
    # return a negative value close to -100/10001.
    def test_reciprocal_label_swap_gives_negative_sign(self):
        counts = [10000 if ch == "B" else 10001 for ch in PHYS_A]
        self.assertAlmostEqual(
            estimate(_build(PHYS_A, counts)), -100 / 10001, places=10
        )

    # Use the complementary physical schedule with the same 0.01% B increase and verify that the
    # B-over-A estimate retains its sign.
    def test_alternate_physical_order_preserves_sign(self):
        counts = [10001 if ch == "B" else 10000 for ch in PHYS_B]
        self.assertAlmostEqual(estimate(_build(PHYS_B, counts)), 0.01, places=10)

    # Set only the first two counts of the first quartet to 10^9 and zero. The estimator must
    # ignore the whole quartet and recover the planted 0.01% from the others.
    def test_quartet_with_extreme_positive_next_to_zero_is_ignored(self):
        counts = [10001 if ch == "B" else 10000 for ch in PHYS_A]
        counts[0], counts[1] = 10**9, 0
        self.assertAlmostEqual(estimate(_build(PHYS_A, counts)), 0.01, places=10)


# Groups decode and estimate boundary checks over mixtures of the two physical schedules together
# with lines explicitly marked unavailable.
class ProcessBoundaryTests(unittest.TestCase):
    # Interleaves PHYS_A and PHYS_B valid lines with four unavailable lines, checks decode and
    # estimate recover 0.01 after normalization, and verifies replacing one more good line with
    # unavailable drives decode to None.
    def test_unavailable_groups_and_mixed_orders(self):
        from experiment import decode

        good = [
            _build(o, [10001 if x == "B" else 10000 for x in o], "0.01").splitlines()[0]
            for o in (PHYS_A, PHYS_B)
        ]
        bad = _build(PHYS_B, [0] * 8 + [1] * 8, "unavailable").splitlines()[0]
        raw = "\n".join(good * 22 + [bad] * 4)
        self.assertAlmostEqual(decode("adjacent", normalize(raw)), 0.01, places=10)
        self.assertAlmostEqual(estimate(raw), 0.01, places=10)
        self.assertIsNone(decode("adjacent", normalize(raw.replace(good[0], bad, 1))))
