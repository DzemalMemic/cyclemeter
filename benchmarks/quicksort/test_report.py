"""Regression tests for the QuickSort benchmark audit pipeline.

Each case feeds small synthetic fixtures through the production helpers and
asserts observable outputs. Random seeds mirror ``study.py`` so the per-session
shuffles stay deterministic.
"""

import csv
import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from report import capture, measurements, report, status, summary
from study import METHODS, SECONDS, SESSIONS, WINDOWS
from perf_windows import EVENTS, parse_counts


def _process(session, tool, seconds, rows):
    """Encode one scheduled process as a JSONL line."""
    return json.dumps([session, tool, seconds, rows], allow_nan=False)


def _valid_row(latency=1000, cycles=3000.0, instructions=6000.0, quiet=1):
    return [latency, cycles, instructions, quiet]


def _session_lines(session, rows_by_method, seconds=SECONDS + 0.1):
    """Emit each method's process once in the shuffle order used by capture()."""
    rng = random.Random(20261226 + session)
    order = list(METHODS)
    rng.shuffle(order)
    return [_process(session, m, seconds, rows_by_method[m]) for m in order]


class InterruptedVsClockOnlyTests(unittest.TestCase):
    """Quiet=0 is 'interrupted'; zeroed PMCs are legal only for the clock method."""

    def test_interrupted_row_has_real_counters(self):
        self.assertEqual(status("cyclemeter", [500, 1500.0, 3000.0, 0]), "interrupted")

    def test_clock_only_allows_zero_pmc_fields(self):
        self.assertEqual(status("clock", [500, 0.0, 0.0, 1]), "valid")

    def test_non_clock_cannot_zero_pmc_fields(self):
        self.assertEqual(status("google", [500, 0.0, 0.0, 1]), "missing counters")


class CoverageBoundaryTests(unittest.TestCase):
    """The 90% coverage rule and the 24-clean minimum must both be enforced."""

    def _rows(self, total, interrupted):
        rows = [_valid_row(latency=1000 + i) for i in range(total)]
        for i in range(interrupted):
            rows[i] = [1000 + i, 1500.0, 3000.0, 0]
        return rows

    def test_spread_and_nearest_rank_on_even_count(self):
        result = summary("clock", [[i, 0, 0, 1] for i in range(1, 41)])
        self.assertEqual(result["latency_ns"], 20.5)
        self.assertEqual(result["latency_ns_p95"], 38)
        self.assertAlmostEqual(result["latency_ns_mad_pct"], 1000 / 20.5)
        self.assertIsNone(result["cycles"])

    def test_exactly_ninety_percent_valid_is_ok(self):
        # 30 rows, 3 interrupted → 27 clean (90%) and ≥ 24: OK.
        info = summary("cyclemeter", self._rows(30, 3))
        self.assertEqual(info["status"], "OK")
        self.assertEqual(info["valid"], 27)

    def test_just_below_ninety_percent_is_inconclusive(self):
        # 30 rows, 4 interrupted → 26 clean (86.7%): INCONCLUSIVE.
        info = summary("cyclemeter", self._rows(30, 4))
        self.assertEqual(info["status"], "INCONCLUSIVE")

    def test_below_minimum_valid_count_is_inconclusive(self):
        # 23 clean rows cannot satisfy the ≥24 floor even at 100% coverage.
        info = summary("cyclemeter", self._rows(23, 0))
        self.assertEqual(info["status"], "INCONCLUSIVE")


class PerfTwoEventsTests(unittest.TestCase):
    """perf stat must surface exactly cycles and instructions per window."""

    def test_parse_counts_returns_both_events(self):
        output = "12345;;cycles:u;1000;100.00;;\n67890;;instructions:u;1000;100.00;;\n"
        self.assertEqual(parse_counts(output), (12345, 67890))
        self.assertEqual(EVENTS, ("cycles", "instructions"))

    def test_missing_event_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_counts("12345;;cycles:u;1000;100.00;;\n")

    def test_duplicate_event_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_counts("1;;cycles:u;1;100.00;;\n2;;cycles:u;1;100.00;;\n")

    def test_partial_coverage_returns_zero_pair(self):
        output = "12345;;cycles:u;1000;75.00;;\n67890;;instructions:u;1000;100.00;;\n"
        self.assertEqual(parse_counts(output), (0, 0))


class BudgetAuditTests(unittest.TestCase):
    """capture() must reject reordered, missing, or surplus scheduled processes."""

    def _good_rows(self):
        return [_valid_row(latency=1000 + i) for i in range(WINDOWS)]

    def _all_methods(self):
        return {m: self._good_rows() for m in METHODS}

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

    def test_missing_process_is_rejected(self):
        lines = _session_lines(1, self._all_methods())[:-1]  # drop one method
        with self.assertRaisesRegex(ValueError, "scheduled process"):
            list(capture(lines))

    def test_extra_process_after_stopping_condition_is_rejected(self):
        lines = []
        for session in range(1, SESSIONS + 1):
            lines.extend(_session_lines(session, self._all_methods()))
        lines.append(_process(SESSIONS, METHODS[0], 1.0, self._good_rows()))
        with self.assertRaisesRegex(ValueError, "extra process"):
            list(capture(lines))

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
