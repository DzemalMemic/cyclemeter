"""Draw the expanded CPU comparison from the verified tables with Matplotlib."""

import csv
from pathlib import Path
import statistics
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(sys.argv[1])
INK = "#152A46"
BLUE = "#086694"
TEAL = "#007762"
ORANGE = "#C04A1F"
LIGHT = "#D3DFE8"
cpus = (("amd", "Ryzen 5 3600XT"), ("intel", "Core i7-7500U"))
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "text.color": INK,
        "xtick.color": INK,
        "ytick.color": INK,
        "axes.edgecolor": LIGHT,
        "axes.labelcolor": INK,
    }
)


def rows(name):
    with (ROOT / name).open() as stream:
        return list(csv.DictReader(stream))


def save(fig, path, title, subtitle, note, left):
    fig.subplots_adjust(top=0.75, bottom=0.18, left=left, right=0.964, wspace=0.17)
    fig.text(0.036, 0.925, title, fontsize=20, weight="bold")
    fig.text(0.036, 0.858, subtitle, fontsize=11.5)
    fig.text(0.036, 0.043, note, fontsize=10)
    fig.savefig(ROOT / path, dpi=150, facecolor="white")
    plt.close(fig)


def prepare(ax, labels, title):
    ax.set_title(title, loc="left", fontweight="bold", fontsize=14, pad=11)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_ylim(len(labels) - 0.5, -0.5)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, pad=7)
    ax.grid(axis="x", color=LIGHT, linewidth=0.7)
    ax.set_axisbelow(True)


def costs():
    table = rows("overhead.csv")
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.8), sharey=True, sharex=True)
    names = {
        "region": "Published region",
        "full": "Full leaf",
        "dual": "Two counters",
        "cycles": "Cycles only",
        "latency": "Latency only",
        "sampled": "Region, 1 in 100",
    }
    limit = 1.3 * max(float(r["median_batch_ns"]) for r in table)
    for ax, (host, label) in zip(axes, cpus):
        prepare(ax, list(names.values()), label)
        ax.set_xlim(0, limit)
        for y, key in enumerate(names):
            values = [
                float(r["median_batch_ns"])
                for r in table
                if r["host"] == host and r["mode"] == key
            ]
            if len(values) != 6:
                raise ValueError("need all six sessions")
            center = statistics.median(values)
            color = BLUE if key in ("region", "sampled") else TEAL
            ax.barh(y, center, height=0.53, color=color)
            ax.plot(
                [min(values), max(values)], [y, y], color=INK, lw=1.5, marker="|", ms=10
            )
            ax.text(
                max(values) + 0.023 * limit,
                y,
                f"{center:.1f}",
                va="center",
                weight="bold",
            )
    save(
        fig,
        "overhead.png",
        "Cost per empty call in nanoseconds",
        "Bars show the median of six session medians. Whiskers span the observed range. Each condition ran for 18 s.",
        "Blue includes publication. Green returns raw values. Full and published modes use cycles, instructions and time. Lower is better.",
        0.19,
    )


