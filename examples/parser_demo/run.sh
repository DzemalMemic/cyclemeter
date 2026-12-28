#!/usr/bin/env bash
# Render the recorded pair summaries offline or build and compare the live parser variants on Linux
# in a fresh output directory.
set -euo pipefail

mode=live
case ${1:-} in
    --recorded|--stages)
        mode=${1#--}
        shift
        ;;
esac
if (( $# > 1 )); then
    printf 'Usage: %s [--recorded | --stages] [new-output-directory]\n' "$0" >&2
    exit 2
fi

demo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source_dir=$(cd -- "$demo_dir/../.." && pwd)
if [[ $mode != recorded && $(uname -s) != Linux ]]; then
    printf 'Live hardware-counter comparison requires Linux. Run with --recorded to preview the report.\n' >&2
    exit 2
fi
if (( $# == 1 )); then
    mkdir -- "$1"
    run_dir=$(cd -- "$1" && pwd)
else
    run_dir=$(mktemp -d "$PWD/build-parser-demo.XXXXXXXX")
fi

if [[ $mode == recorded ]]; then
    python3 "$source_dir/tools/cyclemeter_cli.py" report \
        "$demo_dir/recorded/aa.json" "$demo_dir/recorded/ab.json" --output "$run_dir/report.html"
    printf 'Recorded Linux report: %s/report.html\n' "$run_dir"
    exit 0
fi

cmake -S "$source_dir" -B "$run_dir/library" -DCMAKE_BUILD_TYPE=Release \
    -DCYCLEMETER_BUILD_EXAMPLES=OFF -DCYCLEMETER_BUILD_BENCHMARKS=OFF \
    -DCMAKE_INSTALL_PREFIX="$run_dir/install" -DCMAKE_INSTALL_BINDIR=bin
cmake --build "$run_dir/library" --config Release --parallel 2
cmake --install "$run_dir/library" --config Release

targets=(parser_baseline parser_candidate)
regions=(--region parse_records)
if [[ $mode == stages ]]; then
    targets=(parser_stages_baseline parser_stages_candidate)
    regions=(--region find_commas --region validate_digits --region convert_numbers)
fi

cmake -S "$demo_dir" -B "$run_dir/example" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_PREFIX_PATH="$run_dir/install"
cmake --build "$run_dir/example" --config Release --parallel 2 --target "${targets[@]}"

cd -- "$run_dir"
status=0
./install/bin/cyclemeter compare "./example/${targets[0]}" "./example/${targets[1]}" \
    "${regions[@]}" --max-cycles-increase 10% --max-pairs 24 \
    --output comparison || status=$?
if [[ -f comparison/report.html ]]; then
    printf 'HTML report: %s/comparison/report.html\n' "$run_dir"
fi
exit "$status"
