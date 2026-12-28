#!/usr/bin/env python3
"""Compare two Cyclemeter builds and measure fixed-batch RDPMC sensitivity on one Linux CPU."""

import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from compare_reports import classify_interval, median_interval
from run_pairs import host_info, resolve_cpu

SEED = 20261222
PAIRS = 24
WINDOWS = 180
OVERHEAD_SAMPLES = 16384
LIMIT = 0.05
# 1000 vs 1001 is the earlier control. The remaining nominal changes describe added loop
# iterations; the actual change in cycles is estimated separately for each workload.
CONTROLS = {
    "aa": (1000, 1000, 2048),
    "historical": (1000, 1001, 2048),
    "0.025": (4000, 4001, 512),
    "0.05": (4000, 4002, 512),
    "0.1": (4000, 4004, 512),
    "0.25": (4000, 4010, 512),
    "1": (4000, 4040, 512),
}
INTERRUPTED = "cyclemeter: no uninterrupted counter window"


# Serializes a Python object as indented JSON without NaN or infinity and writes it to the given
# path with UTF-8 encoding for the sensitivity report files.
def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


# Runs a Cyclemeter benchmark binary with the forced user_space counter access environment variable
# and a 40 second timeout, raising on nonzero exit so callers can distinguish controlled retry
# conditions.
def execute(binary, rounds, windows, mode, batch):
    return subprocess.run([str(binary), str(rounds), str(windows), mode, str(batch)],
                          env=dict(os.environ, CYCLEMETER_COUNTER_ACCESS="user_space"),
                          check=True, capture_output=True, text=True, timeout=40)


# Return the full parsed fixed-batch report. Check RDPMC, sample count, step and pilot status, and
# require a finite positive cycles_per_operation value.
def estimate(binary, rounds, batch):
    report = json.loads(execute(binary, rounds, WINDOWS, "short", batch).stdout)
    value = report["cycles_per_operation"]
    if (report["backend"] != "user_space" or report["step"] * 4 != batch
            or report["samples"] != WINDOWS or report["pilot_limited"] or not math.isfinite(value) or value <= 0):
        raise ValueError("invalid fixed-batch RDPMC measurement")
    return report


# Run both sides in the requested order. Retry the entire pair once on the specific exit-2
# interruption diagnostic. Return that order, both reports in baseline/candidate order, the attempt
# number and the signed cycle change in percent.
def control_pair(binary, workload, order):
    before, after, batch = workload
    for attempt in (1, 2):
        try:
            reports = {side: estimate(binary, (before, after)[side], batch) for side in order}
        except subprocess.CalledProcessError as error:
            if attempt == 2 or error.returncode != 2 or error.stderr.strip() != INTERRUPTED:
                raise
            print("No uninterrupted counter window. Retrying the whole pair once.", flush=True)
            time.sleep(0.4)
        else:
            cycles = [reports[side]["cycles_per_operation"] for side in (0, 1)]
            return {"order": list(order), "reports": [reports[0], reports[1]], "attempt": attempt,
                    "change_pct": 100 * (cycles[1] / cycles[0] - 1)}


# Label the sign-test median interval endpoints and center for JSON output. Pass the comparison
# count through for the multiple-comparison correction.
def interval(values, comparisons=1):
    low, median, high = median_interval(values, comparisons)
    return {"median": median, "low": low, "high": high}


