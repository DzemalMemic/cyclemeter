# Cyclemeter QuickSort benchmark

This Linux x86-64 study measures the same in-place QuickSort with several PMU interfaces and a wall-clock baseline. It is separate from the A/B sensitivity experiment. No code change is injected.

## What the numbers cover

Each process generates 10000 unsigned 32-bit integers from `std::mt19937(20261226)`. The input is identical in every invocation. The default schedule uses one warm-up sort. Ten consecutive measurements follow. Each one starts with a fresh copy of that input. Every sorted result must equal the reference produced by `std::sort`. An incorrect result aborts the process.

The same `steady_clock` calls surround only the QuickSort body. Time excludes input copying, result verification and tool setup. The PMU regions also include clock reads and the user-side thread-switch checks. Counter boundaries, filtering and calibration differ between tools. The perf controller additionally includes part of its control handshake in the counted region. Smaller cycle or instruction counts alone cannot establish accuracy. The clock baseline still runs the timing and switch checks.

| Interface | How each window is measured |
|---|---|
| Clock only | Wall time with no PMU events |
| Cyclemeter | One sample in a named region with RDPMC, cycles and retired instructions. Both events need exactly one sample. A discarded sample, read failure, coverage gap or migration invalidates that counter pair. |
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

For a direct comparison with prepared regions, add `--prepared` to both host commands
and to `report.py` below. This adds a separate 18-second budget per session for the
`prepared` variant. It calls `prepare_region` on all ten regions before the single
warm-up sort. The original `cyclemeter` variant warms up first and allocates each
region's sample storage on first use. Both count setup time against their budgets
and measure ten sorts per process. The report checks the exact shuffled schedule,
so the flag must match the recorded run.

For the process study, use `--process-study` on both hosts and in `report.py` instead
of `--prepared`. This includes the prepared variant and a separate 18-second
`deferred` variant. Both use one warm-up sort after preparation. The deferred
variant uses a separate `DeferredRecorder` for each sort and flushes all ten
pending samples in order after the loop, before report collection. The budget
includes allocation and flushing. The clock still times only the sort. Counter
windows include instrumentation that can differ between recording paths.

For the branch predictor study, select `--predictor-study` on both hosts and
in `report.py`. It includes all process-study methods and adds three Cyclemeter
variants. Each prepares the regions, generates the same 8192-byte pattern and
runs twelve verified warm-up sorts before the ten recorded sorts.

- `warm` uses the longer warm-up alone.
- `alternating` and `shuffled` each execute four passes over the same bytes
  before each warm-up and recorded sort. Two different bits encode alternating
  and seeded shuffled outcomes. Each pass takes the branch 4096 times.
  Check the build's disassembly for a shared conditional branch in
  `condition_branches` before interpreting this comparison.

The extra work runs before the input copy, outside the clock and PMU windows.
It consumes part of each variant's 18 seconds. Each variant measures a different
prior execution history. A lower dispersion describes repeatability under that
history and does not establish a faster sort or a more accurate counter.

To measure the cost of branch conditioning, use `--branch-cost` for both
`study.py` and `report.py`. This separate Cyclemeter-only schedule includes
`cyclemeter`, `prepared`, `deferred`, `warm`, `shuffled` and `compact`.
The last three use twelve warm-ups. Before each warm-up and each recorded
sort, `shuffled` makes four passes over 8192 bytes. `compact` makes six passes
over 3072 bytes shuffled separately so each pass has 1536 outcomes of each kind.
This reduces the number of data-dependent decisions from 32768 to 18432.
`warm` skips the passes. All setup counts against each method's own 18-second
budget. Compare `valid_per_s` for throughput and the two process statistics
below for repeatability. The original schedules remain available.

In a six-session Ryzen 5 3600XT run, switching from `shuffled` to `compact`
reduced median time per ten-sort process from 31.75 to 30.66 ms and
within-process cycle dispersion from 0.418% to 0.399%. Between-process
dispersion rose from 0.296% to 0.344%, compared with 0.835% for `prepared`.
On the Core i7-7500U, process time fell from 35.33 to 33.73 ms, while
within-process dispersion rose from 0.671% to 0.681%. These comparisons
use the controls in the same run. Keep `shuffled` available when
between-process consistency on AMD matters most.

Use `--hybrid-study` on both hosts and in `report.py` to add a seventh
variant to the branch cost schedule. `hybrid` builds two balanced histories
once per process. Before each of twelve warm-ups and ten recorded sorts,
it runs one shuffled pass over 8192 bytes followed by four passes over a
separately shuffled 3072-byte range. Both phases use the same branch site.
The 20480 decisions run outside the measured region and count against the
variant's 18-second budget. Compare `process_cycles_mad_pct` against 0.3
for each session. A median below 0.3% can still include individual sessions
above the target. Coverage and INCONCLUSIVE rules remain unchanged.

For the memory layout comparison, use `--layout-study` on both hosts and in
`report.py`. All four paths use the compact history, twelve verified warm-ups
and ten timed sorts. Each has its own 18 seconds in each of six sessions.

- `compact` uses the normal stack and input copy.
- `aligned` calls the same measurement function from a wrapper that keeps
  a local `anchor` aligned to 4096 bytes across the call. That alignment
  applies to the anchor. Addresses of other locals can vary by process.
