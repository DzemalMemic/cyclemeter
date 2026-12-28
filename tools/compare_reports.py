#!/usr/bin/env python3
"""Compare two cyclemeter JSON reports and fail when a region became more expensive.

Instructions are compared by their mean: the same code executes practically the same number of
instructions on every run, so a small limit is enough. Cycles are compared by their median and need
a wider limit, because caches, branch prediction and neighbours make them vary from run to run.

Use the coverage options to require specific regions, events and sample counts.

The exit status is 0 when comparable results stay within limits, 1 for a regression, and 2 for an unreadable
report or an incomplete or incompatible measurement. With repeated --pair arguments, status 3 means
the confidence interval spans the limit.
"""

import argparse
import json
import math
import os
import statistics
import sys
from typing import Dict, List, NamedTuple, Optional


# Pairs a baseline measurement with the matching candidate measurement so callers can derive and
# classify the percent growth between the two runs.
class Change(NamedTuple):
    baseline: Optional[float]
    candidate: Optional[float]

    @property
    def percent(self) -> Optional[float]:
        """Growth of the candidate over the baseline; None when either side was not measured."""
        if self.baseline is None or self.candidate is None:
            return None
        if self.baseline == 0:
            return math.inf if self.candidate > 0 else 0.0
        return (self.candidate - self.baseline) / self.baseline * 100.0

    # Reports whether the computed percent growth exceeds the caller's limit, used to flag
    # regressions in a single region.
    def exceeds(self, limit_percent: float) -> bool:
        return self.percent is not None and self.percent > limit_percent


# Groups a region's name with its instructions and cycles Change values so the reporter can print
# and classify both metrics together.
class RegionComparison(NamedTuple):
    name: str
    instructions: Change
    cycles: Change


# JSON object_pairs_hook that rejects duplicate keys, protecting later lookups from silently losing
# data when a malformed report repeats a field.
def unique_json_object(pairs) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


# Reads a JSON report from disk with the duplicate-key guard so downstream code can trust each field
# appears once.
def load_report(path: str) -> dict:
    with open(path, encoding="utf-8") as report_file:
        return json.load(report_file, object_pairs_hook=unique_json_object)


# Builds a mapping from region name to region dict, rejecting duplicates so later lookups by name
# are unambiguous.
def regions_by_name(report: dict) -> Dict[str, dict]:
    regions = {}
    for region in report["regions"]:
        name = region["name"]
        if name in regions:
            raise ValueError(f"duplicate region {name!r}")
        regions[name] = region
    return regions


# Returns the set of kernel counting modes actually used by workers that recorded samples, falling
# back to the top-level flag when no worker produced data.
def kernel_modes(report: dict) -> set:
    environment = report.get("environment", {})
    worker_modes = {
        worker["kernel_mode_counted"]
        for worker in environment.get("worker_counters", [])
        if any(sample_count(event) for event in worker["events"].values())
    }
    return worker_modes or {environment.get("kernel_mode_counted", False)}


# Returns the stored summary dict for an event under either the primary or kernel-only scope, hiding
# the shape differences between cycles and the events map.
def event_summary(region: dict, event: str, scope: str = "primary") -> dict:
    prefix = "kernel_" if scope == "kernel" else ""
    if event == "cycles":
        return region.get(prefix + "cycles", {})
    return region.get(prefix + "events", {}).get(event, {})


# Read a nonnegative integer count. Missing samples default to zero. Reject negative values and any
# other type, including booleans.
def sample_count(summary: dict) -> int:
    count = summary.get("samples", 0)
    if type(count) is not int or count < 0:
        raise ValueError(f"invalid sample count {count!r}")
    return count


# Returns the requested statistic for an event, or None when no samples were collected, rejecting
# non-finite or negative values before they reach the comparison.
def comparison_value(region: dict, event: str, statistic: str, scope: str) -> Optional[float]:
    summary = event_summary(region, event, scope)
    if sample_count(summary) == 0:
        return None
    value = summary[statistic]
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid {event} {statistic} {value!r}")
    return value


def compare(baseline: Dict[str, dict], candidate: Dict[str, dict], scope: str) -> List[RegionComparison]:
    """Regions present in both reports, in the order of the baseline."""
    return [
        RegionComparison(
            name,
            Change(comparison_value(region, "instructions", "mean", scope),
                   comparison_value(candidate[name], "instructions", "mean", scope)),
            Change(comparison_value(region, "cycles", "median", scope),
                   comparison_value(candidate[name], "cycles", "median", scope)),
        )
        for name, region in baseline.items()
        if name in candidate
    ]


