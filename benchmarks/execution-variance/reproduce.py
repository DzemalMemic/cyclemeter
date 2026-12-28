import csv
from statistics import median

from experiment import summarize


# Summarize the observations. For A/A, multiply each ratio by 1.0001 and separately by 0.9999, then
# check the shifted intervals for detection in each direction.
def verdict(rows, c):
    x = summarize(rows, c)
    if c == 10000:
        eligible = x.get("low_pct", 1) <= 0 <= x.get("high_pct", -1)
        for name, factor in (("replay", 1.0001), ("negative", 0.9999)):
            shifted = summarize(
                [(t, None if v is None else (100 + v) * factor - 100) for t, v in rows],
                10001,
            )
            x[name] = bool(
                eligible
                and (
                    shifted.get("low_pct", 0) > 0
                    if name == "replay"
                    else shifted.get("high_pct", 0) < 0
                )
            )
    return x


# Writes session audit records to CSV with a fixed column order covering identifiers, budget usage,
# interval bounds, status and the two shifted-sign flags.
def export(path, records):
    with open(path, "w") as f:
        w = csv.DictWriter(
            f,
            fieldnames="host session mode case attempts pairs elapsed_s median_pct low_pct high_pct width_pp status replay negative".split(),
            lineterminator="\n",
        )
        w.writeheader()
        w.writerows(records)


# Prints per-host and per-mode counts of A/A outside-zero groups, replay and negative flags,
# DETECTED positive controls and median width and pair counts for both case families.
def report(records):
    for h in ("amd", "intel"):
        for mode in dict.fromkeys(r["mode"] for r in records if r["host"] == h):
            aa, ab = [
                [
                    r
                    for r in records
                    if (r["host"], r["mode"], r["case"]) == (h, mode, c)
                ]
                for c in [10000, 10001]
            ]
            if not aa:
                print(
                    h, mode, "control hits", sum(r["status"] == "DETECTED" for r in ab)
                )
                continue
            print(
                h,
                mode,
                "aa outside",
                sum(r["status"] == "A/A OUTSIDE ZERO" for r in aa),
                "hits +/- hw",
                sum(r["replay"] for r in aa),
                sum(r["negative"] for r in aa),
                sum(r["status"] == "DETECTED" for r in ab),
                "widths and pairs",
                *[
                    round(median(r[k] for r in data if r.get(k) is not None), 6)
                    if any(r.get(k) is not None for r in data)
                    else None
                    for data in [aa, ab]
                    for k in ["width_pp", "pairs"]
                ],
            )
