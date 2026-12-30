"""Audit the phase schedule, preserving separate 18 s decisions and six-session diagnostics."""

import argparse
import csv
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

from calibrated import calibration, channels, spread
from compare_reports import median_interval
from estimate import evaluate, mask, perturb
from experiment import FAMILY
from intermittent import (
    PHASES,
    bounds,
    centered,
    phase_vote,
    raw_costs,
    signal,
    uniform_replay,
)
from lag_estimate import lag_votes, miss_correlation
from miss_contrast import STRESS_CASES, check_miss_shifts
from residency import HISTORY_ARMS, MIRRORED_ARMS, PHASE_ARMS, PLACEMENT_ARMS
from residency_audit import PROFILE, SESSIONS, save, verified_conditions, verify_files
from walsh import critical_indices

CONDITIONS = ("aa", "extra", "periodic", "positive", "tail", "burst_replay")
CHANNELS = ("sign", "typical", "calibrated", "total", "slow")
OFFSETS = tuple(f"offset_{i}" for i in PHASES)


def octiles(count):
    """Assign increasing integer weights within a session, starting at rank zero."""
    return 1 + 8 * np.arange(count) // count


@lru_cache(maxsize=64)
def critical_sum(counts):
    """Bound the smaller signed weight sum under independent fair signs."""
    weights = np.concatenate([octiles(n) for n in counts])
    unit = 1 << 60
    limit = weights.sum() // 2
    cdf = np.full(limit + 1, unit, dtype=np.int64)
    for weight in weights:
        cdf[weight:] = (cdf[weight:] + cdf[:-weight]) >> 1
        cdf[:weight] >>= 1
    # Each downward rounding loses at most one unit. Use the upper bound.
    cutoff = unit // (40 * FAMILY) - len(weights)
    return int(np.searchsorted(cdf, cutoff, side="right")) - 1


def direction(sessions, shift_pct=0):
    """Return -1, 0, +1 or None on ineligible input. Re-rank after each replay."""
    if len(sessions) != len(SESSIONS):
        return None
    counts = []
    positive = total = 0
    for votes in sessions:
        if votes is None or len(votes) < 24:
            return None
        values = np.asarray(votes, dtype=float)
        if not np.isfinite(values).all() or np.any(values <= -100):
            return None
        logs = np.log1p(values / 100) + np.log1p(shift_pct / 100)
        if (logs == 0).any() or len(np.unique(abs(logs))) != len(logs):
            return None
        counts.append(len(logs))
        weights = octiles(len(logs))
        positive += int(weights[logs[np.argsort(abs(logs))] > 0].sum())
        total += int(weights.sum())
    critical = critical_sum(tuple(counts))
    if positive <= critical:
        return -1
    if total - positive <= critical:
        return 1
    return 0


def combined(sessions, channel):
    """Do not combine failed controls or substitute a pooled verdict for one session."""

    def votes(label):
        return [s.get((channel, label), (None,))[0] for s in sessions]

    aa = votes("aa")
    baseline = direction(aa)
    eligible = baseline == 0 and all(
        centered(s.get((name, "aa"), (None, bounds(None, {})))[1])
        for s in sessions
        for name in ("sign", channel)
    )
    result = dict(channel=channel, aa_direction=baseline, eligible=eligible)
    for label, shift in (
        ("plus", 0.01),
        ("minus", -0.01),
        *[(c, 0) for c in CONDITIONS[1:]],
    ):
        detected = eligible and direction(aa if shift else votes(label), shift) == (
            -1 if shift < 0 else 1
        )
        result[label] = "DETECTED" if detected else "INCONCLUSIVE"
    return result


