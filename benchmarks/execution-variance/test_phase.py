"""Phase schedule invariants and intermittent regression controls."""

import base64
import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest import mock

import numpy as np

import phase_audit
import phase_study
import run
from audit import FORMAT, unpack
from residency import PHASE_ARMS, methods_for


def phase_labels():
    """Invert sweeps 1, 2 and 4 relative to eight alternating anchor orientations."""
    anchors = [0x55AA, 0xAA55] * 4
    return [
        label ^ flip for flip in (0, 65535, 65535, 0, 65535, 0) for label in anchors
    ]


def capture(labels):
    """Return synthetic branch records without switch losses."""
    groups = np.zeros(48, dtype=FORMAT)
    groups["labels"] = labels
    groups["events"][:, :, 0] = 100
    return subprocess.CompletedProcess([], 0, groups.tobytes() + b"96 ring 0 0 0", b"")


class PhaseScheduleTest(unittest.TestCase):
    def test_balanced_position_and_control_routing(self):
        for mode in PHASE_ARMS:
            labels = (
                phase_labels()
                if mode == "phase"
                else [0x55AA] * 12 + [0xAA55] * 24 + [0x55AA] * 12
            )
            for prefix, treatment, rounds in (
                ("", "regular", "10001"),
                ("positive_", "positive", "10000"),
                ("periodic_", "periodic", "10000"),
            ):
                with (
                    self.subTest(mode=mode, prefix=prefix),
                    mock.patch(
                        "run.subprocess.run", return_value=capture(labels)
                    ) as runner,
                ):
                    self.assertIn(prefix + mode, methods_for(PHASE_ARMS))
                    value, raw, marker = run.observe(prefix + mode, "branch", 10001, 7)
                    self.assertEqual(value, 0)
                    self.assertEqual(marker, ["", 96, "ring", 0, 0])
                    self.assertEqual(
                        runner.call_args.args[0],
                        ["./native", mode, "branch", rounds, "7", treatment],
                    )
                    _, signs, _, _ = unpack(raw, mode, 7, "intel")
                    if mode == "phase":
                        np.testing.assert_array_equal(
                            signs.reshape(6, 8, 16).sum(axis=0), 0
                        )

    def test_capture_and_replay_reject_wrong_inversion(self):
        for index in (8, 24):
            labels = phase_labels()
            labels[index] ^= 65535
            proc = capture(labels)
            with (
                self.subTest(index=index),
                mock.patch("run.subprocess.run", return_value=proc),
            ):
                with self.assertRaisesRegex(ValueError, "bad phase order"):
                    run.observe("phase", "branch", 10000, 1)
                with self.assertRaises(AssertionError):
                    unpack(
                        base64.b64encode(proc.stdout[: 48 * 260]), "phase", 1, "intel"
                    )

    @mock.patch("phase_study.time.sleep")
    @mock.patch("phase_study.observe")
    def test_retry_same_allocation_only(self, observer, sleep):
        args = ("periodic_phase", "memory", 10001, 7)
        allocation = RuntimeError((*args[:2], "page size not confirmed"))
        observer.side_effect = [allocation, allocation, (None, "", [])]
        self.assertEqual(phase_study.checked(*args), (None, "", []))
        self.assertEqual(observer.call_args_list, [mock.call(*args)] * 3)
        self.assertEqual(sleep.call_count, 2)
        for work, message, attempts in (
            ("memory", "page size not confirmed", 9),
            ("branch", "page size not confirmed", 1),
            ("memory", "invalid counter", 1),
        ):
            observer.reset_mock()
            observer.side_effect = RuntimeError(("phase", work, message))
            with self.assertRaises(RuntimeError):
                phase_study.checked("phase", work, 10000, 7)
            self.assertEqual(observer.call_count, attempts)

    def test_only_incomplete_allocation_failure_restarts_session(self):
        """A retry keeps the failed rows separate and reuses the session number."""

        def capture_once(work, n, modes, *, observer):
            path = Path(f"session-{n}.jsonl")
            with path.open("x") as stream:
                stream.write(str(session.call_count))
            if session.call_count == 1:
                raise RuntimeError(("periodic_phase", work, "page size not confirmed"))

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch("phase_study.time.sleep") as sleep,
            mock.patch("phase_study.session", side_effect=capture_once) as session,
        ):
            cwd = Path.cwd()
            try:
                os.chdir(tmp)
                phase_study.capture_session("memory", 2)
                self.assertEqual(Path("rejected-2-1/session-2.jsonl").read_text(), "1")
                self.assertEqual(Path("session-2.jsonl").read_text(), "2")
                sleep.assert_called_once_with(20)
                session.side_effect = RuntimeError(
                    ("phase", "memory", "unexpected backend")
                )
                with self.assertRaisesRegex(RuntimeError, "unexpected backend"):
                    phase_study.capture_session("memory", 3)
                self.assertEqual(session.call_count, 3)
            finally:
                os.chdir(cwd)


