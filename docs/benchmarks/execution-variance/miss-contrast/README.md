# How much cycle noise follows branch and cache misses?

29 December 2026 · Six fresh sessions on each host · 18 seconds per condition

**Intel branching resolved both simulated ±0.01% shifts in 6/6 sessions
when the replay held miss counts fixed. AMD memory did so in 0/6.**
The primary cycle interval resolved both directions in 0/6 on either
machine. The new interval answers a narrower question. Even a small
change in misses can reverse its apparent direction when raw cycles
stay constant. Use the primary A/B result for regressions.

[Physical measurements](physical.csv) · [Intervals and decisions](intervals.csv) · [Reproduction](#reproduce-the-study)

![Thresholds for resolving both signs of a uniform shift, by CPU, session and estimate](resolution.png)

## Uniform replay

We multiplied every valid B cycle count in A/A by 1.0001 or 0.9999.
We left instructions, misses, switch masks and order unchanged. Each
session stands alone. All 12 primary and conditional A/A intervals
contained zero. We checked the replay by recomputing the estimates
from the shifted windows in all 12 sessions.

| Workload | Estimate | Width (pp) | Worst threshold | +0.01% | −0.01% | Both |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Intel branching | Primary | 0.04046 | 0.02389% | 0/6 | 0/6 | 0/6 |
| Intel branching | Cycle-only lags | 0.02958 | 0.01828% | 0/6 | 0/6 | 0/6 |
| Intel branching | Conditional | 0.00931 | 0.00601% | 6/6 | 6/6 | 6/6 |
| AMD memory | Primary | 0.03292 | 0.02531% | 0/6 | 1/6 | 0/6 |
| AMD memory | Cycle-only lags | 0.02657 | 0.01862% | 1/6 | 1/6 | 0/6 |
| AMD memory | Conditional | 0.02426 | 0.02102% | 1/6 | 3/6 | 0/6 |

Width is the median full A/A interval in percentage points. For endpoints
L and H expressed in percent, the absolute shift must exceed
`max(−100L/(100+L), 100H/(100+H))` to clear zero in both directions.
The worst threshold is the largest across the six sessions. On AMD
even the best conditional threshold was 0.01227%.

Relative to the primary interval, the median paired reduction in width
was 77.0% on Intel and 27.9% on AMD. These comparisons include the
change from a sign interval to a signed-rank interval. The cycle-only
lag estimate uses the same signed-rank procedure as the conditional one.
Narrower conditional intervals describe sensitivity under the replay
assumption. They do not imply a faster workload or accuracy for arbitrary code.

## Physical controls

| Workload | Extra step, primary | Extra step, lags | Periodic, primary | Periodic, affected offset | Large positive, primary |
| --- | ---: | ---: | ---: | ---: | ---: |
| Intel branching | 2/6 | 6/6 | 0/6 | 0/6 | 6/6 |
| AMD memory | 0/6 | 0/6 | 2/6 | 6/6 | 6/6 |

**Extra** increases B from 10000 to 10001 steps. **Periodic** adds
eight steps in group 0 of every eight groups. Both schedule the same
amount of extra work. Neither guarantees exactly 0.01% more cycles.
The affected-offset estimate tests those groups only. The large positive
control changes branch predictability or flushes selected cache lines.
The conditional miss check withheld its interval in every large positive
control, while the original cycle test detected all twelve.

For a separate slow-tail replay we increased the slowest eighth of B
windows by 0.08%. The slow-eighth diagnostic detected that change in
6/6 AMD sessions and 0/6 Intel sessions. The primary and conditional
intervals missed it on both hosts. Read the absolute totals, upper
eighth and offset checks alongside the typical cost.

## Why the conditional estimate cannot decide a regression

A guard checks whether the interval for the change in misses includes
zero. That check alone does not establish equivalent miss rates. In
a stress replay we added 100 branch misses on Intel or 225 cache
misses on AMD to B in every eighth group. With and without a 0.08%
cycle increase in those windows, the guard withheld all 24 intervals.

We added a smaller stress test after reviewing the first results.
On Intel we added one branch miss to B in every second group. On AMD
we added two cache misses per B window. We also reversed each change,
clamping counts at zero. No cycle count changed in either test.

| Workload | Added misses suggested a speedup | Fewer misses suggested a slowdown | Added misses plus 0.01% delay cleared zero |
| --- | ---: | ---: | ---: |
| Intel branching | 6/6 | 5/6 | 0/6 |
| AMD memory | 1/6 | 1/6 | 0/6 |

These are directions suggested by the conditional endpoints **before**
requiring raw confirmation. A coupled replay also increased all valid B
cycles by 0.01% alongside the small increase in misses. Every conditional
interval then contained zero. A miss adjustment can obscure a real cost.

Consequently the offline conditional `status` can report a slowdown only
if the corresponding primary result also detects it. The stress cases
have no independent raw signal and stay `INCONCLUSIVE`. Only the
`plus` and `minus` columns test sensitivity under a known unchanged-miss
assumption. No library or public CLI decision uses these estimates.

## How the diagnostic works

The capture used Cyclemeter [v0.1.5](https://github.com/DzemalMemic/cyclemeter/tree/v0.1.5)
and the pinned crossover schedule. The new analysis runs offline on
the same windows. It adds no instrumentation, reference pass or timed
work. Each process supplies at most one vote. A valid group needs
three complete quartets out of four, a process needs 44 of 48 groups,
and a condition needs at least 24 valid processes and 90% coverage.

We chose the following constants on earlier pinned A/A data from the
[physical isolation study](../placement/physical/README.md) before
reading the new series. They are workload-specific coefficients, not
hardware miss latencies.

1. Subtract 0.000170 per branch miss on Intel or 0.000060 per cache
   miss on AMD from each natural log cycle count.
2. Start each side at its median. Recompute the weighted mean four
   times with weight `1 / (1 + ((value − center) / 0.007)²)`.
3. Take B minus A. On AMD average this log contrast equally with the
   [cycle-only lag estimate](../lags/README.md) in log units.
4. Convert each vote to percent with `100 × expm1(contrast)`. Use the
   existing Walsh signed-rank interval with the study's correction
   factor of 504. The signed-rank interpretation assumes independent
   processes and symmetric log changes. Missing or tied absolute log
   ranks and zero votes withhold the interval.
5. Check the sign interval for per-process mean B minus A misses per
   window, also with factor 504. If it excludes zero, withhold that
   conditional interval. Require both primary and conditional A/A
   intervals to cover zero before reporting a detection.

The `conditional` rows in the [CSV](intervals.csv) include `miss_low`,
`miss_median` and `miss_high` in misses per window. Blank fields mean
unavailable evidence. The added stress cases are exploratory. The
correction factor matches the historical benchmark and does not account
for every exploratory model considered over the lifetime of the project.

## Capture checks

We verified all 36 session and telemetry files by SHA-256, including
11781 Intel attempts (11385 accepted) and 5505 AMD attempts (all
accepted). The 48 elapsed times ranged from 18.002 to 18.075 seconds.
The first process ending after 18 seconds closes each condition.
Five AMD page allocation retries were charged to the first A/A budget.
No complete session was replaced. Both hosts recorded zero cgroup
quota throttles.

The median within-process relative MAD for AMD memory rose from 0.704%
in the earlier 3800 MHz study's **pinned reference** to 0.854% here.
Median sibling occupancy rose from 5.20% to 8.65%, and median endpoint
frequency fell from 4292 to 4168 MHz. These were separate captures
with different executable hashes. The observations cannot isolate a
single cause. Interval comparisons above always use identical samples.

## Reproduce the study

Use Linux x86-64 with user-space PMU access, perf switch events and CPU
frequency telemetry. The memory workload verifies a 2 MiB transparent huge
page. Build the [native driver](../phase/README.md#reproduction) and
[launcher](../placement/README.md#reproduction) once and use those same
binaries on both hosts. Run each capture in a fresh directory. Set
`HOST=intel WORK=branch CPU=3 SIBLING=1` on the Core i7-7500U and
`HOST=amd WORK=memory CPU=2 SIBLING=8` on the Ryzen 5 3600XT. Adjust
CPU numbers for a different topology. The final CPU must be on a separate
physical core.

```bash
repo=$PWD
driver=$repo/benchmarks/execution-variance
export PYTHONPATH="$repo/tools:$driver:$repo/benchmarks/quicksort"
(
  set -eu
  mkdir "$HOST"
  cp native smt_exec "$HOST/"
  cd "$HOST"
  trap 'echo $? >series.status' EXIT
  CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/placement_study.py" \
    "$WORK" "$CPU" "$SIBLING" 0 --pinned >series.log 2>&1
  sha256sum pinned/"$WORK"/{session-*.json,session-*.jsonl,telemetry-*.jsonl} >results.sha256
)
```

Place the `intel` and `amd` folders under the same parent. With NumPy
installed and the same Python path, run the following command with
assertions enabled.

```bash
python3 "$driver/placement_audit.py" /path/to/parent --pinned
```

The audit checks service completion, file hashes, schedules, time budgets,
switch masks, telemetry and process votes. It writes `physical.csv` and
`intervals.csv`. Reanalysis needs the original JSON and JSONL files.
The CSVs here contain the derived measurements and decisions.

The capture used a wrapper around the same pinned block with a page
availability preflight on AMD. Each 10% pilot ran before the timed
conditions. Session starts after the first included a 20-second pause.
Neither host changed the CPU frequency policy or disabled an SMT sibling.

| Executable | SHA-256 |
| --- | --- |
| `native` | `cdbc89d530939d35a4e702e32d6f8d12cc0c9933b1345b6fc95ce78300924568` |
| `smt_exec` | `8cef6fc1ea10d1791bf67e93e07b488c3c645113d5c02b46332cbb44c0b58432` |
