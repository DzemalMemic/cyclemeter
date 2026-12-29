"""Offline uniform-shift diagnostic. Train once on earlier A/A sessions only."""

import csv
import json
from pathlib import Path

import numpy as np

from estimate import evaluate, mask, perturb
from intermittent import bounds, centered, raw_costs, scores, signal, uniform_replay
from residency import WORKLOADS
from residency_audit import PROFILE, SESSIONS, save, verified_conditions, verify_files
from walsh import critical_indices


def features(events, signs, votes, work, *, typical=None):
    """Return one row of original, Typical and power-mean log ratios per process."""
    exponent = {"branch": -100, "memory": -1000}[work]
    valid = mask(events)
    cycles = np.asarray(events[..., 0], dtype=float)
    if typical is None:
        typical = scores(events, signs, votes, work)["typical"]

    def log_mean(side):
        """Anchor the negative powers at the minimum to avoid overflow or an all-zero sum."""
        selected = valid & (signs == side)
        minimum = np.min(cycles, where=selected, initial=np.inf, axis=(1, 2))
        ratio = np.divide(
            cycles,
            minimum[:, None, None],
            where=selected,
            out=np.ones_like(cycles, dtype=float),
        )
        mean = np.mean(ratio**exponent, where=selected, axis=(1, 2))
        return np.log(minimum) + np.log(mean) / exponent

    return np.column_stack(
        (
            np.log1p(np.asarray(votes) / 100),
            np.log1p(typical / 100),
            log_mean(1) - log_mean(-1),
        )
    )


def fit(covariances):
    """Minimize mean within-session log variance over convex weights in tenths."""
    matrices = np.asarray(covariances, dtype=float)
    if (
        matrices.ndim != 3
        or matrices.shape[1:] != (3, 3)
        or not len(matrices)
        or not np.isfinite(matrices).all()
    ):
        raise ValueError("expected finite 3 by 3 session covariances")
    covariance = matrices.mean(axis=0)
    candidates = (
        np.array([i, j, 10 - i - j]) / 10 for i in range(11) for j in range(11 - i)
    )
    return min(candidates, key=lambda weights: weights @ covariance @ weights)


def calibration(rows, host, work):
    """Require one matrix per historical session. Never fit on the capture under test."""
    matrices = {}
    for row in rows:
        if (row["host"], row["workload"]) != (host, work):
            continue
        key = (row["study"], int(row["session"]))
        if key in matrices:
            raise ValueError("duplicate calibration session")
        matrices[key] = [[float(row[f"cov{i}{j}"]) for j in range(3)] for i in range(3)]
    if set(matrices) != {
        (study, n) for study in ("intermittent", "spacing") for n in SESSIONS
    }:
        raise ValueError("incomplete calibration")
    return fit(list(matrices.values()))


def channels(events, signs, votes, work, weights):
    """Evaluate all diagnostics together, preserving the total and upper-eighth checks."""
    result = scores(events, signs, votes, work)
    result["calibrated"] = 100 * np.expm1(
        features(events, signs, votes, work, typical=result["typical"]) @ weights
    )
    return result


def spread(events):
    """Separate scatter within processes from scatter across their A/A medians."""
    cycles = np.where(mask(events), events[..., 0], np.nan).reshape(len(events), -1)
    centers = np.nanmedian(cycles, axis=1)
    deviations = np.nanmedian(abs(cycles - centers[:, None]), axis=1)
    center = np.median(centers)
    return dict(
        median_cycles=center,
        within_mad_pct=np.median(100 * deviations / centers),
        between_mad_pct=100 * np.median(abs(centers - center)) / center,
    )


