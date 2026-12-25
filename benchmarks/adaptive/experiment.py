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


def decode(mode, raw):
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
    return 100 * math.expm1(statistics.median(estimates))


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


def collect(mode, workload, case, seed):
    raw = subprocess.check_output(
        ["./windows", mode, workload, str(case), str(seed)], text=True, timeout=4
    )
    raw, result = raw.rstrip().rsplit("\n", 1)
    value = decode(mode, raw)
    if (value is None) != (result == "unavailable") or (
        value is not None and not math.isclose(value, float(result), abs_tol=1e-10)
    ):
        raise ValueError("library group estimate disagrees with independent replay")
    return raw, None if value is None else float(result)


def pilot(n, workload, rng):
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
    cost = time.monotonic() - start
    if selected not in sizes + ["0"]:
        raise RuntimeError("invalid size")
    Path(f"pilot-{n}-{workload}.json").write_text(
        json.dumps(dict(cost=cost, selected=selected, trials=attempts))
    )
    print("Selected", workload, selected, "pilot", cost, flush=True)
    return selected, cost


def session(number):
    rng = random.Random(SEED + number)
    groups = defaultdict(list)
    elapsed = {(m, w, c): 0.0 for m in MODES for w in WORKLOADS for c in CASES}
    plans = {w: pilot(number, w, rng) for w in WORKLOADS}
    for w, (mode, cost) in plans.items():
        for case in CASES:
            elapsed["adaptive", w, case] = cost if mode != "0" else BUDGET
    with open(f"session-{number}.jsonl", "x") as stream:
        block = 0
        while min(elapsed.values()) < BUDGET:
            block += 1
            keys = [key for key, t in elapsed.items() if t < BUDGET]
            rng.shuffle(keys)
            seeds = {(w, c): rng.randrange(1, 2**32) for w in WORKLOADS for c in CASES}
            for key in keys:
                m, w, c = key
                seed = seeds[w, c]
                start = time.monotonic()
                raw, change = collect(plans[w][0] if m == "adaptive" else m, w, c, seed)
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
