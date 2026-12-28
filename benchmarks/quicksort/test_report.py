"""Regression tests for the QuickSort benchmark audit pipeline.

Each case feeds small synthetic fixtures through the production helpers and
asserts observable outputs. Random seeds mirror ``study.py`` so the per-session
shuffles stay deterministic.
"""

import csv
import json
import random
import unittest
from unittest import mock
from pathlib import Path
from tempfile import TemporaryDirectory

import smt_study
from report import capture, measurements, process_dispersion, report, status, summary
from study import (
    BRANCH_COST_METHODS,
    HYBRID_METHODS,
    LAYOUT_METHODS,
    METHODS,
    PREDICTOR_METHODS,
    PREPARED_METHODS,
    PROCESS_METHODS,
    SECONDS,
    SESSIONS,
    WINDOWS,
)
from perf_windows import EVENTS, parse_counts


def _process(session, tool, seconds, rows):
    """Encode one scheduled process as a JSONL line."""
    return json.dumps([session, tool, seconds, rows], allow_nan=False)


# Builds one well-formed measurement row with defaults so tests can override only the field under
# scrutiny while keeping counters and the quiet flag valid.
def _valid_row(latency=1000, cycles=3000.0, instructions=6000.0, quiet=1):
    return [latency, cycles, instructions, quiet]


def _session_lines(session, rows_by_method, seconds=SECONDS + 0.1, methods=METHODS):
    """Emit each method's process once in the shuffle order used by capture()."""
    rng = random.Random(20261226 + session)
    order = list(methods)
    rng.shuffle(order)
    return [_process(session, m, seconds, rows_by_method[m]) for m in order]


# Groups validation of smt_study's topology guard, competitor placement, and cleanup so
# pressure-on-sibling experiments cannot silently run on wrong CPUs.
class SmtStudyTests(unittest.TestCase):
    # Accepts the matching sibling-plus-other pair and rejects reversed, duplicate, or disagreeing
    # topology arguments so a wrong CPU map halts the study.
    def test_cpu_pair_must_match_linux_topology(self):
        smt_study.validate_topology(2, 14, 5, {2, 14})
        for sibling, other, reported in (
            (5, 9, {2, 14}),
            (2, 5, {2}),
            (14, 14, {2, 14}),
            (14, 2, {2, 14}),
        ):
            with (
                self.subTest(sibling=sibling, other=other),
                self.assertRaises(ValueError),
            ):
                smt_study.validate_topology(2, sibling, other, reported)

    # For each pressure method confirms competitor runs on the expected CPU and measure uses the
    # matching isolation policy, so arm labels and placements stay coupled.
    def test_competitor_location_and_policy(self):
        for method, cpu, policy in (
            ("same_cpu", 2, "launcher"),
            ("sibling", 8, "launcher"),
            ("other_core", 4, "launcher"),
            ("isolated_busy", 8, "isolated"),
        ):
            with (
                self.subTest(method=method),
                mock.patch.object(smt_study, "competitor") as competitor,
                mock.patch.object(smt_study, "measure") as measure,
            ):
                smt_study.trial(method, 2, 8, 4)
                competitor.assert_called_once_with(cpu)
                measure.assert_called_once_with(policy)

    # When the measurement block raises, the competitor context manager still closes stdin and waits
    # on the worker, so a failed run never leaves a background CPU hog.
    def test_competitor_stops_when_measurement_raises(self):
        worker = mock.MagicMock(returncode=0)
        worker.stdout.read.return_value = b"1"
        with (
            mock.patch.object(smt_study.subprocess, "Popen") as launch,
            mock.patch.object(
                smt_study.select, "select", return_value=([worker.stdout], [], [])
            ),
        ):
            launch.return_value.__enter__.return_value = worker
            with (
                self.assertRaisesRegex(RuntimeError, "measurement failed"),
                smt_study.competitor(8),
            ):
                raise RuntimeError("measurement failed")
            worker.stdin.close.assert_called_once()
            worker.wait.assert_called_once_with(timeout=2)

    # Interrupt four of ten sibling sorts per process. Five processes leave 30 valid sorts out of
    # 50, below the coverage target. The sibling result is INCONCLUSIVE while the others stay OK.
    # Removing a process must fail the budget audit.
    def test_smt_pressure_keeps_interrupted_attempts_in_budget(self):
        self.assertEqual((SECONDS, WINDOWS, SESSIONS), (18, 10, 6))
        rng = random.Random(20261227)
        lines = []
        for _ in range(5):
            order = list(smt_study.METHODS)
            rng.shuffle(order)
            for method in order:
                rows = [
                    _valid_row(quiet=int(method != "sibling" or i < 6))
                    for i in range(WINDOWS)
                ]
                lines.append(_process(1, method, 4, rows))
        audited = {
            m: (elapsed, summary(m, rows))
            for _, m, elapsed, rows in capture(
                lines, sessions=1, methods=smt_study.METHODS
            )
        }
        self.assertEqual(audited["sibling"][1]["valid"], 30)
        for method, (elapsed, result) in audited.items():
            self.assertEqual(elapsed, 20)
            self.assertEqual(result["total"], 50)
            self.assertEqual(
                result["status"], "INCONCLUSIVE" if method == "sibling" else "OK"
            )
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines[:-1], sessions=1, methods=smt_study.METHODS))


