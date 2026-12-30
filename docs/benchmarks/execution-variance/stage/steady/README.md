# Can a whole-loop measurement detect one extra step in 10000?

29 December 2026 · Ryzen 5 3600XT memory · Core i7-7500U branching

[Session results](sessions.csv) · [Earlier A/A calibration](calibration.csv) · [Reproduce](#reproduce)

**One extra step remained `INCONCLUSIVE` in all 12 intact-loop
comparisons.** The new offline estimate narrowed the interval in
each comparison, but every interval still included zero. The two
processors retired six more instructions per window at the median.
The number of cycles those instructions cost depends on the work
and on the state of the processor.

A [follow-up on branch-miss noise](../alternate/README.md) compares
the same crossover with strict A/B alternation in fresh sessions.

## What limits the measurement?

A runs 10000 dependent reads on AMD or 10000 conditional branches
on Intel. B runs the same sequence from the same starting point with a
different stopping point. The workload seed is fixed at 9137. The
following are medians of six session results per host for B = 10001.
Widths are in percentage points. The change compares unrounded median
widths of `steady` and `whole` on the **same captures**.

| Workload | A cycles | Cycles at 0.01% | Primary estimate | Primary width | Walsh width | Steady width | Width reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD memory | 365631 | 36.56 | +0.00050% | 0.02163 | 0.01771 | 0.01630 | 24.6% |
| Intel branching | 109819 | 10.98 | +0.00542% | 0.03250 | 0.02693 | 0.02651 | 18.4% |

Most of the narrowing came from using a signed-rank interval. Blending
the votes reduced the median width by a further 8.0% on AMD and 1.6%
on Intel relative to signed ranks alone. That comparison concerns
interval width. The estimators have different assumptions and can
disagree about the size of a change.

On AMD, only two of six blended intervals included +0.01%. Adding
one dependent read to this particular chain did not establish the
expected slowdown. On Intel, **all six** blended intervals contained
both zero and +0.01%. The median Intel interval was wider than the
entire distance from −0.01% to +0.01%.

In the one-step trials, the median correlation between primary process
votes and B minus A branch misses was **0.60 on Intel**. The correlation
with cache misses was 0.01. On AMD the corresponding correlations were
0.21 and **0.40**. The CSV reports Pearson correlations within each
intact condition in `whole_branch_r` and `whole_cache_r`. These are
associations. Removing the part of cycle cost correlated with misses
could also remove a genuine regression.

### Measured changes at different stopping points

Changes are median primary cycle estimates. Counts give directional
detections out of six in the primary and blended channels, respectively.
All remaining trials were `INCONCLUSIVE`. Every extra step added about
six retired instructions. The cycle estimates grew unevenly.

| B steps | AMD change | AMD whole / steady | Intel change | Intel whole / steady |
| ---: | ---: | ---: | ---: | ---: |
| 9999 | −0.00384% | 0 / 0 | −0.01731% | 3 / 4 |
| 10001 | +0.00050% | 0 / 0 | +0.00542% | 0 / 0 |
| 10002 | +0.00669% | 0 / 0 | +0.01889% | 6 / 6 |
| 10004 | +0.02922% | 6 / 6 | +0.02751% | 6 / 6 |
| 10008 | +0.09442% | 6 / 6 | +0.05746% | 6 / 6 |

These lengths describe one fixed sequence. They do not establish
a minimum detectable number of steps for other code.

### Exact cycle shifts in replay

Starting from A/A isolates sensitivity to a known **cycle** change.
All intact A/A intervals contained zero. The table counts sessions
resolving the simulated change. The last column requires success in
both directions within the same session.

| Workload | Channel | Median A/A width (pp) | +0.01% | −0.01% | Both |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD memory | whole | 0.02112 | 4/6 | 3/6 | 1/6 |
| AMD memory | walsh | 0.01637 | 5/6 | 4/6 | 3/6 |
| AMD memory | steady | 0.01568 | 5/6 | 4/6 | 3/6 |
| Intel branching | whole | 0.03130 | 1/6 | 0/6 | 0/6 |
| Intel branching | walsh | 0.02500 | 1/6 | 2/6 | 0/6 |
| Intel branching | steady | 0.02504 | 1/6 | 2/6 | 0/6 |

The blended A/A interval on AMD in session 3 ran from −0.01311%
to +0.00748%. A +0.01% shift still left zero inside. In sessions
4 and 5 the upper endpoint was just above +0.01%, so the negative
shift fell short. On Intel all six blended A/A intervals were too
wide to resolve both directions. We also recomputed the votes after
scaling B windows directly and confirmed all 72 replay decisions.

### Checks against hidden regressions

- Eight extra steps every eighth group cost a median +0.01235% on AMD
  and +0.00539% on Intel. The intact primary detected 3/6 and 0/6.
  Both signed-rank diagnostics detected 6/6 and 0/6. The untrimmed
  and slow channels each detected 0/6 on each host. These results
  illustrate why a single channel cannot guarantee burst detection.
- A separate physical control evicted 64 cache lines on AMD or changed
  the predictability of the first 512 branches on Intel. Both intact
  primary and blended channels detected all 12 regressions.
- With a probe inside the loop, the final segment detected the extra
  step, its reversal and the periodic change in 6/6 sessions each on
  both hosts. The split whole window detected one steady extra step
  in only 0/6 AMD and 1/6 Intel sessions. A local signal cannot replace
  evidence about the full loop.

### Capture integrity

All 156 conditions met the time and coverage gates. AMD accepted
17823 of 18165 process attempts and Intel accepted 43197 of 44590.
The lowest condition coverage was 90.91% on AMD and 95.28% on Intel.
Neither workload moved cores. Charged times ranged from 18.000 to
18.077 seconds including completion of the last process.

AMD session 3 needed three restarts. Two incomplete attempts could
not confirm a 2 MiB page and one lost switch-ring evidence. We kept
the completed first two sessions byte for byte, repeated the entire
interrupted session and excluded partial attempts. The wrapper
waited for a private huge page before restarting. The 18-second
budgets describe completed conditions. Setup, incomplete runs and
waiting made the total wall time longer. Within a completed condition,
allocation retries count toward its budget.

## What changed

The optional `--steady` study keeps all nine earlier conditions. It adds
four intact B lengths (9999, 10002, 10004 and 10008) with A fixed at
10000. Each of the 13 conditions has its own 18 seconds in each session.
The driver shuffles active conditions, assigns a seed per length per
round, charges placement and retries, and lets the last process finish.
There is a 20-second pause between sessions. No estimate pools lengths
or borrows another condition's budget. The 9999 comparison removes a
different final step from the one added at 10001. Only the split
`reverse` control actually exchanges the 10000 and 10001 lengths.

The [direct placement policy](../placement/direct/README.md) checks
competition on the logical CPU. The [memory retry](../retry/README.md)
can repeat an interrupted group once. Intel uses the original switch
guard. The native binary is unchanged. Its SHA-256 on both hosts was
`8c79eec089d464f5af328774a6ec490c04a9b35ca35b14cae7593655c707870b`.
The additional calculations run **after capture**. Ordinary Cyclemeter
regions and the default benchmark retain their existing behavior.

### How to read the channels

- `whole` is the primary median with the two-sided sign interval.
  Each eligible process contributes one vote from its paired log ratios.
- `walsh` uses those same votes with a signed-rank interval. This
  comparison separates the effect of the interval method from the
  effect of changing the votes.
- `steady` uses the same signed-rank method after combining three
  log contrasts per process. They are the original vote, that vote
  adjusted with opposite-label pairs 3, 5 and 8 windows apart, and
  the difference between mean log cycles in a fixed rank band on
  each side. AMD uses ranks from 3/40 to 7/40 and Intel from 0 to
  14/40, rounding the cut points and excluding the upper endpoint.
- `total` keeps all eligible cycles and `slow` uses the most expensive
  eighth of eligible windows per side. Both retain the sign interval.
  A typical-cost estimate can understate a burst. Inspect these two
  channels even when `steady` looks unchanged.
- `suffix` measures the final 64 baseline steps and any added steps,
  relative to the full split A window. Its extra probe can change
  execution. The intact result is the one to use for the whole loop.

The [calibration table](calibration.csv) contains the upper triangle
of the sample covariance of those three log contrasts in each **earlier**
direct-placement A/A session. Each session has equal weight. For each
workload we minimized the mean within-session variance over nonnegative
weights in tenths summing to one. AMD used (0, 0.7, 0.3) and Intel
(0.7, 0.1, 0.2). Leaving out any one historical session selected the
same weights. We froze them before this run. No miss count is subtracted
from cycles. No measured regression is used to fit the weights.

### Gates and limitations

Each process has 48 groups of 16 windows. Keep complete quartets only,
require at least three complete quartets per group and at least 44
eligible groups per process. Require 24 accepted processes, at least
90% coverage and the full budget. The signed-rank calculation uses
the Walsh averages of **process log ratios**. Its center is a
pseudomedian. It assumes independent, symmetric errors. It withholds
bounds for unsupported counts, zero votes or tied absolute log ratios.
The blended channel also withholds bounds if a lag is unavailable.
Narrower intervals under stronger assumptions can still be misleading
when the run drifts.

The existing family factor is 504 (budget of
0.025/504 per tail). There are 360 interval rows per host. We make
no simultaneous coverage claim across both hosts or earlier studies.
A detection requires the matching A/A interval and the primary A/A
interval to include zero. The trial interval must exclude zero in
the expected direction. Otherwise the trial remains `INCONCLUSIVE`.
A diagnostic hit never replaces the primary result.

`uniform_plus` and `uniform_minus` on intact A/A rows ask whether
multiplying every B cycle count by 1.0001 or 0.9999 would put the
interval strictly on the expected side of zero. This adds the same
constant to each log contrast while retaining the observed noise.
It keeps misses, instruction counts and window validity fixed.
A real extra step can change those quantities.

## Reproduce

Use the [previous Linux build and capture setup](../placement/direct/README.md#reproduce).
Use fresh host directories and the same wrapper to save the exit code
in `series.status`. Run the matching command on each host.

```bash
export CYCLEMETER_COUNTER_ACCESS=user_space
# AMD
python3 -u "$driver/stage_study.py" memory 2 8 --retry-switches \
  --spare 3 9 --direct --steady >series.log 2>&1
# Intel
python3 -u "$driver/stage_study.py" branch 3 1 \
  --spare 2 0 --direct --steady >series.log 2>&1

# In each host directory after a successful run
sha256sum session-*.json session-*.jsonl placement-*.json >results.sha256
# With both directories under the capture root as amd/ and intel/
python3 "$driver/stage_audit.py" /path/to/captures sessions.csv \
  --retry-switches --placement --steady
```

The audit checks the manifests, randomization, CPU choices, budgets,
switch records and original votes. The published CSV contains one row
per session, condition and channel. Count attempts once per condition
using `whole`. Count core moves once per session. Instruction and miss
deltas are medians of per-process differences between B and A means.
The published tables summarize the captures. Recomputing the intervals
from scratch requires the raw session logs.
