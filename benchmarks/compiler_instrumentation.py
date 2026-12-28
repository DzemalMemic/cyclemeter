#!/usr/bin/env python3
"""Compare automatic scopes, manual scopes, and the same uninstrumented call."""

import argparse
import json
import math
from pathlib import Path
import random
from statistics import median
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from compare_reports import median_interval


# Runs the benchmark binary, parses ns-per-call and checksum, optionally wraps it in perf stat to
# collect user-mode cycles and instructions per call for the caller's comparison.
def measure(binary, iterations, perf):
    argv = [str(binary), str(iterations)]
    if perf:
        argv = ["perf", "stat", "--no-big-num", "-x", ";", "-e", "{cycles:u,instructions:u}", "--", *argv]
    result = subprocess.run(argv, check=True, capture_output=True, text=True)
    elapsed, checksum = result.stdout.split()
    metrics = {"ns_per_call": float(elapsed)}
    if not math.isfinite(metrics["ns_per_call"]) or metrics["ns_per_call"] <= 0:
        raise ValueError("invalid benchmark timer result")
    if perf:
        events = {}
        for line in result.stderr.splitlines():
            parts = line.split(";")
            if len(parts) >= 5 and parts[2] in ("cycles:u", "instructions:u"):
                if float(parts[4]) != 100.0:
                    raise ValueError(f"incomplete counter coverage: {line}")
                events[parts[2]] = int(parts[0])
        if set(events) != {"cycles:u", "instructions:u"} or min(events.values()) <= 0:
            raise ValueError("missing hardware counters")
        for event, count in events.items():
            metrics[f"{event.removesuffix(':u')}_per_call"] = count / iterations
    return {"metrics": metrics, "checksum": int(checksum)}


# Aggregates each metric across randomized rounds into medians, overhead versus baseline, and CI95
# comparisons so the caller can decide whether the compiler-emitted scope is lower, higher, or
# inconclusive against the manual scope.
def summarize(rounds):
    summary = {}
    for metric in rounds[0]["baseline"]["metrics"]:
        # Extracts the current metric from every arm in one round while skipping the order key,
        # producing the per-row sample used by the median and CI calculations.
        def values(row):
            return {arm: result["metrics"][metric] for arm, result in row.items() if arm != "order"}

        samples = [values(row) for row in rounds]
        control = median_interval([(s["manual_repeat"] / s["manual"] - 1) * 100 for s in samples])
        comparison = median_interval([(s["compiler"] / s["manual"] - 1) * 100 for s in samples])
        low, _, high = comparison
        aa_low, _, aa_high = control
        verdict = "INCONCLUSIVE"
        if aa_low <= 0 <= aa_high:
            if high < aa_low:
                verdict = "lower"
            elif low > aa_high:
                verdict = "higher"
        summary[metric] = {
            "medians": {arm: median(s[arm] for s in samples) for arm in samples[0]},
            "overhead_vs_baseline": {
                arm: median(s[arm] - s["baseline"] for s in samples) for arm in ("manual", "compiler")
            },
            "compiler_vs_manual_percent_ci95": comparison,
            "manual_aa_percent_ci95": control,
            "verdict": verdict,
        }
    return summary


# Parses CLI arguments, randomly orders the four benchmark arms per round, invokes measure, checks
# checksums match, then writes a JSON report and prints the summary used to validate instrumentation
# parity.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--pairs", type=int, default=24)
    parser.add_argument("--iterations", type=int, default=1_000_000)
    parser.add_argument("--perf", action="store_true", help="also count process-wide user-mode PMU events")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.pairs < 6 or args.iterations < 1:
        parser.error("use at least six rounds and a positive iteration count")

    rng = random.Random(21)
    arms = ["baseline", "manual", "manual_repeat", "compiler"]
    rounds = []
    for _ in range(args.pairs):
        rng.shuffle(arms)
        row = {"order": list(arms)}
        for arm in arms:
            binary = args.build.resolve() / "benchmarks" / f"cyclemeter_compiler_{arm.split('_')[0]}"
            row[arm] = measure(binary, args.iterations, args.perf)
        if len({row[arm]["checksum"] for arm in arms}) != 1:
            raise ValueError("benchmark variants returned different checksums")
        rounds.append(row)
    summary = summarize(rounds)
    args.output.write_text(json.dumps({"iterations": args.iterations, "pairs": args.pairs,
                                      "perf": args.perf, "summary": summary, "rounds": rounds},
                                     indent=2, allow_nan=False) + "\n")
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
