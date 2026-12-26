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
SECONDS = 18
SESSIONS = 6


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


def run(method):
    command = ["./quicksort", method]
    if method == "perf":
        stdout, perf = run_perf(command)
        return parse(stdout, method, perf)
    result = subprocess.run(command, text=True, capture_output=True, timeout=8)
    if result.returncode:
        raise RuntimeError(result.stderr[-600:])
    return parse(result.stdout, method)


def study(host, cpu, controller, check):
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
    for method in METHODS:
        try:
            rows = run(method)
            if not any(
                q and (method == "clock" or c > 0 and i > 0) for _, c, i, q in rows
            ):
                raise ValueError("all ten samples missing")
            print(method, "preflight", rows[0], flush=True)
            available.append(method)
        except Exception as exc:
            print(method, "unavailable", str(exc)[:700], flush=True)
    if check:
        return int(len(available) != len(METHODS))
    if len(available) != len(METHODS):
        raise RuntimeError("preflight failed")
    with open("samples.jsonl", "x") as output:
        for session in range(1, SESSIONS + 1):
            if session > 1:
                time.sleep(20)
            print("Session", session, "started", flush=True)
            elapsed = dict.fromkeys(METHODS, 0.0)
            rng = random.Random(20261226 + session)
            while min(elapsed.values()) < SECONDS:
                order = [m for m in METHODS if elapsed[m] < SECONDS]
                rng.shuffle(order)
                for m in order:
                    before = time.monotonic()
                    rows = run(m)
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
    args = parser.parse_args()
    raise SystemExit(study(args.host, args.cpu, args.controller, args.check))
