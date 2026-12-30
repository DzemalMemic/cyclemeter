"""Show the same physical change at two scopes, in percent of full A."""

import csv
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path(__file__).parent
with (ROOT / "sessions.csv").open() as stream:
    rows = list(csv.DictReader(stream))

fig, axes = plt.subplots(2, 3, figsize=(12, 6.8), sharey=True, sharex=True)
fig.subplots_adjust(
    top=0.80, bottom=0.16, left=0.15, right=0.96, wspace=0.14, hspace=0.20
)
fig.text(0.04, 0.935, "Can we see one extra step?", fontsize=20, weight="bold")
fig.text(
    0.04,
    0.88,
    "Six sessions per processor   /   18 seconds per condition   /   Split loop",
    fontsize=11,
)
for panels, (work, title) in zip(
    axes, (("branch", "Intel\nBranching"), ("memory", "AMD\nMemory"))
):
    panels[0].set_ylabel(
        title, rotation=0, ha="right", va="center", labelpad=16, weight="bold"
    )
    for ax, (case, label) in zip(
        panels,
        (
            ("extra", "One extra step in B"),
            ("periodic", "Eight extra every 8th group"),
            ("reverse", "One extra step in A"),
        ),
    ):
        if work == "branch":
            ax.set_title(label, pad=10, fontsize=11, weight="bold")
        ax.axvline(0, color="#64748b", lw=1)
        ax.set_yticks(range(1, 7))
        ax.set_ylim(6.65, 0.35)
        ax.spines[:].set_visible(False)
        ax.grid(axis="y", color="#e7edf4")
        ax.tick_params(length=0, labelsize=9)
        for row in rows:
            if (row["work"], row["arm"], row["treatment"]) != (work, "stage", case):
                continue
            if row["channel"] not in ("whole", "suffix"):
                continue
            local = row["channel"] == "suffix"
            y = int(row["session"]) + (0.14 if local else -0.14)
            color = "#007974" if local else "#455396"
            if not row["low_pct"]:
                if local:
                    continue
                ax.text(
                    0.98,
                    int(row["session"]),
                    "Below coverage",
                    ha="right",
                    va="center",
                    transform=ax.get_yaxis_transform(),
                    color="#64748b",
                    fontsize=8,
                )
                continue
            lo, mid, hi = (
                float(row[key]) for key in ("low_pct", "median_pct", "high_pct")
            )
            ax.plot([lo, hi], [y, y], color=color, lw=1.8)
            ax.plot(
                mid,
                y,
                "o",
                ms=4.5,
                color=color,
                markerfacecolor=color if row["status"] == "DETECTED" else "white",
            )
fig.text(0.04, 0.072, "Whole window", color="#455396", weight="bold")
fig.text(0.185, 0.072, "Final steps", color="#007974", weight="bold")
fig.text(
    0.30,
    0.072,
    "B − A as % of full A   •   filled = detected in expected direction   •   open = inconclusive",
    fontsize=10,
)
fig.text(
    0.04,
    0.027,
    "Each line is a corrected median interval. A local change cannot establish a whole-window regression.",
    fontsize=9,
)
fig.savefig(ROOT / "intervals.png", dpi=150)