class PhaseAuditRegression(unittest.TestCase):
    def test_critical_cutoff_matches_integer_distribution(self):
        """Count assignments exactly, independently of the fixed-point CDF."""
        for counts in ((12,), (24,), (24, 25, 26, 27, 28, 29)):
            ways = [1]
            for n in counts:
                for i in range(n):
                    weight = 1 + 8 * i // n
                    ways += [0] * weight
                    for k in range(len(ways) - 1, weight - 1, -1):
                        ways[k] += ways[k - weight]
            cumulative = 0
            for k, count in enumerate(ways):
                cumulative += count
                if cumulative * 40 * 504 > 2 ** sum(counts):
                    self.assertEqual(phase_audit.critical_sum(counts), k - 1)
                    break

    def test_uniform_shift_reranks_within_each_session(self):
        # +0.01% flips only the first 16 signs. Keeping their original ranks
        # would leave just 51 of 108 points positive in each session.
        sessions = [-np.arange(1, 25) * 0.0006] * 6
        self.assertEqual(phase_audit.direction(sessions), -1)
        self.assertEqual(phase_audit.direction(sessions, 0.01), 1)
        self.assertEqual(phase_audit.direction(sessions, -0.01), -1)

    def test_tied_absolute_logs_are_rejected(self):
        tied = np.concatenate([[1.0, 1.0], np.arange(2, 25, dtype=float)])
        self.assertIsNone(phase_audit.direction([tied] * 6))

    def test_zero_log_vote_is_rejected(self):
        votes = np.concatenate([[0.0], np.arange(1, 25, dtype=float) * 0.1])
        self.assertIsNone(phase_audit.direction([votes] * 6))

    def test_six_session_gate_rejects_short_or_missing_arms(self):
        valid = np.arange(1, 25, dtype=float) * 0.1
        self.assertIsNone(phase_audit.direction([valid] * 5))
        self.assertIsNone(phase_audit.direction([valid] * 5 + [None]))
        self.assertIsNone(phase_audit.direction([valid] * 5 + [valid[:20]]))

    def test_combined_marks_unavailable_aa_inconclusive(self):
        aa = np.arange(1, 25, dtype=float) * 0.1
        populated = {("sign", "aa"): (aa, {"low_pct": -0.01, "high_pct": 0.01})}
        sessions = [populated] * 5 + [{}]  # the sixth A/A is unavailable
        row = phase_audit.combined(sessions, "sign")
        self.assertIsNone(row["aa_direction"])
        self.assertFalse(row["eligible"])
        for label in (
            "plus",
            "minus",
            "extra",
            "periodic",
            "positive",
            "tail",
            "burst_replay",
        ):
            self.assertEqual(row[label], "INCONCLUSIVE")

    def test_control_failure_blocks_diagnostics_but_preserves_costs(self):
        failed = dict(low_pct=0.01, high_pct=0.03, width_pp=0.02)
        good = dict(low_pct=-0.01, high_pct=0.01, width_pp=0.02)
        data = {
            ("sign", "aa"): (None, failed),
            ("slow", "aa"): (None, good),
            ("slow", "periodic"): (None, failed),
        }
        rows = {(r["channel"], r["condition"]): r for r in phase_audit.decisions(data)}
        self.assertEqual(rows["sign", "aa"]["status"], "A/A OUTSIDE ZERO")
        self.assertEqual(rows["slow", "periodic"]["status"], "INCONCLUSIVE")
        self.assertEqual(rows["slow", "periodic"]["low_pct"], 0.01)

    def test_known_burst_is_visible_even_when_the_overall_result_is_unresolved(self):
        reference = dict(low_pct=-0.1, high_pct=0.1, width_pp=0.2)
        delayed = dict(low_pct=0.02, high_pct=0.14, width_pp=0.12)
        data = {
            ("sign", "aa"): (None, reference),
            ("sign", "burst_replay"): (None, reference),
            ("offset_0", "aa"): (None, reference),
            ("offset_0", "burst_replay"): (None, delayed),
        }
        rows = {
            r["channel"]: r["status"]
            for r in phase_audit.decisions(data)
            if r["condition"] == "burst_replay"
        }
        self.assertEqual(rows["offset_0"], "DETECTED")
        self.assertEqual(rows["offset_1"], "INCONCLUSIVE")
        self.assertEqual(rows["sign"], "INCONCLUSIVE")
        data["offset_0", "aa"] = None, dict(low_pct=-0.05, high_pct=0.05, width_pp=0.10)
        checks = {
            r["channel"]: r["offset_plus_008"]
            for r in phase_audit.decisions(data)
            if r["condition"] == "aa"
        }
        self.assertEqual(checks["offset_0"], "DETECTED")
        self.assertEqual(checks["offset_1"], "INCONCLUSIVE")
        self.assertIsNone(checks["sign"])

    def test_extra_instructions_are_localized_to_treated_groups(self):
        events = np.full((1, 48, 16, 4), 100.0)
        signs = np.tile([-1, 1], (1, 48, 8))
        events[:, ::8, 1::2, 1] += 48
        events[:, 0, :4] = 0
        result = phase_audit.instruction_deltas(events, signs)
        self.assertEqual(list(result.values()), [48] + [0] * 7)
