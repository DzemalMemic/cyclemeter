"""Deterministic unit tests for the placement capture code. No benchmark execution."""

import base64
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from audit import FORMAT
from residency import PLACEMENT_ARMS, methods_for

with mock.patch.object(
    sys, "path", [*sys.path, str(Path(__file__).resolve().parents[1] / "quicksort")]
):
    import placement_study as ps
    from placement_audit import telemetry, switch_rejected


class OrderTests(unittest.TestCase):
    def test_pinned_study_uses_only_the_reference_in_every_session(self):
        for n in range(1, 7):
            self.assertEqual(ps.pinned_order(n), ("pinned",))

    def test_every_session_is_a_permutation_of_the_six_policies(self):
        for n in range(1, 7):
            self.assertEqual(set(ps.order(n)), set(ps.POLICIES))
            self.assertEqual(len(ps.order(n)), 6)

    def test_each_policy_runs_once_at_each_position(self):
        for position in zip(*(ps.order(n) for n in range(1, 7)), strict=True):
            self.assertCountEqual(position, ps.POLICIES)

    def test_each_ordered_neighbor_pair_appears_exactly_once(self):
        pairs = []
        for n in range(1, 7):
            seq = ps.order(n)
            pairs.extend(zip(seq, seq[1:]))
        self.assertEqual(len(pairs), 6 * 5)
        self.assertEqual(len(set(pairs)), 6 * 5)


class PlacementRoutingTests(unittest.TestCase):
    def test_pinned_uses_launcher_with_no_competitor(self):
        self.assertEqual(ps.placement("pinned", 1, 0), ("launcher", None))

    def test_isolated_requests_private_cookie_with_no_competitor(self):
        self.assertEqual(ps.placement("isolated", 1, 0), ("isolated", None))

    def test_high_requests_utilization_clamp_with_no_competitor(self):
        self.assertEqual(ps.placement("high", 1, 0), ("high", None))

    def test_separate_puts_load_on_the_third_cpu(self):
        self.assertEqual(ps.placement("separate", 1, 0), ("launcher", 0))

    def test_sibling_puts_load_on_the_smt_sibling(self):
        self.assertEqual(ps.placement("sibling", 1, 0), ("launcher", 1))

    def test_protected_pairs_private_cookie_with_sibling_load(self):
        self.assertEqual(ps.placement("protected", 1, 0), ("isolated", 1))

    def test_unknown_policy_is_rejected(self):
        with self.assertRaises(ValueError):
            ps.placement("bogus", 1, 0)


class CpuTicksTests(unittest.TestCase):
    # /proc/stat columns: user nice system idle iowait irq softirq steal guest guest_nice.
    # Linux accounts guest time inside user, so columns 9 and 10 must be ignored.
    STAT = (
        "cpu  0 0 0 0 0 0 0 0 0 0\n"
        "cpu0 10 1 2 100 5 3 4 6 999 7\n"
        "cpu1 20 2 4 200 10 6 8 12 1000 9\n"
        "cpu3 30 3 6 300 15 9 12 18 2000 11\n"
    )

    def test_busy_excludes_guest_and_total_includes_iowait(self):
        with mock.patch("builtins.open", mock.mock_open(read_data=self.STAT)):
            ticks = ps.cpu_ticks((3, 1, 0))
        # cpu3: busy = 30+3+6+9+12+18 = 78, total = 78+300+15 = 393
        # cpu1: busy = 20+2+4+6+8+12 = 52, total = 52+200+10 = 262
        # cpu0: busy = 10+1+2+3+4+6  = 26, total = 26+100+5  = 131
        self.assertEqual(ticks, [(78, 393), (52, 262), (26, 131)])

    def test_missing_cpu_row_raises(self):
        with mock.patch(
            "builtins.open", mock.mock_open(read_data="cpu 0 0 0 0 0 0 0 0\n")
        ):
            with self.assertRaises(RuntimeError):
                ps.cpu_ticks((3,))


class BlockCompetitorTests(unittest.TestCase):
    def test_competitor_is_torn_down_when_the_attempt_raises(self):
        entered, exited = [], []

        class RecordingCompetitor:
            def __init__(self, target):
                self.target = target

            def __enter__(self_inner):
                entered.append(self_inner.target)
                return self_inner

            def __exit__(self_inner, exc_type, exc, tb):
                exited.append(exc_type)
                return False

        def fake_session(work, n, methods, observer):
            observer("crossover", work, 11000, 1)

        def failing_checked(*args, **kwargs):
            raise RuntimeError("boom")

        with (
            mock.patch.object(ps, "competitor", RecordingCompetitor),
            mock.patch.object(ps, "checked", failing_checked),
            mock.patch.object(ps, "session", fake_session),
            mock.patch.object(ps, "cpu_ticks", lambda cpus: [(0, 0)] * len(cpus)),
        ):
            with self.assertRaises(RuntimeError):
                ps.block("branch", 1, "sibling", (3, 1, 0), io.StringIO())
        self.assertEqual(entered, [1])
        self.assertEqual(exited, [RuntimeError])


class ControlTests(unittest.TestCase):
    def test_placement_arms_add_matched_positive_and_periodic_controls(self):
        modes = methods_for(PLACEMENT_ARMS)
        self.assertEqual(
            modes, ("crossover", "positive_crossover", "periodic_crossover")
        )


