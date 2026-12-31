"""Six fresh processes per condition, with randomized order and held-out seeds."""

import argparse
import json
import os
from pathlib import Path
import random
import subprocess

WORKS = "branch predictable contended l1 l2 l3 ram scalar simd json fix hash book queue allocation".split()
MODES = "cycles dual latency full region sampled".split()
SEEDS = (40699, 144061, 172597, 295249, 362339, 484033)


def capture(cpu, sibling, name, seed, extra, budget):
    def command(core, target):
        return [
            "taskset",
            "-c",
            str(core),
            "./workloads",
            target,
            str(seed),
            str(extra),
            str(budget),
        ]

    peer = subprocess.Popen(command(sibling, "burn")) if name == "contended" else None
    try:
        text = subprocess.check_output(
            command(cpu, name), text=True, timeout=budget + 40
        )
        if peer and peer.poll() is not None:
            raise RuntimeError("SMT worker exited early")
    finally:
        if peer:
            peer.terminate()
            peer.wait()
    lines = text.splitlines()
    tag, attempts, valid_or_rejected, elapsed, *metrics = lines[-1].split()
    if float(elapsed) < budget or not int(attempts):
        raise RuntimeError("incomplete window")
    if name in MODES:
        if (
            tag != "overhead"
            or len(metrics) != 5
            or not 0 < int(valid_or_rejected) <= int(attempts)
        ):
            raise RuntimeError("missing overhead evidence")
    else:
        if tag != "done" or len(lines) != 37 or int(valid_or_rejected) > int(attempts):
            raise RuntimeError("invalid work window")
        if sum(int(row.split()[1]) for row in lines[:-1]) + int(
            valid_or_rejected
        ) != int(attempts):
            raise RuntimeError("incomplete quartets")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cpu", type=int)
    parser.add_argument("sibling", type=int)
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    family = (
        Path(f"/sys/devices/system/cpu/cpu{args.cpu}/topology/thread_siblings_list")
        .read_text()
        .strip()
    )
    if family != ",".join(map(str, sorted([args.cpu, args.sibling]))):
        raise ValueError(f"unexpected topology {family}")
    if not {args.cpu, args.sibling} <= os.sched_getaffinity(0):
        raise ValueError("study CPUs unavailable")
    budget = 0.2 if args.pilot else 18
    for session, seed in enumerate((137,) if args.pilot else SEEDS, 1):
        print("Session", session, "started", flush=True)
        conditions = [(name, extra) for name in WORKS for extra in (0, 1)] + [
            (name, 0) for name in MODES
        ]
        random.Random(seed).shuffle(conditions)
        output = Path("pilot" if args.pilot else f"session-{session}")
        output.mkdir()
        for name, extra in conditions:
            text = capture(args.cpu, args.sibling, name, seed, extra, budget)
            (output / f"{name}-{extra}.txt").write_text(text)
            print("Session", session, name, extra, text.splitlines()[-1], flush=True)
        (output / "manifest.json").write_text(
            json.dumps(
                dict(
                    seed=seed,
                    budget=budget,
                    order=conditions,
                    cpu=args.cpu,
                    sibling=args.sibling,
                )
            )
        )
        print("Session", session, "finished", flush=True)


if __name__ == "__main__":
    main()