def score(
    data,
    label,
    events,
    signs,
    votes,
    work,
    weights,
    indices,
    phase_indices,
    record=None,
    *,
    lags=False,
    misses=False,
):
    """Retain the sign interval for captured votes and separate Walsh diagnostics."""
    if record is None:
        low, mid, high = median_interval(votes.tolist(), FAMILY)
        record = dict(low_pct=low, median_pct=mid, high_pct=high, width_pp=high - low)
    data["sign", label] = votes, record
    estimates = channels(events, signs, votes, work, weights)
    if lags or misses:
        estimates["lags"] = lag_votes(events, signs, estimates["calibrated"], work)
    for name, changes in estimates.items():
        data[name, label] = changes, bounds(changes, indices)
    if misses:
        check_miss_shifts(data, label, events, signs, work, estimates["lags"], indices)
    if label in ("aa", "periodic", "burst_replay"):
        for i, name in enumerate(OFFSETS):
            changes = phase_vote(events, signs, PROFILE[work], i)
            data[name, label] = changes, bounds(changes, phase_indices)


def instruction_deltas(events, signs):
    """Check where additional work ran independently of the cycle verdict."""
    valid = mask(events)
    instructions = events[..., 1]
    result = {}
    for i, name in enumerate(OFFSETS):
        offset = valid & (np.arange(48)[None, :, None] % 8 == i)
        a = instructions[offset & (signs < 0)]
        b = instructions[offset & (signs > 0)]
        result[f"instructions_{name}"] = np.median(b) - np.median(a)
    return result


def history_diagnostics(events, signs):
    """Compare miss counts per process without removing any cycles from the vote."""
    valid = mask(events)
    misses = events[..., 2]
    a = np.mean(misses, where=valid & (signs < 0), axis=(1, 2))
    b = np.mean(misses, where=valid & (signs > 0), axis=(1, 2))
    # Compare physical costs at the same positions as the periodic control.
    # At least 44 of 48 groups survived, so every offset has valid windows.
    periodic = valid[:, ::8]
    labels = signs[:, ::8]
    counts = events[:, ::8, :, :3]
    mean_a = np.mean(counts, where=(periodic & (labels < 0))[..., None], axis=(1, 2))
    mean_b = np.mean(counts, where=(periodic & (labels > 0))[..., None], axis=(1, 2))
    cycles, _, branch_misses = np.median(mean_b - mean_a, axis=0)
    return dict(
        cycles_delta_offset_0=cycles,
        branch_misses_delta_offset_0=branch_misses,
        a_branch_misses=np.median(a),
        b_branch_misses=np.median(b),
        branch_miss_delta_sd=np.std(b - a, ddof=1) if len(a) > 1 else None,
    )


def matched_costs(plain, mirrored):
    """Pair A/A attempts by randomized round before masking failed processes."""
    # read_session verifies one shared seed per round. An arm that reaches
    # its budget first has no more partners for the remaining attempts.
    matched = [
        (a[2], b[2])
        for a, b in zip(plain, mirrored)
        if a[1] is not None and b[1] is not None
    ]
    attempts = min(len(plain), len(mirrored))
    metrics = ("median_cycles_pct", "mean_cycles_pct", "instructions", "miss_sd")
    result = dict(rounds=attempts, matched=len(matched), status="INCONCLUSIVE")
    for name in metrics:
        result.update(dict.fromkeys(f"{name}_{k}" for k in ("low", "median", "high")))
    if len(matched) < 24 or len(matched) * 10 < attempts * 9:
        return result

    def costs(windows):
        valid = mask(windows)
        cycles, instructions, misses = windows[..., 0], windows[..., 1], windows[..., 2]
        return (
            np.nanmedian(np.where(valid, cycles, np.nan), axis=(1, 2)),
            np.mean(cycles, where=valid, axis=(1, 2)),
            np.nanmedian(np.where(valid, instructions, np.nan), axis=(1, 2)),
            np.std(misses, where=valid, axis=(1, 2), ddof=1),
        )

    baseline, candidate = (costs(np.stack(rows)) for rows in zip(*matched))
    for name, a, b in zip(metrics, baseline, candidate):
        changes = 100 * (b - a) / a if name.endswith("_pct") else b - a
        low, mid, high = median_interval(changes.tolist(), FAMILY)
        result[f"{name}_low"] = low
        result[f"{name}_median"] = mid
        result[f"{name}_high"] = high
    if all(
        -0.01 < result[f"{name}_low"] and result[f"{name}_high"] < 0.01
        for name in ("median_cycles_pct", "mean_cycles_pct")
    ):
        result["status"] = "WITHIN_TARGET"
    return result


