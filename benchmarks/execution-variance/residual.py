"""Study existing counter windows without extra reference passes."""

import math
import statistics


# Returns log ratios between adjacent windows that cross an A-to-B or B-to-A boundary within
# completed quartets, signed so a B-high ratio stays positive.
def contrasts(order, counts):
    complete = [min(counts[i : i + 4]) > 0 for i in range(0, 16, 4)]
    if sum(complete) < 3:
        return []
    logs = []
    for i in range(1, 16):
        if order[i - 1] == order[i] or not (
            complete[(i - 1) // 4] and complete[i // 4]
        ):
            continue
        d = math.log(counts[i] / counts[i - 1])
        logs.append(d if order[i] == "B" else -d)
    return logs


# Start at the median and update the center five times with Cauchy weights at scale 0.015 to reduce
# the influence of extreme log contrasts.
def location(logs):
    center = statistics.median(logs)
    for _ in range(5):
        total = weighted = 0.0
        for value in logs:
            z = (value - center) / 0.015
            weight = 1 / (1 + z * z)
            weighted += weight * value
            total += weight
        center = weighted / total
    return center


# Flattens all adjacent-order contrasts from a raw process record and returns the percent shift
# implied by their robust location.
def estimate(raw):
    logs = []
    for row in raw.splitlines():
        order, *data, _ = row.split()
        logs.extend(contrasts(order, list(map(float, data))))
    return 100 * math.expm1(location(logs))
