"""Measurement order, scheduling rejection and the independent process gate."""

import base64
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

import numpy as np

from audit import FORMAT, unpack
from experiment import summarize
from run import observe


def frame():
    """Build the 48-group payload with the mirrored AB order."""
    groups = np.zeros(48, dtype=FORMAT)
    groups["labels"] = 0x55AA
    return groups


class ResidencyTest(unittest.TestCase):
    """Check preparation counts, workload selection and statistical eligibility."""

    def test_positive_control_changes_state_at_equal_work(self):
        """Keep both lengths equal when the physical perturbation is enabled."""
        for mode in ("late", "buffered"):
            for work, calls, marker in (
                ("branch", 96, b""),
                ("memory", 384, b"AnonHugePages 2048"),
            ):
                with self.subTest(mode=mode, work=work):
                    payload = frame().tobytes() + f"{calls} ring 0 0 1.5".encode()
                    proc = CompletedProcess([], 0, payload, marker)
                    with patch("run.subprocess.run", return_value=proc) as invoke:
                        value, _, meta = observe("positive_" + mode, work, 10001, 7)
                        self.assertEqual(
                            invoke.call_args.args[0],
                            ["./native", mode, work, "10000", "7", "positive"],
                        )
                        self.assertEqual(meta[3], 0)
                        self.assertEqual(value, 1.5)
                        observe(mode, work, 10001, 7)
                        self.assertEqual(
                            invoke.call_args.args[0][-3:], ["10001", "7", "regular"]
                        )

    def test_unplanned_prelude_rejected(self):
        """Late and buffered runs must never report preparation calls."""
        for mode in ("late", "buffered"):
            proc = CompletedProcess([], 0, frame().tobytes() + b"96 ring 24 0 1.5", b"")
            with (
                patch("run.subprocess.run", return_value=proc),
                self.assertRaisesRegex(ValueError, "prelude"),
            ):
                observe(mode, "branch", 10001, 7)

    def test_buffered_switch_must_clear_only_the_affected_span(self):
        """Verify each switch mask against the affected windows and the next group."""
        for profile, rejected, lost in (("intel", 15, 16), ("amd", 2, 4)):
            groups = frame()
            groups["rejected"][0] = rejected
            groups["events"][0, 4] = [100, 90, 1, 1]
            with self.assertRaises(AssertionError):
                unpack(base64.b64encode(groups.tobytes()), "buffered", 7, profile)
            groups["events"][0, 4] = 0
            groups["events"][1, 0] = [77, 70, 1, 1]
            data, _, _, observed = unpack(
                base64.b64encode(groups.tobytes()), "buffered", 7, profile
            )
            self.assertEqual(observed, lost)
            self.assertEqual(data[1, 0, 0], 77)

    def test_positive_result_requires_budget_and_coverage(self):
        """A clear shift cannot override missing time or insufficient process coverage."""
        positive = [(0.5, 0.01)] * 36
        self.assertEqual(summarize(positive, 10001)["status"], "DETECTED")
        self.assertEqual(summarize(positive[:-1], 10001)["status"], "INCONCLUSIVE")
        low_coverage = positive[:32] + [(0.5, None)] * 4
        self.assertEqual(summarize(low_coverage, 10001)["status"], "INCONCLUSIVE")

    def test_paired_requires_one_prelude_per_pair(self):
        """Each paired process must report 384 preludes and the correct physical treatment."""
        for mode in ("paired", "positive_paired"):
            for work, calls, marker in (
                ("branch", 96, b""),
                ("memory", 384, b"AnonHugePages 2048"),
            ):
                with self.subTest(mode=mode, work=work):
                    payload = frame().tobytes() + f"{calls} ring 384 0 1.5".encode()
                    proc = CompletedProcess([], 0, payload, marker)
                    with patch("run.subprocess.run", return_value=proc) as invoke:
                        value, _, meta = observe(mode, work, 10001, 7)
                        positive = mode.startswith("positive_")
                        self.assertEqual(
                            invoke.call_args.args[0],
                            [
                                "./native",
                                "paired",
                                work,
                                "10000" if positive else "10001",
                                "7",
                                "positive" if positive else "regular",
                            ],
                        )
                        self.assertEqual(meta[1], calls)
                        self.assertEqual(meta[3], 384)
                        self.assertEqual(value, 1.5)

    def test_paired_prelude_count_mismatch_rejected(self):
        """Any paired attempt whose prelude count is not exactly 384 must raise ValueError."""
        for bad in (0, 383, 385, 768):
            with self.subTest(bad=bad):
                payload = frame().tobytes() + f"96 ring {bad} 0 1.5".encode()
                proc = CompletedProcess([], 0, payload, b"")
                with (
                    patch("run.subprocess.run", return_value=proc),
                    self.assertRaisesRegex(ValueError, "prelude"),
                ):
                    observe("paired", "branch", 10001, 7)

    def test_paired_preserves_existing_arm_selection(self):
        """The extra experiment must not change the default residency run."""
        from residency import ARMS, METHODS, PAIRED_ARMS, methods_for

        self.assertEqual(ARMS, ("control", "late", "buffered"))
        self.assertEqual(
            METHODS, (*ARMS, "positive_control", "positive_late", "positive_buffered")
        )
        self.assertEqual(
            methods_for(PAIRED_ARMS),
            (
                "control",
                "buffered",
                "paired",
                "positive_control",
                "positive_buffered",
                "positive_paired",
            ),
        )

    def test_intermittent_cost_is_not_subtracted_with_misses(self):
        """Verify that a miss increase preserves the cycles-only response at all eight phases."""
        from audit import inspect
        from residency_audit import branch_diagnostics

        payload = frame()
        payload["events"][:] = [100000, 10000, 500, 1]
        data, signs, assignment, lost = unpack(
            base64.b64encode(payload.tobytes()), "paired", 7, "intel"
        )
        rows = [(0.75, 0.0, data, signs, assignment, lost, 0)] * 24
        stored = summarize([(0.75, 0.0)] * 24, 10000)
        _, stress, _ = inspect("intel", 1, "paired", 10000, rows, stored)
        report = branch_diagnostics(rows, "intel", stress)
        self.assertIsNone(report["aa_miss_r"])
        for phase in range(8):
            self.assertGreater(report[f"phase_{phase}_pct"], 0)
        stress[1]["response_pct"] = 0
        with self.assertRaises(AssertionError):
            branch_diagnostics(rows, "intel", stress)

    def test_miss_correlation_uses_signed_complete_pairs(self):
        """A missing quartet cannot leak its remaining windows into the diagnostic."""
        from residency_audit import branch_diagnostics

        data = np.ones((48, 16, 4)) * 1000
        signs = np.tile([-1, 1, 1, -1], (48, 4))
        data[:, 1::2, 0] += 2
        data[:, 1::2, 2] += 1
        data[0, 0] = 0
        data[0, 3, 2] = 999999
        rows = [(1, 0.0, data, signs, None, 0, 0)]
        result = branch_diagnostics(rows, "intel", [])
        self.assertAlmostEqual(result["aa_miss_r"], 1)
        self.assertEqual(result["aa_abs_miss_delta"], 1)
        self.assertEqual(result["aa_pair_count"], 382)
        self.assertEqual(result["aa_close_pair_count"], 382)
        data[:, 1::2, 2] += 5
        result = branch_diagnostics(rows, "intel", [])
        self.assertEqual(result["aa_close_pair_count"], 0)
        self.assertIsNone(result["aa_close_abs_cycle_delta"])
        self.assertEqual(result["aa_abs_cycle_delta"], 2)

    def test_insufficient_votes_survive_offline_replay(self):
        """A complete file with zero or one valid vote still reports INCONCLUSIVE."""
        from audit import inspect
        from residency_audit import branch_diagnostics

        samples = frame()
        samples["events"][:] = [100000, 10000, 4, 1]
        data, signs, assignment, lost = unpack(
            base64.b64encode(samples.tobytes()), "paired", 7, "intel"
        )
        valid = (1, 0.0, data, signs, assignment, lost, 0)
        rejected = (1, None, data * 0, signs, assignment, 0, 0)
        for count in (0, 1):
            rows = [valid] * count + [rejected] * (18 - count)
            stored = summarize([(r[0], r[1]) for r in rows], 10000)
            result, stress, _ = inspect("intel", 1, "paired", 10000, rows, stored)
            self.assertEqual(result["status"], "INCONCLUSIVE")
            self.assertEqual(result["pairs"], count)
            self.assertFalse(result["replay"])
            self.assertIsNone(result["low_pct"])
            self.assertIsNone(branch_diagnostics(rows, "intel", stress)["aa_miss_r"])
            self.assertIsNone(result.get("lag_1"))
            self.assertIsNone(result.get("sd_pp"))
            if count:
                self.assertEqual(result["cycles_median"], 100000)
                self.assertEqual(result["valid_windows"], 48 * 16)
                self.assertEqual(result["max_error"], 0.0)
                # A single vote has no interval, but its value is still independently verifiable.
                rows[0] = (1, 0.1, data, signs, assignment, lost, 0)
                with self.assertRaises(AssertionError):
                    inspect("intel", 1, "paired", 10000, rows, stored)
            else:
                self.assertIsNone(result.get("cycles_median"))
                self.assertIsNone(result.get("max_error"))
