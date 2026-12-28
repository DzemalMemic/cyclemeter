#!/usr/bin/env python3
"""Render the same-process benchmark figures from the published CSV files."""

import csv
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, MaxNLocator

ROOT = Path(__file__).resolve().parent
TOOLS = {
    "cyclemeter": ("Cyclemeter RDPMC", "#155b9a"),
    "google": ("Google Benchmark", "#a34a11"),
    "cyclemeter-read": ("Cyclemeter read()", "#087868"),
}
WORKLOADS = ("arithmetic", "branch", "memory")
TEXT = "#172b3e"
MUTED = "#425c70"
GRID = "#d8e2ea"
BACKGROUND = "#f8fafc"

plt.rcParams.update({
    "figure.facecolor": BACKGROUND,
    "axes.facecolor": BACKGROUND,
    "axes.spines.left": False,
    "axes.spines.right": False,
    "axes.spines.top": False,
    "axes.edgecolor": GRID,
    "axes.labelcolor": MUTED,
    "font.family": "DejaVu Sans",
    "font.size": 11,
    "text.color": TEXT,
    "xtick.color": MUTED,
    "ytick.color": TEXT,
})


# Opens a CSV file from the script directory and returns its rows as dictionaries for the
# same-process figure builders.
def read_csv(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


# Returns a Matplotlib Line2D legend handle styled with the tool's color and label so the shared
# legends stay consistent across figures.
def tool_handle(key):
    label, color = TOOLS[key]
    return Line2D([], [], marker="o", linestyle="none", color=color, label=label)


# Writes the figure title, subtitle and footer caption at fixed positions, then saves the PNG and
# closes the figure to keep the three figure builders uniform.
def finish(fig, title, subtitle, caption, filename):
    fig.text(0.07, 0.94, title, fontsize=21, fontweight="bold")
    fig.text(0.07, 0.88, subtitle, color=MUTED)
    fig.text(0.07, 0.047, caption, color=MUTED, fontsize=10)
    fig.savefig(ROOT / filename, dpi=150)
    plt.close(fig)


# Builds the cross-host precision figure by plotting median interval widths for Cyclemeter and
# Google Benchmark on each workload and host on a shared log axis, annotating detection counts out
# of six.
def cross_host(rows):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.65), sharex=True)
    fig.subplots_adjust(left=0.15, right=0.88, bottom=0.21, top=0.67, wspace=0.6)
    fig.legend(handles=[tool_handle(key) for key in ("cyclemeter", "google")],
               loc="upper left", bbox_to_anchor=(0.06, 0.845), frameon=False, ncol=2)
    for ax, (host, title) in zip(axes, (("amd", "AMD Ryzen 5 3600XT"), ("intel", "Intel Core i7-7500U"))):
        ax.set_title(title, loc="left", pad=25, fontweight="bold")
        # Display the CSV key branch as Branching while preserving the workload order.
        ax.set_yticks(range(len(WORKLOADS)), map(str.capitalize, ("arithmetic", "branching", "memory")))
        ax.set_ylim(2.55, -0.55)
        ax.tick_params(axis="y", length=0)
        ax.set_xscale("log")
        ax.set_xlim(0.008, 0.6)
        ax.set_xticks((0.01, 0.03, 0.1, 0.3), ("0.01", "0.03", "0.10", "0.30"))
        ax.set_xticks([], minor=True)
        ax.set_xlabel("Median full interval width (pp)")
        ax.grid(axis="x", color=GRID)
        ax.text(1.02, 1.04, "Detected\nCM / GB", transform=ax.transAxes, color=MUTED, fontsize=9)
        for index, workload in enumerate(WORKLOADS):
            widths = []
            detections = []
            for key, offset in (("cyclemeter", -0.12), ("google", 0.12)):
                matching = [row for row in rows if row["host"] == host and row["workload"] == workload
                            and row["method"] == key and row["case"] == "0.01"]
                width = median(float(row["width_pp"]) for row in matching if row["width_pp"])
                widths.append((width, index + offset))
                detections.append(sum(row["status"] == "DETECTED" for row in matching))
                ax.scatter(width, index + offset, color=TOOLS[key][1], s=45, zorder=3)
            ax.plot(*zip(*widths), color="#96a9b9", linewidth=1.25, zorder=2)
            ax.text(1.02, index, f"{detections[0]}/6  ·  {detections[1]}/6",
                    transform=ax.get_yaxis_transform(), va="center", color=TEXT, fontsize=9)
    finish(fig, "Same-process precision on AMD and Intel",
           "Six sessions per host and workload  ·  +0.01% nominal work  ·  18 s per tool and control",
           "Width uses available intervals on a log scale. Intel memory has one Cyclemeter session without an interval.",
           "cross-host.png")


