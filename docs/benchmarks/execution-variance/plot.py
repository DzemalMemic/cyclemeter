"""Draw the README figure from the verified session summary."""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
INK, MUTED, PALE = "#142d43", "#486078", "#e9eff4"
COLORS = {"control": "#657d95", "fixed": "#00796b"}


# Render the two-panel README figure from the summary CSV, drawing A/B width and exact-plus replay
# bars for each host and method using the shared control and fixed palette.
def main():
    with (ROOT / "results/summary.csv").open(newline="") as stream:
        rows = {(r["host"], r["method"]): r for r in csv.DictReader(stream)}

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.35))
    fig.subplots_adjust(left=0.235, right=0.942, top=0.68, bottom=0.18, wspace=0.42)
    fig.text(
        0.025,
        0.88,
        "Does a fixed sequence before capture help?",
        weight="bold",
        fontsize=17,
        color=INK,
    )
    fig.text(
        0.025,
        0.80,
        "Six sessions per workload   •   18 seconds per condition   •   Four hardware counters",
        fontsize=11,
        color=MUTED,
    )
    for ax, header, field, limit in zip(
        axes,
        ("A/B interval width · pp", "Exact +0.01% replay · hits"),
        ("ab_width_pp", "exact_plus"),
        (0.05, 6),
        strict=True,
    ):
        ax.set_title(header, loc="left", color=INK, fontsize=12, weight="bold", pad=8)
        ax.set(xlim=(0, limit), ylim=(4.15, -0.55))
        ax.axis("off")
        for host, label, offset in [
            ("intel", "Intel branch", 0),
            ("amd", "AMD memory", 2.55),
        ]:
            for i, method in enumerate(("control", "fixed")):
                y = offset + i
                value = float(rows[host, method][field])
                if ax is axes[0]:
                    ax.text(
                        -0.67 * limit,
                        y,
                        label if i == 0 else "",
                        ha="left",
                        va="center",
                        weight="bold",
                        color=INK,
                        fontsize=11,
                    )
                    ax.text(
                        -0.045 * limit,
                        y,
                        method.title(),
                        ha="right",
                        va="center",
                        color=COLORS[method],
                        fontsize=11,
                    )
                ax.barh(y, limit, height=0.62, color=PALE)
                ax.barh(y, value, height=0.62, color=COLORS[method])
                ax.text(
                    limit * 1.035,
                    y,
                    f"{value:.5f}" if field == "ab_width_pp" else f"{int(value)}/6",
                    va="center",
                    color=INK,
                    weight="bold",
                    fontsize=11,
                )
    fig.text(
        0.025,
        0.075,
        "Left   Median full interval in percentage points, lower is better.     Right   A/A replays detected, higher is better.",
        color=MUTED,
        fontsize=10.5,
    )
    fig.savefig(ROOT / "variance.png", dpi=160, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
