#!/usr/bin/env python3
"""Plot interval widths and positive-control outcomes for the six-tool campaign."""

import argparse
from collections import defaultdict
import csv
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parent
HOSTS = {"amd": "AMD Ryzen 5 3600XT", "intel": "Intel Core i7-7500U"}
WORKLOADS = {"arithmetic": "Arithmetic", "branch": "Branching", "memory": "Memory"}
METHODS = {
    "cyclemeter": "Cyclemeter RDPMC",
    "ankerl": "ankerl::nanobench",
    "google": "Google Benchmark",
    "papi": "PAPI",
    "perf": "perf stat",
    "likwid": "LIKWID Marker API",
}
SESSIONS = 6
BACKGROUND = "#f8fafc"
INK = "#172b3e"
MUTED = "#425c70"
RULE = "#d8e2ea"
PALETTE = ("#176747", "#c9d9e7", "#e8edf1")
OUTCOME_LABELS = ("DETECTED", "INCONCLUSIVE · with interval", "INCONCLUSIVE · no interval")


# Loads positive-control sessions from the CSV, groups them by host, workload and method and
# validates that every expected group has sessions 1 through 6 exactly once, legal statuses and an interval
# on every DETECTED row.
def load_positive_sessions(path):
    groups = defaultdict(list)
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            if row["case"] == "0.01":
                groups[row["host"], row["workload"], row["method"]].append(row)
    expected = {(h, w, m) for h in HOSTS for w in WORKLOADS for m in METHODS}
    if groups.keys() != expected:
        raise ValueError("Benchmark CSV is missing a positive-control group")
    for key, rows in groups.items():
        if sorted(int(row["session"]) for row in rows) != list(range(1, SESSIONS + 1)):
            raise ValueError(f"Missing or duplicate positive-control session in {key}")
        for row in rows:
            if row["status"] not in ("DETECTED", "INCONCLUSIVE"):
                raise ValueError(f"Invalid status in {key}: {row['status']}")
            if row["status"] == "DETECTED" and not row["width_pp"]:
                raise ValueError(f"DETECTED row without an interval in {key}")
    return groups


# Returns the list of interval widths in percentage points for rows that have a value, dropping
# entries without an interval so medians and counts can be computed cleanly.
def interval_widths(rows):
    return [float(row["width_pp"]) for row in rows if row["width_pp"]]


# Returns the per-group tally of DETECTED, inconclusive with interval and inconclusive without
# interval, derived from the status column and the number of rows carrying a width.
def outcome_counts(rows):
    detected = sum(row["status"] == "DETECTED" for row in rows)
    with_interval = len(interval_widths(rows))
    return detected, with_interval - detected, len(rows) - with_interval


# Creates the shared two-row three-column figure used by both six-tool plots, writing the header,
# placing the host label above each row and preparing the method rows and gridlines on each axis.
def frame(title, subtitle, top=0.765):
    fig, axes = plt.subplots(2, 3, figsize=(12.8, 7.85), sharey=True)
    fig.subplots_adjust(left=0.19, right=0.96, top=top, bottom=0.13, hspace=0.63, wspace=0.24)
    fig.text(0.055, 0.936, title, fontsize=23, fontweight="bold", color=INK)
    fig.text(0.055, 0.885, subtitle, color=MUTED, fontsize=11)
    for i, (host, model) in enumerate(HOSTS.items()):
        band = axes[i, 0].get_position()
        fig.text(0.055, band.y1 + 0.06, model, fontsize=15, fontweight="bold", color=INK)
        for j, (workload, label) in enumerate(WORKLOADS.items()):
            ax = axes[i, j]
            ax.set_title(label, loc="left", fontweight="bold", pad=9)
            ax.set_ylim(len(METHODS) - 0.45, -0.55)
            ax.set_yticks(range(len(METHODS)), tuple(METHODS.values()))
            ax.tick_params(axis="y", length=0, labelleft=j == 0)
            ax.set_axisbelow(True)
            ax.grid(axis="x", color=RULE)
    return fig, axes


