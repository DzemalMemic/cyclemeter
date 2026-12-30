"""Offset-specific cycle regressions and the complete eight-group pattern."""

import unittest

import numpy as np

from estimate import evaluate
from experiment import summarize
from stage_audit import burst_votes, replay
from walsh import critical_indices


def labels(arm, count=4):
    signs = np.tile([-1, 1] * 8, (count, 48, 1))
    if arm == "crossover":
        signs[:, :, 8:] *= -1
    signs[:, 12:24] *= -1
    signs[:, 36:] *= -1
    return signs


def events(seed):
    rng = np.random.default_rng(seed)
    data = np.ones((4, 48, 16, 4))
    data[..., 0] = rng.normal(100000, 40, (4, 48, 16))
    return data


class BurstVotesTests(unittest.TestCase):
    def test_reversing_labels_negates_each_log_change(self):
        data = events(11)
        for arm in ("alternate", "crossover"):
            signs = labels(arm)
            base = burst_votes(data, signs, "branch", arm)
            flipped = burst_votes(data, -signs, "branch", arm)
            self.assertEqual(
                set(base), {f"offset_{i}" for i in range(8)} | {"balanced"}
            )
            for key, values in base.items():
                self.assertEqual(values.shape, (4,))
                np.testing.assert_allclose(
                    np.log1p(flipped[key] / 100),
                    -np.log1p(values / 100),
                    atol=1e-12,
                    rtol=0,
                )

    def test_four_lost_groups_do_not_dilute_a_single_offset(self):
        data = events(23)
        data[:, 3:32:8] = 0
        for work, arm in (("branch", "alternate"), ("memory", "crossover")):
            signs = labels(arm)
            slot = (signs > 0) & (np.arange(48)[None, :, None] % 8 == 3)
            changed = data.copy()
            changed[..., 0][slot] *= 1.0008
            changed[..., 2:][(signs > 0) & (data[..., 0] > 0)] += 250
            base = burst_votes(data, signs, work, arm)
            moved = burst_votes(changed, signs, work, arm)
            for name, values in base.items():
                delta = np.log1p(moved[name] / 100) - np.log1p(values / 100)
                weight = {"offset_3": 1, "balanced": 1 / 8}.get(name, 0)
                np.testing.assert_allclose(
                    delta, weight * np.log1p(0.0008), atol=1e-12, rtol=0
                )

    def test_rejects_fewer_than_44_valid_groups(self):
        data = events(37)
        data[0, :5, :, 0] = 0
        with self.assertRaisesRegex(ValueError, "44"):
            burst_votes(data, labels("alternate"), "branch", "alternate")

    def test_offsets_keep_budget_coverage_and_existing_channels(self):
        signs = labels("alternate", 40)
        data = np.ones((40, 48, 16, 4))
        penalty = np.linspace(0.00079, 0.00081, 40)[:, None, None]
        selected = (signs > 0) & (np.arange(48)[None, :, None] % 8 == 3)
        data[..., 0] = 100000 * (1 + selected * penalty)
        votes = evaluate(data, signs, "intel")
        for count, seconds in [(0, 20), (35, 20), (36, 17), (36, 18)]:
            records = [
                (
                    seconds / 40,
                    float(v) if i < count else None,
                    data[i] if i < count else np.zeros_like(data[i]),
                    signs[i],
                )
                for i, v in enumerate(votes)
            ]
            online = summarize([(r[0], r[1]) for r in records], 10001)

            def channels(enabled):
                return replay(
                    "branch",
                    "periodic_alternate",
                    10001,
                    records,
                    online,
                    indices=critical_indices({count}),
                    alternate=True,
                    odd_lags=True,
                    bursts=enabled,
                )[1]

            original = channels(False)
            extended = channels(True)
            for name in original:
                self.assertEqual(extended[name], original[name])
            for name in ("offset_3", "balanced"):
                self.assertEqual(extended[name]["attempts"], 40)
                self.assertEqual(extended[name]["pairs"], count)
                if count < 36 or seconds < 18:
                    self.assertIsNone(extended[name]["low_pct"])
                    self.assertEqual(extended[name]["status"], "INCONCLUSIVE")
                else:
                    self.assertGreater(extended[name]["low_pct"], 0)
                    self.assertAlmostEqual(
                        extended[name]["median_pct"],
                        0.08 if name == "offset_3" else 0.01,
                        places=3,
                    )
            self.assertIsNone(extended["offset_0"]["low_pct"])
