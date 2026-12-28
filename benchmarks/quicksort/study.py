"""Six rounds of identical sort inputs. Startup and rejected attempts consume budget."""

import argparse
import json
import math
import os
import platform
import random
import subprocess
import time
from pathlib import Path
from perf_windows import WINDOWS, run_perf

METHODS = ("clock", "cyclemeter", "google", "ankerl", "papi", "likwid", "perf")
PREPARED_METHODS = (*METHODS, "prepared")
PROCESS_METHODS = (*PREPARED_METHODS, "deferred")
PREDICTOR_METHODS = (*PROCESS_METHODS, "warm", "alternating", "shuffled")
BRANCH_COST_METHODS = (
    "cyclemeter",
    "prepared",
    "deferred",
    "warm",
    "shuffled",
    "compact",
)
HYBRID_METHODS = (*BRANCH_COST_METHODS, "hybrid")
LAYOUT_METHODS = ("compact", "aligned", "reverse", "combined")
SECONDS = 18
SESSIONS = 6


# Parses ten whitespace-separated QuickSort rows into latency, cycles, instructions and quiet
# quadruples, substituting the per-window perf stat counts when the method is perf.
def parse(stdout, method, perf=None):
    lines = stdout.splitlines()
    if len(lines) != WINDOWS or (
        method == "perf" and (not perf or len(perf) != WINDOWS)
    ):
        raise ValueError("expected ten QuickSort rows")
    rows = []
    for index, line in enumerate(lines):
        ns, cyc, ins, quiet = line.split()
        latency = int(ns)
        cycles, instructions = (
            perf[index] if method == "perf" else (float(cyc), float(ins))
        )
        if (
            quiet not in ("0", "1")
            or latency <= 0
            or any(not math.isfinite(x) or x < 0 for x in (cycles, instructions))
        ):
            raise ValueError("invalid timing or counters")
        rows.append([latency, cycles, instructions, int(quiet)])
    return rows


# Executes ./quicksort for a method, routing perf through run_perf for counter capture and otherwise
# running the subprocess with a timeout before parsing its output.
def run(method):
    command = ["./quicksort", method]
    if method == "perf":
        stdout, perf = run_perf(command)
        return parse(stdout, method, perf)
    result = subprocess.run(command, text=True, capture_output=True, timeout=8)
    if result.returncode:
        raise RuntimeError(result.stderr[-600:])
    return parse(result.stdout, method)


# Configure the backends and check every method before recording. Unless only checking availability,
# shuffle active methods until each consumes its own budget in each of six sessions.
def study(host, cpu, controller, check, methods=METHODS, run_method=run):
    if os.sched_getaffinity(0) != {cpu} or controller == cpu:
        raise ValueError("expected one workload CPU and a separate controller")
    events = (
        "CPU_CLOCKS_UNHALTED:PMC0,RETIRED_INSTRUCTIONS:PMC1"
        if host == "amd"
        else "CPU_CLK_UNHALTED_CORE:FIXC1,INSTR_RETIRED_ANY:FIXC0"
    )
    os.environ.update(
        LIKWID_MODE="2",
        LIKWID_THREADS=str(cpu),
        LIKWID_EVENTS=events,
        LIKWID_FORCE="-1",
        LIKWID_FILEPATH=str(Path("markers.txt").resolve()),
        CYCLEMETER_PERF_CONTROLLER_CPU=str(controller),
        CYCLEMETER_COUNTER_ACCESS="user_space",
    )
    print(
        host,
        cpu,
        controller,
        platform.release(),
        subprocess.check_output(["perf", "version"], text=True).strip(),
        flush=True,
    )
    available = []
    for method in methods:
        try:
            rows = run_method(method)
            if not any(
                q and (method == "clock" or c > 0 and i > 0) for _, c, i, q in rows
            ):
                raise ValueError("all ten samples missing")
            print(method, "preflight", rows[0], flush=True)
            available.append(method)
        except Exception as exc:
            print(method, "unavailable", str(exc)[:700], flush=True)
    if check:
        return int(len(available) != len(methods))
    if len(available) != len(methods):
        raise RuntimeError("preflight failed")
    with open("samples.jsonl", "x") as output:
        for session in range(1, SESSIONS + 1):
            if session > 1:
                time.sleep(20)
            print("Session", session, "started", flush=True)
            elapsed = dict.fromkeys(methods, 0.0)
            rng = random.Random(20261226 + session)
            while min(elapsed.values()) < SECONDS:
                order = [m for m in methods if elapsed[m] < SECONDS]
                rng.shuffle(order)
                for m in order:
                    before = time.monotonic()
                    rows = run_method(m)
                    dt = time.monotonic() - before
                    elapsed[m] += dt
                    print(
                        json.dumps([session, m, dt, rows], allow_nan=False), file=output
                    )
            output.flush()
            print("Finished", session, elapsed, flush=True)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("host", choices=["amd", "intel"])
    parser.add_argument("cpu", type=int)
    parser.add_argument("controller", type=int)
    parser.add_argument("--check", action="store_true")
    schedule = parser.add_mutually_exclusive_group()
    schedule.add_argument(
        "--prepared",
        action="store_true",
        help="Also run Cyclemeter with prepared thread-local regions",
    )
    schedule.add_argument(
        "--process-study",
        action="store_true",
        help="Include prepared and deferred QuickSort measurements",
    )
    schedule.add_argument(
        "--predictor-study",
        action="store_true",
        help="Include extended warm-up and two balanced branch histories",
    )
    schedule.add_argument(
        "--branch-cost",
        action="store_true",
        help="Compare Cyclemeter paths with full and compact branch histories",
    )
    schedule.add_argument(
        "--hybrid-study",
        action="store_true",
        help="Include the hybrid branch history alongside the branch cost controls",
    )
    schedule.add_argument(
        "--layout-study",
        action="store_true",
        help="Compare compact with stack alignment, reverse block copies and both",
    )
    args = parser.parse_args()
    methods = PREPARED_METHODS if args.prepared else METHODS
    if args.process_study:
        methods = PROCESS_METHODS
    elif args.predictor_study:
        methods = PREDICTOR_METHODS
    elif args.branch_cost:
        methods = BRANCH_COST_METHODS
    elif args.hybrid_study:
        methods = HYBRID_METHODS
    elif args.layout_study:
        methods = LAYOUT_METHODS
    raise SystemExit(study(args.host, args.cpu, args.controller, args.check, methods))
