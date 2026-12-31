import contextlib
import io
import json
import tempfile
from unittest.mock import patch
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import cyclemeter_cli
import sampling_plan


class DirectionalSensitivityTests(unittest.TestCase):
    """directional_sensitivity should translate an A/A endpoint pair
    into the positive (slowdown, speedup) shifts that zero it out."""

    def test_asymmetric_endpoints_map_to_positive_percent_pair(self):
        result = cyclemeter_cli.directional_sensitivity(-20, 25)
        self.assertIsNotNone(result)
        slowdown, speedup = result
        self.assertAlmostEqual(slowdown, 25.0)
        self.assertAlmostEqual(speedup, 20.0)
        self.assertGreater(slowdown, 0)
        self.assertGreater(speedup, 0)

    def test_one_percent_endpoints_use_multiplicative_inverse(self):
        slowdown, speedup = cyclemeter_cli.directional_sensitivity(-1, 1)
        self.assertAlmostEqual(slowdown, 100.0 / 99.0)
        self.assertAlmostEqual(speedup, 100.0 / 101.0)

    def test_rejects_endpoints_that_do_not_bracket_zero(self):
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(0, 10))
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(-10, 0))
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(5, 10))
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(-30, -5))

    def test_rejects_low_at_or_below_minus_hundred_percent(self):
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(-100, 10))
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(-150, 10))

    def test_rejects_non_finite_inputs(self):
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(float("nan"), 5))
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(-5, float("inf")))
        self.assertIsNone(cyclemeter_cli.directional_sensitivity(float("-inf"), 5))


class TailValueTests(unittest.TestCase):
    """tail_value should surface latency_ns.p999 only for exact,
    single-operation regions with a sufficient sample population."""

    def _region(self, **overrides):
        latency = {"p999": 1234.5, "percentiles_exact": True, "samples": 10000}
        latency.update(overrides.pop("latency_ns", {}))
        latency.update(overrides)
        return {
            "operations_per_sample": latency.pop("operations_per_sample", 1),
            "latency_ns": latency,
        }

    def test_returns_p999_when_all_requirements_satisfied(self):
        self.assertEqual(cyclemeter_cli.tail_value(self._region()), 1234.5)

    def test_returns_none_when_operations_per_sample_is_not_one(self):
        self.assertIsNone(
            cyclemeter_cli.tail_value(self._region(operations_per_sample=2))
        )
        self.assertIsNone(
            cyclemeter_cli.tail_value(self._region(operations_per_sample=0))
        )

    def test_returns_none_when_percentiles_are_not_exact(self):
        self.assertIsNone(
            cyclemeter_cli.tail_value(self._region(percentiles_exact=False))
        )

    def test_returns_none_when_samples_below_ten_thousand(self):
        self.assertIsNone(cyclemeter_cli.tail_value(self._region(samples=9999)))

    def test_accepts_samples_exactly_at_threshold(self):
        self.assertEqual(cyclemeter_cli.tail_value(self._region(samples=10000)), 1234.5)

    def test_returns_none_when_p999_absent(self):
        self.assertIsNone(
            cyclemeter_cli.tail_value(
                {
                    "latency_ns": {"samples": 10000, "percentiles_exact": True},
                    "operations_per_sample": 1,
                }
            )
        )

    def test_returns_none_when_p999_non_finite_or_nonpositive(self):
        for bad in (float("nan"), float("inf"), 0, -1.0):
            with self.subTest(p999=bad):
                self.assertIsNone(
                    cyclemeter_cli.tail_value(self._region(latency_ns={"p999": bad}))
                )


class SamplingPlanTests(unittest.TestCase):
    def trials(self, interval, elapsed=1000, tail=20, selected=1000, valid=1000):
        off = dict(
            one_in=0, operations=10000, elapsed_ns=1000, p999_ns=20, selected=0, valid=0
        )
        on = dict(
            one_in=interval,
            operations=10000,
            elapsed_ns=elapsed,
            p999_ns=tail,
            selected=selected,
            valid=valid,
        )
        return [(off.copy(), on.copy()) for _ in range(3)]

    def test_densest_within_both_budgets_at_every_round(self):
        trials = {
            1: self.trials(1, selected=10000, valid=10000),
            10: self.trials(10, 1010, 21),
            100: self.trials(100, selected=100, valid=100),
        }
        trials[1][2][1]["p999_ns"] = 22
        self.assertEqual(sampling_plan.evaluate(trials, 1, 5, 100, 99)["one_in"], 10)
        trials[10][0][1]["valid"] = 989
        self.assertEqual(sampling_plan.evaluate(trials, 1, 5, 100, 99)["one_in"], 100)
        trials[100][0][1]["valid"] = 99
        plan = sampling_plan.evaluate(trials, 1, 5, 100, 99)
        self.assertEqual(plan["status"], 3)
        self.assertIsNone(plan["one_in"])

    def test_pilot_must_acknowledge_settings_and_match_operation_count(self):
        for key, value in (
            ("operations", 9999),
            ("one_in", 5),
            ("elapsed_ns", float("nan")),
            ("selected", 5),
        ):
            with self.subTest(key=key):
                trials = self.trials(10)
                trials[1][1][key] = value
                with self.assertRaises(ValueError):
                    sampling_plan.evaluate({10: trials}, 1, 5, 100, 99)