# Groups schedule-replay tests for the predictor, layout, hybrid, and branch-cost studies to prove
# each named method list is honored end to end.
class PredictorStudyScheduleTests(unittest.TestCase):
    # Marking the first two reverse-layout rows interrupted in three sessions leaves reverse at
    # twenty-four valid INCONCLUSIVE while compact, aligned, and combined remain OK.
    def test_layout_study_isolates_poor_coverage(self):
        self.assertEqual(LAYOUT_METHODS, ("compact", "aligned", "reverse", "combined"))
        self.assertEqual((SECONDS, WINDOWS, SESSIONS), (18, 10, 6))
        rng = random.Random(20261227)
        lines = []
        for _ in range(3):
            order = list(LAYOUT_METHODS)
            rng.shuffle(order)
            for method in order:
                rows = [
                    _valid_row(quiet=int(method != "reverse" or index >= 2))
                    for index in range(WINDOWS)
                ]
                lines.append(_process(1, method, 6, rows))
        audited = {
            method: summary(method, rows)
            for _, method, _, rows in capture(lines, sessions=1, methods=LAYOUT_METHODS)
        }
        self.assertEqual(audited["reverse"]["valid"], 24)
        self.assertEqual(audited["reverse"]["status"], "INCONCLUSIVE")
        for method in ("compact", "aligned", "combined"):
            self.assertEqual(audited[method]["status"], "OK")

    # Running hybrid alone after two full rotations stretches its elapsed to twenty seconds and
    # fifty rows with status INCONCLUSIVE, and truncating the tail raises.
    def test_hybrid_only_tail_preserves_invalid_positions_and_budget(self):
        self.assertEqual(HYBRID_METHODS, (*BRANCH_COST_METHODS, "hybrid"))
        rng = random.Random(20261227)
        lines = []
        rows = [
            _valid_row(latency=1000 + i, quiet=int(i % 3 != 0)) for i in range(WINDOWS)
        ]
        for batch in range(5):
            order = list(HYBRID_METHODS) if batch < 2 else ["hybrid"]
            rng.shuffle(order)
            for method in order:
                lines.append(_process(1, method, 4 if method == "hybrid" else 9, rows))
        audited = {
            m: (seconds, r)
            for _, m, seconds, r in capture(lines, sessions=1, methods=HYBRID_METHODS)
        }
        self.assertEqual(audited["hybrid"], (20, rows * 5))
        self.assertEqual(audited["compact"][0], 18)
        stats = summary("hybrid", audited["hybrid"][1])
        self.assertEqual(stats["valid"], 30)
        self.assertEqual(stats["status"], "INCONCLUSIVE")
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines[:-1], sessions=1, methods=HYBRID_METHODS))

    # Marking compact rows interrupted across the full schedule leaves compact INCONCLUSIVE at the
    # budgeted eighteen seconds, and dropping a process raises a schedule error.
    def test_branch_cost_schedule_keeps_interrupted_compact_rows(self):
        self.assertEqual(
            BRANCH_COST_METHODS,
            ("cyclemeter", "prepared", "deferred", "warm", "shuffled", "compact"),
        )
        self.assertEqual(SECONDS, 18)
        rows = {
            m: [_valid_row(quiet=int(m != "compact"))] * WINDOWS
            for m in BRANCH_COST_METHODS
        }
        lines = _session_lines(1, rows, seconds=SECONDS, methods=BRANCH_COST_METHODS)
        audited = {
            m: (seconds, r)
            for _, m, seconds, r in capture(
                lines, sessions=1, methods=BRANCH_COST_METHODS
            )
        }
        self.assertEqual(audited["compact"], (SECONDS, rows["compact"]))
        self.assertEqual(
            summary("compact", audited["compact"][1])["status"], "INCONCLUSIVE"
        )
        # Losing one process must not silently fall back to the legacy schedule.
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines[:-1], sessions=1, methods=BRANCH_COST_METHODS))

    # Confirm the predictor schedule matches PREDICTOR_METHODS. Substitute a different method in
    # the first process record and check the shuffle audit rejects it.
    def test_seeded_schedule_rejects_a_substituted_method(self):
        self.assertEqual(
            PREDICTOR_METHODS, (*PROCESS_METHODS, "warm", "alternating", "shuffled")
        )
        rows = {m: [_valid_row()] * WINDOWS for m in PREDICTOR_METHODS}
        lines = _session_lines(1, rows, methods=PREDICTOR_METHODS)
        observed = [
            m for _, m, _, _ in capture(lines, sessions=1, methods=PREDICTOR_METHODS)
        ]
        self.assertEqual(observed, list(PREDICTOR_METHODS))
        head = json.loads(lines[0])
        head[1] = "shuffled" if head[1] != "shuffled" else "warm"
        lines[0] = _process(*head)
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines, sessions=1, methods=PREDICTOR_METHODS))

    # Shuffled gets its own extra round tallying twenty seconds and forty valid rows, warm stays
    # INCONCLUSIVE from its quiet flag, and a short tail raises a schedule error.
    def test_shuffled_budget_and_invalid_warmup_arm_are_independent(self):
        rng = random.Random(20261227)
        lines = []
        for round_index in range(4):
            order = list(PREDICTOR_METHODS) if round_index < 3 else ["shuffled"]
            rng.shuffle(order)
            for method in order:
                seconds = 5 if method == "shuffled" else 6
                rows = [_valid_row(quiet=int(method != "warm")) for _ in range(WINDOWS)]
                lines.append(_process(1, method, seconds, rows))
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines[:-1], sessions=1, methods=PREDICTOR_METHODS))
        results = {
            m: (seconds, summary(m, rows))
            for _, m, seconds, rows in capture(
                lines, sessions=1, methods=PREDICTOR_METHODS
            )
        }
        self.assertEqual(results["warm"][1]["status"], "INCONCLUSIVE")
        self.assertEqual(results["alternating"][0], SECONDS)
        self.assertEqual(results["alternating"][1]["status"], "OK")
        self.assertEqual(results["shuffled"][0], 20)
        self.assertEqual(results["shuffled"][1]["valid"], 40)
        self.assertEqual(results["shuffled"][1]["status"], "OK")


