#!/usr/bin/env python3
"""Run two JSON-producing commands on one Linux CPU in alternating order, then compare paired reports."""

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import time


def parse_cpu_list(text):
    result = set()
    for part in text.strip().split(","):
        bounds = part.split("-")
        if len(bounds) > 2 or not all(value.isdigit() for value in bounds):
            raise ValueError("invalid CPU list")
        start, end = int(bounds[0]), int(bounds[-1])
        if start > end:
            raise ValueError("reversed CPU range")
        result.update(range(start, end + 1))
    return result


def sibling_cpus(cpu):
    path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
    try:
        return parse_cpu_list(path.read_text()) - {cpu}
    except (OSError, ValueError):
        return None


def cpu_times():
    result = {}
    for line in Path("/proc/stat").read_text().splitlines():
        fields = line.split()
        if fields and fields[0].startswith("cpu") and fields[0][3:].isdigit() and len(fields) >= 9:
            times = [int(field) for field in fields[1:9]]
            # Guest time is already included in user/nice. Steal counts as unavailable time.
            result[int(fields[0][3:])] = (sum(times), times[3] + times[4])
    return result


def busy_percentages(start, end):
    result = {}
    for cpu in start.keys() & end.keys():
        total = end[cpu][0] - start[cpu][0]
        idle = end[cpu][1] - start[cpu][1]
        if total > 0 and 0 <= idle <= total:
            result[cpu] = 100 * (total - idle) / total
    return result


def select_cpu(allowed, loads, siblings):
    scores = []
    for cpu in allowed:
        family = {cpu} | (siblings.get(cpu) or set())
        if family <= loads.keys():
            scores.append((sum(loads[index] for index in family), loads[cpu], cpu))
    if not scores:
        raise ValueError("no CPU has a complete utilization sample")
    return min(scores)[-1]


def resolve_cpu(value):
    if not hasattr(os, "sched_getaffinity"):
        raise ValueError("Linux CPU affinity required")
    allowed = os.sched_getaffinity(0)
    if value == "auto":
        siblings = {cpu: sibling_cpus(cpu) for cpu in allowed}
        start = cpu_times()
        time.sleep(0.25)
        cpu = select_cpu(allowed, busy_percentages(start, cpu_times()), siblings)
        print(f"Selected CPU {cpu} from a 250 ms utilization sample", file=sys.stderr)
        return cpu
    cpu = int(value)
    if cpu not in allowed:
        raise ValueError("select a Linux CPU in the current affinity mask")
    return cpu


