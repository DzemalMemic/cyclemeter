# Two-event overhead, sensitivity and QuickSort repeatability

[Technical guide](../../measurement-guide.md) · [Previous campaign](../quality/README.md) · [Six-tool comparison](../adaptive-windows/six-tools/README.md)

The new two-event path reduced the median full-pair cost by 0.77 ns on AMD.
Intel had three lower and three higher session estimates. The sensitivity target
of at least 34 detections out of 36 remains unmet. Keep compact preparation for
QuickSort and treat the optional estimator as an experiment.

## Detection and false alarms

| Workload | AMD exact +0.01% | AMD extra step | Intel exact +0.01% | Intel extra step |
| --- | ---: | ---: | ---: | ---: |
| Arithmetic | 6/6 | 6/6 | 6/6 | 6/6 |
| Branching | 5/6 | 6/6 | 0/6 | 0/6 |
| Memory | 0/6 | 0/6 | 0/6 | 0/6 |

![Detections in chronological order](sensitivity.png)

The primary replay had 17 detections and 19 INCONCLUSIVE results.
AMD branching missed session 4. The original A/A lower bound was −0.01135%.
After the exact shift it was still −0.00135%, so the interval crossed zero.
That session used the original median. The physical
control had 18 of each. All 36 primary and 36 separately calibrated A/A intervals
included zero. The extra controls do not enter the primary denominator.
The audit reconstructed 64736 process observations across the two hosts, excluding
the calibration attempts. The maximum absolute C++ versus Python reconstruction
difference was below 0.000000000001 percentage points.

### Effect of changing the estimator

| A/B workload | Median reference width, pp | Selected width, pp | Pilots choosing trimming |
| --- | ---: | ---: | ---: |
| AMD arithmetic | 0 | 0 | 0/6 |
| AMD branching | 0.013886 | 0.013886 | 0/6 |
| AMD memory | 0.066048 | 0.060327 | 4/6 |
| Intel arithmetic | 0 | 0 | 0/6 |
| Intel branching | 0.070484 | 0.070484 | 0/6 |
| Intel memory | 0.063543 | 0.063192 | 1/6 |

Widths are medians of the six corrected interval widths in percentage points.
On AMD memory the reduction was 8.7%. Three of the four switches narrowed the
interval. One widened it. On Intel branching the pilot retained the median in
all six primary runs. The separate A/A checks selected trimming in three of
36 cases. The original estimator applied to the same windows gave the same
aggregate detection counts and all 72 A/A intervals also included zero.

## Cost and repeatability

| Median of six sessions | AMD base | AMD new | Intel base | Intel new |
| --- | ---: | ---: | ---: | ---: |
| Capture, ns | 86.75 | 85.98 | 126.19 | 126.42 |
| Empty BEGIN/END, ns | 113.75 | 112.98 | 168.14 | 168.40 |
| Average sampled tick, ns | 47.09 | 47.05 | 63.21 | 63.24 |
| Whole tick p99.9, ns | 190 | 190 | 293.75 | 298.25 |
| Whole tick p99.99, ns | 230 | 230.25 | 532.50 | 524.75 |
| Compact QuickSort latency, µs | 487.49 | 486.05 | 646.47 | 648.17 |
| Compact cycles per sort | 2066231 | 2060404.75 | 2243135.25 | 2248194.5 |
| Compact retired instructions | 1258451 | 1258447 | 1258452 | 1258448 |
| Between-process cycle MAD, % of median | 0.344 | 0.341 | 0.915 | 0.931 |

![Costs and sampled tick tails](cost.png)

AMD improved in six of six empty-pair comparisons. Neither CPU met its full-pair
goal of below 80 ns on AMD or 100 ns on Intel. Intel tick p99.9 was higher in five
sessions. The 64-slot recorder measured 190 ns on AMD and 303.5 ns on Intel at
p99.9. The default remains one slot. The two earlier pilots exploring forced
inlining and separate counter-read paths are excluded from the final comparison.

![Compact versus packed preparation](dispersion.png)

The packed arm measured 0.547% on AMD and 0.944% on Intel, with median latencies
of 493.43 and 647.31 µs. It completed 3385 and 3137 processes. New compact completed
3497 and 3188 respectively. Across all three arms the audit checked 19882 processes
and 198820 sorts. All 36 sort cells passed coverage. The first ten measurements per
arm on each host spanned one retired instruction. Counts include instrumentation
inside the counter window and its calibration. The four-instruction difference
between builds does not establish an algorithm improvement.

