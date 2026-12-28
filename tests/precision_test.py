"""Noise diagnostics and incremental hardware counter references."""

import contextlib
import io
import json
import math
from pathlib import Path
from subprocess import CalledProcessError
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
sys.path.insert(0, str(ROOT / "tools"))
import check_rdpmc_sensitivity as sensitivity
import perf_reference as reference
import run_pairs


# Groups tests for the rdpmc sensitivity CLI covering retry on interrupts status combination
# estimate validation and inconclusive outcomes.
class RdpmcSensitivityTest(unittest.TestCase):
    # Helper that builds a SimpleNamespace stdout carrying a JSON rdpmc report with the given
    # cycles_per_operation and canonical backend sample and step values.
    @staticmethod
    def rdpmc_report(cycles):
        return SimpleNamespace(
            stdout=json.dumps(
                dict(
                    backend="user_space",
                    samples=180,
                    step=512,
                    pilot_limited=False,
                    cycles_per_operation=cycles,
                )
            )
        )

    # Confirms an interrupted second measurement retries both sides of the pair in order preserves
    # pair ordering in the saved report and records the correct change percentage.
    def test_interrupted_second_side_retries_both_sides_in_order(self):
        pairs = [(index, series, ("after", "before")) for series in ("positive", "aa") for index in range(1, 25)]
        interrupted = CalledProcessError(2, "benchmark", stderr="cyclemeter: no uninterrupted counter window\n")
        executions = [self.rdpmc_report(101), interrupted]
        executions.extend(self.rdpmc_report(cycles) for cycles in [100.1, 100] * 24 + [100] * 48)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "results"
            with (
                patch.object(sensitivity, "pair_order", return_value=pairs),
                patch.object(sensitivity, "host_info", return_value={}),
                patch.object(sensitivity.time, "sleep"),
                patch.object(sensitivity.subprocess, "run", side_effect=executions) as run,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(sensitivity.run_check(Path(__file__), 2, output), 0)

            self.assertEqual([call.args[0][-4] for call in run.call_args_list[:4]], ["1001", "1000", "1001", "1000"])
            self.assertEqual(run.call_count, 98)
            pair = json.loads((output / "positive-01.json").read_text())
            self.assertEqual(pair["reports"]["after"]["benchmark"]["cycles_per_operation"], 100.1)
            self.assertEqual(pair["reports"]["before"]["benchmark"]["cycles_per_operation"], 100)
            self.assertAlmostEqual(pair["change_pct"], 0.1)

    # Confirms the CLI returns NOT COMPARABLE status 2 after a second interruption retry and status
    # 1 for unrelated exit codes or stderr messages leaving no output files.
    def test_cli_returns_not_comparable_after_retry_or_for_other_errors(self):
        diagnostic = "cyclemeter: no uninterrupted counter window"
        interrupted = CalledProcessError(2, "benchmark", stderr=diagnostic)
        cases = (
            ("interrupted twice", [interrupted, interrupted], 2),
            ("different exit code", [CalledProcessError(1, "benchmark", stderr=diagnostic)], 1),
            ("different stderr", [CalledProcessError(2, "benchmark", stderr="counter unavailable")], 1),
            ("additional error", [CalledProcessError(2, "benchmark", stderr=f"{diagnostic}\ncounter unavailable")], 1),
        )
        for case, executions, expected_launches in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "results"
                argv = ["check_rdpmc_sensitivity.py", __file__, "--cpu", "2", "--output", str(output)]
                with (
                    patch.object(sys, "argv", argv),
                    patch.object(sensitivity, "resolve_cpu", return_value=2),
                    patch.object(sensitivity, "pair_order", return_value=[(1, "positive", ("before", "after"))]),
                    patch.object(sensitivity.time, "sleep"),
                    patch.object(sensitivity.subprocess, "run", side_effect=executions) as run,
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()) as stderr,
                ):
                    self.assertEqual(sensitivity.main(), 2)
                self.assertIn("NOT COMPARABLE", stderr.getvalue())
                self.assertEqual(run.call_count, expected_launches)
                self.assertFalse(list(output.iterdir()))

    # Confirms check_status returns 0 only when the A/A control is clean and the positive control
    # detects a change and returns 1 for other combinations.
    def test_only_clean_aa_and_detected_positive_control_pass(self):
        self.assertEqual(sensitivity.check_status(0, 1), 0)
        for aa_status, positive_status in ((1, 0), (1, 1), (1, 3), (0, 0), (3, 0)):
            with self.subTest(aa=aa_status, positive=positive_status):
                self.assertEqual(sensitivity.check_status(aa_status, positive_status), 1)

    # Check that an inconclusive control propagates status 3 when no control has already failed.
    def test_an_inconclusive_control_keeps_its_own_status(self):
        for aa_status, positive_status in ((0, 3), (3, 1), (3, 3)):
            with self.subTest(aa=aa_status, positive=positive_status):
                self.assertEqual(sensitivity.check_status(aa_status, positive_status), 3)

    # Validates cycle_estimate accepts only positive finite cycles from a fixed rdpmc batch
    # rejecting backend changes pilot limits mismatched batch sizes and malformed cycle values.
    def test_only_accepts_positive_cycles_from_fixed_rdpmc_batch(self):
        report = dict(backend="user_space", samples=180, step=512, pilot_limited=False,
                      cycles_per_operation=4.75)
        self.assertEqual(sensitivity.cycle_estimate(report), 4.75)
        for overrides in (dict(backend="system_call"), dict(samples=64), dict(step=1024),
                          dict(pilot_limited=True)):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                sensitivity.cycle_estimate(dict(report, **overrides))
        for cycles in (math.nan, math.inf, 0.0, -1.5, True, "4.75", None):
            with self.subTest(cycles=cycles), self.assertRaises(ValueError):
                sensitivity.cycle_estimate(dict(report, cycles_per_operation=cycles))

    # Confirms the sensitivity CLI returns status 3 and saves twenty-four A/A and twenty-four
    # positive pairs when the positive interval straddles the threshold.
    def test_cli_preserves_inconclusive_result_for_a_threshold_crossing(self):
        report = dict(backend="user_space", samples=180, step=512, pilot_limited=False)
        positive_estimates = iter([100.02] * 12 + [100.08] * 12)

        # Mock subprocess.run that verifies taskset pinning and the backend environment variable
        # then returns 100 cycles for baseline rounds and the next scripted estimate otherwise.
        def measure(command, *, env, **kwargs):
            self.assertEqual(command[:3], ["taskset", "-c", "2"])
            self.assertEqual(command[-3:], ["180", "short", "2048"])
            self.assertEqual(env["CYCLEMETER_COUNTER_ACCESS"], "user_space")
            rounds = command[-4]
            self.assertIn(rounds, ("1000", "1001"))
            cycles = next(positive_estimates) if rounds == "1001" else 100
            return SimpleNamespace(stdout=json.dumps(dict(report, cycles_per_operation=cycles)))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "results"
            argv = ["check_rdpmc_sensitivity.py", __file__, "--cpu", "2", "--output", str(output)]
            with patch.object(sys, "argv", argv), patch.object(sensitivity, "resolve_cpu", return_value=2), \
                    patch.object(sensitivity, "host_info", return_value={}), \
                    patch.object(sensitivity.time, "sleep"), \
                    patch.object(sensitivity.subprocess, "run", side_effect=measure) as run, \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(sensitivity.main(), 3)
            self.assertEqual(run.call_count, 96)
            self.assertEqual(len(list(output.glob("aa-*.json"))), 24)
            self.assertEqual(len(list(output.glob("positive-*.json"))), 24)
            self.assertIn("Sensitivity check INCONCLUSIVE", stdout.getvalue())
            summary = json.loads((output / "summary.json").read_text())
            self.assertEqual(summary["results"]["aa"]["verdict"], "OK")
            self.assertEqual(summary["results"]["positive"]["verdict"], "INCONCLUSIVE")
            self.assertEqual(summary["status"], 3)


