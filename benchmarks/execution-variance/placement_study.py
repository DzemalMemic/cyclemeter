"""Linux core scheduling, SMT load and utilization hints on unchanged crossover windows."""

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import statistics
import time

from experiment import SEED
from phase_study import checked
from residency import PLACEMENT_ARMS, methods_for
from run import session
from smt_study import check_cpus, competitor

POLICIES = ("pinned", "isolated", "high", "separate", "sibling", "protected")
SYS_CPU = Path("/sys/devices/system/cpu")


def order(n):
    """Six-period balanced order. Each ordered pair of neighbors occurs once."""
    return tuple(POLICIES[(i + n - 1) % 6] for i in (0, 1, 5, 2, 4, 3))


def physical_order(n):
    """Alternate the paired reference and the combined hardware intervention."""
    pair = ("pinned", "offline_fixed")
    return pair if n % 2 else pair[::-1]


def placement(policy, sibling, other):
    """Only the benchmark gets a private cookie. The load stays in the default group."""
    if policy not in POLICIES:
        raise ValueError("unknown placement")
    mode = {"protected": "isolated", "isolated": "isolated", "high": "high"}.get(
        policy, "launcher"
    )
    target = {"sibling": sibling, "protected": sibling, "separate": other}.get(policy)
    return mode, target


def cpu_ticks(cpus):
    """Linux accounts guest time within user time. Omit guest columns."""
    wanted = {f"cpu{cpu}" for cpu in cpus}
    ticks = {}
    with open("/proc/stat") as stream:
        for line in stream:
            name, *values = line.split()
            if name in wanted:
                user, nice, system, idle, wait, irq, softirq, steal = map(
                    int, values[:8]
                )
                busy = user + nice + system + irq + softirq + steal
                ticks[name] = (busy, busy + idle + wait)
            if len(ticks) == len(cpus):
                return [ticks[f"cpu{cpu}"] for cpu in cpus]
    raise RuntimeError("missing CPU statistics")


def block(work, n, policy, cpus, stream):
    if policy == "offline_fixed":
        if (SYS_CPU / f"cpu{cpus[1]}/online").read_text().strip() != "0":
            raise RuntimeError("expected offline SMT sibling")
        launcher, target = "launcher", None
        # Linux omits the offline CPU from /proc/stat. Keep its occupancy missing.
        cpus = (cpus[0], cpus[2])
    else:
        launcher, target = placement(policy, *cpus[1:])
    freq = SYS_CPU / f"cpu{cpus[0]}/cpufreq/scaling_cur_freq"

    def observe(mode, workload, case, seed):
        start = cpu_ticks(cpus)
        with competitor(target) if target is not None else nullcontext():
            result = checked(
                mode, workload, case, seed, launcher=("./smt_exec", launcher)
            )
            khz = int(freq.read_text())
            end = cpu_ticks(cpus)
        print(json.dumps([policy, mode, case, seed, khz, start, end]), file=stream)
        return result

    session(work, n, methods_for(PLACEMENT_ARMS), observer=observe)


def capture_block(work, n, policy, cpus):
    """Keep interrupted blocks separate and restart only failed page allocations."""
    for attempt in range(1, 5):
        try:
            with open(f"telemetry-{n}.jsonl", "x") as stream:
                block(work, n, policy, cpus, stream)
            return
        except RuntimeError as exc:
            if (
                work != "memory"
                or attempt == 4
                or not any(
                    exc.args == ((mode, work, "page size not confirmed"),)
                    for mode in methods_for(PLACEMENT_ARMS)
                )
            ):
                raise
            rejected = Path(f"rejected-{n}-{attempt}")
            rejected.mkdir()
            for stem in ("telemetry", "session"):
                path = Path(f"{stem}-{n}.jsonl")
                path.rename(rejected / path)
            print("Rejected incomplete block", n, policy, attempt, flush=True)
            time.sleep(20)


def pinned_order(n):
    """Repeat only the unmodified CPU affinity reference for the miss study."""
    return ("pinned",)


def study(work, cpus, schedule=order):
    check_cpus(*cpus)
    root = Path.cwd()
    print("Preflight", work, cpus, flush=True)
    for policy in schedule(1):
        folder = root / policy / work
        folder.mkdir(parents=True)
        for name in ("native", "smt_exec"):
            (folder / name).symlink_to(Path("../..") / name)
    pilot = [
        checked(
            "crossover", work, 11000, SEED + i, launcher=("./smt_exec", "launcher")
        )[0]
        for i in range(6)
    ]
    valid = [x for x in pilot if x is not None]
    print("Pilot", work, len(valid), valid, flush=True)
    if len(valid) < 3 or not 3 < statistics.median(valid) < 35:
        raise RuntimeError("failed 10% preflight")
    for n in range(1, 7):
        if n > 1:
            time.sleep(20)
        for policy in schedule(n):
            folder = root / policy / work
            print("Session", n, policy, "started", flush=True)
            try:
                os.chdir(folder)
                capture_block(work, n, policy, cpus)
            finally:
                os.chdir(root)
            print("Session", n, policy, "finished", flush=True)
        print("Session", n, "complete", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", choices=("branch", "memory"))
    parser.add_argument("cpu", type=int)
    parser.add_argument("sibling", type=int)
    parser.add_argument("other", type=int)
    parser.add_argument(
        "--pinned", action="store_true", help="only the pinned reference"
    )
    args = parser.parse_args()
    study(
        args.work,
        (args.cpu, args.sibling, args.other),
        pinned_order if args.pinned else order,
    )
