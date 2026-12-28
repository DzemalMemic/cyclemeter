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
import run_pairs
from compare_reports import median_interval
from compare_reports_test import region


# Groups unit tests for select_stable_cpu covering tiebreak order topology awareness window coverage
# and allowed-set enforcement to lock in deterministic CPU picking.
class StableCpuSelectionTest(unittest.TestCase):
    # Confirms select_stable_cpu picks the candidate whose SMT family keeps its worst per-window
    # load lowest so a transient spike on one CPU does not dominate selection.
    def test_minimises_worst_family_sum_across_windows(self):
        # family {0,4}: window1=90, window2=10 -> worst 90; family {2,6}: 10, 55 -> worst 55.
        windows = [{0: 10, 4: 80, 2: 5, 6: 5}, {0: 5, 4: 5, 2: 5, 6: 50}]
        siblings = {0: {4}, 2: {6}, 4: {0}, 6: {2}}
        self.assertEqual(run_pairs.select_stable_cpu({0, 2}, windows, siblings), 2)

    # Validates the tiebreaker chain where equal worst sums fall back to family mean then self mean
    # then lowest CPU id so selection stays deterministic under ties.
    def test_tiebreak_order_family_mean_then_self_then_id(self):
        # Equal worst sums (30) across both families; mean family ties too.
        # Self means: cpu0=(20+10)/2=15, cpu1=(10+20)/2=15 -> lowest id (0) wins.
        windows = [{0: 20, 4: 10, 1: 10, 5: 20}, {0: 10, 4: 20, 1: 20, 5: 10}]
        siblings = {0: {4}, 1: {5}, 4: {0}, 5: {1}}
        self.assertEqual(run_pairs.select_stable_cpu({0, 1}, windows, siblings), 0)

    # Checks that when scores tie a CPU with a known sibling set beats one whose siblings are None
    # so unknown topology never looks better than measured topology.
    def test_prefers_known_topology_over_unknown_on_tie(self):
        windows = [{0: 5, 1: 5}]
        # cpu 1 has unknown siblings (None); cpu 0 has a known empty sibling set.
        self.assertEqual(
            run_pairs.select_stable_cpu({0, 1}, windows, {0: set(), 1: None}), 0
        )

    # Ensures select_stable_cpu excludes CPUs absent from any sampling window and raises when no
    # allowed CPU satisfies the coverage requirement.
    def test_requires_data_in_every_window(self):
        windows = [{0: 5, 1: 10}, {1: 10}]  # cpu 0 missing in window 2
        self.assertEqual(
            run_pairs.select_stable_cpu({0, 1}, windows, {0: set(), 1: set()}), 1
        )
        with self.assertRaises(ValueError):
            run_pairs.select_stable_cpu({0}, windows, {0: set(), 1: set()})

    # Restrict the candidate set and give a disallowed CPU the lowest load to check that the result
    # respects the caller's affinity mask.
    def test_never_selects_disallowed_even_if_quieter(self):
        windows = [{0: 0, 1: 90, 2: 95}]  # cpu 0 would be best but is disallowed
        self.assertEqual(
            run_pairs.select_stable_cpu({1, 2}, windows, {1: set(), 2: set()}), 1
        )


