"""Regression tests for the new cyclemeter switch module (f827262)."""

import unittest

from switch import normalize, estimate

PHYS_A = "ABABABABBABABABA"
PHYS_B = "BABABABAABABABAB"
CANON_A = "ABBAABBABAABBAAB"


def _permute(seq):
    out = []
    for i in range(0, 16, 4):
        q = list(seq[i : i + 4])
        q[2], q[3] = q[3], q[2]
        out.extend(q)
    return out


def _build(schedule, counts, pct="50"):
    line = schedule + " " + " ".join(str(c) for c in counts) + " " + pct
    return "\n".join([line] * 48)


class NormalizeTests(unittest.TestCase):
    def test_label_and_count_quartet_swap(self):
        counts = list(range(1, 17))
        first = normalize(_build(PHYS_A, counts)).splitlines()[0]
        expected_counts = _permute(counts)
        parts = first.split()
        self.assertEqual(parts[0], CANON_A)
        self.assertEqual([int(x) for x in parts[1:17]], expected_counts)
        self.assertEqual(parts[17], "50")

    def test_unknown_physical_order_raises(self):
        with self.assertRaises(ValueError):
            normalize(_build("AAAAAAAAAAAAAAAA", list(range(16))))

    def test_wrong_field_count_raises(self):
        raw = "\n".join([PHYS_A + " 1 2 3 4"] * 48)
        with self.assertRaises(ValueError):
            normalize(raw)


class EstimateTests(unittest.TestCase):
    def test_log_ratio_scaled_B_over_A_gives_positive_hundredth(self):
        counts = [10001 if ch == "B" else 10000 for ch in PHYS_A]
        self.assertAlmostEqual(estimate(_build(PHYS_A, counts)), 0.01, places=10)

    def test_reciprocal_label_swap_gives_negative_sign(self):
        counts = [10000 if ch == "B" else 10001 for ch in PHYS_A]
        self.assertAlmostEqual(
            estimate(_build(PHYS_A, counts)), -100 / 10001, places=10
        )

    def test_alternate_physical_order_preserves_sign(self):
        counts = [10001 if ch == "B" else 10000 for ch in PHYS_B]
        self.assertAlmostEqual(estimate(_build(PHYS_B, counts)), 0.01, places=10)

    def test_quartet_with_extreme_positive_next_to_zero_is_ignored(self):
        counts = [10001 if ch == "B" else 10000 for ch in PHYS_A]
        counts[0], counts[1] = 10**9, 0
        self.assertAlmostEqual(estimate(_build(PHYS_A, counts)), 0.01, places=10)


class ProcessBoundaryTests(unittest.TestCase):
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
