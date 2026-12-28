"""Compare typical, untrimmed and slow-window costs on the same crossover captures."""

import json
from pathlib import Path

import numpy as np

from estimate import evaluate, mask, perturb
from experiment import FAMILY
from residency import CROSSOVER_ARMS, WORKLOADS
from residency_audit import PROFILE, SESSIONS, save, verified_conditions, verify_files
from walsh import critical_indices, interval, resolution

# Rank boundaries in fortieths, then the share of the original log vote.
# Multiply by the integer numerator first so exact half ranks stay exact.
# Frozen on two earlier A/A captures, independent of host and treatment.
BANDS = {"branch": (0, 14, 0.25), "memory": (3, 7, 0.6)}
CHANNELS = ("typical", "total", "slow")
PHASES = range(8)


def side_costs(cycles, selected, counts, work):
    """Return the fixed log band, all cycles and the upper eighth sum per process."""
    lower, upper, _ = BANDS[work]
    ordered = np.sort(np.where(selected, cycles, 0).reshape(len(counts), -1), axis=1)
    # Invalid slots sort before the positive counts. Index from the first valid slot.
    start = ordered.shape[1] - counts
    ranks = np.arange(ordered.shape[1]) - start[:, None]
    band = (ranks >= np.rint(counts[:, None] * lower / 40)) & (
        ranks < np.rint(counts[:, None] * upper / 40)
    )
    logs = np.log(ordered, where=band, out=np.zeros_like(ordered, dtype=float))
    slow = ranks >= (counts - (counts + 7) // 8)[:, None]
    return (
        logs.sum(axis=1) / band.sum(axis=1),
        ordered.sum(axis=1, dtype=float),
        np.sum(ordered, where=slow, axis=1, dtype=float),
    )


def scores(events, signs, votes, work):
    """Score every eligible process once per channel, with equal A and B coverage."""
    complete = mask(events)
    a = complete & (signs < 0)
    b = complete & (signs > 0)
    counts = a.sum(axis=(1, 2))
    if (
        not len(counts)
        or not counts.all()
        or not np.array_equal(counts, b.sum(axis=(1, 2)))
    ):
        raise ValueError("empty or unbalanced process")
    cycles = events[..., 0]
    left, total_a, slow_a = side_costs(cycles, a, counts, work)
    right, total_b, slow_b = side_costs(cycles, b, counts, work)
    weight = BANDS[work][2]
    blend = weight * np.log1p(np.asarray(votes) / 100) + (1 - weight) * (right - left)
    return dict(
        typical=100 * np.expm1(blend),
        total=100 * (total_b - total_a) / total_a,
        slow=100 * (slow_b - slow_a) / slow_a,
    )


def raw_costs(events, signs):
    """Retain all eligible cycles and the largest single window on each side."""
    valid = mask(events)
    cycles = events[..., 0]
    result = {}
    for name, side in (("a", -1), ("b", 1)):
        values = cycles[valid & (signs == side)]
        result[name + "_cycles"] = float(values.sum()) if values.size else None
        result[name + "_max"] = float(values.max()) if values.size else None
    return result


def centered(result):
    """An available A/A interval may touch zero at either endpoint."""
    low, high = result["low_pct"], result["high_pct"]
    return low is not None and high is not None and low <= 0 <= high


def signal(baseline, trial):
    """Label a diagnostic slowdown only if its matching A/A control passed."""
    low = trial["low_pct"]
    return (
        "DETECTED"
        if centered(baseline) and low is not None and low > 0
        else "INCONCLUSIVE"
    )


def uniform_replay(baseline, change_pct):
    """Test a signed uniform shift in percent against the unrounded A/A endpoints."""
    if not centered(baseline):
        return "INCONCLUSIVE"
    cutoff = -100 * change_pct / (100 + change_pct)
    if change_pct > 0 and baseline["low_pct"] > cutoff:
        return "DETECTED"
    if change_pct < 0 and baseline["high_pct"] < cutoff:
        return "DETECTED"
    return "INCONCLUSIVE"


def bounds(values, indices):
    """Return empty fields on insufficient evidence, including absolute log ties."""
    limits = interval(values, indices) if values is not None else None
    low, mid, high = limits if limits is not None else (None, None, None)
    return dict(
        low_pct=low,
        center_pct=mid,
        high_pct=high,
        width_pp=high - low if limits is not None else None,
    )


def phase_vote(events, signs, profile, phase):
    """Keep each process once, scoring only its groups at this offset modulo eight."""
    subset = np.zeros_like(events)
    subset[:, phase::8] = events[:, phase::8]
    # At most four of the 48 groups were lost, leaving at least two per offset.
    return evaluate(subset, signs, profile)


def condition(rows, record, work, indices, phase_indices):
    """Preserve the primary time and coverage gates for every interval and replay."""
    accepted = [r for r in rows if r[1] is not None]
    if not accepted:
        return {}, {}
    events = np.stack([r[2] for r in accepted])
    signs = np.stack([r[3] for r in accepted])
    raw = raw_costs(events, signs)
    if record["low_pct"] is None:
        return {}, raw
    votes = np.asarray([r[1] for r in accepted])
    original = scores(events, signs, votes, work)
    result = {key: bounds(values, indices) for key, values in original.items()}
    profile = PROFILE[work]
    for phase in PHASES:
        local = phase_vote(events, signs, profile, phase)
        result[phase] = bounds(local, phase_indices)
    if record["case"] == 10000:
        for pattern in (*PHASES, "tail"):
            changed = perturb(events, signs, pattern)
            moved = scores(changed, signs, evaluate(changed, signs, profile), work)
            for key, values in moved.items():
                result[key, pattern] = bounds(values, indices)
            if pattern != "tail":
                local = phase_vote(changed, signs, profile, pattern)
                result[pattern, pattern] = bounds(local, phase_indices)
    return result, raw


def session(root, work, n, indices, phase_indices):
    """Keep physical observations and simulations separate, including every offset."""
    trials = {}
    raw = []
    for method, case, rows, record, _ in verified_conditions(
        root, work, n, CROSSOVER_ARMS
    ):
        mode = method.removeprefix("positive_")
        label = "positive" if mode != method else ("aa" if case == 10000 else "extra")
        results, costs = condition(rows, record, work, indices, phase_indices)
        trials[mode, label] = results
        raw.append(
            dict(
                host=root.name,
                workload=work,
                session=n,
                mode=mode,
                condition=label,
                attempts=record["attempts"],
                pairs=record["pairs"],
                elapsed_s=record["elapsed_s"],
                **{
                    key: costs.get(key)
                    for key in ("a_cycles", "b_cycles", "a_max", "b_max")
                },
            )
        )
    rows = []
    empty = bounds(None, indices)
    for mode in CROSSOVER_ARMS:
        for key in (*CHANNELS, *PHASES):
            aa = trials[mode, "aa"].get(key, empty)
            base = aa["center_pct"]
            limit = resolution(aa["low_pct"], aa["high_pct"])
            cases = {
                label: trials[mode, label].get(key, empty)
                for label in ("aa", "extra", "positive")
            }
            patterns = (*PHASES, "tail") if key in CHANNELS else (key,)
            for pattern in patterns:
                cases[f"replay_{pattern}"] = trials[mode, "aa"].get(
                    (key, pattern), empty
                )
            for label, trial in cases.items():
                shifted = trial["center_pct"]
                replay = label.startswith("replay_")
                change = (
                    100 * (shifted - base) / (100 + base)
                    if replay and shifted is not None and base is not None
                    else None
                )
                rows.append(
                    dict(
                        host=root.name,
                        workload=work,
                        session=n,
                        mode=mode,
                        channel=key if key in CHANNELS else f"phase_{key}",
                        condition=label,
                        **trial,
                        status=("CENTERED" if centered(aa) else "INCONCLUSIVE")
                        if label == "aa"
                        else signal(aa, trial),
                        response_pct=change,
                        limit_pct=limit if label == "aa" else None,
                        plus=uniform_replay(aa, 0.01) if label == "aa" else None,
                        minus=uniform_replay(aa, -0.01) if label == "aa" else None,
                    )
                )
    return rows, raw


def main():
    """Run next to the verified captures and write separate diagnostic outputs."""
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
    phase_indices = critical_indices(counts, family=FAMILY * len(PHASES))
    detail, totals = [], []
    for root in roots:
        for work in WORKLOADS:
            for n in SESSIONS:
                rows, raw = session(root, work, n, indices, phase_indices)
                detail.extend(rows)
                totals.extend(raw)
            print(root, work, "checked", flush=True)
    save(Path("intermittent.csv"), detail)
    save(Path("cycles.csv"), totals)


if __name__ == "__main__":
    main()
