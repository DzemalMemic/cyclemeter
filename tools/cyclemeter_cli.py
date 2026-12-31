#!/usr/bin/env python3
"""Diagnose Cyclemeter measurements, compare two commands, and view saved runs."""

import argparse
import datetime
import html
import json
import math
import os
from pathlib import Path
import shlex
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if (HERE / "cyclemeter_tools").is_dir():
    sys.path.insert(0, str(HERE / "cyclemeter_tools"))

from compare_reports import (classify_interval, load_report, measurement_settings, median_interval,
                             paired_changes, parse_arguments, unique_json_object)
from sampling_plan import optimize
from run_pairs import collect_pair, cpu_snapshot, host_info, noise_summary, resolve_cpu

STAGES = (12, 24, 48, 96)
LABELS = {0: "OK", 1: "REGRESSION", 2: "NOT COMPARABLE", 3: "INCONCLUSIVE"}


# Returns the growth checkpoint sizes from STAGES that fit within the requested maximum pair count,
# giving the compare phase its progressive stopping points.
def checkpoints(max_pairs):
    return tuple(size for size in STAGES if size <= max_pairs)


def noise_flags(noise, preflight=False):
    """Diagnostic thresholds only. Never filter measured pairs using these flags."""
    flags = []
    if preflight and noise.get("cpu_busy_percent") is not None and noise["cpu_busy_percent"] >= 10:
        flags.append("busy CPU")
    if noise.get("smt_busy_percent") is not None and noise["smt_busy_percent"] >= 10:
        flags.append("busy SMT sibling")
    if noise.get("frequency_change_percent") is not None and noise["frequency_change_percent"] >= 5:
        flags.append("frequency movement")
    return flags


def detection_floor(values, comparisons):
    """Excess in percentage points for 80% empirical sign-test power in both directions."""
    n = len(values)
    if n < 12 or not all(map(math.isfinite, values)) or min(values) == max(values):
        return None
    try:
        # Index of the lower endpoint, i.e. how many nonpositive changes we can tolerate.
        misses = median_interval(list(range(n)), comparisons)[0]
    except ValueError:
        return None
    # Under independent draws from A/A, i of n support points can miss the
    # threshold. Find the most misses compatible with 80% rejection probability.
    lo, hi = 0, n
    while hi - lo > 1:
        i = (lo + hi) // 2
        probability = math.fsum(math.exp(math.lgamma(n + 1) - math.lgamma(k + 1)
                                         - math.lgamma(n - k + 1) + k * math.log(i / n)
                                         + (n - k) * math.log1p(-i / n))
                                for k in range(misses + 1))
        if probability >= 0.8:
            lo = i
        else:
            hi = i
    ordered = sorted(values)
    boundary = max(-ordered[lo], ordered[-1 - lo])
    return boundary if boundary > 0 else None


def directional_sensitivity(low, high):
    """Uniform multiplicative shifts that put an observed A/A endpoint at zero."""
    if not (math.isfinite(low) and math.isfinite(high) and -100 < low < 0 < high):
        return None
    return -100 * low / (100 + low), 100 * (high / (100 + high))


def tail_value(region, field="latency_ns"):
    """At least ten observations in the top 0.1%, per process, before pairing."""
    distribution = region.get(field, {})
    count = distribution.get("samples")
    value = distribution.get("p999")
    if (type(region.get("operations_per_sample")) is int and region["operations_per_sample"] == 1
            and type(count) is int and count >= 10000
            and distribution.get("percentiles_exact") is True
            and type(value) in (int, float) and math.isfinite(value) and value > 0):
        return value
    return None


def add_tail_changes(changes, observations):
    """Reserve both comparisons even when one tail cannot support a verdict."""
    missing = []
    regions = sorted({name for name, metric in changes if metric == "cycles"})
    for name in regions:
        for metric in ("p999", "all_p999"):
            values = [run.get(name, {}).get(metric) for run in observations]
            if not values or None in values:
                missing.append(f"{name} · {metric} INCONCLUSIVE. Need 10000 exact single-operation "
                               "latencies and a positive p99.9 in every process.")
                continue
            shifts = [100 * ((b - a) / a) for a, b in zip(values[::2], values[1::2])]
            if not all(map(math.isfinite, shifts)):
                raise ValueError(f"invalid {metric} change")
            changes[name, metric] = shifts
    return missing