# Formats a number with thousands separators for the table, or returns n/a when the value was not
# measured.
def format_value(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:,.0f}"


# Formats a percent change for the table, appending an exclamation marker when it exceeds the limit
# and flipping negative zero to positive zero for stable output.
def format_change(change: Change, limit_percent: float) -> str:
    if change.percent is None:
        return f"{'n/a':>11} "
    marker = "!" if change.exceeds(limit_percent) else " "
    rounded = round(change.percent, 2) + 0.0  # adding zero turns -0.0 into 0.0
    return f"{rounded:+9.2f} %{marker}"


# Prints the aligned comparison table showing baseline and candidate values with their percent
# change for instructions and cycles side by side.
def print_table(comparisons: List[RegionComparison], instructions_limit: float, cycles_limit: float) -> None:
    name_width = max([len("region")] + [len(comparison.name) for comparison in comparisons])
    columns = f"{'baseline':>14}{'candidate':>14}{'change':>11} "
    print(f"{'':<{name_width}}  {'instructions (mean)':^{len(columns)}}  {'cycles (median)':^{len(columns)}}".rstrip())
    print(f"{'region':<{name_width}}  {columns}  {columns}".rstrip())
    for comparison in comparisons:
        cells = [
            f"{format_value(change.baseline):>14}{format_value(change.candidate):>14}{format_change(change, limit)}"
            for change, limit in ((comparison.instructions, instructions_limit), (comparison.cycles, cycles_limit))
        ]
        print(f"{comparison.name:<{name_width}}  {cells[0]}  {cells[1]}".rstrip())


# Returns human-readable regression messages for regions whose instructions or cycles growth
# exceeded the caller's limits, empty when none regressed.
def find_regressions(comparisons: List[RegionComparison], instructions_limit: float, cycles_limit: float) -> List[str]:
    limits = f"instructions +{instructions_limit:g} %, cycles +{cycles_limit:g} %"
    regressions = [
        comparison.name
        for comparison in comparisons
        if comparison.instructions.exceeds(instructions_limit) or comparison.cycles.exceeds(cycles_limit)
    ]
    if not regressions:
        return []
    return [f"REGRESSION in {len(regressions)} region(s) beyond the limits ({limits}): {', '.join(regressions)}"]


# Returns the region names the caller explicitly required or, when none were given, every baseline
# region with measured instructions or cycles samples.
def required_regions(baseline: Dict[str, dict], options: argparse.Namespace) -> List[str]:
    if options.require_region:
        return list(dict.fromkeys(options.require_region))
    return [
        name for name, region in baseline.items()
        if any(sample_count(event_summary(region, event, options.counter_scope))
               for event in ("instructions", "cycles"))
    ]


# Computes the percentage of eligible samples that produced a valid counter reading for a region,
# falling back to a latency-based denominator for older reports.
def counter_coverage(region: dict, event: str, scope: str) -> Optional[float]:
    samples = sample_count(event_summary(region, event, scope))
    if "counter_eligible_samples" in region:
        eligible = sample_count({"samples": region["counter_eligible_samples"]})
        if samples > eligible:
            raise ValueError("valid counter samples exceed eligible samples")
    else:
        latency = sample_count(region.get("latency_ns", {}))
        if not latency:
            return None
        # Old reports have no explicit denominator, and can retain counters with an invalid timestamp.
        eligible = max(latency, samples)
    return 100.0 * samples / eligible if eligible else None


# Groups per-worker region dicts by region name so the caller can evaluate the weakest worker's
# coverage for each region separately.
def worker_regions(report: dict) -> Dict[str, List[dict]]:
    regions = {}
    for worker in report.get("environment", {}).get("worker_counters", []):
        for region in worker.get("regions", []):
            regions.setdefault(region["name"], []).append(region)
    return regions


