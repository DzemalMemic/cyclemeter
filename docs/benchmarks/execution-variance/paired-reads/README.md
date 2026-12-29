# Paired RDPMC reads and cycle stability

28 December 2026 · Ryzen 5 3600XT and Core i7-7500U · six sessions per machine

**Reading four counters in pairs saved 3.78 ns per empty block on AMD.**
The effect depended on the event count and CPU. Between-process scatter
fell from 0.190% to 0.114% on Intel memory and increased on the other three
workloads. The primary benchmark resolved both uniform ±0.01% directions
in 8/24 paired-build sessions and 7/24 baseline sessions. The extra
physical step was detected in 13/24 on each build.

On the same paired-build captures, the calibrated offline diagnostic
resolved both directions in 11/24 sessions versus 6/24 with Typical.
All five additional successes came from AMD branching. The same diagnostic
also scored 11/24 on v0.1.4. Both builds show the same gain from changing
the analysis. Intel branching and AMD
memory remain unresolved in all six sessions. The calibrated estimate
missed the simulated slow-eighth delay in every session. Always inspect
the absolute tail costs alongside it.

![Empty block overhead, cycle dispersion, interval width and two-sided replay detection](paired-reads.png)

[Empty-block timings](overhead.csv) · [Physical observations](physical.csv) · [Intervals and decisions](intervals.csv) · [Historical covariance matrices](calibration.csv) · [AMD allocation retries](allocations.csv)

## Empty blocks

| CPU and events | v0.1.4 (ns) | Paired (ns) | Change | Lower cost | Capture only (ns) |
| --- | ---: | ---: | ---: | ---: | ---: |
| AMD · 2 | 122.24 | 122.68 | +0.36% | 0/6 | 91.10 → 90.19 |
| AMD · 4 | 180.71 | 176.93 | -2.09% | 6/6 | 143.31 → 142.69 |
| Intel · 2 | 169.16 | 165.90 | -1.93% | 5/6 | 125.33 → 124.28 |
| Intel · 4 | 264.76 | 263.99 | -0.29% | 3/6 | 213.92 → 217.80 |

The paired build reduced full overhead consistently with four events
on AMD. Two events on AMD cost more in all six sessions. Intel's
four-event capture alone cost more in every session. Its full empty
block was cheaper in only three. The two-event path on Intel improved
in five. Even the separate recording probe differed between builds.
These data support a workload-specific improvement.

## Stability of the raw counts

For each A/A process we pool eligible A and B windows and compute the
median cycle count and median absolute deviation (MAD). Within-process
scatter is the median of those relative MADs. Between-process scatter
is the relative MAD of the process medians. Each cell shows the median
of six sessions in v0.1.4 → paired order. Lower scatter means better
repeatability on this run.

| Workload | Median cycles | Within processes (%) | Between processes (%) |
| --- | ---: | ---: | ---: |
| Intel branching | 131632.6 → 131648.4 | 0.7769 → 0.7894 | 0.1328 → 0.1559 |
| AMD memory | 372666.2 → 372654.2 | 1.0005 → 0.9858 | 0.3484 → 0.3657 |
| AMD branching | 73353.8 → 73469.1 | 3.6970 → 3.6970 | 1.6963 → 1.7038 |
| Intel memory | 360464.2 → 360250.0 | 0.2177 → 0.2172 | 0.1898 → 0.1141 |

## Resolution on the same captures

Every count is out of six. “Both” requires detecting +0.01% and −0.01%
in the **same** simulated A/A session. “Extra” and “Larger” are separate
hardware measurements. Width is the median full A/A interval in percentage
points. Each row uses its own complete set of sessions. A miss in a
direction remains `INCONCLUSIVE`. The primary sign test alone determines
the benchmark verdict.

### v0.1.4

| Workload and estimate | Width (pp) | +0.01% | −0.01% | Both | Extra | Larger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branching · Sign | 0.042431 | 1/6 | 2/6 | 0/6 | 1/6 | 6/6 |
| Intel branching · Typical | 0.030271 | 1/6 | 1/6 | 0/6 | 4/6 | 6/6 |
| Intel branching · Calibrated | 0.030201 | 1/6 | 2/6 | 0/6 | 3/6 | 6/6 |
| AMD memory · Sign | 0.054122 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD memory · Typical | 0.040616 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD memory · Calibrated | 0.041337 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD branching · Sign | 0.019373 | 2/6 | 3/6 | 1/6 | 6/6 | 6/6 |
| AMD branching · Typical | 0.024837 | 0/6 | 3/6 | 0/6 | 5/6 | 6/6 |
| AMD branching · Calibrated | 0.015539 | 5/6 | 6/6 | 5/6 | 6/6 | 6/6 |
| Intel memory · Sign | 0.013071 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory · Typical | 0.009014 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory · Calibrated | 0.005514 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

