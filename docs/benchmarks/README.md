# Benchmark data

These figures describe the stated host, build and workloads. Use a new run to evaluate
other hardware or revisions.

## Portable instrumentation overhead

[Instrument timings](instrument-overhead.csv) are 11 independent invocations of
`cyclemeter_instrument_benchmark` at revision `be798d9`, built in Release mode with Apple
Clang 21 on an Apple M4 running macOS 26.6.2. Cyclemeter used its portable backend with
hardware counters unavailable. Each input value is that invocation's average wall time
per empty begin/end pair. Diamonds mark the median across invocations.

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
operation and its two-sided 95% rank interval.

```sh
python3 tools/check_rdpmc_sensitivity.py build/benchmarks/cyclemeter_accuracy \
  --cpu 2 --output rdpmc-results
```

Source archive SHA-256 `9ff746a17cf1cc47449034ebc08474cd6e4dddcafa5f22b003a3943a04f48f05`.

## Regenerate the figures

Install Matplotlib in a Python virtual environment and run `python3 benchmarks/plot_results.py`
from the repository. Rendering reads the CSV files and needs no hardware counters.
