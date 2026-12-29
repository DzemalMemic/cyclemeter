# CPU placement, SMT contention and frequency stability

29 December 2026 · Six sessions per host · 18 seconds per condition

**Keep plain CPU pinning as the reference.** None of the six policies
resolved both +0.01% and −0.01% cycle changes in the same session with
the primary interval. The private Linux core scheduling cookie left
no usable A/A interval on either host. The maximum utilization hint
did not make small changes reliably detectable.

[All physical results](physical.csv) · [All interval decisions](intervals.csv) · [Reproduction](#reproduction)

![Process acceptance, endpoint clock spread and cycle detection thresholds for all six sessions](placement.png)

The green band marks the target. A dot needs to fall **below 0.01%**
to resolve both directions. Fractions count sessions with centered
A/A intervals. Missing intervals count against detection.

## Intel branching

Changing the hint from `pinned` to `high` narrowed the median primary
A/A interval from 0.04061 to 0.03964 percentage points. Only three of
six session widths improved. Both policies had a median endpoint clock
spread of 0.007% near 3500 MHz. The standard deviation of the B minus A
branch-miss difference moved from 3.363 to 3.309 misses per window.
Neither policy detected a uniform +0.01% slowdown. Each detected the
−0.01% speedup once. Even the offline lag estimate resolved both
directions in 0/6 sessions under each policy.

Moving the same competing task from another core to the SMT sibling
narrowed the primary interval in **all six** sessions. It also increased
the measured median cycle count in **all six**. The median of the six
paired cycle changes was +0.125%, over twelve times the target. The
number of accepted A/A processes fell from 2442 to 2305. A narrower
interval with different execution costs is a poor reason to add load.

The private cookie eliminated usable A/A intervals. With no added load,
the ring count rose from 0.69 to 175.81 per attempt. Switch masks alone
explain all 2771 rejected A/A attempts under `isolated` and all 2039
under `protected`. There was no cgroup CPU quota throttling during the
run. The ring cannot identify which other task triggered a switch.

The primary check detected the large positive control in every session
with a centered A/A. It never detected the periodic physical change.
The offline check at the affected offset also missed that physical
change, even though it detected the simulated 0.08% burst in all six
pinned sessions. These outcomes distinguish sensitivity to a known
change in cycle counts from sensitivity to real extra work.

## AMD memory

Plain pinning supplied the most usable A/A intervals, four of six.
Session 3 kept 115/220 attempts and session 5 kept 194/231. Both fell
below 90% and remain `INCONCLUSIVE`. All 175 rejected attempts across
the six pinned controls failed the switch mask check.

Pinned detected the uniform +0.01% replay twice and −0.01% once, in
different sessions. Session 6 illustrates why width alone is insufficient.
Its interval was [−0.00529%, +0.01041%]. A +0.01% shift cleared zero,
but a −0.01% shift did not. The offline lag and calibrated estimates
each resolved both directions in 2/6 pinned sessions. Neither changes
the primary result.

The high utilization hint reduced median endpoint spread from 1.500%
to 1.410%. Both median readings were 4267 MHz. Only two sessions met
the A/A gate with the hint, down from four. With the competing process
on the SMT sibling only sessions 1 and 2 qualified. They had narrower
intervals than the same sessions with the competitor on a different
core, but the other four lacked sufficient coverage. Medians computed
from these different subsets cannot establish a general improvement.

The primary interval detected the periodic physical change in 2/6
pinned sessions. The separate check at the affected group offset
detected it in 4/6. No policy reliably detected a single extra memory
step. Reporting the offset separately keeps the intermittent change
visible even when the primary result stays `INCONCLUSIVE`.

## Capture integrity

Both hosts ran the same benchmark and launcher binaries. We verified
216 captured files, replayed 93126 attempted processes across 288
completed conditions and reproduced the stored votes and decisions.
Recorded condition times ranged from 18.000 to 18.106 s. The Intel
run completed uninterrupted.

On AMD an initial preflight failed before recording. A subsequent run
stopped during the fifth policy of session 1 after repeated page
allocation failures. The four finished blocks were copied and verified
by SHA-256. Collection resumed with the interrupted policy. Across the
two recording jobs, 19 incomplete block attempts were set aside after
allocation failures. The service waited for a 2 MiB page using a separate
private mapping, released it and retried incomplete work in the original
order. Each retained memory attempt confirmed 2048 KiB of anonymous huge
pages. No completed block was repeated based on its interval or verdict.

The pauses and interrupted attempts increased total wall time. They do
not contribute votes to the completed blocks. The standard driver retries
a failed allocation with the same seed up to eight times within a condition,
then allows up to three whole-block restarts for allocation failure.
After exhaustion the service used the additional availability check and
resumed the affected block. System load and memory availability varied
during collection. The results describe these two runs with those limits.

## Detection at 18 seconds

Each row covers six sessions. **Centered** counts usable A/A intervals
containing zero. **Width** is their median width in percentage points.
**Worst** is the largest two-direction threshold among those sessions.
A missing interval has no threshold. For endpoints L and H in percent,
the shift must exceed `max(−100L/(100+L), 100H/(100+H))` to resolve both
directions. Thresholds use unrounded endpoints.

**+** and **−** count uniform replay detections at ±0.01%. **Both**
requires both hits in one session. **Extra**, **Periodic** and **Positive**
count physical detections. A zero in a detection column means all six
comparisons in that row stayed `INCONCLUSIVE` for that test.

| Host | Policy | Centered | Width | Worst | + | − | Both | Extra | Periodic | Positive |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel | pinned | 6/6 | 0.04061 | 0.03089% | 0 | 1 | 0 | 2 | 0 | 6 |
| Intel | high | 6/6 | 0.03964 | 0.03255% | 0 | 1 | 0 | 1 | 0 | 6 |
| Intel | separate | 6/6 | 0.04631 | 0.03157% | 0 | 0 | 0 | 2 | 0 | 6 |
| Intel | sibling | 6/6 | 0.03838 | 0.02868% | 0 | 0 | 0 | 3 | 0 | 6 |
| Intel | isolated | 0/6 | — | — | 0 | 0 | 0 | 0 | 0 | 0 |
| Intel | protected | 0/6 | — | — | 0 | 0 | 0 | 0 | 0 | 0 |
| AMD | pinned | 4/6 | 0.02105 | 0.02727% | 2 | 1 | 0 | 0 | 2 | 4 |
| AMD | high | 2/6 | 0.03472 | 0.02124% | 0 | 0 | 0 | 0 | 0 | 2 |
| AMD | separate | 3/6 | 0.04289 | 0.02394% | 0 | 0 | 0 | 0 | 1 | 3 |
| AMD | sibling | 2/6 | 0.01833 | 0.01224% | 0 | 2 | 0 | 0 | 1 | 2 |
| AMD | isolated | 0/6 | — | — | 0 | 0 | 0 | 0 | 0 | 0 |
| AMD | protected | 0/6 | — | — | 0 | 0 | 0 | 0 | 0 | 0 |

## Occupancy, frequency and cycle cost

These are A/A results. **Accepted** is the sum of valid processes over
all attempts. **Lost** counts processes excluded by switch masks alone.
**Ring** is the mean number of recorded switches per attempt. **Sibling**
and **CPU 0** show median session occupancy. **MHz** and **Spread** are
medians of session clock summaries. **Cycles** is the median of session
medians of per-process window medians. **MAD** measures variation across
process medians, normalized by the session median. Only sessions meeting
the process coverage rules contribute to Cycles and MAD.

| Host | Policy | Accepted | Lost | Ring | Sibling | CPU 0 | MHz | Spread | Cycles | MAD |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel | pinned | 2851/2945 | 94 | 0.69 | 4.16% | 3.38% | 3500 | 0.007% | 131643 | 0.163% |
| Intel | high | 2839/2942 | 103 | 0.81 | 4.14% | 3.58% | 3500 | 0.007% | 131640 | 0.169% |
| Intel | separate | 2442/2593 | 151 | 1.18 | 4.81% | 20.69% | 3500 | 0.008% | 131744 | 0.202% |
| Intel | sibling | 2305/2378 | 73 | 0.83 | 23.05% | 3.99% | 3500 | 0.007% | 131911 | 0.185% |
| Intel | isolated | 0/2771 | 2771 | 175.81 | 3.56% | 4.11% | 3500 | 0.006% | — | — |
| Intel | protected | 0/2039 | 2039 | 135.78 | 21.36% | 4.81% | 3500 | 0.008% | — | — |
| AMD | pinned | 1207/1382 | 175 | 29.06 | 5.32% | 7.52% | 4267 | 1.500% | 365960 | 0.366% |
| AMD | high | 1100/1368 | 268 | 56.49 | 5.49% | 7.84% | 4267 | 1.410% | 369659 | 0.391% |
| AMD | separate | 1067/1274 | 207 | 43.55 | 6.02% | 25.20% | 4267 | 1.744% | 368204 | 0.429% |
| AMD | sibling | 1076/1311 | 235 | 40.23 | 22.77% | 8.22% | 4243 | 1.856% | 363395 | 0.155% |
| AMD | isolated | 15/1255 | 1240 | 342.35 | 3.67% | 9.25% | 4267 | 1.226% | — | — |
| AMD | protected | 3/1012 | 1009 | 261.77 | 20.16% | 9.74% | 4245 | 1.742% | — | — |

## Follow-up

The [physical isolation study](physical/README.md) took the SMT sibling
offline and set per-CPU frequency limits. With local boost disabled, AMD
memory resolved both simulated ±0.01% shifts in 4/6 sessions. Intel
branching remained at 0/6. The results on this page cover the earlier
online-sibling study only.

## What ran

The same x86-64 executable used the crossover order on both hosts. The
Intel Core i7-7500U ran the branch workload on CPU 3 with CPU 1 as its SMT
sibling. The AMD Ryzen 5 3600XT ran the 2 MiB pointer chase on CPU 2 with
CPU 8 as its sibling. CPU 0 was on a different physical core in both cases.
These are different workloads, so compare policies within a host.

| Policy | Benchmark task | Competing task |
| --- | --- | --- |
| `pinned` | Fixed CPU, default scheduling | None added |
| `isolated` | Private Linux core scheduling cookie | None added |
| `high` | Both task utilization clamps set to 1024 | None added |
| `separate` | Same as pinned | CPU 0 |
| `sibling` | Same as pinned | Other thread on the same physical core |
| `protected` | Private core scheduling cookie | Other thread on the same physical core |

The controller checks the topology and pins itself before starting the
children. Each attempt uses the same launcher. It verifies requested
settings before executing `native`. The competing process targets 800 µs
of work every 4 ms. It signals readiness before the benchmark and exits
after that attempt. Compare `sibling` with `separate` to account for
the extra process and its launch cost. Actual CPU occupancy can differ
even with the same requested duty cycle.

A private cookie restricts which tasks may run simultaneously on sibling
threads. Other tasks can still preempt the benchmark. SMT stayed enabled,
interrupts were left in place and the OS could schedule other work.
The `high` policy requests maximum utilization for the benchmark task.
The CPU driver still controls frequency. No governor or system-wide
frequency limit changed.

Each of six sessions ran all six policies. Every policy appears once
at each position and every ordered pair of neighboring policies occurs
once within sessions. There was a 20 s pause between sessions. Within a
policy, four conditions ran in seeded, interleaved rounds. Each had its
own **18 s** of elapsed attempt time including startup, competitor
setup and teardown, warm-up, allocation retries, measurement and telemetry.
The last attempt finishes even when it crosses the budget. A separate
10% pilot ran before recording.

- **A/A** runs identical work. We replay a uniform cycle shift of +0.01%
  and −0.01% separately on these observations. Both directions must pass
  in the same session for a two-direction hit.
- **Extra** adds one step to each 10000-step B window. **Periodic** adds
  eight steps to every eighth group instead. Both add 0.01% more scheduled
  work. The processor determines the actual cycle change.
- **Positive** replaces 512 alternating branch flags with random flags on
  Intel or evicts 64 cache lines before B on AMD. This is a larger physical
  change. See [control definitions](../phase/README.md#what-the-controls-measure)
  for the separate burst and slow-tail replays.

## Reading the data

RDPMC records cycles, retired instructions, branch misses and cache misses.
The perf ring flags switches over 16 windows on Intel and four on AMD.
An attempt needs at least 44 of 48 groups with three complete quartets
each. A primary interval requires 24 or more accepted processes, at least
90% acceptance and the full budget. The two-sided sign interval retains
the existing 0.05/504 error budget. An A/A interval must contain zero.
The unrounded shifted interval has to clear zero in the expected direction.
Unavailable intervals are blank. Unresolved changes stay `INCONCLUSIVE`
and count against detection out of six. No sessions are pooled.

The [physical table](physical.csv) includes all four conditions.
`discarded_by_switch` counts masked windows. `processes_rejected_by_switch`
counts processes where the switch masks alone invalidate at least five
groups. `ring_switches` is the raw ring count. These quantities have
different units. Cycle and miss diagnostics require valid processes.

For every completed attempt, including those without a vote, the controller
samples `scaling_cur_freq` after the child exits. The reported spread is
100 × (p90 − p10) / median within a condition. These readings describe
endpoints only. A tight spread cannot establish stable frequency inside
a measured window. CPU occupancy uses the summed changes in `/proc/stat`
ticks from before competitor setup through the frequency read, before
teardown. Busy time excludes idle and I/O wait and counts guest time once.
The values include other activity on each logical CPU.

The [interval table](intervals.csv) separates the primary `sign` estimate
from offline diagnostics. Each diagnostic also requires its own A/A
check. [Lag estimates](../lags/README.md), group offsets and replays
cannot override a primary verdict. The library and CLI defaults are unchanged.

## Reproduction

Build `native` from the repository root as in the
[phase study](../phase/README.md#reproduction). Use the same pair of
executables on both machines. The hosts need Linux x86-64 with access
to user-space PMU counters, perf switch events, core scheduling, task
utilization clamps and CPU frequency telemetry. The memory workload
also requires a verified 2 MiB transparent huge page.

```bash
repo=$PWD
driver=$repo/benchmarks/execution-variance
export PYTHONPATH="$repo/tools:$driver:$repo/benchmarks/quicksort"
g++ -std=c++17 -O3 -Wall -Wextra -Werror benchmarks/quicksort/smt_exec.cpp -o smt_exec
```

Set `HOST=intel WORK=branch CPU=3 SIBLING=1` or
`HOST=amd WORK=memory CPU=2 SIBLING=8` for the machines above. Adjust
CPU IDs for other topologies, including the last argument, CPU 0.
Run in a fresh directory per host from Bash.

```bash
(
  set -eu
  mkdir "$HOST"
  cp native smt_exec "$HOST/"
  cd "$HOST"
  trap 'echo $? >series.status' EXIT
  CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/placement_study.py" \
    "$WORK" "$CPU" "$SIBLING" 0 >series.log 2>&1
  sha256sum */"$WORK"/{session-*.json,session-*.jsonl,telemetry-*.jsonl} >results.sha256
)
```

Place the `amd` and `intel` captures under one parent. With NumPy installed,
the same Python path and assertions enabled, run
`python3 "$driver/placement_audit.py" /path/to/parent`. The audit checks
service status, order, hashes, seeds, telemetry pairing, budgets, masks
and votes. Replaying requires the raw JSON and JSONL captures. The CSVs
here contain derived results.

| Executable | SHA-256 |
| --- | --- |
| `native` | `9d3cc40228f4c6da9b095eee550d12c4adaee64f1fe7069c3f0d4645e18b425e` |
| `smt_exec` | `8cef6fc1ea10d1791bf67e93e07b488c3c645113d5c02b46332cbb44c0b58432` |
