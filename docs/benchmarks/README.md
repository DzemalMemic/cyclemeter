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

Both Linux experiments ran on a physical AMD Ryzen 5 3600XT with Linux 6.14.0-37, pinned
to logical CPU 2.

[Reference pairs](reference-pairs.csv) contain all 36 RDPMC pairs from the Cyclemeter
`13a73fb` experiment. Each row gives the average user-mode cycles and instructions per
batch for one tool at workload lengths R and 2R. There are 12 pairs for each base workload
and 2,000 timed batches per tool and workload length. The batch contains 2,048 operations at
R=10, 128 at R=100, and 8 at R=1,000.

Cyclemeter measures a named region using RDPMC. Linux [perf stat](https://man7.org/linux/man-pages/man1/perf-stat.1.html)
uses a controlled counting window. The [LIKWID Marker API](https://github.com/RRZE-HPC/likwid/wiki/LikwidMarkerAPI)
uses the perf_event backend. These are independent executions. Counts can differ because
of scheduling, frequency and measurement boundaries.

The chart plots `100 × (tool cycle increment / perf stat cycle increment − 1)` for each pair.
Each increment is the count at 2R minus the count at R. The dashed line represents perf stat,
the dots are individual pairs, and diamonds mark the medians. Each panel has its own scale.

To repeat the reference comparison, build `cyclemeter_accuracy` in Release mode with
`-DCYCLEMETER_BENCHMARK_LIKWID=ON` and a LIKWID perf_event build. The following is the
R=10 command. Use the corresponding batch sizes for the other workloads.

```sh
python3 benchmarks/perf_reference.py build/benchmarks/cyclemeter_accuracy \
  --cpu 2 --perf-window controlled --rounds 10 --batch 2048 \
  --pairs 12 --samples 2000 --likwid required --output reference-10.json
```

Source archive SHA-256 `8c0799cb5f8ff801b62386e12802233378fdbcbbe9948a23e0c0e5e145eae291`.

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
