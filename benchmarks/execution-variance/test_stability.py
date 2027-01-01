"""Process-level stability estimates and agreement with unadjusted cycle counts."""

import unittest
from unittest import mock

import numpy as np

from estimate import evaluate
from experiment import summarize
from stability import stability_votes
import stage_audit
from walsh import critical_indices, interval


def _labels(arm, n=4):
    signs = np.tile([-1, 1] * 8, (n, 48, 1)).astype(np.int8)
    if arm == "crossover":
        signs[:, :, 8:] *= -1
    signs[:, 12:24] *= -1
    signs[:, 36:] *= -1
    return signs


def _events(seed, n=4):
    rng = np.random.default_rng(seed)
    data = np.ones((n, 48, 16, 4), dtype=np.float64)
    data[..., 0] = rng.normal(100000.0, 40.0, (n, 48, 16))
    return data


def _manual_memory_vote(cycles_b, cycles_a):
    """Independent 8-bin equal-mass weighted average with fractional edge splits."""
    weights = np.array([0.01, 0.45, 0.2, 0.15, 0.05, 0.10, 0.03, 0.01])

    def binned(x):
        x = np.sort(np.log(x))
        edges = np.linspace(0.0, len(x), 9)
        bins = np.zeros(8)
        for i in range(8):
            lo, hi = edges[i], edges[i + 1]
            total = 0.0
            for j in range(int(np.floor(lo)), int(np.ceil(hi))):
                total += (min(hi, j + 1) - max(lo, j)) * x[j]
            bins[i] = total / (hi - lo)
        return float(np.sum(weights * bins))

    return 100.0 * np.expm1(binned(cycles_b) - binned(cycles_a))


class StabilityVotesRegression(unittest.TestCase):
    def test_returns_one_percent_vote_per_eligible_process(self):
        out = stability_votes(_events(0), _labels("crossover"), "branch", "crossover")
        self.assertEqual(out.shape, (4,))
        self.assertTrue(np.isfinite(out).all())

    def test_fractional_memory_bins_match_independent_reference(self):
        evs = _events(3, n=1)
        signs = _labels("alternate", n=1)
        evs[0, 0, 0:4, 0] = 0.0  # drop one quartet -> 382 eligible per side
        out = stability_votes(evs, signs, "memory", "alternate")
        cycles = evs[0, ..., 0]
        side_b = cycles[(cycles > 0) & (signs[0] > 0)]
        side_a = cycles[(cycles > 0) & (signs[0] < 0)]
        self.assertEqual(len(side_b), 382)
        self.assertEqual(len(side_a), 382)
        self.assertAlmostEqual(out[0], _manual_memory_vote(side_b, side_a), places=10)

    def test_increasing_one_slow_b_window_still_increases_vote(self):
        signs = _labels("crossover", n=1)
        for work in ("branch", "memory"):
            data = _events(4, n=1)
            previous = stability_votes(data, signs, work, "crossover")[0]
            for bump in (50.0, 250.0, 1000.0):
                data[0, 0, 5, 0] += bump
                vote = stability_votes(data, signs, work, "crossover")[0]
                self.assertGreater(vote, previous)
                previous = vote

    def test_swapping_labels_reciprocates_ratios_and_process_order_is_irrelevant(self):
        data = _events(5)
        signs = _labels("crossover")
        perm = np.array([2, 0, 3, 1])
        for work in ("branch", "memory"):
            base = stability_votes(data, signs, work, "crossover")
            reverse = stability_votes(data, -signs, work, "crossover")
            np.testing.assert_allclose(
                (1 + base / 100) * (1 + reverse / 100), 1, atol=1e-13, rtol=0
            )
            np.testing.assert_allclose(
                stability_votes(data[perm], signs[perm], work, "crossover"),
                base[perm],
                atol=1e-10,
            )

    def test_miss_shift_by_offset_preserves_real_slowdown_after_quartet_loss(self):
        for arm in ("crossover", "alternate"):
            data = _events(6)
            signs = _labels(arm)
            data[0, 0, 0, 0] = 0
            data[1, :4, :, 0] = 0
            base = stability_votes(data, signs, "branch", arm)
            changed = data.copy()
            changed[..., 2] += (signs > 0) * (np.arange(48)[None, :, None] % 8)
            np.testing.assert_allclose(
                stability_votes(changed, signs, "branch", arm), base, atol=1e-10
            )
            changed[..., 0][signs > 0] *= 1.0001
            slower = stability_votes(changed, signs, "branch", arm)
            np.testing.assert_allclose(
                (100 + slower) / (100 + base), 1.0001, rtol=0, atol=1e-13
            )

    def test_eligibility_rejections_raise_value_error(self):
        evs = _events(7)
        signs = _labels("crossover")
        neg = evs.copy()
        neg[0, 0, 0, 0] = -1.0
        nan = evs.copy()
        nan[0, 0, 0, 0] = np.nan
        thin = evs.copy()
        thin[0, :5, :, 0] = 0.0  # <44 valid groups on one process
        wrong = signs.copy()
        wrong[0, 0, 0] *= -1
        cases = [
            (evs, wrong),
            (evs[..., :3], signs),
            (neg, signs),
            (nan, signs),
            (np.empty((0, 48, 16, 4)), np.empty((0, 48, 16))),
            (thin, signs),
            (evs, signs[:3]),  # unbalanced process axis
        ]
        for e, s in cases:
            with self.assertRaises(ValueError):
                stability_votes(e, s, "branch", "crossover")


