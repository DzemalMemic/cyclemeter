# Does strict A/B alternation reduce branch-miss noise?

29 December 2026 · Six sessions per host · 18 seconds per condition

**Yes for the spread of Intel branch-miss differences. The smaller
spread did not improve detection of a 0.01% cycle shift.** The
alternative reduced A/A miss noise by 22.3% but widened the primary
cycle interval for one extra step by 5.7%. Keep the mirrored schedule
as the reference. Use the new option to check sensitivity to order.

[All 912 interval rows](sessions.csv) · [Method](#what-changed) · [Reproduce](#reproduce)

Values below are medians across sessions. Widths and standard deviations
(SD) of cycle changes use percentage points (pp). Changes compare
unrounded medians from the same sessions. Lower counts individual
sessions where the alternating value was smaller.

The [follow-up](../center/README.md) checks the spacing of votes near
the median at matched process counts and tests a separate estimate
using odd distances on six new sessions per host.

## Intel branching

Strict alternation reduced the spread of branch-miss differences in
all six A/A sessions and all six one-step trials. It also changed
the size of the measured effect. This is why the option stays
experimental. The original schedule and verdict remain available
in every comparison.

| Condition and metric | Mirrored | Alternating | Change | Lower in |
| --- | ---: | ---: | ---: | ---: |
| A/A miss difference SD (misses) | 2.9575 | 2.2984 | −22.3% | 6/6 |
| A/A cycle vote SD (pp) | 0.08153 | 0.07578 | −7.1% | 6/6 |
| A/A primary width (pp) | 0.03204 | 0.02821 | −12.0% | 6/6 |
| One extra step, miss difference SD (misses) | 2.9563 | 2.3820 | −19.4% | 6/6 |
| One extra step, cycle vote SD (pp) | 0.08121 | 0.07670 | −5.5% | 5/6 |
| One extra step, primary width (pp) | 0.03020 | 0.03192 | +5.7% | 2/6 |

Both A/A schedules had a median of 3930 branch misses per A window.
The reduction concerns variation in the **difference** between the
two sides. The sign interval depends on the order statistics near
the median. A smaller standard deviation across processes can coexist
with a wider interval.

At 10001 versus 10000 steps, both schedules recorded six additional
instructions. The median B minus A branch-miss difference fell from
+0.322 to +0.119 per window. The primary cycle estimate fell in every
session, from a median of +0.00824% to +0.00598%. Periodic work
also moved, from +0.00721% to +0.00313%. Strict alternation changes
which workload precedes the next window. That can change the cost
being measured. These data do not isolate a particular predictor
mechanism or establish a general reduction in execution cost.

At about 109800 cycles per window, 0.01% is roughly 11 cycles. Even
the narrower median primary A/A interval spans about 31 cycles.
A local probe resolved the extra work and its reversal in all six
sessions. This local result cannot establish a whole-loop regression.

## AMD memory control

This workload follows a chain of dependent reads. Its A/A windows
typically recorded only three branch misses. It provides a check on
order effects outside the branch-heavy workload.

| Primary width (pp) | Comparable sessions | Mirrored | Alternating |
| --- | --- | ---: | ---: |
| A/A | 1, 2, 3, 5, 6 | 0.02732 | 0.02148 |
| One extra step | 1, 3, 5, 6 | 0.02692 | 0.02038 |
| Periodic work | 1, 2, 3, 5, 6 | 0.02715 | 0.02525 |
| Larger regression | 1, 3, 5, 6 | 0.04710 | 0.04562 |

For widths we require both schedules to have a usable A/A and trial
in the same session. The one-step estimate also shrank, from +0.00580%
to +0.00075% across those four sessions. Neither schedule established
a one-step regression. The counts below retain every session.

## Did the regressions remain visible?

Each cell counts detections out of six. Every other trial stayed
`INCONCLUSIVE`. The first three columns use physical measurements.
The last two simulate exact changes to B cycles on A/A captures.

| Host and primary schedule | One extra step | Periodic | Larger regression | Replay +0.01% | Replay −0.01% |
| --- | ---: | ---: | ---: | ---: | ---: |
| Intel mirrored | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 |
| Intel alternating | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 |
| AMD mirrored | 0/6 | 3/6 | 6/6 | 3/6 | 2/6 |
| AMD alternating | 0/6 | 3/6 | 4/6 | 2/6 | 1/6 |

- The steady change adds one step per 10000. Periodic work adds eight
  steps every eighth group. Both add 0.01% more steps on average.
  The processor determines the actual change in cycles.
- The larger regression makes the first 512 branches less predictable
  on Intel or evicts 64 lines on AMD. All eligible intact comparisons
  detected it, including the untrimmed and slow-window channels.
  The two missing AMD alternative detections reflect insufficient
  coverage in session 2 for the trial and session 4 for its A/A.
- Neither intact schedule detected periodic work on Intel. The separate
  final-segment probe did in 6/6 Intel and 5/6 AMD sessions. Its scope
  differs from the whole window. A smaller signal under a different
  order cannot clear a regression seen in the reference schedule.
- For the simulated shifts we multiplied B cycles in A/A by 1.0001
  and 0.9999. Recomputing from the raw windows confirmed all 120
  directional decisions across both schedules and their available
  diagnostics. Intel's alternating signed-rank diagnostic also resolved
  neither direction in any session. AMD's resolved +0.01% in 5/6 and
  −0.01% in 2/6. The primary decisions above remain independent.

## Capture checks

The Core i7-7500U accepted 56584 of 58331 processes. All 102 conditions
met the coverage gate. The Ryzen 5 3600XT accepted 22390 of 23122.
Eleven of 102 conditions fell below 90% coverage across sessions 2
and 4. The alternating A/A in session 4 accepted 181 of 204 processes.
The audit withholds all dependent trial decisions for that schedule.
All other primary A/A intervals included zero. No measured round moved
to another core.

The AMD wrapper restarted one incomplete attempt in session 3 and
five in session 5. Five attempts lacked a verified 2 MiB page and
one had an incomplete switch ring. Each restart used the same session
seed. The audit uses completed sessions only. In-budget retries count
against the condition. Waiting for pages before restart and discarded
incomplete attempts increased total wall time. Final charged times
ranged from 18.000 to 18.155 seconds including the last process.

## What changed

The new `--alternate` option adds four intact conditions to the
[steady study](../steady/README.md). A process still executes 48 groups
of 16 measured windows. The workload, input seed, number of steps and
counter boundaries are identical within each comparison. The only
intended difference is which label occupies each position.

| Schedule | Example group | Opposite-label transitions |
| --- | --- | ---: |
| `crossover` | `ABABABAB BABABABA` | 14 |
| `alternate` | `ABABABAB ABABABAB` | 15 |

Each group contains eight A and eight B windows. The new masks are
`0xAAAA` and `0x5555`. The mirrored masks are `0x55AA` and `0xAA55`.
The original schedule reverses halfway through each group. That
balances early and late slots but loses the middle A/B transition.
The alternative preserves the transition. Both schedules retain the
same first label for 12 groups and then reverse it for 12 groups.
They repeat that pattern with a second anchor. Each quartet still
has two A and two B windows. Rejection can disturb the balance across
groups. Alternation can also change predictor history or introduce
an order effect, so the two schedules have separate A/A controls.

Earlier Intel A/A captures suggested that the signs assigned to the
16 positions affect how much miss variation cancels. We tested strict
alternation on fresh captures. The extra adjacent contrast shares
windows with its neighbors. It does not add an independent observation.
We still give each accepted process one vote. The trial never adjusts
cycles using branch misses or drops a sample because it was expensive.

## Reading the data

For each process we compute mean B branch misses minus mean A branch
misses across the eligible windows. `branch_delta_sd` is the sample
standard deviation of that difference across accepted processes, in
misses per window. `whole_sd_pct` gives the corresponding spread of
the original cycle votes, in percentage points. Both columns describe
the same capture on each channel. A decrease in one need not imply
a decrease in the other.

The primary channel `whole` uses the original sign interval. Check
`total` for all eligible cycles and `slow` for the most expensive
eighth on each side. The `walsh` signed-rank diagnostic assumes
independent symmetric log errors. Strict alternation always gives
the same label eight windows apart. Consequently there is no
opposite-label lag-8 contrast for the earlier `steady` estimator.
We omit that diagnostic on the new arm. The original arm keeps it.

Each session has 17 independently timed conditions. Each has 18 seconds
including placement and any in-budget retries, allowing the last process
to finish. We retain the 44-group process minimum, 24 accepted processes,
90% coverage and family factor 504 for 456 interval rows per host.
A detection requires a centered matching A/A, a centered primary A/A
for that arm and a trial interval strictly in the expected direction.
An unresolved trial stays `INCONCLUSIVE`. Neither an alternative
schedule nor a replay changes the original primary decision.

## Reproduce

Follow the [Linux capture and checksum instructions](../steady/README.md#reproduce)
with the same fresh build of `native` on both hosts. Append
`--alternate` to both `stage_study.py` commands and to the audit.
Keep `--steady`, the placement flags and the AMD switch retry.

```bash
python3 "$driver/stage_audit.py" /path/to/captures sessions.csv \
  --retry-switches --placement --steady --alternate
```

The audit checks the alternating pattern and 12-group reversals.
It compares the shared anchors after accounting for the second half
of each group and replays votes with the actual labels. Use only
`whole` rows to total process attempts. Raw captures are required
to reconstruct the intervals. Both hosts ran the same executable
with SHA-256 `311f2f8648d9a9226565604a752ed5bcd8cbd922a4f52eb69b368496a3beefd6`.
We checked the compiled instruction sequences of both workload loops
against a build from before the order change.
