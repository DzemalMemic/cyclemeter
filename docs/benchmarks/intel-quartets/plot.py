#!/usr/bin/env python3
"""Plot the six Intel sessions for the two same-process Cyclemeter estimators."""

import csv
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parent
SESSIONS = range(1, 7)
CONFIGURATIONS = {
    ("fresh-cpu3", "arithmetic"): "Arithmetic · CPU 3, fresh",
    ("resident-cpu3", "arithmetic"): "Arithmetic · CPU 3, resident",
    ("resident-cpu0", "arithmetic"): "Arithmetic · CPU 0, resident",
    ("fresh-cpu3", "memory"): "Memory · CPU 3, fresh",
    ("resident-cpu3", "memory"): "Memory · CPU 3, resident",
    ("resident-cpu0", "memory"): "Memory · CPU 0, resident",
    ("resident-cpu0-b16", "memory"): "Memory · CPU 0, resident, batch 16",
}
ESTIMATORS = {"pooled": "Pooled ratio", "quartet median": "Quartet median"}
ESTIMATOR_COLORS = ("#526479", "#135e9e")
OUTCOMES = (
    ("DETECTED", "#176747", ""),
    ("INCONCLUSIVE · with interval", "#bfd3e6", ""),
    ("INCONCLUSIVE · no interval", "#edf0f4", "///"),
)
BACKGROUND = "#f8fafc"
INK = "#172b3e"
MUTED = "#425c70"
RULE = "#d8e2ea"


# Index each arm, workload, case, estimator and session exactly once. Require DETECTED rows to have
# a positive-control case and an interval. Check paired estimators share accepted attempts.
def load_sessions(path):
    with path.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    indexed = {(row["arm"], row["workload"], row["case"], row["estimator"], int(row["session"])): row
               for row in rows}
    expected = {(*configuration, case, estimator, session)
                for configuration in CONFIGURATIONS for case in ("AA", "positive")
                for estimator in ESTIMATORS for session in SESSIONS}
    if len(rows) != len(indexed) or indexed.keys() != expected:
        raise ValueError("Expected one row per configuration, control, estimator and session")
    for row in rows:
        has_interval = bool(row["width_pp"])
        if row["status"] == "DETECTED" and (row["case"] != "positive" or not has_interval):
            raise ValueError("A detection requires a positive-control interval")
        if row["status"] not in {"INCONCLUSIVE", "A/A OUTSIDE ZERO", "DETECTED"}:
            raise ValueError(f"Unknown benchmark verdict: {row['status']}")
    for arm, workload, case, estimator, session in indexed:
        if estimator != "pooled":
            continue
        pooled = indexed[arm, workload, case, estimator, session]
        quartets = indexed[arm, workload, case, "quartet median", session]
        if (pooled["pairs"], pooled["attempted"], bool(pooled["width_pp"])) != (
                quartets["pairs"], quartets["attempted"], bool(quartets["width_pp"])):
            raise ValueError("The two estimators must use the same accepted attempts")
    return indexed


# Writes the shared figure title and subtitle at the top-left of the canvas so both the precision
# and detection charts present a consistent header block.
def header(fig, title, subtitle):
    fig.text(0.05, 0.94, title, fontsize=21, fontweight="bold")
    fig.text(0.05, 0.89, subtitle, fontsize=10, color=MUTED)


# Configures the vertical axis for a per-configuration lane chart by applying the configuration
# labels, inverting the limits top-down and adding a light vertical grid used by both plots.
def rows_axis(ax):
    ax.set_yticks(range(len(CONFIGURATIONS)), tuple(CONFIGURATIONS.values()))
    ax.set_ylim(len(CONFIGURATIONS) - 0.5, -0.5)
    ax.tick_params(axis="y", length=0, pad=11)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=RULE, linewidth=0.6)


