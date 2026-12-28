"""Render the checked-in benchmark figures from their CSV data."""

import csv
from pathlib import Path
from statistics import median
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from compare_reports import median_interval

DATA = ROOT / "docs" / "benchmarks"
COLORS = ("#245c9c", "#8c4164")
REFERENCE_COLORS = {"Cyclemeter": COLORS[0], "perf": "#42566b", "LIKWID": COLORS[1]}
REFERENCE_LABELS = {"Cyclemeter": "Cyclemeter (RDPMC)", "perf": "perf stat", "LIKWID": "LIKWID"}


# Renders the instrument-overhead CSV as a scatter plot of measured versus sampled-out begin/end
# pair wall times with medians, saving the PNG used in the overhead documentation figure.
def plot_overhead():
    with (DATA / "instrument-overhead.csv").open(encoding="utf-8", newline="") as source:
        runs = list(csv.DictReader(source))

    figure, axis = plt.subplots(figsize=(8.5, 2.6), layout="constrained")
    axis.set_title("Portable instrumentation overhead", fontweight="bold", fontsize=16)
    columns = ("measured_ns_per_pair", "sampled_out_ns_per_pair")
    for position, column, color in zip((1, 0), columns, COLORS):
        samples = [float(run[column]) for run in runs]
        offsets = [position + ((index % 5) - 2) * 0.045 for index in range(len(samples))]
        axis.scatter(samples, offsets, color=color, s=18, alpha=0.55)
        midpoint = median(samples)
        axis.scatter(midpoint, position, color=color, marker="D", s=49, zorder=3)
        axis.annotate(f"{midpoint:.1f} ns", (midpoint, position), xytext=(0, 12), textcoords="offset points",
                      color=color, ha="center")
    axis.set_yticks([0, 1], ["Sampled out", "Measured"])
    axis.set_xlim(left=0)
    axis.set_ylim(-0.45, 1.55)
    axis.set_xlabel("Wall-clock time per empty begin/end pair (ns)")
    axis.grid(axis="x", alpha=0.25)
    figure.savefig(DATA / "instrument-overhead.png", dpi=160)
    plt.close(figure)


# Reads cycle counts for each tool and round size, then draws paired agreement-with-perf and
# repeatability-around-the-median panels used as the published reference-cycles figure.
def plot_reference():
    measurements = {}
    with (DATA / "reference-pairs.csv").open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            key = int(row["rounds"]), int(row["pair"]), row["tool"]
            measurements[key] = float(row["cycles_2r"]) - float(row["cycles_r"])

    workloads = sorted({rounds for rounds, _, _ in measurements})
    figure, panels = plt.subplots(2, len(workloads), figsize=(10.4, 5.2), sharey="row", layout="constrained")
    figure.suptitle("Cycle-count agreement and repeatability", fontweight="bold", fontsize=16)
    for (agreement, repeatability), rounds in zip(panels.T, workloads):
        pairs = sorted(pair for size, pair, tool in measurements if size == rounds and tool == "perf")
        for position, tool in enumerate(("LIKWID", "Cyclemeter")):
            differences = [
                100 * (measurements[rounds, pair, tool] / measurements[rounds, pair, "perf"] - 1) for pair in pairs
            ]
            plot_pairs(agreement, position, tool, differences)
        for position, tool in enumerate(("LIKWID", "perf", "Cyclemeter")):
            counts = [measurements[rounds, pair, tool] for pair in pairs]
            center = median(counts)
            plot_pairs(repeatability, position, tool, [100 * (count / center - 1) for count in counts])
        agreement.set_title(f"{rounds:,} base rounds")
        agreement.set_xlabel("Difference from perf stat (%)")
        label_comparison(agreement, ("LIKWID", "Cyclemeter"))
        repeatability.set_xlabel("Difference from tool median (%)")
        label_comparison(repeatability, ("LIKWID", "perf", "Cyclemeter"))

    figure.savefig(DATA / "reference-cycles.png", dpi=160)
    plt.close(figure)