def host_info(cpu):
    for block in Path("/proc/cpuinfo").read_text().split("\n\n"):
        fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        fields = {key.strip(): value.strip() for key, value in fields.items()}
        if fields.get("processor") == str(cpu):
            break
    else:
        raise ValueError(f"no CPU {cpu} in /proc/cpuinfo")
    governor = Path(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor")
    siblings = sibling_cpus(cpu)
    return {"cpu": cpu, "smt_siblings": sorted(siblings) if siblings is not None else None, "model": fields.get("model name", platform.machine()),
            "kernel": platform.release(), "machine": platform.machine(),
            "hypervisor_flag": "hypervisor" in fields.get("flags", "").split(),
            "governor": governor.read_text().strip() if governor.exists() else None}


def interrupt_count(path, cpu):
    """Sum per-CPU rows only. Global rows such as ERR have no CPU column."""
    try:
        lines = Path(path).read_text().splitlines()
        header = lines[0].split()
        index = header.index(f"CPU{cpu}")
    except (OSError, ValueError, IndexError):
        return None
    counts = []
    for line in lines[1:]:
        label, _, fields = line.partition(":")
        columns = fields.split()
        if label.strip() not in ("ERR", "MIS") and len(columns) >= len(header) and columns[index].isdigit():
            counts.append(int(columns[index]))
    return sum(counts) if counts else None


def cpu_snapshot(cpu):
    directory = Path(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq")

    def read_counter(name):
        try:
            return int((directory / name).read_text())
        except (OSError, ValueError):
            return None

    siblings = sibling_cpus(cpu)
    try:
        times = cpu_times() if siblings else {}
    except (OSError, ValueError):
        times = {}
    sibling_times = {i: times[i] for i in siblings} if siblings and siblings <= times.keys() else None
    return {"sibling_times": sibling_times,
            "frequency_khz": read_counter("scaling_cur_freq"),
            "frequency_transitions": read_counter("stats/total_trans"),
            "interrupts": interrupt_count("/proc/interrupts", cpu),
            "softirqs": interrupt_count("/proc/softirqs", cpu)}


def noise_summary(start, end):
    first, last = start["frequency_khz"], end["frequency_khz"]
    result = {"start_khz": first, "end_khz": last,
              "frequency_change_percent": 100 * abs(last - first) / first if first and last else None}
    first_times, last_times = start.get("sibling_times"), end.get("sibling_times")
    result["smt_busy_percent"] = None
    if first_times and last_times and first_times.keys() == last_times.keys():
        loads = busy_percentages(first_times, last_times)
        if loads.keys() == first_times.keys():
            result["smt_busy_percent"] = max(loads.values())
    for name in ("interrupts", "softirqs", "frequency_transitions"):
        a, b = start[name], end[name]
        result[name] = b - a if a is not None and b is not None and b >= a else None
    return result


def collect_pair(options, commands, pair, *, object_pairs_hook=None):
    paths = {}
    order = ("before", "after") if pair % 2 else ("after", "before")
    for position, side in enumerate(order, 1):
        command = commands[side]
        binary = shutil.which(command[0])
        if binary is None:
            raise ValueError(f"executable not found: {command[0]}")
        fingerprint = hashlib.sha256(Path(binary).read_bytes()).hexdigest()
        host = host_info(options.cpu)
        started = datetime.datetime.now(datetime.timezone.utc).isoformat()
        initial = cpu_snapshot(options.cpu)
        start = time.monotonic_ns()
        result = subprocess.run(["taskset", "-c", str(options.cpu), *command], check=True,
                                stdout=subprocess.PIPE, timeout=options.timeout)
        duration = time.monotonic_ns() - start
        noise = noise_summary(initial, cpu_snapshot(options.cpu))
        report = json.loads(result.stdout, object_pairs_hook=object_pairs_hook)
        report["environment"]["host"] = host
        report["run"] = {"noise": noise, "pair": pair, "side": side, "position": position, "started": started,
                         "elapsed_ns": duration, "executable_sha256": fingerprint}
        paths[side] = options.output / f"{pair:03d}-{side}.json"
        paths[side].write_text(json.dumps(report, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    return paths


def run(options):
    options.cpu = resolve_cpu(options.cpu)
    if options.pairs < 6:
        raise ValueError("at least 6 pairs are required")
    commands = {"before": shlex.split(options.before), "after": shlex.split(options.after)}
    if not all(commands.values()):
        raise ValueError("both commands are required")
    options.output.mkdir(parents=True, exist_ok=False)
    arguments = []
    for pair in range(1, options.pairs + 1):
        paths = collect_pair(options, commands, pair)
        if pair > 1:
            arguments.append("--pair")
        arguments.extend([str(paths["before"]), str(paths["after"])])
    compare = Path(__file__).resolve().with_name("compare_reports.py")
    if not compare.exists():
        compare = compare.with_name("cyclemeter-compare")
    return subprocess.run([sys.executable, str(compare), *arguments, *options.compare_options]).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", required=True, help="logical CPU number or auto")
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--timeout", type=int, default=300, help="seconds per command")
    parser.add_argument("--output", required=True, type=Path, help="new directory for all JSON reports")
    parser.add_argument("before", help="quoted command, executed without a shell")
    parser.add_argument("after", help="quoted command, executed without a shell")
    parser.add_argument("compare_options", nargs=argparse.REMAINDER, help="cyclemeter-compare options")
    try:
        return run(parser.parse_args())
    except (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(f"measurement failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
