"""Verify six session manifests and retain every condition and time block."""

import argparse
import csv
import json
import math
from pathlib import Path
import random
from statistics import median

from run import MODES, SEEDS, WORKS


def save(path, rows):
    if not rows:
        raise ValueError("empty dataset")
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify(condition, path, key):
    name, extra = condition
    lines = path.read_text().splitlines()
    tag, calls, n, elapsed, *metrics = lines[-1].split()
    calls, n, elapsed = int(calls), int(n), float(elapsed)
    if not 18 <= elapsed < 58 or not 0 <= n <= calls or calls == 0:
        raise ValueError(f"bad budget or population {path}")
    if name in MODES:
        if tag != "overhead" or not n or len(lines) != 1:
            raise ValueError(f"missing overhead {path}")
        typical, batch_tail, worst, samples, tail = metrics
        if not (
            0 < float(typical) <= float(batch_tail) <= float(worst) < math.inf
            and int(samples) == calls // 8193
            and 0 < float(tail) < math.inf
        ):
            raise ValueError(f"inconsistent overhead {path}")
        return dict(
            **key,
            mode=name,
            elapsed_s=elapsed,
            calls=calls,
            valid=n,
            median_batch_ns=typical,
            p999_batch_ns=batch_tail,
            worst_batch_ns=worst,
            timed_calls=samples,
            p999_clock_inclusive_ns=tail,
            tail_status="DESCRIPTIVE" if int(samples) >= 10000 else "INCONCLUSIVE",
        ), []
    if tag != "done" or len(lines) != 37 or metrics:
        raise ValueError(f"bad work blocks {path}")
    blocks = []
    for expected, line in enumerate(lines[:-1], 1):
        block, accepted, ca, cb, ia, ib, ta, tb = map(int, line.split())
        totals = (ca, cb, ia, ib, ta, tb)
        if (
            block != expected
            or accepted < 0
            or min(totals) < 0
            or (accepted and min(totals) == 0)
            or (not accepted and any(totals))
        ):
            raise ValueError(f"inconsistent work totals {path}")
        blocks.append(
            dict(
                **key,
                work=name,
                extra=extra,
                block=block,
                accepted=accepted,
                cycles_a=ca,
                cycles_b=cb,
                instructions_a=ia,
                instructions_b=ib,
                ns_a=ta,
                ns_b=tb,
            )
        )
    accepted = sum(b["accepted"] for b in blocks)
    if accepted + n != calls:
        raise ValueError(f"quartet accounting {path}")
    row = dict(
        **key,
        work=name,
        extra=extra,
        elapsed_s=elapsed,
        attempts=calls,
        rejected=n,
        complete_blocks=sum(b["accepted"] > 0 for b in blocks),
    )
    for metric in ("cycles", "instructions", "ns"):
        baseline, candidate = (
            sum(b[f"{metric}_{side}"] for b in blocks) for side in ("a", "b")
        )
        row[f"{metric}_a"] = baseline / (2 * accepted) if accepted else None
        row[f"{metric}_b"] = candidate / (2 * accepted) if accepted else None
        row[f"{metric}_change_pct"] = (
            100 * (candidate - baseline) / baseline if accepted else None
        )
    return row, blocks


def sessions(root, host):
    expected_cpu = {"amd": (2, 8), "intel": (3, 1)}[host]
    for index, seed in enumerate(SEEDS, 1):
        folder = root / host / f"session-{index}"
        manifest = json.loads((folder / "manifest.json").read_text())
        order = [[name, extra] for name in WORKS for extra in (0, 1)] + [
            [name, 0] for name in MODES
        ]
        random.Random(seed).shuffle(order)
        if manifest != dict(
            seed=seed,
            budget=18,
            order=order,
            cpu=expected_cpu[0],
            sibling=expected_cpu[1],
        ):
            raise ValueError(f"invalid manifest {folder}")
        if {p.name for p in folder.glob("*.txt")} != {
            f"{name}-{extra}.txt" for name, extra in order
        }:
            raise ValueError(f"unexpected conditions {folder}")
        for position, (name, extra) in enumerate(order, 1):
            key = dict(host=host, session=index, seed=seed, position=position)
            yield verify((name, extra), folder / f"{name}-{extra}.txt", key)


def describe(data):
    for host in ("amd", "intel"):
        for name in WORKS:
            record = dict(host=host, work=name)
            for extra in (0, 1):
                rows = [
                    r
                    for r in data
                    if r["host"] == host and r["work"] == name and r["extra"] == extra
                ]
                if len(rows) != 6:
                    raise ValueError("missing sessions")
                changes = [r["cycles_change_pct"] for r in rows]
                arm = "ab" if extra else "aa"
                complete = all(r["complete_blocks"] == 36 for r in rows)
                for label, stat in (("min", min), ("median", median), ("max", max)):
                    record[f"{arm}_{label}_pct"] = stat(changes) if complete else None
            # Six independent sessions cannot support a simultaneous 95% sign interval
            # over the 30 conditions per host. Preserve the descriptive range only.
            record["family_verdict"] = "INCONCLUSIVE"
            yield record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    measurements, overheads, blocks = [], [], []
    for host in ("amd", "intel"):
        for row, window in sessions(args.captures, host):
            if window:
                measurements.append(row)
                blocks.extend(window)
            else:
                overheads.append(row)
    args.output.mkdir(parents=True, exist_ok=True)
    save(args.output / "measurements.csv", measurements)
    save(args.output / "overhead.csv", overheads)
    save(args.output / "blocks.csv", blocks)
    save(args.output / "ranges.csv", list(describe(measurements)))


if __name__ == "__main__":
    main()
