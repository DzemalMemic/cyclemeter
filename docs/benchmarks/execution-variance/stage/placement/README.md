# Keeping A/B rounds together under sustained CPU contention

29 December 2026 · Six sessions per host · 18 seconds per condition

[Session intervals](sessions.csv) · [Controlled load](pressure.csv) · [Fixed CPU with retries](../retry/README.md) · [Reproduction](#reproduce)

**A spare core recovered usable measurements when another process
repeatedly displaced the benchmark.** All three comparisons with a
measurable baseline had wider median A/A intervals after moving.
Fixed placement remains the default.

The [direct contention follow-up](direct/README.md) compares this
rule with selecting a CPU before the first sample and staying on the
original CPU when only its sibling is busy. It also measures the
destination CPU from the start as a separate control.

## Sustained load on the same physical core

We ran six extra A/A sessions per host. Each compared the two policies
while a competing process requested 1.4 ms of CPU work every 4 ms.
The competitor stayed on the original logical CPU or its SMT sibling.
Each condition had an 18-second budget. Counts below are valid process
votes divided by all attempts, summed across sessions. Widths are
medians of six corrected A/A intervals in percentage points.

| Host and competitor | Fixed CPU | Spare enabled | Fixed width | Adaptive width |
| --- | ---: | ---: | ---: | ---: |
| AMD, same logical CPU | 998 / 998 | 1389 / 1389 | 0.02230 | 0.02671 |
| AMD, SMT sibling | 1429 / 1429 | 1412 / 1412 | 0.01654 | 0.02173 |
| Intel, same logical CPU | 0 / 2453 | 3159 / 3373 | unavailable | 0.03356 |
| Intel, SMT sibling | 3187 / 3224 | 3316 / 3412 | 0.02864 | 0.03137 |

On the same logical CPU, adaptive placement produced more usable votes
in every session on both hosts. AMD collected **39.2% more**. Intel
went from six `INCONCLUSIVE` controls to six intervals containing
zero. Intel coverage reached 93.66% overall and at least 92.85% in
each adaptive condition. Ring switches fell from 24958 to 4355 on
AMD and from 21142 to 3883 on Intel.

On the SMT sibling, AMD collected 1.2% fewer valid votes and Intel
collected 4.0% more. Neither CPU had narrower median intervals.
The benchmark moved once in every adaptive condition, after the
first 18 launches. Those launches still count. A switch can mix
different core speeds and cache states in one session. These data
do not isolate the cause of the wider intervals. Prefer fixed placement
on a quiet core when resolving a small difference matters most.

All 42 available control intervals contained zero. The other six
conditions failed coverage and have no interval. No CPU quota
throttling occurred in these six-session comparisons. These A/A
results describe sample availability and noise under controlled
competition. They cannot establish A/B sensitivity under load.

## Six sessions under normal load

The controller stayed on the original CPU for all 1437 AMD and 3461
Intel rounds. Neither host met the sustained pressure rule. These runs
test detection with the controller enabled. The separate controlled
comparison above tests what happens when the controller actually moves.

| Workload | Valid processes | Ring switches | Intact A/A median interval width |
| --- | ---: | ---: | ---: |
| AMD memory | 12809 / 12809 (100%) | 16541 | 0.02190 pp |
| Intel branching | 29864 / 30840 (96.84%) | 21630 | 0.02949 pp |

All 84 A/A intervals included zero, including the total and slow-window
diagnostics. All 108 conditions reached 18 seconds. The longest took
18.0783 seconds. AMD retried 27 interrupted groups, all successfully.
No process depended on a replacement to cross the validity threshold.
Ten short allocation retries on AMD counted toward their conditions.
No completed or partial session was replaced.

### Detection of physical changes

Each count includes all six sessions. The final column gives the median
local contribution as a percentage of the full split A window.

| Workload | Change | Intact loop | Split loop, whole | Final steps | Local contribution |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD memory | One extra step in B | 0/6 | 0/6 | 6/6 | +0.00968% |
| AMD memory | Periodic extra work | 5/6 | 3/6 | 6/6 | +0.01036% |
| AMD memory | One extra step in A | — | 0/6 | 6/6 | −0.00972% |
| Intel branching | One extra step in B | 0/6 | 0/6 | 6/6 | +0.01686% |
| Intel branching | Periodic extra work | 0/6 | 0/6 | 6/6 | +0.00942% |
| Intel branching | One extra step in A | — | 0/6 | 6/6 | −0.01702% |

**Reliable detection of a 0.01% change in whole-loop cycles remains
unproven.** For one extra step in B, every intact interval included
both zero and +0.01%. The median interval width was 0.02010 percentage
points on AMD and 0.03070 on Intel. For the periodic change, the intact
AMD interval crossed zero in session 5. Every Intel session remained
`INCONCLUSIVE`. The local periodic interval contained +0.01% in all
six Intel sessions and two AMD sessions.

The intact loop caught the larger positive control in 6/6 sessions per
host. The local probe missed that control in every AMD session, where
the intervention affected earlier work. Keep the intact measurement
as the primary check.

The preceding fixed-CPU series detected periodic work in 3/6 AMD and
1/6 Intel intact sessions. Background load differed between runs. Since
no core changed here, attributing those differences to placement would
be misleading.

## How the controller chooses a core

The optional `--spare CPU SIBLING` argument adds a physical core to the
Linux study. Supply it once for each spare. The initial affinity mask
must allow both threads of every pair. The driver checks the Linux
sibling masks, rejects overlaps and requires one CPU package. Supply
comparable cores. On a hybrid CPU, matching package IDs alone cannot
guarantee matching core types.

1. Start each session on the requested CPU. Run one process per active
   condition in randomized order. Each process measures both A and B.
2. Before the next round, read per-CPU ticks from `/proc/stat`. Subtract
   the controller's CPU time and that of its completed children from
   the active logical CPU, converting seconds to ticks with `SC_CLK_TCK`.
   Sum the two busy fractions after clamping each to [0, 1]. A score
   of 0.5 represents half of one logical CPU's time across the pair.
3. Require a score of at least 0.20 and a gap of at least 0.15 to the
   quietest pair in **two successive observations**. Move to the
   quietest pair at the second observation. Configured order breaks ties.
   A move, a quiet round or an unusable tick delta resets the streak.
4. Pin the controller before launching the next round. All children
   inherit that CPU. Split selection time equally among the conditions
   still active in this round. Stop launching each at 18 seconds, allowing
   its final process to finish.

No decision uses an A/B label, a measured cycle count or a verdict.
The completed processes stay in the capture even when a move follows. The driver leaves other processes, CPU frequencies and
SMT settings alone. Omit all spares to retain fixed placement.

Ticks are coarse and include interrupts. A short round may see no tick
on one CPU. That observation cannot trigger a move. Affinity does not
reserve a core, and load can change immediately after a check. Moving
between rounds can change cache state or clock speed. Use fixed placement
to characterize one particular core or when contention itself is part
of the workload.

## What counts as detection

The [physical changes and estimators](../README.md) and the
[AMD group retry](../retry/README.md) are unchanged. A process needs
at least 44 of 48 usable groups. A condition needs at least 24 valid
processes and 90% coverage. A/A must contain zero and the corrected
A/B interval must exclude zero in the expected direction. A failed
whole-window A/A control also blocks local detection. Each session
contributes at most one detection per condition and channel. Missing
coverage and ambiguous comparisons stay `INCONCLUSIVE`.

An extra step per 10000 changes the **step count** by 0.01%. Periodic
work adds eight steps every eighth group. Reversing the steady change
puts the extra step in A. The local estimate measures the final steps
relative to the full split baseline. It cannot turn an inconclusive
whole-window result into a detection. The table also retains total
and slow-window diagnostics so that occasional costs remain visible.

## Reproduce

Use the [stage study build and shell wrapper](../README.md#reproduce)
and the [same executables as the retry study](../retry/README.md#reproduce).
Keep CPU 0 on a different core from the initial pair. Allow all requested
CPUs in the parent process. Choose the matching invocation and include
the placement log in the checksum list.

```bash
# AMD Ryzen 5 3600XT
CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/stage_study.py" \
  memory 2 8 --retry-switches --spare 3 9 --spare 4 10 --spare 5 11 \
  --spare 1 7 --spare 0 6 >series.log 2>&1

# Intel Core i7-7500U
CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/stage_study.py" \
  branch 3 1 --spare 2 0 >series.log 2>&1

# Run in each host directory after the capture
sha256sum session-*.json session-*.jsonl placement-*.json >results.sha256

# After collecting the two directories under one parent
python3 "$driver/stage_audit.py" /path/to/parent sessions.csv --retry-switches --placement
```

Each `placement-N.json` stores the ordered CPU pairs and one entry per
round. An entry contains the selected pair index and the preceding
load vector, or null on initialization or an unusable sample. The audit
checks file hashes, round counts and decisions against the recorded
loads. It cannot independently reconstruct the kernel's scheduling
history. Raw captures are stored separately from the derived CSV.

For process counts, sum only `channel=whole`. For `rounds`,
`core_moves` and `spare_rounds`, take one row per session. These
are session totals repeated across conditions and channels.

### Controlled A/A comparison

In a fresh directory on each host, put the same binaries on the same
file system and use the corresponding pair list. Set `driver` and
`PYTHONPATH` as in the stage study. Run these commands in Bash.

```bash
set -eu
export CYCLEMETER_COUNTER_ACCESS=user_space
# Choose one host
args=(--work memory --pair 2 8 --pair 3 9 --pair 4 10 --pair 5 11 --pair 1 7 --pair 0 6)
# args=(--work branch --pair 3 1 --pair 2 0)

for n in 1 2 3 4 5 6
do
  if (( n > 1 )); then sleep 20; fi
  python3 -u "$driver/pressure_study.py" "${args[@]}" --session "$n" --busy-us 1400
  mv pressure.jsonl "pressure-$n.jsonl"
done
sha256sum pressure-*.jsonl >results.sha256

# After verifying and collecting both directories
python3 "$driver/pressure_audit.py" pressure.csv intel/pressure-*.jsonl amd/pressure-*.jsonl
```

The helper requests 1.4 ms of work every 4 ms on the original CPU, then
on its sibling. Actual utilization depends on scheduling. One worker
runs throughout each pair of 18-second conditions. Odd sessions start
with fixed placement on the same CPU and adaptive placement on the
sibling. Even sessions reverse both orders. Each condition starts
on the primary CPU. The seed sequence changes by session and has the
same prefix for both policies. Adaptive placement checks load every
nine intact A/A launches.

The parent closes the worker's input on exit. The worker stops on
EOF or after 90 seconds. The controller waits for the worker before
starting another one. Each capture includes attempts, raw counters,
switch diagnostics, placement history and A/A summaries. The audit
replays each file and checks the condition order, budgets, placement
choices, switches, process votes and summary. The `rounds` column
in this table counts selector calls. It is zero for fixed placement.

### Higher-load pilot

The [single-session pilot](pilot.csv) used `--session 1 --busy-us 2000`.
With a competitor on the same logical CPU, valid processes went from
141 to 224 on AMD and from 0 to 526 on Intel. With a sibling competitor
they went from 236 to 231 on AMD and 519 to 561 on Intel. All three
comparable A/A intervals widened. The service recorded 79 CPU quota
throttles on AMD (52143 µs) and three on Intel (766 µs). The main
controlled comparison uses a lighter workload and alternates order.
The pilot is excluded from all six-session counts.
