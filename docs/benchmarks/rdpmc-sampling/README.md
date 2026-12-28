# Empty scopes and sampled ticks

## Linux RDPMC

![Median RDPMC pair costs and sampled tick measurements](linux.png)

The baseline is `5555d6f`. The candidate specializes dense groups of 1, 2 and 4 events,
keeps sequence, capability, width, CPU and time coverage checks, and skips nested cost
subtraction on outermost blocks without inner measurements. The tests used CPU 2 on
the Ryzen 5 3600XT with GCC 14.2 and CPU 3 on the Core i7-7500U with GCC 15.2.
The two builds on each host use the same driver and compiler. The pilot
([AMD](pilot-amd.csv), [Intel](pilot-intel.csv)) preceded the per-region sampling
changes. The table uses a separate confirmation with the updated runtime
([AMD](overhead-amd.csv), [Intel](overhead-intel.csv)).

Each row uses 15 rounds with alternating build order. Each timed loop runs 300000
iterations after 2000 warmups. Times are medians in ns. The change column uses the
median of the 15 paired percentage changes and a sign-test interval with 95% family
confidence across six comparisons. A bound touching zero would leave the direction
`INCONCLUSIVE`. A ratio of column medians can differ from the median paired ratio.

| Processor | Events | Baseline | Updated | Paired change and interval |
| --- | --- | ---: | ---: | ---: |
| AMD | Cycles | 104.3 | 89.9 | −13.97% [−14.81, −13.16] |
| AMD | Cycles and instructions | 126.2 | 115.9 | −8.66% [−9.64, −7.73] |
| AMD | Default four | 174.0 | 163.4 | −5.98% [−7.29, −5.60] |
| Intel | Cycles | 141.0 | 120.2 | −15.83% [−19.68, −6.47] |
| Intel | Cycles and instructions | 188.9 | 165.8 | −12.50% [−17.65, −6.86] |
| Intel | Default four | 268.1 | 255.1 | −6.65% [−8.86, −2.11] |

For two events the isolated snapshot pair fell from 60.1 to 48.3 ns on AMD and
103.6 to 88.5 ns on Intel. Recording took 10.3 and 17.8 ns respectively on the updated
build. The timed loops overlap and do not give an additive breakdown. With two events
the candidate discarded 0 of 4530000 empty pairs on AMD and 3 of 4530000 on Intel.
The compensated median empty count was zero on both. This does not remove the actual
time spent measuring.

### Synthetic ticks on Linux

Each host ran 12 rounds with the four modes rotated between rounds. The workload
and separate throughput and tail passes match the M4 procedure below. Instrumented
modes count cycles and instructions. All modes returned the same checksum.
The [AMD](runtime-amd.csv) and [Intel](runtime-intel.csv) CSVs include skips and discards.

| Processor | Sampling mode | ns/tick | Million ticks/s | p99 ns | p99.9 ns |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD | Off | 45.73 | 21.87 | 70 | 81 |
| AMD | Every tick | 159.35 | 6.28 | 211 | 311 |
| AMD | Global 1 in 100 | 49.95 | 20.02 | 180 | 211 |
| AMD | Region 1 in 100 | 52.53 | 19.04 | 180 | 211 |
| Intel | Off | 58.65 | 17.05 | 116.5 | 234 |
| Intel | Every tick | 232.42 | 4.30 | 398 | 542 |
| Intel | Global 1 in 100 | 79.39 | 12.60 | 245.5 | 345.5 |
| Intel | Region 1 in 100 | 72.09 | 13.87 | 240 | 354 |

Sampling reduces average overhead while the sampled calls still incur a full reading.
Use an uninstrumented run to quantify the change in tail latency on your own workload.

## Apple M4

These Apple M4 results use the working tree based on `5555d6f`, arm64 Clang 21.1.8
and Release optimization. Each point is a median of 11 independent process runs.
The order of builds and sampling modes was shuffled in each round with seed 5555.

![Wall time per empty pair and synthetic tick on Apple M4](m4.png)

### Empty scope

[Empty-pair rounds](m4.csv) use `cyclemeter_instrument_benchmark`. Each process measures
empty begin/end pairs for at least 100 ms and separately measures 20 million pairs at a
sampling interval of 2³⁰. The skipped cost includes the sampling decision and bookkeeping.
It approximates the cost of a skipped call. The histogram microbenchmark runs separately.

| Clock | Empty pair | Sampled out | Histogram record |
| --- | ---: | ---: | ---: |
| Forced portable | 45.1 ns | 3.7 ns | 1.53 ns |
| Mach continuous time | 26.0 ns | 3.5 ns | 1.53 ns |
| Mach continuous time with LTO | 23.9 ns | 3.5 ns | 1.53 ns |

