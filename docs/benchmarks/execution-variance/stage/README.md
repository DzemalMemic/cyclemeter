# Measuring a small change at the end of a loop

29 December 2026 · Six sessions per machine · 18 seconds per condition

**Cyclemeter detected a small physical change in the part of the loop
where it occurred. The intact window could not reliably resolve it.**
The test ran real branches and dependent reads. It did not scale recorded
cycle counts or subtract the effect of branch or cache misses.

[Session intervals](sessions.csv) · [Switch diagnostics](switches.csv) · [Reproduction](#reproduce)

![Corrected intervals for the split window and its final steps in every session](intervals.png)

A [follow-up with one retry](retry/README.md) recovered 124 AMD
processes that would have failed the group minimum. The results below
are the original series without retries.

## What the counters showed

Counts below include all six sessions per workload. The local percentages
are medians of available session estimates relative to the full A window
in the split arm. The three detection columns answer different questions.

| Workload | Physical change | Intact window | Split window, whole | Final steps only | Local contribution |
| --- | --- | ---: | ---: | ---: | ---: |
| Intel branching | Extra step in B | 0/6 | 0/6 | 6/6 | +0.01707% |
| Intel branching | Periodic extra work | 0/6 | 0/6 | 6/6 | +0.00926% |
| Intel branching | Extra step in A | — | 0/6 | 6/6 | −0.01732% |
| AMD memory | Extra step in B | 0/6 | 0/6 | 4/6 | +0.00979% |
| AMD memory | Periodic extra work | 0/6 | 1/6 | 4/6 | +0.01047% |
| AMD memory | Extra step in A | — | 0/6 | 4/6 | −0.00995% |

The closest tests to +0.01% were Intel's periodic change and AMD's
steady change. The local intervals included +0.01% in all six Intel
periodic sessions and all four eligible AMD steady sessions. An
interval that includes +0.01% and excludes zero supports a positive
effect compatible with that size. It does not establish an exact cost.

**Check the whole window even when the final steps look unchanged.**
The large positive control changed predictability earlier in the loop
or evicted cache lines before the run. The intact measurement caught
it in 6/6 Intel and 4/6 AMD sessions with median changes of +4.94% and
+6.08%. The local measurement alone missed it in every AMD session.
On Intel a change earlier in the loop also moved the final steps, so
a local signal does not prove that the changed code resides there.

### Cost and coverage

Splitting the loop increased the median paired A/A cost by **0.882%**
on Intel and **0.195%** on AMD, including any change in execution
behavior. Those increases exceed the target change. This experiment
does not enable the probe in ordinary Cyclemeter measurements.

| Workload | Accepted processes | Whole A/A width | Local A/A width | Extra instructions per split window |
| --- | ---: | ---: | ---: | ---: |
| Intel branching | 29865 / 30856 | 0.03045 pp | 0.00243 pp | 494 |
| AMD memory | 11191 / 12161 | 0.03299 pp | 0.00086 pp | 491 |

Widths are median interval widths in percentage points for the split
arm. The local interval describes less code. All available A/A intervals
for the primary and local channels included zero. Instruction and cycle
costs compare paired session medians for A in the two A/A arms.

AMD sessions 2 and 3 lost 455 of 1980 and 508 of 1979 processes.
Every condition in both sessions fell below 90% coverage and remained
`INCONCLUSIVE`, including the positive control. Switch masks alone
explain all 963 losses. The ring recorded 188677 and 217023 switches
respectively, compared with 2492 to 4341 in each other AMD session.
These data identify the rejection mechanism, not the competing task.
Six incomplete AMD attempts due to page allocation were archived
separately before collecting six complete sessions. They did not
replace any completed result.

## What changed in the benchmark

The Intel Core i7-7500U runs a sequence of conditional branches. The
Ryzen 5 3600XT follows a shuffled chain through a verified 2 MiB
huge page. Each process captures 48 groups of 16 windows. Both arms
use the existing crossover order. The original arm measures whole
windows. The new arm also measures the final part of each window.

In the new arm, the first 9936 steps run before the nested measurement.
The loop resumes at the next flag with the current accumulator, or at
the next node with the current cursor. No step runs twice. The outer
measurement includes both inner counter reads and the cost of splitting
the loop. Inner cycles are raw to avoid censoring short samples. The
ordinary outer measurement still subtracts the calibrated counter cost.

| Physical condition | A steps | B steps | What it checks |
| --- | ---: | ---: | --- |
| A/A | 10000 | 10000 | Bias with identical work |
| Extra | 10000 | 10001 | One extra branch or dependent read in B |
| Reverse, split arm only | 10001 | 10000 | A change with the opposite sign |
| Periodic | 10000 | 10008 in groups 0, 8, 16, 24, 32 and 40, otherwise 10000 | Intermittent extra work |
| Positive | 10000 | 10000 | Less predictable flags in B for the first 512 steps, or 64 cache lines flushed before B |

Each of six sessions shuffles the nine active combinations and assigns
**18 seconds to each combination**. Each round shares seeds within a
case. Complete the last started process and count its full time. A
separate 11000-step pilot checks for a large response before collection.
There is a 20-second pause between sessions. The tests use ordinary CPU
pinning with the SMT sibling online and the host frequency policy unchanged.

## How to read a session

- **Whole** uses the existing cycle estimate over the entire window.
  Check the unsplit arm first. Splitting a loop can change its execution.
- **Suffix** measures the difference in the local cost as a percentage
  of the typical full A window. Within each process, pool eligible
  suffix counts by group index modulo eight. At each offset subtract
  the median A count from the median B count. Average the eight
  differences equally, divide by the median eligible full A count and
  multiply by 100. No offset is chosen from the observed results.
- **Total** compares all eligible cycles on the two sides. **Slow** compares
  the sum in the slowest eighth on each side. These channels retain
  information about sporadic costs that a median can miss.

The inner and outer measurements share one validity mask. A switch
rejects the entire guarded span. A group requires at least three
complete quartets, and a process needs at least 44 of 48 groups. Each
accepted process contributes one vote per channel. The capture needs
at least 24 valid processes and at least 90% of attempts must be valid.

The audit computes two-sided sign intervals for the median with the
existing 95% family confidence level and Bonferroni factor 504.
This calculation assumes independent process votes. A/A must include
zero for both the channel and its whole-window control. A slowdown
requires a strictly positive lower bound. Reverse requires a strictly
negative upper bound. An absent interval or a failed gate leaves the
comparison `INCONCLUSIVE`. The audit keeps B minus A signs even for
reverse, where the capture summary alone negates the vote for scoring.

A steady extra step equals 0.01% more **work by step count**. The same
is true on average for the periodic schedule before rejections. The
cost in cycles depends on predictor history, cache state and loop exit
behavior. A suffix change cannot establish an end-to-end regression.
A change outside the measured suffix can be invisible locally, and
an isolated outlier may be invisible even within one offset. The
analysis never subtracts the cost of misses from the measured cycles.

## Why a shared loop matters

In the first diagnostic build GCC generated specialized copies of
the prefix loops. In the first Intel A/A session the median A count
fell from 4879 to 4029 branch misses when the window was split. AMD
retired 50222 instructions without the split and 40836 with it. The
measurement changed the generated workload. That build was excluded
from the final comparison. AMD also lost its required page during the
fourth diagnostic session.

The revised driver shares one loop body between the intact run,
prefix and suffix. It requests `noclone` where supported and keeps
the two routines aligned and out of line. The measured binary had
one entry for each range function. A separate functional check compared
40 final accumulator or cursor values across the two workloads, both
labels, both preparation settings and five lengths. They all matched.
That check used ordinary pages and did not measure timing.

## Reproduce

Build the library and `native` from this checkout using the
[Linux commands](../phase/README.md#reproduction). Build the launcher
from [the placement study](../placement/README.md#reproduction).
Inspect the symbols for additional specialized copies before running.
Use the same binaries on each Linux x86-64 host with per-thread RDPMC
and switch events available.

```bash
nm -C native | grep -E 'WorkloadState::(branch_range|memory_range)'
repo=$PWD
driver=$repo/benchmarks/execution-variance
export PYTHONPATH="$repo/tools:$driver:$repo/benchmarks/quicksort"
# Choose one line per host. CPU 0 must belong to a different physical core.
# HOST=amd WORK=memory CPU=2 SIBLING=8
# HOST=intel WORK=branch CPU=3 SIBLING=1
(
  set -eu
  mkdir "$HOST"
  cp native smt_exec "$HOST/"
  cd "$HOST"
  trap 'echo $? >series.status' EXIT
  CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/stage_study.py" \
    "$WORK" "$CPU" "$SIBLING" >series.log 2>&1
  sha256sum session-*.json session-*.jsonl >results.sha256
)
```

The supervised run also checks page availability on AMD. Retries of a
failed allocation before capture are charged inside a timed attempt.
If the page still cannot be obtained, the wrapper sets the incomplete
session aside and starts that entire session again after a page check.
A failed allocation never substitutes a small-page measurement.

Keep the `amd` and `intel` folders under a common parent. With NumPy
and the same Python path, run the audit with assertions enabled.
It checks the hashes, completion, order, budgets, switch masks and
hardware records, recalculates the primary votes and writes the table.

```bash
python3 "$driver/stage_audit.py" /path/to/parent sessions.csv
```

The session table repeats condition metadata for each channel. Use
only `channel=whole` when summing process counts. In the switch table,
`by_switch` counts processes with more than four groups each losing
at least two quartets to the switch mask. The `switches` column sums
ring totals over all attempts in each completed session.

To regenerate the figure from the published table with Matplotlib, run
`MPLBACKEND=Agg python3 plot.py` in this directory.

The session table contains derived measurements. Replaying the audit
requires the original JSON and JSONL captures, stored separately.

| Executable | SHA-256 |
| --- | --- |
| `native` | `f6e5f60bff0835aff2c83c0e0813800e130c7fe3cb39bfa271df0a3dc8e45df3` |
| `smt_exec` | `8cef6fc1ea10d1791bf67e93e07b488c3c645113d5c02b46332cbb44c0b58432` |
