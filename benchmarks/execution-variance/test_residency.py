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
        for mode in ("late", "buffered", "direct", "crossover"):
            for work, calls, marker in (
                ("branch", 96, b""),
                ("memory", 384, b"AnonHugePages 2048"),
            ):
                with self.subTest(mode=mode, work=work):
                    groups = crossover_frame() if mode == "crossover" else frame()
                    payload = groups.tobytes() + f"{calls} ring 0 0 1.5".encode()
                    proc = CompletedProcess([], 0, payload, marker)
                    with patch("run.subprocess.run", return_value=proc) as invoke:
                        value, _, meta = observe("positive_" + mode, work, 10001, 7)
                        self.assertEqual(
                            invoke.call_args.args[0],
                            ["./native", mode, work, "10000", "7", "positive"],
                        )
                        self.assertEqual(meta[1], calls)
                        self.assertEqual(meta[3], 0)
                        self.assertEqual(value, 1.5)
                        observe(mode, work, 10001, 7)
                        self.assertEqual(
                            invoke.call_args.args[0][-3:], ["10001", "7", "regular"]
                        )

    def test_unplanned_prelude_rejected(self):
        """Late, buffered and direct runs must never report preparation calls."""
        for mode in ("late", "buffered", "direct"):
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

    def test_studies_preserve_existing_arm_selection(self):
        """Each experiment must keep its own set of positive controls."""
        from residency import ARMS, DIRECT_ARMS, METHODS, PAIRED_ARMS, methods_for

        self.assertEqual(DIRECT_ARMS, ("buffered", "direct"))
        self.assertEqual(
            methods_for(DIRECT_ARMS),
            ("buffered", "direct", "positive_buffered", "positive_direct"),
        )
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


class DirectReplayTest(unittest.TestCase):
    """Cover signed shifts, tail selection and coverage in the offline diagnostic."""

    def setUp(self):
        """Create equal baseline windows with balanced A and B labels."""
        self.events = np.full((1, 48, 16, 4), 100000.0)
        self.signs = np.tile([-1, 1, 1, -1], (1, 48, 4))

    def test_uniform_shift_moves_both_estimators(self):
        """Preserve the magnitude and direction of a uniform shift."""
        from estimate import evaluate
        from rank_replay import blend

        for work, profile in (("branch", "intel"), ("memory", "amd")):
            for shift in (-0.01, 0.01):
                with self.subTest(work=work, shift=shift):
                    data = self.events.copy()
                    data[..., 0][self.signs > 0] *= 1 + shift / 100
                    vote = evaluate(data, self.signs, profile)
                    self.assertAlmostEqual(vote[0], shift)
                    self.assertAlmostEqual(
                        blend(data, self.signs, vote, work)[0], shift
                    )

    def test_tail_excludes_partial_quartets_and_only_changes_b_cycles(self):
        """Delay the slowest eligible B windows and preserve the original capture."""
        from rank_replay import perturb

        self.events[0, 0, 0] = 0
        self.events[0, 0, 1, 0] = 999999
        self.events[0, 1, 1, 0] = 200000
        before = self.events.copy()
        changed = perturb(self.events, self.signs, "tail")
        np.testing.assert_array_equal(self.events, before)
        affected = changed[..., 0] != self.events[..., 0]
        self.assertEqual(affected.sum(), 48)
        self.assertTrue(affected[0, 1, 1])
        self.assertFalse(affected[0, 0, 1])
        self.assertTrue(np.all(self.signs[affected] > 0))
        np.testing.assert_array_equal(changed[..., 1:], self.events[..., 1:])
        np.testing.assert_allclose(
            changed[..., 0][affected], self.events[..., 0][affected] * 1.0008
        )

    def test_unavailable_attempts_stay_in_coverage(self):
        """Six invalid attempts out of thirty must keep both shifts inconclusive."""
        from rank_replay import replay

        valid = (0.6, 0.0, self.events[0], self.signs[0])
        rejected = (0.6, None, self.events[0] * 0, self.signs[0])
        result = replay([valid] * 24 + [rejected] * 6, 10000, "memory", {})
        self.assertEqual(result["attempts"], 30)
        self.assertEqual(result["pairs"], 24)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertFalse(result["replay"])
        self.assertFalse(result["negative"])

    def test_missing_vote_for_complete_groups_rejects_diagnostic(self):
        """Reject a missing score when enough raw windows are present."""
        from rank_replay import replay

        with self.assertRaisesRegex(ValueError, "eligibility"):
            replay([(18, None, self.events[0], self.signs[0])], 10000, "branch", {})


def crossover_frame(block0=0, block1=0):
    """Build a 48-group payload that follows the crossover label flips."""
    groups = frame()
    for block, orientation in enumerate((block0, block1)):
        anchor = 0xAA55 if orientation else 0x55AA
        start = 24 * block
        groups["labels"][start : start + 12] = anchor
        groups["labels"][start + 12 : start + 24] = anchor ^ 0xFFFF
    return groups


def observe_frame(groups):
    """Pass a synthetic branch payload through the live collector."""
    proc = CompletedProcess([], 0, groups.tobytes() + b"96 ring 0 0 2.5", b"")
    with patch("run.subprocess.run", return_value=proc):
        return observe("crossover", "branch", 10000, 7)[0]


