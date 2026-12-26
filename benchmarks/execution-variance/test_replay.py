"""Independent replay tests using deterministic four-counter fixtures."""

import base64
import unittest
import numpy as np
from audit import FORMAT, inspect, unpack
from experiment import summarize
from audit import probe_contrasts


def encoded(rejected=0, corrupt=False):
    groups = np.zeros(48, dtype=FORMAT)
    groups["labels"][::2] = 0x55AA
    groups["labels"][1::2] = 0xAA55
    groups["events"][:] = [100000, 10000, 5, 2]
    groups["rejected"][0] = rejected
    if not corrupt:
        for i in range(4):
            if rejected & (1 << i):
                groups["events"][0, 4 * i : 4 * i + 4] = 0
    return base64.b64encode(groups.tobytes())


class Replays(unittest.TestCase):
    def test_whole_bracket_is_discarded(self):
        self.assertEqual(unpack(encoded(15), "fixed", 42, "amd")[3], 16)
        for mode in ("control", "fixed"):
            self.assertEqual(unpack(encoded(2), mode, 42, "amd")[3], 4)
        with self.assertRaises(AssertionError):
            unpack(encoded(2), "fixed", 42, "intel")
        with self.assertRaises(AssertionError):
            unpack(encoded(15, True), "fixed", 42, "intel")

    def test_known_probe_cost_and_missing_group(self):
        assignment = np.tile([1, 0, 0, 1], (30, 12))
        data = np.ones((30, 48, 16, 4), float) * 1000
        valid = np.ones((30, 48, 16), bool)
        valid[:, 0, 4:8] = False
        data[:, :, 6, 0] += assignment * 5
        data[:, 0, 6, 0] = 50000
        out = probe_contrasts(
            "intel", 1, data, assignment, valid, np.ones(30, bool), np.ones(30)
        )
        self.assertEqual(out[1]["matched_groups"], 30 * 23)
        for row, expected in zip(out, [0, 0.5, 0, 0.5]):
            self.assertAlmostEqual(row["median_pct"], expected)

    def test_reject_missing_probe_assignments(self):
        with self.assertRaises(AssertionError):
            unpack(encoded(), "probe", 42, "amd")

    def test_zero_difference_and_uniform_b_slowdown(self):
        counts, signs, assignment, lost = unpack(encoded(), "fixed", 5489, "intel")
        for case in [10000, 10001]:
            if case == 10001:
                counts[:, :, 0] += (signs > 0) * 10
            values = [(0.75, 0.01 if case == 10001 else 0.0)] * 24
            rows = [(t, v, counts, signs, assignment, lost, 0) for t, v in values]
            out, stress, _ = inspect(
                "intel", 1, "fixed", case, rows, summarize(values, case)
            )
            self.assertEqual(
                out["status"], "DETECTED" if case == 10001 else "INCONCLUSIVE"
            )
            self.assertAlmostEqual(out["a_first"], 0.0 if case == 10000 else 0.01)
            self.assertAlmostEqual(out["b_first"], 0.0 if case == 10000 else 0.01)
            if case == 10000:
                self.assertTrue(out["replay"] and out["negative"])
                self.assertAlmostEqual(stress[0]["response_pct"], 0.01)
                self.assertEqual(len(stress), 9)

    def test_first_window_penalty_is_not_a_label_effect(self):
        d, s, assignment, lost = unpack(encoded(), "fixed", 5489, "intel")
        d[:, 0, 0] = 101000
        rows = [(0.75, 0.0, d, s, assignment, lost, 0)] * 24
        stored = summarize([(0.75, 0.0)] * 24, 10000)
        output, _, _ = inspect("intel", 1, "fixed", 10000, rows, stored)
        self.assertAlmostEqual(output["pair_0"], -100 / 101)
        self.assertAlmostEqual(output["pair_1"], 0.0)
        self.assertEqual(output["status"], "INCONCLUSIVE")

    def test_incomplete_group_rejection_does_not_remove_cost(self):
        counts, signs, assignment, lost = unpack(encoded(), "fixed", 5489, "intel")
        counts[:4] = 0
        accepted = (0.75, 0.0, counts, signs, assignment, 64, 16)
        bad = counts.copy()
        bad[4] = 0
        rejected = (0.75, None, bad, signs, assignment, 80, 20)
        rows = [accepted] * 24 + [rejected] * 3
        stored = summarize([(r[0], r[1]) for r in rows], 10000)
        out, _, _ = inspect("amd", 1, "fixed", 10000, rows, stored)
        self.assertEqual(out["pairs"], 24)
        self.assertEqual(out["elapsed_s"], 20.25)
        self.assertFalse(out["replay"])
        self.assertIsNone(out["low_pct"])
        self.assertEqual(out["status"], "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
