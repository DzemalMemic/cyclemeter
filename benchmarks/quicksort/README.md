# Cyclemeter QuickSort benchmark

This Linux x86-64 study measures the same in-place QuickSort with several PMU interfaces and a wall-clock baseline. It is separate from the A/B sensitivity experiment. No code change is injected.

## What the numbers cover

Each process generates 10000 unsigned 32-bit integers from `std::mt19937(20261226)`. The input is identical in every invocation. There is one warm-up sort. Ten consecutive measurements follow. Each one starts with a fresh copy of that input. Every sorted result must equal the reference produced by `std::sort`. An incorrect result aborts the process.

The same `steady_clock` calls surround only the QuickSort body. Time excludes input copying, result verification and tool setup. The PMU regions also include clock reads and the user-side thread-switch checks. Counter boundaries, filtering and calibration differ between tools. The perf controller additionally includes part of its control handshake in the counted region. Smaller cycle or instruction counts alone cannot establish accuracy. The clock baseline still runs the timing and switch checks.

| Interface | How each window is measured |
|---|---|
| Clock only | Wall time with no PMU events |
| Cyclemeter | One sample in a named region with RDPMC, cycles and retired instructions. A missing sample, counter failure, coverage gap or migration invalidates that counter pair. |
| Google Benchmark | One iteration and one repetition per registered benchmark, requesting CYCLES and INSTRUCTIONS. The driver checks invocation order. |
| ankerl::nanobench | One epoch, one iteration, performance counters enabled. The driver checks the number of calls. |
| PAPI | PAPI_TOT_CYC and PAPI_TOT_INS in the user domain |
| LIKWID Marker API | One registered marker per sort with two architecture-specific events on the perf_event backend |
| perf stat | One group of user cycles and instructions per sort. A controller on a separate CPU attaches to the same workload thread, with enable and disable acknowledgements and a 100% running-time requirement. |

## Protocol and coverage

Each session assigns 18 seconds to each method. The driver shuffles the unfinished methods each round. The last process crossing the budget finishes. Startup, setup, rejected samples and subprocess communication consume budget. The preflight and 20-second pauses between sessions are outside it. A preflight requires at least one usable sample in ten from each selected method. The full study stops if any required method fails.

One JSONL record contains the session, method, elapsed seconds and ten arrays of nanoseconds, cycles, instructions and a quiet flag. A window passes when latency is positive, both per-thread context-switch counts are unchanged around the sort, and both PMU events are positive for a counter-enabled method. This check cannot rule out all interruptions in the surrounding tool machinery. Missing counters are blank in the first-ten table. Rejected attempts remain in the raw records.

* `first-ten.csv` preserves all ten rows from the first recorded process per method on each host, in order. No missing window is replaced.
* `sessions.csv` reports sample counts, medians, nearest-rank p95, and median absolute deviation divided by the median as a percentage. A descriptive session requires at least 24 valid windows and 90% coverage.
* `summary.csv` gives the median of the six session statistics with equal session weights. Span is the range of the six medians divided by their median. Throughput divides all accepted sorts by the total budget actually consumed. A single session below the coverage requirement marks the method INCONCLUSIVE. Any displayed values for that method are descriptive only.

One fixed input measures repeatability on that input. The recorded latencies do not measure the runtime overhead of inserting an empty region. Each host can change frequency and predictor state between processes. These measurements cannot establish a global tool ranking or sensitivity to a 0.01% change.

## Reproduction

Build from the repository root with C++17, Google Benchmark compiled with libpfm support, libpfm, PAPI, LIKWID built against perf_event, and the ankerl::nanobench header on the include path. Ensure the matching shared libraries and perf executable are available on the runtime path. A normal build of Cyclemeter does not need these optional dependencies.

```sh
cmake -S . -B build-sort -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
    -DCYCLEMETER_BUILD_BENCHMARKS=OFF -DCYCLEMETER_BUILD_EXAMPLES=OFF
cmake --build build-sort --target cyclemeter
g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Werror -Iinclude \
    benchmarks/quicksort/compare.cpp build-sort/libcyclemeter.a \
    -lbenchmark -llikwid -lpapi -lpfm -pthread -o quicksort
g++ -std=c++17 -O2 -Wall -Wextra -Werror benchmarks/quicksort/test_quicksort.cpp -o test_quicksort
./test_quicksort
python3 -B -m unittest discover -s benchmarks/quicksort
```

Use an empty working directory on each host with a copy of the same `quicksort` binary. Set `study` to the absolute path of this benchmark directory. With permission for all six PMU interfaces, run the corresponding command on each machine. The CPU numbers refer to the two study hosts. The workload and perf controller need different physical cores.

```sh
# Ryzen 5 3600XT
taskset -c 2 python3 -BSu "$study/study.py" amd 2 4
# Core i7-7500U, on the other machine
taskset -c 3 python3 -BSu "$study/study.py" intel 3 0
```

Place the two `samples.jsonl` files under `raw/amd` and `raw/intel`. For the published run each host also has a `repeat-1.jsonl` file. An auxiliary job ran on the same CPU during part of the original first session. That session was replaced in full on both hosts, before comparing tool outcomes. The replacement used the same executable, input, shuffle seed and 18-second budget after the main run and a 20-second pause. Original samples remain available for audit. No rows from the affected session enter the replacement. Sessions 2 through 6 are unchanged.

Plotting requires Matplotlib. Omit `--repeat-first` to see the original uncorrected series or to analyze a new uninterrupted run.

```sh
python3 -B "$study/report.py" raw out --repeat-first
python3 -B "$study/plot.py" out
```