class InterruptedVsClockOnlyTests(unittest.TestCase):
    """Quiet=0 is 'interrupted'; zeroed PMCs are legal only for the clock method."""

    # A cyclemeter row with quiet=0 but nonzero cycles and instructions is labelled interrupted so
    # the PMC trace remains available for diagnostics.
    def test_interrupted_row_has_real_counters(self):
        self.assertEqual(status("cyclemeter", [500, 1500.0, 3000.0, 0]), "interrupted")

    # A clock-method row with zeroed cycles and instructions stays valid because the clock path does
    # not populate PMCs.
    def test_clock_only_allows_zero_pmc_fields(self):
        self.assertEqual(status("clock", [500, 0.0, 0.0, 1]), "valid")

    # Any non-clock method with zeroed PMCs is flagged missing counters so silent counter failures
    # cannot masquerade as valid measurements.
    def test_non_clock_cannot_zero_pmc_fields(self):
        self.assertEqual(status("google", [500, 0.0, 0.0, 1]), "missing counters")


class CoverageBoundaryTests(unittest.TestCase):
    """The 90% coverage rule and the 24-clean minimum must both be enforced."""

    # Builds total rows then rewrites the first interrupted of them with quiet=0 and real counters
    # to simulate interruption without zeroing the PMCs.
    def _rows(self, total, interrupted):
        rows = [_valid_row(latency=1000 + i) for i in range(total)]
        for i in range(interrupted):
            rows[i] = [1000 + i, 1500.0, 3000.0, 0]
        return rows

    # On forty clock rows checks the latency median between positions twenty and twenty-one, the
    # nearest-rank p95 at index thirty-eight, MAD percent, and the suppressed cycles field.
    def test_spread_and_nearest_rank_on_even_count(self):
        result = summary("clock", [[i, 0, 0, 1] for i in range(1, 41)])
        self.assertEqual(result["latency_ns"], 20.5)
        self.assertEqual(result["latency_ns_p95"], 38)
        self.assertAlmostEqual(result["latency_ns_mad_pct"], 1000 / 20.5)
        self.assertIsNone(result["cycles"])

    # Twenty-seven clean rows out of thirty hit exactly ninety percent coverage and clear the floor
    # of twenty-four so the arm reports OK with valid=27.
    def test_exactly_ninety_percent_valid_is_ok(self):
        # 30 rows, 3 interrupted → 27 clean (90%) and ≥ 24: OK.
        info = summary("cyclemeter", self._rows(30, 3))
        self.assertEqual(info["status"], "OK")
        self.assertEqual(info["valid"], 27)

    # Twenty-six clean rows out of thirty are below ninety percent coverage even though above
    # twenty-four, so the arm must be reported INCONCLUSIVE.
    def test_just_below_ninety_percent_is_inconclusive(self):
        # 30 rows, 4 interrupted → 26 clean (86.7%): INCONCLUSIVE.
        info = summary("cyclemeter", self._rows(30, 4))
        self.assertEqual(info["status"], "INCONCLUSIVE")

    # Twenty-three clean rows at full coverage still miss the floor of twenty-four so the arm is
    # INCONCLUSIVE regardless of ratio.
    def test_below_minimum_valid_count_is_inconclusive(self):
        # 23 clean rows cannot satisfy the ≥24 floor even at 100% coverage.
        info = summary("cyclemeter", self._rows(23, 0))
        self.assertEqual(info["status"], "INCONCLUSIVE")


