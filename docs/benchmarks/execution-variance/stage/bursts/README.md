# Detecting recurring cycle regressions

30 December 2026 · Six sessions per host · 18 seconds per condition

**A recurring slowdown became visible at the affected position in 5/6
Intel and 6/6 AMD sessions with the reference schedule.** A uniform
0.01% cycle change remains unresolved in many sessions. Keep the
primary decision and inspect both total cycles and the slowest windows.

[1872 interval rows](sessions.csv) · [264 sensitivity checks](replay.csv) · [Method](#method) · [Reproduce](#reproduce)

## Intel branching

In the periodic control, B runs eight extra steps in the first group
of every eight. The new position-specific diagnostic found that
slowdown in **5/6 mirrored** and **4/6 alternating** sessions. The
primary whole-loop interval included zero in all twelve trials. No
other position showed a significant increase in these trials.

| Intel, measured condition | Mirrored primary | Mirrored balanced | Alternating primary | Alternating balanced |
| --- | ---: | ---: | ---: | ---: |
| One extra step every time | 0/6 | 0/6 | 0/6 | 0/6 |
| Eight extra steps every eighth group | 0/6 | 0/6 | 0/6 | 0/6 |
| Larger regression | 6/6 | 6/6 | 6/6 | 6/6 |

The local median estimate at the affected position was +0.04255%
under the mirrored schedule and +0.03763% under alternation. The
corresponding median interval widths were 0.07093 and 0.06754
percentage points. The local estimates describe the affected groups
only. Each full-loop test still includes the other seven positions.

The two small physical controls each add 0.01% to the number of
steps on average. Neither guarantees a 0.01% increase in cycles.
On the mirrored schedule the primary estimate for one extra step
was +0.00217% and the balanced estimate was +0.00249%. The median
interval width fell from 0.03047 to 0.02737 percentage points.
Using the original votes with a signed-rank interval gave 0.02600
percentage points. The narrower interval relative to the primary
therefore cannot be attributed solely to separating positions.

## AMD memory

The local test found the affected position in 6/6 periodic trials
on each schedule. The other seven offsets had no detections in these
trials. At offset 0 the median estimate was +0.10454% under mirrored
crossover and +0.09612% under alternation.

| AMD, measured condition | Mirrored primary | Mirrored balanced | Alternating primary | Alternating balanced |
| --- | ---: | ---: | ---: | ---: |
| One extra step every time | 0/6 | 0/6 | 0/6 | 0/6 |
| Eight extra steps every eighth group | 6/6 | 5/6 | 5/6 | 5/6 |
| Larger regression | 6/6 | 6/6 | 6/6 | 6/6 |

The new balanced estimate missed one periodic slowdown that the
mirrored primary detected. It remains a diagnostic. A typical cost
can miss a burst even if its interval is narrower. For one extra
step, the median interval width changed from 0.02402 to 0.02312 pp
under mirrored crossover and from 0.02000 to 0.02042 pp under
alternation. The original signed-rank estimates on those samples
gave widths of 0.02063 and 0.01802 pp.

## Is a 0.01% cycle shift detectable?

We multiplied every eligible B cycle count in A/A by 1.0001 or
0.9999. Each entry counts sessions out of six. The last column
requires detection of both signs in the same session. These replays
isolate a known proportional cycle change from the effect of adding
an iteration. We kept all previous channels in [sessions.csv](sessions.csv).

| Workload | Schedule | Estimate | +0.01% | −0.01% | Both |
| --- | --- | --- | ---: | ---: | ---: |
| Intel | Mirrored | Primary | 0 | 1 | 0 |
| Intel | Mirrored | Balanced | 0 | 2 | 0 |
| Intel | Alternating | Primary | 1 | 1 | 0 |
| Intel | Alternating | Balanced | 1 | 2 | 0 |
| AMD | Mirrored | Primary | 3 | 2 | 2 |
| AMD | Mirrored | Balanced | 4 | 2 | 2 |
| AMD | Alternating | Primary | 1 | 3 | 0 |
| AMD | Alternating | Balanced | 1 | 4 | 0 |

### Periodic and slow-window stress tests

The [replay data](replay.csv) use the same A/A captures. For each
schedule and session, we applied a 0.08% cycle penalty separately at
each of the eight B offsets. All four host and schedule combinations
resolved the affected offset in 48/48 replays. Those replays reuse
six sessions. They do not constitute 48 independent trials. The
balanced response was +0.0099965% in each replay, but many of its
intervals still included zero. A known penalty at a fixed position
is easier to isolate than a smaller shift spread over every window.

We also applied 0.08% to just the slowest eighth of eligible B windows
per process, rounding the window count up. This delay can move between
positions. The table shows median responses across sessions, measured
as `100 × ((100 + after) / (100 + before) − 1)` using process medians
in percent. These responses need not pass a significance test.

| Workload | Schedule | Primary | Balanced | Total | Slowest eighth |
| --- | --- | ---: | ---: | ---: | ---: |
| Intel | Mirrored | 0.00073% | 0.00057% | 0.01087% | 0.08000% |
| Intel | Alternating | 0.00037% | 0.00036% | 0.01090% | 0.08000% |
| AMD | Mirrored | 0.00175% | 0.00241% | 0.01026% | 0.08000% |
| AMD | Alternating | 0.00189% | 0.00218% | 0.01025% | 0.08000% |

The balanced estimate still attenuates slow-window penalties. Inspect
`total` and `slow` even when the local tests are inconclusive. We added
250 to both miss counters on B during the stress checks. The resulting
uniform and periodic log shifts matched the expected shifts to within
1e-12 for every accepted process. The model never subtracts cycles
attributed to a miss.

To reproduce the 264 rows, start with the accepted processes of each
A/A capture on the two intact schedules. Recompute `burst_votes`,
`estimate.evaluate` and `intermittent.scores` after each change.
Use `estimate.perturb` with offsets 0 to 7 or `"tail"` for the
concentrated changes. For uniform changes multiply B cycles by the
factors above. Check each shifted signed-rank interval against the
original A/A gates. The local verdict in each numbered replay refers
only to the perturbed position.

## Capture integrity

We verified the 36 session files against both SHA-256 manifests.
Both hosts ran the same executable as the earlier study
(`311f2f8648d9a9226565604a752ed5bcd8cbd922a4f52eb69b368496a3beefd6`).
Intel accepted 56522 of 58344 process attempts. AMD accepted 23996
of 24032. All 204 conditions passed coverage, every reported A/A
interval contained zero and the timed blocks lasted 18.000 to 18.078
seconds including the final process.

AMD required a 2 MiB page. Seven partial sessions failed that check.
During session 5, fifteen attempts reported incomplete context-switch
records before the service reached its runtime limit on another attempt.
After two allocation waits expired, the next service retained the four
completed sessions byte for byte and ran sessions 5 and 6 with their
original seeds. We kept no partial attempts in the completed series.
The waits between sessions and interrupted attempts increased wall time
and may have changed background load. They did not extend the budget
of a completed condition. No host settings changed.

## Method

Each host runs the same 17 conditions as the [previous study](../center/README.md).
Each condition gets 18 seconds, including process startup and retries.
The final process can finish after the deadline. The new calculations
happen after capture. The native workload and timed code are unchanged.

Number the 48 groups in a process from 0 to 47. Group 0, 8, 16, 24,
32 and 40 belong to offset 0. There are eight offsets. Each gets its own
A/A control, trial and interval. The phase of a physical burst in this
experiment is known in advance. The audit always reports all eight
positions, including inconclusive ones. It uses the original group
numbers even when a group is lost.

For each offset, start from the existing paired log change on its
eligible groups. At each distance 3, 5 and 7 within a group, orient
opposite-label pairs as log B minus log A. Subtract the starting
estimate and average the [bounded residuals](../center/README.md#how-the-new-estimate-works)
separately by distance. Add the mean of these three corrections with
weight 1 under strict alternation and 0.5 under mirrored crossover.
Miss counts play no part in this calculation.

The eight adjusted log ratios give eight local estimates. Their
arithmetic mean gives the `balanced` log ratio for that process.
Convert each log ratio to percent with `100 × expm1(x)`. Each
process contributes once per interval. A 0.08% penalty applied to
one entire offset gives an exact local shift of 0.08% and a balanced
shift of `100 × (1.0008^(1/8) − 1)`, about 0.0099965%. Equal weight
per position differs from the ratio of total cycle counts.

### Calibration and uncertainty

We chose one correction weight per schedule before fresh collection.
We compared weights 0, 0.5 and 1 using the mean signed-rank interval
width on the previous six A/A sessions, averaging all eight offsets
and both workloads equally. We also explored doubling the correction
but limited the diagnostic to one full correction. Widths below use
percentage points (pp).

| Previous A/A | Weight 0 | Weight 0.5 | Weight 1 |
| --- | ---: | ---: | ---: |
| Intel alternating | 0.069381 | 0.068100 | 0.067303 |
| Intel mirrored | 0.071623 | 0.070738 | 0.072168 |
| AMD alternating | 0.052426 | 0.052141 | 0.051928 |
| AMD mirrored | 0.053541 | 0.053021 | 0.052732 |

A group needs three complete quartets out of four. A process needs
44 valid groups out of 48, leaving at least two per offset. All
channels retain the 18-second budget, at least 24 accepted processes
and 90% coverage. Both the matching A/A and the primary A/A must
include zero. The trial interval must lie strictly in the expected
direction. Unsupported counts, zero log votes and ties in absolute
log votes withhold the signed-rank interval. Missing evidence stays
`INCONCLUSIVE`.

The signed-rank intervals use Walsh averages of process log ratios.
They assume independent processes and symmetric log errors. Drift
and asymmetry can affect the results. The new diagnostics use a
separate correction factor of 504 for 432 intervals per host
(6 sessions × 2 schedules × 4 conditions × 9 channels). The original
504 rows per host retain their own correction. There is no joint
coverage claim across these families, hosts or replays. The audit
does not promote a local hit to a whole-loop regression.

## Reproduce

Use the [previous capture procedure](../alternate/README.md#reproduce).
Keep the same placement options, switch checks and `--steady --alternate`
on both hosts. Add `--bursts` only during offline analysis.

```bash
python3 "$driver/stage_audit.py" /path/to/captures sessions.csv \
  --retry-switches --placement --steady --alternate --odd-lags --bursts
```

Count attempts once on the `whole` row. The archived CSV contains
session summaries. Recomputing the intervals requires the raw captures.
Omitting `--bursts` reproduced the previous study's 1008 rows byte for byte.
