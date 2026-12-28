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

    # Builds a 48-record framed payload with the five-field trailer (calls, backend, preludes,
    # switch total, estimate), patches subprocess.run, and returns both the parsed sample and the
    # argv that would have launched native.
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

    # Positive_fixed mode with 96 check counts must launch native as `fixed branch 10000 42
    # positive` and parse the estimate back as 0.03125, confirming the positive-fixed schedule
    # dispatch.
    def test_positive_fixed_uses_fixed_schedule_at_equal_steps(self):
        sample, cmd = self.capture("positive_fixed", 96)
        self.assertEqual(
            cmd, ["./native", "fixed", "branch", "10000", "42", "positive"]
        )
        self.assertEqual(sample[0], 0.03125)

    # Positive_control mode with 96 check counts must launch native as `control branch 10000 42
    # positive` and parse the estimate as 0.03125, confirming the positive-control schedule
    # dispatch.
    def test_positive_control_uses_control_schedule_at_equal_steps(self):
        sample, cmd = self.capture("positive_control", 96)
        self.assertEqual(
            cmd, ["./native", "control", "branch", "10000", "42", "positive"]
        )
        self.assertEqual(sample[0], 0.03125)

    # Return the unavailable marker under both fixed and control schedules and check that the
    # attempt has no numeric estimate.
    def test_unavailable_estimate_is_preserved_as_inconclusive(self):
        sample, _ = self.capture("fixed", 96, value=b"unavailable")
        self.assertIsNone(sample[0])
        sample, _ = self.capture("control", 96, value=b"unavailable")
        self.assertIsNone(sample[0])

    # Substitute the rusage backend marker in each schedule and expect rejection to catch a change
    # in the ring protocol.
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

    # For each schedule the documented prelude count (0, 768 or 24) feeds through capture and the
    # parsed second-to-last trailer field must equal that integer, locking the per-schedule prelude
    # contract.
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

    # For each schedule a list of invalid prelude counts is fed and each must raise ValueError
    # `unexpected prelude count`, so neighbouring or cross-schedule values cannot slip through.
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

    # Feeds the maximum allowed switch total 4095 and expects the last trailer field of the parsed
    # sample to equal 4095, confirming the upper boundary is accepted intact.
    def test_switch_total_recorded_at_high_limit(self):
        result, _ = self.capture("fixed", 96, total=b"4095")
        self.assertEqual(result[2][-1], 4095)

    # Rejects totals 4096, 9999, -1, and `1a` with ValueError `invalid switch total`, pinning the
    # valid range and numeric parsing of the switch counter.
    def test_invalid_switch_totals_are_rejected(self):
        for bad in (b"4096", b"9999", b"-1", b"1a"):
            with self.subTest(total=bad):
                with self.assertRaisesRegex(ValueError, "invalid switch total"):
                    self.capture("fixed", 96, total=bad)

    # An empty total field must raise ValueError, so a missing switch total is never silently
    # treated as zero.
    def test_missing_switch_total(self):
        with self.assertRaises(ValueError):
            self.capture("fixed", 96, total=b"")

    # Branch work expects 96 check counts and memory work 384, and off-by-one values plus zero must
    # raise `unexpected check count`, enforcing the exact host-specific count across every schedule.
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

    # Replaces the label 0x55AA with 0xAAAA so the 48-record preamble breaks and expects ValueError
    # `bad label sequence`, guarding against misframed payloads.
    def test_corrupt_label_sequence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "bad label sequence"):
            self.capture("fixed", 96, label=0xAAAA)

    # Feeds `nan`, `inf`, and `-inf` as the estimate text and expects ValueError, so non-finite
    # estimates never leak into the dataset.
    def test_non_finite_estimate_is_rejected(self):
        for value in (b"nan", b"inf", b"-inf"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.capture("control", 96, value=value)


if __name__ == "__main__":
    unittest.main()