All three configurations measure elapsed time only. The compiler-instrumentation
study measures the difference between two function timings, so its results are a
separate series.

### Runtime impact

[Sampling rounds](runtime-m4.csv) use the native clock without LTO. A synthetic tick
runs 32 dependent integer steps. Each process warms up for 10000 ticks, resets
the report, and times a loop of 500000 ticks. A second pass times 500000 individual
ticks including instrumentation. Every mode produced the same final checksum.
The two instrumented passes account for 1000000 executions per process including
skips and discards. No measured tick was discarded in these runs.

| Scope | Wall time per tick | Million ticks/s | Timed pass p99 | Timed pass p99.9 |
| --- | ---: | ---: | ---: | ---: |
| No scope | 43.86 ns | 22.80 | 42 ns | 83 ns |
| Every tick | 66.50 ns | 15.04 | 42 ns | 83 ns |
| Global one in 100 | 44.09 ns | 22.68 | 42 ns | 84 ns |
| Region one in 100 | 45.60 ns | 21.93 | 42 ns | 84 ns |

The aggregate time includes the actual work. The individual readings are coarse at
this scale. Equal p99 values cannot establish equal tail performance. Use the global
rate when it fits every region. Use an explicit region rate when other scopes need
different coverage. This synthetic loop does not predict production tick latency.

## Reproduction

Use a separate build directory for each configuration. Use
`-DCYCLEMETER_FORCE_PORTABLE=ON` for the portable clock or
`-DCMAKE_INTERPROCEDURAL_OPTIMIZATION=ON` for native LTO.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCYCLEMETER_BUILD_BENCHMARKS=ON
cmake --build build --target cyclemeter_instrument_benchmark cyclemeter_sampling_overhead
build/benchmarks/cyclemeter_instrument_benchmark
for mode in off full global local
do
    build/benchmarks/cyclemeter_sampling_overhead "$mode"
done
python3 docs/benchmarks/rdpmc-sampling/plot.py
```

The plot reads the checked-in timing CSV files and requires Matplotlib. The sampling
executable emits the columns following `mode` in the runtime CSV. These are mean nanoseconds per tick, millions of ticks per second, p99 and p99.9 in nanoseconds, counts of measured, skipped and discarded calls, and the final xorshift state (`checksum`). Compare that last value across modes to check that the same work ran. Supply the round and mode labels when saving a row. Linux measurements
require RDPMC for instrumented modes. The additional native Linux x86-64 target
`cyclemeter_rdpmc_overhead` takes an event count of 1, 2 or 4. It reports the event
count, paired clock reads, two counter snapshots, complete capture, recording and
end-to-end pair times in ns, followed by valid cycles samples, discards and median
compensated empty cycles. These timed loops overlap in what they measure. Adding
the component times would count some work twice. The driver exits with code 2 if
the event count is invalid, the requested RDPMC group is unavailable, or the
full pair has no valid cycle samples, a failed read or a counter coverage gap.

Run the additional target from the repository root with a native Linux x86-64 build.
A portable build does not define this target.

```sh
cmake --build build --target cyclemeter_rdpmc_overhead
for events in 1 2 4
do
    build/benchmarks/cyclemeter_rdpmc_overhead "$events" || exit "$?"
