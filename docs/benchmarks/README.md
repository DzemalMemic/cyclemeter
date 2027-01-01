# Benchmark data

[How the estimators work](../short-operations.md) explains batch costs and adaptive A/A calibration.
The [measurement guide](../measurement-guide.md) connects the experiments to the library and CLI.

[Cycle stability and physical regressions](execution-variance/stage/stability/README.md)
compares one and two extra iterations with exact ±0.01% cycle replays on
Intel branching and AMD memory. It includes a paired check for
changes in miss counts that could otherwise look like a slowdown.
The [follow-up on five missed regressions](execution-variance/stage/stability/agreement/README.md)
checks the revised rule on the original captures and six fresh sessions per CPU.

[Measuring the last 64 steps](execution-variance/stage/README.md)
compares whole-window and local cycle changes for steady, reversed and
intermittent extra work on Intel branching and AMD memory.

[Cycle changes at comparable miss counts](execution-variance/miss-contrast/README.md)
compares primary and offline intervals on identical pinned captures.
It includes physical controls and replays where small changes in misses
obscure a uniform slowdown.

[Physical SMT isolation and frequency limits](execution-variance/placement/physical/README.md)
compares paired references and offline siblings on Intel and AMD. It includes
clock readings, restoration checks and physical and simulated changes.

[CPU placement, SMT contention and frequency](execution-variance/placement/README.md)
compares six scheduling policies on Intel branching and AMD memory.
It reports accepted attempts, switch losses, endpoint frequency spreads
and sensitivity to ±0.01% changes in cycles.

[Balancing adjacent A/B groups](execution-variance/mirrored/README.md)
compares branch-miss variation and paired cycle costs using the same
executable on Intel and AMD without predictor preparation.

[Branch history before A/B windows](execution-variance/branch-history/README.md)
compares plain and prepared crossover in six sessions per host. It reports
miss dispersion, sensitivity to 0.01% cycle changes and intermittent regressions.

[Within-group lags](execution-variance/lags/README.md) compares 18-second
cycle sensitivity with real extra work and intermittent delays on fresh
Intel branch and AMD memory sessions.

[Periodic slowdowns and A/B order](execution-variance/phase/README.md)
compares continuous and intermittent extra work on Intel branching and
AMD memory, with separate cycle replays and per-offset diagnostics.

[Paired RDPMC reads](execution-variance/paired-reads/README.md) measures
empty blocks with two and four counters, separates cycle scatter within and
between processes, and tests a uniform-shift diagnostic on fresh sessions.

[Slow-window spacing](execution-variance/spacing/README.md) checks 96 rank
boundaries for abrupt changes alongside absolute cycle costs. It compares
abrupt, gradual, isolated and uniform delays on both CPUs.

[Intermittent regressions](execution-variance/intermittent/README.md) shows
how a change in one group out of eight can disappear in an overall estimate.
It reports the cost of the slowest eighth, untrimmed cycle counts and each
group position alongside uniform ±0.01% replays.

[Worst-session sensitivity](execution-variance/walsh/README.md) compares the
primary sign interval and a signed-rank diagnostic on identical process
votes. It separates exact ±0.01% replays from physical changes.

[Crossover schedules](execution-variance/crossover/README.md) tests when to reverse
A and B and compares the robust estimate with untrimmed cycle totals.

[Direct calls](execution-variance/direct/README.md) compares the same workloads with
and without the dispatcher and tests sensitivity to delays in slow windows.

[Branch misses and pair preparation](execution-variance/paired/README.md) compares three
four-counter variants on the same branch and memory workloads. The [warm-up study](execution-variance/residency/README.md)
isolates the effect of delaying validation. [Two-event tuning](tuning/README.md)
covers the separate adaptive-window protocol and QuickSort controls.

[Measurement quality](quality/README.md) covers the two-event path, sampled ticks,
QuickSort repeatability and adaptive controls across six sessions on each host.

[Adaptive A/B windows and deferred recording](adaptive-windows/README.md) describes the
earlier Cyclemeter-only measurements and links to a separate
[six-tool comparison](adaptive-windows/six-tools/README.md).

The [Intel quartet estimator benchmark](intel-quartets/README.md) compares the two estimators
using the same windows across six sessions.

See the [same-process AMD and Intel comparison](same-process/README.md) for the two-host
benchmark, the AMD arithmetic repeat and the counter diagnostic.

The [earlier pooled comparison](six-tools/README.md) adds separate precision and detection
figures for both hosts.

These figures describe the stated host, build and workloads. Use a new run to evaluate
other hardware or revisions.

## Portable instrumentation overhead

