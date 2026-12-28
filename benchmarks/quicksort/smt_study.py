"""Run the unchanged compact executable under Linux scheduling and load controls."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import os
import select
import subprocess

from study import parse, run, study

METHODS = (
    "compact",
    "launcher",
    "isolated",
    "high",
    "low",
    "isolated_high",
    "other_core",
    "sibling",
    "same_cpu",
    "isolated_busy",
)


# Require three distinct, non-negative CPU IDs. Only the workload CPU and its SMT sibling form the
# kernel's entire thread_siblings_list for that core. The third CPU must be outside the pair.
def validate_topology(cpu, sibling, other, siblings):
    if (
        min(cpu, sibling, other) < 0
        or len({cpu, sibling, other}) != 3
        or {cpu, sibling} != siblings
    ):
        raise ValueError("expected a two-thread physical core and one separate CPU")


# Reads the workload CPU's thread siblings, validates the topology, confirms all three CPUs are
# schedulable here and pins the controller to the workload CPU.
def check_cpus(cpu, sibling, other):
    root = Path("/sys/devices/system/cpu")
    text = (root / f"cpu{cpu}/topology/thread_siblings_list").read_text().strip()
    siblings = set()
    for item in text.split(","):
        pair = list(map(int, item.split("-")))
        siblings.update(range(pair[0], pair[-1] + 1))
    validate_topology(cpu, sibling, other, siblings)
    if not {cpu, sibling, other} <= os.sched_getaffinity(0):
        raise ValueError("all selected CPUs must be available before pinning")
    os.sched_setaffinity(0, {cpu})


# Context manager that starts a background load process on a target CPU, waits for its ready byte,
# then tears it down cleanly on exit.
@contextmanager
def competitor(cpu):
    with subprocess.Popen(
        ["./smt_exec", "load", str(cpu)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as process:
        try:
            if (
                not select.select([process.stdout], [], [], 3)[0]
                or process.stdout.read(1) != b"1"
            ):
                raise RuntimeError("competitor did not start")
            yield
            if process.poll() is not None:
                raise RuntimeError("competitor exited before the benchmark")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
        if process.returncode:
            raise RuntimeError("competitor failed")


# Runs the compact binary under a named scheduling policy via smt_exec and parses its ten QuickSort
# rows, raising with captured stderr on failure.
def measure(policy):
    result = subprocess.run(
        ["./smt_exec", policy], capture_output=True, text=True, timeout=8
    )
    if result.returncode:
        raise RuntimeError(
            f"{policy} failed ({result.returncode}) {result.stderr[-300:]}"
        )
    return parse(result.stdout, "compact")


# Dispatches one SMT study method to either a plain compact run, a bare policy measurement, or a
# measurement with a co-resident competitor on the chosen CPU.
def trial(method, cpu, sibling, other):
    if method == "compact":
        return run("compact")
    locations = {
        "other_core": other,
        "same_cpu": cpu,
        "sibling": sibling,
        "isolated_busy": sibling,
    }
    if method in locations:
        with competitor(locations[method]):
            return measure("isolated" if method == "isolated_busy" else "launcher")
    return measure(method)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=["amd", "intel"])
    parser.add_argument("cpu", type=int)
    parser.add_argument("sibling", type=int)
    parser.add_argument("other", type=int)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    check_cpus(args.cpu, args.sibling, args.other)
    print(
        "Workload, sibling and other CPU",
        args.cpu,
        args.sibling,
        args.other,
        flush=True,
    )

    # Closure that binds the parsed CPU triple so study can invoke each method name without having
    # to pass the topology arguments through.
    def run_trial(method):
        return trial(method, args.cpu, args.sibling, args.other)

    raise SystemExit(
        study(args.host, args.cpu, args.other, args.check, METHODS, run_trial)
    )
