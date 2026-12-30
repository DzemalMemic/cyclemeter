"""Offline cycle sensitivity at comparable miss counts. Never replace raw cycles."""

import numpy as np

from compare_reports import median_interval
from estimate import mask
from experiment import FAMILY
from intermittent import bounds

# Frozen on earlier pinned A/A captures. Log-cycle change per miss, not a
# hardware latency or a portable correction for a different workload.
PROFILES = {"branch": (2, 0.000170), "memory": (3, 0.000060)}


def location(values, selected):
    """Estimate one log location per process on one side of the crossover."""
    center = np.nanmedian(np.where(selected, values, np.nan), axis=(1, 2))
    for _ in range(4):
        distance = (values - center[:, None, None]) / 0.007
        weights = np.where(selected, 1 / (1 + distance**2), 0)
        center = (weights * values).sum(axis=(1, 2)) / weights.sum(axis=(1, 2))
    return center


def contrast(events, signs, work, lags):
    """Return conditional percent votes and B minus A mean misses. Lag inputs are percentages."""
    column, slope = PROFILES[work]
    valid = mask(events)
    a, b = valid & (signs < 0), valid & (signs > 0)
    counts = a.sum(axis=(1, 2))
    if (
        not counts.size
        or not counts.all()
        or not np.array_equal(counts, b.sum(axis=(1, 2)))
    ):
        raise ValueError("empty or unbalanced comparison")
    misses = events[..., column]
    deltas = np.mean(misses, where=b, axis=(1, 2)) - np.mean(
        misses, where=a, axis=(1, 2)
    )
    adjusted = np.log(np.maximum(events[..., 0], 1).astype(float)) - slope * misses
    change = location(adjusted, b) - location(adjusted, a)
    if work == "memory":
        if lags is None or np.shape(lags) != change.shape:
            return None, deltas
        change = (change + np.log1p(np.asarray(lags) / 100)) / 2
    return 100 * np.expm1(change), deltas


def guarded(votes, deltas, indices):
    """Withhold the diagnostic when the miss difference excludes zero."""
    unavailable = bounds(None, {})
    if len(deltas) < 24 or not np.isfinite(deltas).all():
        return unavailable, None
    limits = median_interval(list(deltas), FAMILY)
    if votes is None or len(votes) != len(deltas) or not limits[0] <= 0 <= limits[2]:
        return unavailable, limits
    return bounds(votes, indices), limits


def diagnose(events, signs, work, lags, indices):
    """Preserve both the conditional interval and the miss check behind it."""
    votes, deltas = contrast(events, signs, work, lags)
    record, limits = guarded(votes, deltas, indices)
    if limits is not None:
        record.update(zip(("miss_low", "miss_median", "miss_high"), limits))
    return votes, record


STRESS_CASES = (
    "miss_only",
    "miss_burst",
    "miss_drift",
    "miss_drop",
    "coupled_slowdown",
)


def check_miss_shifts(data, label, events, signs, work, lags, indices):
    """Probe miss-related bias on copies without changing the original A/B data."""
    data["conditional", label] = diagnose(events, signs, work, lags, indices)
    if label not in ("aa", "burst_replay"):
        return

    column, _ = PROFILES[work]
    groups = np.arange(48)[None, :, None]
    selected = mask(events) & (signs > 0)
    stress = events.copy()
    stress[..., column][selected & (groups % 8 == 0)] += (
        100 if work == "branch" else 225
    )
    scenario = "miss_only" if label == "aa" else "miss_burst"
    data["conditional", scenario] = diagnose(stress, signs, work, lags, indices)
    if label != "aa":
        return

    # Small miss differences can pass the guard and move the residual even
    # when cycles are identical. Keep both directions as negative controls.
    affected = selected & (groups % 2 == 0) if work == "branch" else selected
    step = 1 if work == "branch" else 2

    def shifted(delta):
        """Perturb the selected counter on a separate copy of the eligible windows."""
        stress = events.astype(float, copy=True)
        stress[..., column][affected] = np.maximum(
            0, stress[..., column][affected] + delta
        )
        return stress

    data["conditional", "miss_drop"] = diagnose(
        shifted(-step), signs, work, lags, indices
    )
    stress = shifted(step)
    data["conditional", "miss_drift"] = diagnose(stress, signs, work, lags, indices)

    # Repeat the upward drift with a simulated 0.01% increase in B cycles.
    # The lag estimator is cycle-only and translates with a uniform log shift.
    stress[..., 0][selected] *= 1.0001
    moved = None if lags is None else (100 + lags) * 1.0001 - 100
    data["conditional", "coupled_slowdown"] = diagnose(
        stress, signs, work, moved, indices
    )