def ipc(region):
    events = region.get("events", {})
    eligible = region.get("counter_eligible_samples")
    if type(eligible) is not int or eligible <= 0:
        return None
    means = []
    for key in ("instructions", "cycles"):
        event = region.get("cycles", {}) if key == "cycles" else events.get(key, {})
        value = event.get("mean")
        if (type(event.get("samples")) is not int or event["samples"] != eligible
                or type(value) not in (float, int) or not math.isfinite(value) or value < 0):
            return None
        means.append(value)
    ratio = means[0] / means[1] if means[1] else None
    return ratio if ratio is not None and math.isfinite(ratio) else None


def observe_region(region):
    return dict(miss_rates(region), ipc=ipc(region), p999=tail_value(region),
                all_p999=tail_value(region, "all_latency_ns"))


def miss_rates(region):
    """Only matched, fully covered event populations have meaningful ratios."""
    events = region.get("events", {})
    eligible = region.get("counter_eligible_samples", 0)
    rates = {}
    for metric, base in (("branch_misses", "branches"), ("cache_misses", "cache_references")):
        misses = events.get(metric, {})
        references = events.get(base, {})
        if not eligible or misses.get("samples") != eligible or references.get("samples") != eligible:
            continue
        numerator = misses.get("mean")
        denominator = references.get("mean")
        if (isinstance(numerator, (float, int)) and isinstance(denominator, (float, int))
                and 0 <= numerator <= denominator and denominator > 0 and math.isfinite(denominator)):
            rates[metric] = 100 * (numerator / denominator)
    return rates


# Formats paired before/after median branch and cache miss rates for each region so the operator can
# see event-level shifts alongside the headline comparison.
def miss_diagnostics(observations, regions):
    notes = []
    for name in sorted(regions):
        ratios = [report.get(name, {}).get("ipc") for report in observations]
        if ratios and None not in ratios:
            delta = statistics.median(b - a for a, b in zip(ratios[::2], ratios[1::2]))
            notes.append(f"{name} · IPC {statistics.median(ratios[::2]):.4g} to "
                         f"{statistics.median(ratios[1::2]):.4g} (paired median {delta:+.4g}). "
                         "Event shifts are diagnostic and do not adjust cycles.")
        for metric in ("branch_misses", "cache_misses"):
            rates = [report.get(name, {}).get(metric) for report in observations]
            if not rates or None in rates:
                continue
            before, after = rates[::2], rates[1::2]
            delta = statistics.median(b - a for a, b in zip(before, after))
            notes.append(f"{name} · {metric} median rate {statistics.median(before):.4f}% to "
                         f"{statistics.median(after):.4f}% (paired median {delta:+.4f} pp)")
    return notes


# Classifies a single result row as OK, regression, or inconclusive, honouring the cycles precision
# cap and the A/A two-sided calibration window.
def row_status(row, precision, calibration=False):
    if (precision is not None and row["metric"] == "cycles"
            and (not math.isfinite(row["median"])
                 or max(row["median"] - row["low"], row["high"] - row["median"]) > precision)):
        return 3
    if calibration:
        return 0 if -row["limit"] <= row["low"] <= 0 <= row["high"] <= row["limit"] else 3
    return classify_interval(row["low"], row["high"], row["limit"])[1]


# Aggregates row statuses into a single phase verdict, preferring a regression over an inconclusive
# outcome, and returning inconclusive when no rows were produced.
def verdict(rows, precision=None, calibration=False):
    statuses = {row_status(row, precision, calibration) for row in rows}
    return 1 if 1 in statuses else 3 if 3 in statuses or not rows else 0


