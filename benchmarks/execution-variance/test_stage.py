"""Physical suffix study. No PMU access required."""

import base64
from subprocess import CompletedProcess
import struct
import unittest
from unittest.mock import patch

import numpy as np

import run
from stage_audit import decision, recovery, suffix_votes, summarize_votes


class SuffixVotesTests(unittest.TestCase):
    def setUp(self):
        self.signs = np.tile([-1, 1] * 4 + [1, -1] * 4, (1, 48, 1))
        self.full = np.zeros((1, 48, 16, 4))
        self.tails = np.zeros_like(self.full)
        self.full[..., 0] = 100000
        self.tails[..., 0] = 800

    def test_signed_contribution_uses_whole_baseline(self):
        for delta in (-10, 0, 10):
            self.tails[..., 0] = np.where(self.signs > 0, 800 + delta, 800)
            self.tails[..., 2] = np.where(self.signs > 0, 50, 2)
            votes = suffix_votes(self.full, self.tails, self.signs)
            self.assertAlmostEqual(votes[0], delta / 1000)

    def test_periodic_work_at_any_offset_has_the_same_weight(self):
        for offset in range(8):
            added = (np.arange(48)[None, :, None] % 8 == offset) & (self.signs > 0)
            self.tails[..., 0] = 800 + 80 * added
            votes = suffix_votes(self.full, self.tails, self.signs)
            self.assertAlmostEqual(votes[0], 0.01)

    def test_wrong_group_count_cannot_be_reshaped_into_offsets(self):
        with self.assertRaisesRegex(ValueError, "48 groups"):
            suffix_votes(self.full[:, :-1], self.tails[:, :-1], self.signs[:, :-1])

    def test_mismatched_invalid_slots_raise_value_error(self):
        self.full[0, 0, 0, 0] = 0
        with self.assertRaises(ValueError):
            suffix_votes(self.full, self.tails, self.signs)

    def test_44_groups_required_and_rejected_quartets_do_not_vote(self):
        self.tails[..., 0] += (self.signs > 0) * 10
        for data in (self.full, self.tails):
            data[:, :4] = 0
            data[:, 4:, 0] = 0
        self.tails[:, 4:, 1:4, 0] = 50000
        self.assertAlmostEqual(suffix_votes(self.full, self.tails, self.signs)[0], 0.01)
        self.full[:, 4, 4] = self.tails[:, 4, 4] = 0
        self.assertTrue(np.isnan(suffix_votes(self.full, self.tails, self.signs)[0]))


class DecisionTests(unittest.TestCase):
    def test_rejected_attempts_count_against_the_coverage_gate(self):
        records = [(0.5,)] * 40
        for count, status in [(36, "DETECTED"), (35, "INCONCLUSIVE")]:
            votes = [0.01] * count
            accepted = np.arange(40) < count
            summary = summarize_votes(records, accepted, votes, 10001)
            self.assertEqual(summary["status"], status)
            self.assertEqual(summary["elapsed_s"], 20.0)
            self.assertEqual(summary["pairs"], count)

    def test_uncentered_control_blocks_detection(self):
        control = {"low_pct": 0.2, "high_pct": 0.9}
        trial = {"low_pct": 0.3, "high_pct": 0.8}
        self.assertEqual(decision(control, trial), "INCONCLUSIVE")

    def test_strict_direction_with_a_centered_control(self):
        control = {"low_pct": -0.1, "high_pct": 0.1}
        for reverse in (True, False):
            for lo, hi in [(None, None), (-0.2, 0.8), (-0.1, 0), (0, 0.1)]:
                trial = {"low_pct": lo, "high_pct": hi}
                self.assertEqual(decision(control, trial, reverse), "INCONCLUSIVE")
            trial = {"low_pct": -0.8, "high_pct": -0.2}
            self.assertEqual(
                decision(control, trial, reverse),
                "DETECTED" if reverse else "INCONCLUSIVE",
            )
            trial = {"low_pct": 0.2, "high_pct": 0.8}
            self.assertEqual(
                decision(control, trial, reverse),
                "INCONCLUSIVE" if reverse else "DETECTED",
            )