BASE = dict(
    policy="pinned",
    mode="crossover",
    case=10000,
    seed=1,
    khz=3_200_000,
    before=[[0, 0], [0, 0], [0, 0]],
    after=[[50, 100], [20, 100], [10, 100]],
)


def _pair(*, rejected=False, **over):
    groups = np.zeros(48, dtype=FORMAT)
    if rejected:
        groups["rejected"][:5] = 15
    encoded = base64.b64encode(groups.tobytes()).decode()
    marker = ["", 96, "ring", 0, 5 if rejected else 0]
    d = {**BASE, **over}
    return (
        json.dumps(
            [
                d["mode"],
                d["case"],
                d["seed"],
                0.04,
                None if rejected else 0.0,
                marker,
                encoded,
            ]
        ),
        json.dumps([d[k] for k in BASE]),
    )


class TelemetryAudit(unittest.TestCase):
    def test_weighted_busy_pct_and_khz_to_mhz(self):
        r1, s1 = _pair(seed=1, khz=3_200_000, after=[[100, 100], [0, 100], [0, 100]])
        r2, s2 = _pair(
            rejected=True, seed=2, khz=3_600_000, after=[[0, 900], [0, 900], [0, 900]]
        )
        stats = telemetry([r1, r2], [s1, s2], "pinned")["aa"]
        # The rejected attempt still contributes 900 of the 1000 observed ticks.
        self.assertEqual(stats["cpu_busy_pct"], 10.0)
        self.assertEqual(stats["frequency_median_mhz"], 3400.0)
        self.assertAlmostEqual(stats["frequency_spread_pct"], 100 * 320 / 3400)
        self.assertEqual(stats["processes_rejected_by_switch"], 1)
        self.assertEqual(stats["ring_switches"], 5)

    def test_four_groups_can_be_lost_and_one_quartet_in_each_remaining_group(self):
        self.assertFalse(switch_rejected([15] * 4 + [1] * 44))
        self.assertTrue(switch_rejected([15] * 4 + [3] + [1] * 43))

    def test_rejects_invalid_observations(self):
        bad = [
            dict(khz=0),
            dict(after=[[0, 10], [0, 10]]),
            dict(after=[[200, 100], [0, 100], [0, 100]]),
            dict(before=[[10, 10]] + [[0, 0]] * 2, after=[[0, 100]] * 3),
        ]
        for over in bad:
            r, s = _pair(**over)
            with self.subTest(**over), self.assertRaises(ValueError):
                telemetry([r], [s], "pinned")

    def test_rejects_mismatched_capture(self):
        wrong = (
            (_pair(seed=1)[0], _pair(seed=2)[1]),
            _pair(policy="isolated"),
        )
        for raw, sam in wrong:
            with self.assertRaises(ValueError):
                telemetry([raw], [sam], "pinned")

    def test_rejects_truncated_stream(self):
        r1, s1 = _pair(seed=1)
        r2, _ = _pair(seed=2)
        with self.assertRaises(ValueError):
            telemetry([r1, r2], [s1], "pinned")


class OfflineFixedPlacement(unittest.TestCase):
    """Cyclemeter physical study: offlined SMT sibling path and balanced order."""

    def test_block_rejects_online_smt_sibling(self):
        online_node = mock.Mock()
        online_node.read_text.return_value = "1\n"
        with (
            mock.patch.object(ps, "SYS_CPU") as sys_cpu,
            mock.patch.object(ps, "session"),
        ):
            sys_cpu.__truediv__.return_value = online_node
            with self.assertRaisesRegex(RuntimeError, "expected offline SMT sibling"):
                ps.block("branch", 1, "offline_fixed", (0, 1, 2), io.StringIO())
        online_node.read_text.assert_called_once()

    def test_telemetry_rejects_sample_that_includes_absent_cpu(self):
        # Default BASE carries three CPU rows; offline_fixed must drop the sibling.
        raw, sample = _pair(policy="offline_fixed")
        with self.assertRaisesRegex(ValueError, "unexpected CPU set"):
            telemetry([raw], [sample], "offline_fixed")

    def test_offline_fixed_preserves_main_and_other_including_below_coverage(self):
        kept_raw, kept_sample = _pair(
            policy="offline_fixed",
            seed=1,
            khz=3_000_000,
            before=[[0, 0], [0, 0]],
            after=[[60, 100], [20, 100]],
        )
        below_raw, below_sample = _pair(
            policy="offline_fixed",
            rejected=True,
            seed=2,
            khz=3_000_000,
            before=[[0, 0], [0, 0]],
            after=[[40, 100], [60, 100]],
        )
        result = telemetry(
            [kept_raw, below_raw],
            [kept_sample, below_sample],
            "offline_fixed",
        )
        bucket = result["aa"]
        # Below-coverage (switch-rejected) attempts must still be counted.
        self.assertEqual(bucket["processes_rejected_by_switch"], 1)
        # busy / total weighted across both attempts: main (60+40)/200, other (20+60)/200.
        self.assertAlmostEqual(bucket["cpu_busy_pct"], 50.0)
        self.assertAlmostEqual(bucket["other_busy_pct"], 40.0)
        self.assertIsNone(bucket["sibling_busy_pct"])

    def test_physical_order_balances_both_positions_over_six_sessions(self):
        pair = ("pinned", "offline_fixed")
        self.assertEqual(
            [ps.physical_order(n) for n in range(1, 7)], [pair, pair[::-1]] * 3
        )


if __name__ == "__main__":
    unittest.main()
