"""Conditional sign-flip diagnostic, never used in place of the primary interval."""

import math
from functools import lru_cache

from compare_reports import median_interval
from experiment import FAMILY


# Precomputes cumulative binomial coefficient sums for n so probability can count how many sign
# patterns place a given number of negatives at or below each threshold.
@lru_cache(None)
def cdf_counts(n):
    seq = [0]
    term = 1
    for i in range(n + 1):
        seq.append(seq[-1] + term)
        term = term * (n - i) // (i + 1)
    assert seq[-1] == 1 << n
    return seq


# Returns the one-based lower rank index of the family-adjusted median interval for n items, cached
# so probability can reuse it across calls.
@lru_cache(None)
def rank(n):
    return median_interval(list(range(n)), FAMILY)[0] + 1


@lru_cache(None)
def probability(n, small, zeros):
    """Probability of A/A covering zero AND shifted lower bound >0 at independent random signs."""
    k = rank(n)
    large = n - small - zeros
    sums = cdf_counts(small)
    hits = 0
    for j in range(min(k, large + 1)):
        # j negative large contrasts stay nonpositive after shifting.
        # A/A must contain at least k nonpositive and k nonnegative values.
        lo = max(0, k - zeros - j)
        hi = min(small, n - k - j)
        if lo <= hi:
            hits += math.comb(large, j) * (sums[hi + 1] - sums[lo])
    return hits / (1 << (small + large))


# Sorts absolute log shifts, reports the probability that small values could jointly satisfy the A/A
# and shift conditions, and binary-searches the largest magnitude still meeting the 0.9 threshold.
def analyze(values):
    logs = sorted(abs(math.log1p(x / 100)) for x in values)
    n = len(logs)
    zeros = logs.count(0.0)
    p = probability(n, sum(0 < x < math.log1p(0.0001) for x in logs), zeros)
    low, high = 0, n - zeros
    if probability(n, high, zeros) < 0.9:
        return p, None
    while low < high:
        mid = (low + high) // 2
        if probability(n, mid, zeros) >= 0.9:
            high = mid
        else:
            low = mid + 1
    return p, 100 * math.expm1(logs[zeros + low - 1]) if low else 0.0
