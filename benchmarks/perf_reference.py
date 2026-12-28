#!/usr/bin/env python3
"""Compare incremental user-mode work with perf stat and the LIKWID perf_event Marker API."""

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from run_pairs import cpu_snapshot, host_info, noise_summary, resolve_cpu

EVENTS = ("instructions", "cycles")


# Runs a subprocess with a C locale and optional extra environment plus inheritable file
# descriptors, times out at 120 seconds, and raises a descriptive error on nonzero exit for the
# measurement helpers.
def execute(command, pass_fds=(), **environment):
    result = subprocess.run(command, env=dict(os.environ, LC_ALL="C", **environment),
                            capture_output=True, text=True, timeout=120, pass_fds=pass_fds)
    if result.returncode:
        raise ValueError(f"{command[0]} exited {result.returncode}: {result.stderr.strip()}")
    return result


# Runs perf stat around the benchmark either process-wide or gated through a control pipe pair, then
# returns per-sample instructions and cycles after verifying the counters were not multiplexed or
# duplicated.
def perf_counts(command, samples, window="process"):
    perf = ["perf", "stat", "--no-big-num", "-x", ";", "-e", "{instructions:u,cycles:u}"]
    if window == "controlled":
        # The benchmark waits for both acknowledgements. Never silently count a whole process.
        with ExitStack() as stack:
            control, writer = os.pipe()
            stack.callback(os.close, control)
            stack.callback(os.close, writer)
            reader, ack = os.pipe()
            stack.callback(os.close, reader)
            stack.callback(os.close, ack)
            result = execute([*perf, "-D", "-1", "--control", f"fd:{control},{ack}",
                              "--", *command, str(writer), str(reader)], pass_fds=(control, writer, reader, ack))
        if result.stdout.strip() != "window complete":
            raise ValueError("perf measurement window was not acknowledged")
    else:
        result = execute([*perf, "--", *command])
    counts = {}
    for line in result.stderr.splitlines():
        fields = line.split(";")
        if len(fields) >= 5 and fields[2] in ("instructions:u", "cycles:u"):
            event = fields[2].split(":")[0]
            if fields[4] != "100.00" or not fields[0].isdigit() or event in counts:
                raise ValueError(f"unavailable, duplicated or multiplexed counter: {line}")
            counts[event] = int(fields[0]) / samples
    if len(counts) != 2:
        raise ValueError(f"missing perf counters: {result.stderr}")
    return counts


# Picks the default LIKWID instructions-then-cycles event pair for the given CPU by reading
# /proc/cpuinfo, returning AMD or Intel presets and asking the caller to supply --likwid-events
# otherwise.
def marker_events(cpu_id):
    cpu = next(block for block in Path("/proc/cpuinfo").read_text().split("\n\n")
               if block and block.splitlines()[0].partition(":")[2].strip() == str(cpu_id))
    if "AuthenticAMD" in cpu:
        return "RETIRED_INSTRUCTIONS:PMC0,CPU_CLOCKS_UNHALTED:PMC1"
    if "GenuineIntel" in cpu:
        return "INSTR_RETIRED_ANY:FIXC0,CPU_CLK_UNHALTED_CORE:FIXC1"
    raise ValueError("specify --likwid-events for this processor, instructions first and cycles second")