[Instrument timings](instrument-overhead.csv) are 11 independent invocations of
`cyclemeter_instrument_benchmark` at revision `be798d9`, built in Release mode with Apple
Clang 21 on an Apple M4 running macOS 26.6.2. Cyclemeter used its portable backend with
hardware counters unavailable. Each input value is that invocation's average wall time
per empty begin/end pair. Separate rows show measured and sampled-out pairs. Diamonds mark the median across invocations.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCYCLEMETER_FORCE_PORTABLE=ON
cmake --build build --target cyclemeter_instrument_benchmark
./build/benchmarks/cyclemeter_instrument_benchmark
```

## Cyclemeter, perf stat and LIKWID

The December 22, 2026 comparison ran on a physical AMD Ryzen 5 3600XT pinned to logical CPU 2,
with Linux 6.14.0-37-generic, the `schedutil` governor, GCC 14.2.0 Release with `-Werror`,
`perf` 6.14.11 and LIKWID 5.5.2. LIKWID used the `perf_event` backend with a local change to
recognize the effective `CAP_PERFMON` capability. The kernel permission policy stayed in effect.

### Agreement and repeatability

[Reference pairs](reference-pairs.csv) contain all 72 comparisons from the clean Cyclemeter
`e12506e` build. Each row gives average user-mode cycles and instructions per batch at
workload lengths R and 2R. Each workload has 24 pairs and 2,000 timed batches per invocation.
The fixed batches contain 2,048, 128 and 8 operations at 10, 100 and 1,000 base rounds.

Cyclemeter RDPMC and the [LIKWID Marker API](https://github.com/RRZE-HPC/likwid/wiki/LikwidMarkerAPI)
measure each batch. [`perf stat`](https://man7.org/linux/man-pages/man1/perf-stat.1.html) uses
one acknowledged counting window around the batch loop. Each tool runs in its own process.
Cyclemeter retained 1,998 to 2,000 batches per invocation, and all accepted `perf stat` counts
had full coverage. Scheduling, frequency and measurement boundaries contribute to differences.

Each cycle increment is the count at 2R minus the count at R. The upper panels of the chart show
the percentage difference from the paired `perf stat` increment. The lower panels show each
increment's percentage distance from that tool's median at the same workload. Diamonds mark
medians. Read each panel's scale separately. Relative MAD is the median absolute deviation
divided by the tool's median increment, expressed as a percentage.

| Base rounds | Cyclemeter median vs `perf stat` | LIKWID median vs `perf stat` | Cyclemeter relative MAD | `perf stat` relative MAD | LIKWID relative MAD |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | +0.2763% | +0.5122% | 0.3695% | 0.4733% | 0.3842% |
| 100 | +0.0047% | +0.1251% | 0.0979% | 0.1153% | 0.0600% |
| 1,000 | +0.0082% | +0.0012% | 0.0600% | 0.0475% | 0.1751% |

The 90th percentile of absolute Cyclemeter differences relative to `perf stat` was **1.67%**,
**0.45%** and **0.40%** at the three lengths. For LIKWID it was **1.98%**, **0.37%** and **0.26%**.
Agreement measures the difference between instruments on this host. Repeatability measures
the spread of independent runs using the same instrument.

To repeat the reference comparison, build `cyclemeter_accuracy` in Release mode with
`-DCYCLEMETER_BENCHMARK_LIKWID=ON` and a LIKWID `perf_event` build. Use the corresponding
batch sizes for the other workloads.

```sh
CYCLEMETER_COUNTER_ACCESS=user_space python3 benchmarks/perf_reference.py build/benchmarks/cyclemeter_accuracy \
  --cpu 2 --perf-window controlled --rounds 10 --batch 2048 \
    --pairs 24 --samples 2000 --likwid required --output reference-10.json
```

The reference driver alternates the order of the complete list of tools and workload sizes on successive trials. Within a trial, the sample count and batch size stay fixed while the inner work doubles. [`cyclemeter_accuracy`](../../benchmarks/accuracy.cpp) also provides a `capabilities` query and Linux reference modes. `timed-plain` times plain work. The `controlled` and `timed-perf` modes need the command and acknowledgement file descriptors supplied by the perf driver as the two arguments following the batch size.

### Per-block overhead

[Reference overhead](reference-overhead.csv) contains all 24 timed sets at each workload.
Each set ran a plain loop and each instrument in a fresh process, with all 24 tool orders
represented at each length. Each process timed 16,384 calls to the warmed workload with one
measurement window per call. Wall time covers each tool's measurement operations and the work.
Warmup, initialization and report generation are outside the timed loop.

The chart shows the instrumented wall time minus the plain wall time in the same set, on a
shared symmetric logarithmic scale. For `perf stat`, the measurement includes two acknowledged
control requests per block, with controller and workload on CPU 2. This measures repeated
block-boundary control. The agreement experiment above amortizes one `perf stat` window over
the entire batch loop.

| Rounds | Plain median | Cyclemeter median added | LIKWID median added | `perf stat` median added |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 8.9 ns | 128.5 ns | 26.97 µs | 56.05 µs |
| 100 | 137.8 ns | 129.1 ns | 27.03 µs | 55.94 µs |
| 1,000 | 1,426.6 ns | 128.2 ns | 27.00 µs | 55.24 µs |

Use the LIKWID-enabled `cyclemeter_accuracy` with the `timed-plain` and `timed-perf` modes.
The timed build adds these two modes to the same base source and reuses the workload and the
Cyclemeter and LIKWID measurements.

```sh
CYCLEMETER_COUNTER_ACCESS=user_space python3 benchmarks/reference_overhead.py build/benchmarks/cyclemeter_accuracy \
    --cpu 2 --samples 16384 --output overhead.json