### Paired reads

| Workload and estimate | Width (pp) | +0.01% | −0.01% | Both | Extra | Larger |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branching · Sign | 0.041867 | 0/6 | 0/6 | 0/6 | 1/6 | 6/6 |
| Intel branching · Typical | 0.031097 | 0/6 | 1/6 | 0/6 | 4/6 | 6/6 |
| Intel branching · Calibrated | 0.030789 | 0/6 | 1/6 | 0/6 | 4/6 | 6/6 |
| AMD memory · Sign | 0.048052 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD memory · Typical | 0.042935 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD memory · Calibrated | 0.043516 | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD branching · Sign | 0.017228 | 5/6 | 3/6 | 2/6 | 6/6 | 6/6 |
| AMD branching · Typical | 0.024941 | 0/6 | 1/6 | 0/6 | 2/6 | 6/6 |
| AMD branching · Calibrated | 0.015264 | 6/6 | 5/6 | 5/6 | 6/6 | 6/6 |
| Intel memory · Sign | 0.013695 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory · Typical | 0.009129 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory · Calibrated | 0.005979 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

## A delay in the slowest eighth

We replayed a +0.08% cost on only the slowest eighth of eligible B
windows. This adds roughly 0.01% overall. Detection counts below use
the paired build. Each column uses its own A/A gate.

| Workload | Typical | Calibrated | Untrimmed total | Slowest eighth |
| --- | ---: | ---: | ---: | ---: |
| Intel branching | 0/6 | 0/6 | 0/6 | 0/6 |
| AMD memory | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD branching | 0/6 | 0/6 | 0/6 | 4/6 |
| Intel memory | 0/6 | 0/6 | 0/6 | 6/6 |

## Checks and limitations

Both services exited successfully without cgroup CPU throttling. All 48
primary A/A intervals contained zero and all 48 larger physical controls
were detected. The audit replayed 144 physical conditions, including
42897 accepted processes out of 42975 attempts on AMD and 24709 out of
25380 on Intel. Maximum absolute disagreement with native process
estimates was below 0.000000001 percentage points. A separate calculation
using log-space summation reproduced all 48 calibrated A/A intervals and
96 directional decisions. The baseline Intel branching slow-eighth interval
in session 3 was withheld because one of 490 A/A votes was zero.

On AMD, one incomplete attempt each at sessions 1 and 2 failed the
2 MiB huge-page check. We retained those logs separately and repeated
both sessions in full. In the six completed sessions, seven memory
processes required 43 allocation retries before measurement. Those
attempts, including successful execution, took 15.60 seconds combined,
charged to the original budgets. The 18-second stopping rule includes the
last crossing attempt. One AMD positive control reached 19.39 seconds.
These retries reduce the number of observations available and complicate
comparisons across runs. No measured process was rerun based on its score.

## What changed in the library

With four active slots on Linux x86-64, [CounterGroup](../../../../src/perf_events/counter_group.h)
prepares the metadata for two counters before the first fence in each pair.
It still issues four ordered RDPMC instructions per snapshot. It validates
both pages and retries through individual page reads on a sequence change.
Only the leader contributes the coverage gap. The four-event helper stays
out of line so the two-event path does not inline the second pair.
The comparison measures the whole build, including compiler layout
effects. It cannot isolate the cost of individual instructions.

The two-counter control uses cycles and instructions. The empty-block
[driver](../../../../benchmarks/rdpmc_overhead.cpp) takes the first two or
four default events. The latter add branches and branch misses. After 2000 warm-ups per operation it times 300000
iterations and reports the mean nanoseconds per operation. We report the
median of these process means per session, then the median of six sessions.
The full pair includes publication of the sample. Snapshots, capture and
recording are independent probes and their times need not add up. These
measurements do not estimate p99 or p99.9.

## How to interpret the diagnostic

The primary sign interval still uses one vote per accepted process, a
two-sided error budget of 0.05 / 504, at least 24 accepted processes and
at least 90% coverage after 18 seconds. A/A must include zero. A physical
slowdown needs a strictly positive lower A/B endpoint. Missing evidence
stays `INCONCLUSIVE`.

The [offline diagnostic](../../../../benchmarks/execution-variance/calibrated.py)
combines three log ratios. The first uses the original adjacent-window
estimate. The second uses the [Typical estimate](../intermittent/README.md).
The third compares negative power means of B and A cycles across the
eligible windows of each process. For a side with minimum count m, the log
mean is `log(m) + log(mean((cycles / m)^p)) / p`. Scaling by m keeps the
largest powered term at one. We used p = −100 for branching and −1000 for
memory. The faster windows have greater influence. This can conceal delays
in slow windows, so the tables also retain the untrimmed cycle sums and
the cost of the slowest eighth.

