# Intel quartet median benchmark

Cyclemeter measured user-space cycles via RDPMC on an Intel Core i7-7500U
with Linux 7.0.0-48-generic. The six sessions on 2026-12-23 used a budget of
**18 seconds per configuration, workload and control** in each session. Fresh
mode starts a process for each attempt. Resident mode reuses one process across
attempts. Both modes run A and B together in the same process. Each window
runs 48 workload calls unless labeled batch 16. The workloads are the
dependent arithmetic loop and the warmed 2 MiB memory chain from the
[six-tool campaign](../six-tools/README.md#protocol).

Each attempt runs four balanced ABBA/BAAB quartets and needs at least three
complete quartets. Both estimators use the same accepted windows. The pooled
estimator divides the total B cycles by the total A cycles. The quartet
estimator takes the median of each complete quartet's log B/A ratio, then
converts it to percent change with `100 * expm1(median_log_ratio)`. An independent
recalculation verified all 45,320 estimates from the C++ API against the
measured windows.

A session interval requires at least 24 valid attempts and 90% acceptance.
The median sign-test interval uses the previous Bonferroni correction for
432 comparisons. A positive control is `DETECTED` when its corrected lower
bound exceeds zero. The remaining outcomes are `INCONCLUSIVE`, including
sessions where the coverage gate withheld an interval.

## Precision

![Paired session interval widths and their medians by workload and CPU configuration](precision.png)

The figure uses the full width of each available positive-control interval
in percentage points. Each group reports how many sessions contributed an
interval. Six configurations produced comparable widths, with a narrower
median interval in each for the quartet estimator.

| Configuration | Available intervals | Pooled median width (pp) | Quartet median width (pp) |
| --- | ---: | ---: | ---: |
| Arithmetic, CPU 3, fresh | 6/6 | 0.04178 | 0.03516 |
| Arithmetic, CPU 3, resident | 6/6 | 0.20302 | 0.06739 |
| Arithmetic, CPU 0, resident | 3/6 | 0.19065 | 0.06822 |
| Memory, CPU 3, fresh | 6/6 | 0.12212 | 0.09271 |
| Memory, CPU 3, resident | 6/6 | 0.11089 | 0.09014 |
| Memory, CPU 0, resident | 0/6 | — | — |
| Memory, CPU 0, resident, batch 16 | 5/6 | 0.06439 | 0.06367 |

## Detection

![Counts of detections and both INCONCLUSIVE outcomes for the physical control and the exact cycle-change replay](detection.png)

The physical control adds one workload step to B (10,001 against 10,000),
a **+0.01% increase in work**. Its realized effect in cycles can vary. The
replay instead multiplies the measured A/A cycle ratio by 1.0001. A replay
counts as a detection when the original interval includes zero and the
shifted interval excludes zero in the positive direction.

The quartet estimator returned `INCONCLUSIVE` in all **42** physical
controls. Of those, 32 had an interval and 10 failed the coverage gate.
The pooled estimator detected one physical control, in memory on CPU 0
with batch 16. Neither estimator detected the exact +0.01% cycle shift
in replay. All **34** available unshifted A/A intervals included zero for
both estimators.

## Data and figure reproduction

[Session results](sessions.csv) contains all 168 session, configuration,
control and estimator combinations, including pair counts, intervals and
verdicts. Empty interval fields indicate that the coverage gate withheld
an interval. With Matplotlib installed, run
`python3 docs/benchmarks/intel-quartets/plot.py` from the repository root.
