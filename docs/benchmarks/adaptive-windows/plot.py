"""Rebuild the README figures from the published session and round data."""

import csv
from collections import defaultdict
from math import isclose
from pathlib import Path
from statistics import geometric_mean, median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
INK, MUTED, PALE = "#142d43", "#486078", "#e9eff4"
TEAL, BLUE, GRAY = "#00796b", "#3264b7", "#71859a"
plt.rcParams.update({"font.size": 11, "text.color": INK, "axes.titleweight": "bold"})


# Loads a CSV file relative to the script directory and returns its rows as a list of dictionaries
# so the plot functions can read published session tables without repeating open boilerplate.
def read(file):
    with (ROOT / file).open(newline="") as source:
        return list(csv.DictReader(source))


# Draws a titled multi-column figure where each column shows a horizontal bar per label over a
# shared scale. Missing values default to an Insufficient coverage note.
def panels(title, note, labels, columns, filename, *, gap_labels=None, wspace=0.31):
    height = 1.85 + len(labels) * 0.48
    fig, axes = plt.subplots(1, len(columns), figsize=(11, height))
    fig.subplots_adjust(
        left=0.235,
        right=0.924,
        wspace=wspace,
        top=1 - 1.25 / height,
        bottom=0.35 / height,
    )
    fig.text(0.025, 1 - 0.35 / height, title, fontsize=16, weight="bold")
    fig.text(0.025, 1 - 0.66 / height, note, fontsize=10.5, color=MUTED)
    for ax, (header, values, scale, colors, fmt) in zip(axes, columns):
        ax.set_title(header, loc="left", color=INK, fontsize=11)
        ax.set(xlim=(0, scale), ylim=(len(labels) - 0.5, -0.5))
        ax.axis("off")
        for i, (label, value) in enumerate(zip(labels, values, strict=True)):
            if ax is axes[0]:
                ax.text(
                    -0.045 * scale,
                    i,
                    label,
                    ha="right",
                    va="center",
                    weight="bold" if i == 0 else "normal",
                )
            if value is None:
                ax.text(
                    0,
                    i,
                    (gap_labels or {}).get((header, label), "Insufficient coverage"),
                    va="center",
                    color=MUTED,
                    fontsize=10,
                )
                continue
            ax.barh(i, scale, height=0.59, color=PALE)
            ax.barh(i, value, height=0.59, color=colors[i])
            ax.text(
                scale * 1.03,
                i,
                format(value, fmt),
                va="center",
                weight="bold",
                fontsize=10,
            )
    fig.savefig(ROOT / filename, dpi=150, facecolor="white")
    plt.close(fig)


# Builds the A/B window-length comparison image by counting DETECTED outcomes across 36 rounds for
# each window mode on the replay and hardware controls, then passes them to the shared panel
# renderer.
def windows():
    data = read("windows.csv")
    modes = ["adaptive", "1", "4", "12", "48", "public"]
    labels = [
        "Adaptive",
        "Fixed · 1 call",
        "Fixed · 4 calls",
        "Fixed · 12 calls",
        "Fixed · 48 calls",
        "Standard · 48 calls",
    ]
    colors = [TEAL] + [BLUE] * 4 + [GRAY]
    columns = []
    for case, field, title in [
        ("10000", "replay", "Replay · +0.01% cycles"),
        ("10001", "status", "Hardware · 1 extra step in 10000"),
    ]:
        hits = []
        for mode in modes:
            rows = [r for r in data if r["case"] == case and r["mode"] == mode]
            assert len(rows) == 36
            hits.append(sum(r[field] == "DETECTED" for r in rows))
        columns.append((title, hits, 36, colors, "d"))
    panels(
        "Cyclemeter  /  A/B window length",
        "Detections out of 36 per control. Light segments are INCONCLUSIVE. Each comparison had 18 seconds.",
        labels,
        columns,
        "windows.png",
    )