def write_report(path, summaries):
    """Write a standalone report with expandable runs and interval charts."""
    sections = []
    extents = (abs(row[key]) for summary in summaries for row in summary["rows"]
               for key in ("low", "median", "high", "limit") if math.isfinite(row[key]))
    scale = max(0.01, max(extents, default=0))
    for index, summary in enumerate(summaries):
        heading = html.escape(str(summary["started"]))
        status = LABELS[summary["status"]]
        phase = html.escape(str(summary.get("phase", "A/B")))
        rows = summary["rows"]
        problems = "".join(f'<li>{html.escape(str(item))}</li>' for item in summary["problems"])
        cells = []
        for row in rows:
            low, median, high, limit = (row[key] for key in ("low", "median", "high", "limit"))
            chart = "Interval extends beyond the chart"
            if all(math.isfinite(value) for value in (low, median, high, limit)):
                left, center, right, threshold = (50 + 50 * (value / scale)
                                                   for value in (low, median, high, limit))
                lower_limit = (f'<i class="limit" style="left:{100 - threshold:.6f}%"></i>'
                               if phase == "A/A" else "")
                chart = (f'<div class="chart" title="Interval from {low:+.4f}% to {high:+.4f}%">'
                         f'<i class="interval" style="left:{left:.6f}%;width:{right-left:.6f}%"></i>'
                         f'<i class="median" style="left:{center:.6f}%"></i>'
                         f'<i class="limit" style="left:{threshold:.6f}%"></i>{lower_limit}</div>')
            region = html.escape(str(row["region"]))
            metric = html.escape(str(row["metric"]))
            label = LABELS[row_status(row, summary.get("precision_pct"), phase == "A/A")]
            cells.append(f'<tr><th scope="row">{region}</th><td>{metric}</td>'
                         f'<td>{median:+.4f}%</td><td>[{low:+.4f}%, {high:+.4f}%]</td>'
                         f'<td>{limit:+.4f}%</td><td>{label}</td><td>{chart}</td></tr>')
        notes = "".join(f"<li>{html.escape(str(text))}</li>" for text in summary.get("diagnostics", []))
        pairs = int(summary["pairs"])
        sections.append(f'<details{" open" if index == len(summaries) - 1 else ""}><summary>'
                        f'{heading} · {phase} · {pairs} pairs · {status}</summary><ul>{problems}{notes}</ul>'
                        '<div class="table"><table><thead><tr><th>Region</th><th>Metric</th><th>Median</th>'
                        '<th>Confidence interval</th><th>Limit</th><th>Result</th><th>Interval plot</th>'
                        f'</tr></thead><tbody>{"".join(cells)}</tbody></table></div>'
                        f'<p>Plot range −{scale:.4g}% to +{scale:.4g}%. Dashed lines mark the limits.</p></details>')
    with path.open("x", encoding="utf-8") as output:
        output.write("""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Cyclemeter comparisons</title>
<style>
body { max-width: 78rem; margin: 2rem auto; padding: 0 1rem; font: 1rem system-ui; color: #17233b; }
summary { cursor: pointer; padding: 1rem; background: #eef4fa; font-weight: 650; }
details { margin: 1rem 0; } .table { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { padding: .6rem; text-align: left; border-bottom: 1px solid #d3ddeb; }
.chart { position: relative; min-width: 11rem; height: 1.2rem; background: #eef4fa; }
.chart i { position: absolute; } .interval { top: .5rem; height: .2rem; background: #2377ab; }
.median { top: .25rem; height: .7rem; border-left: 3px solid #17233b; }
.limit { height: 1.2rem; border-left: 2px dashed #a24128; }
</style>
<h1>Cyclemeter comparisons</h1>
<p>Expand a run to see paired changes and confidence intervals. Compare runs with matching
workloads, hardware and measurement settings.</p>
""")
        output.write("\n".join(sections))


# Converts a float into a JSON-safe token, emitting the strings inf or -inf for infinities so the
# summary round-trips without allow_nan.
def number(value):
    return value if math.isfinite(value) else ("-inf" if value < 0 else "inf")


# Saves a summary as JSON, replacing infinite floats with the strings inf and -inf so the file can
# be read back without requiring allow_nan.
def save_summary(path, summary):
    # JSON has no infinity. The saved representation is explicit and reversible.
    data = dict(summary, rows=[{key: number(value) if isinstance(value, float) else value
                               for key, value in row.items()} for row in summary["rows"]])
    path.write_text(json.dumps(data, allow_nan=False, indent=2) + "\n", encoding="utf-8")


# Loads a saved comparison summary and restores its interval floats, rejecting NaN so later plotting
# and classification see well-formed numbers.
def read_summary(path):
    data = load_report(path)
    for row in data["rows"]:
        for key in ("low", "median", "high", "limit"):
            row[key] = float(row[key])
            if math.isnan(row[key]):
                raise ValueError("invalid NaN in comparison summary")
    return data