class StabilityReplayTests(unittest.TestCase):
    def replay_trial(self, changed_misses, count=40, seconds=20, case=10001):
        arm = "crossover" if case == 9999 else "alternate"
        signs = _labels(arm, n=40)
        data = _events(12, n=40)
        data[..., 0] *= 1 + (signs > 0) * ((case - 10000) / 10000)
        if changed_misses:
            data[..., 2] += 100 * (
                (signs > 0) & (np.arange(48)[None, :, None] % 7 == 0)
            )
        data[count:] = 0
        votes = evaluate(data[:count], signs[:count], "intel") if count else []
        records = [
            (seconds / 40, float(votes[i]) if i < count else None, data[i], signs[i])
            for i in range(40)
        ]
        online = summarize([(r[0], r[1]) for r in records], case)

        def analyze(enabled):
            return stage_audit.replay(
                "branch",
                arm,
                case,
                records,
                online,
                indices=critical_indices({count}),
                alternate=True,
                odd_lags=True,
                bursts=True,
                stability=enabled,
            )

        _, original = analyze(False)
        metrics, extended = analyze(True)
        for name, summary in original.items():
            self.assertEqual(extended[name], summary)
        return metrics, extended

    def test_significant_paired_gap_keeps_the_original_overlapping_interval(self):
        def shifted_votes(data, signs, work, arm):
            return evaluate(data, signs, "intel") + 0.001

        for case in (10001, 9999):
            with self.subTest(case=case):
                with mock.patch(
                    "stage_audit.stability_votes", side_effect=shifted_votes
                ) as adjusted:
                    metrics, channels = self.replay_trial(False, case=case)
                self.assertGreater(metrics["stability_gap_low_pct"], 0)
                expected = interval(
                    shifted_votes(*adjusted.call_args.args), critical_indices({40})
                )
                result = channels["stability"]
                self.assertEqual(
                    (result["low_pct"], result["median_pct"], result["high_pct"]),
                    expected,
                )

    def test_direction_gate_requires_strict_overlap_and_the_expected_sign(self):
        def bounds(low, high):
            return dict(low_pct=low, high_pct=high)

        cases = [
            ("touch", 9999, (-5, -2), (-2, -0.5), False),
            ("disjoint", 10001, (1, 2), (3, 4), False),
            ("primary touches zero", 10001, (0, 5), (1, 4), False),
            ("diagnostic touches zero", 9999, (-4, -0.5), (-3, 0), False),
            ("unexpected decrease", 10001, (-5, -1), (-4, -2), False),
            ("unexpected increase", 9999, (1, 5), (2, 4), False),
            ("missing diagnostic", 10001, (1, 5), (None, None), False),
            ("missing primary", 10001, (None, None), (2, 4), False),
            ("A/A", 10000, (1, 5), (2, 4), False),
            ("increase", 10001, (1, 5), (2, 4), True),
            ("decrease", 9999, (-5, -1), (-4, -2), True),
        ]
        for label, case, primary, diagnostic, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(
                    stage_audit.corroborates_direction(
                        bounds(*primary), bounds(*diagnostic), case
                    ),
                    expected,
                )

    def test_miss_shift_alone_cannot_create_a_slowdown_in_the_control(self):
        _, channels = self.replay_trial(True, case=10000)
        self.assertLessEqual(channels["whole"]["low_pct"], 0)
        self.assertGreaterEqual(channels["whole"]["high_pct"], 0)
        self.assertIsNone(channels["stability"]["low_pct"])
        self.assertEqual(channels["stability"]["status"], "INCONCLUSIVE")

    def test_miss_shift_every_seventh_group_cannot_inflate_real_cycle_effect(self):
        _, baseline = self.replay_trial(False)
        metrics, changed = self.replay_trial(True)
        self.assertEqual(changed["whole"], baseline["whole"])
        self.assertGreater(baseline["whole"]["low_pct"], 0)
        self.assertGreater(baseline["stability"]["low_pct"], 0)
        self.assertIsNone(changed["stability"]["low_pct"])
        self.assertEqual(changed["stability"]["status"], "INCONCLUSIVE")
        self.assertGreater(metrics["stability_gap_low_pct"], 0)

    def test_time_and_coverage_gates_still_apply(self):
        for count, seconds in [(0, 20), (35, 20), (36, 17), (36, 18)]:
            metrics, channels = self.replay_trial(False, count, seconds)
            diagnostic = channels["stability"]
            self.assertEqual(diagnostic["pairs"], count)
            if seconds < 18 or count < 36:
                self.assertIsNone(diagnostic["low_pct"])
                self.assertIsNone(metrics["stability_gap_low_pct"])
                self.assertEqual(diagnostic["status"], "INCONCLUSIVE")
            else:
                self.assertGreater(diagnostic["low_pct"], 0)
