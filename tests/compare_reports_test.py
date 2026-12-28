"""Tests of tools/compare_reports.py. Run with: python3 tests/compare_reports_test.py"""

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = pathlib.Path(__file__).resolve().parents[1] / "tools" / "compare_reports.py"
specification = importlib.util.spec_from_file_location("compare_reports", TOOL)
compare_reports = importlib.util.module_from_spec(specification)
specification.loader.exec_module(compare_reports)


def region(name, instructions=None, cycles=None):
    """A region as write_json_report() emits it; None leaves a quantity unmeasured."""
    events = {}
    if instructions is not None:
        events["instructions"] = {"samples": 100, "minimum": instructions, "mean": instructions, "maximum": instructions}
    measured_cycles = {"samples": 0, "minimum": 0, "mean": 0, "median": 0, "p90": 0, "p99": 0, "maximum": 0}
    if cycles is not None:
        measured_cycles = dict(measured_cycles, samples=100, minimum=cycles, mean=cycles, median=cycles, maximum=cycles)
    return {"name": name, "interrupted_samples": 0, "cycles": measured_cycles, "events": events}


# Groups end-to-end tests of compare_reports covering input validation guard options report
# formatting repeated pairs and runner integration.
class CompareReportsTest(unittest.TestCase):
    # Creates a fresh temporary directory for each test and registers cleanup so report files never
    # leak between cases.
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    # Writes a JSON report file containing the given regions and environment to the temp directory
    # and returns its absolute path as a string.
    def write_report(self, file_name, regions, environment):
        path = pathlib.Path(self.directory.name) / file_name
        path.write_text(json.dumps({"environment": environment, "regions": regions}), encoding="utf-8")
        return str(path)

    # Writes baseline and candidate reports with optional environments then invokes
    # compare_reports.main with extra options capturing combined stdout and stderr.
    def run_tool(self, baseline_regions, candidate_regions, *options, baseline_environment=None, candidate_environment=None):
        baseline = self.write_report("baseline.json", baseline_regions, baseline_environment or {})
        candidate = self.write_report("candidate.json", candidate_regions, candidate_environment or {})
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = compare_reports.main([baseline, candidate, *options])
        return status, output.getvalue()

    # Write before and after reports for each candidate. Pass the first pair positionally to
    # compare_reports.main and introduce each later pair with --pair.
    def run_pairs(self, candidates, *options, environments=None):
        args = []
        for index, candidate in enumerate(candidates):
            environment = environments[index] if environments else {}
            original = dict(region("parse", 1000, 400), counter_eligible_samples=100)
            before = self.write_report(f"before-{index}.json", [original], environment)
            updated = {"counter_eligible_samples": 100, **candidate}
            after = self.write_report(f"after-{index}.json", [updated], environment)
            if index:
                args.append("--pair")
            args.extend([before, after])
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = compare_reports.main([*args, *options])
        return status, output.getvalue()

    # Rejects report inputs where a numeric counter statistic like instructions mean or cycles
    # median arrives as a boolean producing status 2 with a diagnostic naming the field.
    def test_boolean_counter_statistics_are_rejected(self):
        original = region("parse", 1000, 400)
        for event, statistic in (("instructions", "mean"), ("cycles", "median")):
            with self.subTest(event=event, statistic=statistic):
                updated = region("parse", 1000, 400)
                summary = updated["cycles"] if event == "cycles" else updated["events"][event]
                summary[statistic] = True
                status, output = self.run_tool([original], [updated])
                self.assertEqual(status, 2)
                self.assertIn(f"invalid {event} {statistic}", output)

    # Rejects a candidate report whose cycles object repeats the median key reporting a duplicate
    # JSON key error with exit status 2.
    def test_duplicate_cycle_median_key_is_rejected(self):
        sample = region("parse", 1000, 400)
        baseline = self.write_report("baseline.json", [sample], {})
        candidate = pathlib.Path(self.write_report("candidate.json", [sample], {}))
        report = candidate.read_text(encoding="utf-8")
        original = '"median": 400,'
        self.assertIn(original, report)
        candidate.write_text(report.replace(original, f"{original} {original}", 1), encoding="utf-8")

        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = compare_reports.main([baseline, str(candidate)])
        self.assertEqual(status, 2)
        self.assertIn("duplicate JSON key 'median'", output.getvalue())

    # Include a single spike in twelve pairs and check that the sign-test interval still yields the
    # expected verdict.
    def test_repeated_pairs_use_the_interval_instead_of_one_outlier(self):
        stable = region("parse", 1010, 400)
        spike = region("parse", 2000, 1000)
        status, output = self.run_pairs([stable] * 11 + [spike])
        self.assertEqual(status, 0)
        self.assertIn("OK", output)
        self.assertEqual(compare_reports.median_interval(list(range(12))), (2, 5.5, 9))

    # Confirms that when repeated-pair intervals straddle the allowed limit the overall status is
    # inconclusive and the printed interval shows the straddling bounds.
    def test_repeated_pairs_crossing_the_limit_are_inconclusive(self):
        candidates = [region("parse", 1000, 400)] * 3 + [region("parse", 1020, 400)] * 3
        status, output = self.run_pairs(candidates)
        self.assertEqual(status, 3)
        self.assertIn("INCONCLUSIVE", output)
        self.assertIn("[+0.000%, +2.000%]", output)

    # Confirms a confirmed cycle regression dominates an uncertain cycle interval producing status 1
    # REGRESSION in the normal mode while --report-only still exits 0.
    def test_confirmed_regression_takes_priority_over_uncertain_cycles(self):
        candidates = [region("parse", 1020, 400)] * 3 + [region("parse", 1020, 450)] * 3
        status, output = self.run_pairs(candidates)
        self.assertEqual(status, 1)
        self.assertIn("REGRESSION", output)
        self.assertIn("INCONCLUSIVE", output)
        self.assertEqual(self.run_pairs(candidates, "--report-only")[0], 0)

    # Rejects repeated pairs when the counter backend changes across pairs when a required region or
    # metric disappears or when fewer pairs are supplied than required.
    def test_repeated_pairs_reject_backend_change_or_missing_data(self):
        candidates = [region("parse", 1000, 400)] * 6
        environments = [{"counter_access": "system_call"}] * 5 + [{"counter_access": "user_space"}]
        status, output = self.run_pairs(candidates, environments=environments)
        self.assertEqual(status, 2)
        self.assertIn("counter_access", output)
        for bad in (region("other", 1000, 400), region("parse", 1000, None),
                    dict(region("parse", 1000, 400), counter_eligible_samples=200)):
            self.assertEqual(self.run_pairs(candidates[:-1] + [bad], "--min-counter-coverage", "99")[0], 2)
        self.assertEqual(self.run_pairs(candidates[:5])[0], 2)

    # Verifies --require-stable rejects noisy insufficient incomplete or missing quality labels and
    # that any non-positive or boolean operations_per_sample fails validation in both reports.
    def test_batch_and_quality_guards(self):
        sample = dict(region("parse", 1000, 400), quality="stable")
        self.assertEqual(self.run_tool([sample], [sample], "--require-stable")[0], 0)
        for quality in ("noisy", "insufficient", "incomplete", None):
            other = dict(sample, quality=quality)
            self.assertEqual(self.run_tool([sample], [other], "--require-stable")[0], 2)
            self.assertEqual(self.run_tool([sample], [other])[0], 0)
        for size in (0, 2, True, -1):
            self.assertEqual(self.run_tool([sample], [dict(sample, operations_per_sample=size)])[0], 2)
        mixed = dict(sample, operations_per_sample=0)
        self.assertEqual(self.run_tool([mixed], [mixed])[0], 2)

    # Confirms guard thresholds are inclusive and that missing nonfinite or over-limit noise fields
    # on either side trigger rejection via evaluate_pair.
    def test_guard_limits_are_inclusive_and_require_evidence_on_both_sides(self):
        options = compare_reports.parse_arguments(["a", "b", "--max-interrupts", "10", "--max-frequency-change", "1"])
        sample = region("parse", 1000, 400)
        noise = dict(interrupts=10, frequency_change_percent=1)
        report = dict(regions=[sample], run=dict(noise=noise))
        self.assertFalse(compare_reports.evaluate_pair(report, report, options)[1])
        for changes in (dict(interrupts=11), dict(interrupts=None), dict(frequency_change_percent=1.1),
                        dict(frequency_change_percent=None), dict(frequency_change_percent=float("nan"))):
            other = dict(report, run=dict(noise=dict(noise, **changes)))
            self.assertTrue(compare_reports.evaluate_pair(other, report, options)[1])
            self.assertTrue(compare_reports.evaluate_pair(report, other, options)[1])

    # Confirms --max-smt-busy accepts a matching report but rejects None negative or over-limit
    # sibling activity ensuring sibling data is complete.
    def test_smt_guard_requires_complete_sibling_activity(self):
        options = compare_reports.parse_arguments(["a", "b", "--max-smt-busy", "10"])
        report = dict(regions=[region("parse", 100, 100)], run=dict(noise=dict(smt_busy_percent=10)))
        self.assertFalse(compare_reports.evaluate_pair(report, report, options)[1])
        for value in (None, -1, 11):
            other = dict(report, run=dict(noise=dict(smt_busy_percent=value)))
            self.assertTrue(compare_reports.evaluate_pair(report, other, options)[1])

    # Shows the recorded discarded_samples count beats a freshly recomputed policy so historical
    # discard decisions survive a stricter current limit.
    def test_actual_discard_count_takes_priority_over_current_policy(self):
        sample = dict(region("parse", 1000, 400), counter_eligible_samples=100, interrupted_samples=10,
                      discarded_samples=5)
        self.assertEqual(self.run_tool([sample], [sample], "--max-interrupted-percent", "9.5")[0], 2)
        self.assertEqual(self.run_tool([sample], [sample], "--max-interrupted-percent", "9.6")[0], 0)

    # Confirms interrupted-percent limit uses interrupted samples over eligible samples when they
    # are discarded and over the raw total when they are not.
    def test_interrupted_limit_respects_the_filter_denominator(self):
        sample = dict(region("parse", 1000, 400), counter_eligible_samples=100, interrupted_samples=10)
        for discarded, expected in ((True, 0), (False, 2)):
            environment = {"interrupted_samples_discarded": discarded}
            status, _ = self.run_tool([sample], [sample], "--max-interrupted-percent", "9.5",
                                      baseline_environment=environment, candidate_environment=environment)
            self.assertEqual(status, expected)

    # Runs the real run_pairs.py subprocess pinned to one CPU verifying ABBA ordering per round pair
    # identity position recording and noise summary presence in reports.
    @unittest.skipUnless(hasattr(os, "sched_getaffinity") and shutil.which("taskset"), "needs Linux taskset")
    def test_runner_pins_alternates_and_preserves_pair_identity(self):
        directory = pathlib.Path(self.directory.name)
        cpu = min(os.sched_getaffinity(0))
        script = directory / "emit report.py"
        script.write_text(
            "import json, os, sys\n"
            "assert os.sched_getaffinity(0) == {int(sys.argv[1])}\n"
            "with open(sys.argv[2], 'a') as log: log.write(sys.argv[3])\n"
            "print(json.dumps({'environment': {}, 'regions': [{'name': 'work', 'events': "
            "{'instructions': {'samples': 1, 'mean': int(sys.argv[4])}}}]}))\n",
            encoding="utf-8",
        )
        order = directory / "order"
        command = " ".join(shlex.quote(str(part)) for part in (sys.executable, script, cpu, order))
        output = directory / "reports"
        args = [sys.executable, str(TOOL.with_name("run_pairs.py")), "--cpu", str(cpu), "--pairs", "6",
                "--output", str(output), command + " A 100", command + " B 102"]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("REGRESSION", result.stdout)
        self.assertEqual(order.read_text(), "ABBA" * 3)
        report = json.loads((output / "002-after.json").read_text())
        self.assertEqual(report["environment"]["host"]["cpu"], cpu)
        self.assertIn("frequency_change_percent", report["run"]["noise"])
        self.assertIn("interrupts", report["run"]["noise"])
        self.assertEqual((report["run"]["pair"], report["run"]["position"]), (2, 1))
        self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
        self.assertEqual(order.read_text(), "ABBA" * 3)

    # Confirms the --pair flag rejects reports that have already been used in a previous pair
    # returning status 2 with a reused-file diagnostic on stderr.
    def test_repeated_pair_cannot_reuse_a_report_file(self):
        before = self.write_report("before.json", [region("parse", 1000, 400)], {})
        after = self.write_report("after.json", [region("parse", 1000, 400)], {})
        with contextlib.redirect_stderr(io.StringIO()) as error:
            status = compare_reports.main([before, after] + ["--pair", before, after] * 5)
        self.assertEqual(status, 2)
        self.assertIn("reused", error.getvalue())

    # Confirms identical baseline and candidate reports pass with status 0 OK banner and a zero
    # percent change printed in the summary.
    def test_identical_reports_pass(self):
        status, output = self.run_tool([region("parse", 1000, 400)], [region("parse", 1000, 400)])

        self.assertEqual(status, 0)
        self.assertIn("OK", output)
        self.assertIn("+0.00 %", output)

    # Confirms a two percent instruction increase triggers status 1 REGRESSION in one region and the
    # offending region name appears on the last line.
    def test_more_instructions_than_allowed_fail(self):
        status, output = self.run_tool([region("parse", 1000, 400)], [region("parse", 1020, 400)])

        self.assertEqual(status, 1)
        self.assertIn("+2.00 %!", output)
        self.assertIn("REGRESSION in 1 region(s)", output)
        self.assertIn("parse", output.splitlines()[-1])

    # Confirms a sub-limit increase in both instructions and cycles passes with status 0 since the
    # growth stays under the default thresholds.
    def test_growth_within_the_limit_passes(self):
        status, _ = self.run_tool([region("parse", 1000, 400)], [region("parse", 1009, 419)])

        self.assertEqual(status, 0)

    # Confirms a ten percent cycle increase triggers status 1 with the exclamation-marked plus ten
    # percent change in the printed output.
    def test_more_cycles_than_allowed_fail(self):
        status, output = self.run_tool([region("parse", 1000, 400)], [region("parse", 1000, 440)])

        self.assertEqual(status, 1)
        self.assertIn("+10.00 %!", output)

    # Confirms that tightening or loosening --max-instructions-increase and --max-cycles-increase
    # correctly fails or passes the same pair of reports.
    def test_limits_can_be_changed(self):
        regions = [region("parse", 1000, 400)], [region("parse", 1020, 440)]

        strict, _ = self.run_tool(*regions, "--max-instructions-increase", "0.5")
        lenient, _ = self.run_tool(*regions, "--max-instructions-increase", "3", "--max-cycles-increase", "15")

        self.assertEqual(strict, 1)
        self.assertEqual(lenient, 0)

    # Supply a 30% decrease to verify that the tool prints the improvement and returns status zero.
    def test_improvements_never_fail(self):
        status, output = self.run_tool([region("parse", 1000, 400)], [region("parse", 700, 250)])

        self.assertEqual(status, 0)
        self.assertIn("-30.00 %", output)

    # Confirms growth from a zero baseline to any positive candidate counts as a regression with
    # plus infinity percent printed as the change.
    def test_growth_from_nothing_is_a_regression(self):
        status, output = self.run_tool([region("parse", 0, 400)], [region("parse", 5, 400)])

        self.assertEqual(status, 1)
        self.assertIn("+inf %!", output)

    # Confirms --report-only prints the REGRESSION banner but returns status 0 so the caller can log
    # the finding without failing the build.
    def test_report_only_prints_the_regression_without_failing(self):
        status, output = self.run_tool([region("parse", 1000, 400)], [region("parse", 2000, 400)], "--report-only")

        self.assertEqual(status, 0)
        self.assertIn("REGRESSION", output)

    # Confirms a baseline region that lost its measurement in the candidate yields NOT COMPARABLE
    # status 2 and the summary lists added and removed regions.
    def test_missing_measured_baseline_region_is_incomparable_despite_another_matching_region(self):
        status, output = self.run_tool(
            [region("parse", 1000, 400), region("removed", 10, 10)],
            [region("parse", 1000, 400), region("added", 10, 10)],
        )

        self.assertEqual(status, 2)
        self.assertIn("required region 'removed' is missing", output)
        self.assertIn("only in baseline: removed", output)
        self.assertIn("only in candidate: added", output)

    # Confirms --require-region narrows the comparability check so losing non-required regions in
    # the candidate still passes.
    def test_required_regions_scope_the_guard(self):
        status, output = self.run_tool(
            [region("parse", 1000, 400), region("removed", 10, 10)],
            [region("parse", 1000, 400)], "--require-region", "parse",
        )

        self.assertEqual(status, 0)
        self.assertIn("OK", output)

    # Confirms a region listed with --require-region but absent from the baseline produces NOT
    # COMPARABLE with a specific missing-baseline diagnostic.
    def test_required_region_missing_from_baseline_is_incomparable(self):
        common = [region("parse", 1000, 400)]
        status, output = self.run_tool(common, common, "--require-region", "missing")

        self.assertEqual(status, 2)
        self.assertIn("required region 'missing' is missing from the baseline", output)

    # Confirms --min-samples rejects a candidate whose cycle samples fall below the floor even when
    # the reported statistics match the baseline exactly.
    def test_guard_rejects_too_few_samples_even_with_identical_statistics(self):
        original = region("parse", 1000, 400)
        candidate = region("parse", 1000, 400)
        candidate["cycles"]["samples"] = 99

        status, output = self.run_tool([original], [candidate], "--min-samples", "100")

        self.assertEqual(status, 2)
        self.assertIn("candidate 'parse' cycles has 99 samples", output)

    # Confirms a candidate losing half of its counters trips the min-counter-coverage guard at the
    # default 100 and passes once the floor drops to 50.
    def test_candidate_losing_half_the_counters_is_incomparable_above_sample_minimum(self):
        original = region("parse", 1000, 400)
        candidate = region("parse", 1000, 400)
        for report, count in ((original, 3000), (candidate, 1500)):
            report["latency_ns"] = {"samples": 3000}
            report["cycles"].update(samples=count, percentiles_exact=True)
            report["events"]["instructions"]["samples"] = count

        options = ("--min-samples", "1000", "--require-exact-cycles", "--require-event", "instructions")
        status, output = self.run_tool([original], [candidate], *options)

        self.assertEqual(status, 2)
        self.assertIn("region coverage fell from 100.00% to 50.00%", output)

        allowed, _ = self.run_tool([original], [candidate], *options, "--min-counter-coverage", "50")
        self.assertEqual(allowed, 0)

    # Confirms that per-worker coverage is independently guarded so a shift that preserves region
    # coverage but empties one worker is still flagged.
    def test_worst_worker_coverage_cannot_hide_behind_the_same_region_coverage(self):
        common = region("parse", 1000, 400)
        common["counter_eligible_samples"] = 200

        # Builds an environment dict carrying two worker_counters entries with the given sample
        # counts so the test can vary per-worker counter coverage independently.
        def environment(first, second):
            return {"worker_counters": [
                {
                    "kernel_mode_counted": False,
                    "events": {"cycles": {"samples": count}, "instructions": {"samples": count}},
                    "regions": [{
                        "name": "parse", "counter_eligible_samples": 100,
                        "events": {"cycles": {"samples": count}, "instructions": {"samples": count}},
                    }],
                } for count in (first, second)
            ]}

        status, output = self.run_tool(
            [common], [common],
            baseline_environment=environment(50, 50), candidate_environment=environment(100, 0),
        )

        self.assertEqual(status, 2)
        self.assertIn("lowest worker coverage fell from 50.00% to 0.00%", output)

    # Confirms --counter-scope kernel ignores primary cycle and instruction changes yet still flags
    # a regression inside kernel-mode events.
    def test_kernel_scope_ignores_primary_events_and_checks_kernel_regressions(self):
        original = region("parse", 1000, 400)
        candidate = region("parse", 1500, 900)
        for report in (original, candidate):
            report["counter_eligible_samples"] = 100
            report["kernel_cycles"] = {"samples": 100, "median": 100}
            report["kernel_events"] = {"instructions": {"samples": 100, "mean": 100}}

        unchanged, _ = self.run_tool([original], [candidate], "--counter-scope", "kernel")
        candidate["kernel_events"]["instructions"]["mean"] = 110
        changed, output = self.run_tool([original], [candidate], "--counter-scope", "kernel")

        self.assertEqual(unchanged, 0)
        self.assertEqual(changed, 1)
        self.assertIn("REGRESSION", output)

    # Confirms --require-event combined with --min-samples rejects reports where the required
    # cache_misses event has fewer samples than the floor on either side.
    def test_required_cache_event_must_have_enough_samples_in_both_reports(self):
        original = region("parse", 1000, 400)
        candidate = region("parse", 1000, 400)
        original["events"]["cache_misses"] = {"samples": 20, "mean": 8}
        candidate["events"]["cache_misses"] = {"samples": 100, "mean": 8}

        status, output = self.run_tool([original], [candidate], "--require-event", "cache_misses",
                                       "--min-samples", "100")

        self.assertEqual(status, 2)
        self.assertIn("baseline 'parse' cache_misses has 20 samples", output)

    # Confirms --require-exact-cycles rejects bucketed percentile reports accepts exact ones and
    # still fails when only one side carries exact data by default.
    def test_exact_guard_rejects_bucket_estimates_and_accepts_exact_reports(self):
        exact = region("parse", 1000, 400)
        exact["cycles"]["percentiles_exact"] = True
        estimate = region("parse", 1000, 400)

        rejected, output = self.run_tool([exact], [estimate], "--require-exact-cycles")
        accepted, _ = self.run_tool([exact], [exact], "--require-exact-cycles")
        mixed, _ = self.run_tool([exact], [estimate])

        self.assertEqual(rejected, 2)
        self.assertIn("candidate 'parse' cycles require exact percentiles", output)
        self.assertEqual(accepted, 0)
        self.assertEqual(mixed, 2)

    # Confirms a candidate that dropped a quantity previously measured in the baseline yields NOT
    # COMPARABLE and names the affected region in the final line.
    def test_quantity_the_candidate_no_longer_measures_fails(self):
        status, output = self.run_tool([region("parse", 1000, 400)], [region("parse", None, 400)])

        self.assertEqual(status, 2)
        self.assertIn("NOT COMPARABLE", output)
        self.assertIn("parse", output.splitlines()[-1])

    # Confirms that adding a measurement in the candidate which was absent in the baseline is not a
    # failure and prints n/a for the missing baseline value.
    def test_quantity_only_the_candidate_measures_is_not_a_problem(self):
        status, output = self.run_tool([region("parse", None, 400)], [region("parse", 1000, 400)])

        self.assertEqual(status, 0)
        self.assertIn("n/a", output)

    # Confirms that if only one side counts kernel mode the comparison is rejected with a mixed-mode
    # diagnostic to avoid apples-to-oranges totals.
    def test_reports_of_which_only_one_counts_kernel_mode_cannot_pass(self):
        status, output = self.run_tool(
            [region("parse", 1000, 400)],
            [region("parse", 1000, 400)],
            candidate_environment={"kernel_mode_counted": True},
        )

        self.assertEqual(status, 2)
        self.assertIn("different or mixed kernel counting modes", output)

    # Confirms that inspecting only the first worker_counters entry cannot mask mixed kernel
    # counting across workers so the mismatch still surfaces.
    def test_first_worker_cannot_hide_mixed_kernel_counting_modes(self):
        common = [region("parse", 1000, 400)]
        workers = [
            {"kernel_mode_counted": mode, "events": {"cycles": {"samples": 50}}}
            for mode in (False, True)
        ]
        status, output = self.run_tool(common, common, candidate_environment={"worker_counters": workers})

        self.assertEqual(status, 2)
        self.assertIn("different or mixed kernel counting modes", output)

    # Confirms that when both reports count kernel mode comparison proceeds normally with status 0
    # and OK printed in the output.
    def test_reports_that_both_count_kernel_mode_pass(self):
        status, output = self.run_tool(
            [region("parse", 1000, 400)],
            [region("parse", 1000, 400)],
            baseline_environment={"kernel_mode_counted": True},
            candidate_environment={"kernel_mode_counted": True},
        )

        self.assertEqual(status, 0)
        self.assertIn("OK", output)

    # Confirms reports whose only region contains no counter events cannot pass producing the
    # NOTHING COMPARED banner with status 2.
    def test_reports_without_any_counters_cannot_pass(self):
        status, output = self.run_tool([region("latency_only")], [region("latency_only")])

        self.assertEqual(status, 2)
        self.assertIn("NOTHING COMPARED", output)

    # Confirms baseline and candidate with no shared region name produce NOTHING COMPARED status 2
    # since there is nothing to compare.
    def test_reports_without_a_common_region_cannot_pass(self):
        status, output = self.run_tool([region("old_name", 1000, 400)], [region("new_name", 1000, 400)])

        self.assertEqual(status, 2)
        self.assertIn("NOTHING COMPARED", output)

    # Confirms the printed candidate and baseline numeric columns align under their headers by
    # locating header and row offsets of a known value.
    def test_columns_line_up_with_their_headers(self):
        _, output = self.run_tool([region("parse", 1000, 400)], [region("parse", 1020, 400)])

        header, row = output.splitlines()[1:3]
        self.assertEqual(header.index("candidate") + len("candidate"), row.index("1,020") + len("1,020"))
        self.assertEqual(header.rindex("baseline") + len("baseline"), row.rindex("400", 0, row.rindex("400")) + len("400"))

    # Confirms that passing nonexistent report paths yields status 2 with a cannot read report
    # message on stderr.
    def test_unreadable_report_is_a_usage_error(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            status = compare_reports.main(["/nonexistent/baseline.json", "/nonexistent/candidate.json"])

        self.assertEqual(status, 2)
        self.assertIn("cannot read report", output.getvalue())

    # Replace the event map with a list and check for a report-reading diagnostic and status 2.
    def test_report_of_an_unexpected_shape_is_a_usage_error(self):
        misshapen = dict(region("parse", 1000, 400), events=["instructions"])

        status, output = self.run_tool([misshapen], [misshapen])

        self.assertEqual(status, 2)
        self.assertIn("cannot read report", output)


if __name__ == "__main__":
    unittest.main()
