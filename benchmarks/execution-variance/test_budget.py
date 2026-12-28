import json
import os
import shutil
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest import mock

import run

CASES = (10000, 10001)
MODES = ["score", "history"]
BUDGET_S = 18.0
COST_S = 0.5
EXPECTED_ATTEMPTS = int(BUDGET_S / COST_S)  # 36 incl. one invalid per key


class _FakeObserver:
    """Per-key counter + fake clock; all attempts cost 0.5s."""

    # Captures the shared clock list, the valid-value function, and the number of leading invalid
    # attempts per key, and initialises per-key counters and seed logs.
    def __init__(self, clock, value_fn, invalid):
        self.invalid = invalid
        self.clock = clock
        self.value_fn = value_fn
        self.count = defaultdict(int)
        self.seeds = defaultdict(list)

    # Records one attempt under (mode, case), logs the seed, advances the clock by COST_S whether
    # valid or not, and returns an invalid tuple for the first `invalid` calls then a valid
    # estimate.
    def __call__(self, mode, work, case, seed):
        key = (mode, case)
        self.count[key] += 1
        self.seeds[key].append(seed)
        self.clock[0] += COST_S  # invalid also advances the clock
        if self.count[key] <= self.invalid:
            return (None, "raw%d" % seed, "inv")
        return (self.value_fn(mode, case), "raw%d" % seed, "ok")


# Groups budget-regression scenarios that drive run.session under a mocked clock and observer to
# assert attempt counts, seed balance, and summary output.
class BudgetRegressionTest(unittest.TestCase):
    # Creates a temporary working directory, switches into it, and resets the fake clock before each
    # case so session artifacts stay isolated.
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cwd = os.getcwd()
        os.chdir(self.tmp)
        self.clock = [0.0]

    # Restores the original working directory and removes the temporary directory used for session
    # artifacts.
    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # Runs one full session with a patched methods list, mocked observer, and clock, returning the
    # observer so the test can inspect per-key counts and seeds.
    def _session(self, value_fn, invalid=1):
        self.clock[0] = 0.0
        obs = _FakeObserver(self.clock, value_fn, invalid)
        with (
            mock.patch.object(run, "methods", return_value=MODES),
            mock.patch.object(run, "observe", side_effect=obs),
            # Read the fake clock advanced by the observer so budget consumption is independent of real
            # elapsed time.
            mock.patch.object(run.time, "monotonic", side_effect=lambda: self.clock[0]),
        ):
            run.session("work", 1)
        return obs

    # Constant-estimate session with one invalid per key expects 36 attempts per key, matched seeds
    # across modes, 144 seven-field JSONL rows, and an INCONCLUSIVE summary of 35 pairs at the 18 s
    # budget because flat samples give no shift.
    def test_session_constant_estimates_report_inconclusive(self):
        # setup: all valid estimates are 0.00 (constant); invalid costs budget too
        # Give both cases a zero shift to isolate the effect of attempts and elapsed time on the
        # verdict.
        obs = self._session(lambda m, c: 0.0)
        # condition: exact attempt count per key proves invalid-cost is honored
        for mode in MODES:
            for case in CASES:
                self.assertEqual(obs.count[(mode, case)], EXPECTED_ATTEMPTS)
        # balanced seeds within a case across modes (matching seeds per round)
        for case in CASES:
            a = sorted(obs.seeds[(MODES[0], case)])
            b = sorted(obs.seeds[(MODES[1], case)])
            self.assertEqual(a, b)
            self.assertEqual(obs.seeds[(MODES[0], case)], obs.seeds[(MODES[1], case)])
        # JSONL rows: [mode,case,seed,seconds,v,marker,raw]
        with open("session-1.jsonl") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(rows), 4 * EXPECTED_ATTEMPTS)
        for r in rows:
            self.assertEqual(len(r), 7)
            self.assertIn(r[0], MODES)
            self.assertIn(r[1], CASES)
        # summary per (mode,case): attempts, pairs, elapsed_s, status
        summary = json.loads(Path("session-1.json").read_text())
        self.assertEqual(len(summary), 4)
        for entry in summary.values():
            for field in ("attempts", "pairs", "elapsed_s", "status"):
                self.assertIn(field, entry)
            self.assertEqual(entry["attempts"], EXPECTED_ATTEMPTS)
            self.assertEqual(entry["status"], "INCONCLUSIVE")

            self.assertEqual(entry["elapsed_s"], BUDGET_S)
            self.assertEqual(entry["pairs"], 35)

    # Case 10001 shifts by 0.01 so four leading invalids leave 32 pairs and must report INCONCLUSIVE
    # (below 90 percent coverage) while three invalids leave 33 pairs and must report DETECTED,
    # pinning the coverage boundary.
    def test_positive_ab_needs_90_percent_coverage(self):
        for invalid, expected in [(4, "INCONCLUSIVE"), (3, "DETECTED")]:
            with self.subTest(invalid=invalid):
                # Assign the small positive shift only to case 10001 to test detection across the
                # coverage boundary.
                self._session(lambda m, c: 0.01 if c == 10001 else 0.0, invalid)
                summary = json.loads(Path("session-1.json").read_text())
                for mode in MODES:
                    result = summary[f"{mode}/10001"]
                    self.assertEqual(result["status"], expected)
                    self.assertEqual(result["pairs"], 36 - invalid)
                    self.assertEqual(result["elapsed_s"], 18.0)
                    self.assertEqual(summary[f"{mode}/10000"]["status"], "INCONCLUSIVE")
                Path("session-1.jsonl").unlink()
