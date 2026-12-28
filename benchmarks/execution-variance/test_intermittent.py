"""Regression tests for the crossover diagnostics and their A/A gates."""

import unittest

import numpy as np

from estimate import perturb
from experiment import FAMILY
from intermittent import (
    condition,
    phase_vote,
    raw_costs,
    scores,
    signal,
    uniform_replay,
)
from walsh import critical_indices


def _balanced_signs(n):
    """Return a (n, 48, 16) sign array with two A and two B inside every quartet."""
    pattern = np.array([-1, 1, -1, 1], dtype=int)
    return np.tile(pattern, (n, 48, 4)).copy()


def _uniform_events(n, cycles=1000.0):
    """Return (n, 48, 16, 4) events whose first channel equals ``cycles`` everywhere."""
    events = np.zeros((n, 48, 16, 4))
    events[..., 0] = cycles
    return events


def _varied_events(n, seed, mean=1000.0, sigma=0.03):
    """Return (n, 48, 16, 4) events with reproducible lognormal cycle counts."""
    rng = np.random.default_rng(seed)
    events = np.zeros((n, 48, 16, 4))
    events[..., 0] = np.exp(rng.normal(np.log(mean), sigma, (n, 48, 16)))
    return events


class ScoresTests(unittest.TestCase):
    """Behavior of scores() across the typical, total, and slow outputs."""

    def test_output_shape_and_keys(self):
        """The result is a dict with three per-process numpy vectors."""
        out = scores(_uniform_events(3), _balanced_signs(3), np.zeros(3), "branch")
        self.assertEqual(set(out), {"typical", "total", "slow"})
        for key in ("typical", "total", "slow"):
            self.assertEqual(np.asarray(out[key]).shape, (3,))

    def test_equal_cycles_give_zero_everywhere(self):
        """Identical A and B counts with zero vote collapse every field to zero percent."""
        out = scores(_uniform_events(2), _balanced_signs(2), np.zeros(2), "memory")
        np.testing.assert_allclose(out["total"], 0.0, atol=1e-9)
        np.testing.assert_allclose(out["slow"], 0.0, atol=1e-9)
        np.testing.assert_allclose(out["typical"], 0.0, atol=1e-9)

    def test_sign_swap_inverts_untrimmed_ratio(self):
        """Swapping A and B labels inverts the B/A ratio exactly for total and slow."""
        d = _uniform_events(1)
        s = _balanced_signs(1)
        d[..., 0][s > 0] *= 1.05
        forward = scores(d, s, np.zeros(1), "memory")
        reverse = scores(d, -s, np.zeros(1), "memory")
        np.testing.assert_allclose(
            (1 + forward["total"] / 100) * (1 + reverse["total"] / 100), 1.0, atol=1e-9
        )
        np.testing.assert_allclose(
            (1 + forward["slow"] / 100) * (1 + reverse["slow"] / 100), 1.0, atol=1e-9
        )

    def test_slow_responds_to_slowest_eighth_of_b(self):
        """A delay in the slowest eighth has one eighth of the impact on total cost."""
        d = _uniform_events(1)
        s = _balanced_signs(1)
        tweaked = perturb(d, s, "tail")
        base = scores(d, s, np.zeros(1), "branch")
        out = scores(tweaked, s, np.zeros(1), "branch")
        np.testing.assert_allclose(base["slow"], 0.0, atol=1e-9)
        self.assertAlmostEqual(out["slow"][0], 0.08)
        self.assertAlmostEqual(out["total"][0], 0.01)
        self.assertAlmostEqual(out["typical"][0], 0.0)

    def test_incomplete_quartets_drop_whole_group(self):
        """Zeroing three quartets of a group removes it entirely from both sums."""
        d = _uniform_events(1)
        s = _balanced_signs(1)
        d[..., 0][s > 0] *= 1.10
        d[0, 0, :12, 0] = 0  # three quartets short of coverage in group 0
        d[0, 0, 12:, 0] = 1e7  # valid quartet in a group that must be rejected
        out = scores(d, s, np.zeros(1), "memory")
        np.testing.assert_allclose(out["total"], 10.0, atol=1e-6)
        np.testing.assert_allclose(out["slow"], 10.0, atol=1e-6)

    def test_empty_coverage_raises(self):
        """Zero eligible processes must raise ValueError."""
        with self.assertRaises(ValueError):
            scores(
                np.zeros((0, 48, 16, 4)),
                np.zeros((0, 48, 16), dtype=int),
                np.zeros(0),
                "branch",
            )

    def test_unbalanced_signs_raise(self):
        """A quartet without the mandated two A and two B entries must raise ValueError."""
        d = _uniform_events(1)
        s = _balanced_signs(1)
        s[0, 0, 0] = 1  # three B and one A inside the first quartet
        with self.assertRaises(ValueError):
            scores(d, s, np.zeros(1), "branch")

    def test_rank_boundaries_round_half_to_even(self):
        """Use exact half ranks even if a decimal coefficient rounds downward."""
        for work, missing, end, share in (
            ("branch", 27, 116, 0.75),
            ("memory", 22, 60, 0.4),
        ):
            events = _uniform_events(1)
            signs = _balanced_signs(1)
            events[0, :missing, :4] = 0
            selected = (signs > 0) & (events[..., 0] > 0)
            b = events[..., 0][selected]
            b[end - 1 :] = 2000
            events[..., 0][selected] = b
            lower = 0 if work == "branch" else 26
            expected = 100 * np.expm1(share * np.log(2) / (end - lower))
            self.assertAlmostEqual(
                scores(events, signs, [0.0], work)["typical"][0], expected
            )

    def test_upper_eighth_rounds_up_after_a_partial_rejection(self):
        """382 valid windows per side must keep the 48 largest values."""
        events = _uniform_events(1)
        signs = _balanced_signs(1)
        events[0, 9, 0, 0] = 0
        events[0, 9, 1, 0] = 100000  # same rejected quartet
        events[0, 47, 15, 0] += 480
        out = scores(events, signs, [0.0], "branch")
        self.assertAlmostEqual(out["slow"][0], 1.0)
        self.assertAlmostEqual(out["total"][0], 100 * 480 / 382000)

    def test_uniform_change_and_miss_independence(self):
        """A uniform change moves all three estimates by the full amount."""
        signs = _balanced_signs(3)
        votes = np.array([0.01, -0.01, 0.0])
        events = _uniform_events(3)
        events[..., 0] *= 1 + (signs > 0) * votes[:, None, None] / 100
        for work in ("branch", "memory"):
            shifted = scores(events, signs, votes, work)
            extra_misses = events.copy()
            extra_misses[..., 2:][signs > 0] += 100
            changed = scores(extra_misses, signs, votes, work)
            for key in shifted:
                np.testing.assert_allclose(shifted[key], votes, rtol=0, atol=1e-9)
                np.testing.assert_array_equal(changed[key], shifted[key])

    def test_memory_band_after_two_partial_groups(self):
        """380 observations leave ranks 28 through 65 inclusive at nearest-even cuts."""
        events = _uniform_events(1)
        signs = _balanced_signs(1)
        events[0, 3, 4:8] = 0
        events[0, 11, 8:12] = 0
        events[..., 0][(signs > 0) & (events[..., 0] > 0)] += np.arange(380)
        out = scores(events, signs, [0.2], "memory")
        band = np.mean(np.log1p(np.arange(28, 66) / 1000))
        expected = 100 * np.expm1(0.6 * np.log1p(0.002) + 0.4 * band)
        self.assertAlmostEqual(out["typical"][0], expected)

    def test_single_large_window_is_visible_in_raw_costs(self):
        """An isolated stall contributes its full cost even if the rank band misses it."""
        d = _uniform_events(2)
        s = _balanced_signs(2)
        d[1, 47, 15, 0] += 8000
        result = raw_costs(d, s)
        self.assertEqual(result["b_cycles"] - result["a_cycles"], 8000)
        self.assertEqual(result["b_max"], 9000)
        self.assertEqual(result["a_max"], 1000)

    def test_phase_replay_uses_its_own_groups(self):
        """Isolate one phase even if four of its six groups were rejected."""
        events = _varied_events(2, seed=52)
        signs = _balanced_signs(2)
        events[:, 2:34:8] = 0
        changed = perturb(events, signs, 2)
        for phase in range(8):
            before = phase_vote(events, signs, "intel", phase)
            after = phase_vote(changed, signs, "intel", phase)
            np.testing.assert_allclose(
                100 * (after - before) / (100 + before),
                0.08 if phase == 2 else 0,
                atol=1e-9,
                rtol=0,
            )

    def test_failed_coverage_preserves_totals_only(self):
        """A missing primary interval withholds every diagnostic interval."""
        d = _uniform_events(2)
        s = _balanced_signs(2)
        rows = [(1, 0.0, d[i], s[i]) for i in range(2)]
        intervals, raw = condition(
            rows, {"low_pct": None, "case": 10001}, "branch", {}, {}
        )
        self.assertEqual(intervals, {})
        self.assertEqual(raw["a_cycles"], 768000)

    def test_phase_correction_has_wider_interval(self):
        """Eight offsets use a stricter signed-rank cutoff."""
        basic = critical_indices([100])[100]
        phased = critical_indices([100], family=FAMILY * 8)[100]
        self.assertLess(phased, basic)


