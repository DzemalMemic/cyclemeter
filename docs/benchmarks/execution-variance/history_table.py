from pathlib import Path
from csv import DictReader
from statistics import median

root = Path("history")


# Load the matching rows for a study and arm from the history directory and return the median A/B
# interval width in percentage points, tolerating alternate column names across files.
def widths(study, host, mode):
    with (root / (study + ".csv")).open() as f:
        rows = [
            r
            for r in DictReader(f)
            if r["host"] == host
            and r.get("workload", None)
            in (None, "branch" if host == "intel" else "memory")
            and (r.get("mode") or r.get("checks") or r.get("schedule")) == mode
            and r.get("case", "10001") == "10001"
        ]
    assert len(rows) == (6 if study == "events" else 1)
    return median(
        float(
            r.get("ab_width_pp")
            or r.get("median_ab_width_pp")
            or r.get("ab_width")
            or r["width_pp"]
        )
        for r in rows
    )


# Yield one row per earlier within-study change, pairing before and after arm names for each host
# and formatting both A/B widths with their relative change for the history table.
def comparisons():
    for label, name, before, after in [
        ("Quartet to adjacent pairs, replay", "adjacent", "1", "adjacent"),
        ("Per-window check to primed group", "locality", "adjacent", "primed"),
        ("Adjacent to conditioned", "state", "adjacent", "conditioned"),
        ("Adjacent to robust", "residual", "adjacent", "robust"),
        (
            "Layout to extended groups / aligned to huge page",
            "residual",
            ("layout", "aligned"),
            ("long", "huge"),
        ),
        (
            "Empty call to pilot-selected sequence",
            "preparation",
            "score",
            ("gap", "loop"),
        ),
        ("Calibrated score to local correction", "local", "score", "local"),
        ("Two to four events", "events", "two", "four"),
        ("Four events to miss adjustment, replay", "events", "four", "adjusted"),
        ("Mirrored to straight alternation", "order", "control", "straight"),
        ("Separate to shared usage checks", "shared", "control", "shared"),
        ("Usage checks to perf reads", "counter", "rusage", "perf"),
        ("Usage checks to perf ring", "ring", "rusage", "ring"),
    ]:
        line = [label]
        for i, h in enumerate(["intel", "amd"]):
            a, b = [
                widths(name, h, m[i] if isinstance(m, tuple) else m)
                for m in (before, after)
            ]
            line.append(f"{a:.5f} → {b:.5f} ({100 * (b / a - 1):+.1f}%)")
        yield line
