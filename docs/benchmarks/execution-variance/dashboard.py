"""Build the self-contained report from verified per-session measurements."""

import csv
from pathlib import Path
from statistics import median
from html import escape
from history_table import comparisons

ROOT = Path("results")
HOSTS = {"intel": "Intel · branch", "amd": "ASUS AMD · memory"}


# Load a named CSV from the results directory and return its rows as dictionaries so downstream
# builders can filter and aggregate per-session measurements.
def read(name):
    with (ROOT / name).open() as stream:
        return list(csv.DictReader(stream))


# Return the subset of rows whose string-valued fields match every keyword constraint, letting
# callers slice session records by host, mode or case without repeating comprehensions.
def subset(rows, **where):
    return [row for row in rows if all(row[k] == str(v) for k, v in where.items())]


# Format a float with the requested decimal places or render an em-dash placeholder when the value
# is missing, keeping table cells aligned for absent measurements.
def number(x, digits=5):
    return f"{x:.{digits}f}" if x is not None else "—"


# Return the median of a numeric column across the given rows or None when no row has a value, used
# to summarize six sessions into one representative number.
def typical(rows, key):
    values = [float(row[key]) for row in rows if row[key]]
    return median(values) if values else None


# Count how many rows carry the expected flag in the chosen status column, letting the report tally
# detections, replays and A/A outcomes across six sessions.
def hits(rows, key="status", flag="DETECTED"):
    return sum(row[key] == flag for row in rows)


# Format the percentage change relative to old. Show a dash for a missing value or a zero baseline.
# A new value of zero against a nonzero baseline gives -100.0%.
def change(new, old):
    if new is None or not old:
        return "—"
    return f"{100 * (new / old - 1):+.1f}%"


# Render a simple HTML table from a header list and row iterable with escaped cells, used throughout
# the report for every tabular block.
def table(head, rows):
    return (
        '<div class="scroll"><table><thead><tr>'
        + "".join("<th>" + escape(h) + "</th>" for h in head)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join("<td>" + escape(str(x)) + "</td>" for x in row) + "</tr>"
            for row in rows
        )
        + "</tbody></table></div>"
    )


# Plot control and fixed sign intervals by session on a shared axis. Dashed guides mark -0.01%,
# zero and +0.01%.
def graphic(rows, title):
    # Linear percentage axis shared by both arms within this panel.
    extent = (
        max(
            0.03,
            max(
                abs(float(r[k])) for r in rows for k in ("low_pct", "high_pct") if r[k]
            ),
        )
        * 1.08
    )

    # Map a percent value onto the SVG x coordinate within this panel so interval endpoints and the
    # median dot share the extent computed from the row data.
    def x(v):
        return 490 + 315 * v / extent

    parts = [
        f'<svg viewBox="0 0 1000 404" role="img" aria-label="{escape(title)}. Per-session sign intervals in percent">'
    ]
    for value in [-0.01, 0, 0.01]:
        px = x(value)
        stroke = "#728394" if value == 0 else "#becbce"
        parts.append(
            f'<path d="M {px} 30 V 393" stroke="{stroke}" stroke-dasharray="4,4"/><text x="{px}" y="21" text-anchor="middle">{value:+.2f}%</text>'
        )
    for n in range(1, 7):
        pos = 54 + (n - 1) * 59
        parts.append(f'<text x="14" y="{pos + 6}">Run {n}</text>')
        for i, color in enumerate(["#677c90", "#087968"]):
            r = next(
                a
                for a in rows
                if a["session"] == str(n) and (a["mode"] == "control") == (i == 0)
            )
            y = pos + i * 20 - 8
            label = "control" if i == 0 else "fixed"
            parts.append(f'<text fill="{color}" x="81" y="{y + 5}">{label}</text>')
            if r["median_pct"]:
                lo, mid, hi = [
                    x(float(r[k])) for k in ("low_pct", "median_pct", "high_pct")
                ]
                parts.append(
                    f'<line x1="{lo}" x2="{hi}" y1="{y}" y2="{y}" stroke="{color}" stroke-width="4" stroke-linecap="round"/><circle cx="{mid}" cy="{y}" r="6" fill="{color}" stroke="white"/>'
                )
            parts.append(
                f'<text x="835" y="{y + 5}" fill="{color}">{escape(r["status"])}</text>'
            )
    return '<div class="scroll">' + "".join(parts) + "</svg></div>"


