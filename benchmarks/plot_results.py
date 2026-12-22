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


def plot_reference():
    measurements = {}
    with (DATA / "reference-pairs.csv").open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            key = int(row["rounds"]), int(row["pair"]), row["tool"]
            measurements[key] = float(row["cycles_2r"]) - float(row["cycles_r"])

    workloads = sorted({rounds for rounds, _, _ in measurements})
    figure, panels = plt.subplots(1, len(workloads), figsize=(10.4, 3.3), sharey=True, layout="constrained")
    figure.suptitle("Cycle-count agreement with perf stat", fontweight="bold", fontsize=16)
    for axis, rounds in zip(panels, workloads):
        pairs = sorted(pair for size, pair, tool in measurements if size == rounds and tool == "perf")
        axis.axvline(0, color="#64748b", linewidth=1, linestyle="--")
        for position, tool, color in zip((1, 0), ("Cyclemeter", "LIKWID"), COLORS):
            differences = [
                100 * (measurements[rounds, pair, tool] / measurements[rounds, pair, "perf"] - 1)
                for pair in pairs
            ]
            offsets = [position + ((pair - 1) % 5 - 2) * 0.045 for pair in pairs]
            axis.scatter(differences, offsets, color=color, s=16, alpha=0.55)
            axis.scatter(median(differences), position, color=color, marker="D", s=49, zorder=3)
        axis.set_title(f"{rounds:,} base rounds")
        axis.set_xlabel("Difference from perf stat (%)")
        axis.set_yticks([0, 1], ["LIKWID", "Cyclemeter (RDPMC)"])
        axis.set_ylim(-0.42, 1.42)
        axis.grid(axis="x", alpha=0.25)

    figure.savefig(DATA / "reference-cycles.png", dpi=160)
    plt.close(figure)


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
        plot_sensitivity()
