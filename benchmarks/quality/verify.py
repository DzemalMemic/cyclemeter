"""Regenerate session tables from the two quality campaign directories."""

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
import random
import sys
from statistics import median

import audit as adaptive
from campaign import BUDGET, METHODS, TUNED_METHODS
from report import status


# Writes one CSV file per set of record dicts using the first record's keys as the header, keeping
# deterministic line endings for diffable outputs.
def save(name, records):
    with open(name + ".csv", "w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=records[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


# Divide the median absolute deviation by the median and express it as a percentage. For QuickSort,
# the inputs are the cycle medians from individual processes.
def relative_mad(values):
    center = median(values)
    return 100 * median(abs(x - center) for x in values) / center


# Replays the same seeded block scheduler that campaign.session() used to confirm each
# quality-N.jsonl line matches the expected method, seed, and timing bounds, returning per-method
# rows.
def read_rounds(path, number, methods=METHODS):
    groups = defaultdict(list)
    spent = dict.fromkeys(methods, 0.0)
    rng = random.Random(25131100 + number)
    with path.open() as stream:
        while min(spent.values()) < BUDGET:
            pending = [m for m in methods if spent[m] < BUDGET]
            rng.shuffle(pending)
            seed = rng.randrange(1, 2**32)
            for m in pending:
                line = stream.readline()
                if not line:
                    raise ValueError("incomplete session")
                method, seconds, actual_seed, data = json.loads(line)
                if method != m or actual_seed != seed or not 0 < seconds <= 10:
                    raise ValueError("schedule mismatch")
                spent[m] += seconds
                groups[m].append(data)
        if stream.readline():
            raise ValueError("unexpected extra attempt")
    return spent, groups


# Require ten sorts per process, at least 24 valid sorts and 90% total coverage. Compute latency,
# cycles and instructions over valid sorts. Measure between-process spread as the relative MAD of
# per-process cycle medians, omitting processes with no valid sorts.
def quicksort(rows):
    samples = [[r for r in batch if status("compact", r) == "valid"] for batch in rows]
    if any(len(batch) != 10 for batch in rows):
        raise ValueError("missing sort")
    valid = [row for batch in samples for row in batch]
    centers = [median(row[1] for row in batch) for batch in samples if batch]
    coverage = len(valid) / (10 * len(rows))
    ok = coverage >= 0.90 and len(valid) >= 24
    return dict(
        valid=len(valid),
        attempted=10 * len(rows),
        status="OK" if ok else "INCONCLUSIVE",
        latency_us=median(r[0] for r in valid) / 1000 if ok else None,
        cycles=median(r[1] for r in valid) if ok else None,
        instructions=median(r[2] for r in valid) if ok else None,
        between_pct=relative_mad(centers) if ok else None,
    )


# Validates the invariants of empty-pair or tick-accounting rows, enforces the 24-valid and 90%
# coverage gates, and returns median timing statistics for the quality CSVs.
def timing(rows, kind):
    values = [list(map(float, data)) for data in rows]
    if not all(math.isfinite(v) and v >= 0 for data in values for v in data):
        raise ValueError("invalid timing")
    if kind == "empty":
        if any(len(r) != 9 or r[0] != 2 or r[6] + r[7] != 302000 for r in values):
            raise ValueError("empty pair count mismatch")
        indices = {"snapshot_ns": 2, "capture_ns": 3, "pair_ns": 5}
        valid = sum(int(r[6]) for r in values)
        total = len(values) * 302000
    else:
        for r in values:
            if (
                len(r) != 14
                or r[7] + r[8] != 1000000
                or r[7] != r[9] + r[12]
                or r[10] != r[11]
                or not 0 < r[10] <= r[12]
                or not r[1] <= r[2] <= r[3]
            ):
                raise ValueError("inconsistent tick accounting")
        indices = {"ns_per_tick": 0, "p99_ns": 1, "p999_ns": 2, "p9999_ns": 3}
        valid = sum(int(r[10]) for r in values)
        total = sum(int(r[7]) for r in values)
    ok = valid >= 24 and valid >= 0.9 * total
    return dict(
        valid=valid,
        attempted=total,
        status="OK" if ok else "INCONCLUSIVE",
        **{
            key: median(row[i] for row in values) if ok else None
            for key, i in indices.items()
        },
    )


def median_reference(host, cells):
    """Replay the exact same processes through the original estimator without changing decisions."""
    for n in sorted({row["session"] for row in cells}):
        selected = {(r["workload"], r["case"]): r for r in cells if r["session"] == n}
        rows = defaultdict(list)
        with (Path(host) / f"session-{n}.jsonl").open() as stream:
            for line in stream:
                _, work, case, _, _, elapsed, _, raw = json.loads(line)
                key = work, case
                change = adaptive.decode(selected[key]["chosen"], raw)
                rows[key].append((elapsed, change))
        for key, cell in selected.items():
            baseline = adaptive.summarize(rows[key], cell["case"], cell["pilot_s"])
            if cell["center"] == "median" and "low_pct" in cell:
                for field in ("low_pct", "high_pct"):
                    assert math.isclose(baseline[field], cell[field], abs_tol=1e-10)
            yield dict(
                host=host,
                session=n,
                workload=key[0],
                case=key[1],
                center=cell["center"],
                median_low=baseline.get("low_pct"),
                median_high=baseline.get("high_pct"),
                median_width=baseline.get("width_pp"),
                chosen_width=cell.get("width_pp"),
            )


# Audits the adaptive control sessions for both hosts, assembles the paired quality-session tables,
# optionally handles the tuned holdout and median-reference outputs, and writes the per-category
# CSVs.
def main(tuned=False):
    if not __debug__:
        raise RuntimeError("enable assertions for the adaptive audit")
    adaptive.MODES = ("adaptive",)
    outputs = defaultdict(list)
    windows = []
    holdouts = []
    methods = TUNED_METHODS if tuned else METHODS
    for host in ("amd", "intel"):
        root = Path(host)
        controls = adaptive.audit(host)
        assert len(controls) == 36
        if tuned:
            extra = adaptive.audit(host, cases=(10000,), sessions=range(7, 13))
            assert len(extra) == 18
            for item in controls + extra:
                pilot = json.loads(
                    (
                        root / f"pilot-{item['session']}-{item['workload']}.json"
                    ).read_text()
                )
                assert pilot["adaptive_center"] is True
                item["center"] = "trimmed" if pilot["trimmed"] else "median"
            outputs["median-reference"].extend(median_reference(host, controls + extra))
            for row in extra:
                row["decision"] = (
                    "CENTERED"
                    if "low_pct" in row and row["low_pct"] <= 0 <= row["high_pct"]
                    else "INCONCLUSIVE"
                )
            holdouts.extend(extra)
        for item in controls:
            aa = next(
                c
                for c in controls
                if c["workload"] == item["workload"]
                and c["session"] == item["session"]
                and c["case"] == 10000
            )
            centered = "low_pct" in aa and aa["low_pct"] <= 0 <= aa["high_pct"]
            item["decision"] = (
                ("CENTERED" if centered else "INCONCLUSIVE")
                if item["case"] == 10000
                else (
                    "DETECTED"
                    if centered and item["status"] == "DETECTED"
                    else "INCONCLUSIVE"
                )
            )
            windows.append(item)
        for number in range(1, 7):
            spent, groups = read_rounds(
                root / f"quality-{number}.jsonl", number, methods
            )
            checksums = set()
            for method, rows in groups.items():
                build, kind = method.split("/")
                common = dict(
                    host=host,
                    session=number,
                    method=method,
                    seconds=spent[method],
                    processes=len(rows),
                )
                if kind in ("quicksort", "packed"):
                    if kind == "packed":
                        build = "packed"
                    kind = "quicksort"
                    result = quicksort(rows)
                    if number == 1:
                        for i, row in enumerate(rows[0], 1):
                            outputs["first-ten"].append(
                                dict(
                                    host=host,
                                    build=build,
                                    sort=i,
                                    ns=row[0],
                                    cycles=row[1],
                                    instructions=row[2],
                                    status=status("compact", row),
                                )
                            )
                else:
                    result = timing(rows, kind)
                    if kind != "empty":
                        checksums.update(r[-1] for r in rows)
                        kind = "ticks"
                outputs[kind].append(dict(**common, **result))
            assert len(checksums) == 1
    for key, records in outputs.items():
        save(key, records)
    fields = "host session mode chosen pilot_s workload case pairs attempts elapsed_s low_pct median_pct high_pct width_pp status replay decision"
    if tuned:
        fields += " center"
        adaptive.save("holdouts.csv", holdouts, fields)
    adaptive.save("windows.csv", windows, fields)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--tuned"]):
        raise SystemExit("usage: verify.py [--tuned]")
    main(tuned=bool(sys.argv[1:]))