done
```

## Six-tool comparison

The December 25 campaign used the [same workloads and tool versions](../six-tools/README.md#protocol)
and the updated Cyclemeter library. Both machines ran the same workload binary
(SHA-256 `77970d95a8a6a96d9b3fe12e12d9a8faf10eff8002f90495979e1e3f4e775f46`).
A preliminary Intel PAPI branching A/A check exceeded the 2% preflight limit.
The first attempt stopped before session one. The repeat passed the same limit.
The original overhead measurements were retained.

Each host ran six sessions with 18 seconds per tool, workload and control. A/A used
10000 steps on both sides. The physical positive control used 10001 for B. A and B
ran in the same process with 48 calls per window, two ABBA and two BAAB quartets
in randomized order. Invalid windows excluded their entire quartet. At least three
complete quartets were required for each estimate. Each session required at least
24 valid estimates and 90% acceptance. Across both hosts, 119760 of 125951 attempts
produced valid estimates.

The primary comparison takes the median log B/A ratio across complete quartets
and converts it back to a percentage. All tools use this estimator. The secondary
analysis uses pooled B and A counts from the same windows. The median sign-test
intervals retain the correction for 432 comparisons within each analysis.
A positive control requires a lower bound strictly above zero for `DETECTED`.
All other positive controls remain `INCONCLUSIVE`, including those without an
interval. Across the six tools 154 A/A intervals contained zero and 62 were unavailable.

### Precision

![Corrected interval widths on AMD and Intel](precision.png)

The [original normalization](../six-tools/README.md#overall-results) compares the
four tools with coverage in each processor and workload combination. There were 32
matched sessions, six in every combination except Intel memory, which had two.
Smaller scores indicate narrower intervals. The scores describe this sample and
do not establish a statistically significant lead. No session had usable intervals
for all six tools.

| Tool | Normalized width | Positive intervals | Physical detections | Exact replay detections | A/A intervals |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cyclemeter RDPMC | 0.944 | 35/36 | 7/36 | 4/36 | 34/36 |
| ankerl::nanobench | 0.953 | 34/36 | 6/36 | 4/36 | 34/36 |
| Google Benchmark | 1.030 | 35/36 | 3/36 | 4/36 | 33/36 |
| PAPI | 1.104 | 35/36 | 2/36 | 2/36 | 36/36 |
| LIKWID Marker API | — | 7/36 | 1/36 | 0/36 | 9/36 |
| perf stat | — | 11/36 | 0/36 | 0/36 | 8/36 |

### Detection

![Physical detection results, including missing intervals](detection.png)

Cyclemeter detected all six AMD branching controls, with a median observed cycle
change of +0.17695%. Intel arithmetic session six measured +0.01698% with a corrected
interval from +0.00076% to +0.03310%. That was the only other Cyclemeter detection.
All four Cyclemeter detections in the exact 0.01% replay came from AMD arithmetic.

### Time per attempted pair

This measures the full comparison procedure, including startup, work, counter
access and reporting. For each of the 18 positive-control sessions per tool and host,
divide elapsed time by attempts and take the median of those values. Google Benchmark
had the lowest median on both hosts. The empty-scope benchmark above isolates a
different cost.

| Tool | AMD ms/attempt | Intel ms/attempt |
| --- | ---: | ---: |
| Google Benchmark | 34.49 | 44.99 |
| Cyclemeter RDPMC | 34.69 | 45.71 |
| PAPI | 34.95 | 47.13 |
| ankerl::nanobench | 38.20 | 47.21 |
| perf stat | 232.60 | 247.95 |
| LIKWID Marker API | 1064.78 | 53.28 |

### Comparing estimators on identical Cyclemeter windows

Median full widths below are in percentage points. The median across quartets narrowed
five of the six widths. AMD arithmetic had a wider interval. Pooled counts detected
six physical controls and the quartet estimate detected seven. Both detected four
exact replay shifts. The previous campaign used a different build and different
observations, so comparing the two campaigns alone cannot isolate the runtime change.

| Host and workload | Available | Pooled width | Quartet width |
| --- | ---: | ---: | ---: |
| AMD arithmetic | 6/6 | 0.01701 | 0.01818 |
| AMD branching | 6/6 | 0.22731 | 0.22032 |
| AMD memory | 6/6 | 0.12937 | 0.09715 |
| Intel arithmetic | 6/6 | 0.04954 | 0.04134 |
| Intel branching | 6/6 | 0.23278 | 0.22943 |
| Intel memory | 5/6 | 0.13070 | 0.10117 |

[Quartet sessions](sessions.csv) · [Pooled sessions](pooled.csv) · [Exact replay](replay.csv)

```sh
python3 docs/benchmarks/six-tools/plot.py --directory docs/benchmarks/rdpmc-sampling
python3 benchmarks/sensitivity_replay.py docs/benchmarks/rdpmc-sampling/sessions.csv
```

## A/A sensitivity replay

[Replay counts](replay-baseline.csv) use the [original six-tool sessions](../six-tools/README.md)
at revision `2a25339`. This is an offline check of the historical measurements. It says
how often a uniform 0.01% increase in B cycles would have moved a corrected interval
entirely above zero, given the noise observed with identical A and B.

For a lower bound L expressed in percent, the adjusted lower bound is
`1.0001 × L + 0.01`. A positive scale preserves the order used by the median sign test.
The replay requires an A/A interval containing zero, at least 24 valid pairs, 90%
acceptance and an 18-second budget. A missing interval, failed gate or adjusted lower
bound at or below zero remains `INCONCLUSIVE`.

| Cyclemeter workload | AMD replay detections | Intel replay detections |
| --- | ---: | ---: |
| Arithmetic | 5/6 | 1/6 |
| Branching | 0/6 | 0/6 |
| Memory | 0/6 | 0/6 |

The original physical control added one step per 10000. Five AMD branching sessions
detected a change, yet no branching replay detected the exact 0.01% shift. Extra work
can change actual cycles by much more or less than its nominal size. Replay holds the
noise fixed and cannot establish detection probability on new workloads.

```sh
python3 benchmarks/sensitivity_replay.py docs/benchmarks/six-tools/sessions.csv
python3 benchmarks/test_sensitivity_replay.py
```