# Dispatches one measurement to perf, Cyclemeter, or LIKWID with the appropriate mode string,
# validating that the Cyclemeter run retained enough uninterrupted samples on the target CPU before
# returning the per-event means.
def measure(options, tool, rounds, batch):
    mode = {"perf": "plain", "Cyclemeter": "measure", "LIKWID": "likwid"}[tool]
    if tool == "perf" and options.perf_window == "controlled":
        mode = "controlled"
    command = [options.benchmark, str(rounds), str(options.samples), mode, str(batch)]
    if tool == "perf":
        return perf_counts(command, options.samples, options.perf_window)
    if tool == "LIKWID":
        with tempfile.TemporaryDirectory() as directory:
            result = execute(command, LIKWID_MODE="-1", LIKWID_PERF_PID="0",
                             LIKWID_EVENTS=options.likwid_events,
                             LIKWID_THREADS=str(options.cpu), LIKWID_FILEPATH=directory + "/marker")
        data = json.loads(result.stdout)
        if data["samples"] != options.samples or data["batch_size"] != batch:
            raise ValueError("LIKWID returned an incomplete batch")
        return data

    report = json.loads(execute(command).stdout)
    region = next((r for r in report["regions"] if r["name"] == "work"), None)
    if region is None:
        raise ValueError("missing Cyclemeter work region")
    eligible = region["counter_eligible_samples"]
    if (eligible < 0.95 * options.samples or eligible + region["discarded_samples"] != options.samples
            or region["operations_per_sample"] != batch or region["cpu_migrations"]
            or region["counter_read_failures"] or region["counter_coverage_gaps"]
            or region["invalid_timestamps"] or any(region["events"][e]["samples"] != eligible for e in EVENTS)):
        raise ValueError(f"incomplete or migrated Cyclemeter measurement on CPU {options.cpu}, "
                         f"{rounds} rounds, retained {eligible}/{options.samples}, "
                         f"migrations {region['cpu_migrations']}, read failures {region['counter_read_failures']}, "
                         f"coverage gaps {region['counter_coverage_gaps']}, bad timestamps {region['invalid_timestamps']}")
    return dict(backend=report["environment"]["counter_access"], quality=region["quality"],
                interrupted=region["interrupted_samples"], samples=eligible,
                benchmark=region.get("benchmark"), distribution=region.get("cycles"),
                **{event: region["events"][event]["mean"] for event in EVENTS})


# Returns the per-operation slope of one event between the short and long runs so the caller can
# cancel fixed startup overhead and compare tools on the added work alone.
def incremental(short, long, event, batch):
    low, high = short[event], long[event]
    if not (math.isfinite(low) and math.isfinite(high) and 0 < low < high):
        raise ValueError(f"invalid or non-increasing {event} counts: {low}, {high}")
    return (high - low) / batch


# Condenses a list of signed percentage differences into median, MAD, absolute percentiles, and
# modified z-score outlier indices so the reference comparison is reported without being swayed by
# occasional noise.
def robust_summary(values):
    center = statistics.median(values)
    deviations = [abs(value - center) for value in values]
    mad = statistics.median(deviations)
    absolute = sorted(map(abs, values))
    return dict(median=center, mad=mad, median_absolute=statistics.median(absolute),
                p90_absolute=absolute[math.ceil(0.9 * len(values)) - 1], maximum_absolute=absolute[-1],
                outliers=[i for i, deviation in enumerate(deviations, 1) if deviation > 3.5 * 1.4826 * mad])