# Builds the synthetic-tick latency figure by taking the median p99.9 of twelve rounds for each
# recording mode on AMD and Intel, so readers can compare DeferredRecorder against the standard,
# prior and off variants.
def ticks():
    modes = ["candidate", "standard", "deferred", "off"]
    labels = ["DeferredRecorder", "Standard", "Prior prototype", "Recording off"]
    columns = []
    for host, cpu in [("amd", "AMD Ryzen 5 3600XT"), ("intel", "Intel Core i7-7500U")]:
        data = read(f"{host}-ticks.csv")
        values = []
        for mode in modes:
            rows = [r for r in data if r["mode"] == mode]
            assert len(rows) == 12
            values.append(median(float(r["p999_ns"]) for r in rows))
        columns.append((cpu, values, 320, [TEAL, BLUE, GRAY, GRAY], "g"))
    panels(
        "Synthetic tick  /  p99.9 latency in ns",
        "Median of 12 rounds, including workload and timer cost. Active recorders sampled cycles and instructions at 1 in 100.",
        labels,
        columns,
        "ticks.png",
    )


# Builds the six-tool summary by verifying per-method session counts and detection totals against
# the comparison row, recomputing the normalized width score from matched A/B widths, and plotting
# it beside hit counts.
def tools():
    names = ["cyclemeter", "ankerl", "google", "papi", "perf", "likwid"]
    summary = read("six-tools/comparison.csv")
    sessions = read("six-tools/sessions.csv")
    widths = defaultdict(dict)
    for row in sessions:
        if row["case"] == "0.01" and row["width_pp"]:
            key = row["host"], row["workload"], row["session"]
            widths[key][row["method"]] = float(row["width_pp"])
    shared = {k: v for k, v in widths.items() if all(m in v for m in names[:4])}
    assert len(shared) == 32
    scores = []
    for name, result in zip(names, summary, strict=True):
        rows = [r for r in sessions if r["method"] == name]
        assert len(rows) == 72
        for field, count in [("replay", "replay_hits"), ("status", "physical_hits")]:
            assert sum(r[field] == "DETECTED" for r in rows) == int(result[count])
        if not result["normalized_width"]:
            scores.append(None)
            continue
        groups = defaultdict(list)
        for (cpu, workload, _), values in shared.items():
            reference = median(values[m] for m in names[:4])
            groups[cpu, workload].append(values[name] / reference)
        assert len(groups) == 6
        score = geometric_mean(geometric_mean(group) for group in groups.values())
        assert isclose(score, float(result["normalized_width"]))
        scores.append(score)
    labels = [r["tool"] for r in summary]
    colors = [TEAL] + [BLUE] * 5
    columns = [("Relative width ↓", scores, 1.2, colors, ".3f")]
    for field, title in [
        ("replay_hits", "Replay hits / 36"),
        ("physical_hits", "Hardware hits / 36"),
    ]:
        columns.append((title, [int(r[field]) for r in summary], 36, colors, "d"))
    panels(
        "Six tools  /  standard Cyclemeter on AMD and Intel",
        "Width uses 32 matched A/B comparisons. Replay adds 0.01% cycles. Hardware adds 0.01% work.",
        labels,
        columns,
        "six-tools.png",
    )
    overview(names, labels, scores)


def overview(names, labels, scores):
    """Compare A/B precision with cycle repeatability in a separate QuickSort study."""
    spread = {
        (row["host"], row["tool"]): float(row["cycles_mad_pct"])
        for row in read("../quicksort/summary.csv")
        if row["tool"] != "clock" and row["status"] == "OK"
    }
    # On Intel, ankerl::nanobench measured reference cycles instead of core cycles.
    spread["intel", "ankerl"] = None
    columns = []
    intel_header = "Intel · cycle MAD (%)"
    for header, values, scale in [
        ("A/B width index", scores, 1.2),
        ("AMD · cycle MAD (%)", [spread["amd", name] for name in names], 1.6),
        (intel_header, [spread["intel", name] for name in names], 1.6),
    ]:
        lowest = min(value for value in values if value is not None)
        colors = [TEAL if value == lowest else BLUE for value in values]
        columns.append((header, values, scale, colors, ".4f"))
    panels(
        "A/B precision and QuickSort cycle stability",
        "Teal marks the lowest value in each column. MAD is the median absolute deviation relative to the median cycle count.",
        labels,
        columns,
        "../benchmark-overview.png",
        gap_labels={(intel_header, "ankerl::nanobench"): "Reference cycles"},
        wspace=0.48,
    )


if __name__ == "__main__":
    windows()
    ticks()
    tools()
