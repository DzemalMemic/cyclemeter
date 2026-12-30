# Intel A/B intervals and the spacing of process votes

29 December 2026 · Six fresh sessions per host · 18 seconds per condition

**The Intel interval widened because the middle of the distribution
spread out while its tails moved inward.** An optional offline estimate
reduced median sign interval width by 9.9% for Intel branching and 4.4%
for AMD memory on the same alternating captures. Neither estimate
reliably detected a 0.01% cycle shift. We kept the primary result and
the separate checks for intermittent slowdowns.

[All 1008 interval rows](sessions.csv) · [Tail stress test](tail.csv) · [Reproduce](#reproduce)

## Why did the Intel interval widen?

The [previous experiment](../alternate/README.md) measured 10001
steps in B and 10000 in A. Across those six sessions the median
process standard deviation fell by 5.5% while the primary interval
widened by 5.7%. The two statistics measure different properties.

Sort the process votes from fastest to slowest. The sign interval
uses two ranks near the middle of the sorted list. In the first
alternating session those were ranks 232 and 325 out of 556. The
gap between those ranks can grow even as the extremes move closer
together. Standard deviation uses every distance from the mean.

| Earlier Intel A/B statistic | Mirrored | Alternating | Change |
| --- | ---: | ---: | ---: |
| Accepted processes | 558 | 554.5 | −0.6% |
| Standard deviation (pp) | 0.08121 | 0.07670 | −5.5% |
| 10th to 90th percentile span (pp) | 0.19757 | 0.18697 | −5.4% |
| 42nd to 58th percentile span (pp) | 0.02850 | 0.03107 | +9.0% |
| Primary interval width (pp) | 0.03020 | 0.03192 | +5.7% |
| Gap at matched percentile positions (pp) | 0.03020 | 0.03194 | +5.8% |
| Sign width with equal process counts (pp) | 0.02964 | 0.03192 | +7.7% |

The last two rows are sensitivity checks. First we mapped each
mirrored endpoint rank `r` to `(r − 1) / (n − 1)` and interpolated
the alternating votes at the same percentiles. Then we took the
first `min(n_mirrored, n_alternating)` accepted votes from each
schedule and recomputed both sign intervals. The difference survived
both checks. The small difference in process counts alone cannot explain it.

The same pattern appeared in the six fresh Intel sessions. The
10th to 90th percentile span shrank 1.2%, the central span grew 2.8%
and the sign interval widened 1.8% (0.03149 to 0.03206 pp). Matching
percentile positions gave a 1.4% increase. Matching process counts
gave a 1.8% increase. These comparisons explain the statistics.
They cannot isolate a specific hardware cause. We kept every eligible
process in the reported decisions.

[Earlier ranks](previous-intel.csv) · [Fresh ranks](current-intel.csv)

The median standard deviation of each process's B minus A branch-miss
difference fell from 2.952 to 2.456 misses per window in the fresh
one-step trials. Its correlation with the cycle vote remained positive
(median Pearson correlation of 0.65 under alternation). Subtracting a
fitted cost per miss could erase a genuine increase in branch misses.

## Fresh whole-loop measurements

We kept the timed runs identical and changed only how we estimated the
effect from each accepted process. Both sides of each comparison below
use the same strict alternation data and the same interval method.
Widths are medians of full interval widths in percentage points (pp).
Changes use unrounded medians. The last column counts sessions where
the new interval was narrower.

| 10001 vs 10000 steps | Original | Odd distances | Change | Narrower |
| --- | ---: | ---: | ---: | ---: |
| Intel branching, sign | 0.03206 | 0.02889 | −9.9% | 5/6 |
| Intel branching, signed rank | 0.02553 | 0.02400 | −6.0% | 6/6 |
| AMD memory, sign | 0.02234 | 0.02135 | −4.4% | 3/6 |
| AMD memory, signed rank | 0.01858 | 0.01752 | −5.7% | 6/6 |

One more iteration increases the step count by 0.01%. Its cycle cost
can differ. The median sign estimate moved from +0.00607% to +0.00578%
on Intel and from −0.00197% to −0.00147% on AMD. All one-step trials in
the table stayed `INCONCLUSIVE`. On AMD the mirrored primary interval
was still narrower (0.02001 pp) than the adjusted alternating sign
interval. The mirrored schedule remains the reference.

| Measured detections | Mirrored primary | Alternating primary | Odd sign | Odd signed rank |
| --- | ---: | ---: | ---: | ---: |
| Intel, one extra step | 0/6 | 0/6 | 0/6 | 0/6 |
| AMD, one extra step | 0/6 | 0/6 | 0/6 | 0/6 |
| Intel, eight extra steps every eighth group | 1/6 | 0/6 | 0/6 | 0/6 |
| AMD, eight extra steps every eighth group | 4/6 | 5/6 | 6/6 | 6/6 |
| Intel, larger regression | 6/6 | 6/6 | 6/6 | 6/6 |
| AMD, larger regression | 6/6 | 6/6 | 6/6 | 6/6 |

The primary alternating estimate for the larger regression was +4.94%
on Intel and +6.16% on AMD. The separate probe around the last 64 steps
resolved the extra step, its reversal and the periodic change in 6/6
sessions each on both hosts. That probe changes the loop. Its local
result cannot establish the cost of the uninterrupted loop.

## Can we resolve exactly 0.01%?

We replayed alternating A/A data with each eligible B cycle count
multiplied by 1.0001 or 0.9999. The last column requires detection in
both directions in the same session. All matching A/A intervals
included zero. These are sensitivity checks on observed noise.

| Workload and channel | A/A width (pp) | +0.01% | −0.01% | Both |
| --- | ---: | ---: | ---: | ---: |
| Intel `whole` | 0.02910 | 0/6 | 1/6 | 0/6 |
| Intel `odd_sign` | 0.02582 | 0/6 | 2/6 | 0/6 |
| Intel `walsh` | 0.02420 | 1/6 | 3/6 | 0/6 |
| Intel `odd_walsh` | 0.02306 | 0/6 | 3/6 | 0/6 |
| AMD `whole` | 0.02249 | 3/6 | 0/6 | 0/6 |
| AMD `odd_sign` | 0.02097 | 3/6 | 1/6 | 0/6 |
| AMD `walsh` | 0.01823 | 5/6 | 2/6 | 1/6 |
| AMD `odd_walsh` | 0.01731 | 5/6 | 2/6 | 1/6 |

Intel lost one positive signed-rank detection despite narrower intervals.
The endpoints relative to zero matter. The mirrored AMD `walsh` diagnostic
resolved both directions in 5/6 sessions, compared with 1/6 for its
primary sign interval. Switching schedules or picking the best channel
after seeing the outcome would overstate reliability.

We also added 250 branch misses to each B window in the uniform replay.
All 168 directional checks across the two schedules and both hosts agreed
with the analytic replay. A real slowdown caused by more branch misses
remains part of the cycle count.

## What if only slow windows get worse?

In a separate A/A replay we increased cycles by 0.08% on the slowest
eighth of eligible B windows in each process (rounding the count up).
We again added 250 branch misses on B. The table gives the median
percentage change in the estimated B/A ratio across six sessions.
For each session we computed `100 × ((100 + after) / (100 + before) − 1)`
using the process medians in percent. These values describe the
response of the estimates, without a significance claim.

| Workload | Primary | Odd sign | All eligible cycles | Slowest eighth |
| --- | ---: | ---: | ---: | ---: |
| Intel branching | 0.00080% | 0.00046% | 0.01086% | 0.08000% |
| AMD memory | 0.00227% | 0.00116% | 0.01024% | 0.08000% |

The adjusted typical estimate attenuates this concentrated penalty
even more than the original. Keep `total` and `slow` visible. Neither
a narrow typical interval nor an inconclusive result rules out bursts.

## Capture integrity

Each host completed 102 conditions across six sessions, 17 per session.
The last process could finish after 18 seconds. Recorded times ranged
from 18.000 to 18.073 seconds. Intel accepted 56722 of 58370 process
attempts and AMD accepted 24213 of 24217. Every completed condition
met coverage. Neither host switched physical cores during a session.

On AMD six attempts stopped before completing a session because the
required 2 MiB page was unavailable. We restarted session 1 once,
session 2 once and session 3 four times with their original seeds.
Allocation waits and partial captures are outside the completed
series. We never combined partial measurements or replaced a completed
session. Both hosts exited successfully. We verified all 36 capture
files against their SHA-256 manifests and confirmed the same executable
digest as the [previous run](../alternate/README.md#reproduce).

## How the new estimate works

Strict alternation puts opposite labels at odd distances. A distance
of eight always pairs a label with itself. The earlier mirrored
`steady` calculation therefore cannot be used unchanged.

The optional `--odd-lags` audit reuses the existing 16-window groups.
For each accepted process, let `m` be the primary log ratio. At each
distance 3, 5 and 7, orient eligible pairs as log B minus log A and
subtract `m`. Average the bounded residuals `r / (1 + (r / scale)²)`
separately for each distance. The scale is 0.015 for branching and
0.003 for memory. Add the average of those three means to `m`.
Overlapping pairs never count as extra processes.

The final log estimate gives this adjusted vote 70% weight and the
existing [rank band](../steady/README.md#how-to-read-the-channels) 30%.
The band uses the difference in mean log cycles between the same fixed
rank ranges on each side. We sort eligible cycles in ascending order
and round each boundary to the nearest rank, with ties to even.
The ranges are [0%, 35%) on Intel and [7.5%, 17.5%) on AMD. We convert back to percent with
`100 × expm1(log estimate)`. Multiplying every B window by a constant
adds its logarithm to both components. No branch-miss or cache-miss
count enters the formula.

Before the new run we used `calibrated.fit` on earlier strict-alternation
A/A data only. [Training covariances](training.csv) contain the upper
triangle for the original vote, the odd-distance estimate and the band
in log units. We minimized the mean within-session variance over convex
weights in tenths. Both workloads selected (0, 0.7, 0.3). All six
earlier Intel sessions qualified. AMD session 4 missed coverage.
Leaving one training session out preserved the weights on Intel.
Two of the five AMD omissions selected (0, 0.8, 0.2). We did not
refit on the new captures.

### Reading the intervals

- Compare `odd_sign` with `whole` to isolate the vote change under
  the original sign method.
- Compare `odd_walsh` with `walsh` for the same change under the
  signed-rank method. This method estimates a pseudomedian and assumes
  symmetric log errors. Both methods assume independent process votes.
  Overlap and drift can limit how well the assumptions hold.
- The primary result remains `whole`. Inspect `total` and `slow`
  for concentrated regressions. The new channels are diagnostics.
  A narrower interval does not establish that its center is correct.

The audit retains the same 18-second budget, minimum of 24 accepted
processes, 90% coverage and at least 44 eligible groups per process. Each such
group needs at least three complete quartets out of four.
It uses the same two-sided correction factor of 504 for 504 interval
rows per host. A trial needs a centered primary A/A, a centered A/A
for its channel and a strict interval in the expected direction.
Signed ranks with zero votes or tied absolute log ratios are withheld.
Missing evidence remains `INCONCLUSIVE`.

## Reproduce

Use the [previous capture procedure](../alternate/README.md#reproduce)
including `--steady` and `--alternate` on both hosts. The measurement
executable and all 17 timed conditions are unchanged. Add the new flag
only when analyzing the completed captures.

```bash
python3 "$driver/stage_audit.py" /path/to/captures sessions.csv \
  --retry-switches --placement --steady --alternate --odd-lags
```

`central_span_pp` and `outer_span_pp` describe the primary process
votes for an intact condition. These values are repeated across its
channels. Count attempts once on the `whole` row. The archived CSV
contains the session summaries. Recomputing the intervals requires
the raw captures. Without `--odd-lags`, the audit reproduced the
previous 912 rows byte for byte.