# Returns the lowest per-worker coverage percentage across the given worker regions for an event,
# used to catch a single struggling worker hidden by the aggregate.
def weakest_worker_coverage(regions: List[dict], event: str, scope: str) -> Optional[float]:
    field = "kernel_events" if scope == "kernel" else "events"
    percentages = []
    for region in regions:
        eligible = sample_count({"samples": region["counter_eligible_samples"]})
        samples = sample_count(region.get(field, {}).get(event, {}))
        if samples > eligible:
            raise ValueError("valid counter samples exceed eligible samples for a worker")
        if eligible:
            percentages.append(100.0 * samples / eligible)
    return min(percentages, default=None)


# Appends a NOT COMPARABLE message when coverage is missing, falls below the requested minimum, or
# has dropped from baseline to candidate.
def check_coverage(problems: List[str], name: str, event: str, label: str, original: Optional[float],
                   updated: Optional[float], minimum: Optional[float]) -> None:
    if minimum is not None:
        if original is None or updated is None:
            problems.append(f"NOT COMPARABLE: {name!r} {event} has no {label} coverage information")
        elif min(original, updated) < minimum:
            problems.append(
                f"NOT COMPARABLE: {name!r} {event} {label} coverage {original:.2f}% -> {updated:.2f}% "
                f"(requires {minimum:g}%)")
    elif original is not None and updated is not None and updated < original:
        problems.append(
            f"NOT COMPARABLE: {name!r} {event} {label} coverage fell from {original:.2f}% to {updated:.2f}%")


# Checks every required region on both sides for matching batch sizes, stable quality, sample
# counts, cycle percentile exactness, and counter coverage, collecting all comparability problems.
def coverage_problems(
    baseline: Dict[str, dict], candidate: Dict[str, dict], required: List[str], options: argparse.Namespace,
    baseline_workers: Dict[str, List[dict]], candidate_workers: Dict[str, List[dict]]
) -> List[str]:
    problems = []
    scope = options.counter_scope
    for name in required:
        original, updated = baseline.get(name), candidate.get(name)
        if original is None or updated is None:
            side = "baseline" if original is None else "candidate"
            problems.append(f"NOT COMPARABLE: required region {name!r} is missing from the {side}")
            continue

        sizes = [region.get("operations_per_sample", 1) for region in (original, updated)]
        if any(type(size) is not int or size <= 0 for size in sizes):
            problems.append(f"NOT COMPARABLE: {name!r} has mixed or invalid batch sizes")
        elif sizes[0] != sizes[1]:
            problems.append(f"NOT COMPARABLE: {name!r} uses different batch sizes")
        if options.require_stable:
            for side, region in (("baseline", original), ("candidate", updated)):
                if region.get("quality") != "stable":
                    problems.append(f"NOT COMPARABLE: {side} {name!r} quality {region.get('quality', 'unknown')}")
        compared_events = [
            event for event in ("instructions", "cycles") if sample_count(event_summary(original, event, scope))
        ]
        if not compared_events:
            problems.append(f"NOT COMPARABLE: required region {name!r} has no baseline instructions or cycles")
        required_events = dict.fromkeys(compared_events + options.require_event)
        if options.require_exact_cycles:
            required_events["cycles"] = None
        for event in required_events:
            for side, region in (("baseline", original), ("candidate", updated)):
                summary = event_summary(region, event, scope)
                count = sample_count(summary)
                if count < options.min_samples:
                    problems.append(
                        f"NOT COMPARABLE: {side} {name!r} {event} has {count} samples "
                        f"(requires {options.min_samples})"
                    )
                elif event == "cycles" and options.require_exact_cycles and summary.get("percentiles_exact") is not True:
                    problems.append(f"NOT COMPARABLE: {side} {name!r} cycles require exact percentiles")
            check_coverage(problems, name, event, "region", counter_coverage(original, event, scope),
                           counter_coverage(updated, event, scope), options.min_counter_coverage)
            original_worker = weakest_worker_coverage(baseline_workers.get(name, []), event, scope)
            updated_worker = weakest_worker_coverage(candidate_workers.get(name, []), event, scope)
            if original_worker is not None and updated_worker is not None:
                check_coverage(problems, name, event, "lowest worker", original_worker, updated_worker,
                               options.min_counter_coverage)
        original_cycles = event_summary(original, "cycles", scope)
        updated_cycles = event_summary(updated, "cycles", scope)
        if (not options.require_exact_cycles and sample_count(original_cycles) and sample_count(updated_cycles)
                and original_cycles.get("percentiles_exact", False) != updated_cycles.get("percentiles_exact", False)):
            problems.append(f"NOT COMPARABLE: {name!r} mixes exact and histogram cycle percentiles")
    return problems


