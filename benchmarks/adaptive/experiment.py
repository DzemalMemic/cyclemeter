"""Subdivide 48 calls/window without changing the 768 calls per process."""

import json
import math
import random
import statistics
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from compare_reports import median_interval

MODES = ("public", "48", "12", "4", "1", "adaptive")
WORKLOADS = ("arithmetic", "branch", "memory")
CASES = (10000, 10001)
BUDGET = 18.0
FAMILY = 504
SEED = 25131100


# Validate each embedded group result against the median of its valid log ratios. With at least 90%
# usable groups, combine their medians into one process estimate, optionally trimming both tails.
def decode(mode, raw, trimmed=False):
    groups = raw.splitlines()
    expected = 1 if mode == "public" else 48 // int(mode)
    if len(groups) != expected:
        raise ValueError("incomplete process record")
    estimates = []
    for group in groups:
        order, *data, value = group.split()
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
        logs = []
        for i in range(0, 16, 4):
            if min(counts[i : i + 4]) <= 0:
                continue
            a, b = [
                sum(counts[j] for j in range(i, i + 4) if order[j] == side)
                for side in "AB"
            ]
            logs.append(math.log(b / a))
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
    if 10 * len(estimates) < 9 * expected:
        return None
    if trimmed and len(estimates) >= 10:
        tail = len(estimates) // 5
        return 100 * math.expm1(statistics.fmean(sorted(estimates)[tail:-tail]))
    return 100 * math.expm1(statistics.median(estimates))


# Only sizes 1 and 4 qualify. Require nine valid pairs and a trimmed 75th-percentile absolute
# log error strictly below 80% of the corresponding error for the median.
def prefer_trimmed(size, trials):
    """Freeze the process estimator using only the selected window's A/A pilot."""
    if size not in ("1", "4"):
        return False
    pairs = [(value, decode(size, raw, trimmed=True)) for _, _, value, raw in trials]
    valid = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len(valid) < 9:
        return False

    # Returns the 75th-percentile absolute log-error across the valid pilot trials for either the
    # median estimate (index 0) or the trimmed estimate (index 1).
    def error(index):
        values = sorted(abs(math.log1p(pair[index] / 100)) for pair in valid)
        return values[math.ceil(0.75 * len(values)) - 1]

    return error(1) < 0.8 * error(0)


# Aggregates paired runs for one cell, enforces the 24 pairs, 90% coverage, and 18 s budget gates,
# and classifies the sign-test interval as DETECTED, A/A OUTSIDE ZERO, or INCONCLUSIVE.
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


# Invokes the ./windows binary for one process, cross-checks the library's reported value against a
# Python decode of the same raw record, and returns the raw text and value.
def collect(mode, workload, case, seed, trimmed=False):
    raw = subprocess.check_output(
        ["./windows", mode, workload, str(case), str(seed)]
        + (["trimmed"] if trimmed else []),
        text=True,
        timeout=4,
    )
    raw, result = raw.rstrip().rsplit("\n", 1)
    value = decode(mode, raw, trimmed)
    if (value is None) != (result == "unavailable") or (
        value is not None and not math.isclose(value, float(result), abs_tol=1e-10)
    ):
        raise ValueError("library group estimate disagrees with independent replay")
    return raw, None if value is None else float(result)


# Runs ten shuffled rounds across the four window sizes, feeds the per-size totals back into
# ./windows select, writes the plan JSON, and returns the chosen size, pilot cost, and trimmed flag.
def pilot(n, workload, rng, adaptive_center=False):
    sizes = ["1", "4", "12", "48"]
    attempts = {k: [] for k in sizes}
    start = time.monotonic()
    for _ in range(10):
        order = sizes[:]
        rng.shuffle(order)
        seed = rng.randrange(1, 2**32)
        for size in order:
            before = time.monotonic_ns()
            raw, value = collect(size, workload, 10000, seed)
            attempts[size].append([time.monotonic_ns() - before, seed, value, raw])
    lines = []
    for size in sizes:
        trials = attempts[size]
        lines.append(
            str(sum(t[0] for t in trials))
            + " "
            + " ".join("missing" if r[2] is None else str(r[2]) for r in trials)
        )
    selected = subprocess.check_output(
        ["./windows", "select"], input="\n".join(lines) + "\n", text=True, timeout=4
    ).strip()
    if selected not in sizes + ["0"]:
        raise RuntimeError("invalid size")
    trimmed = (
        adaptive_center
        and selected != "0"
        and prefer_trimmed(selected, attempts[selected])
    )
    cost = time.monotonic() - start
    Path(f"pilot-{n}-{workload}.json").write_text(
        json.dumps(
            dict(
                cost=cost,
                selected=selected,
                trials=attempts,
                adaptive_center=adaptive_center,
                trimmed=trimmed,
            )
        )
    )
    print("Selected", workload, selected, "pilot", cost, flush=True)
    return selected, cost, trimmed


# Runs one labeled session where every eligible (mode, workload, case) cell is driven block by block
# to the 18 s budget and the per-cell summaries are written next to the raw JSONL log.
def session(number, adaptive_center=False, cases=CASES):
    rng = random.Random(SEED + number)
    groups = defaultdict(list)
    elapsed = {(m, w, c): 0.0 for m in MODES for w in WORKLOADS for c in cases}
    plans = {w: pilot(number, w, rng, adaptive_center) for w in WORKLOADS}
    for w, (mode, cost, _) in plans.items():
        for case in cases:
            elapsed["adaptive", w, case] = cost if mode != "0" else BUDGET
    with open(f"session-{number}.jsonl", "x") as stream:
        block = 0
        while min(elapsed.values()) < BUDGET:
            block += 1
            keys = [key for key, t in elapsed.items() if t < BUDGET]
            rng.shuffle(keys)
            seeds = {(w, c): rng.randrange(1, 2**32) for w in WORKLOADS for c in cases}
            for key in keys:
                m, w, c = key
                seed = seeds[w, c]
                start = time.monotonic()
                raw, change = collect(
                    plans[w][0] if m == "adaptive" else m,
                    w,
                    c,
                    seed,
                    m == "adaptive" and plans[w][2],
                )
                cost = time.monotonic() - start
                elapsed[key] += cost
                groups[key].append((cost, change))
                print(
                    json.dumps(
                        [m, w, c, block, seed, cost, change, raw], allow_nan=False
                    ),
                    file=stream,
                )
    results = {}
    for m, w, c in elapsed:
        rows = groups[m, w, c]
        pilot_cost = plans[w][1] if m == "adaptive" else 0
        results[f"{m}/{w}/{c}"] = summarize(rows, c, pilot_cost)
    Path(f"session-{number}.json").write_text(
        json.dumps(results, allow_nan=False, indent=2)
    )
    print(
        "Finished",
        number,
        [(k, r["status"]) for k, r in results.items() if r["status"] != "INCONCLUSIVE"],
        flush=True,
    )


# Smoke-test case 11000 for the fixed choices before starting the repeated experiment so the
# campaign can catch an implausible response early.
def main():
    for mode in MODES[:-1]:
        for workload in WORKLOADS:
            shifts = [collect(mode, workload, 11000, SEED + i)[1] for i in range(8)]
            valid = [x for x in shifts if x is not None]
            if len(valid) < 3 or not 3 < statistics.median(valid) < 35:
                raise ValueError((mode, workload, shifts))
            print("Pilot", mode, workload, valid, flush=True)
    for n in range(1, 7):
        if n > 1:
            time.sleep(20)
        print(f"Session {n}/6 started", flush=True)
        session(n)


if __name__ == "__main__":
    main()
