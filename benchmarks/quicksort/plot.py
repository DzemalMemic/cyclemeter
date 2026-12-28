"""Draw the six-session summaries and the first ten consecutive sorts."""

import csv
import sys
from pathlib import Path
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
from report import HOSTS, METRICS, METHODS, NAMES

COLORS = dict(
    zip(
        METHODS,
        ["#617689", "#057765", "#8D55A5", "#346BAD", "#CA6544", "#8B700F", "#A53262"],
    )
)
COLORS["prepared"] = "#007DAB"
COLORS["deferred"] = "#A44807"
COLORS["warm"] = "#586099"
COLORS["alternating"] = "#A3360D"
COLORS["shuffled"] = "#006E83"
COLORS["compact"] = "#6B4097"
COLORS["hybrid"] = "#AE3454"
COLORS.update(aligned="#006E83", reverse="#AD5206", combined="#AE3454")
LABELS = [
    "Latency (µs)",
    "Reported cycles (millions)",
    "Retired instructions (millions)",
]
SCALE = [1000, 1e6, 1e6]


# Opens the CSV named under root and returns its rows as a list of dictionaries so the plotting
# routines can iterate without repeating boilerplate.
def read(root, name):
    with (root / name).open() as stream:
        return list(csv.DictReader(stream))


# Builds the two-host, three-metric figure grid with shared styling, titles and host labels,
# returning the figure and axes for the caller to populate.
def layout(title, subtitle, method_count):
    fig, axes = plt.subplots(2, 3, figsize=(15, 11 if method_count > 9 else 8.6))
    fig.subplots_adjust(
        left=0.14, right=0.975, bottom=0.14, top=0.795, hspace=0.86, wspace=0.31
    )
    fig.text(0.035, 0.936, title, fontsize=22, weight="bold", color="#132F49")
    fig.text(0.035, 0.89, subtitle, fontsize=12, color="#425a71")
    for i, host in enumerate(HOSTS):
        fig.text(
            0.035,
            0.832 - i * 0.426,
            HOSTS[host],
            fontsize=13,
            weight="bold",
            color="#132F49",
        )
        for j, ax in enumerate(axes[i]):
            ax.set_title(LABELS[j], loc="right", fontsize=11, pad=9)
            ax.spines[:].set_visible(False)
            ax.tick_params(length=0, labelsize=9, colors="#243d54")
            ax.grid(color="#e7edf2", axis="y", zorder=0)
            ax.set_axisbelow(True)
    return fig, axes


# Draws horizontal bar charts of median metrics per tool per host from summary.csv and writes
# comparison.png, marking inconclusive tools with an asterisk.
def comparison(root):
    rows = read(root, "summary.csv")
    methods = list(dict.fromkeys(row["tool"] for row in rows))
    fig, axes = layout(
        "QuickSort  ·  10000 unsigned integers",
        "Median of six session medians per tool. The clock measures the sort body. PMU boundaries vary by tool.",
        len(methods),
    )
    for i, host in enumerate(HOSTS):
        by_tool = {r["tool"]: r for r in rows if r["host"] == host}
        for j, key in enumerate(METRICS):
            ax = axes[i, j]
            ax.set_yticks(
                range(len(methods)), [NAMES[m] if not j else "" for m in methods]
            )
            ax.set_ylim(len(methods) - 0.5, -0.5)
            ax.grid(False)
            ax.set_xticks([])
            vals = [float(by_tool[m][key] or 0) / SCALE[j] for m in methods]
            limit = max(vals)
            ax.set_xlim(0, limit * 1.45)
            for y, (m, v) in enumerate(zip(methods, vals)):
                if not v:
                    ax.text(0, y, "—", va="center")
                    continue
                ax.barh(y, v, height=0.54, color=COLORS[m])
                text = f"{v:.2f}" if j == 0 else f"{v:.7f}"
                if by_tool[m]["status"] != "OK":
                    text += "*"
                ax.text(v + limit * 0.025, y, text, va="center", fontsize=9)
    fig.text(
        0.035,
        0.04,
        "All paths use Cyclemeter core cycles. *  INCONCLUSIVE coverage."
        if "compact" in methods
        else "—  Clock only.  *  INCONCLUSIVE coverage.  ankerl used reference cycles on Intel and core cycles on AMD. Cyclemeter used core cycles.",
        fontsize=10,
        color="#425a71",
    )
    fig.savefig(root / "comparison.png", dpi=155)
    plt.close(fig)


# Plots the first ten consecutive sorts of session 1 as line charts per tool and marks rejected rows
# with a black X, saving first-ten.png.
def first_ten(root):
    rows = read(root, "first-ten.csv")
    methods = list(dict.fromkeys(row["tool"] for row in rows))
    fig, axes = layout(
        "QuickSort  ·  Ten consecutive sorts",
        "First measured process in session 1. Every sort starts with a copy of the same input. Missing events leave gaps.",
        len(methods),
    )
    for i, host in enumerate(HOSTS):
        for j, key in enumerate(METRICS):
            ax = axes[i, j]
            for m in methods:
                if j and m == "clock":
                    continue
                data = [r for r in rows if r["tool"] == m and r["host"] == host]
                assert [int(r["run"]) for r in data] == list(range(1, 11))
                values = [float(r[key] or "nan") / SCALE[j] for r in data]
                ax.plot(
                    range(1, 11),
                    values,
                    marker="o",
                    markersize=3.5,
                    lw=1.7,
                    color=COLORS[m],
                    label=NAMES[m],
                )
                for x, (r, y) in enumerate(zip(data, values), 1):
                    if r["status"] != "valid":
                        ax.scatter(x, y, s=80, marker="x", color="#121212", zorder=5)
            ax.set_xticks(range(1, 11))
            ax.yaxis.set_major_locator(MaxNLocator(5))
            ax.ticklabel_format(axis="y", style="plain", useOffset=False)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=4 if "hybrid" in methods else 6 if len(methods) > 9 else len(methods),
        fontsize=8 if len(methods) > 8 else 10,
        frameon=False,
        bbox_to_anchor=(0.5, 0.04),
    )
    fig.text(
        0.035,
        0.022,
        "×  Rejected row. Some readings overlap. All paths use Cyclemeter core cycles."
        if "compact" in methods
        else "×  Rejected row.  Some readings overlap.  ankerl used reference cycles on Intel and core cycles on AMD. Cyclemeter used core cycles.",
        fontsize=10,
        color="#425a71",
    )
    fig.savefig(root / "first-ten.png", dpi=155)
    plt.close(fig)


if __name__ == "__main__":
    comparison(Path(sys.argv[1]))
    first_ten(Path(sys.argv[1]))
