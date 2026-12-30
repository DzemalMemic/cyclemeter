"""Run identical crossover schedules with and without a probe around the final 64 steps."""

import json
import os
from pathlib import Path
import statistics
import time

from experiment import SEED
from phase_study import checked
from run import session

STEP_SWEEP = (9999, 10002, 10004, 10008)
ALTERNATE_ARMS = ("alternate", "positive_alternate", "periodic_alternate")
ARMS = (
    "crossover",
    "stage",
    "positive_crossover",
    "positive_stage",
    "periodic_crossover",
    "periodic_stage",
    "reverse_stage",
)


def study(
    work,
    cpu,
    sibling,
    *,
    retry_switches=False,
    spares=(),
    direct=False,
    steady=False,
    alternate=False,
):
    # Only the capture host needs the Linux topology helper.
    from smt_study import check_cpus

    def observe(mode, workload, case, seed):
        return checked(
            mode,
            workload,
            case,
            seed,
            launcher=("./smt_exec", "launcher"),
            retry_switches=retry_switches,
        )

    if direct and not spares:
        raise ValueError("--direct requires --spare")
    if spares:
        from core_load import RoundPlacement, validate_pairs

        pairs = [(cpu, sibling), *spares]
        validate_pairs(pairs, os.sched_getaffinity(0))
    check_cpus(cpu, sibling, 0)
    arms = ARMS + ALTERNATE_ARMS if alternate else ARMS
    for arm in (
        ("crossover", "stage", "alternate") if alternate else ("crossover", "stage")
    ):
        pilot = [observe(arm, work, 11000, SEED + i)[0] for i in range(6)]
        votes = [x for x in pilot if x is not None]
        print("Preflight", arm, work, votes, flush=True)
        if len(votes) < 3 or not 3 < statistics.median(votes) < 35:
            raise RuntimeError("failed large-step control")
    for n in range(1, 7):
        if n > 1:
            time.sleep(20)
        print("Session", n, work, "started", flush=True)
        placement = RoundPlacement(pairs, direct=direct) if spares else None
        session(
            work,
            n,
            arms,
            observer=observe,
            before_round=placement,
            sweep=STEP_SWEEP if steady else (),
        )
        if placement is not None:
            record = dict(pairs=pairs, rounds=placement.history)
            if direct:
                record["direct"] = True
            with Path(f"placement-{n}.json").open("x") as stream:
                json.dump(record, stream, allow_nan=False)
        print("Session", n, work, "finished", flush=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", choices=("branch", "memory"))
    parser.add_argument("cpu", type=int)
    parser.add_argument("sibling", type=int)
    parser.add_argument("--retry-switches", action="store_true")
    parser.add_argument(
        "--spare",
        dest="spares",
        type=int,
        nargs=2,
        action="append",
        default=[],
        metavar=("CPU", "SIBLING"),
    )
    parser.add_argument(
        "--direct",
        action="store_true",
        help="check direct CPU contention before the first round and between rounds",
    )
    parser.add_argument(
        "--steady",
        action="store_true",
        help="include four intact-loop lengths around the one-step comparison",
    )
    parser.add_argument(
        "--alternate",
        action="store_true",
        help="compare strict alternation with the mirrored crossover",
    )
    study(**vars(parser.parse_args()))