# Draws the Intel precision figure by plotting paired pooled and quartet-median interval widths per
# session on each configuration row, overlaying their medians and annotating how many of six
# sessions produced an interval.
def plot_precision(sessions):
    fig, ax = plt.subplots(figsize=(11.5, 5.3))
    fig.subplots_adjust(left=0.29, right=0.9, top=0.78, bottom=0.16)
    header(fig, "Intel cycle-change precision",
           "Core i7-7500U · Six 18 s sessions per configuration and control · Positive-control intervals")
    handles = [plt.Line2D([], [], marker=marker, linestyle="none", color=color, label=label)
               for marker, color, label in zip(("s", "o"), ESTIMATOR_COLORS, ESTIMATORS.values())]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.046, 0.865),
               frameon=False, ncol=2, fontsize=9)
    rows_axis(ax)
    ax.set_xlabel("Full corrected interval width (percentage points)")

    for index, configuration in enumerate(CONFIGURATIONS):
        widths = []
        for session in SESSIONS:
            pair = [sessions[(*configuration, "positive", estimator, session)]["width_pp"]
                    for estimator in ESTIMATORS]
            if not all(pair):
                continue
            previous, new = map(float, pair)
            widths.append((previous, new))
            lane = index - 0.24 + (session - 1) * 0.095
            ax.plot((previous, new), (lane, lane), color="#9baab8", linewidth=0.8, zorder=2)
            ax.scatter(previous, lane, color=ESTIMATOR_COLORS[0], marker="s", s=14, zorder=3)
            ax.scatter(new, lane, color=ESTIMATOR_COLORS[1], marker="o", s=13, zorder=3)
        label = f"{len(widths)}/6"
        if widths:
            medians = [median(values) for values in zip(*widths)]
            for value, color, marker in zip(medians, ESTIMATOR_COLORS, ("s", "o")):
                ax.scatter(value, index + 0.36, marker=marker, color=color, s=44,
                           edgecolor=BACKGROUND, linewidth=0.7, zorder=4)
        else:
            ax.text(0.02, index, "No interval", transform=ax.get_yaxis_transform(), va="center", color=MUTED)
        ax.text(1.02, index, label, transform=ax.get_yaxis_transform(), va="center", color=MUTED)
    ax.set_xlim(0, max(0.01, ax.dataLim.xmax * 1.1))
    fig.text(0.05, 0.036, "Small markers are paired session widths. Larger markers show each median. "
             "Counts show available intervals out of six.", fontsize=9, color=MUTED)
    fig.savefig(ROOT / "precision.png", dpi=150)
    plt.close(fig)


# Counts a method group as detected, inconclusive with interval and inconclusive without interval,
# using the embedded replay-containment check when scoring the A/A case rather than the DETECTED
# verdict.
def outcome_counts(rows, replay):
    intervals = [row for row in rows if row["width_pp"]]
    if replay:
        detected = sum(row["replay_0_01_detected"] == "True" and
                       float(row["lower_pct"]) <= 0.0 <= float(row["upper_pct"]) for row in intervals)
    else:
        detected = sum(row["status"] == "DETECTED" for row in intervals)
    return detected, len(intervals) - detected, len(rows) - len(intervals)


# Draws the detection figure as stacked horizontal bars of outcome counts for each configuration,
# side by side for the physical control and the A/A replay, with one lane per estimator and in-bar
# count labels.
def plot_detection(sessions):
    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(11.5, 5.55))
    fig.subplots_adjust(left=0.29, right=0.97, top=0.75, bottom=0.16, wspace=0.28)
    header(fig, "Intel cycle-change detection",
           "Core i7-7500U · Same measured A/B windows · Six 18 s sessions per configuration and control")
    handles = [Patch(facecolor=color, edgecolor=MUTED if hatch else color, hatch=hatch, label=label)
               for label, color, hatch in OUTCOMES]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.046, 0.865),
               frameon=False, ncol=3, fontsize=9)
    controls = (("positive", "Physical control · +0.01% work"), ("AA", "A/A replay · +0.01% cycles"))
    for ax, (case, title) in zip(axes, controls):
        rows_axis(ax)
        ax.set(title=title, xlim=(0, len(SESSIONS)), xticks=(0, 2, 4, 6), xlabel="Sessions")
        for index, configuration in enumerate(CONFIGURATIONS):
            for offset, estimator in zip((-0.18, 0.18), ESTIMATORS):
                group = [sessions[(*configuration, case, estimator, session)] for session in SESSIONS]
                left = 0
                counts = outcome_counts(group, replay=case == "AA")
                for state, (count, (_, color, hatch)) in enumerate(zip(counts, OUTCOMES)):
                    if count:
                        lane = index + offset
                        ax.barh(lane, count, left=left, height=0.3, color=color, hatch=hatch,
                                edgecolor=MUTED if hatch else color, linewidth=0.55)
                        ax.text(left + count / 2, lane, str(count), ha="center", va="center",
                                color="white" if state == 0 else INK, fontsize=8,
                                bbox=dict(facecolor=color, edgecolor="none", pad=0.25))
                    left += count
    fig.text(0.05, 0.037, "For each configuration, the upper bar is the pooled ratio and the lower bar "
             "is the quartet median.", fontsize=9, color=MUTED)
    fig.savefig(ROOT / "detection.png", dpi=150)
    plt.close(fig)


# Applies the shared Matplotlib styling, loads the validated session index and invokes both the
# precision and detection renderers so running the script rebuilds every Intel quartet figure.
def main():
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": INK,
        "axes.facecolor": BACKGROUND,
        "axes.edgecolor": RULE,
        "axes.labelcolor": MUTED,
        "axes.spines.left": False,
        "axes.spines.right": False,
        "axes.spines.top": False,
        "figure.facecolor": BACKGROUND,
        "xtick.color": MUTED,
        "ytick.color": INK,
    })
    sessions = load_sessions(ROOT / "sessions.csv")
    plot_precision(sessions)
    plot_detection(sessions)


if __name__ == "__main__":
    main()