All 24 empty and 36 sampled-tick cells passed coverage. No CPU quota throttling was
recorded. Endpoint frequencies differed in every session and sibling activity
was present. No session was dropped for either reason. Six sessions on these
two machines cannot establish an overall ranking or a production speedup.

## Protocol

The reference is the [preceding quality campaign](../quality/README.md) candidate. Each host
ran the same [executables](binaries.csv) in six sessions, pinned to CPU 2 on the Ryzen 5 3600XT
and CPU 3 on the Core i7-7500U. Each method had 18 seconds per session. A started process
could finish after the deadline. Process startup, warmup and rejected attempts consumed budget.
Sessions were separated by 20 seconds. Results are medians of six session estimates.
The earlier six-tool comparison used a different protocol.

### Sensitivity

Each workload uses 10000 baseline steps. A fresh A/A pilot tries 1, 4, 12 and 48 calls per
window ten times each. The [estimator selection rule](../../measurement-guide.md#choosing-a-within-process-estimate)
uses pilot results only. A/A and A/B each pay the entire pilot cost. The held-out A/A check
uses another pilot, new processes, another seed and its own 18 seconds. Session IDs 7–12
denote those checks after primary sessions 1–6.

Each process yields one observation. The sign interval retains the previous correction factor
of 504. Each comparison needs at least 24 usable processes and 90% coverage. A/A must include
zero. Detection requires the lower bound to be strictly positive. Unresolved cases remain
INCONCLUSIVE. [Exact replay](windows.csv) multiplies the A/A B-side cycle ratio by 1.0001.
The physical test adds a single step. A branch, arithmetic operation or cache access need
not cost exactly 0.01% more cycles. Ties can produce zero-width intervals.

[Median reference](median-reference.csv) replays the original log median on the very same
windows with the same pilot and duration. This isolates the aggregation choice, without
providing a new independent run. It cannot change a recorded decision. Both approaches
can hide infrequent stalls in a central estimate. The [extra null checks](holdouts.csv)
measure how often zero was inside the corrected interval. A finite run cannot certify a
zero false-alarm rate.

### Overhead and QuickSort

* [Empty scopes](empty.csv) cover two RDPMC counters. The candidate computes deltas and
  calibration corrections for the two active slots when exactly slots 0 and 1 are present.
  Other event layouts use the general path. The kernel page checks, fences, scheduling
  checks and timestamp boundaries are unchanged. Capture is part of the full pair.
* [Synthetic ticks](ticks.csv) measure the whole call with randomized sampling averaging one
  selected call per 100. Base and candidate use one deferred slot. The additional arm uses
  64. The tick includes workload and timing costs. It is not a production latency guarantee.
* [QuickSort](quicksort.csv) uses 12 warmups and [ten consecutive measured sorts](first-ten.csv)
  of the same 10000 integers per process. Every result is checked. The base and new compact
  arms repeat the same balanced 3072-outcome shuffle six times before each sort. The packed
  arm uses six distinct balanced shuffles, one bit per pass in each byte, on the new build.
  Both process 18432 branch outcomes in the same 3 KiB range. Equal outcome counts do not
  imply equal preparation time. Preparation consumes budget outside the timed sort.
* The sort timer wraps the sort body. Hardware counts also include timer and switch checks.
  A usable sort requires both counts and no observed switch. Relative MAD is 100 times the
  median absolute deviation of process cycle medians divided by their median. Each process
  with at least one valid sort contributes one median. Session estimates require 24 valid
  sorts and 90% overall coverage. The targets are below 0.2% on AMD and 0.3% on Intel.

## Reproduction

Follow the [paired build instructions](../quality/README.md#reproduction) with the reference
under `base/`, the new build under `new/` and `windows` pointing to `new/windows`. Use an
empty directory per host and a CPU with permission to read the two hardware counters.

```sh
root=/absolute/path/to/cyclemeter
export PYTHONPATH="$root/tools:$root/benchmarks/adaptive:$root/benchmarks/quicksort"
export CYCLEMETER_COUNTER_ACCESS=user_space
python3 -Bu "$root/benchmarks/quality/campaign.py" 2 tuned && echo 0 >series.status
```

Use CPU 3 on the Intel host. Preserve the two output directories as `amd/` and `intel/`.
From their parent, run the audit with the same Python search path and assertions enabled.
The audit reproduces the estimator choice, independent process estimates, coverage,
budgets and randomized method schedule. To redraw the charts with Matplotlib, place the
audited CSVs in `docs/benchmarks/tuning/` first.

```sh
python3 -B "$root/benchmarks/quality/verify.py" --tuned
python3 "$root/docs/benchmarks/quality/plot.py" --tuned
```