# Plots median positive-control interval widths on a log x-axis per host and workload, highlighting
# Cyclemeter and labeling each point with the number of sessions out of six that produced an
# interval.
def plot_precision(groups, output):
    fig, axes = frame(
        "Cycle-change precision on AMD and Intel",
        "+0.01% nominal work  ·  18 s per tool, workload and control  ·  Six sessions per group",
    )
    for i, host in enumerate(HOSTS):
        for j, workload in enumerate(WORKLOADS):
            ax = axes[i, j]
            ax.set_xscale("log")
            ax.set_xlim(0.009, 5)
            ax.set_xticks((0.01, 0.1, 1), ("0.01", "0.1", "1"))
            ax.set_xticks([], minor=True)
            if i == 1:
                ax.set_xlabel("Median full interval width (pp)")
            for k, method in enumerate(METHODS):
                widths = interval_widths(groups[host, workload, method])
                if not widths:
                    ax.text(0.04, k, "—  0/6", transform=ax.get_yaxis_transform(),
                            va="center", color=MUTED, fontsize=9)
                    continue
                point = median(widths)
                color = "#155b9a" if method == "cyclemeter" else "#495f72"
                ax.scatter(point, k, color=color, s=37, zorder=3)
                ax.annotate(f"{len(widths)}/6", xy=(point, k), xytext=(7, 0),
                            textcoords="offset points", va="center", color=color, fontsize=9)
    fig.text(0.055, 0.047,
             "Narrower is more precise. Labels show sessions with a valid interval. A dash means no interval was available.",
             color=MUTED, fontsize=10)
    fig.savefig(output / "precision.png", dpi=150)
    plt.close(fig)


# Plots stacked positive-control outcome counts per tool on each host and workload, with a legend
# for the three states and in-bar count labels, so readers can see detections and inconclusive
# breakdowns.
def plot_detection(groups, output):
    fig, axes = frame(
        "Detection outcomes on AMD and Intel",
        "+0.01% nominal work  ·  18 s per tool, workload and control  ·  Six sessions per group",
        top=0.722,
    )
    hatches = (None, None, "///")
    handles = [
        Patch(facecolor=color, edgecolor="#73889a" if hatch else color, hatch=hatch, label=label)
        for color, hatch, label in zip(PALETTE, hatches, OUTCOME_LABELS)
    ]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.05, 0.872),
               frameon=False, ncol=3, fontsize=10)
    for i, host in enumerate(HOSTS):
        for j, workload in enumerate(WORKLOADS):
            ax = axes[i, j]
            ax.set_xlim(0, SESSIONS)
            ax.set_xticks((0, 2, 4, 6))
            if i == 1:
                ax.set_xlabel("Positive-control sessions")
            for k, method in enumerate(METHODS):
                offset = 0
                for state, count in enumerate(outcome_counts(groups[host, workload, method])):
                    if count:
                        color = PALETTE[state]
                        ax.barh(k, count, left=offset, height=0.68, color=color, hatch=hatches[state],
                                edgecolor="#73889a" if hatches[state] else color, linewidth=0.6)
                        ax.text(offset + count / 2, k, str(count), ha="center", va="center",
                                fontsize=9, fontweight="bold", color="white" if state == 0 else INK,
                                bbox=dict(facecolor=color, edgecolor="none", pad=0.55))
                    offset += count
    fig.text(0.055, 0.047,
             "DETECTED requires a corrected lower bound above zero. Both other outcomes retain INCONCLUSIVE.",
             color=MUTED, fontsize=10)
    fig.savefig(output / "detection.png", dpi=150)
    plt.close(fig)


# Entry point that applies the shared Matplotlib style, resolves the data directory from the command
# line, loads and validates the positive-control groups and renders both the precision and detection
# PNGs.
def main():
    plt.rcParams.update({
        "figure.facecolor": BACKGROUND,
        "axes.facecolor": BACKGROUND,
        "axes.spines.left": False,
        "axes.spines.right": False,
        "axes.spines.top": False,
        "axes.edgecolor": RULE,
        "axes.labelcolor": MUTED,
        "text.color": INK,
        "xtick.color": MUTED,
        "ytick.color": INK,
        "font.family": "DejaVu Sans",
        "font.size": 11,
    })
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT, help="Directory containing sessions.csv")
    output = parser.parse_args().directory
    groups = load_positive_sessions(output / "sessions.csv")
    plot_precision(groups, output)
    plot_detection(groups, output)


if __name__ == "__main__":
    main()
