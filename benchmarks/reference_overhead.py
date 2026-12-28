#!/usr/bin/env python3
"""Time one measurement window per workload call against an uninstrumented run."""

import argparse
from contextlib import ExitStack
import itertools
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import perf_reference as reference

TOOLS = ("plain", "Cyclemeter", "perf", "LIKWID")
ROUNDS = (10, 100, 1000)


# Runs the benchmark under perf stat with a control pipe pair so counters only cover the workload
# window, validates both counters, and returns the elapsed wall time printed by the benchmark.
def perf_wall_time(command):
    with ExitStack() as stack:
        control, writer = os.pipe()
        reader, ack = os.pipe()
        for fd in (control, writer, reader, ack):
            stack.callback(os.close, fd)
        result = reference.execute(
            [
                "perf",
                "stat",
                "--no-big-num",
                "-x",
                ";",
                "-e",
                "{instructions:u,cycles:u}",
                "-D",
                "-1",
                "--control",
                f"fd:{control},{ack}",
                "--",
                *command,
                str(writer),
                str(reader),
            ],
            pass_fds=(control, writer, reader, ack),
        )
    events = set()
    for line in result.stderr.splitlines():
        fields = line.split(";")
        if len(fields) >= 5 and fields[2] in ("instructions:u", "cycles:u"):
            if not fields[0].isdigit() or int(fields[0]) <= 0 or fields[4] != "100.00" or fields[2] in events:
                raise ValueError(f"invalid perf stat counter: {line}")
            events.add(fields[2])
    if len(events) != 2:
        raise ValueError(f"missing perf stat counters: {result.stderr.strip()}")
    return float(result.stdout)


# Dispatches one wall-time sample to the plain, Cyclemeter, perf, or LIKWID path, parses the
# per-batch nanoseconds printed in each tool's own output format, and checks Cyclemeter kept its
# RDPMC window clean.
def wall_time(options, tool, rounds):
    if tool == "LIKWID":
        return reference.measure(options, tool, rounds, 1)["wall_ns"]
    mode = {"plain": "timed-plain", "Cyclemeter": "measure", "perf": "timed-perf"}[tool]
    command = [options.benchmark, str(rounds), str(options.samples), mode, "1"]
    if tool == "perf":
        return perf_wall_time(command)
    result = reference.execute(command)
    if tool == "plain":
        return float(result.stdout)
    report = json.loads(result.stdout)
    (region,) = report["regions"]
    if (
        report["environment"]["counter_access"] != "user_space"
        or region["counter_eligible_samples"] < 0.95 * options.samples
        or region["counter_read_failures"]
        or region["counter_coverage_gaps"]
        or region["cpu_migrations"]
    ):
        raise ValueError("incomplete Cyclemeter RDPMC timing")
    for line in result.stderr.splitlines():
        if line.startswith("wall ns per batch "):
            return float(line.removeprefix("wall ns per batch "))
    raise ValueError("missing Cyclemeter wall time")


# Choose and pin the CPU. At each round count, run one unrecorded warm-up per tool before measuring
# every ordering. Save nanoseconds per block as JSON. Return 2 on handled subprocess or value
# errors.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmark", type=Path)
    parser.add_argument("--cpu", required=True)
    parser.add_argument("--samples", type=int, default=16384)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.samples <= 1_000_000:
        parser.error("samples must be in 1..1000000")
    try:
        cpu = reference.resolve_cpu(args.cpu)
        os.sched_setaffinity(0, {cpu})
        options = SimpleNamespace(
            benchmark=str(args.benchmark.resolve()),
            samples=args.samples,
            cpu=cpu,
            likwid_events=reference.marker_events(cpu),
        )
        trials = []
        for rounds in ROUNDS:
            for tool in TOOLS:
                wall_time(options, tool, rounds)
            for pair, order in enumerate(itertools.permutations(TOOLS), 1):
                readings = {tool: wall_time(options, tool, rounds) for tool in order}
                if any(not math.isfinite(value) or value <= 0 for value in readings.values()):
                    raise ValueError("invalid wall time per block")
                trials.append(dict(rounds=rounds, pair=pair, order=order, wall_ns_per_block=readings))
            print(f"Measured {pair} sets of {rounds}-round blocks", flush=True)
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(
                dict(host=reference.host_info(cpu), samples=args.samples, trials=trials),
                output,
                indent=2,
                allow_nan=False,
            )
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"overhead failed: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
