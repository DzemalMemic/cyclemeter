"""Verify the repeated-measurement binary protocol for the ring-backed variant."""

import struct
import unittest
from subprocess import CompletedProcess
from unittest.mock import patch

import run


class Capture(unittest.TestCase):
    """Framed stdout fixtures feed run.observe without launching native.

    Both control and fixed schedules now emit via the per-thread switch ring,
    so the only backend accepted anywhere is ``ring``.  The five-field trailer
    carries calls, backend, preludes, switch total, estimate -- in that order.
    """

    def capture(
        self,
        mode,
        calls,
        work="branch",
        value=b"0.03125",
        label=0x55AA,
        backend=b"ring",
        preludes=None,
        total=b"0",
    ):
        schedule = mode.removeprefix("positive_")
        if preludes is None:
            preludes = {"control": b"0", "fixed": b"768", "probe": b"24"}[schedule]
        payload = (
            struct.pack("<H258x", label) * 48
            + str(calls).encode()
            + b" "
            + backend
            + b" "
            + preludes
            + b" "
            + total
            + b" "
            + value
        )
        marker = b"AnonHugePages 2048" if work == "memory" else b""
        case = 10000 if mode == "probe" else 10001
        with patch.object(
            run.subprocess,
            "run",
            return_value=CompletedProcess([], 0, payload, marker),
        ) as call:
            sample = run.observe(mode, work, case, 42)
        return sample, call.call_args.args[0]

    def test_positive_fixed_uses_fixed_schedule_at_equal_steps(self):
        sample, cmd = self.capture("positive_fixed", 96)
        self.assertEqual(
            cmd, ["./native", "fixed", "branch", "10000", "42", "positive"]
        )
        self.assertEqual(sample[0], 0.03125)

    def test_positive_control_uses_control_schedule_at_equal_steps(self):
        sample, cmd = self.capture("positive_control", 96)
        self.assertEqual(
            cmd, ["./native", "control", "branch", "10000", "42", "positive"]
        )
        self.assertEqual(sample[0], 0.03125)

    def test_unavailable_estimate_is_preserved_as_inconclusive(self):
        sample, _ = self.capture("fixed", 96, value=b"unavailable")
        self.assertIsNone(sample[0])
        sample, _ = self.capture("control", 96, value=b"unavailable")
        self.assertIsNone(sample[0])

    def test_rusage_backend_is_rejected_for_every_schedule(self):
        for mode in (
            "control",
            "fixed",
            "probe",
            "positive_control",
            "positive_fixed",
        ):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "unexpected backend"):
                    self.capture(mode, 96, backend=b"rusage")

    def test_prelude_counts_match_schedule(self):
        for mode, good in [
            ("control", b"0"),
            ("fixed", b"768"),
            ("probe", b"24"),
            ("positive_control", b"0"),
            ("positive_fixed", b"768"),
        ]:
            with self.subTest(mode=mode, preludes=good):
                result, _ = self.capture(mode, 96, preludes=good)
                self.assertEqual(result[2][-2], int(good))

    def test_wrong_prelude_counts_are_rejected(self):
        rejections = {
            "control": [b"24", b"768", b"1"],
            "fixed": [b"0", b"24", b"767", b"769"],
            "probe": [b"0", b"23", b"25", b"768"],
            "positive_control": [b"24", b"768"],
            "positive_fixed": [b"0", b"24", b"767"],
        }
        for mode, bad_values in rejections.items():
            for bad in bad_values:
                with self.subTest(mode=mode, preludes=bad):
                    with self.assertRaisesRegex(ValueError, "unexpected prelude count"):
                        self.capture(mode, 96, preludes=bad)

    def test_switch_total_recorded_at_high_limit(self):
        result, _ = self.capture("fixed", 96, total=b"4095")
        self.assertEqual(result[2][-1], 4095)

    def test_invalid_switch_totals_are_rejected(self):
        for bad in (b"4096", b"9999", b"-1", b"1a"):
            with self.subTest(total=bad):
                with self.assertRaisesRegex(ValueError, "invalid switch total"):
                    self.capture("fixed", 96, total=bad)

    def test_missing_switch_total(self):
        with self.assertRaises(ValueError):
            self.capture("fixed", 96, total=b"")

    def test_exact_check_counts_per_host(self):
        for work, expected in [("branch", 96), ("memory", 384)]:
            for mode in (
                "control",
                "fixed",
                "probe",
                "positive_control",
                "positive_fixed",
            ):
                with self.subTest(work=work, mode=mode):
                    sample, _ = self.capture(mode, expected, work=work)
                    self.assertEqual(sample[2][1], expected)
                    for wrong in (expected - 1, expected + 1, 0):
                        with self.assertRaisesRegex(
                            ValueError, "unexpected check count"
                        ):
                            self.capture(mode, wrong, work=work)

    def test_corrupt_label_sequence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "bad label sequence"):
            self.capture("fixed", 96, label=0xAAAA)

    def test_non_finite_estimate_is_rejected(self):
        for value in (b"nan", b"inf", b"-inf"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.capture("control", 96, value=value)


if __name__ == "__main__":
    unittest.main()