# Assemble probe, cost and sample-loss tables per host and arm. Include medians for slots 6, 7 and
# 8 and the within-group 7/8 ratio, counts of slot 7 intervals above or below zero, and switch
# losses.
def probe_section(data):
    rows = read("probes.csv")
    summary = []
    full = []
    lost = []
    for host, title in HOSTS.items():
        for arm, label in [("probe", "One prelude"), ("control", "Placebo")]:
            target = subset(rows, host=host, arm=arm, contrast="target")
            assert len(target) == 6
            effects = [
                typical(subset(rows, host=host, arm=arm, contrast=k), "median_pct")
                for k in ("before", "target", "after", "target_over_after")
            ]
            positive = sum(
                r["low_pct"] != "" and float(r["low_pct"]) > 0 for r in target
            )
            negative = sum(
                r["high_pct"] != "" and float(r["high_pct"]) < 0 for r in target
            )
            summary.append(
                [
                    title,
                    label,
                    *[number(x, 4) for x in effects],
                    f"{positive}/6",
                    f"{negative}/6",
                ]
            )
            print(title, label, summary[-1][2:])
            for row in target:
                full.append(
                    [
                        title,
                        label,
                        row["session"],
                        *[
                            number(float(row[k]), 5) if row[k] else "—"
                            for k in ["low_pct", "median_pct", "high_pct"]
                        ],
                        row["processes"],
                        number(float(row["treated_lost_pct"]), 3),
                        number(float(row["untreated_lost_pct"]), 3),
                    ]
                )
        for arm, label in [
            ("control", "control"),
            ("fixed", "fixed"),
            ("probe", "One prelude"),
        ]:
            block = subset(data, host=host, mode=arm, case=10000)
            attempts = sum(int(r["attempts"]) for r in block)
            accepted = sum(int(r["pairs"]) for r in block)
            rejected = sum(int(r["discarded_by_switch"]) for r in block)
            lost.append(
                [
                    title,
                    label,
                    block[0]["calls"],
                    str(accepted) + "/" + str(attempts),
                    number(100 * accepted / attempts, 2),
                    number(100 * rejected / (768 * attempts), 3),
                    number(typical(block, "sd_pp")),
                    number(typical(block, "width_pp")),
                ]
            )
    html = """<section><h2>03 &nbsp; What happens after one fixed prelude?</h2>
<p>In a separate A/A run, every pair of consecutive groups contains one randomly assigned fixed prelude before window 7. It runs outside the measured block. Values show the subsequent cycle change in percent, relative to the same slot in the untreated group. The placebo uses identical assignments on control A/A captures without a prelude.</p>"""
    html += table(
        [
            "Host",
            "A/A arm",
            "6 · before",
            "7 · target",
            "8 · after",
            "7 / 8",
            "Above 0",
            "Below 0",
        ],
        summary,
    )
    html += "<p>Each entry is the median of the six session estimates. The last two columns count sessions whose corrected interval for slot 7 lies entirely above or below zero. The 7 / 8 column compares within-group ratios. A shift in a particular slot is distinct from the spread of A/B estimates.</p>"
    html += (
        "<details><summary>Slot 7 · corrected intervals by session and unavailable samples</summary>"
        + table(
            [
                "Host",
                "A/A arm",
                "Session",
                "Low %",
                "Median %",
                "High %",
                "Votes",
                "Assigned lost %",
                "Other lost %",
            ],
            full,
        )
        + "</details></section>"
    )
    html += "<section><h2>04 &nbsp; Cost and sample loss</h2><p>Checks count snapshots per process. The ring reads memory at these boundaries. Its single final verification read occurs after capture. All A/A attempts count toward the time budget. Switch loss is the fraction of attempted windows invalidated by the bracket checks alone. The valid vote share also includes all other eligibility rules. Width and SD are session medians in percentage points.</p>"
    return (
        html
        + table(
            [
                "Host",
                "A/A arm",
                "Checks per process",
                "Valid votes",
                "Valid %",
                "Switch loss %",
                "A/A SD",
                "A/A width",
            ],
            lost,
        )
        + "</section>"
    )


