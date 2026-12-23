# Six-tool same-process benchmark

Cyclemeter RDPMC, Google Benchmark, perf stat, LIKWID Marker API, PAPI and
ankerl::nanobench measured three workloads on an AMD Ryzen 5 3600XT and an Intel
Core i7-7500U. The Cyclemeter source revision was `2a25339`. The benchmark used
the same workload executable on both hosts, with the host's own perf stat binary.

## Protocol

Each host ran six sessions with **18 seconds per tool, workload and control**.
Arithmetic executes a dependent integer xorshift loop, branching uses a
data-dependent branch, and memory follows a dependent load chain through a
warmed 2 MiB working set. A and B run in the same process in four balanced
ABBA/BAAB quartets, with 48 workload calls per window. The positive control uses
10,000 steps for A and 10,001 for B. The A/A control uses 10,000 on both sides.
The **+0.01% increase in steps** can produce different cycle effects across workloads.

A pair requires at least three complete quartets. A session interval requires at
least 24 valid pairs and acceptance of at least 90% of attempts. The sign-test
interval for the median uses a Bonferroni correction for 432 planned intervals.
A positive-control session is `DETECTED` if the corrected lower bound is above
zero. Otherwise it is `INCONCLUSIVE`, including sessions where the coverage gate
withheld an interval.

| Tool | Version and measurement path |
| --- | --- |
| Cyclemeter | `2a25339`, RDPMC |
| Google Benchmark | 1.9.1 with libpfm |
| perf stat | 6.14.11 on AMD and 7.0.14 on Intel. The CLI attaches to the same worker for each window, with acknowledged enable and disable boundaries. Its controller runs on another physical core. |
| LIKWID Marker API | 5.5.2 with the perf_event backend and a CAP_PERFMON check |
| PAPI | 7.1, user-space counting domain |
| ankerl::nanobench | 4.7.0, one hardware counter epoch per window |

## Precision

![Median full interval widths on a logarithmic scale, with the number of available intervals out of six per group](precision.png)

The chart shows the median full width of available corrected intervals in percentage
points. Labels give the number of sessions contributing an interval. A dash marks a
group with no interval. Width captures how precisely this procedure estimates the cycle
change within the fixed time budget.

## Detection

![Counts of detected and INCONCLUSIVE positive controls by tool and workload on AMD and Intel](detection.png)

Detection uses all six positive-control sessions per cell. Separate bar segments show
`DETECTED`, `INCONCLUSIVE` with an interval and `INCONCLUSIVE` without an interval.
Across the 216 A/A controls, **153 intervals included zero** and 63 sessions lacked
an interval. No available A/A interval excluded zero.

## Overall results

The width ranking covers the four tools with an interval in each of the six
host and workload combinations. It uses the 31 session and workload blocks
where all four tools produced an interval. For each block, the width is divided
by the median width of the four tools. The score takes a geometric mean within
each combination and gives each combination equal weight in the overall
geometric mean. Smaller values indicate narrower intervals. No block has a
valid interval from all six tools. Detection counts use all 36 positive
controls per tool.

| Tool | Width rank | Normalized width | Detections | Arithmetic detections | Positive controls without an interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cyclemeter RDPMC | 1 | 0.777 | 6/36 | 1/12 | 5/36 |
| ankerl::nanobench | 2 | 0.893 | 5/36 | 1/12 | 1/36 |
| Google Benchmark | 3 | 1.109 | 2/36 | 2/12 | 0/36 |
| PAPI | 4 | 1.692 | 1/36 | 1/12 | 1/36 |
| perf stat | — | — | 0/36 | 0/12 | 29/36 |
| LIKWID Marker API | — | — | 0/36 | 0/12 | 29/36 |

The matched width comparison includes all six sessions for all three AMD workloads.
On Intel it includes five for arithmetic, six for branching and two for memory.

Five of Cyclemeter's six detections came from AMD branching, where the median measured
cycle change was +0.16490%. AMD arithmetic was closer to the target scale. Cyclemeter
detected one AMD arithmetic session, Google Benchmark detected two, and every Intel
positive control stayed `INCONCLUSIVE`.

On this AMD processor, LIKWID's initializer performs two 500 ms timer calibrations
per process because CPUID does not expose function 0x16. The median LIKWID attempt
lasted about 1.06 seconds and none of its AMD sessions reached the interval's
24-pair minimum. On Intel memory, perf stat retained 35 of 322 positive-control
attempts under the same acceptance rules.
[LIKWID 5.5.2 timer implementation](https://github.com/RRZE-HPC/likwid/blob/v5.5.2/src/timer.c).

## Data and figure reproduction

[Session results](sessions.csv) contains all 432 tool, workload, host, control and
session combinations. Empty interval fields identify sessions where the coverage gate
withheld an interval. With Matplotlib installed, run
`python3 docs/benchmarks/six-tools/plot.py` from the root to regenerate both figures.
