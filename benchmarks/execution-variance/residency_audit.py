"""Replay each 18-second condition and export paired results and miss diagnostics."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

import numpy as np

from audit import inspect, read_session
from estimate import mask, evaluate, perturb
from residency import (
    ARMS,
    CROSSOVER_ARMS,
    DIRECT_ARMS,
    PAIRED_ARMS,
    WORKLOADS,
    methods_for,
    study_arms,
)

# The earlier audit calls its fixed scoring profiles by the original study host.
# native.cpp selects scale and switch span by workload, even on the other CPU.
PROFILE = {"branch": "intel", "memory": "amd"}
SESSIONS = range(1, 7)


def save(path, rows):
    """Write a stable column order from the first complete result."""
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify_files(root, *, workloads=WORKLOADS):
    """Require a successful service and exactly one verified file per session and format."""
    if (root / "series.status").read_text().strip() != "0":
        raise ValueError("unsuccessful service")
    expected = {
        f"{work}/session-{n}.{suffix}"
        for n in SESSIONS
        for work in workloads
        for suffix in ("json", "jsonl")
    }
    for line in (root / "results.sha256").read_text().splitlines():
        digest, name = line.split()
        if (
            name not in expected
            or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest
        ):
            raise ValueError("unexpected or damaged session")
        expected.remove(name)
    if expected:
        raise ValueError("incomplete collection")


def branch_diagnostics(rows, profile, stress):
    """Measure paired A/A noise and check the response to intermittent miss-related costs."""
    accepted = [r for r in rows if r[1] is not None]
    if not accepted:
        return {"aa_miss_r": None, "aa_abs_miss_delta": None}
    events = np.stack([r[2] for r in accepted])
    signs = np.stack([r[3] for r in accepted])
    votes = np.array([r[1] for r in accepted])
    # The mask rejects a whole quartet when even one window is missing.
    complete = mask(events)
    valid = complete[:, :, ::2]
    # Each nonoverlapping pair contains one A and one B. Sign both differences as B minus A.
    diff = (events[:, :, 1::2] - events[:, :, ::2]) * signs[:, :, 1::2, None]
    cycles, _, misses, _ = diff[valid].T
    correlation = None
    if np.ptp(cycles) and np.ptp(misses):
        correlation = float(np.corrcoef(cycles, misses)[0, 1])
    result = dict(
        aa_miss_r=correlation, aa_abs_miss_delta=float(np.median(abs(misses)))
    )
    # This post-hoc split describes dispersion only. Never select votes or fit weights with it.
    close = abs(misses) <= 5
    result["aa_pair_count"] = len(cycles)
    result["aa_close_pair_count"] = int(close.sum())
    result["aa_abs_cycle_delta"] = float(np.median(abs(cycles)))
    result["aa_close_abs_cycle_delta"] = (
        float(np.median(abs(cycles[close]))) if close.any() else None
    )
    # Match the existing cycles-only replay at each phase. A real cost accompanied
    # by misses must retain its full cycles-only response, including its sign.
    for check in stress:
        phase = check["phase"]
        if phase == "uniform":
            continue
        changed = events.copy()
        selected = (signs > 0) & (np.arange(48)[None, :, None] % 8 == phase) & complete
        changed[:, :, :, 0][selected] *= 1.0008
        changed[:, :, :, 2][selected] += 100
        shifted = evaluate(changed, signs, profile)
        response = float(np.median(100 * (shifted - votes) / (100 + votes)))
        np.testing.assert_allclose(response, check["response_pct"], atol=1e-9, rtol=0)
        result[f"phase_{phase}_pct"] = response
    return result


def cycle_diagnostics(rows, profile, stress_tail=False):
    """Compare untrimmed cycle totals with the existing vote without changing it."""
    accepted = [r for r in rows if r[1] is not None]
    if not accepted:
        return {}
    events = np.stack([r[2] for r in accepted])
    signs = np.stack([r[3] for r in accepted])
    complete = mask(events)
    a = complete & (signs < 0)
    b = complete & (signs > 0)
    if not np.array_equal(a.sum(axis=(1, 2)), b.sum(axis=(1, 2))):
        raise ValueError("unequal A/B coverage")
    cycles = events[..., 0]
    total_a = np.sum(cycles, where=a, axis=(1, 2))
    total_b = np.sum(cycles, where=b, axis=(1, 2))
    result = {"total_change_pct": float(np.median(100 * (total_b - total_a) / total_a))}
    if stress_tail:
        # Apply identical costs to the same eligible B windows for both estimates.
        changed = perturb(events, signs, "tail")
        added = np.sum(changed[..., 0] - cycles, where=b, axis=(1, 2))
        result["tail_total_pct"] = float(np.median(100 * added / total_b))
        votes = np.array([r[1] for r in accepted])
        shifted = evaluate(changed, signs, profile)
        result["tail_vote_pct"] = float(
            np.median(100 * (shifted - votes) / (100 + votes))
        )
    return result


def verified_conditions(root, work, n, arms):
    """Yield each condition after checking the recorded votes and decisions."""
    path = root / work / f"session-{n}.jsonl"
    profile = PROFILE[work]
    groups = read_session(path.read_bytes(), profile, n, methods_for(arms))
    recorded = json.loads(path.with_suffix(".json").read_text())
    if set(recorded) != {f"{method}/{case}" for method, case in groups}:
        raise ValueError("missing or unexpected condition")
    for (method, case), rows in groups.items():
        record, stress, _ = inspect(
            profile, n, method, case, rows, recorded[f"{method}/{case}"]
        )
        yield method, case, rows, record, stress


def check_session(root, work, n, arms=ARMS):
    """Replay each attempt, compare stored verdicts and gate each variant on its own A/A."""
    profile = PROFILE[work]
    results = {}
    for method, case, rows, record, stress in verified_conditions(root, work, n, arms):
        if arms in (PAIRED_ARMS, DIRECT_ARMS, CROSSOVER_ARMS) and case == 10000:
            record.update(branch_diagnostics(rows, profile, stress))
        if arms == CROSSOVER_ARMS:
            record.update(cycle_diagnostics(rows, profile, stress_tail=case == 10000))
        results[method, case] = record
    for mode in arms:
        aa = results[mode, 10000]
        ab = results[mode, 10001]
        positive = results["positive_" + mode, 10001]
        centered = aa["low_pct"] is not None and aa["low_pct"] <= 0 <= aa["high_pct"]
        row = dict(
            host=root.name,
            workload=work,
            session=n,
            mode=mode,
            aa_status="CENTERED"
            if centered
            else ("OUTSIDE ZERO" if aa["low_pct"] is not None else "INCONCLUSIVE"),
            plus="DETECTED" if aa["replay"] else "INCONCLUSIVE",
            minus="DETECTED" if aa["negative"] else "INCONCLUSIVE",
            extra=ab["status"] if centered else "INCONCLUSIVE",
            positive=positive["status"] if centered else "INCONCLUSIVE",
        )
        for label, record in (("aa", aa), ("ab", ab), ("positive", positive)):
            for field in (
                "elapsed_s",
                "attempts",
                "pairs",
                "discarded_by_switch",
                "low_pct",
                "median_pct",
                "high_pct",
                "width_pp",
                "max_error",
            ):
                row[label + "_" + field] = record.get(field)
        for field in (
            "cycles_median",
            "cycles_span_pct",
            "instructions_median",
            "branch_misses_median",
            "cache_misses_median",
            "paired_cycles_pct",
            "cpi_span_pct",
        ):
            row["aa_" + field] = aa.get(field)
        for field in ("instructions", "branch_misses", "cache_misses"):
            row["extra_delta_" + field] = ab.get("delta_" + field)
            row["positive_delta_" + field] = positive.get("delta_" + field)
        if arms in (PAIRED_ARMS, DIRECT_ARMS, CROSSOVER_ARMS):
            for key in (
                "aa_miss_r",
                "aa_abs_miss_delta",
                "aa_pair_count",
                "aa_close_pair_count",
                "aa_abs_cycle_delta",
                "aa_close_abs_cycle_delta",
                *(f"phase_{i}_pct" for i in range(8)),
            ):
                row[key] = aa.get(key)
        if arms == CROSSOVER_ARMS:
            for label, record in (("aa", aa), ("ab", ab), ("positive", positive)):
                row[label + "_total_change_pct"] = record.get("total_change_pct")
            for field in ("tail_vote_pct", "tail_total_pct"):
                row[field] = aa.get(field)
        yield row


def summary(rows, arms=ARMS):
    """Report all six verdicts per variant and suppress incomplete width summaries."""
    for host in ("amd", "intel"):
        for work in WORKLOADS:
            for mode in arms:
                group = [
                    r
                    for r in rows
                    if (r["host"], r["workload"], r["mode"]) == (host, work, mode)
                ]
                if sorted(r["session"] for r in group) != list(SESSIONS):
                    raise ValueError("incomplete arm")
                result = dict(
                    host=host,
                    workload=work,
                    mode=mode,
                    centered=sum(r["aa_status"] == "CENTERED" for r in group),
                )
                for key in ("plus", "minus", "extra", "positive"):
                    result[key] = sum(r[key] == "DETECTED" for r in group)
                for key in (
                    "aa_width_pp",
                    "ab_width_pp",
                    "aa_paired_cycles_pct",
                    "aa_cycles_span_pct",
                    "aa_branch_misses_median",
                    "aa_cache_misses_median",
                    "aa_instructions_median",
                    "ab_pairs",
                ):
                    values = [r[key] for r in group]
                    result[key] = median(values) if None not in values else None
                yield result


def main():
    """Recompute both machines using the same experiment selection as the driver."""
    parser = argparse.ArgumentParser(description=__doc__)
    study_arms(parser)
    args = parser.parse_args()
    arms = args.arms
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    rows = []
    for host in ("amd", "intel"):
        root = Path(host)
        verify_files(root)
        for work in WORKLOADS:
            for n in SESSIONS:
                rows.extend(check_session(root, work, n, arms))
            print(host, work, "verified", flush=True)
    save(Path("sessions.csv"), rows)
    save(Path("summary.csv"), list(summary(rows, arms)))


if __name__ == "__main__":
    main()