# Groups tests for detection_floor to document when it reports no bound and how the returned
# percentage-point threshold scales with comparison count.
class DetectionFloorTest(unittest.TestCase):
    # Verifies detection_floor returns None on an all-zero sample because a flat signal offers no
    # statistical floor to compute.
    def test_flat_sample_has_no_floor(self):
        self.assertIsNone(cyclemeter_cli.detection_floor([0.0] * 24, 1))

    # Verifies detection_floor returns None when the sample has fewer entries than its minimum
    # requirement so tiny samples never produce a false floor.
    def test_insufficient_sample_has_no_floor(self):
        self.assertIsNone(cyclemeter_cli.detection_floor([0.01, -0.01, 0.0], 1))

    # Verifies detection_floor rejects samples containing non-finite values like infinity because an
    # unbounded input cannot yield a trustworthy floor.
    def test_unbounded_sample_has_no_floor(self):
        bad = [0.0, 0.01, float("inf"), 0.02, -0.01, 0.0, 0.01, -0.02] * 3
        self.assertIsNone(cyclemeter_cli.detection_floor(bad, 1))

    # Confirms the floor is a nonnegative percentage-point bound from the worst tail and that
    # Bonferroni correction for eight comparisons never lowers that bound.
    def test_floor_is_nonnegative_percentage_points_worst_direction(self):
        values = [x * 0.001 for x in (-5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5, 6, 7, 8)]
        floor = cyclemeter_cli.detection_floor(values, 1)
        self.assertIsNotNone(floor)
        self.assertAlmostEqual(floor, 0.007)
        # Bonferroni-corrected multi-comparison must not make detection easier.
        self.assertGreaterEqual(cyclemeter_cli.detection_floor(values, 8), floor)

    # Documents that an A/A interval whose width fits the limit but whose bounds exclude zero yields
    # inconclusive status 3 under calibration mode while plain mode passes.
    def test_biased_aa_within_limit_but_excluding_zero_reports_three(self):
        row = dict(metric="cycles", low=0.003, median=0.004, high=0.005, limit=1)
        self.assertEqual(cyclemeter_cli.verdict([row], calibration=True), 3)
        self.assertEqual(cyclemeter_cli.verdict([row]), 0)


# Groups diagnostic helper tests covering advisory noise flags coverage-aware miss rates and paired
# miss diagnostics.
class DiagnosticTest(unittest.TestCase):
    # Confirms noise_flags returns no flags on empty input and that preflight mode surfaces one
    # extra advisory beyond the regular flag set for the same noise sample.
    def test_noise_flags_are_advisory(self):
        self.assertEqual(cyclemeter_cli.noise_flags({}), [])
        noise = dict(
            cpu_busy_percent=90, smt_busy_percent=11, frequency_change_percent=5
        )
        self.assertEqual(len(cyclemeter_cli.noise_flags(noise, preflight=True)), 3)
        self.assertEqual(len(cyclemeter_cli.noise_flags(noise)), 2)

    # Shows miss_rates emits per-event percentages only when sample counts match the eligible
    # denominator and the reference counter has a positive mean.
    def test_miss_rates_require_matching_coverage_and_positive_denominator(self):
        events = {
            key: dict(samples=10, mean=value)
            for key, value in [
                ("cache_misses", 3),
                ("cache_references", 100),
                ("branches", 10),
                ("branch_misses", 2),
            ]
        }
        sample = dict(events=events, counter_eligible_samples=10)
        self.assertEqual(
            cyclemeter_cli.miss_rates(sample), {"cache_misses": 3, "branch_misses": 20}
        )
        events["branches"]["mean"] = 0
        events["cache_misses"]["samples"] = 9
        self.assertEqual(cyclemeter_cli.miss_rates(sample), {})


    # Pair adjacent before/after observations. The branch-rate changes are 1, 20 and 2 percentage
    # points, so the median change is 2. Omit cache misses because the final pair is incomplete.
    def test_miss_diagnostics_use_paired_changes_and_drop_incomplete_metrics(self):
        observations = [
            {"tick": {"branch_misses": branch, "cache_misses": cache}}
            for branch, cache in [(1, 4), (2, 5), (10, 7), (30, 8), (40, 10), (42, 12)]
        ]
        del observations[-1]["tick"]["cache_misses"]
        self.assertEqual(
            cyclemeter_cli.miss_diagnostics(observations, {"tick"}),
            ["tick · branch_misses median rate 10.0000% to 30.0000% (paired median +2.0000 pp)"],
        )


