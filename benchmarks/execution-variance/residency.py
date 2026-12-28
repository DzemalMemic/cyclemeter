"""Matched branch and pointer-chase study. Charge each process to its own arm."""

import os
from pathlib import Path
import statistics
import time

from experiment import BUDGET, SEED
from run import session, observe

ARMS = ("control", "late", "buffered")
PAIRED_ARMS = ("control", "buffered", "paired")


def methods_for(arms):
    """Add one equal-length positive control per variant in deterministic order."""
    return (*arms, *("positive_" + name for name in arms))


METHODS = methods_for(ARMS)
WORKLOADS = ("branch", "memory")


def pilot(arms=ARMS):
    """Check for a clear physical increase before opening any session files."""
    for work in WORKLOADS:
        for mode in arms:
            votes = [observe(mode, work, 11000, SEED + i)[0] for i in range(6)]
            valid = [v for v in votes if v is not None]
            if len(valid) < 3 or not 3 < statistics.median(valid) < 35:
                raise RuntimeError((work, mode, votes))
            print("Pilot", work, mode, len(valid), statistics.median(valid), flush=True)


def main():
    """Run the original study or replace late warm-up alone with pair preparation."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--paired", action="store_true", help="compare control, buffered and paired"
    )
    parser.add_argument(
        "--pilot", action="store_true", help="stop after the smoke test"
    )
    args = parser.parse_args()
    arms = PAIRED_ARMS if args.paired else ARMS
    if BUDGET != 18:
        raise ValueError("unexpected time budget")
    pilot(arms)
    if args.pilot:
        return
    root = Path.cwd()
    for work in WORKLOADS:
        (root / work).mkdir()
        (root / work / "native").symlink_to("../native")
    for n in range(1, 7):
        if n > 1:
            time.sleep(20)
        for work in WORKLOADS if n % 2 else reversed(WORKLOADS):
            print("Session", n, work, "started", flush=True)
            os.chdir(root / work)
            try:
                session(work, n, methods_for(arms))
            finally:
                os.chdir(root)
        print("Session", n, "complete", flush=True)


if __name__ == "__main__":
    main()
