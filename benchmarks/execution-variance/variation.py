"""Diagnostics only. Never used to accept, reject, weight or adjust a measurement."""

import numpy as np


# Report percentile diagnostics for cycles, instructions, CPI, branch misses and cache misses. Only
# cycles, instructions and CPI also get a median absolute log change over valid adjacent pairs.
# These diagnostics leave the votes unchanged.
def metrics(data, valid):
    # Only complete quartets of eligible groups and processes reach this function.
    observations = data[valid]
    cycles, instructions, branch, cache = observations.T
    if not np.all(instructions > 0):
        raise ValueError("CPI needs a positive instruction count")
    output = {"windows": len(cycles)}
    for label, values in [
        ("cycles", cycles),
        ("instructions", instructions),
        ("cpi", cycles / instructions),
        ("branch_misses", branch),
        ("cache_misses", cache),
    ]:
        low, middle, high = np.percentile(values, [10, 50, 90])
        for key, value in zip(("p10", "median", "p90"), (low, middle, high)):
            output[f"{label}_{key}"] = value
        output[f"{label}_span_pct"] = 100 * (high - low) / middle if middle else None
    output["instructions_min"] = instructions.min()
    output["instructions_max"] = instructions.max()
    output["instructions_at_median_pct"] = 100 * np.mean(
        instructions == output["instructions_median"]
    )
    pairs = valid[:, :, ::2] & valid[:, :, 1::2]
    first, second = data[:, :, ::2][pairs], data[:, :, 1::2][pairs]
    delta = np.log(second[:, 0] / first[:, 0])
    work = np.log(second[:, 1] / first[:, 1])
    for name, vector in (
        ("cycles", delta),
        ("instructions", work),
        ("cpi", delta - work),
    ):
        output[f"paired_{name}_pct"] = 100 * np.expm1(np.median(np.abs(vector)))
    return output
