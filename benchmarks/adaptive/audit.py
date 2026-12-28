"""Verify both sets of raw process logs and export session verdicts."""

import csv
import json
import math
from collections import defaultdict
from itertools import product
from pathlib import Path
from experiment import (
    CASES,
    MODES,
    WORKLOADS,
    BUDGET,
    decode,
    summarize,
)


# Writes dict rows as CSV using a space-separated fieldnames string, letting callers export one
# audit table per filename without repeating DictWriter boilerplate.
def save(name, rows, fields):
    with open(name, "w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields.split(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# Replay each pilot. Weight the 75th percentile of absolute log error by the square root of total
# elapsed seconds per usable attempt. Verify the stored cost bound, selected size and trimming
# decision.
def verify_plan(path):
    plan = json.loads(path.read_text())
    ranks = []
    times = 0
    for size, attempts in plan["trials"].items():
        assert len(attempts) == 10
        diffs = []
        elapsed = 0
        for ns, seed, value, raw in attempts:
            elapsed += ns
            actual = decode(size, raw)
            if actual is None:
                assert value is None
                continue
            assert math.isclose(value, actual, abs_tol=1e-10)
            diffs.append(abs(math.log1p(value / 100)))
        times += elapsed
        if len(diffs) >= 9:
            score = sorted(diffs)[math.ceil(0.75 * len(diffs)) - 1] * math.sqrt(
                elapsed * 1e-9 / len(diffs)
            )
            ranks.append((score, int(size)))
    assert plan["cost"] >= times * 1e-9
    assert plan["selected"] == str(min(ranks)[1] if ranks else 0)
    selected = plan["selected"]
    trimmed = False
    if plan.get("adaptive_center") and selected in ("1", "4"):
        errors = [[], []]
        for _, _, baseline, raw in plan["trials"][selected]:
            candidate = decode(selected, raw, True)
            if baseline is not None and candidate is not None:
                for values, value in zip(errors, (baseline, candidate)):
                    values.append(abs(math.log1p(value / 100)))
        if len(errors[0]) >= 9:
            rank = (3 * len(errors[0]) - 1) // 4
            trimmed = sorted(errors[1])[rank] < 0.8 * sorted(errors[0])[rank]
    assert plan.get("trimmed", False) == trimmed
    return selected, plan["cost"], trimmed


# Replays every logged process for a host's six sessions against its pilot plans, reconstructs the
# per-cell summary and A/A replay verdict, and returns audit rows for export.
def audit(host, cases=CASES, sessions=range(1, 7)):
    data = []
    total = 0
    max_error = 0.0
    source = Path(host)
    assert (source / "series.status").read_text().strip() == "0"
    for number in sessions:
        file = source / f"session-{number}.jsonl"
        recorded = json.loads(file.with_suffix(".json").read_text())
        groups = defaultdict(list)
        plan = {}
        plans = {w: verify_plan(source / f"pilot-{number}-{w}.json") for w in WORKLOADS}
        for w in WORKLOADS:
            if plans[w][0] == "0" or plans[w][1] >= BUDGET:
                for c in cases:
                    groups["adaptive", w, c] = []
        recovered = defaultdict(list)
        with file.open() as f:
            for line in f:
                m, w, c, block, seed, duration, value, raw = json.loads(line)
                total += 1
                assert duration > 0 and math.isfinite(duration)
                actual = decode(
                    plans[w][0] if m == "adaptive" else m,
                    raw,
                    m == "adaptive" and plans[w][2],
                )
                assert (actual is None) == (value is None)
                if actual is not None:
                    max_error = max(max_error, abs(value - actual))
                    assert math.isclose(actual, value, abs_tol=1e-10, rel_tol=1e-14)
                recovered[m, w, c].append((duration, actual))
                first = raw.split(maxsplit=1)[0]
                assert plan.setdefault((w, c, block), (seed, first)) == (seed, first)
                runs = groups[m, w, c]
                assert block == len(runs) + 1
                runs.append((duration, value))
        assert set(groups) == set(product(MODES, WORKLOADS, cases))
        for (mode, workload, case), runs in groups.items():
            size, cost = plans[workload][:2] if mode == "adaptive" else (mode, 0.0)
            assert (not runs and (size == "0" or cost >= BUDGET)) or (
                runs and cost + sum(t for t, _ in runs[:-1]) < BUDGET
            )
            x = summarize(runs, case, cost)
            assert (x["elapsed_s"] >= BUDGET or size == "0") and x == recorded[
                f"{mode}/{workload}/{case}"
            ]
            check = summarize(recovered[mode, workload, case], case, cost)
            assert check.keys() == x.keys()
            for key, expected in x.items():
                if isinstance(expected, float):
                    assert math.isclose(
                        check[key], expected, abs_tol=1e-10, rel_tol=1e-14
                    )
                else:
                    assert check[key] == expected
            verdict = ""
            if case == 10000:
                verdict = "INCONCLUSIVE"
                if "low_pct" in x and x["low_pct"] <= 0 <= x["high_pct"]:
                    shifted = [
                        (t, None if d is None else 100 * ((1 + d / 100) * 1.0001 - 1))
                        for t, d in runs
                    ]
                    sim = summarize(shifted, 10001, cost)
                    assert math.isclose(
                        sim["low_pct"], x["low_pct"] * 1.0001 + 0.01, abs_tol=1e-10
                    )
                    verdict = sim["status"]
                    assert (check["low_pct"] * 1.0001 + 0.01 > 0) == (
                        verdict == "DETECTED"
                    )
            data.append(
                dict(
                    host=host,
                    session=number,
                    mode=mode,
                    chosen=size,
                    pilot_s=cost,
                    workload=workload,
                    case=case,
                    replay=verdict,
                    **x,
                )
            )
    print(host, total, "audited processes; max error", max_error)
    return data


if __name__ == "__main__":
    hosts = ("amd", "intel")
    data = [r for host in hosts for r in audit(host)]
    assert len(data) == 432
    save(
        "windows.csv",
        data,
        "host session mode chosen pilot_s workload case pairs attempts elapsed_s low_pct median_pct high_pct width_pp status replay",
    )
