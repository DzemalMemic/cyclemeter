#!/bin/bash
set -euo pipefail

build_dir=${1:?usage: bash scripts/verify-pmu.sh BUILD_DIR}
benchmark="$build_dir/benchmarks/cyclemeter_accuracy"
status=0

for backend in system_call user_space; do
    export CYCLEMETER_COUNTER_ACCESS=$backend
    if ! python3 - "$benchmark" "$backend" <<'PY'
import json
import subprocess
import sys

benchmark, expected = sys.argv[1:]


# Run the accuracy binary with a bounded wait and decode its JSON so the script can verify both
# ordinary and automatic batch measurements.
def measure(*options):
    output = subprocess.check_output([benchmark, *options], text=True, timeout=30)
    return json.loads(output)


# Fail the current backend check on fallback so the verifier cannot silently count a different
# counter path as tested.
def require_backend(actual):
    if actual != expected:
        raise SystemExit(f"Expected {expected} hardware counters, got {actual}")


report = measure("1000", "600", "measure", "8")
require_backend(report["environment"]["counter_access"])
region, = report["regions"]
if any(region["events"][event]["samples"] == 0 for event in ("instructions", "cycles")):
    raise SystemExit(f"No hardware samples from {expected}")

short = measure("10", "180", "short", "auto")
require_backend(short["backend"])
if short["samples"] != 180 or short["step"] < 1:
    raise SystemExit(f"Incomplete automatic batch measurement from {expected}")
print(f"Verified {expected} on ordinary regions and automatic batches")
PY
    then
        status=1
        continue
    fi
    CYCLEMETER_REQUIRE_SPLIT_COUNTERS=1 ctest --test-dir "$build_dir" --output-on-failure --no-tests=error || status=1
done
exit "$status"
