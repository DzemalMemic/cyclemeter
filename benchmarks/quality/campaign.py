"""Compare two Cyclemeter builds on the same pinned CPU and replay adaptive controls."""

import csv
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

import experiment
from study import parse
from run_pairs import resolve_cpu, cpu_snapshot, noise_summary

METHODS = (
    "base/empty",
    "new/empty",
    "base/leaf",
    "new/leaf",
    "new/buffered",
    "base/quicksort",
    "new/quicksort",
)
TUNED_METHODS = (*METHODS, "new/packed")
BUDGET = 18


# Translate a build/kind token into driver arguments. Route empty and QuickSort methods to their
# binaries. The leaf driver uses buffered for the larger queue and candidate for the ordinary
# recorder.
def command(method, seed):
    build, kind = method.split("/")
    if kind == "empty":
        return [method, "2"]
    if kind == "packed":
        return ["new/quicksort", "packed"]
    if kind == "quicksort":
        return [method, "compact"]
    return [
        build + "/leaf",
        "buffered" if kind == "buffered" else "candidate",
        str(seed),
    ]


# Runs one quality session where each method is scheduled in shuffled rounds with a shared seed
# until it has consumed the 18 s budget, logging every attempt to quality-N.jsonl.
def session(number, methods=METHODS):
    elapsed = dict.fromkeys(methods, 0.0)
    rng = random.Random(25131100 + number)
    with Path(f"quality-{number}.jsonl").open("x") as stream:
        while min(elapsed.values()) < BUDGET:
            pending = [method for method in methods if elapsed[method] < BUDGET]
            rng.shuffle(pending)
            seed = rng.randrange(1, 2**32)
            for method in pending:
                args = command(method, seed)
                start = time.monotonic()
                text = subprocess.check_output(args, text=True, timeout=10)
                duration = time.monotonic() - start
                elapsed[method] += duration
                rows = (
                    parse(text, "compact")
                    if method.endswith(("quicksort", "packed"))
                    else next(csv.reader([text.strip()]))
                )
                print(
                    json.dumps([method, duration, seed, rows], allow_nan=False),
                    file=stream,
                )
    print("Session", number, "paired controls complete", flush=True)


# Pins execution to the operator-chosen CPU, overrides experiment.MODES to adaptive, and for each of
# six sessions runs the requested phase plus a noise snapshot around it.
def main(cpu, phase):
    print("Automatic CPU recommendation", resolve_cpu("auto"), "fixed test CPU", cpu)
    os.sched_setaffinity(0, {cpu})
    experiment.MODES = ("adaptive",)
    assert experiment.BUDGET == BUDGET
    for n in range(1, 7):
        if n > 1:
            time.sleep(20)
        print("Session", n, "started", flush=True)
        before = cpu_snapshot(cpu)
        if phase == "tuned":
            experiment.session(n, adaptive_center=True)
            session(n, TUNED_METHODS)
            # Independent null check, with a fresh pilot, seeds and time budget.
            experiment.session(n + 6, adaptive_center=True, cases=(10000,))
        if phase in ("full", "adaptive"):
            experiment.session(n)
        if phase in ("full", "paired"):
            session(n)
        Path(f"noise-{n}.json").write_text(
            json.dumps(noise_summary(before, cpu_snapshot(cpu)))
        )
        print("Session", n, "complete", flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2])