# Groups end-to-end CLI tests driving cyclemeter_cli.main through compare against stubbed collectors
# to confirm phase transitions checkpoint cadence and verdict handling.
class ComparisonWorkflowTest(unittest.TestCase):
    # Helper that runs the compare workflow with mocked pair collection returning the overall status
    # the parsed summary and the saved before-report count.
    def run_comparison(self, candidate_cycles, *, max_pairs=24, aa_changes=None):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "comparison"

            # Mock replacement for collect_pair that writes synthetic before and after JSON reports
            # choosing cycle counts per side per pair so each test drives a specific scenario.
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

    # Confirms an identical baseline and candidate pass at the first checkpoint after twelve pairs
    # so matched builds stop early with status 0.
    def test_equal_builds_stop_after_twelve_pairs(self):
        status, summary, pairs = self.run_comparison([1000] * 24)
        self.assertEqual((status, summary["phase"], pairs), (0, "A/B", 12))

    # Confirms an inconclusive first checkpoint continues to the full twenty-four pairs and then
    # declares a regression once the extra pairs confirm the trend.
    def test_unclear_first_check_continues_to_confirm_regression(self):
        cycles = [1000] * 4 + [1020] * 20
        status, summary, pairs = self.run_comparison(cycles)
        self.assertEqual((status, pairs), (1, 24))
        self.assertEqual(summary["checkpoints"], [{"pairs": 12, "status": 3}, {"pairs": 24, "status": 1}])

    # Keep status 3 when the final checkpoint interval still straddles the limit so uncertainty is
    # visible to the caller.
    def test_unclear_final_check_preserves_inconclusive(self):
        status, summary, pairs = self.run_comparison([1000, 1020] * 12)
        self.assertEqual((status, summary["status"], pairs), (3, 3, 24))

    # Confirms a noisy A/A phase aborts before collecting any A/B pair and reports phase A/A with
    # status 3 so the candidate is withheld.
    def test_noisy_aa_withholds_candidate(self):
        status, summary, pairs = self.run_comparison([], aa_changes=[980, 1020] * 12)
        self.assertEqual((status, summary["phase"], pairs), (3, "A/A", 0))

    # Confirms that a small but consistent A/A bias through all twenty-four pairs still withholds
    # the candidate and records the full A/A phase span.
    def test_consistent_small_aa_bias_withholds_candidate_after_all_checks(self):
        status, summary, pairs = self.run_comparison([1000] * 24, aa_changes=[1001] * 24)
        self.assertEqual((status, summary["phase"], summary["pairs"], pairs), (3, "A/A", 24, 0))

    # Omit cycle readings and check for status 2 plus a zero-sample diagnostic to explain the
    # missing evidence.
    def test_missing_cycles_withholds_verdict(self):
        status, summary, pairs = self.run_comparison([None] * 12)
        self.assertEqual((status, summary["status"], pairs), (2, 2, 12))
        self.assertTrue(any("cycles has 0 samples" in detail for detail in summary["problems"]))


# Check sign-test ranks, A/A tolerances and the priority of a confirmed instruction regression when
# cycle precision is insufficient.
class IntervalTest(unittest.TestCase):
    # Confirms median_interval widens the rank window when Bonferroni comparisons increase and
    # raises when the sample is too small for the requested correction.
    def test_corrected_sign_interval_uses_wider_binomial_ranks(self):
        values = list(range(24))
        self.assertEqual(median_interval(values), (6, 11.5, 17))
        self.assertEqual(median_interval(values, comparisons=8), (4, 11.5, 19))
        with self.assertRaisesRegex(ValueError, "too few pairs"):
            median_interval(values[:6], comparisons=8)

    # Expect an inconclusive A/A verdict if either endpoint exceeds the tolerance band, even when
    # the interval still contains zero.
    def test_aa_rejects_intervals_outside_either_tolerance(self):
        for low, median, high in ((0.06, 0.07, 0.08), (-0.08, -0.07, -0.06), (-0.06, 0, 0.01)):
            with self.subTest(low=low, high=high):
                row = dict(metric="cycles", low=low, median=median, high=high, limit=0.05)
                self.assertEqual(cyclemeter_cli.verdict([row], calibration=True), 3)

    # Confirms that even when cycle precision would swallow a cycles row an independent confirmed
    # instructions regression still returns status 1.
    def test_cycle_precision_does_not_erase_confirmed_instructions_regression(self):
        cycles = dict(metric="cycles", low=0.06, median=0.08, high=0.12, limit=0.05)
        instructions = dict(metric="instructions", low=1.1, median=1.2, high=1.3, limit=1.0)
        self.assertEqual(cyclemeter_cli.verdict([cycles], precision=0.01), 3)
        self.assertEqual(cyclemeter_cli.verdict([cycles, instructions], precision=0.01), 1)


# Groups tests for write_report HTML output focusing on escaping of untrusted region labels and
# problem strings.
class ReportTest(unittest.TestCase):
    # Confirms write_report escapes HTML in region labels start timestamps and problem strings and
    # still shows INCONCLUSIVE and NOT COMPARABLE verdict labels.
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
