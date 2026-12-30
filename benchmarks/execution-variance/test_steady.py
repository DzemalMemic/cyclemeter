"""Offline whole-loop controls use no hardware counters."""

import contextlib
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import run
from estimate import evaluate
from experiment import summarize
from stage_study import ARMS, STEP_SWEEP
from steady import signed_summary, steady_votes
from walsh import critical_indices


SIGN_PATTERN = np.array([-1, 1] * 4 + [1, -1] * 4)
LOG_ATOL = 1e-12


def make_events(seed):
    rng = np.random.default_rng(seed)
    events = np.zeros((3, 48, 16, 4), dtype=np.float64)
    events[..., 0] = rng.normal(100000.0, 500.0, size=(3, 48, 16))
    return events


def make_signs():
    return np.tile(SIGN_PATTERN, (3, 48, 1)).astype(np.float64)


def log_percent(output):
    return np.log1p(np.asarray(output, dtype=np.float64) / 100.0)


def run_steady(events, signs, profile, work):
    votes = evaluate(events, signs, profile)
    result = steady_votes(events, signs, votes, work)
    assert result.shape == (3,)
    return result


class SteadyVotesTests(unittest.TestCase):
    def test_uniform_b_scaling_translates_log_output(self):
        events = make_events(seed=1234)
        signs = make_signs()

        baseline = run_steady(events, signs, "amd", "memory")

        scaled_events = events.copy()
        b_mask = signs > 0
        scaled_events[..., 0][b_mask] *= 1.0001

        scaled = run_steady(scaled_events, signs, "amd", "memory")

        np.testing.assert_allclose(
            log_percent(scaled) - log_percent(baseline),
            np.log(1.0001),
            atol=LOG_ATOL,
            rtol=0,
        )

    def test_sign_negation_negates_log_output(self):
        events = make_events(seed=2024)
        signs = make_signs()

        baseline = run_steady(events, signs, "intel", "branch")

        negated_signs = -signs
        negated = run_steady(events, negated_signs, "intel", "branch")

        np.testing.assert_allclose(
            log_percent(negated),
            -log_percent(baseline),
            atol=LOG_ATOL,
            rtol=0,
        )

    def test_zero_cycle_invalidates_quartet(self):
        events = make_events(seed=99)
        signs = make_signs()

        process_index = 0
        group_index = 0
        quartet_slice = slice(0, 4)

        events[process_index, group_index, quartet_slice.start, 0] = 0.0

        baseline = run_steady(events, signs, "amd", "memory")

        perturbed = events.copy()
        perturbed[process_index, group_index, 1, 0] *= 1.25
        perturbed[process_index, group_index, 2, 0] *= 0.75
        perturbed[process_index, group_index, 3, 0] *= 1.5

        perturbed_result = run_steady(perturbed, signs, "amd", "memory")

        np.testing.assert_allclose(
            log_percent(perturbed_result),
            log_percent(baseline),
            atol=LOG_ATOL,
            rtol=0,
        )

    def test_missing_groups_do_not_receive_a_process_vote(self):
        events = make_events(17)
        events[0, :5] = 0
        with self.assertRaisesRegex(ValueError, "ineligible"):
            steady_votes(events, make_signs(), np.zeros(3), "memory")


class SignedSummaryTests(unittest.TestCase):
    def test_rank_interval_requires_primary_coverage_and_time(self):
        for count, seconds, available in [
            (36, 0.5, True),
            (35, 0.5, False),
            (36, 0.4, False),
        ]:
            values = np.arange(1, count + 1) / 1000
            attempts = [(seconds, v) for v in values] + [(seconds, None)] * (40 - count)
            result = signed_summary(
                summarize(attempts, 10001), values, critical_indices({count}), 10001
            )
            self.assertEqual(result["attempts"], 40)
            self.assertEqual(result["low_pct"] is not None, available)
            self.assertEqual(result["status"], "INCONCLUSIVE")

    def test_no_substitution_for_ties_or_unsupported_lag(self):
        online = summarize([(1, 0.01)] * 28, 10001)
        self.assertEqual(online["status"], "DETECTED")
        for votes in (None, np.full(28, 0.01)):
            result = signed_summary(online, votes, critical_indices({28}), 10001)
            self.assertIsNone(result["low_pct"])
            self.assertEqual(result["status"], "INCONCLUSIVE")


class SweepTests(unittest.TestCase):
    def test_each_extra_length_has_a_separate_budget(self):
        ticks = itertools.count()
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            with patch.object(run.time, "monotonic", side_effect=lambda: next(ticks)):
                run.session(
                    "branch",
                    1,
                    ARMS,
                    observer=lambda *_: (None, "", []),
                    sweep=STEP_SWEEP,
                )
            rows = [
                json.loads(line)
                for line in Path("session-1.jsonl").read_text().splitlines()
            ]
        self.assertEqual(len(rows), 18 * 13)
        for start in range(0, len(rows), 13):
            batch = rows[start : start + 13]
            seeds = {(m, c): seed for m, c, seed, *_ in batch}
            self.assertEqual(len(seeds), 13)
            self.assertEqual(seeds["crossover", 10001], seeds["stage", 10001])
            steps = (9999, 10000, 10001, 10002, 10004, 10008)
            self.assertEqual(len({seeds["crossover", k] for k in steps}), 6)


class ControlTests(unittest.TestCase):
    def test_both_controls_must_contain_zero_and_whole_verdict_stays_separate(self):
        from stage_audit import analyze

        clean = {"low_pct": -0.001, "high_pct": 0.001, "status": "INCONCLUSIVE"}
        positive = {"low_pct": 0.005, "high_pct": 0.012, "status": "A/A OUTSIDE ZERO"}
        negative = {"low_pct": -0.012, "high_pct": -0.005, "status": "INCONCLUSIVE"}
        cases = (10000, 10001, 9999)
        data = {("crossover", case): [] for case in cases}
        for original, diagnostic, expected in [
            (positive, clean, "INCONCLUSIVE"),
            (clean, positive, "INCONCLUSIVE"),
            (clean, clean, "DETECTED"),
        ]:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "session-1.jsonl").write_bytes(b"")
                (root / "session-1.json").write_text(
                    json.dumps({f"crossover/{case}": {"pairs": 30} for case in cases})
                )
                results = [
                    ({}, dict(whole=original, steady=diagnostic)),
                    ({}, dict(whole=clean, steady=positive)),
                    ({}, dict(whole=clean, steady=negative)),
                ]
                with (
                    patch("stage_audit.read_session", return_value=data),
                    patch("stage_audit.replay", side_effect=results),
                ):
                    rows = {
                        (r["treatment"], r["channel"]): r
                        for r in analyze(root, "branch", 1, steady=True)
                    }
            for case in ("extra", "minus1"):
                self.assertEqual(rows[case, "whole"]["status"], "INCONCLUSIVE")
                self.assertEqual(rows[case, "steady"]["status"], expected)
            self.assertEqual(rows["aa", "steady"]["uniform_plus"], expected)