class PerfTwoEventsTests(unittest.TestCase):
    """perf stat must surface exactly cycles and instructions per window."""

    # Parses a well-formed perf stat block and checks both counts and the EVENTS tuple so the two
    # tracked events stay cycles and instructions.
    def test_parse_counts_returns_both_events(self):
        output = "12345;;cycles:u;1000;100.00;;\n67890;;instructions:u;1000;100.00;;\n"
        self.assertEqual(parse_counts(output), (12345, 67890))
        self.assertEqual(EVENTS, ("cycles", "instructions"))

    # A perf stat output missing the instructions line is rejected so a lost event cannot silently
    # produce a zero count.
    def test_missing_event_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_counts("12345;;cycles:u;1000;100.00;;\n")

    # Two cycles lines with no instructions line is rejected so a duplicated event cannot shadow a
    # missing one.
    def test_duplicate_event_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_counts("1;;cycles:u;1;100.00;;\n2;;cycles:u;1;100.00;;\n")

    # When any event reports less than full multiplex coverage both counts collapse to zero so
    # partially sampled windows are discarded downstream.
    def test_partial_coverage_returns_zero_pair(self):
        output = "12345;;cycles:u;1000;75.00;;\n67890;;instructions:u;1000;100.00;;\n"
        self.assertEqual(parse_counts(output), (0, 0))


