"""A cycle-only diagnostic for the mirrored 16-window A/B schedule."""

import numpy as np

from estimate import mask

# Frozen on the previous phase study's first three A/A sessions per schedule.
LAGS = (3, 5, 8)
PROFILES = {
    "branch": (0.015, (0.89, 0.37, 0.60)),
    "memory": (0.003, (0.35, 0.44, 0.26)),
}


def lag_residuals(events, signs, center, scale):
    """Return one bounded mean log residual per process and within-group lag."""
    valid = mask(events)
    logs = np.log(np.maximum(events[..., 0], 1).astype(float))
    columns = []
    for lag in LAGS:
        left, right = slice(None, -lag), slice(lag, None)
        paired = (
            valid[:, :, left]
            & valid[:, :, right]
            & (signs[:, :, left] != signs[:, :, right])
        )
        count = paired.sum(axis=(1, 2))
        if not count.all():
            return None
        contrast = (logs[:, :, right] - logs[:, :, left]) * signs[:, :, right]
        residual = contrast - center[:, None, None]
        score = residual / (1 + (residual / scale) ** 2)
        columns.append(np.sum(score, where=paired, axis=(1, 2)) / count)
    return np.column_stack(columns)


def lag_votes(events, signs, calibrated_pct, work):
    """Keep one vote per process. Withhold the channel if any lag is unsupported."""
    scale, weights = PROFILES[work]
    center = np.log1p(np.asarray(calibrated_pct) / 100)
    residuals = lag_residuals(events, signs, center, scale)
    if residuals is None:
        return None
    return 100 * np.expm1(center + residuals @ weights)


def miss_correlation(events, signs, changes, work):
    """Describe process-level noise without correcting cycle estimates for misses."""
    if changes is None or len(changes) < 2:
        return None
    valid = mask(events)
    misses = events[..., 2 if work == "branch" else 3]
    delta = (misses * signs * valid).sum(axis=(1, 2)) / (valid.sum(axis=(1, 2)) / 2)
    if not np.ptp(delta) or not np.ptp(changes):
        return None
    return float(np.corrcoef(delta, changes)[0, 1])
