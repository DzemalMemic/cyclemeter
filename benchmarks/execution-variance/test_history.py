"""Branch history prelude invariants and crossover regression controls."""

import base64
import subprocess
import unittest
from unittest import mock

import numpy as np

import run
from audit import FORMAT, unpack
from phase_audit import history_diagnostics
from residency import HISTORY_ARMS, PHASE_ARMS, methods_for
from test_phase import capture


def crossover_labels():
    """Two 24-sample blocks: twelve anchor labels followed by twelve inverted labels."""
    out = []
    for i in range(48):
        anchor = 0x55AA if i // 24 == 0 else 0xAA55
        out.append(anchor if i % 24 < 12 else anchor ^ 0xFFFF)
    return out


def with_preludes(fixture, count):
    """Rewrite the trailer prelude count on the shared synthetic branch fixture."""
    body = fixture.stdout[: 48 * FORMAT.itemsize]
    return subprocess.CompletedProcess(
        [], 0, body + f"96 ring {count} 0 0".encode(), b""
    )


class HistoryObserveTests(unittest.TestCase):
    def test_matching_histories(self):
        """history accepts 768 preludes and crossover accepts 0 for identical labels."""
        labels = crossover_labels()
        with mock.patch.object(
            subprocess, "run", return_value=with_preludes(capture(labels), 768)
        ):
            _, _, marker_h = run.observe("history", "branch", 11000, 1)
        with mock.patch.object(subprocess, "run", return_value=capture(labels)):
            _, _, marker_c = run.observe("crossover", "branch", 11000, 1)
        self.assertEqual(marker_h[3], 768)
        self.assertEqual(marker_c[3], 0)
        self.assertEqual(marker_h[1], marker_c[1])
        self.assertEqual(marker_h[2], "ring")

    def test_bad_prelude_count(self):
        """A plain-crossover trailer must be rejected when the schedule is history."""
        labels = crossover_labels()
        with mock.patch.object(subprocess, "run", return_value=capture(labels)):
            with self.assertRaises(ValueError) as ctx:
                run.observe("history", "branch", 11000, 1)
        self.assertIn("prelude", str(ctx.exception))

    def test_crossover_mask_at_capture(self):
        """A within-anchor flip must trip the history schedule's order guard at capture."""
        labels = crossover_labels()
        labels[5] ^= 0xFFFF  # anchor half of block 0
        with mock.patch.object(
            subprocess, "run", return_value=with_preludes(capture(labels), 768)
        ):
            with self.assertRaises(ValueError) as ctx:
                run.observe("history", "branch", 11000, 1)
        self.assertIn("crossover", str(ctx.exception))

    def test_crossover_mask_at_replay(self):
        """audit.unpack must reject a corrupted block-two anchor at replay time."""
        labels = crossover_labels()
        labels[24] ^= 0xFFFF  # swaps the second anchor against its trailing block
        groups = np.zeros(48, dtype=FORMAT)
        groups["labels"] = labels
        groups["events"][:, :, 0] = 100
        raw = base64.b64encode(groups.tobytes()).decode()
        with self.assertRaises(AssertionError):
            unpack(raw, "history", 1, "intel")


class HistoryControlTests(unittest.TestCase):
    def test_miss_dispersion_uses_matched_processes_and_valid_quartets(self):
        events = np.ones((2, 48, 16, 4))
        signs = np.tile([-1, 1, 1, -1], (2, 48, 4))
        events[..., 2] = np.where(signs < 0, 5, np.array([6, 8])[:, None, None])
        events[0, 0, 0, 0] = 0
        events[0, 0, 1, 2] = 10000
        summary = history_diagnostics(events, signs)
        self.assertEqual(summary["a_branch_misses"], 5)
        self.assertEqual(summary["b_branch_misses"], 7)
        self.assertAlmostEqual(summary["branch_miss_delta_sd"], np.sqrt(2))

    def test_periodic_cost_is_reported_only_for_the_affected_groups(self):
        events = np.ones((1, 48, 16, 4))
        signs = np.tile([-1, 1, 1, -1], (1, 48, 4))
        events[:, ::8, :, 0] += (signs[:, ::8] > 0) * 100
        events[:, ::8, :, 2] += (signs[:, ::8] > 0) * 4
        events[:, 1::8, :, 2] += (signs[:, 1::8] > 0) * 8
        events[0, 0, 0, 0] = 0
        events[0, 0, 1, 2] = 500
        summary = history_diagnostics(events, signs)
        self.assertEqual(summary["cycles_delta_offset_0"], 100)
        self.assertEqual(summary["branch_misses_delta_offset_0"], 4)
        self.assertIsNone(summary["branch_miss_delta_sd"])

    def test_positive_and_periodic_arms(self):
        """methods_for duplicates both history arms into positive and periodic variants."""
        modes = tuple(methods_for(HISTORY_ARMS))
        self.assertEqual(
            modes,
            (
                "crossover",
                "history",
                "positive_crossover",
                "positive_history",
                "periodic_crossover",
                "periodic_history",
            ),
        )

    def test_unchanged_phase_defaults(self):
        """Phase arms keep their original six-mode fan-out; the periodic branch is preserved."""
        self.assertEqual(len(methods_for(PHASE_ARMS)), 6)


if __name__ == "__main__":
    unittest.main()
