"""State matching, held-out A/A allocation and serial-dependence diagnostics."""

import math
import statistics

STRATEGIES = ("adjacent", "conditioned", "matched")
STATE_MODES = (*STRATEGIES, "allocated")
LAGS = (1, 2, 4, 8)


def match_group(order, counts, probes):
    """Match only complete quartets by pre-window reference cycles, keeping AB and BA separate."""
    if len(counts) != 16 or len(probes) != 16 or len(order) != 16:
        raise ValueError("expected 16 windows")
    if sorted(order[i : i + 4] for i in range(0, 16, 4)) != [
        "ABBA",
        "ABBA",
        "BAAB",
        "BAAB",
    ]:
        raise ValueError("invalid order")
    complete = [
        i
        for i in range(0, 16, 4)
        if all(
            math.isfinite(v[j]) and v[j] > 0
            for v in (counts, probes)
            for j in range(i, i + 4)
        )
    ]
    if len(complete) < 3:
        return []
    logs = []
    for first in "AB":
        pairs = [j for i in complete for j in (i, i + 2) if order[j] == first]
        a = sorted(
            (j if first == "A" else j + 1 for j in pairs), key=probes.__getitem__
        )
        b = sorted(
            (j if first == "B" else j + 1 for j in pairs), key=probes.__getitem__
        )
        logs.extend(math.log(counts[y] / counts[x]) for x, y in zip(a, b))
    return logs


def choose_strategy(trials):
    """Charge rejected attempts to each strategy, without looking at any A/B outcome."""
    best, selected = math.inf, "0"
    for mode in STRATEGIES:
        runs = trials[mode]
        if len(runs) != 10 or any(t <= 0 or not math.isfinite(t) for t, _ in runs):
            continue
        errors = sorted(
            abs(math.log1p(v / 100))
            for _, v in runs
            if v is not None and math.isfinite(v) and v > -100
        )
        if len(errors) < 9:
            continue
        seconds = sum(t for t, _ in runs)
        score = errors[math.ceil(0.75 * len(errors)) - 1] * math.sqrt(
            seconds / len(errors)
        )
        if score < best:
            best, selected = score, mode
    return selected


def lag_correlation(values, lag):
    """Pearson correlation at a chronological attempt lag, without closing rejected gaps."""
    if lag < 1:
        raise ValueError("expected a positive lag")
    pairs = [
        (a, b)
        for a, b in zip(values, values[lag:])
        if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
    ]
    if len(pairs) < 3:
        return None
    x, y = zip(*pairs)
    if min(x) == max(x) or min(y) == max(y):
        return None
    return statistics.correlation(x, y)