# Groups tests covering CPU list parsing CPU selection topology discovery sibling busy summarisation
# and interrupt counting used by the runner.
class NoiseTest(unittest.TestCase):
    # Confirms parse_cpu_list accepts ranges gaps and whitespace and raises on reversed ranges empty
    # strings malformed ranges and non-numeric values.
    def test_topology_lists_accept_gaps_and_reject_malformed_ranges(self):
        self.assertEqual(run_pairs.parse_cpu_list("0-2,4\n"), {0, 1, 2, 4})
        self.assertEqual(run_pairs.parse_cpu_list("0"), {0})
        for invalid in ("3-0", "", "1-2-3", "0-a"):
            with self.assertRaises(ValueError):
                run_pairs.parse_cpu_list(invalid)

    # Confirms select_cpu prefers an allowed CPU whose sibling is idle falls back to lowest id when
    # topology is empty and raises when no candidate has load data.
    def test_cpu_selection_respects_affinity_and_sibling_contention(self):
        siblings = {0: {1}, 1: {0}, 2: set()}
        loads = {0: 10, 1: 90, 2: 20, 3: 0}
        self.assertEqual(run_pairs.select_cpu({0, 2}, loads, siblings), 2)
        self.assertEqual(run_pairs.select_cpu({0, 2}, loads, {}), 0)
        with self.assertRaises(ValueError):
            run_pairs.select_cpu({0, 1}, {0: 10}, siblings)

    # Confirms sibling_cpus parses the CPU topology file and that cpu_snapshot leaves sibling_times
    # None when the topology file or the cpu_times reader errors.
    def test_topology_discovery_and_unavailable_utilization(self):
        with patch.object(Path, "read_text", return_value="2-3,5"):
            self.assertEqual(run_pairs.sibling_cpus(3), {2, 5})
        with patch.object(Path, "read_text", side_effect=OSError):
            self.assertIsNone(run_pairs.sibling_cpus(3))
            self.assertIsNone(run_pairs.cpu_snapshot(3)["sibling_times"])
        with patch.object(run_pairs, "sibling_cpus", return_value={2}), patch.object(
                run_pairs, "cpu_times", side_effect=OSError):
            self.assertIsNone(run_pairs.cpu_snapshot(3)["sibling_times"])

    # Confirms noise_summary reports the busiest sibling with full data as smt_busy_percent and
    # returns None when timers reset data is missing or siblings disappear.
    def test_sibling_busy_uses_busiest_complete_cpu_and_rejects_resets(self):
        common = dict(frequency_khz=None, interrupts=None, softirqs=None, frequency_transitions=None)
        first = dict(common, sibling_times={2: (80, 50), 3: (100, 20)})
        last = dict(common, sibling_times={2: (100, 70), 3: (140, 30)})
        self.assertEqual(run_pairs.noise_summary(first, last)["smt_busy_percent"], 75)
        self.assertIsNone(run_pairs.noise_summary(last, first)["smt_busy_percent"])
        self.assertIsNone(run_pairs.noise_summary(common, first)["smt_busy_percent"])
        del last["sibling_times"][2]
        self.assertIsNone(run_pairs.noise_summary(first, last)["smt_busy_percent"])

    # Follow the CPU header and add the per-CPU NMI entries to the timer counts. Skip the
    # single-column ERR and MIS totals. Missing files and CPUs yield None.
    def test_interrupt_rows_follow_cpu_header_and_exclude_global_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "interrupts"
            self.assertIsNone(run_pairs.interrupt_count(path, 2))
            path.write_text("  CPU0 CPU2\n 7: 8 20 timer\nNMI: 3 1 non-maskable\nERR: 900\nMIS: 2\n")
            self.assertEqual(run_pairs.interrupt_count(path, 2), 21)
            self.assertEqual(run_pairs.interrupt_count(path, 0), 11)
            self.assertIsNone(run_pairs.interrupt_count(path, 1))

    # Check frequency drift and counter deltas separately. A missing reading or a decreased
    # cumulative counter leaves that metric unknown. A lower clock frequency still has a measurable
    # percent change.
    def test_missing_frequency_and_reset_counts_stay_unknown(self):
        start = dict(frequency_khz=2000, interrupts=10, softirqs=12, frequency_transitions=8)
        end = dict(frequency_khz=1800, interrupts=15, softirqs=9, frequency_transitions=11)
        result = run_pairs.noise_summary(start, end)
        self.assertEqual(result["frequency_change_percent"], 10)
        self.assertEqual(result["frequency_transitions"], 3)
        self.assertEqual(result["interrupts"], 5)
        self.assertIsNone(result["softirqs"])
        end.update(frequency_khz=None, interrupts=None, frequency_transitions=None)
        result = run_pairs.noise_summary(start, end)
        for field in ("frequency_change_percent", "interrupts", "frequency_transitions"):
            self.assertIsNone(result[field])