class QualityWorkflowTest(unittest.TestCase):
    def test_optimize_replays_acknowledged_plan_for_run_and_rejects_ignored_plan(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            folder = Path(temp)
            app = folder / "pilot.py"
            app.write_text("""import json,os,sys
interval=int(os.environ['CYCLEMETER_PILOT_ONE_IN'])
if 'pilot' in sys.argv:
    selected=10000//interval if interval else 0
    print(json.dumps(dict(one_in=interval,operations=10000,selected=selected,valid=selected,
        elapsed_ns=200000 if interval==1 else 100000,p999_ns=50)))
else:
    print(json.dumps(dict(schema_version=2,regions=[dict(name='job')],
        environment=dict(measure_one_in=0 if 'ignore' in sys.argv else interval))))
""")
            plan = folder / "sampling.json"
            output = folder / "report.json"
            args = [sys.executable, str(app)]
            self.assertEqual(
                cyclemeter_cli.main(
                    [
                        "optimize",
                        "--intervals",
                        "1,10",
                        "--rounds",
                        "3",
                        "--output",
                        str(plan),
                        *args,
                        "pilot",
                    ]
                ),
                0,
            )
            self.assertEqual(json.loads(plan.read_text())["one_in"], 10)
            run = ["run", "--plan", str(plan), "--output", str(output), *args]
            self.assertEqual(cyclemeter_cli.main([*run, "ignore"]), 2)
            self.assertFalse(output.exists())
            self.assertEqual(cyclemeter_cli.main(run), 0)
            self.assertEqual(
                json.loads(output.read_text())["environment"]["measure_one_in"], 10
            )
            self.assertEqual(cyclemeter_cli.main(run), 2)

    def test_ipc_requires_matched_populations(self):
        sample = {
            "cycles": {"samples": 12, "mean": 5},
            "counter_eligible_samples": 12,
            "events": {"instructions": {"samples": 12, "mean": 20}},
        }
        self.assertEqual(cyclemeter_cli.ipc(sample), 4)
        sample["cycles"]["samples"] = 11
        self.assertIsNone(cyclemeter_cli.ipc(sample))
        sample["cycles"] = {"samples": 12, "mean": 0}
        self.assertIsNone(cyclemeter_cli.ipc(sample))

    def compare_tail(self, *, sparse=False, all_tail=100, candidate_cycles=1000):
        from compare_reports_test import region

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "result"

            def collect(options, commands, pair, **kwargs):
                paths = {}
                for side, command in commands.items():
                    candidate = command == ["candidate"]
                    sample = region(
                        "parse",
                        instructions=1000,
                        cycles=candidate_cycles if candidate else 1000,
                    )
                    sample["cycles"]["percentiles_exact"] = True
                    sample.update(
                        operations_per_sample=1,
                        latency_ns=dict(
                            samples=10000, percentiles_exact=True, p999=100
                        ),
                        all_latency_ns=dict(
                            samples=9999 if sparse and candidate else 10000,
                            percentiles_exact=True,
                            p999=all_tail if candidate else 100,
                        ),
                    )
                    report = dict(
                        environment={"counter_access": "user_space"},
                        regions=[sample],
                        run=dict(side=side, pair=pair, executable_sha256=command[0]),
                    )
                    paths[side] = options.output / f"{pair}-{side}.json"
                    paths[side].write_text(json.dumps(report))
                return paths

            with (
                patch.object(cyclemeter_cli, "resolve_cpu", return_value=2),
                patch.object(cyclemeter_cli, "collect_pair", side_effect=collect),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                status = cyclemeter_cli.main(
                    [
                        "compare",
                        "baseline",
                        "candidate",
                        "--output",
                        str(output),
                        "--max-pairs",
                        "12",
                        "--max-p999-increase",
                        "5",
                        "--precision",
                        "0.01",
                    ]
                )
                self.assertEqual(
                    cyclemeter_cli.main(
                        [
                            "dashboard",
                            str(output),
                            "--output",
                            str(output / "dashboard.html"),
                        ]
                    ),
                    0,
                )
            self.assertEqual(
                cyclemeter_cli.read_summary(output / "summary.json")["status"], status
            )
            self.assertIn("interval radius", (output / "dashboard.html").read_text())
            return status

    def test_full_tail_catches_intermittent_regression_even_if_accepted_tail_flat(self):
        self.assertEqual(self.compare_tail(all_tail=107), 1)
        self.assertEqual(self.compare_tail(all_tail=105), 0)

    def test_insufficient_tail_cannot_hide_other_regression(self):
        self.assertEqual(self.compare_tail(sparse=True), 3)
        self.assertEqual(self.compare_tail(sparse=True, candidate_cycles=1200), 1)

    def test_single_run_html_escapes_labels_and_marks_thin_tails(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            path = Path(directory) / "report.html"
            report = {
                "schema_version": 2,
                "regions": [
                    {"name": "<script>", "latency_ns": {"samples": 12, "p999": 5}}
                ],
            }
            cyclemeter_cli.analyze(report, path)
            self.assertIn("&lt;script&gt;", path.read_text())
            self.assertIn("p99.9=INCONCLUSIVE", path.read_text())


if __name__ == "__main__":
    unittest.main()
