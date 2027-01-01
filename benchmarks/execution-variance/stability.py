"""Optional process-level contrasts for the fixed branch and memory experiments."""

import numpy as np

from estimate import mask

# Fixed on the v0.1.7 A/A captures. These are workload-specific parameters.
LOG_CYCLES_PER_MISS = 0.0002
LOG_RADIUS = 0.003
MEMORY_WEIGHTS = (0.01, 0.45, 0.20, 0.15, 0.05, 0.10, 0.03, 0.01)


def memory_location(logs, selected):
    """Average eight equal-mass rank bands, splitting fractional boundary samples."""
    values = np.sort(np.where(selected, logs, np.inf).reshape(len(logs), -1))
    count = selected.sum(axis=(1, 2))[:, None]
    ranks = np.arange(values.shape[1] + 1)
    cumulative = np.interp(
        ranks / count, np.arange(9) / 8, np.cumsum((0.0, *MEMORY_WEIGHTS))
    )
    values[ranks[:-1] >= count] = 0.0
    return np.sum(values * np.diff(cumulative, axis=1), axis=1)


def branch_change(logs, misses, signs, valid, arm):
    """Center only the within-offset variation in B minus A branch misses."""
    # At most four lost groups leave at least two of the six at each offset.
    # Each accepted quartet contributes two A and two B windows.
    shape = (len(logs), 6, 8, 16)
    count = valid.reshape(shape).sum(axis=(1, 3)) / 2
    signed = np.where(valid, signs * misses, 0.0)
    offset_delta = signed.reshape(shape).sum(axis=(1, 3)) / count
    expected = offset_delta[:, np.arange(48) % 8, None]

    # Keep a nonzero weight for each window. At fixed misses, increasing any
    # B duration still increases the estimate outside the clipping range.
    raw = np.sum(signs * logs, where=valid, axis=(1, 2)) / count.sum(axis=1)
    weights = (0.65, 0.35) if arm == "crossover" else (0.25,) * 4
    change = np.zeros(len(logs))
    for lag, weight in zip(range(1, 8, 2), weights):
        left, right = slice(None, -lag), slice(lag, None)
        side = signs[..., right]
        paired = valid[..., left] & valid[..., right] & (signs[..., left] != side)
        cycle_delta = side * (logs[..., right] - logs[..., left])
        miss_delta = side * (misses[..., right] - misses[..., left])
        contrast = cycle_delta - LOG_CYCLES_PER_MISS * (miss_delta - expected)
        center = np.nanmedian(np.where(paired, contrast, np.nan), axis=(1, 2))
        residual = np.clip(contrast - center[:, None, None], -LOG_RADIUS, LOG_RADIUS)
        change += weight * (center + np.mean(residual, where=paired, axis=(1, 2)))
    return 0.99 * change + 0.01 * raw


def stability_votes(events, signs, work, arm):
    """Return one diagnostic percent change per eligible process, without pooling."""
    if (
        not len(events)
        or events.shape != (len(events), 48, 16, 4)
        or signs.shape != events.shape[:-1]
        or not np.isfinite(events).all()
        or (events < 0).any()
    ):
        raise ValueError("invalid counter capture")
    if arm not in ("crossover", "alternate") or work not in ("branch", "memory"):
        raise ValueError("unsupported schedule or workload")
    pattern = np.tile([1, -1], 8)
    if arm == "crossover":
        pattern[8:] *= -1
    if not (np.abs(signs) == 1).all() or not np.array_equal(
        signs, signs[..., :1] * pattern
    ):
        raise ValueError("unexpected A/B labels")
    valid = mask(events)
    if (valid.any(axis=2).sum(axis=1) < 44).any():
        raise ValueError("expected at least 44 eligible groups per process")
    logs = np.log(np.where(valid, events[..., 0], 1.0))
    if work == "branch":
        change = branch_change(logs, events[..., 2].astype(float), signs, valid, arm)
    else:
        a = memory_location(logs, valid & (signs < 0))
        b = memory_location(logs, valid & (signs > 0))
        change = b - a
    return 100 * np.expm1(change)