# Pin the process to one CPU. Measure each tool at the requested rounds and at twice that size.
# Reverse the complete order on odd zero-based trials before comparing Cyclemeter increments with
# perf stat and optional LIKWID readings.
def compare(options):
    if not hasattr(os, "sched_setaffinity"):
        raise ValueError("Linux CPU affinity required")
    os.sched_setaffinity(0, {options.cpu})
    host = host_info(options.cpu)
    print(f"CPU {options.cpu} on {host['model']}")
    tools = ["perf", "Cyclemeter"]
    if options.likwid != "off":
        capability = execute([options.benchmark, "1", "1", "capabilities"]).stdout.strip()
        if capability == "likwid-perf":
            options.likwid_events = options.likwid_events or marker_events(options.cpu)
            events = options.likwid_events.split(",")
            if len(events) != 2 or any(len(event.split(":")) != 2 or not all(event.split(":"))
                                      for event in events):
                raise ValueError("expected two LIKWID EVENT:COUNTER entries without extra filters")
            tools.append("LIKWID")
        elif options.likwid == "required":
            raise ValueError("LIKWID perf_event build required")
        else:
            print("LIKWID unavailable (needs a perf_event build), comparing perf stat only", file=sys.stderr)

    summaries = []
    trials = []
    backend = None
    for rounds in options.rounds or [1000]:
        batch = options.batch or int(execute([options.benchmark, str(rounds), "1", "calibrate"]).stdout)
        if not 1 <= batch <= 65536:
            raise ValueError("invalid calibrated batch size")
        print(f"{rounds} extra rounds, {batch} operations per batch, {options.samples} batches, {options.pairs} pairs")
        differences = {(tool, event): [] for tool in tools if tool != "Cyclemeter" for event in EVENTS}
        for trial in range(options.pairs):
            # Keep the outer loop and marker count fixed. Only the measured inner work doubles.
            readings = {tool: {} for tool in tools}
            order = [(tool, size) for size in (rounds, 2 * rounds) for tool in tools]
            for tool, size in (order if trial % 2 == 0 else reversed(order)):
                initial = cpu_snapshot(options.cpu)
                data = measure(options, tool, size, batch)
                data["noise"] = noise_summary(initial, cpu_snapshot(options.cpu))
                readings[tool][size] = data
                if tool == "Cyclemeter":
                    if backend is not None and data["backend"] != backend:
                        raise ValueError("Cyclemeter counter access changed across measurements")
                    backend = data["backend"]
            slopes = {tool: {event: incremental(data[rounds], data[2 * rounds], event, batch)
                             for event in EVENTS} for tool, data in readings.items()}
            for (tool, event), values in differences.items():
                values.append(100 * (slopes["Cyclemeter"][event] / slopes[tool][event] - 1))
            trials.append(dict(rounds=rounds, batch=batch, pair=trial + 1, readings=readings, incremental=slopes))
        ratings = [reading["quality"] for trial in trials[-options.pairs:]
                   for reading in trial["readings"]["Cyclemeter"].values()]
        print(f"Cyclemeter stable runs {ratings.count('stable')}/{len(ratings)}")
        for (tool, event), values in differences.items():
            summary = robust_summary(values)
            summaries.append(dict(rounds=rounds, tool=tool, event=event, **summary))
            print(f"Cyclemeter vs {tool} {event}: median signed difference {summary['median']:+.5f}%, "
                  f"median absolute difference {summary['median_absolute']:.5f}%, "
                  f"p90 absolute {summary['p90_absolute']:.5f}%, MAD {summary['mad']:.5f} pp, "
                  f"flagged pairs {summary['outliers']}")
    return dict(host=host, samples=options.samples, backend=backend, trials=trials,
                perf_window=options.perf_window, summaries=summaries,
                likwid_events=options.likwid_events if "LIKWID" in tools else None)


# Parses CLI options, validates ranges, resolves each requested CPU, calls compare once per CPU, and
# optionally writes the raw observations as JSON, returning 2 on recognized failure types.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmark")
    parser.add_argument("--cpu", action="append", required=True, help="CPU number or auto, repeat to test sequentially")
    parser.add_argument("--perf-window", choices=("controlled", "process"), default="controlled",
                        help="enable counters around the workload (default) or count the entire plain process")
    parser.add_argument("--rounds", type=int, action="append", help="repeat for a sweep, default 1000")
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--samples", type=int, default=2000)
    parser.add_argument("--batch", type=int, help="operations per sample, default automatic")
    parser.add_argument("--likwid", choices=("auto", "required", "off"), default="auto")
    parser.add_argument("--likwid-events", help="LIKWID user instructions and cycles event string in that order")
    parser.add_argument("--output", type=Path, help="new JSON file for raw observations and incremental counts")
    args = parser.parse_args()
    if (args.pairs < 1 or not 100 <= args.samples <= 1000000
            or any(not 1 <= r <= 2147483647 for r in args.rounds or [])
            or (args.batch is not None and not 1 <= args.batch <= 65536)):
        parser.error("invalid CPU, pairs, rounds, samples or batch size")
    try:
        args.cpu = [resolve_cpu(cpu) for cpu in args.cpu]
        if len(set(args.cpu)) != len(args.cpu):
            raise ValueError("requested CPUs must be distinct")
        runs = [compare(argparse.Namespace(**{**vars(args), "cpu": cpu})) for cpu in args.cpu]
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                json.dump({"runs": runs}, file, indent=2, allow_nan=False)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError) as error:
        print(f"reference failed: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