# Groups tests for perf_reference covering incremental cancellation perf stderr parsing robust
# outlier detection control-fd handling marker checks and cyclemeter guards.
class ReferenceTest(unittest.TestCase):
    # Builds a shared SimpleNamespace options object describing a two-pair controlled comparison
    # between the shipped benchmark and LIKWID used as input across tests.
    def setUp(self):
        self.options = SimpleNamespace(cpu=4, perf_window="controlled", rounds=[10], batch=None, samples=100, pairs=2,
                                       benchmark="bench", likwid="required", likwid_events="INS:C0,CYC:C1")

    # Confirms reference.incremental subtracts short-run from long-run counts so the fixed outer
    # cost cancels and raises when counts shrink are equal or non-finite.
    def test_fixed_outer_cost_cancels_and_bad_counts_fail(self):
        short = dict(cycles=1042)
        self.assertEqual(reference.incremental(short, dict(cycles=2042), "cycles", 10), 100)
        for count in (1042, 50, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                reference.incremental(short, dict(cycles=count), "cycles", 10)

    # Confirms perf_counts parses grouped per-event lines rejecting empty stderr duplicate events
    # partial scheduling percentages and not-counted entries.
    def test_grouped_perf_counts_must_be_complete_and_unscheduled_time_is_rejected(self):
        instructions = "5000;;instructions:u;300;100.00\n"
        cycles = "1000;;cycles:u;300;100.00\n"
        with patch.object(reference, "execute") as execute:
            execute.return_value.stderr = instructions + cycles
            self.assertEqual(reference.perf_counts(["bench"], 100), dict(instructions=50, cycles=10))
            for bad in ("", cycles * 2, cycles.replace("100.00", "99.99"), cycles.replace("1000", "<not counted>")):
                execute.return_value.stderr = instructions + bad
                with self.assertRaises(ValueError):
                    reference.perf_counts(["bench"], 100)

    # Confirms robust_summary reports median MAD and absolute percentile untouched by outlier
    # trimming and lists the one-based indices of flagged samples.
    def test_reference_outliers_remain_in_absolute_percentiles(self):
        observed = reference.robust_summary([-1, 0, 1, 2, 160.7])
        self.assertEqual(observed["median"], 1)
        self.assertEqual(observed["mad"], 1)
        self.assertEqual(observed["p90_absolute"], 160.7)
        self.assertEqual(observed["outliers"], [5])
        self.assertEqual(reference.robust_summary([1, 1, 1, 2])["outliers"], [4])
        self.assertEqual(reference.robust_summary([1, 1, 1])["outliers"], [])

    # Confirms perf controlled mode supplies --control with an acknowledgement file descriptor
    # raises when the child does not acknowledge and closes both pipe ends after failure.
    @unittest.skipUnless(hasattr(reference.os, "pipe"), "requires pipes")
    def test_control_requires_acknowledgement_and_closes_descriptors_on_failure(self):
        with patch.object(reference, "execute") as execute:
            execute.return_value.stdout = ""
            with self.assertRaisesRegex(ValueError, "acknowledged"):
                reference.perf_counts(["bench"], 100, "controlled")
            args, kwargs = execute.call_args
            self.assertIn("--control", args[0])
            self.assertIn("-1", args[0])
            for fd in kwargs["pass_fds"]:
                with self.assertRaises(OSError):
                    reference.os.fstat(fd)

    # Confirms reference.measure raises an incomplete batch error when the sample count or batch
    # size reported by the benchmark differs from the requested round and batch.
    def test_marker_count_and_batch_must_match(self):
        with patch.object(reference, "execute") as execute:
            for count, size in ((99, 10), (100, 11)):
                execute.return_value.stdout = json.dumps(dict(samples=count, batch_size=size))
                with self.assertRaisesRegex(ValueError, "incomplete batch"):
                    reference.measure(self.options, "LIKWID", 10, 10)

    # Confirms the Cyclemeter adapter rejects reports showing counter coverage gaps CPU migrations
    # counter read failures invalid timestamps or short event samples.
    def test_cyclemeter_requires_full_counter_coverage_and_no_migration(self):
        region = dict(name="work", counter_eligible_samples=95, discarded_samples=5,
                      operations_per_sample=10, cpu_migrations=0, counter_read_failures=0,
                      invalid_timestamps=0, counter_coverage_gaps=0, quality="noisy", interrupted_samples=5,
                      events={name: dict(samples=95, mean=30) for name in reference.EVENTS})
        with patch.object(reference, "execute") as execute:
            # Helper writing a Cyclemeter report with optional field overrides and invoking
            # reference.measure so each subcase can tweak a single field under test.
            def read(**changes):
                report = dict(regions=[dict(region, **changes)], environment=dict(counter_access="system_call"))
                execute.return_value.stdout = json.dumps(report)
                return reference.measure(self.options, "Cyclemeter", 10, 10)
            self.assertEqual(read()["samples"], 95)
            for changes in (dict(counter_eligible_samples=94, discarded_samples=6), dict(cpu_migrations=1),
                            dict(counter_read_failures=1), dict(counter_coverage_gaps=1), dict(invalid_timestamps=1),
                            dict(events=dict(region["events"], cycles=dict(samples=94, mean=30)))):
                with self.assertRaises(ValueError):
                    read(**changes)

    # Confirms compare pins to the requested CPU reverses the second half of trials so pairs
    # alternate and reuses the shared batch-size calibration across both tools.
    @patch.object(reference.os, "sched_setaffinity", create=True)
    @patch.object(reference, "host_info", return_value={"model": "test"})
    @patch.object(reference, "cpu_snapshot", return_value=dict(frequency_khz=None, interrupts=None,
                                                                softirqs=None, frequency_transitions=None))
    @patch.object(reference, "execute")
    def test_order_reverses_and_calibration_is_shared(self, execute, snapshot, host, pin):
        execute.side_effect = [SimpleNamespace(stdout="likwid-perf"), SimpleNamespace(stdout="16")]
        calls = []

        # Mock measure callback recording the tool rounds and batch it was called with and returning
        # synthetic linear counter counts for compare to combine.
        def observe(options, tool, rounds, batch):
            calls.append((tool, rounds, batch))
            return dict(backend="system_call", quality="stable", cycles=3 + rounds * batch,
                        instructions=17 + 2 * rounds * batch)

        with patch.object(reference, "measure", side_effect=observe), contextlib.redirect_stdout(io.StringIO()):
            result = reference.compare(self.options)
        pin.assert_called_once_with(0, {4})
        self.assertEqual(len(calls), 12)
        self.assertEqual(calls[:6], calls[6:][::-1])
        self.assertEqual({call[2] for call in calls}, {16})
        self.assertEqual(result["trials"][1]["incremental"]["LIKWID"]["instructions"], 20)
        execute.side_effect = [SimpleNamespace(stdout="perf-only")]
        with self.assertRaisesRegex(ValueError, "required"), contextlib.redirect_stdout(io.StringIO()):
            reference.compare(self.options)


if __name__ == "__main__":
    unittest.main()