# Scatters a tool's per-pair values with small vertical jitter at the given row and overlays a
# diamond at the median, so repeated calls can stack several tools on one axis.
def plot_pairs(axis, position, tool, values):
    offsets = [position + ((index % 7) - 3) * 0.04 for index in range(len(values))]
    color = REFERENCE_COLORS[tool]
    axis.scatter(values, offsets, color=color, s=17, alpha=0.55)
    axis.scatter(median(values), position, color=color, marker="D", s=42, zorder=3)


# Adds shared decorations on a comparison axis namely the zero reference line, tool labels on the y
# axis, tightened limits, and a faint x grid.
def label_comparison(axis, tools):
    axis.axvline(0, color="#64748b", linewidth=1, linestyle="--", zorder=0)
    axis.set_yticks(range(len(tools)), [REFERENCE_LABELS[tool] for tool in tools])
    axis.set_ylim(-0.42, len(tools) - 0.58)
    axis.grid(axis="x", alpha=0.25)


# Plots added microsecond wall time per block for LIKWID, perf, and Cyclemeter at each workload size
# from the reference-overhead CSV on a symlog axis.
def plot_reference_overhead():
    with (DATA / "reference-overhead.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    workloads = sorted({int(row["rounds"]) for row in rows})
    figure, panels = plt.subplots(
        1, len(workloads), figsize=(10.4, 3.4), sharex=True, sharey=True, layout="constrained"
    )
    figure.suptitle("Added wall time per instrumented block", fontweight="bold", fontsize=16)
    tools = ("LIKWID", "perf", "Cyclemeter")
    for axis, rounds in zip(panels, workloads):
        trials = [row for row in rows if int(row["rounds"]) == rounds]
        for position, tool in enumerate(tools):
            column = f"{tool.lower()}_ns_per_block"
            overhead = [(float(row[column]) - float(row["plain_ns_per_block"])) / 1000 for row in trials]
            plot_pairs(axis, position, tool, overhead)
        axis.set_title(f"{rounds:,} rounds")
        axis.set_xlabel("Added time per block (µs)")
        label_comparison(axis, tools)
        axis.set_xscale("symlog", linthresh=0.1)
    figure.savefig(DATA / "reference-overhead.png", dpi=160)
    plt.close(figure)


# Plot A/A and the 1,000 to 1,001 round positive control with their paired median intervals. The
# dashed line marks the separate +0.05% regression threshold.
def plot_sensitivity():
    changes = {"aa": [], "positive": []}
    with (DATA / "rdpmc-pairs.csv").open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            before = float(row["before_cycles_per_operation"])
            after = float(row["after_cycles_per_operation"])
            changes[row["control"]].append(100 * (after / before - 1))

    figure, axis = plt.subplots(figsize=(8.5, 2.8), layout="constrained")
    axis.set_title("RDPMC cycle regression sensitivity", fontweight="bold", fontsize=16)
    axis.axvline(0, color="#64748b", linewidth=1, linestyle=":")
    axis.axvline(0.05, color="#a23a18", linewidth=1.5, linestyle="--", label="+0.05% threshold")
    for position, control, color in zip((1, 0), changes, COLORS):
        low, middle, high = median_interval(changes[control])
        axis.errorbar(middle, position, xerr=[[middle - low], [high - middle]], fmt="D", color=color,
                      capsize=5, markersize=6)
        axis.annotate(f"{middle:+.4f}%", (middle, position), xytext=(0, 10), textcoords="offset points",
                      color=color, ha="center")
    axis.set_yticks([0, 1], ["Positive control", "A/A"])
    axis.set_ylim(-0.5, 1.55)
    axis.set_xlabel("Median change in cycles per operation (%)")
    axis.legend(loc="center right", frameon=False)
    axis.grid(axis="x", alpha=0.25)
    figure.savefig(DATA / "rdpmc-sensitivity.png", dpi=160)
    plt.close(figure)


if __name__ == "__main__":
    with plt.rc_context({"font.family": "DejaVu Sans", "axes.spines.top": False, "axes.spines.right": False}):
        plot_overhead()
        plot_reference()
        plot_reference_overhead()
        plot_sensitivity()
