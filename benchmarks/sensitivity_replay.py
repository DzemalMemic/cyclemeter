#!/usr/bin/env python3
"""Apply an exact 0.01% B-cycle shift to six-tool A/A confidence intervals."""

import argparse
import csv
from collections import defaultdict
from decimal import Decimal
from pathlib import Path


# For an eligible A/A interval containing zero, test whether 1.0001 * low_pct + 0.01
# is strictly positive. Otherwise report INCONCLUSIVE. The six-tool data set uses
# six numbered sessions per host, method and workload, validated in main.
def replay(row):
    """A positive scale preserves the sign-test order statistics, including the lower endpoint."""
    if row["case"] != "aa":
        raise ValueError("replay requires an A/A control")
    pairs, attempted = int(row["pairs"]), int(row["attempted"])
    seconds = float(row["elapsed_s"])
    if not (24 <= pairs <= attempted and 10 * pairs >= 9 * attempted and 18 <= seconds < float("inf")):
        return "INCONCLUSIVE"
    if not row["low_pct"] or not row["high_pct"]:
        return "INCONCLUSIVE"
    low, high = Decimal(row["low_pct"]), Decimal(row["high_pct"])
    if not low.is_finite() or not high.is_finite() or not -100 < low <= 0 <= high:
        return "INCONCLUSIVE"
    shifted_low = low * Decimal("1.0001") + Decimal("0.01")
    return "DETECTED" if shifted_low > 0 else "INCONCLUSIVE"


# Loads an A/A sessions CSV, applies replay() to the six sessions of each (host, method, workload)
# group, and prints DETECTED and INCONCLUSIVE counts per group.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sessions", type=Path)
    args = parser.parse_args()
    controls = defaultdict(dict)
    with args.sessions.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["case"] != "aa":
                continue
            key = (row["host"], row["method"], row["workload"])
            session = int(row["session"])
            if session in controls[key]:
                raise ValueError(f"Duplicate control {key} session {session}")
            controls[key][session] = replay(row)
    if not controls or any(set(group) != set(range(1, 7)) for group in controls.values()):
        raise ValueError("Expected six A/A sessions per group")
    print("host,method,workload,replay_detected,replay_inconclusive")
    for key, group in sorted(controls.items()):
        detected = sum(status == "DETECTED" for status in group.values())
        print(*key, detected, len(group) - detected, sep=",")


if __name__ == "__main__":
    main()
