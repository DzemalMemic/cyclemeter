"""Offline whole-loop diagnostics. Leave the original sign interval intact."""

import numpy as np

from estimate import mask
from intermittent import bounds, centered, side_costs
from lag_estimate import PROFILES, lag_residuals, lag_votes

# Minimize mean within-session variance on the earlier direct-placement A/A
# captures only. Columns are primary, lag-adjusted and fixed side band.
WEIGHTS = {"memory": (0.0, 0.7, 0.3), "branch": (0.7, 0.1, 0.2)}


# Both workloads independently selected this blend on the prior alternate A/A data.
ODD_WEIGHTS = (0.0, 0.7, 0.3)


def log_components(events, signs, votes, work, *, odd=False):
    """Compute all three log contrasts on the same accepted processes."""
    if (
        events.shape != (len(votes), 48, 16, 4)
        or signs.shape != events.shape[:-1]
        or np.shape(votes) != (len(votes),)
        or not len(votes)
    ):
        raise ValueError("expected one vote per process and 48 groups of 16 windows")
    valid = mask(events)
    a = valid & (signs == -1)
    b = valid & (signs == 1)
    counts = a.sum(axis=(1, 2))
    if (
        (valid.any(axis=2).sum(axis=1) < 44).any()
        or not np.array_equal(a | b, valid)
        or not np.array_equal(counts, b.sum(axis=(1, 2)))
    ):
        raise ValueError("ineligible or unbalanced process")
    center = np.log1p(np.asarray(votes) / 100)
    if odd:
        if np.any(signs[:, :, 1:] != -signs[:, :, :-1]):
            raise ValueError("odd lag profile requires strict alternation")
        residuals = lag_residuals(
            events, signs, center, PROFILES[work][0], lags=(3, 5, 7)
        )
        if residuals is None:
            return None
        lag_log = center + residuals.mean(axis=1)
    else:
        lag = lag_votes(events, signs, votes, work)
        if lag is None:
            return None
        lag_log = np.log1p(lag / 100)
    left = side_costs(events[..., 0], a, counts, work)[0]
    right = side_costs(events[..., 0], b, counts, work)[0]
    return np.column_stack((center, lag_log, right - left))


def odd_votes(events, signs, votes, work):
    """Use the frozen alternate A/A weights with one vote per accepted process."""
    components = log_components(events, signs, votes, work, odd=True)
    if components is None:
        return None
    return 100 * np.expm1(components @ ODD_WEIGHTS)


def steady_votes(events, signs, votes, work):
    """Return one percent change per process, withholding unsupported contrasts."""
    components = log_components(events, signs, votes, work)
    if components is None:
        return None
    return 100 * np.expm1(components @ WEIGHTS[work])


def signed_summary(online, values, indices, case):
    """Only add signed-rank bounds when the primary time and coverage gates passed."""
    result = {key: online[key] for key in ("attempts", "pairs", "elapsed_s")}
    if values is not None and len(values) != online["pairs"]:
        raise ValueError("expected every accepted process")
    limits = bounds(values if "low_pct" in online else None, indices)
    limits["median_pct"] = limits.pop("center_pct")
    result.update(limits, status="INCONCLUSIVE")
    if case == 10000 and result["low_pct"] is not None and not centered(result):
        result["status"] = "A/A OUTSIDE ZERO"
    return result