def replay_grid(data):
    """Descriptive sensitivity at larger shifts, using monotone interval transforms."""
    shifts = (0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05)
    rows = []
    for host, title in HOSTS.items():
        for mode in ("control", "fixed"):
            arm = subset(data, host=host, mode=mode, case=10000)
            lows = [
                float(r["low_pct"])
                for r in arm
                if r["low_pct"] and float(r["low_pct"]) <= 0 <= float(r["high_pct"])
            ]
            counts = [
                sum((100 + low) * (1 + x / 100) > 100 for low in lows) for x in shifts
            ]
            assert counts[0] == hits(arm, "replay", "True")
            rows.append([title, mode, *[f"{count}/6" for count in counts]])
    return (
        "<section><h2>How large a uniform shift cleared the interval?</h2>"
        "<p>The +0.01% column is the planned replay. The other columns are exploratory. Each positive factor preserves the rank order, so we scale the original A/A interval endpoints. A session without a valid interval containing zero cannot score a hit. These results only describe the recorded noise.</p>"
        + table(["Host", "Method", *[f"+{x:g}%" for x in shifts]], rows)
        + "</section>"
    )


# Build the stability section with CPI spread and adjacent CPI change bars plus a per-arm table of
# instruction and event medians, so readers can compare dispersion between control and fixed.
def dispersion_section(data):
    html = """<section><h2>How stable was the work per window?</h2>
<p>A/A uses identical inputs. Each bar is the median of six session spreads, computed as 100 × (P90 − P10) / median. Lower values mean a tighter middle 80%. CPI divides calibrated cycles by raw retired instructions. Adjacent changes use the absolute log ratio of non-overlapping neighboring calls, expressed as a relative percent. No diagnostic changes eligibility or the original verdict.</p>"""
    rows = []
    for host, title in HOSTS.items():
        arms = [
            subset(data, host=host, mode=m, case=10000) for m in ["control", "fixed"]
        ]
        html += "<h3>" + title + "</h3>"
        for key, description in [
            ("cpi_span_pct", "CPI spread"),
            ("paired_cpi_pct", "Typical adjacent CPI change"),
        ]:
            values = [typical(arm, key) for arm in arms]
            extent = max(max(values), 0.00001)
            html += (
                "<p><b>"
                + description
                + "</b> · "
                + change(values[1], values[0])
                + "</p>"
            )
            for name, val, color in zip(
                ["Control", "Fixed"], values, ["#677c90", "#087968"]
            ):
                html += f'<div class="bar"><span>{name}</span><div style="width:{100 * val / extent:.4f}%;background:{color};height:13px"></div><b>{val:.4f}%</b></div>'
        for name, arm in zip(["control", "fixed"], arms):
            rows.append(
                [
                    title,
                    name,
                    number(typical(arm, "instructions_median"), 0),
                    number(typical(arm, "instructions_at_median_pct"), 2),
                    number(typical(arm, "cpi_p10"), 4),
                    number(typical(arm, "cpi_median"), 4),
                    number(typical(arm, "cpi_p90"), 4),
                    number(typical(arm, "cycles_span_pct"), 4),
                    number(typical(arm, "branch_misses_median"), 0),
                    number(typical(arm, "cache_misses_median"), 0),
                ]
            )
    html += "<p>Each pair of bars starts at zero and uses its own scale. The table reports medians across sessions. “At median” counts exact matches to the within-session median instruction count, which can be zero for a fractional median. Generic cache events differ across processors.</p>"
    return (
        html
        + table(
            [
                "Host",
                "Method",
                "Instructions",
                "At median %",
                "CPI P10",
                "CPI P50",
                "CPI P90",
                "Cycle spread %",
                "Branch misses",
                "Cache misses",
            ],
            rows,
        )
        + "</section>"
    )


