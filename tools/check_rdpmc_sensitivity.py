#!/usr/bin/env python3
"""Require A/A agreement and detection of a small fixed-batch RDPMC positive control."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import time

from compare_reports import classify_interval, median_interval
from run_pairs import host_info, resolve_cpu

BATCH = 2048
SAMPLES = 180
PAIRS = 24
CYCLE_LIMIT_PERCENT = 0.05
ROUNDS = 1000
SEED = 20261222
SERIES = ("aa", "positive")
SAMPLE_PAUSE_SECONDS = 0.4
INTERRUPTED_WINDOW_ERROR = "cyclemeter: no uninterrupted counter window"


# Accept only a positive finite cycles-per-operation estimate from the required RDPMC window count
# and fixed batch, with no pilot limit.
def cycle_estimate(report: dict) -> float:
    if report.get("backend") != "user_space":
        raise ValueError(f"expected RDPMC, got {report.get('backend')!r}")
    if (report.get("samples") != SAMPLES or report.get("step") != BATCH // 4
            or report.get("pilot_limited") is not False):
        raise ValueError(f"expected {SAMPLES} windows with fixed batch {BATCH}")
    estimate = report.get("cycles_per_operation")
    if type(estimate) not in (int, float) or not math.isfinite(estimate) or estimate <= 0:
        raise ValueError(f"invalid cycles per operation: {estimate!r}")
    return estimate


# Fail a false A/A regression or missed positive control first. Otherwise propagate an inconclusive
# status before accepting the combined result.
def check_status(aa_status: int, positive_status: int) -> int:
    if aa_status == 1 or positive_status == 0:
        return 1
    if 3 in (aa_status, positive_status):
        return 3
    return 0


# Shuffle balanced series and side orders with a fixed seed to spread time-order effects
# reproducibly across controls.
def pair_order():
    rng = random.Random(SEED)
    directions = {}
    for series in SERIES:
        directions[series] = [("before", "after"), ("after", "before")] * (PAIRS // 2)
        rng.shuffle(directions[series])
    series_order = [SERIES, SERIES[::-1]] * (PAIRS // 2)
    rng.shuffle(series_order)
    for index, sequences in enumerate(series_order):
        for series in sequences:
            yield index + 1, series, directions[series][index]


# Store readable UTF-8 evidence with non-finite JSON numbers disallowed so downstream analysis can
# parse each file strictly.
def save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


# Run both sides pinned to one CPU, adding one round only to the positive candidate. Retry the whole
# pair once for the recognized interrupted-window failure and return percent change.
def measure_pair(benchmark: Path, cpu: int, environment: dict, index: int, series: str, order: tuple):
    can_retry = True
    while True:
        reports = {}
        estimates = {}
        for side in order:
            rounds = ROUNDS + 1 if series == "positive" and side == "after" else ROUNDS
            try:
                execution = subprocess.run(
                    ["taskset", "-c", str(cpu), str(benchmark), str(rounds), str(SAMPLES), "short", str(BATCH)],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=40,
                    env=environment,
                )
                report = json.loads(execution.stdout)
                estimates[side] = cycle_estimate(report)
            except (ValueError, TypeError, OSError, OverflowError, subprocess.SubprocessError) as error:
                stderr = getattr(error, "stderr", None)
                if (
                    can_retry
                    and isinstance(error, subprocess.CalledProcessError)
                    and error.returncode == 2
                    and (stderr or "").strip() == INTERRUPTED_WINDOW_ERROR
                ):
                    print(
                        f"{series} pair {index} {side}: no uninterrupted counter window. Retrying the whole pair once.",
                        flush=True,
                    )
                    can_retry = False
                    time.sleep(SAMPLE_PAUSE_SECONDS)
                    break
                detail = f" ({stderr.strip()})" if stderr else ""
                raise ValueError(f"{series} pair {index} {side}: {error}{detail}") from error
            reports[side] = {"rounds": rounds, "benchmark": report}
            time.sleep(SAMPLE_PAUSE_SECONDS)
        else:
            change = 100 * (estimates["after"] / estimates["before"] - 1)
            return reports, change


# Save raw pairs and classify each series from its median interval. Include binary identity and host
# details with the combined status for later checks.
def run_check(benchmark: Path, cpu: int, output: Path) -> int:
    benchmark = benchmark.resolve()
    digest = hashlib.sha256(benchmark.read_bytes()).hexdigest()
    output.mkdir()
    environment = dict(os.environ, CYCLEMETER_COUNTER_ACCESS="user_space")
    changes = {series: [] for series in SERIES}
    print(f"Collecting {PAIRS} pairs per series with RDPMC on CPU {cpu}, fixed batch {BATCH}.", flush=True)
    for index, series, order in pair_order():
        reports, change = measure_pair(benchmark, cpu, environment, index, series, order)
        changes[series].append(change)
        save(output / f"{series}-{index:02d}.json",
             {"pair": index, "order": order, "change_pct": change, "reports": reports})

    results = {}
    for series, values in changes.items():
        lower, median, upper = median_interval(values)
        verdict, status = classify_interval(lower, upper, CYCLE_LIMIT_PERCENT)
        results[series] = {"median_pct": median, "ci95_pct": [lower, upper], "verdict": verdict, "status": status}
        label = "A/A" if series == "aa" else "Positive control"
        print(f"{label}: {median:+.4f}% [{lower:+.4f}%, {upper:+.4f}%] "
              f"limit +{CYCLE_LIMIT_PERCENT:g}% {verdict}", flush=True)
    status = check_status(results["aa"]["status"], results["positive"]["status"])
    save(output / "summary.json",
         {"host": host_info(cpu), "backend": "user_space", "binary_sha256": digest,
          "pairs_per_series": PAIRS, "batch": BATCH, "samples": SAMPLES, "limit_pct": CYCLE_LIMIT_PERCENT,
          "results": results, "status": status})
    if status == 1:
        print("Sensitivity check failed: expected A/A OK and positive control REGRESSION.")
    elif status == 3:
        print("Sensitivity check INCONCLUSIVE.")
    return status


# Resolve the CPU and paths, run the sensitivity check and return status 2 for invalid or
# inaccessible inputs that prevent comparison.
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmark", type=Path, help="path to cyclemeter_accuracy")
    parser.add_argument("--cpu", default="auto", help="logical CPU or auto (default)")
    parser.add_argument("--output", type=Path, required=True, help="new directory for raw pairs and summary")
    args = parser.parse_args()
    try:
        return run_check(args.benchmark, resolve_cpu(args.cpu), args.output)
    except (ValueError, OSError) as error:
        print(f"RDPMC sensitivity check NOT COMPARABLE: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