def changes():
    table = rows("ranges.csv")
    names = {
        "branch": "Random branch",
        "predictable": "Predictable",
        "contended": "SMT competitor",
        "l1": "16 KiB",
        "l2": "128 KiB",
        "l3": "2 MiB",
        "ram": "64 MiB",
        "scalar": "Scalar sum",
        "simd": "SIMD sum",
        "json": "JSON field",
        "fix": "FIX field",
        "hash": "Hash lookup",
        "book": "Book update",
        "queue": "Queue",
        "allocation": "Allocate / free",
    }
    fig, axes = plt.subplots(1, 2, figsize=(12, 8.3), sharex=True, sharey=True)
    maximum = max(
        abs(float(r[field]))
        for r in table
        for field in ["aa_min_pct", "ab_min_pct", "aa_max_pct", "ab_max_pct"]
        if r[field]
    )
    limit = 1.15 * max(0.1, maximum)
    for ax, (host, label) in zip(axes, cpus):
        prepare(ax, list(names.values()), label)
        ax.set_xscale("symlog", linthresh=0.05)
        ax.set_xlim(-limit, limit)
        ticks = [
            x for x in [-10, -1, -0.1, -0.02, 0, 0.02, 0.1, 1, 10] if abs(x) < limit
        ]
        ax.set_xticks(ticks, [f"{x:g}" for x in ticks], fontsize=9)
        ax.axvline(0, color=INK, lw=0.9)
        for y, work in enumerate(names):
            row = next(r for r in table if r["work"] == work and r["host"] == host)
            missing = [
                tag
                for arm, tag in (("aa", "A/A"), ("ab", "A/B"))
                if not row[f"{arm}_median_pct"]
            ]
            if missing:
                ax.text(
                    0.035,
                    y,
                    " + ".join(missing) + " incomplete",
                    va="center",
                    transform=ax.get_yaxis_transform(),
                    color=INK,
                    fontsize=9,
                )
            for arm, offset, color in (("aa", -0.13, BLUE), ("ab", 0.13, ORANGE)):
                if not row[f"{arm}_median_pct"]:
                    continue
                lo, mid, hi = [
                    float(row[f"{arm}_{key}_pct"]) for key in ("min", "median", "max")
                ]
                ax.hlines(y + offset, lo, hi, color=color, lw=2)
                ax.scatter(mid, y + offset, s=25, color=color, zorder=3)
    fig.text(0.036, 0.804, "●  A/A    10000 vs 10000", color=BLUE, weight="bold")
    fig.text(0.31, 0.804, "●  A/B    10000 vs 10001", color=ORANGE, weight="bold")
    save(
        fig,
        "ranges.png",
        "Cycle change across six different inputs (%)",
        "Dots show medians. Lines span all six sessions. The axis is linear within ±0.05% and logarithmic beyond.",
        "One extra step adds 0.01% work by count. The cycle effect depends on the workload. Ranges summarize the six observed estimates.",
        0.19,
    )


def sensitivity():
    table = rows("control.csv")
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.5), sharex=True, sharey=True)
    labels = [
        "+0.01% replay",
        "−0.01% replay",
        "One extra step",
        "Periodic burst",
        "Burst at offset 0",
        "Larger control",
    ]
    for ax, (host, label) in zip(axes, cpus):
        prepare(ax, labels, label + (" · memory" if host == "amd" else " · branch"))
        ax.set_xlim(0, 7)
        ax.set_xticks(range(7))
        specs = [
            ("aa", "whole", "uniform_plus"),
            ("aa", "whole", "uniform_minus"),
            ("extra", "whole", "status"),
            ("periodic", "whole", "status"),
            ("periodic", "offset_0", "status"),
            ("positive", "whole", "status"),
        ]
        for y, (treatment, channel, field) in enumerate(specs):
            selected = [
                r
                for r in table
                if r["work"] == ("memory" if host == "amd" else "branch")
                and r["arm"] == "crossover"
                and r["treatment"] == treatment
                and r["channel"] == channel
            ]
            if len(selected) != 6:
                raise ValueError("need all six controls")
            passed = sum(r[field] == "DETECTED" for r in selected)
            ax.barh(
                y,
                passed,
                height=0.56,
                color=BLUE if y < 2 else ORANGE if y == 4 else TEAL,
            )
            ax.text(passed + 0.12, y, f"{passed}/6", va="center", weight="bold")
    save(
        fig,
        "sensitivity.png",
        "How often did a change stand out?",
        "Mirrored schedule. Blue replays modify A/A cycle counts. Green measures physical work. Orange checks the affected position.",
        "Each condition had 18 s per session. A visible burst at a single position does not establish a whole-loop regression.",
        0.2,
    )


if __name__ == "__main__":
    costs()
    changes()
    sensitivity()
