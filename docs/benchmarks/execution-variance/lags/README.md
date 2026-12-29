# Intel branching at 18 seconds per condition

28 December 2026 · Six fresh sessions per CPU · Two schedules per session

**The new lag estimate detected a real extra branch-loop step in 5/6
sessions on each schedule. It did not reliably resolve a uniform 0.01%
cycle change.** The primary sign verdict stays in place. No measurements
from different sessions were combined to meet the target.

[Raw cost summaries](physical.csv) · [Intervals and decisions](intervals.csv) · [Earlier calibration data](training.csv) · [Capture protocol](../phase/README.md)

![Smallest two-direction replay threshold by session, processor and schedule](resolution.png)

Each row compares the same captured windows. A dot left of the dashed
line means the session resolved both uniform replay directions at 0.01%.
The primary and offline diagnostics are separate. A missing A/A interval
blocks the entire comparison for that schedule and session.

## Intel branching

With a fixed 18-second budget the new estimator found an extra loop step
in five of six sessions on each schedule. The median measured increase
was about 0.0183% on crossover and 0.0182% on phase. This control adds
one step to 10000. Its cycle cost is not fixed at 0.01%.

| Schedule | Estimate | A/A width (pp) | Worst threshold | +0.01% | −0.01% | Both | Extra step |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Crossover | Primary | 0.04119 | 0.02466% | 0/6 | 0/6 | 0/6 | 3/6 |
| Crossover | Calibrated | 0.02957 | 0.01674% | 0/6 | 0/6 | 0/6 | 3/6 |
| Crossover | Lags | 0.02795 | 0.01748% | 0/6 | 0/6 | 0/6 | 5/6 |
| Phase | Primary | 0.03724 | 0.02820% | 1/6 | 1/6 | 0/6 | 2/6 |
| Phase | Calibrated | 0.02930 | 0.02076% | 1/6 | 1/6 | 0/6 | 4/6 |
| Phase | Lags | 0.02820 | 0.02022% | 1/6 | 0/6 | 0/6 | 5/6 |

Widths are medians of the full A/A intervals, in percentage points.
The new interval was 5.5% narrower than the calibrated interval on
crossover and 3.7% narrower on phase. The larger reductions of 32.2%
and 24.3% relative to the primary result include the switch from a sign
interval to a signed-rank interval. The crossover worst threshold
actually rose relative to the calibrated estimate.

For A/A endpoints L and H in percent, a uniform shift must exceed
`max(−100L/(100+L), 100H/(100+H))` in magnitude to clear zero in both
directions. This is a retrospective threshold, not an accuracy guarantee.
Even the best of the twelve Intel schedule/session combinations needed
more than 0.01452% with the lag estimate. All twelve widths exceeded
0.02 percentage points. Merely centering them at zero would still leave
the target inside the intervals. Phase session 5 also had an asymmetric
interval of [−0.00791%, +0.02022%].