class CrossoverTest(unittest.TestCase):
    """Validate crossover payload invariants and exclusive CLI routing."""

    def test_both_anchor_orientations_decode(self):
        """Accept every pair of starting orientations for the two 24-group blocks."""
        for block0 in (0, 1):
            for block1 in (0, 1):
                with self.subTest(block0=block0, block1=block1):
                    groups = crossover_frame(block0, block1)
                    raw = base64.b64encode(groups.tobytes())
                    _, signed, assignment, lost = unpack(raw, "crossover", 7, "amd")
                    self.assertEqual(lost, 0)
                    self.assertFalse(assignment.any())
                    a = 1 if block0 else -1
                    b = 1 if block1 else -1
                    np.testing.assert_array_equal(
                        signed[:, 0], np.repeat([a, -a, b, -b], 12)
                    )
                    np.testing.assert_array_equal(signed.sum(axis=0), np.zeros(16))
                    self.assertEqual(observe_frame(groups), 2.5)

    def test_wrong_flip_rejected_at_each_boundary(self):
        """Invert one group at each half, block or anchor boundary and reject it."""
        for bad in (0, 11, 12, 23, 24, 35, 36, 47):
            with self.subTest(group=bad):
                groups = crossover_frame()
                groups["labels"][bad] ^= 0xFFFF
                raw = base64.b64encode(groups.tobytes())
                with self.assertRaises(AssertionError):
                    unpack(raw, "crossover", 7, "amd")
                with self.assertRaisesRegex(ValueError, "crossover"):
                    observe_frame(groups)

    def test_cli_study_flags_route_in_isolation(self):
        """Each study flag must bind its own arm tuple and refuse combinations."""
        import argparse

        from residency import (
            ARMS,
            CROSSOVER_ARMS,
            DIRECT_ARMS,
            PAIRED_ARMS,
            study_arms,
        )

        self.assertEqual(CROSSOVER_ARMS, ("buffered", "crossover"))
        parser = argparse.ArgumentParser(exit_on_error=False)
        study_arms(parser)
        self.assertEqual(parser.parse_args([]).arms, ARMS)
        self.assertEqual(parser.parse_args(["--crossover"]).arms, CROSSOVER_ARMS)
        self.assertEqual(parser.parse_args(["--direct"]).arms, DIRECT_ARMS)
        self.assertEqual(parser.parse_args(["--paired"]).arms, PAIRED_ARMS)
        with self.assertRaises(argparse.ArgumentError):
            parser.parse_args(["--crossover", "--direct"])
        with self.assertRaises(argparse.ArgumentError):
            parser.parse_args(["--crossover", "--paired"])

    def test_untrimmed_totals_use_only_complete_pairs_and_keep_tail_delays(self):
        """The secondary readout retains raw cost without changing the robust vote."""
        from residency_audit import cycle_diagnostics

        groups = crossover_frame(0, 1)
        groups["events"][:] = [100000, 10000, 50, 2]
        raw = base64.b64encode(groups.tobytes())
        events, signs, _, _ = unpack(raw, "crossover", 7, "amd")
        rows = [(1, 0.0, events, signs)]
        diagnostics = cycle_diagnostics(rows, "amd", stress_tail=True)
        self.assertAlmostEqual(diagnostics["tail_total_pct"], 0.01)
        self.assertEqual(diagnostics["total_change_pct"], 0)
        self.assertTrue(np.all(events[..., 0] == 100000))

        events[..., 0][signs > 0] *= 1.0008
        events[0, 0] = 0
        events[0, 1, 0] = 9999999
        self.assertAlmostEqual(cycle_diagnostics(rows, "amd")["total_change_pct"], 0.08)
        self.assertEqual(cycle_diagnostics([(1, None, events, signs)], "amd"), {})

    def test_shared_seed_requires_identical_anchor_groups(self):
        """A consistent but inverted second block must not pass cross-arm validation."""
        import json
        import random

        from audit import read_session
        from experiment import SEED
        from residency import CROSSOVER_ARMS, methods_for

        rng = random.Random(SEED + 54800 + 1)
        cases = [
            (m, c)
            for m in methods_for(CROSSOVER_ARMS)
            for c in (10000, 10001)
            if c == 10001 or not m.startswith("positive_")
        ]
        lines = []
        for _ in range(2):
            order = cases.copy()
            rng.shuffle(order)
            seeds = {c: rng.randrange(1, 2**32) for c in (10000, 10001)}
            for mode, case in order:
                groups = crossover_frame() if mode.endswith("crossover") else frame()
                raw = base64.b64encode(groups.tobytes()).decode()
                lines.append(
                    [mode, case, seeds[case], 9, None, ["", 96, "ring", 0, 0], raw]
                )

        def decode():
            """Read two complete passes with common seeds and nine seconds per attempt."""
            payload = "\n".join(map(json.dumps, lines)).encode()
            return read_session(payload, "intel", 1, methods_for(CROSSOVER_ARMS))

        self.assertEqual(len(decode()), len(cases))
        inverted = base64.b64encode(crossover_frame(0, 1).tobytes()).decode()
        for record in lines:
            if record[0].endswith("crossover"):
                record[-1] = inverted
        with self.assertRaises(AssertionError):
            decode()
