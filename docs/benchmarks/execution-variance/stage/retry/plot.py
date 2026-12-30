"""Plot coverage before and after the single retry in the busiest AMD session."""

import csv
from pathlib import Path

import matplotlib.pyplot as plt

root = Path(__file__).parent
with (root / "sessions.csv").open() as stream:
    rows = [
        r
        for r in csv.DictReader(stream)
        if r["work"] == "memory" and r["session"] == "6" and r["channel"] == "whole"
    ]

labels = {
    "aa": "A/A",
    "extra": "Extra",
    "positive": "Positive",
    "periodic": "Periodic",
    "reverse": "Reverse",
}
fig, ax = plt.subplots(figsize=(10, 5.2))
fig.subplots_adjust(left=0.21, right=0.95, bottom=0.19, top=0.8)
fig.text(0.04, 0.91, "AMD memory  /  Session 6", fontsize=17, weight="bold")
fig.text(
    0.04,
    0.845,
    "Valid processes per condition   •   Initial masks vs. one retry   •   Same 18-second captures",
    fontsize=11,
)
ax.axvline(90, ls="--", lw=1.4, color="#ad5200")
names = []
for i, row in enumerate(rows):
    arm = "Intact" if row["arm"] == "crossover" else "Split"
    names.append(f"{arm}  /  {labels[row['treatment']]}")
    start, end = [
        100 * int(row[k]) / int(row["attempts"]) for k in ("first_valid", "pairs")
    ]
    ax.plot([start, end], [i, i], color="#b0c2ce", lw=3)
    ax.plot(start, i, "o", color="#566282", ms=7)
    ax.plot(end, i, "o", color="#007367", ms=7)
    ax.text(77.8, i, f"{start:.1f}%", va="center", ha="right", color="#374567")
    ax.text(95, i, f"{end:.1f}%", va="center", ha="left", color="#00685d")
ax.set_yticks(range(len(rows)), names)
ax.set_ylim(len(rows) - 0.45, -0.55)
ax.set_xlim(73, 99)
ax.spines[:].set_visible(False)
ax.tick_params(length=0)
ax.set_xticks([])
fig.text(0.05, 0.11, "First attempt", color="#374567", weight="bold")
fig.text(0.24, 0.11, "After retry", color="#00685d", weight="bold")
fig.text(0.43, 0.11, "90% minimum coverage", color="#ad5200", weight="bold")
fig.text(
    0.05,
    0.045,
    "The split A/A control fell short. All split comparisons in this session remain INCONCLUSIVE.",
    fontsize=10,
)
fig.savefig(root / "coverage.png", dpi=125)
