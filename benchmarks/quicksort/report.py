"""Audit every scheduled occurrence. Never replace rows from the first process."""

import argparse
import csv
import json
import math
import random
from pathlib import Path
from statistics import median
from study import METHODS, SECONDS, SESSIONS, WINDOWS

NAMES = dict(
    clock="Clock only",
    cyclemeter="Cyclemeter RDPMC",
    google="Google Benchmark",
    ankerl="ankerl::nanobench",
    papi="PAPI",
    likwid="LIKWID Marker API",
    perf="perf stat",
)
HOSTS = {"amd": "ASUS · Ryzen 5 3600XT", "intel": "ThinkPad · Core i7-7500U"}
METRICS = ["latency_ns", "cycles", "instructions"]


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


def capture(lines, sessions=SESSIONS):
    stream = iter(lines)
    for session in range(1, sessions + 1):
        cells = {m: [] for m in METHODS}
        elapsed = dict.fromkeys(METHODS, 0.0)
        rng = random.Random(20261226 + session)
        while min(elapsed.values()) < SECONDS:
            order = [m for m in METHODS if elapsed[m] < SECONDS]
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
        for method in METHODS:
            yield session, method, elapsed[method], cells[method]
    if next(stream, None) is not None:
        raise ValueError("extra process after stopping condition")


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


def write(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def measurements(directory, repeat_first):
    with (directory / "samples.jsonl").open() as raw:
        if repeat_first:
            with (directory / "repeat-1.jsonl").open() as repeat:
                yield from capture(repeat, sessions=1)
        for session in capture(raw):
            if repeat_first and session[0] == 1:
                # The entire session was superseded due to CPU contention.
                # Audit its schedule and sample format even though it has no votes.
                for row in session[3]:
                    status(session[1], row)
                continue
            yield session


def report(root, target, repeat_first=False):
    sessions = []
    first = []
    overall = []
    for host in HOSTS:
        for n, m, elapsed, rows in measurements(root / host, repeat_first):
            sessions.append(
                dict(
                    host=host,
                    tool=m,
                    session=n,
                    seconds=elapsed,
                    **summary(m, rows),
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
        for m in METHODS:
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
    args = parser.parse_args()
    report(args.root, args.target, args.repeat_first)