```

## RDPMC sensitivity

[RDPMC pairs](rdpmc-pairs.csv) contain the 24 A/A and 24 positive-control pairs from the
December 22, 2026 Linux PMU check. Both controls used RDPMC, a fixed batch of 2,048 and
180 measurement windows per invocation. The positive control changed the workload from
1,000 to 1,001 rounds. The chart shows the paired median percentage change in cycles per
operation and its two-sided 95% rank interval. The dashed line marks the +0.05% decision threshold.

```sh
python3 tools/check_rdpmc_sensitivity.py build/benchmarks/cyclemeter_accuracy \
  --cpu 2 --output rdpmc-results
```

Source archive SHA-256 `9ff746a17cf1cc47449034ebc08474cd6e4dddcafa5f22b003a3943a04f48f05`.

## Regenerate the figures

Install Matplotlib in a Python virtual environment and run `python3 benchmarks/plot_results.py`
from the repository. Rendering reads the CSV files and needs no hardware counters.

## Fixed-batch sensitivity and a grouped RDPMC experiment

The [HTML report](rdpmc-matrix.html), [paired changes](rdpmc-matrix-pairs.csv)
and [JSON summary](rdpmc-matrix.json) describe measurements on logical CPU 2 of a
Ryzen 5 3600XT. Download the HTML file and open it in a browser to expand the series. Both binaries were built in Release with
GCC 14.2.0 and `-Werror`. The baseline was Cyclemeter `55ca7ea`. The experiment
iterated over the opened counters instead of the configured slots and kept the per-counter
fences and kernel sequence checks. The experiment was discarded after measurement.

The overhead test used 24 sets per workload, covering every ordering of the plain, baseline
and experimental modes four times. Each mode ran in its own process and timed 16,384 blocks.
The table uses paired differences. Separately estimated median overheads need not subtract
to the median of the paired differences.

| Rounds | Earlier RDPMC overhead | New baseline overhead | Experiment minus baseline, with 95% interval | Change in measured cycles |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 128.45 ns | 183.96 ns | +1.56 ns [−37.52, +4.80] | +2.174% |
| 100 | 129.06 ns | 134.85 ns | +1.26 ns [−10.60, +51.02] | +0.170% |
| 1,000 | 128.21 ns | 138.43 ns | +1.27 ns [−35.02, +8.16] | +0.017% |

The earlier overhead used four instrument/control modes, with 24 sets covering all orderings.
The new run used three modes. All within-session timing intervals cross zero. The experiment
also changed the shortest block's cycle estimate, so the library keeps the baseline implementation.

For the sensitivity test, the experimental build used the single-counter RDPMC path and
180 windows per process. Each row uses 24 pairs and a per-control 95% sign interval.
The historical control and A/A used a fixed maximum batch of 2,048. The five nominal
changes used a maximum batch of 512, to keep batch work in a similar range at 4,000
baseline rounds. The nominal percentage describes added loop iterations. The measured
cycle effect depends on the generated code and the processor.

| Control | Median cycle change | 95% interval | Verdict at +0.05% |
| --- | ---: | ---: | --- |
| A/A | −0.0010% | [−0.0219%, +0.0151%] | OK |
| Historical 1,000 → 1,001 | +0.0790% | [+0.0511%, +0.1106%] | REGRESSION |
| +0.025% work | +0.0198% | [+0.0043%, +0.0360%] | OK |
| +0.05% work | +0.0622% | [+0.0379%, +0.0800%] | INCONCLUSIVE |
| +0.1% work | +0.0784% | [+0.0591%, +0.1019%] | REGRESSION |
| +0.25% work | +0.2417% | [+0.2219%, +0.2582%] | REGRESSION |
| +1% work | +1.0019% | [+0.9821%, +1.0066%] | REGRESSION |

The earlier 144-pair series on the same host gave A/A −0.0010%
[−0.0058%, +0.0059%] and +0.0845% [+0.0782%, +0.0907%] for the historical
control. The shorter follow-up has wider intervals and is consistent with those estimates.
The +0.025% workload's interval is above zero and below the +0.05% decision
threshold. Near the threshold, keep the INCONCLUSIVE outcome when the interval overlaps it.

To repeat the matrix on Linux, build the two `cyclemeter_accuracy` executables with the
same compiler and flags, and use a CPU with available RDPMC access.

```sh
python3 benchmarks/sensitivity_matrix.py ./base/benchmarks/cyclemeter_accuracy \
    ./candidate/benchmarks/cyclemeter_accuracy --cpu 2 --output matrix
```
