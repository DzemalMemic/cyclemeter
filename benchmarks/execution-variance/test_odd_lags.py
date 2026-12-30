"""Cycle-only diagnostics for the strict A/B schedule."""

import unittest

import numpy as np

from estimate import evaluate
from experiment import summarize
from stage_audit import replay
from steady import odd_votes, steady_votes
from walsh import critical_indices


def alternating(count):
    signs = np.tile([-1, 1] * 8, (count, 48, 1))
    signs[:, 12:24] *= -1
    signs[:, 36:] *= -1
    return signs


def events(seed):
    rng = np.random.default_rng(seed)
    data = np.ones((4, 48, 16, 4))
    data[..., 0] = rng.uniform(99950, 100050, size=(4, 48, 16))
    return data


def log_changes(data, signs, profile, work):
    votes = evaluate(data, signs, profile)
    return np.log1p(odd_votes(data, signs, votes, work) / 100)


class OddLagsTests(unittest.TestCase):
    def test_alternate_supports_odd_lags_but_not_lag_eight(self):
        data, signs = events(1), alternating(4)
        votes = evaluate(data, signs, "intel")
        self.assertIsNone(steady_votes(data, signs, votes, "branch"))
        self.assertTrue(np.isfinite(odd_votes(data, signs, votes, "branch")).all())
        signs[:, :, 8:] *= -1
        with self.assertRaisesRegex(ValueError, "strict alternation"):
            odd_votes(data, signs, votes, "branch")

    def test_uniform_b_change_is_preserved_even_when_misses_rise(self):
        data, signs = events(2), alternating(4)
        base = log_changes(data, signs, "intel", "branch")
        for factor in (1.0001, 0.9999):
            changed = data.copy()
            changed[..., 0][signs > 0] *= factor
            changed[..., 2][signs > 0] += 500
            actual = log_changes(changed, signs, "intel", "branch")
            np.testing.assert_allclose(
                actual, base + np.log(factor), atol=1e-12, rtol=0
            )

    def test_reversing_labels_negates_the_log_ratio(self):
        data, signs = events(3), alternating(4)
        a = log_changes(data, signs, "amd", "memory")
        b = log_changes(data, -signs, "amd", "memory")
        np.testing.assert_allclose(b, -a, atol=1e-12, rtol=0)

    def test_same_attempts_and_coverage_for_both_intervals(self):
        for count in (35, 36):
            signs = alternating(40)
            changes = np.linspace(0.009, 0.011, 40)
            data = np.ones((40, 48, 16, 4))
            data[..., 0] = 100000 * (1 + (signs > 0) * changes[:, None, None] / 100)
            data[count:] = 0
            records = [
                (0.5, float(changes[i]) if i < count else None, data[i], signs[i])
                for i in range(40)
            ]
            online = summarize([(r[0], r[1]) for r in records], 10001)
            _, channels = replay(
                "branch",
                "alternate",
                10001,
                records,
                online,
                indices=critical_indices({count}),
                alternate=True,
                odd_lags=True,
            )
            self.assertEqual(channels["whole"], online)
            for name in ("odd_sign", "odd_walsh"):
                result = channels[name]
                self.assertEqual(result["pairs"], count)
                self.assertEqual(result["attempts"], 40)
                self.assertEqual(result["elapsed_s"], 20)
                if count == 35:
                    self.assertEqual(result["status"], "INCONCLUSIVE")
                    self.assertIsNone(result.get("low_pct"))
                else:
                    self.assertGreater(result["low_pct"], 0)

    def test_concentrated_penalty_preserved_in_total_and_slow_channels(self):
        signs = alternating(28)
        data = np.ones((28, 48, 16, 4))
        data[..., 0] = 100000
        delayed = (signs > 0) & (np.arange(48)[None, :, None] % 8 == 0)
        data[..., 0][delayed] += 80
        data[..., 2][delayed] += 100
        votes = evaluate(data, signs, "intel")
        records = list(zip(np.ones(28), votes, data, signs, strict=True))
        stored = summarize([(1, v) for v in votes], 10001)

        def calculate(enabled):
            return replay(
                "branch",
                "periodic_alternate",
                10001,
                records,
                stored,
                indices=critical_indices({28}),
                alternate=True,
                odd_lags=enabled,
            )[1]

        original = calculate(False)
        extended = calculate(True)
        for name in original:
            self.assertEqual(original[name], extended[name])
        self.assertAlmostEqual(extended["total"]["median_pct"], 0.01)
        self.assertAlmostEqual(extended["slow"]["median_pct"], 0.08)
        self.assertIsNone(extended["odd_walsh"]["low_pct"])
        self.assertEqual(extended["odd_walsh"]["status"], "INCONCLUSIVE")