def session(root, work, n, indices, weights):
    """Audit one crossover session. Keep the sign test and each diagnostic separate."""
    estimates = {}
    physical = []
    for method, case, rows, record, _ in verified_conditions(
        root, work, n, ("crossover",)
    ):
        label = (
            "aa"
            if case == 10000
            else ("positive" if method.startswith("positive_") else "extra")
        )
        values = [row for row in rows if row[1] is not None]
        info = {
            field: record.get(field)
            for field in (
                "attempts",
                "pairs",
                "elapsed_s",
                "discarded_by_switch",
                "max_error",
                "delta_cycles",
                "delta_instructions",
                "delta_branch_misses",
                "delta_cache_misses",
                "lag_1",
            )
        }
        info.update(
            dict.fromkeys(
                (
                    "a_cycles",
                    "b_cycles",
                    "a_max",
                    "b_max",
                    "median_cycles",
                    "within_mad_pct",
                    "between_mad_pct",
                )
            )
        )
        physical.append(dict(condition=label, **info))
        if not values:
            continue
        votes, events, signs = (np.stack([row[i] for row in values]) for i in (1, 2, 3))
        physical[-1].update(raw_costs(events, signs))
        if label == "aa":
            physical[-1].update(spread(events))
        if record["low_pct"] is None:
            continue
        estimates[label] = {"sign": (votes, record)}
        for name, changes in channels(events, signs, votes, work, weights).items():
            estimates[label][name] = (changes, bounds(changes, indices))
        if label == "aa":
            changed = perturb(events, signs, "tail")
            moved = evaluate(changed, signs, PROFILE[work])
            estimates["tail"] = {
                name: (changes, bounds(changes, indices))
                for name, changes in channels(
                    changed, signs, moved, work, weights
                ).items()
            }

    missing = (None, bounds(None, indices))
    aa = estimates.get("aa", {})
    primary = centered(aa.get("sign", missing)[1])
    diagnostics = []
    for name in ("sign", "typical", "calibrated", "total", "slow"):
        _, baseline = aa.get(name, missing)
        ok = primary and centered(baseline)
        for label in ("aa", "extra", "positive", "tail"):
            if name == "sign" and label == "tail":
                continue
            changes, trial = estimates.get(label, {}).get(name, missing)
            status = "INCONCLUSIVE"
            if ok:
                status = "CENTERED" if label == "aa" else signal(baseline, trial)
            item = dict(
                channel=name,
                condition=label,
                low_pct=trial["low_pct"],
                center_pct=trial.get("median_pct", trial.get("center_pct")),
                high_pct=trial["high_pct"],
                width_pp=trial["width_pp"],
                status=status,
                mad_pp=None,
                plus=None,
                minus=None,
            )
            if changes is not None:
                item["mad_pp"] = np.median(abs(changes - np.median(changes)))
            if label == "aa":
                for key, shift in (("plus", 0.01), ("minus", -0.01)):
                    item[key] = (
                        uniform_replay(baseline, shift) if ok else "INCONCLUSIVE"
                    )
            diagnostics.append(item)
    return physical, diagnostics


def main():
    """Replay both builds on one host next to its checked raw sessions and calibration table."""
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    host = Path.cwd().name
    if host not in ("amd", "intel"):
        raise ValueError("run in amd or intel")
    with Path("calibration.csv").open() as file:
        training = list(csv.DictReader(file))
    builds = [Path("base"), Path("candidate")]
    for root in builds:
        verify_files(root)
    counts = {
        r["pairs"]
        for root in builds
        for work in WORKLOADS
        for n in SESSIONS
        for r in json.loads((root / work / f"session-{n}.json").read_text()).values()
    }
    indices = critical_indices(counts)
    observations, intervals = [], []
    for root in builds:
        for work in WORKLOADS:
            weights = calibration(training, host, work)
            for n in SESSIONS:
                header = dict(host=host, build=root.name, workload=work, session=n)
                physical, diagnostics = session(root, work, n, indices, weights)
                observations.extend({**header, **row} for row in physical)
                intervals.extend({**header, **row} for row in diagnostics)
            print(host, root, work, "checked", flush=True)
    save(Path("physical.csv"), observations)
    save(Path("intervals.csv"), intervals)


if __name__ == "__main__":
    main()
