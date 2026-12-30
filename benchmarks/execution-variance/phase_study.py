"""Run the two schedules on one target workload with an intermittent control."""

import argparse
import os
from pathlib import Path
import time

from residency import (
    HISTORY_ARMS,
    MIRRORED_ARMS,
    PHASE_ARMS,
    WORKLOADS,
    methods_for,
    pilot,
)
from run import observe, session


def checked(mode, work, case, seed, *, launcher=(), retry_switches=False):
    """Charge retries of failed pre-capture huge-page allocations to this condition."""
    start = time.monotonic()
    for attempt in range(9):
        try:
            if retry_switches:
                return observe(
                    mode, work, case, seed, launcher=launcher, retry_switches=True
                )
            if launcher:
                return observe(mode, work, case, seed, launcher=launcher)
            return observe(mode, work, case, seed)
        except RuntimeError as exc:
            if (
                work != "memory"
                or exc.args != ((mode, work, "page size not confirmed"),)
                or attempt == 8
                or time.monotonic() - start > 6
            ):
                raise
            print("Retry allocation", mode, work, case, seed, attempt + 1, flush=True)
            time.sleep(min(0.8, 0.03 * 2**attempt))


def capture_session(work, n, arms=PHASE_ARMS):
    """Restart only an incomplete session after repeated pre-capture allocation failure."""
    for attempt in range(1, 5):
        print("Session", n, work, "started", attempt, flush=True)
        try:
            session(work, n, methods_for(arms), observer=checked)
            return
        except RuntimeError as exc:
            if (
                work != "memory"
                or attempt == 4
                or not any(
                    exc.args == ((mode, work, "page size not confirmed"),)
                    for mode in methods_for(arms)
                )
            ):
                raise
            rejected = Path(f"rejected-{n}-{attempt}")
            rejected.mkdir()
            partial = Path(f"session-{n}.jsonl")
            partial.rename(rejected / partial.name)
            print("Rejected incomplete session", n, attempt, flush=True)
            time.sleep(20)


def study(work, *, history=False, mirrored=False):
    """Use a fresh directory and preserve all sessions, including failed attempts."""
    arms = HISTORY_ARMS if history else PHASE_ARMS
    if mirrored:
        arms = MIRRORED_ARMS
    pilot(arms, workloads=(work,) if arms != PHASE_ARMS else WORKLOADS)
    root = Path.cwd()
    Path(work).mkdir()
    try:
        os.chdir(work)
        Path("native").symlink_to("../native")
        for n in range(1, 7):
            if n > 1:
                time.sleep(20)
            capture_session(work, n, arms)
            print("Session", n, "complete", flush=True)
    finally:
        os.chdir(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", choices=WORKLOADS)
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument(
        "--mirrored",
        action="store_true",
        help="compare crossover with locally balanced group orientations",
    )
    comparison.add_argument(
        "--history",
        action="store_true",
        help="compare crossover with fixed branch history",
    )
    args = parser.parse_args()
    study(args.work, history=args.history, mirrored=args.mirrored)
