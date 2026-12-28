#!/bin/bash
# In a fresh directory, rotate the leaf modes across twelve rounds and record tick costs before
# running the window experiment.
set -euo pipefail
umask 077
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1 CYCLEMETER_COUNTER_ACCESS=user_space
source_dir=$(cd "$(dirname "$0")" && pwd)
export PYTHONPATH="$source_dir/../../tools"
if [[ -e series.status || -e ticks.csv || -e session-1.jsonl ]]; then
    echo 'Run in a fresh directory with the windows and leaf executables.' >&2
    exit 1
fi
trap 'echo $? >series.status' EXIT
echo 'Synthetic tick global 1/100'
echo round,mode,ns,p99_ns,p999_ns,p9999_ns,n_observed,obs_p50_ns,obs_p90_ns,measured,skipped,discarded,cycles_count,instructions_count,latency_count,checksum >ticks.csv
modes=(off standard candidate deferred)
for round in {1..12}; do
    for position in {0..3}; do
        mode=${modes[(round+position)%4]}
        row=$(./leaf "$mode" "$((1700003+round*323249))") || { echo "tick failed $mode"; exit 1; }
        echo "$round,$mode,$row" >>ticks.csv
    done
done
echo 'Validating window sizes'
python3 -BSu "$source_dir/experiment.py"
echo 'Completed'
