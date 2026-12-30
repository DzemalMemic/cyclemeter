"""Placement and timing checks without changing OS affinity."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import core_load
from pressure_audit import read_comparison
from pressure_study import pressure
import run
from stage_audit import placement_summary


class LoadTests(unittest.TestCase):
    def test_two_consecutive_observations_with_a_material_gap(self):
        self.assertEqual(core_load.decide([0.19, 0], 0, True), (0, False))
        self.assertEqual(core_load.decide([0.20, 0.06], 0, True), (0, False))
        self.assertEqual(core_load.decide([0.20, 0.05], 0, False), (0, True))
        self.assertEqual(core_load.decide([0.20, 0.05], 0, True), (1, False))
        self.assertEqual(core_load.decide([0.4, 0.1, 0.0], 0, True), (2, False))

    def test_self_and_waited_children_are_subtracted_only_from_the_active_cpu(self):
        times = [
            SimpleNamespace(ru_utime=0.25, ru_stime=0.125),
            SimpleNamespace(ru_utime=0.375, ru_stime=0.125),
        ]
        with patch.object(core_load.resource, "getrusage", side_effect=times):
            own_ticks = core_load.cpu_seconds() * 80
        start = [(0, 0)] * 4
        end = [(100, 100), (10, 100), (40, 100), (20, 100)]
        first = core_load.pair_loads(start, end, own_ticks, 0)
        self.assertAlmostEqual(first[0], 0.4)
        self.assertAlmostEqual(first[1], 0.6)
        self.assertEqual(core_load.pair_loads(start, end, own_ticks, 1), [1.1, 0.2])
        self.assertIsNone(core_load.pair_loads(end, end, 0, 0))
        self.assertIsNone(core_load.pair_loads([(10, 10)], [(9, 20)], 0, 0))

    def test_missing_ticks_reset_pressure_before_switching(self):
        samples = [
            [(0, t), (t // 2, t), (0, t), (0, t)] for t in (0, 100, 100, 200, 300)
        ]
        ticks = SimpleNamespace(cpu_ticks=Mock(side_effect=samples))
        placement = core_load.RoundPlacement([(0, 1), (2, 3)])
        with (
            patch.dict(sys.modules, {"placement_study": ticks}),
            patch.object(core_load.os, "sched_setaffinity", create=True) as pin,
            patch.object(
                core_load.os,
                "sched_getaffinity",
                create=True,
                side_effect=[{0}] * 4 + [{2}],
            ),
            patch.object(core_load, "cpu_seconds", return_value=0),
        ):
            for _ in samples:
                placement()
        self.assertEqual([i for i, _ in placement.history], [0, 0, 0, 0, 1])
        self.assertEqual(pin.call_count, 2)
        pin.assert_called_with(0, {2})

    def test_reject_shared_or_unavailable_cpu(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(core_load, "TOPOLOGY", Path(folder)),
        ):
            for cpu in range(4):
                path = Path(folder) / f"cpu{cpu}/topology"
                path.mkdir(parents=True)
                (path / "thread_siblings").write_text("3" if cpu < 2 else "c")
                (path / "physical_package_id").write_text("0")
            allowed = set(range(4))
            pairs = [(0, 1), (2, 3)]
            core_load.validate_pairs(pairs, allowed)
            for invalid in [[(0, 1), (1, 2)], [(0, 1), (2, 4)], [(0, 2), (1, 3)]]:
                with self.subTest(pairs=invalid), self.assertRaises(ValueError):
                    core_load.validate_pairs(invalid, allowed)
            (Path(folder) / "cpu3/topology/physical_package_id").write_text("1")
            with self.assertRaisesRegex(ValueError, "single CPU package"):
                core_load.validate_pairs(pairs, allowed)


class RoundTests(unittest.TestCase):
    def test_replay_rejects_missing_rounds_invalid_load_and_premature_move(self):
        record = dict(
            pairs=[[0, 1], [2, 3]], rounds=[[0, None], [0, [0.5, 0]], [1, [0.5, 0]]]
        )
        self.assertEqual(
            placement_summary(record, 3), dict(rounds=3, core_moves=1, spare_rounds=1)
        )
        with self.assertRaises(ValueError):
            placement_summary(record, 4)
        for row in [[0, None], [0, [float("nan"), 0]], [1, [0.5, 0]]]:
            record["rounds"][1] = row
            with self.assertRaises(ValueError):
                placement_summary(record, 3)

    def test_selector_cost_is_split_only_among_active_conditions(self):
        clock = 0

        def select():
            nonlocal clock
            clock += 2

        def observe(mode, work, case, seed):
            nonlocal clock
            clock += 5 if case == 10000 else 1
            return None, "", []

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(run, "BUDGET", 5),
            patch.object(run.time, "monotonic", lambda: clock),
        ):
            cwd = Path.cwd()
            try:
                os.chdir(folder)
                run.session(
                    "memory", 1, ["crossover"], observer=observe, before_round=select
                )
                results = json.loads(Path("session-1.json").read_text())
            finally:
                os.chdir(cwd)
        self.assertEqual(clock, 11)
        self.assertEqual(results["crossover/10000"]["elapsed_s"], 6)
        self.assertEqual(results["crossover/10001"]["elapsed_s"], 5)
        self.assertTrue(all(r["status"] == "INCONCLUSIVE" for r in results.values()))


class CompetitorTests(unittest.TestCase):
    def test_capture_order_reverses_and_replay_rejects_a_mixed_session(self):
        path = Mock()
        rows = [
            dict(session=2, target=cpu, adaptive=policy)
            for cpu, policy in [(0, True), (0, False), (1, False), (1, True)]
        ]

        def replay():
            path.read_text.return_value = "\n".join(map(json.dumps, rows))
            with patch("pressure_audit.analyze", side_effect=lambda row: row):
                return read_comparison(path)

        self.assertEqual(replay(), rows)
        rows[2]["session"] = 1
        with self.assertRaises(AssertionError):
            replay()
        rows.pop()
        with self.assertRaises(ValueError):
            replay()

    def test_failure_closes_worker_input_and_waits_for_exit(self):
        with (
            patch("pressure_study.subprocess.Popen") as popen,
            patch("pressure_study.select.select", return_value=([1], [], [])),
        ):
            worker = popen.return_value.__enter__.return_value
            worker.stdout.read.return_value = b"1"
            with self.assertRaisesRegex(RuntimeError, "capture failure"), pressure(2):
                raise RuntimeError("capture failure")
            worker.stdin.close.assert_called_once()
            worker.wait.assert_called_once_with(timeout=3)

    def test_unresponsive_worker_is_reaped_before_reporting_timeout(self):
        with (
            patch("pressure_study.subprocess.Popen") as popen,
            patch("pressure_study.select.select", return_value=([1], [], [])),
        ):
            worker = popen.return_value.__enter__.return_value
            worker.stdout.read.return_value = b"1"
            worker.poll.return_value = None
            worker.wait.side_effect = [subprocess.TimeoutExpired("worker", 3), -9]
            with self.assertRaises(subprocess.TimeoutExpired), pressure(2):
                pass
            worker.kill.assert_called_once()
            self.assertEqual(worker.wait.call_count, 2)


class DirectPlacementTests(unittest.TestCase):
    def test_sibling_pressure_keeps_primary_and_busy_spare_cannot_win(self):
        for loads in ([0.02, 0.95, 0.03, 0.04], [0.4, 0.5, 0.1, 0.3]):
            self.assertEqual(core_load.decide(loads, 0, True, direct=True), (0, False))
        self.assertEqual(core_load.decide([0.97, 0.07], 0, True), (1, False))

    def test_sustained_direct_pressure_can_move_back_to_primary(self):
        loads = [0.01, 0.03, 0.31, 0.0]
        first = core_load.decide(loads, 1, False, direct=True)
        self.assertEqual(first, (1, True))
        self.assertEqual(core_load.decide(loads, *first, direct=True), (0, False))

    def test_select_before_first_launch_and_charge_both_waits_only_once(self):
        samples = [[(t // 2, t), (0, t), (0, t), (0, t)] for t in (0, 6, 12, 24)]
        ticks = SimpleNamespace(cpu_ticks=Mock(side_effect=samples))
        placement = core_load.RoundPlacement([(0, 1), (2, 3)], direct=True)
        with (
            patch.dict(sys.modules, {"placement_study": ticks}),
            patch.object(core_load.os, "sched_setaffinity", create=True) as pin,
            patch.object(
                core_load.os,
                "sched_getaffinity",
                create=True,
                side_effect=[{0}, {0}, {2}, {2}],
            ),
            patch.object(core_load, "cpu_seconds", return_value=0),
            patch.object(core_load.time, "sleep") as sleep,
        ):
            placement()
            self.assertEqual(placement.current, 1)
            pin.assert_called_with(0, {2})
            placement()
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [0.06, 0.06])
        record = dict(
            direct=True,
            pairs=placement.pairs,
            rounds=json.loads(json.dumps(placement.history)),
        )
        self.assertEqual(
            placement_summary(record, 2),
            dict(rounds=2, core_moves=0, spare_rounds=2, first_cpu=2),
        )
        with self.assertRaises(ValueError):
            placement_summary(record, 4)
        record["rounds"][1][1] = None
        with self.assertRaisesRegex(ValueError, "unexpected CPU placement"):
            placement_summary(record, 2)

    def test_preflight_cannot_be_enabled_without_a_spare(self):
        import stage_study

        with (
            patch.dict(sys.modules, {"smt_study": Mock()}),
            self.assertRaisesRegex(ValueError, "requires --spare"),
        ):
            stage_study.study("memory", 2, 8, direct=True)

    def test_direct_comparison_reverses_order_and_keeps_the_destination_control(self):
        from pressure_study import policy_order

        for target in (0, 1):
            for session in (1, 3, 5):
                order = policy_order(session, target, True)
                self.assertCountEqual(
                    order, ("fixed", "destination", "adaptive", "direct")
                )
                self.assertEqual(order[::-1], policy_order(session + 1, target, True))