class ProcessScatterDiagnosticTests(unittest.TestCase):
    """Process scatter: partition by the original 10-row process before filtering."""

    # Builds ten-row process chunks from the supplied cycles list and optional quiet mask so tests
    # can shape cross and within scatter deliberately.
    def _process_rows(self, cycles, quiet=None):
        quiet = quiet or [1] * len(cycles)
        return [[100 + i, c, 2 * c, q] for i, (c, q) in enumerate(zip(cycles, quiet))]

    # For the clock method both process scatter and within scatter MAD percents are suppressed
    # because that arm has no meaningful cycle counts.
    def test_clock_method_suppresses_both_mad_fields(self):
        rows = self._process_rows([0] * WINDOWS * 2)
        info = process_dispersion("clock", rows)
        self.assertEqual(info["process_count"], 2)
        self.assertIsNone(info["process_cycles_mad_pct"])
        self.assertIsNone(info["within_cycles_mad_pct"])

    # Send thirteen rows to a calculation requiring complete ten-sort processes and check that the
    # trailing partial process triggers an error.
    def test_partial_process_is_rejected(self):
        # One full process plus three stray rows must never be truncated silently.
        rows = self._process_rows([1000.0] * (WINDOWS + 3))
        with self.assertRaises(ValueError):
            process_dispersion("cyclemeter", rows)

    # One ten-row process has no neighbor so cross-process MAD is None while the within-process MAD
    # on constant cycles is zero.
    def test_single_process_omits_cross_process_mad(self):
        rows = self._process_rows([1000.0] * WINDOWS)
        info = process_dispersion("cyclemeter", rows)
        self.assertEqual(info["process_count"], 1)
        self.assertIsNone(info["process_cycles_mad_pct"])
        self.assertEqual(info["within_cycles_mad_pct"], 0.0)

    # Two processes with constant internal cycles but different medians of 1000 and 2000 yield a
    # cross-process MAD percent of 500 over 1500.
    def test_cross_process_mad_uses_per_process_medians(self):
        # Two processes with internal spread 0; medians 1000 and 2000.
        rows = self._process_rows([1000.0] * WINDOWS + [2000.0] * WINDOWS)
        info = process_dispersion("cyclemeter", rows)
        self.assertEqual(info["process_count"], 2)
        # MAD(1000,2000) = 500 over median 1500 → 33.333…%.
        self.assertAlmostEqual(info["process_cycles_mad_pct"], 100 * 500 / 1500)
        self.assertEqual(info["within_cycles_mad_pct"], 0.0)

    # Spreads one process's valid cycles around 100 and keeps the other flat at 200 so cross MAD is
    # 100/3 percent while within MAD takes the median of the per-process ratios at 2.5 percent.
    def test_within_mad_is_median_of_per_process_relative_mads(self):
        p1 = [90.0, 95.0, 100.0, 105.0, 110.0] + [0.0] * 5
        q1 = [1, 1, 1, 1, 1, 0, 0, 0, 0, 0]  # five valid, five interrupted
        p2 = [200.0] * WINDOWS
        q2 = [1] * WINDOWS
        rows = self._process_rows(p1 + p2, quiet=q1 + q2)
        info = process_dispersion("cyclemeter", rows)
        self.assertEqual(info["process_count"], 2)
        self.assertAlmostEqual(info["process_cycles_mad_pct"], 100 / 3)
        self.assertAlmostEqual(info["within_cycles_mad_pct"], 2.5)

    # A process with only one valid row and nine interrupted rows cannot yield a within-process MAD
    # so that field is None while process_count stays one.
    def test_within_mad_requires_two_valid_rows_per_process(self):
        singleton = [1000.0] + [0.0] * (WINDOWS - 1)
        quiet = [1] + [0] * (WINDOWS - 1)
        rows = self._process_rows(singleton, quiet=quiet)
        info = process_dispersion("cyclemeter", rows)
        self.assertEqual(info["process_count"], 1)
        self.assertIsNone(info["within_cycles_mad_pct"])

    # An all-zero middle process is dropped from the scatter so its neighbors stay distinct at
    # medians 100 and 300 and cannot be averaged into one bucket.
    def test_lost_process_cannot_merge_its_neighbors(self):
        rows = self._process_rows([100] * WINDOWS + [0] * WINDOWS + [300] * WINDOWS)
        info = process_dispersion("prepared", rows)
        self.assertEqual(info["process_count"], 2)
        self.assertAlmostEqual(info["process_cycles_mad_pct"], 50)
        self.assertEqual(info["within_cycles_mad_pct"], 0)


