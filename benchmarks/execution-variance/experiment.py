"""Decode historical window schedules and score the 18-second study conditions."""

import math
import statistics

from compare_reports import median_interval
from state_study import STRATEGIES, match_group

MODES = ("public", "48", "12", "4", "1", "adjacent", "adaptive")
PAIR_MODES = ("adjacent", "quartet", "group", "primed")
LOCALITY_MODES = (*PAIR_MODES, "adaptive")
WORKLOADS = ("arithmetic", "branch", "memory")
CASES = (10000, 10001)
BUDGET = 18.0
FAMILY = 504
SEED = 25131100


# Maps a mode name to its window size label, returning 1 for pairwise and strategy modes and 48 for
# the public mode, otherwise the mode string itself.
def window_size(mode):
    if mode in PAIR_MODES or mode in STRATEGIES:
        return "1"
    return "48" if mode == "public" else mode


# Parses a process's raw window records, checks the ABBA/BAAB schedule, replays the reported percent
# change from pair log ratios and returns the median effect or None if too few groups are complete.
def decode(mode, raw, extended=False):
    groups = raw.splitlines()
    size = window_size(mode)
    expected = 192 if extended else 48 // int(size)
    adjacent_logs = []
    if len(groups) != expected:
        raise ValueError("incomplete process record")
    estimates = []
    for group in groups:
        fields = group.split()
        if mode in ("conditioned", "matched"):
            probes = list(map(float, fields[18:]))
            if len(probes) != 16 or not all(
                math.isfinite(v) and v >= 0 for v in probes
            ):
                raise ValueError("invalid probe vector")
            fields = fields[:18]
        order, *data, value = fields
        counts = list(map(float, data))
        if len(counts) != 16 or not all(math.isfinite(v) and v >= 0 for v in counts):
            raise ValueError("invalid count vector")
        if len(order) != 16 or sorted(order[i : i + 4] for i in range(0, 16, 4)) != [
            "ABBA",
            "ABBA",
            "BAAB",
            "BAAB",
        ]:
            raise ValueError("invalid schedule")
        if mode in ("conditioned", "matched") and any(
            c and not p for c, p in zip(counts, probes)
        ):
            raise ValueError("measurement without valid reference")
        logs = []
        group_pairs = []
        for i in range(0, 16, 4):
            if min(counts[i : i + 4]) <= 0:
                continue
            a, b = [
                sum(counts[j] for j in range(i, i + 4) if order[j] == side)
                for side in "AB"
            ]
            logs.append(math.log(b / a))
            if mode in PAIR_MODES or mode == "conditioned":
                for j in (i, i + 2):
                    left, right = counts[j : j + 2]
                    ratio = right / left if order[j] == "A" else left / right
                    group_pairs.append(math.log(ratio))
        if len(logs) < 3:
            if value != "unavailable":
                raise ValueError("missing data reported as valid")
            continue
        estimate = statistics.median(logs)
        if not math.isclose(
            100 * math.expm1(estimate), float(value), abs_tol=1e-10, rel_tol=1e-12
        ):
            raise ValueError("counter replay mismatch")
        estimates.append(estimate)
        if mode == "matched":
            group_pairs = match_group(order, counts, probes)
        adjacent_logs.extend(group_pairs)
    if 10 * len(estimates) < 9 * expected:
        return None
    return 100 * math.expm1(
        statistics.median(
            adjacent_logs if mode in PAIR_MODES or mode in STRATEGIES else estimates
        )
    )


# Aggregates per-process votes into attempt count, valid pairs, elapsed seconds and the
# family-adjusted median interval, labeling the group as DETECTED, A/A OUTSIDE ZERO or INCONCLUSIVE.
def summarize(records, case, pilot_cost=0.0):
    changes = [value for elapsed, value in records if value is not None]
    count = len(changes)
    total = pilot_cost + sum(elapsed for elapsed, value in records)
    result = dict(
        attempts=len(records), pairs=count, elapsed_s=total, status="INCONCLUSIVE"
    )
    if count < 24 or 10 * count < 9 * len(records) or total < BUDGET:
        return result
    lo, mid, hi = median_interval(changes, FAMILY)
    result.update(low_pct=lo, median_pct=mid, high_pct=hi, width_pp=hi - lo)
    if case == 10000 and not lo <= 0 <= hi:
        result["status"] = "A/A OUTSIDE ZERO"
    elif case == 10001 and lo > 0:
        result["status"] = "DETECTED"
    return result
