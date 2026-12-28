"""Scan slow-window spacings alongside absolute costs on verified crossover data."""

import json
from pathlib import Path

import numpy as np

from compare_reports import median_interval
from estimate import mask
from experiment import FAMILY
from intermittent import bounds, centered, signal
from residency import CROSSOVER_ARMS, WORKLOADS
from residency_audit import SESSIONS, save, verified_conditions, verify_files
from walsh import critical_indices

# A complete process has 48 groups of 8 windows per side.
WINDOWS = 384
CUTS = range(1, WINDOWS // 4 + 1)
REPLAYS = ("eighth", "tenth", "ramp", "spike", "uniform")


def ordered_cycles(events, signs):
    """Keep complete matched windows, sorted slowest first on each side."""
    valid = mask(events)
    counts = (valid & (signs < 0)).sum(axis=(1, 2))
    if (
        not len(counts)
        or not counts.all()
        or not np.array_equal(counts, (valid & (signs > 0)).sum(axis=(1, 2)))
    ):
        raise ValueError("empty or unbalanced process")
    sides = []
    for side in (-1, 1):
        cycles = np.where(valid & (signs == side), events[..., 0], 0)
        ordered = np.sort(cycles.reshape(len(counts), -1), axis=1)
        sides.append(ordered[:, -WINDOWS:][:, ::-1].astype(float))
    return sides[0], sides[1], counts


def spacing(a, b, counts):
    """Return B/A changes in the ratio of two adjacent bands per process and cut."""
    cut = (counts[:, None] * np.asarray(CUTS) + WINDOWS - 1) // WINDOWS
    depth = np.minimum(3, cut)
    if np.any(cut + depth > counts[:, None]):
        raise ValueError("too few windows to compare neighboring bands")

    def ratios(side):
        """Compare equally many windows immediately above and below each boundary."""
        # Subtracting long floating-point prefix sums can turn equal windows
        # into apparent steps. Add only the one to three terms on each side.
        slower = np.zeros(cut.shape)
        faster = np.zeros(cut.shape)
        for offset in range(3):
            include = offset < depth
            slower += np.where(
                include,
                np.take_along_axis(side, np.maximum(cut - 1 - offset, 0), axis=1),
                0,
            )
            faster += np.where(
                include, np.take_along_axis(side, cut + offset, axis=1), 0
            )
        return slower / faster

    return 100 * (ratios(b) / ratios(a) - 1)


def replay(b, counts, pattern):
    """Apply a nondecreasing cost with rank, leaving valid order and padding intact."""
    changed = b.astype(float, copy=True)
    if pattern == "spike":
        changed[:, 0] += b.sum(axis=1) * 0.0001
    elif pattern == "uniform":
        changed *= 1.0001
    elif pattern in ("eighth", "tenth", "ramp"):
        divisor = 10 if pattern == "tenth" else 8
        length = (counts[:, None] + divisor - 1) // divisor
        ranks = np.arange(b.shape[1])
        if pattern == "ramp":
            changed *= 1 + 0.0016 * np.maximum(0, 1 - ranks / (length - 1))
        else:
            changed *= 1 + (0.001 if divisor == 10 else 0.0008) * (ranks < length)
    else:
        raise ValueError("unknown replay")
    return changed


def spacing_status(primary_ok, baseline, trial):
    """Only describe widening. A faster neighboring band can also widen the gap."""
    if (
        primary_ok
        and baseline is not None
        and baseline[0] <= 0 <= baseline[2]
        and trial is not None
        and trial[0] > 0
    ):
        return "WIDER"
    return "INCONCLUSIVE"


def spacing_intervals(votes):
    """Invert the corrected sign test on each cut with one vote per process."""
    try:
        first, _, last = median_interval(list(range(len(votes))), FAMILY * len(CUTS))
    except ValueError:
        return [None] * len(CUTS)
    ordered = np.sort(votes, axis=0)
    return list(zip(ordered[first], np.median(ordered, axis=0), ordered[last]))


def measure(a, b, counts, indices):
    """Retain the absolute cost of the full upper eighth beside the relative scan."""
    slow = np.arange(WINDOWS) < (counts[:, None] + 7) // 8
    left = np.sum(a, where=slow, axis=1)
    right = np.sum(b, where=slow, axis=1)
    costs = bounds(100 * (right - left) / left, indices)
    return spacing_intervals(spacing(a, b, counts)), costs


def session(root, work, n, indices):
    """Score physical conditions and replays, retaining every unavailable interval."""
    trials = {}
    primary = {}
    empty = ([None] * len(CUTS), bounds(None, indices), None)
    for method, case, rows, record, _ in verified_conditions(
        root, work, n, CROSSOVER_ARMS
    ):
        mode = method.removeprefix("positive_")
        label = "positive" if method != mode else ("aa" if case == 10000 else "extra")
        if label == "aa":
            primary[mode] = centered(record)
        if record["low_pct"] is None:
            continue
        accepted = [r for r in rows if r[1] is not None]
        a, b, counts = ordered_cycles(
            np.stack([r[2] for r in accepted]), np.stack([r[3] for r in accepted])
        )
        trials[mode, label] = (*measure(a, b, counts, indices), None)
        if label == "aa":
            for pattern in REPLAYS:
                changed = replay(b, counts, pattern)
                added = 100 * np.median((changed - b).sum(axis=1) / b.sum(axis=1))
                cuts, costs = measure(a, changed, counts, indices)
                if pattern == "uniform":
                    # The common multiplier cancels exactly in every ratio.
                    # Reuse the unscaled spacings so ties stay ties.
                    cuts = trials[mode, "aa"][0]
                trials[mode, pattern] = (cuts, costs, added)

    scans, costs = [], []
    for mode in CROSSOVER_ARMS:
        baseline, slow_aa, _ = trials.get((mode, "aa"), empty)
        for label in ("aa", "extra", "positive", *REPLAYS):
            cuts, slow, added = trials.get((mode, label), empty)
            key = dict(
                host=root.name, workload=work, session=n, mode=mode, condition=label
            )
            for cut, control, trial in zip(CUTS, baseline, cuts):
                status = spacing_status(primary[mode], control, trial)
                if (
                    label == "aa"
                    and primary[mode]
                    and trial is not None
                    and trial[0] <= 0 <= trial[2]
                ):
                    status = "CENTERED"
                low, center, high = trial if trial is not None else (None, None, None)
                scans.append(
                    dict(
                        **key,
                        cut=cut,
                        low_pct=low,
                        center_pct=center,
                        high_pct=high,
                        status=status,
                    )
                )
            status = signal(slow_aa, slow) if primary[mode] else "INCONCLUSIVE"
            if label == "aa" and primary[mode] and centered(slow):
                status = "CENTERED"
            costs.append(dict(**key, added_pct=added, **slow, status=status))
    return scans, costs


def main():
    """Audit both captures before writing separate shape and cost files."""
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    roots = [Path("amd"), Path("intel")]
    for root in roots:
        verify_files(root)
    counts = {
        record["pairs"]
        for root in roots
        for work in WORKLOADS
        for n in SESSIONS
        for record in json.loads(
            (root / work / f"session-{n}.json").read_text()
        ).values()
    }
    indices = critical_indices(counts)
    detail, totals = [], []
    for root in roots:
        for work in WORKLOADS:
            for n in SESSIONS:
                scans, costs = session(root, work, n, indices)
                detail.extend(scans)
                totals.extend(costs)
    save(Path("spacing.csv"), detail)
    save(Path("slow.csv"), totals)


if __name__ == "__main__":
    main()
