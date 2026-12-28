"""Rebuild the two README figures from the audited session tables."""

import csv
import sys
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import MaxNLocator

ROOT = Path(__file__).resolve().parent
HOSTS = [("amd", "Ryzen 5 3600XT"), ("intel", "Core i7-7500U")]
NAVY = "#15344b"
TEAL = "#00756b"
ORANGE = "#b54618"
GRAY = "#586e81"


# Loads a named CSV from the script directory by appending the extension and returning parsed row
# dictionaries for the cost, sensitivity and dispersion builders.
def read(name):
    with (ROOT / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


# Writes the figure title in navy and a muted caption just beneath it at the top-left of the canvas
# to give both quality figures a matching header.
def header(fig, title, caption):
    fig.text(0.04, 0.92, title, fontsize=21, weight="bold", color=NAVY)
    fig.text(0.04, 0.86, caption, fontsize=12, color=GRAY)


# Saves the figure as a PNG next to the script with a fixed resolution and white background, then
# closes it to release memory between renders.
def save(fig, name):
    fig.savefig(ROOT / (name + ".png"), dpi=155, facecolor="white")
    plt.close(fig)


# Draw three panels per CPU, showing empty BEGIN/END cost and whole-tick p99.9 and p99.99. Plot
# session points and medians for before, after and the optional 64-slot arm.
def cost():
    fig, axes = plt.subplots(2, 3, figsize=(14, 7.8))
    fig.subplots_adjust(
        left=0.113, right=0.96, top=0.739, bottom=0.14, hspace=0.85, wspace=0.51
    )
    header(
        fig,
        "Cyclemeter   /   Empty scopes and sampled ticks",
        "Six sessions per CPU    ·    18 s per method and session    ·    Points show sessions, dark bars mark medians",
    )
    for i, (host, cpu) in enumerate(HOSTS):
        fig.text(0.04, 0.784 - 0.389 * i, cpu, fontsize=14, weight="bold", color=NAVY)
        for j, (table, key, label) in enumerate(
            [
                ("empty", "pair_ns", "Empty BEGIN/END · ns"),
                ("ticks", "p999_ns", "Whole tick p99.9 · ns"),
                ("ticks", "p9999_ns", "Whole tick p99.99 · ns"),
            ]
        ):
            ax = axes[i, j]
            rows = read(table)
            methods = (
                [("base/empty", "Before", GRAY), ("new/empty", "After", TEAL)]
                if table == "empty"
                else [
                    ("base/leaf", "Before", GRAY),
                    ("new/leaf", "After", TEAL),
                    ("new/buffered", "64 slots", ORANGE),
                ]
            )
            for y, (method, _, color) in enumerate(methods):
                cells = [r for r in rows if r["host"] == host and r["method"] == method]
                assert len(cells) == 6
                if any(r["status"] != "OK" for r in cells):
                    ax.text(
                        0.08,
                        y,
                        "INCONCLUSIVE",
                        transform=ax.get_yaxis_transform(),
                        color=ORANGE,
                    )
                    continue
                vals = [float(r[key]) for r in cells]
                ax.plot([min(vals), max(vals)], [y, y], color=color, alpha=0.45, lw=2)
                ax.scatter(
                    vals, [y + 0.065 * (n - 2.5) for n in range(6)], c=color, s=32
                )
                center = median(vals)
                ax.scatter(center, y, marker="|", s=380, c=NAVY, zorder=3, lw=2.7)
                ax.text(
                    1.02,
                    y,
                    f"{center:.1f}",
                    va="center",
                    color=NAVY,
                    transform=ax.get_yaxis_transform(),
                    weight="bold",
                )
            ax.set_yticks(range(len(methods)), [r[1] for r in methods])
            ax.set_ylim(len(methods) - 0.48, -0.52)
            ax.set_title(label, loc="left", color=NAVY, weight="bold", fontsize=11)
            ax.xaxis.set_major_locator(MaxNLocator(4))
            ax.ticklabel_format(axis="x", useOffset=False)
            ax.grid(axis="x", color="#d7e3e6")
            ax.set_axisbelow(True)
            ax.tick_params(length=0, pad=6, colors=GRAY)
            ax.spines[:].set_visible(False)
    fig.text(
        0.04,
        0.034,
        "Two RDPMC events. Ticks sample 1 in 100 calls on average. The 64-slot recorder delays publication. Each panel has its own scale.",
        color=GRAY,
        fontsize=11,
    )
    save(fig, "cost")


# Builds the detection sensitivity figure by plotting a six-session grid per host and workload with
# teal squares for DETECTED and gray for INCONCLUSIVE on both the replay and 10001-step controls.
def sensitivity():
    rows = read("windows")
    fig, axes = plt.subplots(1, 2, figsize=(13.4, 6.4))
    fig.subplots_adjust(left=0.18, right=0.955, top=0.712, bottom=0.176, wspace=0.19)
    header(
        fig,
        "Cyclemeter   /   What did six sessions detect?",
        "Adaptive windows    ·    A and B in the same process    ·    18 s per control including the pilot",
    )
    for col, (case, metric, title) in enumerate(
        [
            ("10000", "replay", "Exact +0.01% cycle replay"),
            ("10001", "decision", "10001 vs 10000 workload steps"),
        ]
    ):
        ax = axes[col]
        labels = []
        for host, _ in HOSTS:
            for w in ("arithmetic", "branch", "memory"):
                cells = [
                    r
                    for r in rows
                    if r["host"] == host and r["case"] == case and r["workload"] == w
                ]
                assert len(cells) == 6
                count = sum(r[metric] == "DETECTED" for r in cells)
                y = len(labels)
                labels.append(host.upper() + "  ·  " + w)
                for r in cells:
                    x = int(r["session"])
                    hit = r[metric] == "DETECTED"
                    ax.scatter(
                        x, y, s=460, marker="s", color=TEAL if hit else "#e1e8ee"
                    )
                ax.text(6.69, y, f"{count}/6", va="center", weight="bold", color=NAVY)
        ax.set_title(title, color=NAVY, fontsize=14, weight="bold", pad=17, loc="left")
        ax.set_xticks(range(1, 7))
        ax.set_xlim(0.5, 7.35)
        ax.set_ylim(5.5, -0.5)
        ax.set_yticks(range(6), labels if col == 0 else [])
        ax.tick_params(length=0, pad=7, colors=NAVY, labelsize=11)
        ax.spines[:].set_visible(False)
        ax.axhline(2.5, color="#c7d7e0")
    fig.text(
        0.04,
        0.048,
        "Teal = detected     •     Gray = INCONCLUSIVE     •     Columns show session number. One extra step can change cycles by more or less than 0.01%.",
        color=GRAY,
        fontsize=10,
    )
    save(fig, "sensitivity")


# Builds the QuickSort dispersion figure showing between-process relative MAD per method on each
# CPU, with a dashed target line, individual session dots, a median marker and a percentage
# annotation.
def dispersion():
    rows = read("quicksort")
    fig, axes = plt.subplots(1, 2, figsize=(13.4, 5.9))
    fig.subplots_adjust(left=0.15, right=0.935, top=0.705, bottom=0.24, wspace=0.68)
    header(
        fig,
        "QuickSort   /   Cycle variation between processes",
        "10000 integers   ·   Ten sorts per process   ·   Relative MAD of process medians   ·   Lower is better",
    )
    methods = [
        ("base/quicksort", "Base compact", GRAY),
        ("new/quicksort", "New compact", TEAL),
        ("new/packed", "New packed", ORANGE),
    ]
    for ax, (host, cpu), target in zip(axes, HOSTS, (0.2, 0.3)):
        ax.axvline(target, color=GRAY, ls="--", lw=1)
        for y, (method, _, color) in enumerate(methods):
            cells = [r for r in rows if r["host"] == host and r["method"] == method]
            assert len(cells) == 6
            if any(r["status"] != "OK" for r in cells):
                ax.text(
                    0.1,
                    y,
                    "INCONCLUSIVE",
                    transform=ax.get_yaxis_transform(),
                    color=ORANGE,
                )
                continue
            vals = [float(r["between_pct"]) for r in cells]
            center = median(vals)
            ax.plot([min(vals), max(vals)], [y, y], color=color, alpha=0.4)
            ax.scatter(
                vals, [y + 0.08 * (n - 2.5) for n in range(6)], s=40, color=color
            )
            ax.scatter(center, y, marker="|", s=520, c=NAVY, linewidth=3)
            ax.text(
                1.02,
                y,
                f"{center:.3f}%",
                transform=ax.get_yaxis_transform(),
                va="center",
                color=NAVY,
                weight="bold",
            )
        ax.set_title(
            f"{cpu}    /    target < {target:.1f}%",
            color=NAVY,
            loc="left",
            weight="bold",
            pad=14,
        )
        ax.set_xlim(left=0)
        ax.set_ylim(2.6, -0.6)
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.xaxis.set_major_formatter("{x:g}%")
        ax.set_yticks(range(3), [label for _, label, _ in methods])
        ax.tick_params(length=0, pad=8, colors=NAVY)
        ax.grid(axis="x", color="#d7e3e6")
        ax.set_axisbelow(True)
        ax.spines[:].set_visible(False)
    fig.text(
        0.04,
        0.088,
        "Each dot represents one 18 s session. Dark marks show medians. Dashed lines show targets. Each CPU uses its own scale.",
        color=GRAY,
        fontsize=11,
    )
    save(fig, "dispersion")


if __name__ == "__main__":
    if sys.argv[1:] == ["--tuned"]:
        ROOT = ROOT.parent / "tuning"
        dispersion()
    elif sys.argv[1:]:
        raise SystemExit("usage: plot.py [--tuned]")
    cost()
    sensitivity()
