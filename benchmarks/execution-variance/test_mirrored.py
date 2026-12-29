"""Mirrored schedule invariants, native routing and replay validation."""

import base64
import unittest
from unittest import mock

import numpy as np

from audit import FORMAT, unpack
from phase_audit import matched_costs
from residency import MIRRORED_ARMS, PHASE_ARMS, methods_for
from run import MIRRORED_SEEDS, mirrored_labels, observe
from test_phase import capture


class MirroredLabelsTest(unittest.TestCase):
    def test_complementary_orientations(self):
        """Seeds differing in parity emit bitwise complementary 48-label vectors."""
        a, b = mirrored_labels(6), mirrored_labels(7)
        self.assertEqual(len(a), 48)
        self.assertEqual(MIRRORED_SEEDS, (21, 151))
        self.assertEqual([label & 1 for label in a[:8]], [0, 1, 1, 0, 1, 0, 0, 1])
        for i in range(0, 48, 2):
            self.assertNotEqual(a[i], a[i + 1])
        self.assertTrue(all(x in (0x55AA, 0xAA55) for x in a))
        self.assertTrue(all(x ^ y == 0xFFFF for x, y in zip(a, b)))

    def test_each_offset_modulo_eight_is_balanced(self):
        """Three of six sweeps invert at any offset mod 8, giving three of each side."""
        for seed in (6, 7):
            labels = mirrored_labels(seed)
            for offset in range(8):
                column = labels[offset::8]
                self.assertEqual(column.count(0x55AA), 3)
                self.assertEqual(column.count(0xAA55), 3)


class MirroredObserveTest(unittest.TestCase):
    def test_native_uses_phase_schedule_and_remapped_seed(self):
        """Mirrored reuses the phase native with the parity-selected MIRRORED_SEEDS entry."""
        with mock.patch(
            "run.subprocess.run", return_value=capture(mirrored_labels(7))
        ) as runner:
            observe("mirrored", "branch", 10001, 7)
        argv = runner.call_args.args[0]
        self.assertEqual(argv[1], "phase")
        self.assertEqual(argv[4], str(MIRRORED_SEEDS[1]))
        self.assertEqual(argv[5], "regular")

    def test_positive_and_periodic_arms_route_control_rounds(self):
        """Both control variants use 10000 rounds and preserve the seed remap."""
        for prefix, treatment in (("positive_", "positive"), ("periodic_", "periodic")):
            with (
                self.subTest(prefix=prefix),
                mock.patch(
                    "run.subprocess.run", return_value=capture(mirrored_labels(6))
                ) as runner,
            ):
                self.assertIn(prefix + "mirrored", methods_for(MIRRORED_ARMS))
                observe(prefix + "mirrored", "branch", 10001, 6)
                argv = runner.call_args.args[0]
                self.assertEqual(argv[1], "phase")
                self.assertEqual(argv[3], "10000")
                self.assertEqual(argv[4], str(MIRRORED_SEEDS[0]))
                self.assertEqual(argv[5], treatment)

    def test_corrupt_label_rejected(self):
        """One group-wide flip departs from the mirrored formula and is refused."""
        labels = mirrored_labels(7)
        labels[0] ^= 0xFFFF
        with mock.patch("run.subprocess.run", return_value=capture(labels)):
            with self.assertRaisesRegex(ValueError, "bad mirrored order"):
                observe("mirrored", "branch", 10001, 7)

    def test_opposite_parity_seed_rejected(self):
        """Labels drawn with the other parity never match and are refused."""
        with mock.patch("run.subprocess.run", return_value=capture(mirrored_labels(6))):
            with self.assertRaisesRegex(ValueError, "bad mirrored order"):
                observe("mirrored", "branch", 10001, 7)

    def test_nonzero_prelude_count_rejected(self):
        """Mirrored inherits the zero-prelude budget from the plain phase schedule."""
        reply = capture(mirrored_labels(7))
        reply.stdout = reply.stdout[: 48 * FORMAT.itemsize] + b"96 ring 768 0 0"
        with mock.patch("run.subprocess.run", return_value=reply):
            with self.assertRaisesRegex(ValueError, "unexpected prelude count"):
                observe("mirrored", "branch", 10001, 7)


class MirroredReplayTest(unittest.TestCase):
    def _record(self, labels):
        groups = np.zeros(48, dtype=FORMAT)
        groups["labels"] = labels
        groups["events"][:, :, 0] = 100
        return base64.b64encode(groups.tobytes()).decode()

    def test_unpack_accepts_matching_seed(self):
        unpack(self._record(mirrored_labels(7)), "mirrored", 7, "intel")

    def test_unpack_rejects_mismatched_seed(self):
        """Replay guards against swapping the audit seed between capture and audit."""
        with self.assertRaises(AssertionError):
            unpack(self._record(mirrored_labels(6)), "mirrored", 7, "intel")