# Assemble the full HTML report and summary CSV from session and stress measurements plus the
# history comparison rows, invoking every subsection builder and writing both artefacts under the
# results directory.
def build():
    data = read("sessions.csv")
    stress = read("stress.csv")
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cyclemeter • Does a fixed instruction sequence reduce noise?</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1160px;font:16px/1.55 system-ui,sans-serif;color:#183047;background:#f2f5f7;padding:22px}
header,section{background:white;border:1px solid #d8e1e6;border-radius:16px;margin:15px 0;padding:26px}
header{background:#102c44;color:white}header small{letter-spacing:.15em;color:#74e1c7;font-weight:bold}
h1,h2,h3{line-height:1.16;margin:0 0 15px}h1{font-size:clamp(30px,5vw,48px);letter-spacing:-.045em;margin-top:10px}h3{margin-top:24px}
p{max-width:94ch}.scroll{overflow:auto}table{width:100%;font-size:14px;font-variant-numeric:tabular-nums;border-collapse:collapse}
td,th{white-space:nowrap;border-bottom:1px solid #dce5ed;padding:11px 9px;text-align:right}td:first-child,th:first-child{text-align:left}
th{background:#eef4f8;color:#34536a}tr:hover{background:#e9f7f4}summary{cursor:pointer;color:#076a61;font-weight:bold;margin:14px auto}
svg{width:100%;min-width:740px;display:block;background:#f8fafb;border-radius:10px}text{font:14px system-ui,sans-serif}
.highlights{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(290px,100%),1fr));gap:16px;margin:18px 0}
article{padding:18px;border-radius:12px;background:#f0f7f7}article strong{display:block;color:#065e58;font-size:32px}article p{font-size:14px;margin:8px 0 0}
.bar{display:grid;grid-template-columns:70px 1fr 90px;align-items:center;gap:10px;margin:5px 0;font-variant-numeric:tabular-nums}.bar b{text-align:right}.note{background:#fdf5e1;padding:12px;border-left:4px solid #d79626}
@media(max-width:650px){body{padding:6px}header,section{padding:15px}}
</style></head><body><header><small>CYCLEMETER &nbsp; / &nbsp; 26 DEC 2026</small>
<h1>Does a fixed instruction sequence reduce noise?</h1>
<p>Two CPUs · six fresh sessions each · 18 seconds per condition · four hardware events via RDPMC</p>
<p>Both arms track thread switches via the same perf ring. The fixed arm executes MFENCE, a register-only loop of 256 iterations and LFENCE before each measured window. The control omits that sequence. The time budget includes the prelude. Each schedule measures the same workload. Each valid process casts one vote. Every verdict uses the original cycle score and sign interval.</p></header>
"""
    probe_html = probe_section(data)
    page += """<section><h2>01 &nbsp; Detection</h2>
<p>The cards show the fixed sequence results. The target is six positive detections in six exact +0.01% replays, without an A/A flag, plus all six physical positive controls. The physical extra step changes the amount of work from 10000 to 10001 iterations. Its actual cost can differ from 0.01%.</p>"""
    summary = []
    precision = []
    order_rows = []
    positions = []
    controls = []
    details = []
    summary_csv = []
    responses = []
    changes = []
    for host, title in HOSTS.items():
        block = [row for row in subset(data, host=host) if row["mode"] != "probe"]
        modes = list(
            dict.fromkeys(r["mode"] for r in block if r["mode"] in ("control", "fixed"))
        )
        assert len(modes) == 2 and modes[0] == "control"
        for i, mode in enumerate(modes):
            aa = subset(block, mode=mode, case=10000)
            ab = subset(block, mode=mode, case=10001)
            positive = subset(block, mode="positive_" + mode)
            assert len(aa) == len(ab) == len(positive) == 6
            who = "control" if not i else "fixed"
            label = [title, who]
            replay = hits(aa, "replay", "True")
            negative = hits(aa, "negative", "True")
            outside = hits(aa, "status", "A/A OUTSIDE ZERO")
            width = typical(ab, "width_pp")
            null_width = typical(aa, "width_pp")
            deviation = typical(ab, "sd_pp")
            valid = typical(ab, "pairs")
            delta = typical(positive, "median_pct")
            if not i:
                base = (width, deviation, valid)
            summary.append(
                label
                + [
                    f"{val}/6"
                    for val in (outside, replay, negative, hits(ab), hits(positive))
                ]
            )
            precision.append(
                label
                + [
                    number(null_width),
                    number(width),
                    change(width, base[0]) if i else "—",
                    number(deviation),
                    number(valid, 1),
                    number(typical(ab, "lag_1"), 3),
                ]
            )
            if i:
                changes.append(
                    f"{title} · A/B width {change(width, base[0])}, SD {change(deviation, base[1])}, valid votes {change(valid, base[2])}."
                )
            controls.append(
                label
                + [
                    number(delta, 3),
                    number(typical(positive, "delta_branch_misses"), 2),
                    number(typical(positive, "delta_cache_misses"), 2),
                    hits(positive),
                ]
            )
            positions.append(
                label + [number(typical(aa, f"pair_{j}"), 4) for j in range(8)]
            )
            order_rows.append(
                label
                + [
                    number(typical(ab, k), digits)
                    for k, digits in [
                        ("median_pct", 5),
                        ("a_first", 5),
                        ("b_first", 5),
                        ("delta_instructions", 2),
                        ("delta_branch_misses", 3),
                        ("delta_cache_misses", 3),
                    ]
                ]
            )
            tests = subset(stress, host=host, mode=mode)
            phases = [typical(subset(tests, phase=p), "response_pct") for p in range(8)]
            responses.append(
                label
                + [
                    number(typical(subset(tests, phase="uniform"), "response_pct")),
                    number(min(phases)),
                    number(median(phases)),
                    number(max(phases)),
                ]
            )
            summary_csv.append(
                dict(
                    host=host,
                    method=who,
                    aa_flags=outside,
                    exact_plus=replay,
                    exact_minus=negative,
                    extra_step=hits(ab),
                    positive=hits(positive),
                    aa_width_pp=null_width,
                    aa_sd_pp=typical(aa, "sd_pp"),
                    calls=int(aa[0]["calls"]),
                    ab_width_pp=width,
                    ab_sd_pp=deviation,
                    cpi_span_pct=typical(aa, "cpi_span_pct"),
                    paired_cpi_pct=typical(aa, "paired_cpi_pct"),
                    instructions_median=typical(aa, "instructions_median"),
                    instructions_at_median_pct=typical(
                        aa, "instructions_at_median_pct"
                    ),
                    ab_attempts=sum(int(r["attempts"]) for r in ab),
                    ab_accepted=sum(int(r["pairs"]) for r in ab),
                    ab_median_pct=typical(ab, "median_pct"),
                    ab_valid=valid,
                    positive_change_pct=delta,
                    min_phase_pct=min(phases),
                    median_phase_pct=median(phases),
                    max_phase_pct=max(phases),
                )
            )
        details.append(
            "<section><h2>"
            + title
            + "</h2><p>Hardware extra step · B/A cycle change. Each line is one interval and its dot is the median. Dashed guides mark −0.01%, zero and +0.01%.</p>"
        )
        details.append(
            graphic(
                [r for r in block if r["mode"] in modes and r["case"] == "10001"], title
            )
        )
        for kind in ["A/A", "Extra step", "Physical control"]:
            rows = []
            for r in block:
                pos = r["mode"].startswith("positive_")
                if kind != (
                    "Physical control"
                    if pos
                    else ("A/A" if r["case"] == "10000" else "Extra step")
                ):
                    continue
                rows.append(
                    [
                        r["session"],
                        r["mode"].removeprefix("positive_"),
                        f"{r['pairs']}/{r['attempts']}",
                        number(float(r["elapsed_s"]), 3),
                        *(
                            number(float(r[k])) if r[k] else "—"
                            for k in ["low_pct", "median_pct", "high_pct"]
                        ),
                        r["status"],
                    ]
                )
            details.append(
                "<details><summary>"
                + kind
                + " · session data</summary>"
                + table(
                    [
                        "Session",
                        "Method",
                        "Valid",
                        "Time (s)",
                        "Low %",
                        "Median %",
                        "High %",
                        "Decision",
                    ],
                    rows,
                )
                + "</details>"
            )
        details.append("</section>")
    totals = [row for row in summary_csv if row["method"] == "fixed"]
    page += '<div class="highlights">'
    for row in totals:
        page += (
            f"<article><b>{HOSTS[row['host']]}</b>"
            f"<strong>{row['exact_plus']}/6</strong> exact +0.01% replays detected"
            f"<p>Extra iteration {row['extra_step']}/6 · Larger regression {row['positive']}/6 · "
            f"A/A flags {row['aa_flags']}/6</p></article>"
        )
    page += "</div>"
    if any(
        row["exact_plus"] < 6 or row["aa_flags"] or row["positive"] < 6
        for row in totals
    ):
        page += '<p class="note"><b>Keep the control.</b> The fixed sequence missed the planned target. Compare the exact replay column with the extra step below. The extra iteration has a variable cycle cost.</p>'
    page += table(
        [
            "Host",
            "Method",
            "A/A flags",
            "+0.01%",
            "−0.01%",
            "Extra step",
            "Physical control",
        ],
        summary,
    )
    page += """<p class="note">Exact replays scale the captured A/A ratios. We count a hit only if the A/A interval covers zero and the shifted interval excludes zero on the expected side. All INCONCLUSIVE results are preserved.</p></section>
<section><h2>02 &nbsp; How wide are the intervals?</h2><p>Values are medians across six sessions. Width is the full corrected interval in percentage points. SD is the spread of process estimates within a session in the same units. Lag 1 is the descriptive correlation between successive valid A/B process votes.</p>"""
    page += table(
        [
            "Host",
            "Method",
            "A/A width",
            "A/B width",
            "Δ width",
            "A/B SD",
            "Valid A/B",
            "Lag 1",
        ],
        precision,
    )
    page += "".join("<p>" + c + "</p>" for c in changes) + "</section>"
    page += replay_grid(data)
    page += dispersion_section(data)
    page += probe_html
    ring_rows = []
    for host, title in HOSTS.items():
        captures = [row for row in subset(data, host=host) if row["ring_switches"]]
        ring_rows.append(
            [
                title,
                sum(int(r["attempts"]) for r in captures),
                sum(int(r["ring_switches"]) for r in captures),
                max(int(r["max_switches"]) for r in captures),
            ]
        )
    page += "<section><h2>Ring integrity</h2><p>Includes all ring arms and attempts, including setup after enabling the event and gaps between brackets. A switch outside a bracket does not invalidate a measured window. The 64 KiB data area on each host can retain 4095 complete OUT/IN pairs. A malformed or lost record, a full buffer or a count mismatch stops collection before the process publishes its score.</p>"
    page += (
        table(
            ["Host", "Processes", "Verified OUT/IN pairs", "Peak pairs per process"],
            ring_rows,
        )
        + "</section>"
    )
    page += "<section><h2>Where does the order effect appear?</h2><p>Identical A/A calls, grouped solely by their time position. Each value is the median percent change of the second call relative to the first. Negative values indicate a faster second call. Each column is one pair of slots in a 16-window group.</p>"
    page += table(
        ["Host", "Method"] + [f"{2 * j + 1} → {2 * j + 2}" for j in range(8)],
        positions,
    )
    page += "<p>Both methods take readings before and after each group on Intel and before and after each quartet on AMD. A change invalidates all 16 or 4 windows, respectively. Per-window hardware checks remain enabled. No position is dropped on the basis of its speed.</p></section>"
    page += "<section><h2>Does order affect the measured cost?</h2><p>Hardware extra step. The first value uses the original score. A first and B first use the median of raw non-overlapping adjacent B/A ratios within each order, aggregated by process and then by session. These diagnostics can reflect warm-up, carryover or drift. They do not change the decision. The last three columns are mean B − A event counts per window, summarized by their session median.</p>"
    page += (
        table(
            [
                "Host",
                "Method",
                "Score %",
                "A first %",
                "B first %",
                "Δ instructions",
                "Δ branch misses",
                "Δ cache misses",
            ],
            order_rows,
        )
        + "</section>"
    )
    page += "<section><h2>05 &nbsp; Regression checks</h2><p>Both labels run 10000 iterations. On Intel the first 512 branch inputs change from alternating to pseudorandom. On AMD we evict 64 lines from the workload’s private memory before B. The event deltas are per-window counts. Preparation is charged to the time budget.</p>"
    page += table(
        [
            "Host",
            "Method",
            "Median cycles Δ %",
            "Δ branch misses",
            "Δ cache misses",
            "Hits of 6",
        ],
        controls,
    )
    page += "<h3>Intermittent cost</h3><p>We injected 0.08% into B in one group out of eight on A/A captures. Each phase uses a different starting group. The table shows the minimum, median and maximum across the eight phase medians in percent. This measures the response of the estimate, independently of detection. Uniform applies 0.01% to every B window.</p>"
    page += (
        table(
            ["Host", "Method", "Uniform %", "Minimum %", "Median %", "Maximum %"],
            responses,
        )
        + "</section>"
    )
    page += "".join(details)
    page += """<section><h2>Earlier experiments</h2>
<p>Each row compares a candidate with its own control. Values are full physical A/B interval widths in percentage points, followed by the relative change. A negative value indicates a narrower interval. Replays reuse existing measurements. The rows cannot be added together.</p>"""
    page += table(
        ["Within-study change", "Intel branch · pp", "AMD memory · pp"], comparisons()
    )
    page += """<p class="note">A tighter interval can hide a real problem. In an earlier intermittent regression replay on Intel, adjusting for miss counters reduced a +0.00979% response to +0.00117%. The current estimator keeps those events diagnostic.</p></section>"""
    page += """<section><h2>How to read this study</h2>
<p>Intel Core i7-7500U CPU 3 ran the branch test. AMD Ryzen 5 3600XT CPU 2 ran the 2 MiB pointer chase. Workload and processor change together. These measurements cannot separate their effects.</p>
<p>All arms use the same randomized starting labels, alternating and reversing after eight slots. A and B run in the same process. The single-prelude probe is a separate A/A experiment and has no role in the A/B verdict. Miss counters remain diagnostic.</p>
<p>Each session contains seven randomized captures. The budget includes mapping the buffer, opening the event and verifying the records. Each timed arm stops after the first attempt crossing 18 s. Rejected attempts count against the budget. At least 44 of 48 groups must have three complete quartets. At least 24 votes and 90% valid attempts are required for a session estimate.</p>
<p>The sign interval uses the original two-sided 0.05 / 504 correction. Each eligible process contributes one vote. Detection requires a positive lower bound. Results are descriptive and are never pooled to obtain a hit.</p></section></body></html>"""
    (ROOT / "variance.html").write_text(page)
    with (ROOT / "summary.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_csv[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary_csv)
    print(*changes, sep="\n")


if __name__ == "__main__":
    build()
