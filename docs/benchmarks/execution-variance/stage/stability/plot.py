"""Plot physical one-step intervals from each independent capture."""

import csv
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, MaxNLocator

root = Path(__file__).parent
with (root / "sessions.csv").open() as stream:
    rows = {
        (r["work"], r["arm"], r["channel"], int(r["session"])): r
        for r in csv.DictReader(stream)
        if r["treatment"] == "extra"
    }
colors = {"whole": "#53688A", "stability": "#007764"}
fig, axes = plt.subplots(2, 2, figsize=(11.4, 6.7), sharex="row", sharey=True)
fig.subplots_adjust(
    left=0.090, right=0.966, top=0.785, bottom=0.12, hspace=0.52, wspace=0.17
)
fig.text(
    0.04,
    0.93,
    "What does one extra iteration cost?",
    fontsize=18,
    weight="bold",
    color="#142D4B",
)
fig.text(
    0.04,
    0.885,
    "10000 vs 10001 steps  ·  18 seconds per condition  ·  Each line is one session interval",
    color="#455B75",
    fontsize=11,
)
for i, (work, label) in enumerate(
    [("branch", "Intel branching"), ("memory", "AMD memory")]
):
    for j, (arm, title) in enumerate(
        [("crossover", "mirrored"), ("alternate", "alternating")]
    ):
        ax = axes[i, j]
        ax.set_title(
            f"{label}  /  {title}",
            loc="left",
            color="#172C44",
            fontsize=12,
            weight="bold",
            pad=9,
        )
        ax.set_axisbelow(True)
        ax.grid(axis="x", color="#E4EAF0")
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=6, colors="#415774")
        ax.axvline(0, color="#142D4B", lw=1.1)
        ax.axvline(0.01, color="#B35B18", lw=1.6, ls="--")
        for n in range(1, 7):
            for channel, dy in (("whole", -0.15), ("stability", 0.15)):
                r = rows[work, arm, channel, n]
                y = n + dy
                color = colors[channel]
                if not r["low_pct"]:
                    ax.text(
                        0.01,
                        y,
                        "interval withheld",
                        transform=ax.get_yaxis_transform(),
                        va="center",
                        fontsize=8,
                        color=color,
                    )
                    continue
                lo, mid, hi = (
                    float(r[k]) for k in ("low_pct", "median_pct", "high_pct")
                )
                ax.plot([lo, hi], [y, y], color=color, lw=1.6)
                ax.plot(
                    mid,
                    y,
                    marker="o",
                    markeredgecolor=color,
                    markerfacecolor=color if r["status"] == "DETECTED" else "white",
                    ms=5,
                )
        ax.set_yticks(range(1, 7), labels=[f"S{n}" for n in range(1, 7)])
        ax.set_ylim(6.55, 0.45)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
        ax.xaxis.set_major_formatter(
            FuncFormatter(lambda v, _: f"{v:.3f}%" if abs(v) > 1e-10 else "0")
        )
fig.legend(
    handles=[
        Line2D([], [], color=color, marker="o", mfc="white", label=label)
        for color, label in zip(colors.values(), ("Primary", "Stability diagnostic"))
    ]
    + [
        Line2D([], [], color="#B35B18", ls="--", label="+0.01% cycles"),
    ],
    loc="upper left",
    bbox_to_anchor=(0.03, 0.055),
    ncol=3,
    frameon=False,
    fontsize=10,
)
fig.text(
    0.965,
    0.023,
    "Change in B cycles relative to A",
    ha="right",
    color="#415774",
    fontsize=10,
)
fig.savefig(root / "intervals.png", dpi=160)