# Builds the AMD arithmetic figure showing initial and repeat series side by side, drawing
# per-session median points and corrected intervals with filled markers for detections and hollow
# markers for inconclusive runs.
def amd_arithmetic(first, repeat):
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.25), sharex=True, sharey=True)
    fig.subplots_adjust(left=0.13, right=0.96, bottom=0.18, top=0.72, wspace=0.19)
    hollow = Line2D([], [], marker="o", markerfacecolor=BACKGROUND, markeredgecolor=MUTED,
                    linestyle="none", label="INCONCLUSIVE")
    fig.legend(handles=[tool_handle("cyclemeter"), tool_handle("google"), hollow],
               loc="upper left", bbox_to_anchor=(0.06, 0.855), ncol=3, frameon=False)
    for ax, batch, name in zip(axes, (first, repeat), ("Initial series", "Repeat series")):
        rows = [row for row in batch if row["host"] == "amd" and row["workload"] == "arithmetic"
                and row["case"] == "0.01"]
        results = [sum(row["method"] == key and row["status"] == "DETECTED" for row in rows)
                   for key in ("cyclemeter", "google")]
        ax.set_title(f"{name}    {results[0]}/6 CM  ·  {results[1]}/6 GB", loc="left", fontweight="bold", pad=10)
        ax.axvline(0, color=MUTED, linewidth=1.1)
        ax.set_yticks(range(1, 7), [f"Session {i}" for i in range(1, 7)])
        ax.set_ylim(6.55, 0.45)
        ax.set_xlabel("Cycle change (%)")
        ax.xaxis.set_major_locator(MaxNLocator(5))
        # Format each horizontal tick to three decimals so neighboring percentage values can be
        # distinguished.
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:.3f}"))
        ax.tick_params(axis="y", length=0)
        ax.grid(axis="x", color=GRID)
        for row in rows:
            key = row["method"]
            color = TOOLS[key][1]
            y = int(row["session"]) + (-0.12 if key == "cyclemeter" else 0.12)
            lo, center, hi = (float(row[field]) for field in ("low_pct", "median_pct", "high_pct"))
            ax.hlines(y, lo, hi, color=color, linewidth=1.7)
            fill = color if row["status"] == "DETECTED" else BACKGROUND
            ax.scatter(center, y, edgecolors=color, facecolors=fill, s=37, zorder=3)
    finish(fig, "AMD arithmetic across two series",
           "Identical executable and time budget  ·  +0.01% nominal work",
           "Points show session medians. Lines show corrected intervals. Detection requires the entire interval above zero.",
           "amd-arithmetic.png")


# Compare retired-instruction changes for one extra round and paired cycle changes relative to
# Cyclemeter RDPMC. The dashed reference uses the data. Tick labels and the caption assume 576
# extra instructions per 48-call window in this study.
def counter_diagnostics(rows):
    fig, (instructions, differences) = plt.subplots(1, 2, figsize=(12, 4.7))
    fig.subplots_adjust(left=0.23, right=0.97, bottom=0.23, top=0.73, wspace=0.66)
    first_step = {row["method"]: row for row in rows if row["extra_rounds"] == "1"}
    expected = int(first_step["cyclemeter"]["expected_instruction_delta_per_window"])
    instructions.set_title("Retired instructions", loc="left", fontweight="bold", pad=13)
    instructions.axvline(expected, color=MUTED, linewidth=1.1, linestyle="--")
    instructions.set_yticks(range(3), [TOOLS[key][0] for key in TOOLS])
    instructions.set_ylim(2.55, -0.55)
    instructions.set_xlim(expected - 0.27, expected + 0.20)
    instructions.set_xticks([575.8, 575.9, 576.0, 576.1])
    instructions.set_xlabel("Median added instructions per window")
    instructions.grid(axis="x", color=GRID)
    for i, key in enumerate(TOOLS):
        value = float(first_step[key]["median_instruction_delta_per_window"])
        color = TOOLS[key][1]
        instructions.scatter(value, i, color=color, s=45, zorder=3)
        instructions.annotate(f"{value:.2f}", (value, i), xytext=(7, 0), textcoords="offset points",
                              va="center", fontsize=9, color=color)
    differences.set_title("Cycle effect vs. Cyclemeter RDPMC", loc="left", fontweight="bold", pad=13)
    differences.axvline(0, color=MUTED, linewidth=1.1)
    methods = ("cyclemeter-read", "google")
    differences.set_yticks(range(len(methods)), ["read()", "Google"])
    differences.set_ylim(1.55, -0.55)
    differences.set_xlabel("Paired difference in cycle change (pp)")
    differences.grid(axis="x", color=GRID)
    for i, key in enumerate(methods):
        row = first_step[key]
        lo, center, hi = (float(row[field]) for field in ("low_vs_rdpmc_pp", "median_vs_rdpmc_pp",
                                                         "high_vs_rdpmc_pp"))
        color = TOOLS[key][1]
        differences.hlines(i, lo, hi, color=color, linewidth=1.8)
        differences.scatter(center, i, color=color, s=42, zorder=3)
    for ax in (instructions, differences):
        ax.tick_params(axis="y", length=0)
    finish(fig, "Counter diagnostic on AMD arithmetic",
           "One added round per call  ·  48 calls per window  ·  576 expected extra instructions",
           "Both exploratory intervals for the difference in cycle change span zero. The instruction axis is zoomed.",
           "counter-diagnostics.png")


# Entry point that reads the cross-host, AMD rerun and counter diagnostic CSVs and invokes the three
# figure builders to regenerate all same-process images.
def main():
    first = read_csv("cross-host-sessions.csv")
    repeat = read_csv("amd-rerun-sessions.csv")
    cross_host(first)
    amd_arithmetic(first, repeat)
    counter_diagnostics(read_csv("counter-diagnostics.csv"))


if __name__ == "__main__":
    main()