class StageCaptureTests(unittest.TestCase):
    def test_reverse_keeps_signed_vote_and_both_frames(self):
        full = b"".join(
            struct.pack("<H258x", label) * 12 for label in (0x55AA, 0xAA55) * 2
        )
        raw = full + bytes(48 * 256)
        child = CompletedProcess([], 0, raw + b"96 ring 0 0 -0.01", b"")
        with patch.object(run.subprocess, "run", return_value=child) as call:
            vote, encoded, _ = run.observe("reverse_stage", "branch", 10001, 42)
        self.assertEqual(
            call.call_args.args[0],
            ["./native", "stage", "branch", "10001", "42", "reverse"],
        )
        self.assertEqual(base64.b64decode(encoded), raw)
        self.assertEqual(vote, -0.01)


class RetryStageObservationTests(unittest.TestCase):
    def capture(self, initial, final, calls, total):
        full = b"".join(
            struct.pack("<HBB256x", 0x55AA if i % 24 < 12 else 0xAA55, 0, mask)
            for i, mask in enumerate(final)
        )
        raw = full + bytes(48 * 256)
        trailer = f"{calls} ring 0 {total} unavailable".encode()
        child = CompletedProcess(
            [], 0, raw + bytes(initial or []) + trailer, b"AnonHugePages 2048"
        )
        with patch.object(run.subprocess, "run", return_value=child) as call:
            value, encoded, diagnostics = run.observe(
                "periodic_stage",
                "memory",
                10001,
                42,
                retry_switches=initial is not None,
            )
        self.assertIsNone(value)
        self.assertEqual(base64.b64decode(encoded), raw)
        return call.call_args.args[0], diagnostics

    def test_retry_one_group_adds_eight_snapshot_calls_and_keeps_periodic_work(self):
        first = [3, 1] + [0] * 46
        final = [0, 1] + [0] * 46
        command, marker = self.capture(first, final, 392, 3)
        self.assertEqual(
            command, ["./native", "retry-stage", "memory", "10000", "42", "periodic"]
        )
        self.assertEqual(marker, ["AnonHugePages 2048", 392, "ring", 0, 3, first])
        for calls in (384, 400):
            with self.assertRaisesRegex(ValueError, "unexpected check count"):
                self.capture(first, final, calls, 3)

    def test_without_retry_switches_framing_is_unchanged(self):
        command, marker = self.capture(None, [0] * 48, 384, 0)
        self.assertEqual(command[1], "stage")
        self.assertEqual(marker, ["AnonHugePages 2048", 384, "ring", 0, 0])

    def test_rejects_branch_and_non_crossover_work(self):
        for mode, work in (("stage", "branch"), ("phase", "memory")):
            with self.assertRaisesRegex(ValueError, "switch retry requires"):
                run.observe(mode, work, 10000, 1, retry_switches=True)

    def test_both_attempts_need_ring_evidence_and_usable_groups_cannot_change(self):
        for before, after, total, reason in [
            (16, 0, 16, "invalid switch mask"),
            (0, 16, 16, "invalid switch mask"),
            (1, 2, 2, "unexpected retry"),
            (15, 15, 7, "insufficient ring evidence"),
        ]:
            with self.subTest(before=before, after=after):
                with self.assertRaisesRegex(ValueError, reason):
                    self.capture([before] + [0] * 47, [after] + [0] * 47, 392, total)

    def test_recovery_needs_44_usable_groups_even_after_second_attempt(self):
        first = [[3] * 5 + [0] * 43, [3] * 5 + [0] * 43, [3] + [0] * 47]
        valid = np.ones((3, 48, 16), dtype=bool)
        valid[0, :4] = False
        valid[1, :5] = False
        self.assertEqual(
            recovery(valid, first),
            dict(
                first_valid=1,
                retried_groups=11,
                recovered_groups=2,
                recovered_processes=1,
            ),
        )