def replay(
    root,
    work,
    n,
    weights,
    indices,
    phase_indices,
    *,
    lags=False,
    arms=PHASE_ARMS,
    misses=False,
):
    """Verify capture integrity before computing any diagnostic or injecting a delay."""
    results = {arm: {} for arm in arms}
    physical = []
    aa_rows = {}
    for mode, case, rows, record, _ in verified_conditions(root, work, n, arms):
        prefix, _, arm = mode.rpartition("_")
        label = prefix or ("aa" if case == 10000 else "extra")
        data = results[arm]
        if arms == MIRRORED_ARMS and label == "aa":
            aa_rows[arm] = rows
        fields = (
            "attempts",
            "pairs",
            "elapsed_s",
            "discarded_by_switch",
            "max_error",
            "delta_cycles",
            "delta_instructions",
            "delta_branch_misses",
            "delta_cache_misses",
            "lag_1",
        )
        item = dict(schedule=arm, condition=label, **{k: record.get(k) for k in fields})
        item.update(
            dict.fromkeys(
                (
                    *(f"instructions_{name}" for name in OFFSETS),
                    "a_cycles",
                    "b_cycles",
                    "a_max",
                    "b_max",
                    "median_cycles",
                    "within_mad_pct",
                    "between_mad_pct",
                )
            )
        )
        if arms in (HISTORY_ARMS, MIRRORED_ARMS, PLACEMENT_ARMS):
            item.update(
                dict.fromkeys(
                    (
                        "cycles_delta_offset_0",
                        "branch_misses_delta_offset_0",
                        "a_branch_misses",
                        "b_branch_misses",
                        "branch_miss_delta_sd",
                    )
                )
            )
        if lags:
            item["lag_miss_r"] = None
        physical.append(item)
        valid = [row for row in rows if row[1] is not None]
        if not valid:
            continue
        votes, events, signs = (np.stack([row[i] for row in valid]) for i in (1, 2, 3))
        if arms in (HISTORY_ARMS, MIRRORED_ARMS, PLACEMENT_ARMS):
            item.update(history_diagnostics(events, signs))
        item.update(raw_costs(events, signs))
        item.update(instruction_deltas(events, signs))
        if label == "aa":
            item.update(spread(events))
        if record["low_pct"] is None:
            continue
        score(
            data,
            label,
            events,
            signs,
            votes,
            work,
            weights,
            indices,
            phase_indices,
            record,
            lags=lags,
            misses=misses,
        )
        if lags and label == "aa":
            item["lag_miss_r"] = miss_correlation(
                events, signs, data["lags", label][0], work
            )
        if label == "aa":
            for scenario, pattern in (("tail", "tail"), ("burst_replay", 0)):
                changed = perturb(events, signs, pattern)
                moved = evaluate(changed, signs, PROFILE[work])
                score(
                    data,
                    scenario,
                    changed,
                    signs,
                    moved,
                    work,
                    weights,
                    indices,
                    phase_indices,
                    lags=lags,
                    misses=misses,
                )
    if arms == MIRRORED_ARMS:
        paired = matched_costs(*(aa_rows[arm] for arm in arms))
        if not all(
            ("sign", "aa") in results[arm] and centered(results[arm]["sign", "aa"][1])
            for arm in arms
        ):
            paired["status"] = "INCONCLUSIVE"
        for row in physical:
            if row["schedule"] == "mirrored" and row["condition"] == "aa":
                row.update({f"paired_{name}": value for name, value in paired.items()})
            else:
                row.update(dict.fromkeys(f"paired_{name}" for name in paired))
    return physical, results


