"""Freeze a sampling interval using a cooperating application's end-to-end pilot."""

import json
import math
import os
import subprocess

from compare_reports import unique_json_object


def validate(record, interval):
    """Refuse missing counters, stale configuration, and short tail populations."""
    if record.get("one_in") != interval or type(record["one_in"]) is not int:
        raise ValueError("pilot did not acknowledge CYCLEMETER_PILOT_ONE_IN")
    for key in ("operations", "selected", "valid"):
        if type(record.get(key)) is not int:
            raise ValueError(f"invalid pilot field {key}")
    count = record["operations"]
    if not 0 <= record["valid"] <= record["selected"] <= count:
        raise ValueError("invalid pilot coverage")
    if not interval and record["selected"]:
        raise ValueError("disabled control recorded samples")
    if interval == 1 and record["selected"] != count:
        raise ValueError("full sampling did not select every operation")
    for key in ("elapsed_ns", "p999_ns"):
        value = record.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid pilot field {key}")


def evaluate(pairs, runtime_budget, tail_budget, minimum, coverage):
    """Keep the densest tested interval satisfying all budgets in every round."""
    candidates = []
    for interval, rounds in sorted(pairs.items()):
        evidence = []
        for control, sample in rounds:
            validate(control, 0)
            validate(sample, interval)
            if sample["operations"] != control["operations"]:
                raise ValueError("pilot operation count changed")
            runtime = 100 * (
                (sample["elapsed_ns"] - control["elapsed_ns"]) / control["elapsed_ns"]
            )
            tail = 100 * ((sample["p999_ns"] - control["p999_ns"]) / control["p999_ns"])
            fraction = 100 * sample["valid"] / max(1, sample["selected"])
            passed = (
                sample["operations"] >= 10000
                and sample["valid"] >= minimum
                and fraction >= coverage
                and runtime <= runtime_budget
                and tail <= tail_budget
            )
            evidence.append(
                dict(
                    control=control,
                    sample=sample,
                    runtime_pct=runtime,
                    p999_pct=tail,
                    coverage_pct=fraction,
                    passed=passed,
                )
            )
        if len(evidence) < 3:
            raise ValueError("at least three paired pilot rounds required")
        candidates.append(
            dict(
                one_in=interval,
                rounds=evidence,
                passed=all(item["passed"] for item in evidence),
            )
        )
    selected = next((x["one_in"] for x in candidates if x["passed"]), None)
    return dict(
        one_in=selected,
        status=0 if selected is not None else 3,
        runtime_budget_pct=runtime_budget,
        tail_budget_pct=tail_budget,
        minimum_valid=minimum,
        minimum_coverage_pct=coverage,
        candidates=candidates,
    )


def optimize(options):
    if (
        options.rounds < 3
        or options.minimum_valid <= 0
        or not 0 < options.coverage <= 100
    ):
        raise ValueError(
            "need >=3 rounds, a positive sample floor and coverage in (0, 100]"
        )
    intervals = sorted(set(options.intervals))
    if not 1 <= intervals[0] <= intervals[-1] <= 2**32 - 1:
        raise ValueError("intervals must be positive uint32 values")
    if options.output.exists():
        raise FileExistsError(options.output)

    def run(interval):
        env = dict(os.environ, CYCLEMETER_PILOT_ONE_IN=str(interval))
        result = subprocess.run(
            options.application,
            env=env,
            stdout=subprocess.PIPE,
            check=True,
            timeout=options.timeout,
        )
        record = json.loads(result.stdout, object_pairs_hook=unique_json_object)
        validate(record, interval)
        return record

    pairs = {i: [] for i in intervals}
    for index in range(options.rounds):
        offset = index % len(intervals)
        for interval in intervals[offset:] + intervals[:offset]:
            # Reverse control order on alternate rounds for each interval.
            if (index + intervals.index(interval)) % 2:
                sample, control = run(interval), run(0)
            else:
                control, sample = run(0), run(interval)
            pairs[interval].append((control, sample))
    plan = evaluate(
        pairs,
        options.runtime_budget,
        options.tail_budget,
        options.minimum_valid,
        options.coverage,
    )
    with options.output.open("x", encoding="utf-8") as stream:
        json.dump(plan, stream, indent=2, allow_nan=False)
    print(f"Frozen interval 1/{plan['one_in']}" if plan["one_in"] else "INCONCLUSIVE")
    return plan["status"]