# Runs PAIRS randomized rounds over every CONTROL workload, writes each pair to disk, and summarizes
# each control's median percent change with MAD, verdict against LIMIT, and its round and batch
# sizes.
def controls(binary, directory):
    rng = random.Random(SEED)
    directions = {name: [(0, 1), (1, 0)] * (PAIRS // 2) for name in CONTROLS}
    for order in directions.values():
        rng.shuffle(order)
    changes = {name: [] for name in CONTROLS}
    for pair in range(PAIRS):
        series = list(CONTROLS)
        rng.shuffle(series)
        for name in series:
            data = control_pair(binary, CONTROLS[name], directions[name][pair])
            write(directory / f"{name}-{pair + 1:02d}.json", data)
            changes[name].append(data["change_pct"])
        print(f"Completed control round {pair + 1}/{PAIRS}", flush=True)
    summaries = {}
    for name, values in changes.items():
        result = interval(values)
        result["verdict"], _ = classify_interval(result["low"], result["high"], LIMIT)
        result["mad_pct"] = statistics.median(abs(value - result["median"]) for value in values)
        result["rounds"] = CONTROLS[name][:2]
        result["batch"] = CONTROLS[name][2]
        summaries[name] = result
    return summaries


# Runs one overhead measurement returning the wall nanoseconds and, for instrumented runs, also the
# median cycles, mean instructions, and valid sample count after confirming the RDPMC window stayed
# clean.
def timing(binary, rounds, plain=False):
    process = execute(binary, rounds, OVERHEAD_SAMPLES, "timed-plain" if plain else "measure", 1)
    if plain:
        return {"ns": float(process.stdout)}
    report = json.loads(process.stdout)
    (region,) = report["regions"]
    if (report["environment"]["counter_access"] != "user_space"
            or region["counter_eligible_samples"] < 0.95 * OVERHEAD_SAMPLES
            or any(region[field] for field in ("counter_read_failures", "counter_coverage_gaps", "cpu_migrations"))):
        raise ValueError("incomplete RDPMC measurement in overhead run")
    prefix = "wall ns per batch "
    elapsed = next(float(line[len(prefix):]) for line in process.stderr.splitlines() if line.startswith(prefix))
    return {"ns": elapsed, "cycles": region["cycles"]["median"],
            "instructions": region["events"]["instructions"]["mean"],
            "valid_samples": region["counter_eligible_samples"]}


# At each of 10, 100 and 1,000 rounds, shuffle four copies of the six orders of plain, base and
# candidate. Save the 24 trials per workload and summarize time, cycle and instruction differences.
def overhead(base, candidate, directory):
    rng = random.Random(SEED)
    timings = {"plain": (base, True), "base": (base, False), "candidate": (candidate, False)}
    summaries = {}
    for rounds in (10, 100, 1000):
        orders = list(itertools.permutations(timings)) * 4
        rng.shuffle(orders)
        trials = []
        for order in orders:
            trial = {name: timing(timings[name][0], rounds, timings[name][1]) for name in order}
            if any(not math.isfinite(data["ns"]) or data["ns"] <= 0 for data in trial.values()):
                raise ValueError("invalid overhead timing")
            trials.append(trial)
        write(directory / f"overhead-{rounds}.json", trials)
        summaries[str(rounds)] = {
            "base_added_ns": interval([r["base"]["ns"] - r["plain"]["ns"] for r in trials]),
            "candidate_added_ns": interval([r["candidate"]["ns"] - r["plain"]["ns"] for r in trials]),
            "candidate_minus_base_ns": interval([r["candidate"]["ns"] - r["base"]["ns"] for r in trials]),
            "cycles_change_pct": interval([100 * (r["candidate"]["cycles"] / r["base"]["cycles"] - 1) for r in trials]),
            "instructions_change_pct": interval(
                [100 * (r["candidate"]["instructions"] / r["base"]["instructions"] - 1) for r in trials]),
        }
    return summaries


# Parses CLI options, pins to the resolved CPU, hashes both binaries, runs the overhead sweep then
# the controls, and writes incremental and final JSON summaries into the output directory.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--cpu", required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    cpu = resolve_cpu(options.cpu)
    os.sched_setaffinity(0, {cpu})
    options.output.mkdir(parents=True)
    base, candidate = options.base.resolve(), options.candidate.resolve()
    summary = {
        "host": host_info(cpu), "pairs": PAIRS, "threshold_pct": LIMIT, "seed": SEED,
        "windows": WINDOWS, "overhead_samples": OVERHEAD_SAMPLES,
        "sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for name, path in (("base", base), ("candidate", candidate))},
    }
    summary["overhead"] = overhead(base, candidate, options.output)
    write(options.output / "overhead-summary.json", summary)
    summary["controls"] = controls(candidate, options.output)
    write(options.output / "summary.json", summary)


if __name__ == "__main__":
    main()