We selected the exponents on earlier data. For each processor and workload
we used [12 historical A/A covariance matrices](calibration.csv), six
each from [intermittent](../intermittent/README.md) and
[spacing](../spacing/README.md). Each matrix describes the three log
ratios across accepted crossover processes in one session. We minimized
the mean within-session variance over 66 nonnegative weight triples
summing to one in increments of 0.1. We froze the weights before comparing
the new outcomes and applied the same ones to both binaries.

| Workload | Original | Typical | Power mean |
| --- | ---: | ---: | ---: |
| Intel branching | 0.2 | 0.5 | 0.3 |
| AMD memory | 0.5 | 0.5 | 0 |
| AMD branching | 1 | 0 | 0 |
| Intel memory | 0 | 0 | 1 |

The calibrated, Typical, total and slow-eighth diagnostics each use
[Walsh intervals](../walsh/README.md) with the same 504-comparison
correction. They assume independent, symmetric log votes. Zero votes,
tied absolute log votes or a missing cutoff withhold that interval.
Each diagnostic requires its own centered A/A and the primary centered
A/A. Diagnostic results never change the sign verdict or the CLI. We do
not combine successes across channels. On AMD branching the calibrated
vote equals the original vote, so any change in interval comes from
the signed-rank method alone.

A uniform replay multiplies every eligible B cycle count by 1.0001 or
0.9999. All three log ratios shift by the same constant, so the audit
translates the unrounded A/A bounds. The tail replay increases the
slowest eighth of eligible B windows within each process by 0.08% and
recomputes the estimates. Neither simulation changes real CPU behavior.
The physical small control adds one step to 10000. Its cycle cost need
not equal 0.01%. The larger controls change branch predictability or
evict selected cache lines at equal step counts.

## Reproduce the comparison

The ASUS Ryzen 5 3600XT used logical CPU 2 and the Intel Core i7-7500U
used CPU 3. Both ran the same binaries built with GCC 15.2.0 on Linux.
Each process used the [crossover schedule](../crossover/README.md),
cycles, instructions, branch misses, cache misses and the perf switch ring. Branch and memory
sessions alternate order. Build order reverses for each workload every
session. A/A, one extra step and the larger physical control each have
their own randomized 18-second budget per build and workload. Two and
four-event overhead probes get separate 18-second budgets per build.
The last complete attempt can cross the budget. There is a 20-second
pause between sessions.

Extract v0.1.4 into a separate source directory and point `BASE` to it.
From the candidate checkout run the following on a Linux x86-64 host
with RDPMC, perf switch records and 2 MiB anonymous huge pages available. Use an absolute path for `BASE`.
Use the same binaries on both hosts, select `HOST=amd CPU=2` or
`HOST=intel CPU=3`, and use a fresh output directory per host.

```bash
set -eu
repo=$PWD
driver=$repo/benchmarks/execution-variance
study=$repo/docs/benchmarks/execution-variance/paired-reads
export PYTHONPATH="$repo/tools:$driver"
mkdir "$HOST"
cd "$HOST"
for build in base candidate; do
  source_dir=$repo
  if [ "$build" = base ]; then source_dir=$BASE; fi
  cmake -S "$source_dir" -B "$build-build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CXX_FLAGS=-Werror -DCYCLEMETER_FORCE_PORTABLE=OFF
  cmake --build "$build-build" --target cyclemeter
  flags=(-std=c++17 -O3 -DNDEBUG -Wall -Wextra -Werror -I"$source_dir/include" -I"$source_dir/src")
  g++ "${flags[@]}" -I"$source_dir/benchmarks/adaptive" "$source_dir/benchmarks/execution-variance/native.cpp" \
    "$build-build/libcyclemeter.a" -pthread -o "native-$build"
  g++ "${flags[@]}" "$source_dir/benchmarks/rdpmc_overhead.cpp" \
    "$build-build/libcyclemeter.a" -pthread -o "overhead-$build"
done
CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$CPU" python3 "$driver/paired_reads.py"
cp "$study/calibration.csv" .
python3 "$driver/calibrated.py"
```

The clean reproduction driver stops on a failed allocation. The hosted
launcher also supported timed retries of a failed huge-page allocation
before measurement. The replay uses Python 3.12 or later with NumPy and
assertions enabled. Host-local raw JSONL files are required to reconstruct
intervals. The repository includes the derived session data and calibration
matrices. The binaries and raw captures are kept separately.
