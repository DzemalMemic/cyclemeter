"""Audit every scheduled occurrence. Never replace rows from the first process."""

import argparse
import csv
import json
import math
import random
from pathlib import Path
from statistics import median
from study import (
    BRANCH_COST_METHODS,
    HYBRID_METHODS,
    LAYOUT_METHODS,
    METHODS,
    PREDICTOR_METHODS,
    PREPARED_METHODS,
    PROCESS_METHODS,
    SECONDS,
    SESSIONS,
    WINDOWS,
)

NAMES = dict(
    clock="Clock only",
    cyclemeter="Cyclemeter RDPMC",
    prepared="Cyclemeter prepared",
    deferred="Cyclemeter deferred",
    warm="Cyclemeter warm",
    alternating="Cyclemeter alternating",
    shuffled="Cyclemeter shuffled",
    compact="Cyclemeter compact",
    hybrid="Cyclemeter hybrid",
    aligned="Aligned stack",
    reverse="Reverse copy",
    combined="Aligned + reverse",
    google="Google Benchmark",
    ankerl="ankerl::nanobench",
    papi="PAPI",
    likwid="LIKWID Marker API",
    perf="perf stat",
)
HOSTS = {"amd": "ASUS · Ryzen 5 3600XT", "intel": "ThinkPad · Core i7-7500U"}
METRICS = ["latency_ns", "cycles", "instructions"]


# Classifies one sample row as valid, interrupted or missing counters after checking its shape and
# that each value is finite and non-negative, raising on malformed data.
def status(method, row):
    if (
        len(row) != 4
        or row[3] not in (0, 1)
        or any(not math.isfinite(x) or x < 0 for x in row[:3])
        or not row[0]
    ):
        raise ValueError("invalid sample")
    if not row[3]:
        return "interrupted"
    if method != "clock" and not all(row[1:3]):
        return "missing counters"
    return "valid"


# Yields grouped session, method, elapsed and rows tuples by replaying the scheduler's shuffled
# order and verifying every logged process matches its expected slot.
def capture(lines, sessions=SESSIONS, methods=METHODS):
    stream = iter(lines)
    for session in range(1, sessions + 1):
        cells = {m: [] for m in methods}
        elapsed = dict.fromkeys(methods, 0.0)
        rng = random.Random(20261226 + session)
        while min(elapsed.values()) < SECONDS:
            order = [m for m in methods if elapsed[m] < SECONDS]
            rng.shuffle(order)
            for m in order:
                n, tool, seconds, rows = (
                    json.loads(next(stream, "null") or "null") or (None,) * 4
                )
                if (
                    n != session
                    or m != tool
                    or not 0 < seconds < 60
                    or len(rows) != WINDOWS
                ):
                    raise ValueError("invalid or missing scheduled process")
                elapsed[m] += seconds
                cells[m].extend(rows)
        for method in methods:
            yield session, method, elapsed[method], cells[method]
    if next(stream, None) is not None:
        raise ValueError("extra process after stopping condition")


# Summarize one method in one session. Require at least 24 valid sorts and 90% coverage. Compute
# each metric from the valid rows, retaining all rows in the coverage denominator.
def summary(method, rows):
    clean = [r for r in rows if status(method, r) == "valid"]
    result = dict(
        total=len(rows),
        valid=len(clean),
        status="OK"
        if len(clean) >= 24 and len(clean) * 10 >= 9 * len(rows)
        else "INCONCLUSIVE",
    )
    for i, key in enumerate(METRICS):
        values = sorted(row[i] for row in clean) if method != "clock" or i == 0 else []
        mid = median(values) if values else None
        result[key] = mid
        result[key + "_p95"] = (
            values[math.ceil(0.95 * len(values)) - 1] if values else None
        )
        result[key + "_mad_pct"] = (
            100 * median(abs(x - mid) for x in values) / mid if values else None
        )
    return result


def process_dispersion(method, rows):
    """Keep original ten-sort boundaries even when a process loses every counter."""
    if len(rows) % WINDOWS:
        raise ValueError("partial QuickSort process")
    centers = []
    within = []
    valid_processes = 0
    for start in range(0, len(rows), WINDOWS):
        cycles = [
            r[1] for r in rows[start : start + WINDOWS] if status(method, r) == "valid"
        ]
        if not cycles:
            continue
        valid_processes += 1
        if method == "clock":
            continue
        centers.append(median(cycles))
        if len(cycles) >= 2:
            within.append(relative_mad(cycles))
    return dict(
        process_count=valid_processes,
        process_cycles_mad_pct=relative_mad(centers) if len(centers) >= 2 else None,
        within_cycles_mad_pct=median(within) if within else None,
    )