class BudgetAuditTests(unittest.TestCase):
    """capture() must reject reordered, missing, or surplus scheduled processes."""

    # Returns ten valid rows with distinct ascending latencies so tests can distinguish per-method
    # payloads after capture replays them.
    def _good_rows(self):
        return [_valid_row(latency=1000 + i) for i in range(WINDOWS)]

    # Builds one well-formed ten-row process per method in METHODS so tests can forge a complete
    # session quickly.
    def _all_methods(self):
        return {m: self._good_rows() for m in METHODS}

    # Replays the prepared schedule to confirm the extra prepared process appears after METHODS and
    # that dropping it raises a schedule error.
    def test_prepared_schedule_requires_the_extra_process(self):
        rows = {m: self._good_rows() for m in PREPARED_METHODS}
        lines = _session_lines(1, rows, methods=PREPARED_METHODS)
        recorded = list(capture(lines, sessions=1, methods=PREPARED_METHODS))
        self.assertEqual([m for _, m, _, _ in recorded], [*METHODS, "prepared"])
        incomplete = [line for line in lines if json.loads(line)[1] != "prepared"]
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(incomplete, sessions=1, methods=PREPARED_METHODS))

    # Mark four prepared rows interrupted and check that this method alone falls below coverage
    # while the control retains its own verdict.
    def test_prepared_coverage_does_not_borrow_valid_sorts_from_the_control(self):
        rng = random.Random(20261227)
        lines = []
        for turn in range(3):
            order = list(PREPARED_METHODS)
            rng.shuffle(order)
            for method in order:
                rows = self._good_rows()
                if method == "prepared" and turn == 1:
                    for row in rows[:4]:
                        row[3] = 0
                lines.append(_process(1, method, SECONDS / 3, rows))
        results = {
            m: summary(m, rows)
            for _, m, _, rows in capture(lines, sessions=1, methods=PREPARED_METHODS)
        }
        self.assertEqual(results["prepared"]["valid"], 26)
        self.assertEqual(results["prepared"]["status"], "INCONCLUSIVE")
        self.assertEqual(results["cyclemeter"]["status"], "OK")

    # Replaces the first process's tool name with the next method in METHODS so capture() rejects
    # the mismatched position against the seeded shuffle.
    def test_reordered_tool_name_is_rejected(self):
        session = 1
        rows = self._all_methods()
        lines = _session_lines(session, rows)
        # Swap the recorded tool name in the first process to force a mismatch.
        header = json.loads(lines[0])
        wrong = METHODS[(METHODS.index(header[1]) + 1) % len(METHODS)]
        lines[0] = _process(session, wrong, header[2], header[3])
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines))

    # Dropping the final method from a session's lines leaves capture() one process short of the
    # seeded schedule and must raise.
    def test_missing_process_is_rejected(self):
        lines = _session_lines(1, self._all_methods())[:-1]  # drop one method
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines))

    # Appending one extra process after the last valid session closes is rejected with an extra
    # process error so runaway tails cannot sneak into the report.
    def test_extra_process_after_stopping_condition_is_rejected(self):
        lines = []
        for session in range(1, SESSIONS + 1):
            lines.extend(_session_lines(session, self._all_methods()))
        lines.append(_process(SESSIONS, METHODS[0], 1.0, self._good_rows()))
        with self.assertRaisesRegex(ValueError, "extra process"):
            list(capture(lines))

    # Rewriting the first process with session+1 breaks the expected session number for that slot so
    # capture() rejects the stream.
    def test_wrong_session_number_is_rejected(self):
        lines = _session_lines(1, self._all_methods())
        header = json.loads(lines[0])
        lines[0] = _process(header[0] + 1, header[1], header[2], header[3])
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines))

    def test_repeat_first_replaces_session_one_wholesale(self):
        """repeat-1.jsonl fully supersedes session 1 while sessions 2..6 stay untouched."""

        original = {m: self._good_rows() for m in METHODS}
        repeat = {
            m: [_valid_row(latency=9000 + i) for i in range(WINDOWS)] for m in METHODS
        }
        with TemporaryDirectory() as tmp:
            host = Path(tmp)
            samples = []
            for n in range(1, SESSIONS + 1):
                samples.extend(_session_lines(n, original))
            (host / "samples.jsonl").write_text("\n".join(samples) + "\n")
            (host / "repeat-1.jsonl").write_text(
                "\n".join(_session_lines(1, repeat)) + "\n"
            )
            collected = list(measurements(host, repeat_first=True))
        seen = {n for n, *_ in collected}
        self.assertEqual(seen, set(range(1, SESSIONS + 1)))
        self.assertEqual(len(collected), SESSIONS * len(METHODS))
        first = [rows for n, _, _, rows in collected if n == 1]
        later = [rows for n, _, _, rows in collected if n > 1]
        self.assertEqual(first, [repeat[m] for m in METHODS])
        self.assertEqual(later, [self._good_rows()] * (5 * len(METHODS)))

    def test_repeat_first_audits_discarded_session_one(self):
        """Discarded session 1 must still pass schedule and row-format audits."""

        bad = {m: self._good_rows() for m in METHODS}
        tainted = bad[METHODS[0]]
        tainted[-1] = [1.0, 0.0, 0.0, 2]  # quiet flag outside {0, 1}
        with TemporaryDirectory() as tmp:
            host = Path(tmp)
            lines = list(_session_lines(1, bad))
            for n in range(2, SESSIONS + 1):
                lines.extend(_session_lines(n, {m: self._good_rows() for m in METHODS}))
            (host / "samples.jsonl").write_text("\n".join(lines) + "\n")
            (host / "repeat-1.jsonl").write_text(
                "\n".join(_session_lines(1, {m: self._good_rows() for m in METHODS}))
                + "\n"
            )
            with self.assertRaisesRegex(ValueError, "invalid sample"):
                list(measurements(host, repeat_first=True))

    def test_partial_repeat_first_file_is_rejected(self):
        """A repeat-1.jsonl missing any scheduled method cannot substitute session 1."""

        with TemporaryDirectory() as tmp:
            host = Path(tmp)
            samples = []
            for n in range(1, SESSIONS + 1):
                samples.extend(
                    _session_lines(n, {m: self._good_rows() for m in METHODS})
                )
            (host / "samples.jsonl").write_text("\n".join(samples) + "\n")
            partial = _session_lines(1, {m: self._good_rows() for m in METHODS})[:-1]
            (host / "repeat-1.jsonl").write_text("\n".join(partial) + "\n")
            with self.assertRaisesRegex(ValueError, "scheduled process"):
                list(measurements(host, repeat_first=True))