class SignalTests(unittest.TestCase):
    """DETECTED verdicts need a baseline straddling zero and a strictly positive trial."""

    def test_detected_when_baseline_covers_zero_and_trial_positive(self):
        """Baseline bracketing zero with a positive trial band yields DETECTED."""
        self.assertEqual(
            signal(
                {"low_pct": -0.1, "high_pct": 0.05},
                {"low_pct": 0.02, "high_pct": 0.2},
            ),
            "DETECTED",
        )

    def test_uniform_replay_requires_strict_clearance_in_each_direction(self):
        """The exact replay boundary stays unresolved even when A/A is centered."""
        aa = {"low_pct": -1 / 100.01, "high_pct": 1 / 99.99}
        for shift in (0.01, -0.01):
            self.assertEqual(uniform_replay(aa, shift), "INCONCLUSIVE")
            self.assertEqual(
                uniform_replay({"low_pct": None, "high_pct": None}, shift),
                "INCONCLUSIVE",
            )
        aa["low_pct"] += 1e-9
        self.assertEqual(uniform_replay(aa, 0.01), "DETECTED")
        self.assertEqual(uniform_replay(aa, -0.01), "INCONCLUSIVE")
        aa["high_pct"] -= 1e-9
        self.assertEqual(uniform_replay(aa, -0.01), "DETECTED")

    def test_trial_touching_zero_is_inconclusive(self):
        """A trial low endpoint equal to zero is not strictly positive."""
        self.assertEqual(
            signal(
                {"low_pct": -0.1, "high_pct": 0.05},
                {"low_pct": 0.0, "high_pct": 0.2},
            ),
            "INCONCLUSIVE",
        )

    def test_baseline_above_zero_is_inconclusive(self):
        """A baseline that excludes zero never earns DETECTED."""
        self.assertEqual(
            signal(
                {"low_pct": 0.01, "high_pct": 0.1},
                {"low_pct": 0.3, "high_pct": 0.5},
            ),
            "INCONCLUSIVE",
        )

    def test_none_endpoint_is_inconclusive(self):
        """Any missing endpoint keeps the verdict INCONCLUSIVE."""
        self.assertEqual(
            signal(
                {"low_pct": None, "high_pct": 0.05},
                {"low_pct": 0.1, "high_pct": 0.2},
            ),
            "INCONCLUSIVE",
        )
