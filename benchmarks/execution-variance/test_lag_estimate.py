"""Cycle-only process votes and their decision gates."""

import unittest

import numpy as np

from lag_estimate import lag_votes, miss_correlation
from phase_audit import decisions


def mirrored(changes):
    """Apply a known uniform B shift, alternating the starting side by group."""
    signs = np.tile([-1, 1] * 4 + [1, -1] * 4, (len(changes), 48, 1))
    signs[:, 1::2] *= -1
    events = np.zeros((*signs.shape, 4))
    events[..., 0] = 100000 * (
        1 + (signs > 0) * np.asarray(changes)[:, None, None] / 100
    )
    return events, signs


class LagVoteTests(unittest.TestCase):
    def test_calibrated_uniform_shift_preserves_one_vote_per_process(self):
        changes = np.array([0.01, -0.01, 0])
        events, signs = mirrored(changes)
        for work in ("branch", "memory"):
            votes = lag_votes(events, signs, changes, work)
            np.testing.assert_allclose(votes, changes, atol=1e-10, rtol=0)

    def test_swapping_labels_negates_the_log_ratio(self):
        events, signs = mirrored([0.01, -0.03, 0.04])
        forward = lag_votes(events, signs, np.zeros(3), "branch")
        backward = lag_votes(events, -signs, np.zeros(3), "branch")
        np.testing.assert_allclose(
            np.log1p(forward / 100), -np.log1p(backward / 100), atol=1e-14
        )

    def test_missing_lag_withholds_whole_channel(self):
        events, signs = mirrored([0.01, -0.01])
        signs[1] = np.tile([-1, 1], (48, 8))  # No opposite labels eight apart.
        self.assertIsNone(lag_votes(events, signs, np.zeros(2), "branch"))

    def test_miss_deltas_are_visible_without_changing_votes(self):
        changes = np.array([0.01, 0.02, 0.03])
        events, signs = mirrored(changes)
        baseline = lag_votes(events, signs, changes, "branch")
        events[..., 2] = (signs > 0) * np.arange(1, 4)[:, None, None]
        events[..., 3] = (signs > 0) * np.arange(3, 0, -1)[:, None, None]
        np.testing.assert_array_equal(
            lag_votes(events, signs, changes, "branch"), baseline
        )
        self.assertAlmostEqual(miss_correlation(events, signs, baseline, "branch"), 1)
        self.assertAlmostEqual(miss_correlation(events, signs, baseline, "memory"), -1)
        self.assertIsNone(miss_correlation(events, signs, np.zeros(3), "branch"))

    def test_diagnostic_never_replaces_primary_or_tail_decisions(self):
        centered = None, dict(low_pct=-0.003, high_pct=0.003, width_pp=0.006)
        shifted = None, dict(low_pct=0.01, high_pct=0.02, width_pp=0.01)
        data = {
            ("sign", "aa"): centered,
            ("sign", "extra"): centered,
            ("lags", "aa"): centered,
            ("lags", "extra"): shifted,
            ("slow", "aa"): centered,
            ("slow", "tail"): shifted,
        }
        original = list(decisions(data))
        rows = list(decisions(data, lags=True))
        self.assertEqual([r for r in rows if r["channel"] != "lags"], original)
        self.assertEqual(
            next(
                r["status"]
                for r in rows
                if r["channel"] == "lags" and r["condition"] == "extra"
            ),
            "DETECTED",
        )
        for key in ("sign", "lags"):
            failed = {**data, (key, "aa"): shifted}
            trials = [
                r
                for r in decisions(failed, lags=True)
                if r["channel"] == "lags" and r["condition"] == "extra"
            ]
            self.assertEqual(trials[0]["status"], "INCONCLUSIVE")

    def test_mixed_lags_match_scalar_loop_with_incomplete_quartets(self):
        """Manually exclude one quartet and one group from the reference calculation."""
        import math

        changes = np.array([0.01, -0.01])
        events, signs = mirrored(changes)
        cycles = events[..., 0]
        cycles[:] = np.random.default_rng(20261228).integers(
            97000, 103000, size=cycles.shape
        )
        cycles[0, 0, 8] = 0
        cycles[1, 5, [0, 4]] = 0

        def reference(process, scale, weights):
            center = math.log1p(changes[process] / 100)
            result = center
            for lag, weight in zip((3, 5, 8), weights):
                scores = []
                for group in range(48):
                    if (process, group) == (1, 5):
                        continue
                    for left in range(16 - lag):
                        right = left + lag
                        if (process, group) == (0, 0) and (
                            8 <= left < 12 or 8 <= right < 12
                        ):
                            continue
                        labels = signs[process, group]
                        if labels[left] == labels[right]:
                            continue
                        a, b = (left, right) if labels[left] == -1 else (right, left)
                        pair = cycles[process, group]
                        residual = math.log(pair[b] / pair[a]) - center
                        scores.append(residual / (1 + (residual / scale) ** 2))
                result += weight * sum(scores) / len(scores)
            return 100 * math.expm1(result)

        for work, scale, weights in (
            ("branch", 0.015, (0.89, 0.37, 0.60)),
            ("memory", 0.003, (0.35, 0.44, 0.26)),
        ):
            expected = [reference(i, scale, weights) for i in range(2)]
            np.testing.assert_allclose(
                lag_votes(events, signs, changes, work), expected, atol=1e-11, rtol=0
            )
