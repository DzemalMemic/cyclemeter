"""Rebuild wall-time charts for the Linux RDPMC and Apple M4 measurements."""

import csv
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
INK = "#172b3e"
GREEN = "#176747"
BLUE = "#345e87"


# Reads a CSV and groups its rows by the given key, validating that every expected label has exactly
# the requested set of round numbers so downstream medians have the full sample.
def groups(file, key, labels, rounds=11):
    with (ROOT / file).open(encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    if len(rows) != len(labels) * rounds:
        raise ValueError("Unexpected number of rounds")
    result = {label: [row for row in rows if row[key] == label] for label in labels}
    for label, group in result.items():
        if sorted(int(row["round"]) for row in group) != list(range(1, rounds + 1)):
            raise ValueError(f"Missing or duplicate round for {label}")
    return result


# Draws one horizontal median-latency panel with labeled bars, value annotations in nanoseconds and
# the styling shared by the Linux and M4 charts.
def panel(ax, title, rows, labels, metric, color):
    ax.set_title(title, color=INK, loc="left", size=14, weight="bold", pad=14)
    values = [median(float(r[metric]) for r in group) for group in rows.values()]
    bars = ax.barh(labels, values, color=color, height=0.56)
    ax.bar_label(bars, fmt="%.1f ns", padding=6, fontsize=11, color=INK)
    ax.set_xlim(0, max(values) * 1.32)
    ax.invert_yaxis()
    ax.spines[:].set_visible(False)
    ax.set_xticks([])
    ax.tick_params(axis="y", length=0, labelcolor=INK, labelsize=11, pad=8)
    ax.set_facecolor("#f8fafc")


# Builds the Linux RDPMC figure with per-host empty-pair bars by event count and per-host
# synthetic-tick latencies by sampling mode, enforcing pair accounting and matching workload
# checksums before plotting.
def linux_charts():
    fig, axes = plt.subplots(2, 2, figsize=(12.8, 7.4), facecolor="#f8fafc")
    fig.subplots_adjust(left=0.15, right=0.985, top=0.80, bottom=0.10, wspace=0.55, hspace=0.45)
    fig.text(0.035, 0.93, "Linux RDPMC  /  Cost per call", size=20, weight="bold", color=INK)
    fig.text(0.035, 0.875, "Empty pair, 15 rounds                                       Synthetic tick including work, 12 rounds", size=12, color=INK)
    for i, (host, name) in enumerate([("amd", "AMD Ryzen 5 3600XT"), ("intel", "Intel Core i7-7500U")]):
        with (ROOT / f"overhead-{host}.csv").open(encoding="utf-8") as source:
            rows = list(csv.DictReader(source))
        if len(rows) != 90 or any(int(r["valid"]) + int(r["discarded"]) != 302000 for r in rows):
            raise ValueError("Invalid pair accounting")
        ax = axes[i, 0]
        for version, color, offset in [("base", BLUE, -0.18), ("candidate", GREEN, 0.18)]:
            widths = []
            for event in ["1", "2", "4"]:
                group = [r for r in rows if r["events"] == event and r["version"] == version]
                if sorted(int(r["round"]) for r in group) != list(range(1, 16)):
                    raise ValueError("Incomplete overhead series")
                widths.append(median(float(r["pair_ns"]) for r in group))
            bars = ax.barh([v + offset for v in range(3)], widths, height=0.32, color=color)
            ax.bar_label(bars, fmt="%.1f", padding=4, fontsize=10, color=INK)
        ax.set_yticks(range(3), ["Cycles", "+ Instructions", "+ Branch events"])
        ax.set_xlim(0, 320)
        ax.invert_yaxis()
        ax.set_xticks([])
        ax.tick_params(axis="y", length=0, labelcolor=INK, labelsize=11, pad=8)
        ax.spines[:].set_visible(False)
        ax.set_facecolor("#f8fafc")
        ax.set_title(name, color=INK, loc="left", size=13, weight="bold", pad=12)
        modes = ["off", "full", "global", "local"]
        ticks = groups(f"runtime-{host}.csv", "mode", modes, 12)
        if len({r["checksum"] for group in ticks.values() for r in group}) != 1:
            raise ValueError("Workload checksums differ")
        panel(axes[i, 1], "Cycles and instructions", ticks,
              ["Off", "Every tick", "Global 1 in 100", "Region 1 in 100"], "ns", GREEN)
        axes[i, 1].set_xlim(0, 320)
    fig.text(0.035, 0.032, "Baseline 5555d6f", color=BLUE, weight="bold")
    fig.text(0.21, 0.032, "Updated runtime", color=GREEN, weight="bold")
    fig.text(0.46, 0.032, "Median wall time in ns   ·   Lower is better", color=INK)
    fig.savefig(ROOT / "linux.png", dpi=140)


# Run linux_charts with its Linux data checks, then validate M4 build groups, tick counts and
# checksums before plotting the M4 empty-pair and tick panels.
def main():
    linux_charts()
    builds = groups("m4.csv", "build", ["portable", "native", "lto"])
    ticks = groups("runtime-m4.csv", "mode", ["off", "full", "global", "local"])
    if len({r["checksum"] for rows in ticks.values() for r in rows}) != 1:
        raise ValueError("Workload checksums differ")
    for mode, rows in ticks.items():
        for row in rows:
            if int(row["measured"]) + int(row["skipped"]) != (0 if mode == "off" else 1000000):
                raise ValueError("Incomplete tick accounting")
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 4.1), facecolor="#f8fafc")
    fig.subplots_adjust(left=0.14, right=0.985, top=0.69, bottom=0.13, wspace=0.63)
    fig.text(0.035, 0.875, "Cyclemeter on Apple M4", size=20, weight="bold", color=INK)
    fig.text(0.035, 0.795, "Median of 11 Release runs   ·   Wall time only   ·   Lower is better", size=12, color=INK)
    panel(axes[0], "Empty BEGIN/END pair", builds, ["Portable", "Native", "Native + LTO"], "pair_ns", BLUE)
    panel(axes[1], "Synthetic tick, including work", ticks,
          ["Off", "Every tick", "Global 1 in 100", "Region 1 in 100"], "ns", GREEN)
    fig.text(0.035, 0.055, "The tick benchmark uses the native clock without LTO. Each tick runs 32 dependent integer steps.", color=INK, size=10)
    fig.savefig(ROOT / "m4.png", dpi=150)


if __name__ == "__main__":
    main()
