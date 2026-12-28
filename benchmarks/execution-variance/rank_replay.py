"""Offline sensitivity diagnostic for direct calls. This never changes live votes."""

from pathlib import Path

import numpy as np

from audit import read_session
from estimate import evaluate, mask, perturb
from reproduce import verdict
from residency import DIRECT_ARMS, WORKLOADS, methods_for
from residency_audit import PROFILE, SESSIONS, save, verify_files


def blend(events, signs, votes, work):
    """Combine the adjacent estimate and lower-rank log differences per process."""
    complete = mask(events)
    logs = np.log(np.maximum(1, events[..., 0]))
    ranks = np.arange(5, {"branch": 46, "memory": 21}[work])

    def level(label):
        """Average the selected percentiles for one side of each process."""
        side = np.where(complete & (signs == label), logs, np.nan)
        return np.nanpercentile(side, ranks, axis=(1, 2)).mean(axis=0)

    return 100 * np.expm1((np.log1p(votes / 100) + level(1) - level(-1)) / 2)


def replay(rows, case, work, stress):
    """Preserve elapsed time and rejected attempts when rescoring a condition."""
    complete = mask(np.stack([row[2] for row in rows]))
    eligible = (complete.sum(axis=2) >= 12).sum(axis=1) >= 44
    if not np.array_equal(eligible, [row[1] is not None for row in rows]):
        raise ValueError("vote and window eligibility disagree")
    valid = [row for row in rows if row[1] is not None]
    scored = []
    if valid:
        events = np.stack([r[2] for r in valid])
        signs = np.stack([r[3] for r in valid])
        votes = np.array([r[1] for r in valid])
        np.testing.assert_allclose(
            evaluate(events, signs, PROFILE[work]), votes, atol=1e-9, rtol=0
        )
        scored = blend(events, signs, votes, work)
        if case == 10000:
            for phase in (*range(8), "tail"):
                changed = perturb(events, signs, phase)
                shifted = evaluate(changed, signs, PROFILE[work])
                combined = blend(changed, signs, shifted, work)
                for label, before, after in (
                    ("direct", votes, shifted),
                    ("blend", scored, combined),
                ):
                    stress[f"{label}_{phase}_pct"] = float(
                        np.median(100 * (after - before) / (100 + before))
                    )
    results = iter(scored)
    return verdict(
        [(r[0], float(next(results)) if r[1] is not None else None) for r in rows], case
    )


def session(groups, work):
    """Require a centered baseline for every reported detection."""
    stress = {}
    aa = replay(groups["direct", 10000], 10000, work, stress)
    centered = aa.get("low_pct", 1) <= 0 <= aa.get("high_pct", -1)
    result = dict(
        aa_status="CENTERED" if centered else aa["status"],
        aa_width_pp=aa.get("width_pp"),
        plus="DETECTED" if aa["replay"] else "INCONCLUSIVE",
        minus="DETECTED" if aa["negative"] else "INCONCLUSIVE",
    )
    for key, arm in (("extra", "direct"), ("positive", "positive_direct")):
        trial = replay(groups[arm, 10001], 10001, work, stress)
        result[key] = trial["status"] if centered else "INCONCLUSIVE"
        result[key + "_median_pct"] = trial.get("median_pct")
        result[key + "_width_pp"] = trial.get("width_pp")
    for phase in (*range(8), "tail"):
        for label in ("direct", "blend"):
            key = f"{label}_{phase}_pct"
            result[key] = stress.get(key)
    return result


def main():
    """Run after residency_audit.py --direct, from the same capture directory."""
    if not __debug__:
        raise RuntimeError("audit requires assertions")
    records = []
    for host in ("amd", "intel"):
        root = Path(host)
        verify_files(root)
        for work in WORKLOADS:
            for n in SESSIONS:
                path = root / work / f"session-{n}.jsonl"
                groups = read_session(
                    path.read_bytes(), PROFILE[work], n, methods_for(DIRECT_ARMS)
                )
                records.append(
                    dict(host=host, workload=work, session=n, **session(groups, work))
                )
    save(Path("rank-replay.csv"), records)


if __name__ == "__main__":
    main()
