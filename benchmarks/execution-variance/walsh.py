"""Offline signed-rank diagnostic for crossover captures. Never changes a primary verdict."""

import json
from pathlib import Path

import numpy as np

from audit import lag_one
from estimate import evaluate, perturb
from experiment import FAMILY, summarize
from residency import CROSSOVER_ARMS, WORKLOADS
from residency_audit import PROFILE, SESSIONS, save, verified_conditions, verify_files


def critical_indices(counts, *, family=FAMILY):
    """Invert the two-sided signed-rank test for the process counts in one capture."""
    wanted = {n for n in counts if 24 <= n <= 2048}
    indices = {}
    # CDF of independent fair subset sums of ranks 1..n. Above the maximum
    # sum the CDF is one. Integer scaling bounds every rounding error.
    unit = 1 << 60
    largest = max(wanted, default=0)
    cdf = np.full(largest * (largest + 1) // 2 + 1, unit, dtype=np.int64)
    divisor = 40 * family
    for n in range(1, largest + 1):
        stop = n * (n + 1) // 2 + 1
        cdf[n:stop] = (cdf[n:stop] + cdf[: stop - n]) >> 1
        cdf[:n] >>= 1
        if n in wanted:
            k = int(np.searchsorted(cdf[:stop], unit // divisor, side="right")) - 1
            # Rounding is downward by at most one unit per step. If the
            # upper bound crosses the tail budget, withhold this interval.
            if k >= 0 and (int(cdf[k]) + n) * divisor <= unit:
                indices[n] = k
    return indices


def walsh_means(logs):
    """Average each unordered pair of log ratios once, including the diagonal."""
    i, j = np.triu_indices(len(logs))
    return (logs[i] + logs[j]) / 2


def interval(votes, indices):
    """Return signed-rank endpoints and the pseudomedian in percent when untied."""
    index = indices.get(len(votes))
    changes = np.asarray(votes, dtype=float)
    if index is None or not np.isfinite(changes).all() or np.any(changes <= -100):
        return None
    logs = np.log1p(changes / 100)
    if np.any(logs == 0) or np.unique(abs(logs)).size != len(logs):
        return None
    means = walsh_means(logs)
    means.partition((index, len(means) - 1 - index))
    return tuple(100 * np.expm1([means[index], np.median(means), means[-1 - index]]))


def diagnose(records, case, indices):
    """Apply the original time and coverage gates before estimating a second interval."""
    result = dict(low_pct=None, median_pct=None, high_pct=None, width_pp=None)
    if "low_pct" in summarize(records, case):
        bounds = interval([v for _, v in records if v is not None], indices)
        if bounds is not None:
            low, center, high = bounds
            result.update(
                low_pct=low, median_pct=center, high_pct=high, width_pp=high - low
            )
    return result


def resolution(low, high):
    """A uniform shift must strictly exceed this percentage to resolve both directions."""
    if low is None or high is None or not low <= 0 <= high:
        return None
    return max(-100 * low / (100 + low), 100 * high / (100 + high))


def process_shape(rows):
    """Describe dependence and asymmetry without selecting or reweighting votes."""
    votes = [r[1] for r in rows if r[1] is not None]
    if len(votes) < 3:
        return dict(aa_log_lag_one=None, aa_log_asymmetry=None)
    logs = np.log1p(np.asarray(votes) / 100)
    low, center, high = np.quantile(logs, [0.1, 0.5, 0.9])
    return dict(
        aa_log_lag_one=lag_one(logs),
        aa_log_asymmetry=(high + low - 2 * center) / (high - low)
        if high > low
        else None,
    )


def stress_centers(rows, profile, baseline):
    """Replay intermittent costs and report changes in both session centers."""
    result = {}
    for phase in (*range(8), "tail"):
        for label in ("sign", "walsh"):
            result[f"{label}_{phase}_pct"] = None
    if baseline["median_pct"] is None:
        return result
    accepted = [row for row in rows if row[1] is not None]
    events = np.stack([r[2] for r in accepted])
    signs = np.stack([r[3] for r in accepted])
    original = np.median([r[1] for r in accepted])
    center = baseline["median_pct"]
    for phase in (*range(8), "tail"):
        shifted = evaluate(perturb(events, signs, phase), signs, profile)
        logs = np.log1p(shifted / 100)
        changed = 100 * np.expm1(np.median(walsh_means(logs)))
        result[f"sign_{phase}_pct"] = (
            100 * (np.median(shifted) - original) / (100 + original)
        )
        result[f"walsh_{phase}_pct"] = 100 * (changed - center) / (100 + center)
    return result


def session(root, work, n, indices):
    """Pair the two estimates on each audited process stream from a single session."""
    cases = {}
    for method, case, rows, record, _ in verified_conditions(
        root, work, n, CROSSOVER_ARMS
    ):
        estimates = diagnose([(r[0], r[1]) for r in rows], case, indices)
        cases[method, case] = record, estimates
        if case == 10000:
            estimates.update(process_shape(rows))
            estimates.update(stress_centers(rows, PROFILE[work], estimates))
    for mode in CROSSOVER_ARMS:
        primary, aa = cases[mode, 10000]
        _, extra = cases[mode, 10001]
        _, positive = cases["positive_" + mode, 10001]
        limit = resolution(aa["low_pct"], aa["high_pct"])
        centered = limit is not None
        row = dict(
            host=root.name,
            workload=work,
            session=n,
            mode=mode,
            sign_limit_pct=resolution(primary["low_pct"], primary["high_pct"]),
            walsh_limit_pct=limit,
            aa_log_lag_one=aa["aa_log_lag_one"],
            aa_log_asymmetry=aa["aa_log_asymmetry"],
            walsh_centered=centered,
            walsh_plus=centered and aa["low_pct"] > -100 * 0.01 / (100 + 0.01),
            walsh_minus=centered and aa["high_pct"] < 100 * 0.01 / (100 - 0.01),
        )
        for name, trial in (("extra", extra), ("positive", positive)):
            row["walsh_" + name] = (
                centered and trial["low_pct"] is not None and trial["low_pct"] > 0
            )
        for name, trial in (("aa", aa), ("ab", extra), ("positive", positive)):
            for key in ("low_pct", "median_pct", "high_pct", "width_pp"):
                row[name + "_" + key] = trial[key]
        for phase in (*range(8), "tail"):
            for label in ("sign", "walsh"):
                key = f"{label}_{phase}_pct"
                row[key] = aa[key]
        yield row


def main():
    """Write a separate diagnostic CSV alongside the primary crossover audit."""
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    roots = [Path("amd"), Path("intel")]
    for root in roots:
        verify_files(root)
    counts = {
        record["pairs"]
        for root in roots
        for work in WORKLOADS
        for n in SESSIONS
        for record in json.loads(
            (root / work / f"session-{n}.json").read_text()
        ).values()
    }
    indices = critical_indices(counts)
    rows = []
    for root in roots:
        for work in WORKLOADS:
            for n in SESSIONS:
                rows.extend(session(root, work, n, indices))
            print(root, work, "diagnostics complete", flush=True)
    save(Path("walsh.csv"), rows)


if __name__ == "__main__":
    main()