- `reverse` copies 16 unsigned 32-bit elements (64 bytes) at a time,
  starting with elements 9984 through 9999. Each block goes to its original
  offset, so the sort receives the same 10,000 elements in the same order.
- `combined` uses both changes.

The input copy runs before each warm-up and recorded sort, outside the clock
and PMU windows. Its cost still counts against the budget. To compare cost per
process, divide each session's `seconds` by `total / 10`, including rejected
attempts. Check each session's `process_cycles_mad_pct` against 0.3 before
rounding. Coverage and INCONCLUSIVE rules are unchanged.

The additional `processes.csv` table uses the original groups of ten, then rejects
invalid rows within each group. Each process with at least one valid sort has one
vote in the relative MAD of process medians (`process_cycles_mad_pct`). The
`within_cycles_mad_pct` column is the median of the individual processes' relative
MADs. Both use 100 times the median absolute deviation divided by the median.
The first requires two process medians. The second uses only processes with
at least two valid sorts. Clock-only rows have no cycle statistics.
These diagnostics inherit each session's coverage status. The primary result
still uses all valid sorts and the same INCONCLUSIVE rule.

Place the two `samples.jsonl` files under `raw/amd` and `raw/intel`. For the published run each host also has a `repeat-1.jsonl` file. An auxiliary job ran on the same CPU during part of the original first session. That session was replaced in full on both hosts, before comparing tool outcomes. The replacement used the same executable, input, shuffle seed and 18-second budget after the main run and a 20-second pause. Original samples remain available for audit. No rows from the affected session enter the replacement. Sessions 2 through 6 are unchanged.

Plotting requires Matplotlib. Omit `--repeat-first` to see the original uncorrected series or to analyze a new uninterrupted run.

```sh
python3 -B "$study/report.py" raw out --repeat-first
python3 -B "$study/plot.py" out
```

## SMT and CPU frequency study on Linux x86-64

Build the helper alongside the existing `quicksort` executable. The example
uses logical CPUs 2 and 8 on one physical core and CPU 4 on another. Check
`lscpu -e=CPU,CORE,SOCKET` and substitute the local CPU IDs on each host.
All three IDs must be distinct, non-negative and in the controller's
initial CPU affinity mask. In this example the kernel's
`cpu2/topology/thread_siblings_list` under `/sys/devices/system/cpu/`
must contain exactly CPUs 2 and 8. CPU 4 must be outside that pair.
After these checks the controller pins itself to CPU 2.

```sh
g++ -std=c++17 -O2 -Wall -Wextra -Werror "$study/smt_exec.cpp" -o smt_exec
python3 -B "$study/smt_study.py" amd 2 8 4 --check
python3 -B "$study/smt_study.py" amd 2 8 4
```

The `--check` command runs a real trial for each condition. It needs at least one usable window per condition, including positive cycles and instructions. A failed condition gives exit status 1. Check mode stops before opening `samples.jsonl`. A full run repeats these checks, aborts on failure and creates `samples.jsonl` exclusively. Use a fresh working directory per host to preserve earlier sessions.

Use `intel` for the Intel host. Save each host's `samples.jsonl` in its own
directory under `raw` and run the existing audit with the matching schedule.

```sh
PYTHONPATH="$study" python3 -B - <<'PY'
from pathlib import Path
from report import report
from smt_study import METHODS
report(Path("raw"), Path("out"), methods=METHODS)
PY
```

Every condition starts a fresh `./quicksort compact` process. The direct
`compact` control measures the original cost. Use `launcher` as the control for
the other conditions, which start the same executable through `smt_exec`.

- `high` and `low` request task utilization clamps of 1024 and 512.
  Hardware frequency can differ from the request.
- `isolated` requests a private Linux core scheduling group. SMT stays enabled.
  Unrelated tasks can still preempt the worker. `isolated_high` also requests 1024.
- `other_core`, `sibling` and `same_cpu` add one competing process on a
  separate core, the other thread of the same core, or the same logical CPU.
  `isolated_busy` combines the sibling load with private core scheduling.
  The competitor targets 800 microseconds of arithmetic every 4 milliseconds.
  Scheduling can delay those bursts. The controller closes its pipe and waits
  for the competitor after each process. It waits up to three seconds for the ready
  byte and two seconds for shutdown before killing a stalled helper and raising the
  timeout. The load process has its own ten-second deadline. An early exit or
  nonzero status fails the attempt.

The kernel must support core scheduling and task utilization clamping. Each
method gets 18 seconds in each of six sessions, including helper startup and
cleanup. Interrupted attempts count against the budget. Fewer than 24 valid
sorts or less than 90% valid coverage in any session makes the method
INCONCLUSIVE on that host. The diagnostic study changes no host settings.

For example, suppose `same_cpu` runs five processes of ten sorts per
session. In five sessions all 50 sorts are valid. In the sixth, 44 of 50
are valid. The combined coverage is `294 / 300 = 98%`. The sixth session
has only 88% coverage, so `report.py` records five eligible sessions and
marks `same_cpu` as `INCONCLUSIVE` on that host. A session with 45 of 50
valid sorts would pass both thresholds.
