#!/usr/bin/env python3
"""Compare Cyclemeter user counts with the slopes of two uninstrumented perf stat runs."""

import argparse
import json
import os
import statistics
import subprocess
import sys


def perf_counts(command, samples):
    result = subprocess.run(["perf", "stat", "--no-big-num", "-x", ";", "-e", "{instructions:u,cycles:u}",
                             "--", *command, str(samples), "plain"], env=dict(os.environ, LC_ALL="C"),
                            check=True, text=True, stderr=subprocess.PIPE)
    counts = {}
    for line in result.stderr.splitlines():
        fields = line.split(";")
        if len(fields) >= 5 and fields[2] in ("instructions:u", "cycles:u"):
            if fields[4] != "100.00" or not fields[0].isdigit():
                raise ValueError(f"unavailable or multiplexed counter: {line}")
            counts[fields[2].split(":")[0]] = int(fields[0])
    if len(counts) != 2:
        raise ValueError(f"missing perf counters: {result.stderr}")
    return counts


def compare(options):
    os.sched_setaffinity(0, {options.cpu})
    command = [options.benchmark, str(options.rounds)]
    differences = {"instructions": [], "cycles": []}
    for trial in range(options.pairs):
        counts = {}
        # Subtraction removes most fixed startup and warm-up work. Reverse the run order each time.
        order = [20000, 40000, 0]
        for samples in (order if trial % 2 == 0 else reversed(order)):
            if samples:
                counts[samples] = perf_counts(command, samples)
            else:
                result = subprocess.check_output([*command, "2000", "measure"])
                report = json.loads(result)
                region = next(r for r in report["regions"] if r["name"] == "work")
        for event, values in differences.items():
            reference = (counts[40000][event] - counts[20000][event]) / 20000
            measured = region["events"][event]
            if reference <= 0 or measured["samples"] < 1900 or measured["samples"] != region["counter_eligible_samples"]:
                raise ValueError(f"incomplete {event} measurement")
            delta = 100 * (measured["mean"] / reference - 1)
            values.append(delta)
            print(f"{trial + 1} {event}: perf {reference:.3f}, Cyclemeter {measured['mean']:.3f}, {delta:+.4f}%")
    for event, values in differences.items():
        print(f"{event} median signed difference {statistics.median(values):+.4f}%, "
              f"median absolute difference {statistics.median(map(abs, values)):.4f}%")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmark")
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=1000)
    parser.add_argument("--pairs", type=int, default=12)
    args = parser.parse_args()
    if args.pairs < 1 or args.rounds < 1 or args.cpu < 0:
        parser.error("positive pairs and rounds and a nonnegative CPU are required")
    try:
        compare(args)
    except (OSError, ValueError, KeyError, StopIteration, subprocess.CalledProcessError) as error:
        print(f"reference failed: {error}", file=sys.stderr)
        sys.exit(2)