class DefaultsTest(unittest.TestCase):
    def test_existing_schedule_tuples_untouched(self):
        self.assertEqual(PHASE_ARMS, ("crossover", "phase"))
        self.assertEqual(MIRRORED_ARMS, ("crossover", "mirrored"))

    def test_methods_for_adds_positive_and_periodic_mirrored(self):
        methods = methods_for(MIRRORED_ARMS)
        self.assertIn("crossover", methods)
        self.assertIn("positive_mirrored", methods)
        self.assertIn("periodic_mirrored", methods)


class PairedCostTest(unittest.TestCase):
    @staticmethod
    def steady_window():
        return np.tile([1000.0, 100.0, 0.0, 0.0], (48, 16, 1))

    @staticmethod
    def attempt(vote, window):
        return (0.04, vote, window)

    def test_miss_scatter_and_instruction_cost_use_valid_quartets(self):
        plain = self.steady_window()
        candidate = self.steady_window()
        candidate[..., 1] += 2
        candidate[:, 1::2, 2] = 2
        candidate[0, 0, 0] = 0
        candidate[0, 1, 2] = 50000
        summary = matched_costs(
            [self.attempt(0.0, plain)] * 30, [self.attempt(0.0, candidate)] * 30
        )
        self.assertAlmostEqual(summary["miss_sd_median"], np.sqrt(764 / 763))
        self.assertEqual(summary["instructions_median"], 2)

    def test_insufficient_matched_rounds_report_inconclusive(self):
        window = self.steady_window()
        plain = [self.attempt(0.0, window) for _ in range(23)]
        mirrored = [self.attempt(0.0, window) for _ in range(23)]
        result = matched_costs(plain, mirrored)
        self.assertEqual(result["rounds"], 23)
        self.assertEqual(result["matched"], 23)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertIsNone(result["median_cycles_pct_median"])
        self.assertIsNone(result["mean_cycles_pct_low"])

    def test_minimum_of_ninety_percent_matching_rounds(self):
        window = self.steady_window()
        plain = [self.attempt(0.0, window) for _ in range(30)]
        mirrored = [self.attempt(0.0, window) for _ in range(30)]
        for idx in (0, 7, 14):
            mirrored[idx] = self.attempt(None, window)
        self.assertEqual(matched_costs(plain, mirrored)["status"], "WITHIN_TARGET")
        mirrored[21] = self.attempt(None, window)
        result = matched_costs(plain, mirrored)
        self.assertEqual(result["rounds"], 30)
        self.assertEqual(result["matched"], 26)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertIsNone(result["mean_cycles_pct_median"])

    def test_pairing_drops_unmatched_trailing_attempts_before_vote_mask(self):
        window = self.steady_window()
        plain = [self.attempt(0.0, window) for _ in range(28)]
        mirrored = [self.attempt(0.0, window) for _ in range(25)]
        for i in range(25):
            scaled = window.copy()
            scaled[..., 0] += 10 * i
            plain[i] = mirrored[i] = self.attempt(0.0, scaled)
        mirrored[5] = self.attempt(None, window)
        result = matched_costs(plain, mirrored)
        self.assertEqual(result["rounds"], 25)
        self.assertEqual(result["matched"], 24)
        self.assertEqual(result["status"], "WITHIN_TARGET")
        self.assertAlmostEqual(result["median_cycles_pct_median"], 0.0)
        self.assertAlmostEqual(result["mean_cycles_pct_median"], 0.0)

    def test_cycle_cost_at_the_margin_does_not_establish_equivalence(self):
        baseline = self.steady_window()
        baseline[..., 0] = 10000
        for delta in (-1, 1):
            candidate = baseline.copy()
            candidate[..., 0] += delta
            result = matched_costs(
                [self.attempt(0.0, baseline)] * 30, [self.attempt(0.0, candidate)] * 30
            )
            self.assertEqual(result["status"], "INCONCLUSIVE")

    def test_rare_slow_windows_shift_mean_while_median_is_unchanged(self):
        rounds = 26
        plain = [self.attempt(0.0, self.steady_window()) for _ in range(rounds)]
        mirrored = []
        for _ in range(rounds):
            window = self.steady_window()
            window[0, :, 0] = 10000.0
            mirrored.append(self.attempt(0.0, window))
        result = matched_costs(plain, mirrored)
        self.assertEqual(result["rounds"], rounds)
        self.assertEqual(result["matched"], rounds)
        self.assertAlmostEqual(result["median_cycles_pct_median"], 0.0)
        self.assertAlmostEqual(result["median_cycles_pct_low"], 0.0)
        self.assertAlmostEqual(result["median_cycles_pct_high"], 0.0)
        self.assertAlmostEqual(result["mean_cycles_pct_low"], 18.75)
        self.assertEqual(result["status"], "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
