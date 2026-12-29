"""Compare two counter builds from a fresh directory containing their four binaries."""

import hashlib
import os
from pathlib import Path
import random
import subprocess
import time

from experiment import BUDGET
from residency import WORKLOADS, methods_for, pilot
from run import session

BUILDS = ("base", "candidate")
ARMS = ("crossover",)


def overhead(number):
    """Randomize processes until each event count and build has spent 18 seconds."""
    rng = random.Random(43311 + number)
    elapsed = {(build, count): 0.0 for build in BUILDS for count in (2, 4)}
    with Path("overhead.csv").open("a") as output:
        while min(elapsed.values()) < BUDGET:
            active = [key for key, value in elapsed.items() if value < BUDGET]
            rng.shuffle(active)
            for build, count in active:
                start = time.monotonic()
                line = subprocess.check_output(
                    ["./overhead-" + build, str(count)], timeout=4, text=True
                ).strip()
                seconds = time.monotonic() - start
                elapsed[build, count] += seconds
                print(number, build, seconds, line, sep=",", file=output)


def main():
    """Alternate build order by workload and session. Stop on any failed capture."""
    root = Path.cwd()
    if BUDGET != 18 or Path("overhead.csv").exists():
        raise ValueError("expected a clean run with an 18-second budget")
    try:
        for build in BUILDS:
            (root / build).mkdir()
            os.chdir(root / build)
            Path("native").symlink_to("../native-" + build)
            pilot(ARMS)
            for work in WORKLOADS:
                Path(work).mkdir()
                (Path(work) / "native").symlink_to("../native")
        for n in range(1, 7):
            if n > 1:
                time.sleep(20)
            for work in WORKLOADS if n % 2 else reversed(WORKLOADS):
                base_first = (work == "branch") == bool(n % 2)
                for build in BUILDS if base_first else reversed(BUILDS):
                    os.chdir(root / build / work)
                    session(work, n, methods_for(ARMS))
            os.chdir(root)
            overhead(n)
            print("Session", n, "complete", flush=True)
        for build in BUILDS:
            os.chdir(root / build)
            with Path("results.sha256").open("x") as manifest:
                for path in sorted(Path(".").glob("*/session-*.json*")):
                    with path.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    print(digest, path, sep="  ", file=manifest)
            Path("series.status").write_text("0\n")
    finally:
        os.chdir(root)


if __name__ == "__main__":
    main()