# Runs the compare subcommand by preparing a fresh output directory, executing the A/A calibration,
# and only running A/B when calibration confirmed repeatability.
def compare(options):
    settings = parse_arguments(["before", "after", "--require-event", "cycles", "--require-event", "instructions",
                                "--max-cycles-increase", str(options.max_cycles_increase),
                                "--max-instructions-increase", str(options.max_instructions_increase),
                                *[f"--require-region={region}" for region in options.region]])
    settings.require_exact_cycles = options.precision is not None
    commands = {"before": shlex.split(options.before), "after": shlex.split(options.after)}
    if not all(commands.values()):
        raise ValueError("both commands are required")
    options.cpu = resolve_cpu(options.cpu)
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    options.output = options.output or Path("cyclemeter-" + started.replace(":", "").replace("+00:00", "Z"))
    options.output.mkdir(parents=True)
    common = dict(started=started, cpu=options.cpu, precision_pct=options.precision)
    calibration, baseline = compare_phase(options, settings,
                                          {"before": commands["before"], "after": commands["before"]}, True)
    calibration.update(common)
    save_summary(options.output / "aa" / "summary.json", calibration)
    summaries = [calibration]
    if calibration["status"] == 0:
        summary, _ = compare_phase(options, settings, commands, False, baseline)
        summary.update(common)
        summaries.append(summary)
    else:
        summary = calibration
        print("A/A did not establish repeatability within the requested limits.", file=sys.stderr)
    save_summary(options.output / "summary.json", summary)
    write_report(options.output / "report.html", summaries)
    for problem in summary["problems"]:
        print(problem, file=sys.stderr)
    print(f"{LABELS[summary['status']]} · {options.output / 'report.html'}")
    return summary["status"]


# Collect pairs in stages. Stop on comparability problems or a conclusive verdict. If a stage lacks
# enough pairs for the corrected sign interval, record it as inconclusive and continue to the next
# checkpoint.
def compare_phase(options, settings, commands, calibration, expected_baseline=None):
    phase = "A/A" if calibration else "A/B"
    stages = checkpoints(options.max_pairs)
    run_options = argparse.Namespace(**vars(options))
    run_options.output = options.output / ("aa" if calibration else "ab")
    run_options.output.mkdir()
    baseline = None
    pairs = []
    recorded = []
    diagnostics = []
    missing = []
    observations = []
    noisy_runs = 0
    observed_runs = 0
    problems = []
    rows = []
    status = 3
    started = time.monotonic()
    try:
        for size in stages:
            while len(pairs) < size:
                paths = collect_pair(run_options, commands, len(pairs) + 1, object_pairs_hook=unique_json_object)
                pairs.append((paths["before"], paths["after"]))
                for path in pairs[-1]:
                    report = load_report(path)
                    observations.append({r["name"]: observe_region(r) for r in report["regions"]})
                    noise = report.get("run", {}).get("noise", {})
                    if any(noise.get(key) is not None for key in ("smt_busy_percent", "frequency_change_percent")):
                        observed_runs += 1
                        noisy_runs += bool(noise_flags(noise))
                if len(pairs) == 1:
                    report = load_report(paths["before"])
                    baseline = (report["run"]["executable_sha256"], measurement_settings(report, settings))
                    if expected_baseline is not None and baseline != expected_baseline:
                        raise ValueError("baseline executable or measurement settings changed since A/A")
            changes, problems = paired_changes(pairs, settings)
            rows = []
            if problems:
                status = 2
                break
            tail_limit = getattr(options, "max_p999_increase", None)
            missing = add_tail_changes(changes, observations) if tail_limit is not None else []
            comparisons = len(stages) * (len(changes) + len(missing))
            if 2 ** size < 40 * comparisons:
                recorded.append({"pairs": size, "status": 3})
                continue
            for (region, metric), values in changes.items():
                low, median, high = median_interval(values, comparisons)
                limit = {"cycles": options.max_cycles_increase,
                         "instructions": options.max_instructions_increase}.get(metric, tail_limit)
                row = dict(region=region, metric=metric, low=low, median=median, high=high, limit=limit)
                if metric == "cycles":
                    radius = max(median - low, high - median)
                    row["interval_radius_pp"] = radius if math.isfinite(radius) else None
                if calibration and metric == "cycles":
                    boundary = directional_sensitivity(low, high)
                    row["slowdown_boundary_pct"] = boundary[0] if boundary else None
                    row["speedup_boundary_pct"] = boundary[1] if boundary else None
                    row["detection_floor_pp"] = detection_floor(values, comparisons)
                rows.append(row)
            status = verdict(rows, options.precision, calibration)
            if missing and status == 0:
                status = 3
            recorded.append({"pairs": size, "status": status})
            print(f"{phase}: {size} pairs · {LABELS[status]}", flush=True)
            if status != 3:
                break
    except (ValueError, OSError, TypeError, KeyError, AttributeError, OverflowError, subprocess.SubprocessError) as error:
        status = 2
        rows = []
        problems = [str(error)]
    if rows and status != 2:
        diagnostics.extend(missing)
        diagnostics.extend(miss_diagnostics(observations, {r["region"] for r in rows}))
    if observed_runs:
        diagnostics.append(f"SMT or frequency warning in {noisy_runs}/{observed_runs} observed runs "
                           f"({2 * len(pairs) - observed_runs} unavailable). No pairs filtered.")
    for row in rows:
        if "interval_radius_pp" in row:
            radius = row["interval_radius_pp"]
            achieved = "unavailable" if radius is None else f"{radius:.5g} pp"
            target = "unset" if options.precision is None else f"{options.precision:g} pp"
            diagnostics.append(f"{row['region']} · cycle interval radius {achieved}, target {target}")
        if "detection_floor_pp" in row:
            slow, fast = row["slowdown_boundary_pct"], row["speedup_boundary_pct"]
            shifts = "unavailable" if slow is None else f"slowdown > {slow:.5g}%, speedup > {fast:.5g}%"
            diagnostics.append(f"{row['region']} · uniform shift to exclude zero on this A/A interval "
                               f"({shifts}). Replay only, no guarantee for new data.")
            floor = row["detection_floor_pp"]
            estimate = f"> {floor:.5g} pp" if floor is not None else "unavailable"
            diagnostics.append(f"{row['region']} · estimated detectable excess over the cycle limit "
                               f"at 80% power ({len(pairs)} A/A pairs, empirical IID model): {estimate}")
        print(f"{phase} {row['region']} {row['metric']}: {row['median']:+.4f}% "
              f"[{row['low']:+.4f}%, {row['high']:+.4f}%] at limit {row['limit']:+.4f}%")
    for note in diagnostics:
        print(note)
    return dict(phase=phase, diagnostics=diagnostics, pairs=len(pairs), status=status, rows=rows, problems=problems,
                checkpoints=recorded, elapsed_seconds=time.monotonic() - started), baseline


