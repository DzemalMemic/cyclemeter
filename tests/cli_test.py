"""Deterministic tests for the Cyclemeter CLI comparison and report workflow."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import cyclemeter_cli
from compare_reports import median_interval
from compare_reports_test import region


class ComparisonWorkflowTest(unittest.TestCase):
    def run_comparison(self, candidate_cycles, *, max_pairs=24, aa_changes=None):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "comparison"

            def collect_pair(options, commands, pair, *, object_pairs_hook):
                paths = {}
                for side, command in commands.items():
                    cycles = 1000
                    if command == ["candidate"]:
                        cycles = candidate_cycles[pair - 1]
                    if options.output.name == "aa" and side == "after" and aa_changes:
                        cycles = aa_changes[pair - 1]
                    sample = region("work", instructions=1000, cycles=cycles)
                    report = {
                        "environment": {"counter_access": "user_space"},
                        "run": {"side": side, "pair": pair, "executable_sha256": command[0]},
                        "regions": [sample],
                    }
                    paths[side] = options.output / f"{pair}-{side}.json"
                    paths[side].write_text(json.dumps(report), encoding="utf-8")
                return paths

            with patch.object(cyclemeter_cli, "resolve_cpu", return_value=2), \
                 patch.object(cyclemeter_cli, "collect_pair", side_effect=collect_pair), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                status = cyclemeter_cli.main(["compare", "baseline", "candidate", "--output", str(output),
                                              "--max-cycles-increase", "1%", "--max-pairs", str(max_pairs)])
            summary = cyclemeter_cli.read_summary(output / "summary.json")
            saved_pairs = len(list((output / "ab").glob("*-before.json")))
            self.assertTrue((output / "report.html").is_file())
            return status, summary, saved_pairs

    def test_equal_builds_stop_after_twelve_pairs(self):
        status, summary, pairs = self.run_comparison([1000] * 24)
        self.assertEqual((status, summary["phase"], pairs), (0, "A/B", 12))

    def test_unclear_first_check_continues_to_confirm_regression(self):
        cycles = [1000] * 4 + [1020] * 20
        status, summary, pairs = self.run_comparison(cycles)
        self.assertEqual((status, pairs), (1, 24))
        self.assertEqual(summary["checkpoints"], [{"pairs": 12, "status": 3}, {"pairs": 24, "status": 1}])

    def test_unclear_final_check_preserves_inconclusive(self):
        status, summary, pairs = self.run_comparison([1000, 1020] * 12)
        self.assertEqual((status, summary["status"], pairs), (3, 3, 24))

    def test_noisy_aa_withholds_candidate(self):
        status, summary, pairs = self.run_comparison([], aa_changes=[980, 1020] * 12)
        self.assertEqual((status, summary["phase"], pairs), (3, "A/A", 0))

    def test_missing_cycles_withholds_verdict(self):
        status, summary, pairs = self.run_comparison([None] * 12)
        self.assertEqual((status, summary["status"], pairs), (2, 2, 12))
        self.assertTrue(any("cycles has 0 samples" in detail for detail in summary["problems"]))


class IntervalTest(unittest.TestCase):
    def test_corrected_sign_interval_uses_wider_binomial_ranks(self):
        values = list(range(24))
        self.assertEqual(median_interval(values), (6, 11.5, 17))
        self.assertEqual(median_interval(values, comparisons=8), (4, 11.5, 19))
        with self.assertRaisesRegex(ValueError, "too few pairs"):
            median_interval(values[:6], comparisons=8)

    def test_aa_rejects_intervals_outside_either_tolerance(self):
        for low, median, high in ((0.06, 0.07, 0.08), (-0.08, -0.07, -0.06), (-0.06, 0, 0.01)):
            with self.subTest(low=low, high=high):
                row = dict(metric="cycles", low=low, median=median, high=high, limit=0.05)
                self.assertEqual(cyclemeter_cli.verdict([row], calibration=True), 3)

    def test_cycle_precision_does_not_erase_confirmed_instructions_regression(self):
        cycles = dict(metric="cycles", low=0.06, median=0.08, high=0.12, limit=0.05)
        instructions = dict(metric="instructions", low=1.1, median=1.2, high=1.3, limit=1.0)
        self.assertEqual(cyclemeter_cli.verdict([cycles], precision=0.01), 3)
        self.assertEqual(cyclemeter_cli.verdict([cycles, instructions], precision=0.01), 1)


class ReportTest(unittest.TestCase):
    def test_history_escapes_region_label_and_problem(self):
        row = dict(region="<img src=x onerror=alert(9)>", metric="cycles",
                   low=0.01, median=0.03, high=0.06, limit=0.05)
        first = dict(started="<script>date</script>", pairs=12, status=3, rows=[row], problems=[])
        second = dict(started="tomorrow", pairs=7, status=2, rows=[], problems=["<svg onload=alert(7)>"])
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "history.html"
            cyclemeter_cli.write_report(report, [first, second])
            content = report.read_text(encoding="utf-8")
        self.assertIn("INCONCLUSIVE", content)
        self.assertIn("NOT COMPARABLE", content)
        self.assertIn("&lt;img", content)
        self.assertIn("&lt;script&gt;date&lt;/script&gt;", content)
        self.assertIn("&lt;svg", content)
        self.assertNotIn("<img", content)
        self.assertNotIn("<script", content)
        self.assertNotIn("<svg", content)


if __name__ == "__main__":
    unittest.main()