# Returns the median absolute deviation expressed as a percentage of the median, used as a robust
# dispersion measure for cycle counts.
def relative_mad(values):
    center = median(values)
    return 100 * median(abs(x - center) for x in values) / center


# Writes rows as CSV with a header to the given path using DictWriter with a unix line terminator so
# outputs stay reproducible across platforms.
def write(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# Streams audited sessions from samples.jsonl, optionally replacing session 1 on both hosts with the
# audited content of repeat-1.jsonl while still validating the superseded rows.
def measurements(directory, repeat_first, methods=METHODS):
    with (directory / "samples.jsonl").open() as raw:
        if repeat_first:
            with (directory / "repeat-1.jsonl").open() as repeat:
                yield from capture(repeat, sessions=1, methods=methods)
        for session in capture(raw, methods=methods):
            if repeat_first and session[0] == 1:
                # The entire session was superseded due to CPU contention.
                # Audit its schedule and sample format even though it has no votes.
                for row in session[3]:
                    status(session[1], row)
                continue
            yield session


# Builds sessions, processes, first-ten and overall summary tables across both hosts and selected
# methods, writing four CSV files under the target directory.
def report(root, target, repeat_first=False, methods=METHODS):
    sessions = []
    processes = []
    first = []
    overall = []
    for host in HOSTS:
        for n, m, elapsed, rows in measurements(root / host, repeat_first, methods):
            sessions.append(
                dict(
                    host=host,
                    tool=m,
                    session=n,
                    seconds=elapsed,
                    **summary(m, rows),
                )
            )
            processes.append(
                dict(
                    host=host,
                    tool=m,
                    session=n,
                    status=sessions[-1]["status"],
                    **process_dispersion(m, rows),
                )
            )
            if n == 1:
                for i, row in enumerate(rows[:WINDOWS], 1):
                    first.append(
                        dict(
                            host=host,
                            tool=m,
                            run=i,
                            latency_ns=row[0],
                            cycles=row[1] or None,
                            instructions=row[2] or None,
                            status=status(m, row),
                        )
                    )
        for m in methods:
            group = [s for s in sessions if s["host"] == host and s["tool"] == m]
            valid = sum(s["valid"] for s in group)
            total = sum(s["total"] for s in group)
            enough = sum(s["status"] == "OK" for s in group)
            info = dict(
                host=host,
                tool=m,
                valid=valid,
                total=total,
                eligible_sessions=enough,
                status="OK" if enough == SESSIONS else "INCONCLUSIVE",
                valid_per_s=valid / sum(s["seconds"] for s in group),
            )
            for k in METRICS:
                for suffix in ("", "_p95", "_mad_pct"):
                    values = [s[k + suffix] for s in group]
                    info[k + suffix] = median(values) if None not in values else None
                vals = [s[k] for s in group]
                info[k + "_span_pct"] = (
                    100 * (max(vals) - min(vals)) / median(vals)
                    if None not in vals
                    else None
                )
            overall.append(info)
    target.mkdir(exist_ok=True, parents=True)
    for name, data in (
        ("sessions", sessions),
        ("processes", processes),
        ("first-ten", first),
        ("summary", overall),
    ):
        write(target / (name + ".csv"), data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument(
        "--repeat-first",
        action="store_true",
        help="Replace session 1 as a whole on both hosts with an audited repeat-1.jsonl",
    )
    schedule = parser.add_mutually_exclusive_group()
    schedule.add_argument(
        "--prepared",
        action="store_true",
        help="Audit the extra Cyclemeter preparation arm",
    )
    schedule.add_argument(
        "--process-study",
        action="store_true",
        help="Include prepared and deferred QuickSort measurements",
    )
    schedule.add_argument(
        "--predictor-study",
        action="store_true",
        help="Include extended warm-up and two balanced branch histories",
    )
    schedule.add_argument(
        "--branch-cost",
        action="store_true",
        help="Compare Cyclemeter paths with full and compact branch histories",
    )
    schedule.add_argument(
        "--hybrid-study",
        action="store_true",
        help="Include the hybrid branch history alongside the branch cost controls",
    )
    schedule.add_argument(
        "--layout-study",
        action="store_true",
        help="Compare compact with stack alignment, reverse block copies and both",
    )
    args = parser.parse_args()
    methods = PREPARED_METHODS if args.prepared else METHODS
    if args.process_study:
        methods = PROCESS_METHODS
    elif args.predictor_study:
        methods = PREDICTOR_METHODS
    elif args.branch_cost:
        methods = BRANCH_COST_METHODS
    elif args.hybrid_study:
        methods = HYBRID_METHODS
    elif args.layout_study:
        methods = LAYOUT_METHODS
    report(
        args.root,
        args.target,
        args.repeat_first,
        methods,
    )