# argparse type that parses a positive integer sample count and rejects zero or negative values for
# the minimum sample option.
def positive_count(argument: str) -> int:
    value = int(argument)
    if value < 1:
        raise argparse.ArgumentTypeError("minimum sample count must be positive")
    return value


# argparse type that parses a finite, nonnegative percentage used for growth limits, rejecting
# infinities, NaN, and negative numbers.
def percentage(argument: str) -> float:
    value = float(argument)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("percentage must be finite and nonnegative")
    return value


# argparse type that parses a percentage additionally bounded to 100 so counter coverage thresholds
# stay within the valid range.
def coverage_percentage(argument: str) -> float:
    value = percentage(argument)
    if value > 100:
        raise argparse.ArgumentTypeError("counter coverage must be between 0 and 100")
    return value


# Builds the argparse parser describing every cyclemeter compare option and performs the final
# cross-field validation on interrupt counts.
def parse_arguments(arguments: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("baseline", help="JSON report of the code before the change")
    parser.add_argument("candidate", help="JSON report of the code after the change")
    parser.add_argument(
        "--max-instructions-increase",
        type=percentage,
        default=1.0,
        metavar="PERCENT",
        help="allowed growth of mean instructions per region (default: %(default)s)",
    )
    parser.add_argument(
        "--max-cycles-increase",
        type=percentage,
        default=5.0,
        metavar="PERCENT",
        help="allowed growth of median cycles per region (default: %(default)s)",
    )
    parser.add_argument("--report-only", action="store_true", help="show regressions and coverage failures without failing")
    parser.add_argument("--require-region", action="append", default=[], metavar="NAME",
                        help="require and compare this region only, repeat for multiple regions")
    parser.add_argument("--require-event", action="append", default=[], metavar="NAME",
                        help="require this event in every required region of both reports, repeat to add events")
    parser.add_argument("--min-samples", type=positive_count, default=1, metavar="N",
                        help="minimum valid samples per required event, region and report (default: %(default)s)")
    parser.add_argument("--require-exact-cycles", action="store_true",
                        help="require cycle percentiles computed from all samples")
    parser.add_argument("--counter-scope", choices=("primary", "kernel"), default="primary",
                        help="compare primary events or independent kernel-only events")
    parser.add_argument("--min-counter-coverage", type=coverage_percentage, metavar="PERCENT",
                        help="require this coverage in both reports instead of rejecting any loss of coverage")
    parser.add_argument("--pair", nargs=2, action="append", default=[], metavar=("BEFORE", "AFTER"),
                        help="additional independent pair, at least six pairs total for a 95%% median interval")
    parser.add_argument("--max-interrupted-percent", type=coverage_percentage, metavar="PERCENT",
                        help="reject regions with more than this percentage of interrupted measurements")
    parser.add_argument("--require-stable", action="store_true", help="require stable quality for each selected region")
    parser.add_argument("--max-frequency-change", type=percentage, metavar="PERCENT",
                        help="limit the absolute change in reported CPU frequency during each run")
    parser.add_argument("--max-smt-busy", type=coverage_percentage, metavar="PERCENT",
                        help="limit the busiest visible sibling CPU during each run")
    parser.add_argument("--max-interrupts", type=int, metavar="COUNT",
                        help="limit CPU interrupt counts per run, excluding softirqs")
    options = parser.parse_args(arguments)
    if options.max_interrupts is not None and options.max_interrupts < 0:
        parser.error("--max-interrupts must be nonnegative")
    return options


# Compute per-region changes, apply coverage, noise, interruption and kernel-mode checks, and flag
# reports with no shared measurable instructions or cycles.
def evaluate_pair(baseline_report: dict, candidate_report: dict, options: argparse.Namespace):
    baseline = regions_by_name(baseline_report)
    candidate = regions_by_name(candidate_report)
    required = required_regions(baseline, options)
    comparisons = compare({name: baseline[name] for name in required if name in baseline},
                          candidate, options.counter_scope)
    problems = coverage_problems(baseline, candidate, required, options,
                                 worker_regions(baseline_report), worker_regions(candidate_report))
    for side, report in (("baseline", baseline_report), ("candidate", candidate_report)):
        for metric, limit in (("frequency_change_percent", options.max_frequency_change),
                              ("smt_busy_percent", options.max_smt_busy),
                              ("interrupts", options.max_interrupts)):
            if limit is None:
                continue
            run = report.get("run")
            noise = run.get("noise") if isinstance(run, dict) else None
            value = noise.get(metric) if isinstance(noise, dict) else None
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or value > limit:
                problems.append(f"NOT COMPARABLE: {side} {metric}={value!r}, requires 0 to {limit:g}")
    if options.max_interrupted_percent is not None:
        for side, report, regions in (("baseline", baseline_report, baseline), ("candidate", candidate_report, candidate)):
            for name in required:
                if name not in regions:
                    continue
                region = regions[name]
                interrupted = sample_count({"samples": region["interrupted_samples"]})
                total = sample_count({"samples": region["counter_eligible_samples"]})
                if "discarded_samples" in region:
                    total += sample_count({"samples": region["discarded_samples"]})
                elif report["environment"]["interrupted_samples_discarded"]:
                    total += interrupted
                if total == 0 or interrupted > total or 100 * interrupted / total > options.max_interrupted_percent:
                    problems.append(f"NOT COMPARABLE: {side} {name!r} interrupted {interrupted}/{total} measurements")
    if options.counter_scope == "primary":
        original_modes, updated_modes = kernel_modes(baseline_report), kernel_modes(candidate_report)
        if original_modes != updated_modes or len(original_modes) != 1:
            problems.append("NOT COMPARABLE: the reports have different or mixed kernel counting modes")
        for label, report, modes in (("baseline", baseline_report, original_modes),
                                     ("candidate", candidate_report, updated_modes)):
            if report.get("environment", {}).get("kernel_mode_requested") and modes != {True}:
                problems.append(f"NOT COMPARABLE: {label} did not count the requested combined kernel mode")
    if not any(change.percent is not None for comparison in comparisons
               for change in (comparison.instructions, comparison.cycles)):
        problems.append("NOTHING COMPARED: the reports share no region with measured instructions or cycles")
    return comparisons, problems


# Return (lower endpoint, median, upper endpoint). At least six values are required.
# Correcting for multiple comparisons can require more before even the outer ranks qualify.
def median_interval(values: List[float], comparisons: int = 1):
    """Invert the two-sided sign test with a Bonferroni correction when requested."""
    if comparisons < 1:
        raise ValueError("comparisons must be positive")
    count = len(values)
    if count < 6:
        raise ValueError("at least 6 pairs are required for a 95% median interval")
    ordered = sorted(values)
    tail, coefficient, rank = 0, 1, 0
    outcomes = 2 ** count
    while 40 * comparisons * (tail + coefficient) <= outcomes:
        tail += coefficient
        rank += 1
        coefficient = coefficient * (count - rank + 1) // rank
    if rank == 0:
        raise ValueError("too few pairs for the corrected interval")
    return ordered[rank - 1], statistics.median(ordered), ordered[-rank]


# Compare both endpoints with the one-sided limit. Return REGRESSION if the lower endpoint exceeds
# it, INCONCLUSIVE if only the upper does, and OK otherwise.
def classify_interval(lower: float, upper: float, limit: float):
    if lower > limit:
        return "REGRESSION", 1
    if upper > limit:
        return "INCONCLUSIVE", 3
    return "OK", 0


# Collects the environment and per-region settings that must stay identical across paired runs, so
# later pairs can be rejected when they drift from the first run.
def measurement_settings(report: dict, options: argparse.Namespace) -> dict:
    env = report.get("environment", {})
    fields = ("counter_access", "measure_one_in", "interrupted_samples_discarded", "timestamp_source",
              "invariant_timestamps", "kernel_mode_requested", "kernel_mode_counted", "exact_samples_per_region",
              "events", "kernel_events", "host")
    settings = {field: env.get(field) for field in fields}
    settings["run_metadata"] = "run" in report
    settings["worker_backends"] = sorted(worker.get("counter_access", "") for worker in env.get("worker_counters", [])
                                         if worker.get("regions"))
    regions = regions_by_name(report)
    settings["batch_sizes"] = {name: regions[name].get("operations_per_sample", 1)
                               for name in required_regions(regions, options) if name in regions}
    settings["cycle_percentiles"] = {
        name: event_summary(regions[name], "cycles", options.counter_scope).get("percentiles_exact", False)
        for name in required_regions(regions, options) if name in regions
    }
    return settings


# Collect changes from distinct files with matching settings. If run metadata is present, verify
# pair identity and check each side against its own first executable fingerprint across pairs.
def paired_changes(pairs, options):
    if len(pairs) < 6:
        raise ValueError("at least 6 pairs are required for a 95% median interval")
    series = {}
    used_files = set()
    executables = {}
    reference = None
    problems = []
    for index, (before, after) in enumerate(pairs, 1):
        for path in (before, after):
            info = os.stat(path)
            identity = (info.st_dev, info.st_ino)
            if identity in used_files:
                raise ValueError(f"each pair needs independent measurements, reused {path!r}")
            used_files.add(identity)
        baseline, candidate = load_report(before), load_report(after)
        comparisons, issues = evaluate_pair(baseline, candidate, options)
        problems.extend(f"pair {index}: {issue}" for issue in issues)
        for side, report in (("before", baseline), ("after", candidate)):
            if "run" in report:
                run = report["run"]
                if run["side"] != side or run["pair"] != index:
                    problems.append(f"NOT COMPARABLE: pair {index} mismatched run identity")
                if executables.setdefault(side, run["executable_sha256"]) != run["executable_sha256"]:
                    problems.append(f"NOT COMPARABLE: pair {index} changed {side} executable")
            settings = measurement_settings(report, options)
            if reference is None:
                reference = settings
            changed = [name for name in settings if settings[name] != reference[name]]
            if changed:
                problems.append(f"NOT COMPARABLE: pair {index} changed {', '.join(changed)}")
        for row in comparisons:
            for event in ("instructions", "cycles"):
                change = getattr(row, event).percent
                if change is not None:
                    series.setdefault((row.name, event), []).append(change)
    for (name, event), values in series.items():
        if len(values) != len(pairs):
            problems.append(f"NOT COMPARABLE: {name!r} {event} missing in some pairs")
    return series, problems


# Drives the multi-pair mode by computing the median-interval verdict per region and event, printing
# each line and returning an exit status that honours report-only mode.
def compare_pairs(options: argparse.Namespace) -> int:
    pairs = [(options.baseline, options.candidate), *options.pair]
    series, problems = paired_changes(pairs, options)
    if problems:
        print("\n".join(problems))
        return 0 if options.report_only else 2

    print(f"{len(pairs)} pairs, median change and 95% confidence interval per metric")
    status = 0
    for (name, event), values in series.items():
        low, median, high = median_interval(values)
        limit = options.max_instructions_increase if event == "instructions" else options.max_cycles_increase
        result, outcome = classify_interval(low, high, limit)
        if outcome == 1 or status == 0:
            status = outcome
        print(f"{name} {event}: {median:+.3f}% [{low:+.3f}%, {high:+.3f}%] limit +{limit:g}% {result}")
    return 0 if options.report_only else status


# Entry point that dispatches to the single-pair or multi-pair path, prints the comparison table,
# regressions, and problems, and maps the outcome to a process exit code.
def main(arguments: Optional[List[str]] = None) -> int:
    options = parse_arguments(arguments)
    try:
        if options.pair:
            return compare_pairs(options)
        baseline_report = load_report(options.baseline)
        candidate_report = load_report(options.candidate)
        baseline = regions_by_name(baseline_report)
        candidate = regions_by_name(candidate_report)
        comparisons, problems = evaluate_pair(baseline_report, candidate_report, options)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        print(f"cannot read report: {error!r}", file=sys.stderr)
        return 2

    print_table(comparisons, options.max_instructions_increase, options.max_cycles_increase)
    for title, names in (
        ("only in baseline", [name for name in baseline if name not in candidate]),
        ("only in candidate", [name for name in candidate if name not in baseline]),
    ):
        if names:
            print(f"{title}: {', '.join(names)}")

    regressions = find_regressions(comparisons, options.max_instructions_increase, options.max_cycles_increase)
    print()
    if not problems and not regressions:
        print("OK: no region grew beyond the limits")
        return 0
    for problem in problems + regressions:
        print(problem)
    return 0 if options.report_only else (2 if problems else 1)


if __name__ == "__main__":
    sys.exit(main())
