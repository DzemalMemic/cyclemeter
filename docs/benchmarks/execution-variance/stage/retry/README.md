# Recovering interrupted groups on AMD memory

29 December 2026 · Six new sessions on each CPU · 18 seconds per condition

**One retry recovered 124 of the 319 AMD processes that lacked enough
valid groups on the first attempt.** That reduced lost process votes by
38.9% in these captures. It did not make a 0.01% whole-window regression
reliably detectable.

[All intervals and counts](sessions.csv) · [Earlier study](../README.md) · [Reproduction](#reproduce)

A [separate follow-up](../placement/README.md) keeps this retry policy
and tests moving future rounds to a quieter physical core under
sustained contention.

## Where the retry helped

| AMD session | Processes | First valid | Final valid | Retried groups | Groups recovered | Processes recovered |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2048 | 2048 | 2048 | 2 | 2 | 0 |
| 2 | 2154 | 2154 | 2154 | 0 | 0 | 0 |
| 3 | 2023 | 2023 | 2023 | 3 | 3 | 0 |
| 4 | 2094 | 2094 | 2094 | 4 | 4 | 0 |
| 5 | 2094 | 2094 | 2094 | 19 | 12 | 0 |
| 6 | 1904 | 1585 | 1709 | 7869 | 2441 | 124 |
| **All** | **12317** | **11998** | **12122** | **7897** | **2462** | **124** |

The first five sessions had enough valid groups without a retry. In
session 6 the switch ring recorded 160479 switches. Coverage increased
from 83.25% to 89.76% across that session. The 90% rule applies to each
condition separately. Four of nine conditions reached it after retry.
The split A/A control had only 187 valid processes out of 213 (87.8%),
so all split comparisons in that session remained `INCONCLUSIVE`.

![AMD session 6 coverage by condition before and after repeating an interrupted group](coverage.png)

In total the retries added 7897 group executions to 591216 scheduled
groups (1.34%). They consume part of each fixed budget. New AMD coverage
was 98.42%, compared with 97.41% on first attempts within the same
captures. The [previous series](../switches.csv) saw different contention.
Its 11191 valid processes out of 12161 cannot serve as a matched control.

## Detecting a small physical change

Each entry counts detections out of all six sessions. The last column
is the median local contribution among sessions with usable controls
and intervals, expressed as a percentage of the full split A window.
These are physical steps, not simulated cycle shifts.

| Workload | Change | Intact window | Split window, whole | Final steps only | Local contribution |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD memory | Extra step in B | 0/6 | 0/6 | 5/6 | +0.00983% |
| AMD memory | Periodic extra work | 3/6 | 1/6 | 5/6 | +0.01044% |
| AMD memory | Extra step in A | — | 0/6 | 5/6 | −0.00986% |
| Intel branching | Extra step in B | 0/6 | 0/6 | 6/6 | +0.01694% |
| Intel branching | Periodic extra work | 1/6 | 0/6 | 6/6 | +0.00927% |
| Intel branching | Extra step in A | — | 0/6 | 6/6 | −0.01720% |

The intact window detected the larger positive control in all 12 sessions.
All available primary and local A/A intervals contained zero. Intel
retained 29852 of 30841 processes. A single extra step in 10000 changes
the step count by 0.01%. Its cycle cost varies. There is no general
0.01% guarantee for a whole operation. In particular, the five AMD
local detections occurred in sessions that already met coverage before
the retry. The increase from 4/6 in the previous series cannot be
attributed to the retry.

Six incomplete AMD captures failed to obtain a 2 MiB page before
completion, one in session 3 and five in session 6. The wrapper kept
those attempts separately and restarted the affected session. No
completed session was replaced. The last process can finish just beyond
18 seconds. The longest complete condition took 18.199 seconds.

## Controlled interruption check

A separate AMD A/A fixture injected a 100 µs sleep after the measurements
but before closing each of the first two quartet guards in groups 0–4.
This forced five groups below the minimum. Each condition ran for
18 seconds with the same memory workload. The fixture checked both
counter buffers for leaked samples and verified the actual ring masks.

| Interruption pattern | Valid processes | Result |
| --- | ---: | --- |
| First attempt, retry disabled | 0 / 224 | `INCONCLUSIVE` |
| First attempt only, retry enabled | 206 / 206 | A/A interval included zero |
| Both attempts, retry enabled | 0 / 202 | `INCONCLUSIVE` |

The A/A interval in the middle row was −0.02483% to +0.01753%.
This separate test verifies recovery and rejection behavior. It gives
no estimate of how often interruptions occur on a normal host. The
sleep injection is absent from both benchmark executables.

## What counts as recovery?

A group contains four quartets of four windows. The memory benchmark
checks the thread's perf switch ring before and after each quartet.
One interrupted quartet still leaves three, enough for a group to
contribute. Two or more interrupted quartets make that group unusable.

With `--retry-switches`, the memory driver repeats **only** a group
whose first switch mask rejects two or more quartets. It makes one
immediate attempt with the same A/B labels, step counts, periodic
position and control preparation. It clears the whole and suffix
buffers before replacing the group. It never combines samples from
two attempts. Another interruption can invalidate the replacement.
A slow cycle count, cache miss, invalid counter or uncertain result
alone cannot trigger a repeat. The extra work is charged to the same
18-second budget. The Intel branch schedule has no retries.

The audit checks all 48 first-pass masks against the final masks,
the ring total and the number of snapshots. Each memory process must
report 384 snapshots plus eight per repeated group. The 48 initial
mask bytes follow the event frames in the optional native format.
The Python collector stores them in the sixth diagnostic field. Legacy
captures retain their original framing.

Each process still needs 44 valid groups out of 48. Each condition
still needs 24 valid processes and at least 90% coverage. The
[original interval and A/A checks](../README.md#how-to-read-a-session)
apply without changes. Failing a gate leaves the comparison
`INCONCLUSIVE`. A local signal cannot promote the primary verdict.

## Reading the counts

Filter [the table](sessions.csv) to `channel=whole` before summing.
The other channels reuse the same processes.

| Column | Meaning |
| --- | --- |
| `attempts` | Independent processes, including invalid ones |
| `first_valid` | Processes with 44 or more usable groups before counting replacement groups |
| `retried_groups` | Groups disqualified by two or more switch bits on the first attempt |
| `recovered_groups` | Replacement groups passing all validity checks |
| `recovered_processes` | Processes crossing the 44-group minimum because of the replacement groups |
| `pairs` | Final valid processes, equal to `first_valid + recovered_processes` |
| `ring_switches` | Total switches for the processes, including both attempts |

Removing every replacement gives the exact first-attempt eligibility
of the processes in this capture. It cannot tell us how many new
processes would have fit without retries, or how later scheduling,
cache state or predictor history would have differed.

## Reproduce

Use the build, pinning, shell wrapper and checksums from the
[original study](../README.md#reproduce) in fresh directories.
Use this checkout for both hosts. In the capture subshell replace
the driver invocation with the corresponding line below.

```bash
# Ryzen 5 3600XT
CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/stage_study.py" \
  memory 2 8 --retry-switches >series.log 2>&1

# Core i7-7500U
CYCLEMETER_COUNTER_ACCESS=user_space python3 -u "$driver/stage_study.py" \
  branch 3 1 >series.log 2>&1
```

After copying both host directories under one parent, replay the
original JSON and JSONL records with assertions enabled.

```bash
python3 "$driver/stage_audit.py" /path/to/parent sessions.csv --retry-switches
```

Regenerate the coverage figure from the saved CSV with
`MPLBACKEND=Agg python3 plot.py` in this directory.

For the [previous captures](../sessions.csv), omit the flag for both
capture and replay. The raw logs are stored separately from the derived
CSV. Both hosts used the same Release executable for this comparison.

| Executable | SHA-256 |
| --- | --- |
| `native` | `8c79eec089d464f5af328774a6ec490c04a9b35ca35b14cae7593655c707870b` |
| `smt_exec` | `8cef6fc1ea10d1791bf67e93e07b488c3c645113d5c02b46332cbb44c0b58432` |
