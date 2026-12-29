# Physical SMT sibling isolation and frequency limits

29 December 2026 · Six paired sessions per series · 18 seconds per condition

**AMD memory resolved both simulated ±0.01% shifts in 4/6 sessions**
with the sibling offline, CPU 2 boost disabled and limits of 3800 MHz.
The matching pinned reference resolved both in 0/6. Intel branching
resolved both in 0/6 under either policy. No combined policy worked
reliably across all six sessions. Keep the coverage gate and the
`INCONCLUSIVE` result.

[Settings and clock readings](settings.csv) · [Physical results](physical.csv) · [Interval decisions](intervals.csv) · [Verification](#verification)

![A/A acceptance, frequency readings and thresholds by session](physical.png)

The chart uses A/A data. Row labels identify the requested offline
frequency in MHz. Empty threshold positions indicate missing evidence.
A lower threshold means a smaller simulated shift can clear zero.

## AMD memory

**2800 MHz request.** Both policy limits read back correctly. The six
offline block medians were 4292, 4292, 2795, 4292, 2795 and 2795 MHz.
The readings show why the configured limits are insufficient evidence
of a frequency lock. Neither policy met the 90% A/A coverage requirement
in any session. All comparisons stayed `INCONCLUSIVE`.

**3800 MHz request with local boost disabled.** The offline block medians
were 3793, 3793, 3394, 3414, 3793 and 3793 MHz. Across the four conditions
1238 of 5087 endpoint readings were more than 1% from the request.
The two lowest medians coincided with successful detection. These
measurements cannot attribute the improvement to clock stability alone.

The first two offline sessions accepted 171/209 and 175/209 A/A attempts.
They remain `INCONCLUSIVE`. In sessions 3–6, both policies passed A/A
and the offline interval was narrower in every pair. The median paired
reduction was **54.6%**. In these four pairs the median window cycle cost
also fell by 1.53%, so the intervention changed the execution environment
by more than the target. The pinned controls had different coverage in
the two series. Compare each intervention with its own reference.

The physical periodic control was detected in 4/6 offline sessions
versus 2/6 pinned. One additional step per B window stayed
`INCONCLUSIVE` in all six on both policies. The two controls add the
same amount of scheduled work. Neither prescribes an exact cycle change.

## Intel branching

The combined policy reduced raw cycle scatter in every session. Across
the six A/A sessions, the median relative MAD between process medians
fell from 0.1650% to 0.0445%. Within a process it fell from 0.8414%
to 0.5774%. These descriptive figures use accepted processes from all
six sessions, including those with insufficient coverage for a decision.
Variation in branch misses did not fall consistently. The median session
standard deviation of mean B minus A misses per window moved from
3.326 to 3.331.

The cost was fewer usable observations. Ring counts per A/A attempt
rose from 0.90 to 2.84. The switch masks alone explain all 329 rejected
A/A attempts with the sibling offline. Only session 3 cleared the coverage
gate, with 360/396 votes. The other five stay `INCONCLUSIVE`. The paired
primary interval narrowed from 0.03982 to 0.03233 percentage points in
that one session. It would take more than 0.01922% to resolve both signs
of a uniform change there.

The physical positive control passed in 6/6 pinned sessions. With the
sibling offline, **every positive control missed the coverage gate**,
including session 3 with 355/400 votes. Reporting zero detections here
means insufficient evidence. It says nothing about the absence of a
slowdown.

The kernel reported both limits at 2700 MHz for every offline block.
Across all four conditions, the median of 9515 endpoint readings was
2700.0 MHz. Of these, 686 (7.2%) were more than 1% away from the request.
The median pinned reading was 3500.0 MHz. The target was enforced at the
policy interface. The endpoint distribution does not establish an
invariant hardware clock.

## Detection at 18 seconds

Each row covers six sessions. **Centered** counts usable A/A intervals
containing zero. **Width** is their median width in percentage points.
**Worst** is the largest two-direction threshold among those sessions.
A missing interval has no threshold. For endpoints L and H in percent,
the shift must exceed `max(−100L/(100+L), 100H/(100+H))` to resolve both
directions. The calculation uses unrounded endpoints.

**+** and **−** count uniform replay detections at ±0.01%. **Both**
requires both hits in one session. **Extra**, **Periodic** and **Positive**
count physical detections. A zero in a detection column means all six comparisons
in that row stayed `INCONCLUSIVE` for that test.

| Series | Policy | Centered | Width | Worst | + | − | Both | Extra | Periodic | Positive |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel 2700 | pinned | 6/6 | 0.04214 | 0.03008% | 1 | 0 | 0 | 2 | 0 | 6 |
| Intel 2700 | offline_fixed | 1/6 | 0.03233 | 0.01922% | 0 | 0 | 0 | 0 | 0 | 0 |
| AMD 2800 | pinned | 0/6 | — | — | 0 | 0 | 0 | 0 | 0 | 0 |
| AMD 2800 | offline_fixed | 0/6 | — | — | 0 | 0 | 0 | 0 | 0 | 0 |
| AMD 3800 | pinned | 5/6 | 0.02034 | 0.01424% | 1 | 1 | 0 | 0 | 2 | 5 |
| AMD 3800 | offline_fixed | 4/6 | 0.00951 | 0.00598% | 4 | 4 | 4 | 0 | 4 | 4 |

## Occupancy, frequency and cycle cost

These are A/A results. **Accepted** is the sum of valid processes over
all attempts. **Lost** counts processes excluded by switch masks alone.
**Ring** is the mean number of recorded switches per attempt. **Sibling**
and **CPU 0** show median session occupancy. **MHz** and **Spread** are
medians of session clock summaries. **Cycles** is the median of session
medians of per-process window medians. **MAD** measures variation across
process medians, normalized by the session median. Only sessions meeting
the process coverage rules contribute to Cycles and MAD.

| Series | Policy | Accepted | Lost | Ring | Sibling | CPU 0 | MHz | Spread | Cycles | MAD |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel 2700 | pinned | 2836/2942 | 106 | 0.90 | 4.16% | 3.64% | 3500 | 0.007% | 131704 | 0.165% |
| Intel 2700 | offline_fixed | 2042/2371 | 329 | 2.84 | offline | 8.13% | 2700 | 0.006% | 131191 | 0.044% |
| AMD 2800 | pinned | 1077/1368 | 291 | 81.52 | 6.54% | 8.51% | 4292 | 1.619% | — | — |
| AMD 2800 | offline_fixed | 829/1149 | 320 | 99.87 | offline | 8.33% | 3544 | 1.748% | — | — |
| AMD 3800 | pinned | 1357/1415 | 58 | 7.78 | 5.20% | 6.45% | 4292 | 1.444% | 365375 | 0.348% |
| AMD 3800 | offline_fixed | 1205/1277 | 72 | 9.89 | offline | 6.57% | 3793 | 1.158% | 359678 | 0.222% |

## Scope

This study compares two policies on the same pinned workload. It tests
whether taking the SMT sibling offline **and** limiting frequency improves
cycle sensitivity at a fixed time budget. It cannot separate the effects
of these two interventions. The [earlier placement study](../README.md)
kept both threads online and used a private scheduling cookie.

## Study design

| Host | Workload | Measured CPU | SMT sibling | Requested minimum and maximum |
| --- | --- | ---: | ---: | ---: |
| AMD Ryzen 5 3600XT | 2 MiB pointer chase | 2 | 8 | 2800 MHz, then 3800 MHz in a separate series |
| Intel Core i7-7500U | Branching | 3 | 1 | 2700 MHz |

The 3800 MHz series also disabled boost through CPU 2's local policy
after confirming that its affected CPU set contained only CPU 2. The
supervisor checked the global boost setting remained enabled. The
[Linux policy interface](https://github.com/torvalds/linux/blob/v6.14/drivers/cpufreq/cpufreq.c#L575-L607)
passes this request to the [ACPI driver](https://github.com/torvalds/linux/blob/v6.14/drivers/cpufreq/acpi-cpufreq.c#L131-L137).

Each session compares the original online policy (`pinned`) with an
offline sibling and equal minimum and maximum CPU frequency limits
(`offline_fixed`). Odd sessions start with the reference. Even sessions
reverse the order. The same native executable, workload, inputs, crossover
schedule and counters apply to both policies. Four interleaved conditions
each receive **18 seconds per policy per session**, including startup,
warm-up, switch checks and collection. The last attempt may finish just
over budget.

The [control definitions](../../phase/README.md#what-the-controls-measure)
distinguish uniform ±0.01% cycle replays from the physical extra step,
periodic work and larger positive control. The
[acceptance criteria](../README.md#reading-the-data) apply separately
to all six sessions. A missing interval stays blank and unresolved changes
remain `INCONCLUSIVE`. Sessions are never pooled.

## Verification

Three series completed, each with six paired sessions. The 36 blocks
contained 144 timed conditions and 42036 process attempts. Each condition
consumed 18.000–18.094 seconds. We verified 108 raw files, matched the
executable hashes and replayed the masks and votes. The first AMD job
timed out waiting for memory before it changed a CPU setting or recorded
a block. Its retry completed, and the follow-up started after the retry
verified restoration. No completed condition was replaced.

After every block the supervisor verified the saved state. After the stop
hooks we independently read both CPUs on each host. Intel CPUs 3 and 1
were online with 400–3500 MHz limits, `powersave` and
`balance_performance`. AMD CPUs 2 and 8 were online with 2200–3800 MHz
limits and `schedutil`. The two AMD local boost settings and the global
boost setting were enabled. The [settings table](settings.csv) contains
each block's requested limits and frequency statistics across all four
conditions. Empty boost fields indicate that the block did not record
those settings.


The supervisor checks topology and independent frequency policies before
saving the initial online state, governor, driver, limits and energy
preference where available. It reads back the requested settings before
and after every completed block. Only the sibling of the measured CPU
is taken offline. Frequency limits apply to the measured CPU. Neither
global SMT mode nor global boost settings are changed.

The benchmark runs as the ordinary study user. For each offline attempt,
CPU occupancy covers the measured CPU and CPU 0. Linux omits the offline
sibling from `/proc/stat`, so its occupancy is blank. The reported clock
is sampled after each benchmark process exits. Equal policy limits and
endpoint readings alone cannot prove a constant clock during every window.

On AMD the supervisor waits for a verified 2 MiB page before changing CPU
settings. The workload checks its own allocation. Only a failed page check
permits restarting an incomplete block. A completed `INCONCLUSIVE` block
is never retried. A cleanup step restores and checks the saved CPU state
after each block. A separate systemd stop hook repeats the check after
exit or interruption. Verify the live state against the original snapshot
before accepting a run.

## Replay

Use the [placement build and Python path](../README.md#reproduction).
In each host capture, keep the 12 completed blocks in
`<policy>/<workload>/` with the session JSON, raw JSONL and telemetry JSONL
for sessions 1–6. Keep the host manifest, ordered completion log and exit
status. Validate policy and restoration evidence separately. With NumPy
installed and assertions enabled, run the audit on the parent directory.

```bash
python3 "$driver/placement_audit.py" --physical /path/to/parent
```

Run once for each AMD series alongside the same Intel capture. Combine
the outputs with the `series` column and include Intel only once. The
tables use `intel-2700`, `amd-2800` and `amd-3800`. Each reference row
belongs to its own series. The derived CSVs cannot replace the raw files.

The audit verifies all 36 files per host, order, observation identity,
time budgets and native votes before generating `physical.csv` and
`intervals.csv`. Its default mode still checks the original six policies.
