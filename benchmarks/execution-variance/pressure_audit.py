"""Replay controlled A/A captures and compare placement under the same load."""

import argparse
import base64
import json
import math
from pathlib import Path

from audit import FORMAT, unpack
from experiment import BUDGET, SEED
from intermittent import centered
from residency_audit import PROFILE, save
from pressure_study import policy_order
from run import retry_count
from stage_audit import placement_summary, replay


def decode_attempt(work, seed, record, sample):
    seconds, vote = record
    raw, marker = sample
    memory = work == "memory"
    counters, signs, assignment, lost = unpack(raw, "crossover", seed, PROFILE[work])
    assert 0 < seconds < 10 and len(marker) == 5 + memory
    assert (
        marker[2:4] == ["ring", 0] and lost // (4 if memory else 16) <= marker[4] < 4096
    )
    attempt = (seconds, vote, counters, signs, assignment, lost, marker[4])
    if memory:
        masks = base64.b64decode(raw)[3 :: FORMAT.itemsize]
        assert marker[0] == "AnonHugePages 2048"
        assert marker[1] == 384 + 8 * retry_count(marker[5], masks, marker[4])
        return (*attempt, marker[5])
    assert not marker[0] and marker[1] == 96
    return attempt


def analyze(capture):
    work = capture["work"]
    # The original single-session pilot used a fixed 2 ms duty interval.
    session = capture.get("session", 1)
    busy_us = capture.get("busy_us", 2000)
    seed = SEED + 10000 * (session - 1)
    records = [
        decode_attempt(work, seed + i, record, sample)
        for i, (record, sample) in enumerate(
            zip(capture["records"], capture["samples"], strict=True)
        )
    ]
    elapsed = sum(r[0] for r in records)
    assert sum(r[0] for r in records[:-1]) < BUDGET <= elapsed
    assert sum(r[6] for r in records) == capture["switches"]
    if capture["adaptive"]:
        placement = placement_summary(capture, math.ceil(len(records) / 9))
    else:
        assert not capture["rounds"]
        placement = dict(rounds=0, core_moves=0, spare_rounds=0)
    metrics, channels = replay(
        work,
        "crossover",
        10000,
        records,
        capture["summary"],
        retry_switches=work == "memory",
    )
    if "policy" in capture:
        first_pair = int(capture["policy"] == "destination")
        if capture["rounds"]:
            first_pair = capture["rounds"][2 if capture["direct"] else 0][0]
        placement["first_cpu"] = capture["pairs"][first_pair][0]
    row = dict(
        work=work,
        session=session,
        busy_us=busy_us,
        competitor="sibling" if capture["target"] else "same_cpu",
        policy=capture.get("policy", "adaptive" if capture["adaptive"] else "fixed"),
        ring_switches=capture["switches"],
        **placement,
        full_a_cycles=metrics["full_a_cycles"],
        low_pct=None,
        median_pct=None,
        high_pct=None,
        width_pp=None,
    )
    row.update(channels["whole"])
    if centered(row):
        row["status"] = "CENTERED"
    return row


def read_comparison(path):
    captures = [json.loads(line) for line in path.read_text().splitlines()]
    extended = bool(captures and "policy" in captures[0])
    if len(captures) != (8 if extended else 4):
        raise ValueError("incomplete placement comparison")
    first = captures[0]
    if extended and len(first["pairs"]) != 2:
        raise ValueError("expected one spare")
    session = first.get("session", 1)
    assert session in range(1, 7) and first.get("busy_us", 2000) in (1400, 2000)
    order = [(t, p) for t in (0, 1) for p in policy_order(session, t, extended)]
    for capture, (target, policy) in zip(captures, order, strict=True):
        assert all(
            capture.get(k) == first.get(k)
            for k in ("work", "session", "busy_us", "pairs")
        )
        assert capture["target"] == target
        assert capture["adaptive"] is (policy in ("adaptive", "direct"))
        assert capture.get("direct", False) is (policy == "direct")
        assert capture.get("policy") == (policy if extended else None)
    return [analyze(capture) for capture in captures]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("captures", nargs="+", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("enable assertions for the pressure audit")
    save(args.output, [row for path in args.captures for row in read_comparison(path)])