# Runs the doctor subcommand that reports CPU and kernel details, measures short noise windows, and
# executes the probe binary to verify counter access.
def doctor(options):
    probe = options.probe or HERE / "cyclemeter-probe"
    command = [str(probe.resolve())]
    if sys.platform.startswith("linux"):
        cpu = resolve_cpu(options.cpu)
        host = host_info(cpu)
        first = cpu_snapshot(cpu)
        time.sleep(0.25)
        noise = noise_summary(first, cpu_snapshot(cpu))
        print(f"CPU {cpu} · {host['model']} · {host['kernel']}")
        for key in ("cpu_busy_percent", "frequency_change_percent", "interrupts", "softirqs"):
            value = noise[key]
            print(f"{key} over 250 ms: {value:.2f}" if value is not None else f"{key}: unavailable")
        for warning in noise_flags(noise, preflight=True):
            print(f"Noise warning: {warning}")
        if noise["smt_busy_percent"] is not None:
            print(f"SMT sibling utilization over 250 ms: {noise['smt_busy_percent']:.1f}%")
        command = ["taskset", "-c", str(cpu), *command]
    elif options.cpu != "auto":
        raise ValueError("CPU affinity selection requires Linux")
    try:
        result = subprocess.run(command, check=True, capture_output=True, timeout=15)
    except FileNotFoundError as error:
        raise ValueError("counter probe unavailable; build cyclemeter-probe and pass --probe PATH") from error
    report = json.loads(result.stdout)
    env = report["environment"]
    region = report["regions"][0]
    cycles, instructions = region["cycles"]["samples"], region["events"]["instructions"]["samples"]
    print(f"Backend: {env['counter_access']} · Timestamp source: {env['timestamp_source']}")
    print(f"Valid samples out of 256: {cycles} cycles, {instructions} instructions")
    if min(cycles, instructions) == 0:
        print("Hardware counter comparison unavailable. Check PMU access, process permissions and container policy.")
    elif min(cycles, instructions) < 256:
        print("Some counter samples were lost. Run an A/A check before setting a regression limit.")
    else:
        print("Counter probe passed. Use A/A on your workload to measure repeatability.")
    return 0