Across processes, the median session correlation between the new vote
and the branch-miss difference was 0.72 for crossover and 0.71 for
phase. The [previous miss correction](../history/README.md#6-check-whether-miss-counters-explain-noise)
hid most of one simulated Intel regression. The new calculation keeps
that source of variation in the result.

## AMD memory

| Schedule | Estimate | A/A width (pp) | Worst available threshold | +0.01% | −0.01% | Both | Extra step |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Crossover | Primary | 0.02001 | 0.02049% | 3/6 | 4/6 | 2/6 | 0/6 |
| Crossover | Calibrated | 0.01627 | 0.01802% | 4/6 | 5/6 | 4/6 | 0/6 |
| Crossover | Lags | 0.01611 | 0.01806% | 4/6 | 5/6 | 4/6 | 0/6 |
| Phase | Primary | 0.02184 | 0.02628% | 2/6 | 2/6 | 0/6 | 0/6 |
| Phase | Calibrated | 0.01687 | 0.02227% | 2/6 | 3/6 | 1/6 | 0/6 |
| Phase | Lags | 0.01683 | 0.02186% | 2/6 | 3/6 | 1/6 | 0/6 |

AMD phase session 5 had 216 eligible processes out of 241 (89.6%)
in both A/A and Periodic. The minimum is 90%. All its verdicts remain
`INCONCLUSIVE`. The table keeps six sessions in the denominator and
uses the five available A/A intervals for widths and thresholds.
Crossover met the coverage rule in all six sessions. The lag estimate
did not improve AMD's two-direction counts over the calibrated channel.

## Intermittent regressions

Periodic runs execute eight extra steps in B every eighth group.
Burst replay instead adds 0.08% to measured B cycles at the same
positions. Tail replay adds 0.08% to the slowest eighth of eligible B
windows in each process. These are different changes. Each count below
uses six sessions.

| Target and order | Periodic, lags | Periodic, affected groups | Burst replay, lags | Burst replay, affected groups | Tail replay, lags | Tail replay, slow eighth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel crossover | 0/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 |
| Intel phase | 0/6 | 0/6 | 1/6 | 6/6 | 0/6 | 0/6 |
| AMD crossover | 6/6 | 6/6 | 4/6 | 6/6 | 0/6 | 6/6 |
| AMD phase | 4/6 | 5/6 | 2/6 | 5/6 | 0/6 | 5/6 |

Read the affected positions and tail separately. The lag estimate
missed every tail replay. Even the dedicated slow-eighth check did
not resolve the Intel tail delay. A narrow interval for typical work
does not rule out a slowdown in occasional calls.

## Capture and integrity

Both machines used the previous phase study's native executable. The
ASUS used CPU 2 and a confirmed 2 MiB huge page for every memory process.
The first AMD service stopped in session 1 after repeated allocation
failures. We kept the partial attempts separate and restarted the series
with the same executable and settings. No completed session was replaced.
The new AMD service completed without allocation retries. Intel used
CPU 3. Neither service recorded cgroup CPU throttling.

The audit checked 24 fresh file hashes and reconstructed 34897 accepted
process votes from 35960 attempts in 96 timed conditions. Each condition
ran for 18.0002–18.0735 seconds, rounded outward to include the last
complete attempt. There were 23 centered primary A/A intervals and one
unavailable. The larger physical control was detected in all 23 eligible
comparisons. The remaining one stayed `INCONCLUSIVE`.

## What changed

The new `--lags` option in the [offline audit](../../../../benchmarks/execution-variance/phase_audit.py)
compares windows three, five and eight positions apart inside each
16-window group. In the first Intel A/A session of the earlier
[phase study](../phase/README.md), the median absolute log gap between
adjacent windows was 1.47% on the phase schedule. Windows three places
apart had a 1.26% gap, and windows eight apart had a 1.28% gap. The
difference suggested testing these distances on a fresh capture.

The [estimator](../../../../benchmarks/execution-variance/lag_estimate.py)
starts with the earlier [calibrated estimate](../paired-reads/README.md).
For each process it converts its percentage change to a log ratio
`c = log1p(change / 100)`. A pair must have opposite labels and both
endpoints must belong to complete quartets in eligible groups. The pair
never crosses a group boundary. It contributes the following score.

```text
z = log(cycles_B) - log(cycles_A) - c
score = z / (1 + (z / scale)^2)
x = [mean(score at lag 3), mean(score at lag 5), mean(score at lag 8)]
vote_pct = 100 × expm1(c + x · weights)
```

A uniform multiplication of B cycles shifts both the contrast and
the calibrated center by the same log factor. The residual stays
unchanged. Intermittent costs can be attenuated by the bounded score.
The unweighted totals, slowest eighth and separate group offsets are
therefore reported alongside it. Branch and cache misses never enter
the cycle estimate. The `lag_miss_r` column gives the A/A Pearson
correlation across processes between the new vote and the difference
in mean misses per window (B minus A). It uses branch misses on Intel
and cache misses on AMD. Correlation does not establish a cause.

## Calibration and uncertainty

| Workload | Log scale | Lag 3 | Lag 5 | Lag 8 |
| --- | ---: | ---: | ---: | ---: |
| Intel branch | 0.015 | 0.89 | 0.37 | 0.60 |
| AMD memory | 0.003 | 0.35 | 0.44 | 0.26 |

The coefficients adjust residuals and need not sum to one. The
[training table](training.csv) contains no results from the new capture.
For each workload we averaged six sample covariance matrices of
`(x3, x5, x8, c)` from earlier A/A sessions 1–3 on each schedule.
For the resulting matrix C, solve the following system and round the
three coefficients to hundredths.

```text
(Cxx + 0.001 × Ccc × I) weights = −Cxc
```

Earlier sessions 4–6 were used for development checks. The median
standard deviation of process votes across those Intel captures fell
from 0.08618 to 0.08166 percentage points versus the calibrated estimate.
On AMD the corresponding values were 0.03269 and 0.03256. We froze the
parameters before reading the new cycle outcomes.

Overlapping pairs contribute **one vote per process**. Missing support
for any lag in any eligible process withholds that condition's lag
interval. The original sign interval is the primary result. The new
channel uses the same [signed-rank limits](../walsh/README.md) as the
calibrated estimate. They assume independent, symmetric, continuous
log votes and use a two-sided 0.05/504 threshold. Zero log votes, ties
in absolute log votes or an uncertified cutoff withhold the interval.
Both the primary and matching diagnostic A/A intervals must include
zero for a detection. The lower bound must be strictly positive for
a slowdown, or the upper bound strictly negative for a speedup.
No diagnostic replaces an `INCONCLUSIVE` primary result.

## Reproduction

Follow the [phase capture steps](../phase/README.md#reproduction) on
Linux x86-64 with CPU 3 on the Core i7-7500U and CPU 2 on the Ryzen 5
3600XT. Use the same native executable for both schedules. The
measurement path and capture driver are unchanged. Run the audit with
NumPy and assertions enabled from the repository root, with
`CAPTURES` pointing to the parent of `intel/branch` and `amd/memory`.

```bash
driver=$PWD/benchmarks/execution-variance
export PYTHONPATH="$PWD/tools:$driver"
python3 "$driver/phase_audit.py" --lags "$CAPTURES"
python3 -m unittest discover -s "$driver" -p 'test_lag_estimate.py'
```

The audit requires raw host captures, verifies their manifests and
reconstructs the process votes. The repository provides derived tables.
The existing combined table is separate and excludes the new estimator.
All comparisons here use individual 18-second conditions.