class ReportCsvIntegrationTests(unittest.TestCase):
    """End-to-end: report() must persist first-ten rows unaltered and in order."""

    # Zeroing the deferred arm's cycles for session one across both hosts records two INCONCLUSIVE
    # deferred rows in processes.csv with process_count 0 and a blank cross MAD.
    def test_process_report_preserves_inconclusive_for_a_lost_deferred_process(self):
        lines = []
        for session in range(1, SESSIONS + 1):
            rows = {m: [_valid_row()] * WINDOWS for m in PROCESS_METHODS}
            if session == 1:
                rows["deferred"] = [_valid_row(cycles=0)] * WINDOWS
            lines.extend(_session_lines(session, rows, methods=PROCESS_METHODS))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for host in ("amd", "intel"):
                (root / host).mkdir()
                (root / host / "samples.jsonl").write_text("\n".join(lines))
            report(root, root, methods=PROCESS_METHODS)
            with (root / "processes.csv").open() as stream:
                lost = [
                    r
                    for r in csv.DictReader(stream)
                    if r["tool"] == "deferred" and r["session"] == "1"
                ]
        self.assertEqual(len(lost), 2)
        for row in lost:
            self.assertEqual(row["status"], "INCONCLUSIVE")
            self.assertEqual(row["process_count"], "0")
            self.assertEqual(row["process_cycles_mad_pct"], "")

    # Injecting a missing-counters row at index two of session one's cyclemeter process for both
    # hosts yields two flagged first-ten rows while preserving the full ten-row ordering.
    def test_first_ten_csv_preserves_index_two_flag(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            target = Path(tmp) / "out"
            for host in ("amd", "intel"):
                host_dir = root / host
                host_dir.mkdir(parents=True)
                lines = []
                for session in range(1, SESSIONS + 1):
                    rows_by_method = {
                        m: [_valid_row(latency=1000 + i) for i in range(WINDOWS)]
                        for m in METHODS
                    }
                    # Only the first session's rows feed first-ten.csv.
                    if session == 1:
                        rows_by_method["cyclemeter"][2] = [142, 0.0, 9000.0, 1]
                    lines.extend(_session_lines(session, rows_by_method))
                (host_dir / "samples.jsonl").write_text("\n".join(lines) + "\n")
            report(root, target)
            with (target / "first-ten.csv").open() as fh:
                rows = list(csv.DictReader(fh))
        flagged = [r for r in rows if r["tool"] == "cyclemeter" and r["run"] == "3"]
        self.assertEqual(len(rows), 2 * len(METHODS) * 10)
        self.assertEqual(len(flagged), 2)
        sample = [r for r in rows if r["host"] == "intel" and r["tool"] == "cyclemeter"]
        self.assertEqual(
            [int(r["latency_ns"]) for r in sample],
            [1000, 1001, 142, *range(1003, 1010)],
        )
        for r in flagged:
            self.assertEqual(r["status"], "missing counters")
            self.assertEqual(r["cycles"], "")


if __name__ == "__main__":
    unittest.main()
