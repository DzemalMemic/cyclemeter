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


def host_info(cpu):
    for block in Path("/proc/cpuinfo").read_text().split("\n\n"):
        fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        fields = {key.strip(): value.strip() for key, value in fields.items()}
        if fields.get("processor") == str(cpu):
            break
    else:
        raise ValueError(f"no CPU {cpu} in /proc/cpuinfo")
    governor = Path(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor")
    return {"cpu": cpu, "model": fields.get("model name", platform.machine()),
            "kernel": platform.release(), "machine": platform.machine(),
            "hypervisor_flag": "hypervisor" in fields.get("flags", "").split(),
            "governor": governor.read_text().strip() if governor.exists() else None}


def run(options):
    if not hasattr(os, "sched_getaffinity") or options.cpu not in os.sched_getaffinity(0):
        raise ValueError("select a Linux CPU in the current affinity mask")
    if options.pairs < 6:
        raise ValueError("at least 6 pairs are required")
    commands = {"before": shlex.split(options.before), "after": shlex.split(options.after)}
    if not all(commands.values()):
        raise ValueError("both commands are required")
    options.output.mkdir(parents=True, exist_ok=False)
    arguments = []
    for pair in range(1, options.pairs + 1):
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
            start = time.monotonic_ns()
            result = subprocess.run(["taskset", "-c", str(options.cpu), *command], check=True,
                                    stdout=subprocess.PIPE, timeout=options.timeout)
            duration = time.monotonic_ns() - start
            report = json.loads(result.stdout)
            report["environment"]["host"] = host
            report["run"] = {"pair": pair, "side": side, "position": position, "started": started,
                             "elapsed_ns": duration, "executable_sha256": fingerprint}
            paths[side] = options.output / f"{pair:03d}-{side}.json"
            paths[side].write_text(json.dumps(report, allow_nan=False, indent=2) + "\n", encoding="utf-8")
        if pair > 1:
            arguments.append("--pair")
        arguments.extend([str(paths["before"]), str(paths["after"])])
    compare = Path(__file__).resolve().with_name("compare_reports.py")
    if not compare.exists():
        compare = compare.with_name("cyclemeter-compare")
    return subprocess.run([sys.executable, str(compare), *arguments, *options.compare_options]).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", required=True, type=int)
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
