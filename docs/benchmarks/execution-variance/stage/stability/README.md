# Can we detect a real 0.01% slowdown?

This page preserves the original decision rule and data.
The [follow-up study](agreement/README.md) explains why the original
rule withheld five larger regressions and how the revised audit handles them.

**One extra iteration remained `INCONCLUSIVE` in every whole-loop trial.**
In six new sessions per CPU, we compared 10000 iterations with 10001.
That adds 0.01% more work by count. The median increase was six retired
instructions. Its cycle cost depends on which instructions execute and
what the processor is waiting for.

On Intel with alternating A/B windows, the new estimate found **5/6**
uniform +0.01% cycle shifts in replay. On the physical one-step test its
median estimate was only **+0.0040%**. Every interval included zero.
The experiment improves sensitivity in some conditions, but it does
not establish reliable detection of a real 0.01% regression.

[Session results](sessions.csv) · [Stress cases](stress.csv) ·
[Reproduction and integrity](#how-to-reproduce-the-comparison)

![Primary and diagnostic intervals for one extra step, all crossing zero in six sessions per CPU and schedule](intervals.png)

The dashed line marks the target. The black line marks zero. The two
rows use different horizontal scales. Points show primary medians
and diagnostic pseudomedians.

## How much did the estimates move?

We used the same accepted processes for every comparison within a row.
Each process contributes one estimated percent change in cycles.
The standard deviation (SD) measures the spread of those estimates
within a session. It does not measure absolute counter accuracy or the
variation of individual CPU cycles. Values below are medians over six
sessions of the physical one-step test, in percentage points.

| Workload and schedule | Primary SD | New SD | Change in SD | Primary width | Walsh width | New width |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branch, mirrored | 0.08007 | 0.06965 | −13.0% | 0.03234 | 0.02623 | 0.02373 |
| Intel branch, alternating | 0.07879 | 0.05616 | −28.7% | 0.03164 | 0.02553 | 0.01941 |
| AMD memory, mirrored | 0.01997 | 0.02038 | +2.1% | 0.01174 | 0.01010 | 0.00896 |
| AMD memory, alternating | 0.02389 | 0.02239 | −6.3% | 0.01453 | 0.01229 | 0.01100 |

The primary estimate (`whole`) uses a sign interval. The `walsh` row uses
the same process estimates with a signed-rank interval. The new `stability`
row changes the estimator and uses that same signed-rank procedure.
On alternating Intel captures, the new intervals were **38.7% narrower**
than primary and **24.0% narrower** than Walsh. The latter comparison
isolates the estimator change. SD fell in all 12 Intel comparisons
and only 5 of 12 AMD comparisons. A narrower interval can coexist with
more spread, as it did on mirrored AMD captures.

## Detection on hardware

Each entry counts detections out of six. The two-step sweep ran only
under mirrored crossover. For the periodic trial, B executes eight extra
steps in the first group of each eight. The last column is a separate
larger positive control. Withheld trials count as `INCONCLUSIVE`.

| Workload and schedule | Estimate | +1 step | +2 steps | Periodic | Larger control |
| --- | --- | ---: | ---: | ---: | ---: |
| Intel mirrored | Primary | 0 | 3 | 0 | 6 |
| | Walsh | 0 | 6 | 0 | 6 |
| | Stability | 0 | 6 | 0 | 5 |
| Intel alternating | Primary | 0 | — | 0 | 6 |
| | Walsh | 0 | — | 0 | 6 |
| | Stability | 0 | — | 1 | 6 |
| AMD mirrored | Primary | 0 | 0 | 6 | 6 |
| | Walsh | 0 | 1 | 6 | 6 |
| | Stability | 0 | 6 | 6 | 5 |
| AMD alternating | Primary | 0 | — | 6 | 6 |
| | Walsh | 0 | — | 6 | 6 |
| | Stability | 0 | — | 6 | 3 |

For two extra steps, the stability estimate was +0.02064% on Intel
and +0.00580% on AMD. The older Walsh method already detected all six
Intel cases. The new estimator improved the AMD count from 1 to 6.
For periodic work, the existing affected-position check (`offset_0`)
caught 5/6 cases on Intel and 6/6 on AMD with either schedule.

**Keep the primary verdict.** The primary test caught all 24 larger
controls on these two schedules. The diagnostic withheld five due to
disagreement with unadjusted cycles. These were Intel mirrored session 3,
AMD mirrored session 2 and AMD alternating sessions 1, 2 and 6.
No primary decision or local, total or slow-window estimate changed.

## Known changes in replay

We scaled every eligible B cycle count in A/A by 1.0001 or 0.9999.
The entries give **increases / decreases detected**, each out of six.
The same sessions contribute to both directions. All matching primary
and stability A/A intervals contained zero.

| Workload and schedule | Primary | Walsh | Stability | Stability detected both |
| --- | ---: | ---: | ---: | ---: |
| Intel mirrored | 0 / 0 | 0 / 1 | 1 / 3 | 0 |
| Intel alternating | 0 / 1 | 0 / 3 | 5 / 5 | 4 |
| AMD mirrored | 6 / 6 | 6 / 6 | 6 / 6 | 6 |
| AMD alternating | 6 / 5 | 6 / 6 | 6 / 6 | 6 |

A uniform shift is an arithmetic sensitivity check on recorded cycles.
It cannot reproduce changes in cache behavior or branch prediction
caused by a code change. Six sessions also give limited evidence about
the next run.

## What changed in the audit?

The optional [estimator](../../../../../benchmarks/execution-variance/stability.py)
runs after capture. We chose the following parameters using the earlier
[v0.1.7 A/A captures](../../../leaf-study/README.md#sensitivity-controls)
and kept them fixed for this evaluation. The release itself does not
include this new option.

* **Intel branching.** Within each 16-window group we form B minus A
  log-cycle contrasts for windows with different labels. The mirrored
  schedule weights distances 1 and 3 by 0.65 and 0.35. Alternation uses
  equal weights at distances 1, 3, 5 and 7. We subtract 0.0002 times
  the pair's miss difference after centering it on the mean B minus A
  miss count for that process and group index modulo eight. This fitted
  weight is specific to the workload. At each distance we take the median
  plus the mean residual clipped to ±0.003 log units. We combine 99% of
  this estimate with 1% of the untrimmed difference in mean log cycles.
  At fixed misses, increasing any eligible B cycle count raises the estimate.
* **AMD memory.** Sort the eligible log cycles separately for A and B.
  Split each distribution into eight equal-mass bands, dividing a boundary
  observation proportionally. Weight the band means from low to high by
  1%, 45%, 20%, 15%, 5%, 10%, 3% and 1%. Subtract the A estimate from B.
  Miss counters do not enter this estimate.

Convert each process result `x` to percent with `100 × expm1(x)`.
A process needs 44 of 48 usable groups. A group needs at least three
complete quartets. Each condition needs 24 accepted processes, at least
90% coverage and 18 seconds. Reused windows never count as independent
processes.

The audit computes a paired sign interval for the median gap between
the diagnostic and primary process ratios. In this study, if zero lay
outside it, the diagnostic interval was withheld. Passing this check does not establish
equivalence. Detection requires the matching primary and diagnostic A/A
intervals to include zero and the trial interval to exclude zero in
the expected direction. Signed-rank intervals assume independent,
symmetric log errors. Drift and asymmetry can invalidate that assumption.
We use a separate correction factor of 504 for 72 diagnostic intervals
and 72 gap checks per host. There is no joint coverage claim across
hosts, earlier families or replays.

### Stress cases and limits

[336 stress rows](stress.csv) describe changes in the process median
before applying the agreement check. Calculate the response in percent
as `100 × (after − before) / (100 + before)`, with both medians in percent.
Recompute `estimate.evaluate`, `stability_votes` and `intermittent.scores`
on the same valid A/A windows for each of these 14 changes per capture.

* `uniform` adds 0.01% to B cycles. `counter_by_offset` adds one branch
  miss on Intel or one cache miss on AMD to each B window in even groups.
  `coupled` does both. The cycle effect was preserved to within 1e−12
  in log units for every eligible process.
* `counter_period7` adds 100 misses to B every seventh group starting
  at zero. `counter_tail` adds 100 misses to the slowest eighth of B.
  Neither changes cycles. The unguarded Intel estimate moved by about
  +0.21% to +0.22%. The agreement check withheld all 24 affected Intel
  results. Other miss patterns can still bias the estimate.
* Replays 0–7 apply a 0.08% cycle penalty to B at one offset modulo eight.
  The `tail` replay applies that penalty only to the slowest eighth of B
  per process, rounding the count up. Use `estimate.perturb` for both.
  On alternating Intel captures, the tail response was only +0.00110%
  for stability, +0.01093% for `total` and +0.08000% for `slow`.
  Inspect the last two channels for occasional regressions.

## How to reproduce the comparison

The current audit uses the [revised direction check](agreement/README.md).
On the original captures it returns five additional intervals listed in
[previous-controls.csv](agreement/previous-controls.csv). The other
2011 rows match the original [session table](sessions.csv).

Use the [same capture procedure](../alternate/README.md#reproduce) on
the Intel and AMD hosts. Each of six sessions per host runs 17 conditions.
Each condition has 18 seconds including placement, process startup and
in-budget retries. The last process can finish after 18 seconds. No additional
reference pass is needed. With the raw captures in `intel/` and `amd/`,
run the following from the repository root with NumPy installed.

```bash
driver=benchmarks/execution-variance
PYTHONPATH=tools:benchmarks python3 "$driver/stage_audit.py" /path/to/captures sessions.csv \
  --retry-switches --placement --steady --alternate --odd-lags --bursts --stability
```

The [audit](../../../../../benchmarks/execution-variance/stage_audit.py)
reconstructs the recorded votes and verifies the manifests, schedules,
placement and switch masks. The public CSV contains summaries. To
regenerate the figure, place the CSV next to [plot.py](plot.py) and
run the script with Matplotlib. Count attempts only on `whole` rows.

### Capture integrity

We verified all 36 files against the two SHA-256 manifests. Both hosts
used the [previous control](../../../leaf-study/README.md#sensitivity-controls)
executable with SHA-256
`311f2f8648d9a9226565604a752ed5bcd8cbd922a4f52eb69b368496a3beefd6`.
Intel accepted 56472 of 58283 process attempts and AMD accepted 24403
of 24575. All 204 conditions met the primary coverage and time requirements.
Omitting `--stability` produced identical values for every original field
on all 1872 original rows. The option adds 144 diagnostic rows plus
per-condition dispersion and agreement fields.

Intel ran continuously. AMD required a confirmed 2 MiB page for each process.
One initial preflight failed. We discarded 27 partial attempts at a session
after allocation failures and four after incomplete context-switch records.
We verified the saved first session before resuming sessions 2–6. The resumed
launcher checked up to four private huge pages before an attempt and released
them before timing. It did not change host settings or the measured code.
Waiting for memory and restarting incomplete sessions increased wall time.
Different background load across those periods may affect comparability.
No completed session was replaced.
