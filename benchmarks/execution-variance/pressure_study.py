"""Contrast fixed and adaptive placement under a sustained competing process."""

import argparse
from contextlib import contextmanager
import json
import os
import select
import subprocess
import sys
import time

from core_load import RoundPlacement, validate_pairs
from experiment import BUDGET, SEED, summarize
from phase_study import checked


def worker(cpu, busy_us):
    """Run a busy interval every 4 ms. Stop on controller EOF or timeout."""
    os.sched_setaffinity(0, {cpu})
    busy_seconds = busy_us / 1_000_000
    deadline = time.monotonic() + 90
    print("1", flush=True)
    while time.monotonic() < deadline:
        start = time.monotonic()
        while time.monotonic() - start < busy_seconds:
            pass
        wait = max(0, start + 0.004 - time.monotonic())
        if select.select([sys.stdin], [], [], wait)[0]:
            return
    raise TimeoutError("controller exceeded the competitor lifetime")


@contextmanager
def pressure(cpu, busy_us=2000):
    with subprocess.Popen(
        [
            sys.executable,
            "-B",
            __file__,
            "--worker",
            str(cpu),
            "--busy-us",
            str(busy_us),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as process:
        try:
            if (
                not select.select([process.stdout], [], [], 5)[0]
                or process.stdout.read(1) != b"1"
            ):
                raise RuntimeError("competitor did not start")
            yield
            if process.poll() is not None:
                raise RuntimeError("competitor stopped early")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
        if process.returncode:
            raise RuntimeError("competitor failed")


def capture(work, pairs, policy, seed):
    """One A/A condition. Reconsider placement every nine launches."""
    os.sched_setaffinity(0, {pairs[int(policy == "destination")][0]})
    adaptive = policy in ("adaptive", "direct")
    selector = RoundPlacement(pairs, direct=policy == "direct")
    records = []
    samples = []
    elapsed = 0.0
    switches = 0
    while elapsed < BUDGET:
        start = time.monotonic()
        if adaptive and len(records) % 9 == 0:
            selector()
        vote, raw, marker = checked(
            "crossover",
            work,
            10000,
            seed + len(records),
            launcher=("./smt_exec", "launcher"),
            retry_switches=work == "memory",
        )
        seconds = time.monotonic() - start
        elapsed += seconds
        records.append((seconds, vote))
        samples.append((raw, marker))
        switches += marker[4]
    return dict(
        adaptive=adaptive,
        switches=switches,
        rounds=selector.history,
        records=records,
        samples=samples,
        summary=summarize(records, 10000),
    )


def policy_order(session, target, compare_placement):
    if not compare_placement:
        return (
            ("fixed", "adaptive") if (session + target) % 2 else ("adaptive", "fixed")
        )
    # Reverse each successive pair of sessions to balance early and late positions.
    policies = ("fixed", "adaptive", "destination", "direct")
    start = ((session - 1) // 2 + target) % len(policies)
    order = policies[start:] + policies[:start]
    return order if (session + target) % 2 else order[::-1]


def compare(work, pairs, session, busy_us, *, compare_placement=False):
    if compare_placement and len(pairs) != 2:
        raise ValueError("the destination control requires exactly one spare")
    validate_pairs(pairs, os.sched_getaffinity(0))
    seed = SEED + 10000 * (session - 1)
    with open("pressure.jsonl", "x") as stream:
        for target in (0, 1):
            with pressure(pairs[0][target], busy_us):
                for policy in policy_order(session, target, compare_placement):
                    result = capture(work, pairs, policy, seed)
                    if compare_placement:
                        result.update(policy=policy, direct=policy == "direct")
                    print(
                        json.dumps(
                            dict(
                                work=work,
                                session=session,
                                busy_us=busy_us,
                                pairs=pairs,
                                target=target,
                                **result,
                            ),
                            allow_nan=False,
                        ),
                        file=stream,
                        flush=True,
                    )
                    print(
                        "Session",
                        target + 1,
                        work,
                        policy,
                        result["summary"],
                        flush=True,
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--worker", type=int)
    mode.add_argument("--work", choices=("branch", "memory"))
    parser.add_argument("--pair", type=int, nargs=2, action="append")
    parser.add_argument("--session", type=int, choices=range(1, 7), default=1)
    parser.add_argument("--busy-us", type=int, choices=(1400, 2000), default=2000)
    parser.add_argument(
        "--compare-placement",
        action="store_true",
        help="include fixed destination and direct contention controls",
    )
    args = parser.parse_args()
    if args.worker is not None:
        worker(args.worker, args.busy_us)
    elif args.pair and len(args.pair) > 1:
        compare(
            args.work,
            args.pair,
            args.session,
            args.busy_us,
            compare_placement=args.compare_placement,
        )
    else:
        parser.error("specify a primary and at least one spare --pair")