def decisions(data, *, lags=False, misses=False):
    """Require the primary A/A and the matching channel A/A to cover zero."""
    missing = (None, bounds(None, {}))
    primary = centered(data.get(("sign", "aa"), missing)[1])
    estimates = (*CHANNELS, "lags") if lags else CHANNELS
    if misses:
        estimates = (*estimates, "conditional")
    for channel in (*estimates, *OFFSETS):
        baseline = data.get((channel, "aa"), missing)[1]
        eligible = primary and centered(baseline)
        labels = (
            ("aa", "periodic", "burst_replay") if channel in OFFSETS else CONDITIONS
        )
        if channel == "conditional":
            labels = (*labels, *STRESS_CASES)
        for label in labels:
            changes, trial = data.get((channel, label), missing)
            status = "INCONCLUSIVE"
            if eligible:
                status = "CENTERED" if label == "aa" else signal(baseline, trial)
            elif label == "aa" and trial["low_pct"] is not None and not centered(trial):
                status = "A/A OUTSIDE ZERO"
            # A residual can move on miss drift alone. Only the unchanged-miss
            # replay below is a standalone test of conditional sensitivity.
            if channel == "conditional" and label != "aa":
                raw = data.get(("sign", label), missing)[1]
                if signal(data.get(("sign", "aa"), missing)[1], raw) != "DETECTED":
                    status = "INCONCLUSIVE"
            item = dict(
                channel=channel,
                condition=label,
                low_pct=trial["low_pct"],
                center_pct=trial.get("center_pct", trial.get("median_pct")),
                high_pct=trial["high_pct"],
                width_pp=trial["width_pp"],
                status=status,
                mad_pp=None,
                plus=None,
                minus=None,
                offset_plus_008=None,
            )
            if changes is not None:
                item["mad_pp"] = np.median(abs(changes - np.median(changes)))
            if label == "aa" and channel in estimates:
                for key, shift in (("plus", 0.01), ("minus", -0.01)):
                    item[key] = (
                        uniform_replay(baseline, shift) if eligible else "INCONCLUSIVE"
                    )
            if label == "aa" and channel in OFFSETS:
                # Each offset contains only the six groups receiving this hypothetical delay.
                item["offset_plus_008"] = (
                    uniform_replay(baseline, 0.08) if eligible else "INCONCLUSIVE"
                )
            if misses:
                for key in ("miss_low", "miss_median", "miss_high"):
                    item[key] = trial.get(key)
            yield item


def main():
    """Read one raw capture per CPU and export separate physical and replay tables."""
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="contains amd/memory and intel/branch")
    parser.add_argument(
        "--lags",
        action="store_true",
        help="include within-group lag diagnostics for individual sessions",
    )
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument(
        "--mirrored",
        action="store_true",
        help="compare crossover with locally balanced group orientations",
    )
    comparison.add_argument(
        "--history",
        action="store_true",
        help="verify prepared and plain crossover captures",
    )
    args = parser.parse_args()
    arms = HISTORY_ARMS if args.history else PHASE_ARMS
    if args.mirrored:
        arms = MIRRORED_ARMS
    table = (
        Path(__file__).resolve().parents[2]
        / "docs/benchmarks/execution-variance/paired-reads/calibration.csv"
    )
    with table.open() as stream:
        training = list(csv.DictReader(stream))
    physical, intervals, pooled = [], [], []
    for host, work in (("amd", "memory"), ("intel", "branch")):
        root = args.root / host
        verify_files(root, workloads=(work,))
        counts = {
            r["pairs"]
            for n in SESSIONS
            for r in json.loads(
                (root / work / f"session-{n}.json").read_text()
            ).values()
        }
        indices = critical_indices(counts)
        phase_indices = critical_indices(counts, family=FAMILY * 8)
        weights = calibration(training, host, work)
        header = dict(host=host, workload=work)
        sessions = {arm: [] for arm in arms}
        for n in SESSIONS:
            rows, results = replay(
                root,
                work,
                n,
                weights,
                indices,
                phase_indices,
                lags=args.lags,
                arms=arms,
            )
            physical.extend(dict(**header, session=n, **row) for row in rows)
            for arm, data in results.items():
                sessions[arm].append(data)
                intervals.extend(
                    dict(**header, session=n, schedule=arm, **row)
                    for row in decisions(data, lags=args.lags)
                )
            print(host, n, "verified", flush=True)
        for arm, group in sessions.items():
            for name in CHANNELS:
                pooled.append(dict(**header, schedule=arm, **combined(group, name)))
    save(args.root / "physical.csv", physical)
    save(args.root / "intervals.csv", intervals)
    save(args.root / "combined.csv", pooled)


if __name__ == "__main__":
    main()
