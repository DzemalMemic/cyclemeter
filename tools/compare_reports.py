#!/usr/bin/env python3
"""Compare two cyclemeter JSON reports and fail when a region became more expensive.

Instructions are compared by their mean: the same code executes practically the same number of
instructions on every run, so a small limit is enough. Cycles are compared by their median and need
a wider limit, because caches, branch prediction and neighbours make them vary from run to run.

Use the coverage options to require specific regions, events and sample counts.

The exit status is 0 when comparable results stay within limits, 1 for a regression, and 2 for an unreadable
report or an incomplete or incompatible measurement.
"""

import argparse
import json
import math
import sys
from typing import Dict, List, NamedTuple, Optional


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

    def exceeds(self, limit_percent: float) -> bool:
        return self.percent is not None and self.percent > limit_percent


class RegionComparison(NamedTuple):
    name: str
    instructions: Change
    cycles: Change


def load_report(path: str) -> dict:
    with open(path, encoding="utf-8") as report_file:
        return json.load(report_file)


def regions_by_name(report: dict) -> Dict[str, dict]:
    regions = {}
    for region in report["regions"]:
        name = region["name"]
        if name in regions:
            raise ValueError(f"duplicate region {name!r}")
        regions[name] = region
    return regions


def kernel_modes(report: dict) -> set:
    environment = report.get("environment", {})
    worker_modes = {
        worker["kernel_mode_counted"]
        for worker in environment.get("worker_counters", [])
        if any(sample_count(event) for event in worker["events"].values())
    }
    return worker_modes or {environment.get("kernel_mode_counted", False)}


def event_summary(region: dict, event: str, scope: str = "primary") -> dict:
    prefix = "kernel_" if scope == "kernel" else ""
    if event == "cycles":
        return region.get(prefix + "cycles", {})
    return region.get(prefix + "events", {}).get(event, {})


def sample_count(summary: dict) -> int:
    count = summary.get("samples", 0)
    if type(count) is not int or count < 0:
        raise ValueError(f"invalid sample count {count!r}")
    return count


def comparison_value(region: dict, event: str, statistic: str, scope: str) -> Optional[float]:
    summary = event_summary(region, event, scope)
    if sample_count(summary) == 0:
        return None
    value = summary[statistic]
    if not math.isfinite(value) or value < 0:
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


def format_value(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:,.0f}"


def format_change(change: Change, limit_percent: float) -> str:
    if change.percent is None:
        return f"{'n/a':>11} "
    marker = "!" if change.exceeds(limit_percent) else " "
    rounded = round(change.percent, 2) + 0.0  # adding zero turns -0.0 into 0.0
    return f"{rounded:+9.2f} %{marker}"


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


def required_regions(baseline: Dict[str, dict], options: argparse.Namespace) -> List[str]:
    if options.require_region:
        return list(dict.fromkeys(options.require_region))
    return [
        name for name, region in baseline.items()
        if any(sample_count(event_summary(region, event, options.counter_scope))
               for event in ("instructions", "cycles"))
    ]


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


def worker_regions(report: dict) -> Dict[str, List[dict]]:
    regions = {}
    for worker in report.get("environment", {}).get("worker_counters", []):
        for region in worker.get("regions", []):
            regions.setdefault(region["name"], []).append(region)
    return regions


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


def positive_count(argument: str) -> int:
    value = int(argument)
    if value < 1:
        raise argparse.ArgumentTypeError("minimum sample count must be positive")
    return value


def percentage(argument: str) -> float:
    value = float(argument)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("percentage must be finite and nonnegative")
    return value


def coverage_percentage(argument: str) -> float:
    value = percentage(argument)
    if value > 100:
        raise argparse.ArgumentTypeError("counter coverage must be between 0 and 100")
    return value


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
    return parser.parse_args(arguments)


def main(arguments: Optional[List[str]] = None) -> int:
    options = parse_arguments(arguments)
    try:
        baseline_report = load_report(options.baseline)
        candidate_report = load_report(options.candidate)
        baseline = regions_by_name(baseline_report)
        candidate = regions_by_name(candidate_report)
        required = required_regions(baseline, options)
        comparisons = compare({name: baseline[name] for name in required if name in baseline},
                              candidate, options.counter_scope)
        problems = coverage_problems(baseline, candidate, required, options,
                                     worker_regions(baseline_report), worker_regions(candidate_report))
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
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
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
