"""Verify placement captures and report all policies, including rejected controls."""

import argparse
import base64
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from audit import FORMAT
from calibrated import calibration
from experiment import FAMILY
from phase_audit import decisions, replay
from placement_study import order, physical_order, pinned_order
from residency import PLACEMENT_ARMS
from residency_audit import SESSIONS, save
from walsh import critical_indices


def verify(root, work, schedule=order):
    """Bind telemetry and measurements to all blocks in the planned order."""
    if (root / "series.status").read_text().strip() != "0":
        raise ValueError("unsuccessful service")
    finished = [
        line
        for line in (root / "series.log").read_text().splitlines()
        if line.startswith("Session ") and line.endswith(" finished")
    ]
    if finished != [
        f"Session {n} {policy} finished" for n in SESSIONS for policy in schedule(n)
    ]:
        raise ValueError("missing or reordered block")
    expected = {
        f"{policy}/{work}/{name}-{n}.{suffix}"
        for policy in schedule(1)
        for n in SESSIONS
        for name, suffix in (
            ("session", "json"),
            ("session", "jsonl"),
            ("telemetry", "jsonl"),
        )
    }
    for line in (root / "results.sha256").read_text().splitlines():
        digest, name = line.split()
        if (
            name not in expected
            or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest
        ):
            raise ValueError("unexpected or damaged capture")
        expected.remove(name)
    if expected:
        raise ValueError("incomplete capture")


def switch_rejected(masks):
    """A switch alone rules out the process if fewer than 44 groups retain three quartets."""
    return sum(int(mask).bit_count() > 1 for mask in masks) > 4


def telemetry(raw, samples, policy):
    """Include rejected attempts and weight CPU usage by observed ticks."""
    offline = policy == "offline_fixed"
    expected_shape = (2 if offline else 3, 2)
    grouped = {}
    for record, sample in zip(raw, samples, strict=True):
        mode, case, seed, _, vote, marker, encoded = json.loads(record)
        actual, arm, steps, trial, khz, before, after = json.loads(sample)
        if (actual, arm, steps, trial) != (policy, mode, case, seed):
            raise ValueError("telemetry does not match capture")
        label = (
            mode.partition("_")[0]
            if "_" in mode
            else ("aa" if case == 10000 else "extra")
        )
        if np.shape(before) != expected_shape or np.shape(after) != expected_shape:
            raise ValueError("unexpected CPU set")
        delta = np.asarray(after, dtype=np.int64) - np.asarray(before, dtype=np.int64)
        if khz <= 0 or (delta[:, 0] < 0).any():
            raise ValueError("invalid clock or CPU observation")
        masks = np.frombuffer(base64.b64decode(encoded, validate=True), dtype=FORMAT)[
            "rejected"
        ]
        rejected = switch_rejected(masks)
        if rejected and vote is not None:
            raise ValueError("vote contradicts switch mask")
        grouped.setdefault(label, []).append((khz, delta, rejected, marker[4]))
    result = {}
    for label, observations in grouped.items():
        freqs, deltas, rejected, switches = zip(*observations)
        p10, mid, p90 = np.percentile(freqs, [10, 50, 90]) / 1000
        busy, total = np.sum(deltas, axis=0).T
        if np.any(total <= 0) or np.any(busy > total):
            raise ValueError("invalid CPU tick totals")
        occupancy = 100 * busy / total
        result[label] = dict(
            ring_switches=sum(switches),
            processes_rejected_by_switch=sum(rejected),
            frequency_p10_mhz=p10,
            frequency_median_mhz=mid,
            frequency_p90_mhz=p90,
            frequency_spread_pct=100 * (p90 - p10) / mid,
            cpu_busy_pct=occupancy[0],
            sibling_busy_pct=None if offline else occupancy[1],
            other_busy_pct=occupancy[-1],
        )
    return result


def audit(root, schedule=order):
    misses = schedule is pinned_order
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    table = (
        Path(__file__).resolve().parents[2]
        / "docs/benchmarks/execution-variance/paired-reads/calibration.csv"
    )
    with table.open() as stream:
        training = list(csv.DictReader(stream))
    physical, intervals = [], []
    for host, work in (("amd", "memory"), ("intel", "branch")):
        folder = root / host
        verify(folder, work, schedule)
        counts = {
            r["pairs"]
            for policy in schedule(1)
            for n in SESSIONS
            for r in json.loads(
                (folder / policy / work / f"session-{n}.json").read_text()
            ).values()
        }
        indices = critical_indices(counts)
        phase_indices = critical_indices(counts, family=FAMILY * 8)
        weights = calibration(training, host, work)
        for n in SESSIONS:
            for index, policy in enumerate(schedule(n), 1):
                data = folder / policy
                with (
                    (data / work / f"session-{n}.jsonl").open() as raw,
                    (data / work / f"telemetry-{n}.jsonl").open() as samples,
                ):
                    stats = telemetry(raw, samples, policy)
                rows, results = replay(
                    data,
                    work,
                    n,
                    weights,
                    indices,
                    phase_indices,
                    lags=True,
                    arms=PLACEMENT_ARMS,
                    misses=misses,
                )
                header = dict(
                    host=host, workload=work, session=n, position=index, policy=policy
                )
                for row in rows:
                    physical.append(dict(**header, **row, **stats[row["condition"]]))
                for row in decisions(results["crossover"], lags=True, misses=misses):
                    intervals.append(dict(**header, **row))
            print(host, n, "verified", flush=True)
    save(root / "physical.csv", physical)
    save(root / "intervals.csv", intervals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--pinned", action="store_true", help="pinned miss contrast study"
    )
    modes.add_argument(
        "--physical", action="store_true", help="paired pinned and offline_fixed blocks"
    )
    args = parser.parse_args()
    schedule = physical_order if args.physical else order
    audit(args.root, pinned_order if args.pinned else schedule)