# argparse type that accepts a percentage with an optional trailing percent sign and rejects
# infinities or negative numbers.
def nonnegative_percent(value):
    number = float(value[:-1] if value.endswith("%") else value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative finite percentage")
    return number


def snapshot_rows(report):
    """Render raw single-run values independently of any comparison verdict."""
    if report.get("schema_version") != 2 or not report.get("regions"):
        raise ValueError("expected a Cyclemeter schema 2 report with regions")
    seen = set()
    for region in report["regions"]:
        name = region["name"]
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError("expected a unique nonempty region name")
        seen.add(name)
        for metric in ("cycles", "latency_ns", "all_latency_ns"):
            distribution = region.get(metric, {})
            count = distribution.get("samples", 0)
            if type(count) is not int or count < 0:
                raise ValueError("invalid sample count")
            if not count:
                yield name, metric, "unavailable"
                continue
            parts = [f"n={count}", "exact" if distribution.get("percentiles_exact") is True else "histogram"]
            for key, label, minimum in (("median", "p50", 1), ("p90", "p90", 1), ("p95", "p95", 1),
                                        ("p99", "p99", 1), ("p999", "p99.9", 10000),
                                        ("p9999", "p99.99", 100000), ("maximum", "worst", 1)):
                value = distribution.get(key)
                if value is None:
                    text = "unavailable"
                elif type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError(f"invalid {metric} {label}")
                elif count < minimum:
                    text = "INCONCLUSIVE"
                else:
                    text = f"{value:.7g}"
                parts.append(f"{label}={text}")
            yield name, metric, " · ".join(parts)
        ratios = observe_region(region)
        for key in ("ipc", "branch_misses", "cache_misses"):
            value = ratios.get(key)
            if value is not None:
                yield name, key, f"{value:.6g}" + ("" if key == "ipc" else "%")
        yield name, "collection", " · ".join(
            f"{key}={region.get(key, 'unknown')}" for key in
            ("operations_per_sample", "discarded_samples", "skipped_executions", "cpu_migrations"))


def analyze(report, output):
    rows = list(snapshot_rows(report))
    for row in rows:
        print(" · ".join(row))
    if output:
        with output.open("x", encoding="utf-8") as stream:
            stream.write('<!doctype html><html lang="en"><meta charset="utf-8"><title>Cyclemeter</title>'
                         '<style>body{font:16px system-ui;margin:3rem;color:#16344c}td,th{padding:.7rem;'
                         'border-bottom:1px solid #ccd;text-align:left}</style><h1>Cyclemeter snapshot</h1>'
                         '<p>Per sample. Check the batch size. Event rates require full counter coverage. '
                         'A single snapshot cannot establish a regression.</p><table><tr><th>Region</th>'
                         '<th>Metric</th><th>Observations</th></tr>')
            for row in rows:
                stream.write("<tr>" + "".join(f"<td>{html.escape(v)}</td>" for v in row) + "</tr>")
            stream.write("</table></html>")
    return 0


def run_application(options):
    if options.output.exists():
        raise FileExistsError(options.output)
    env = os.environ.copy()
    interval = None
    if options.plan:
        plan = load_report(options.plan)
        interval = plan.get("one_in")
        if plan.get("status") != 0 or type(interval) is not int or not 1 <= interval <= 2**32 - 1:
            raise ValueError("a successful sampling plan is required")
        env["CYCLEMETER_PILOT_ONE_IN"] = str(interval)
    result = subprocess.run(options.application, check=True, stdout=subprocess.PIPE,
                            timeout=options.timeout, env=env)
    report = json.loads(result.stdout, object_pairs_hook=unique_json_object)
    if interval is not None and report["environment"].get("measure_one_in") != interval:
        raise ValueError("application did not apply the sampling plan")
    list(snapshot_rows(report))
    encoded = json.dumps(report, allow_nan=False, indent=2)
    with options.output.open("x", encoding="utf-8") as stream:
        stream.write(encoded + "\n")
    return analyze(report, None)


# CLI dispatcher for cyclemeter that parses the chosen subcommand (doctor, compare, or report) and
# translates expected exceptions into exit status 2.
def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    diagnosis = commands.add_parser("doctor", help="check the host and measure a short counter probe")
    diagnosis.add_argument("--cpu", default="auto")
    diagnosis.add_argument("--probe", type=Path)
    comparison = commands.add_parser("compare", help="run two JSON-producing commands in fresh, paired processes")
    comparison.add_argument("before", help="quoted executable and arguments, without a shell")
    comparison.add_argument("after", help="quoted executable and arguments, without a shell")
    comparison.add_argument("--cpu", default="auto")
    comparison.add_argument("--max-pairs", type=int, choices=STAGES, default=48)
    comparison.add_argument("--timeout", type=int, default=300, help="seconds allowed per process")
    comparison.add_argument("--output", type=Path, help="new directory for raw reports and results")
    comparison.add_argument("--max-cycles-increase", type=nonnegative_percent, default=5.0)
    comparison.add_argument("--max-instructions-increase", type=nonnegative_percent, default=1.0)
    comparison.add_argument("--max-p999-increase", type=nonnegative_percent,
                            help="also guard accepted and all-observed single-operation p99.9 latency")
    comparison.add_argument("--precision", type=nonnegative_percent, help="maximum cycle CI half-width in percentage points")
    comparison.add_argument("--region", action="append", default=[], help="compare only this region; repeat to add regions")
    history = commands.add_parser("report", help="combine saved summary JSON files in one HTML report")
    history.add_argument("summaries", nargs="+", type=Path)
    history.add_argument("--output", type=Path, required=True)
    capture = commands.add_parser("run", help="save an instrumented command's Cyclemeter JSON stdout")
    capture.add_argument("--plan", type=Path)
    snapshot = commands.add_parser("analyze", help="inspect a raw schema 2 snapshot")
    snapshot.add_argument("snapshot", type=Path)
    snapshot.add_argument("--html", type=Path)
    dashboard = commands.add_parser("dashboard", help="combine saved comparisons under a directory")
    dashboard.add_argument("directory", type=Path)
    dashboard.add_argument("--output", type=Path, default=Path("dashboard.html"))
    pilot = commands.add_parser("optimize", help="run a cooperating sampling pilot repeatedly")
    pilot.add_argument("--runtime-budget", type=nonnegative_percent, default=1.0)
    pilot.add_argument("--tail-budget", type=nonnegative_percent, default=5.0)
    pilot.add_argument("--coverage", type=nonnegative_percent, default=99.0)
    pilot.add_argument("--minimum-valid", type=int, default=100)
    pilot.add_argument("--rounds", type=int, default=4)
    pilot.add_argument("--intervals", type=lambda text: [int(v) for v in text.split(",")],
                       default=[1, 10, 100, 1000])
    for command, filename in ((capture, "report.json"), (pilot, "sampling.json")):
        command.add_argument("--timeout", type=int, default=300)
        command.add_argument("--output", type=Path, default=Path(filename))
        command.add_argument("application", nargs=argparse.REMAINDER)
    options = parser.parse_args(arguments)
    try:
        if options.command in ("run", "optimize"):
            if options.application[:1] == ["--"]:
                options.application.pop(0)
            if not options.application or options.timeout <= 0:
                raise ValueError("provide an application and a positive timeout")
            return run_application(options) if options.command == "run" else optimize(options)
        if options.command == "analyze":
            return analyze(load_report(options.snapshot), options.html)
        if options.command == "dashboard":
            options.summaries = sorted(options.directory.rglob("summary.json"))
            options.summaries = [path for path in options.summaries
                                 if not (path.parent.name == "aa" and (path.parent.parent / "summary.json").is_file()
                                         and read_summary(path.parent.parent / "summary.json").get("phase") == "A/A")]
            if not options.summaries:
                raise ValueError("no comparison summaries found")
        if options.command == "compare":
            if options.timeout <= 0:
                raise ValueError("process timeout must be positive")
            return compare(options)
        if options.command == "doctor":
            return doctor(options)
        # Sort loaded summaries by their recorded start times so the report presents runs in
        # chronological order.
        summaries = sorted((read_summary(path) for path in options.summaries), key=lambda item: item["started"])
        write_report(options.output, summaries)
        return 0
    except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, OverflowError,
            subprocess.SubprocessError) as error:
        print(f"Cyclemeter: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
