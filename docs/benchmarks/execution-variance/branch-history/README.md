# Does a fixed branch history improve cycle measurements?

28 December 2026 · Six sessions on each host · 18 seconds per condition

**Keep plain crossover as the control.** On Intel the prepared version
narrowed the median primary A/A interval by 11.2%, from 0.04275 to
0.03796 percentage points. Only three of the six individual intervals
narrowed. Neither arm detected both directions of a uniform 0.01% cycle
change in any session. Even the narrower median interval spans nearly
twice the distance between −0.01% and +0.01%.

[Physical measurements](physical.csv) · [Intervals and decisions](intervals.csv) · [Reproduction](#reproduction)

One result looks promising in isolation. The check for the affected
groups detected periodic extra work in 6/6 prepared Intel sessions,
up from 0/6 with plain crossover. The observed cost of that work also
changed. **The preparation is experimental and stays off by default.**
It changes neither the library nor the CLI verdict.

## Detection at 18 seconds

Width is the median A/A interval width in percentage points. Worst is
the largest shift threshold among the centered sessions. Missing A/A
controls count against detection and have no threshold. The **Extra**
column tests one additional step in every B window. **Positive** tests
a large increase at a fixed step count.

| Host and arm | Estimate | Centered | Width | Worst | +0.01% | −0.01% | Both | Extra | Positive |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel plain | Primary | 6/6 | 0.04275 | 0.03023% | 0/6 | 0/6 | 0/6 | 1/6 | 6/6 |
| Intel plain | Calibrated | 6/6 | 0.03092 | 0.02177% | 0/6 | 3/6 | 0/6 | 2/6 | 6/6 |
| Intel plain | Lags | 6/6 | 0.02831 | 0.02038% | 1/6 | 3/6 | 0/6 | 4/6 | 6/6 |
| Intel prepared | Primary | 6/6 | 0.03796 | 0.02740% | 0/6 | 1/6 | 0/6 | 0/6 | 6/6 |
| Intel prepared | Calibrated | 6/6 | 0.03060 | 0.02365% | 0/6 | 1/6 | 0/6 | 2/6 | 6/6 |
| Intel prepared | Lags | 6/6 | 0.02818 | 0.02405% | 1/6 | 2/6 | 0/6 | 2/6 | 6/6 |
| AMD plain | Primary | 3/6 | 0.05407 | 0.03711% | 0/6 | 0/6 | 0/6 | 0/6 | 3/6 |
| AMD plain | Calibrated | 3/6 | 0.04171 | 0.03354% | 1/6 | 0/6 | 0/6 | 0/6 | 3/6 |
| AMD plain | Lags | 3/6 | 0.04124 | 0.03303% | 1/6 | 0/6 | 0/6 | 0/6 | 3/6 |
| AMD prepared | Primary | 3/6 | 0.05688 | 0.03353% | 0/6 | 0/6 | 0/6 | 0/6 | 3/6 |
| AMD prepared | Calibrated | 3/6 | 0.04041 | 0.02740% | 0/6 | 0/6 | 0/6 | 0/6 | 3/6 |
| AMD prepared | Lags | 3/6 | 0.04038 | 0.02725% | 0/6 | 0/6 | 0/6 | 0/6 | 3/6 |

For A/A endpoints L and H expressed in percent, the absolute uniform
change must exceed `max(−100L/(100+L), 100H/(100+H))` to clear zero in
both directions. Decisions use the unrounded endpoints.

![Threshold for a two-direction uniform cycle change per session](resolution.png)

## What happened to branch misses?

For each eligible process we average branch misses per valid window
separately for A and B. The SD column measures how much the B minus A
difference varies across processes in one A/A session. Entries are
medians across all six sessions for process counts, miss counts and
cycles, even where coverage was insufficient for a verdict. The
last column correlates lag estimates with miss differences across
processes in sessions with a reported estimate. It uses branch misses
on Intel and cache misses on AMD. The audit never subtracts their cost.

| Host and arm | Eligible processes | Misses A | Misses B | SD of B − A | Cycles/window | Correlation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel plain | 492.5 | 4879.02 | 4879.15 | 3.306 | 131672 | 0.71 |
| Intel prepared | 487 | 4876.57 | 4876.68 | 3.421 | 131611 | 0.72 |
| AMD plain | 201 | 3.16 | 3.16 | 0.048 | 372932 | 0.46 |
| AMD prepared | 199 | 3.15 | 3.15 | 0.052 | 372890 | 0.50 |

## Intermittent regressions

Offset 0 covers groups 0, 8, 16, 24, 32 and 40. Its results describe
those groups only. The slowest eighth is a separate diagnostic.

| Host and arm | Periodic primary | Periodic offset 0 | Burst primary | Burst offset 0 | Tail primary | Tail slow eighth | Tail total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel plain | 0/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 | 0/6 |
| Intel prepared | 0/6 | 6/6 | 0/6 | 6/6 | 0/6 | 0/6 | 0/6 |
| AMD plain | 0/6 | 3/6 | 0/6 | 1/6 | 0/6 | 3/6 | 0/6 |
| AMD prepared | 0/6 | 3/6 | 0/6 | 0/6 | 0/6 | 3/6 | 0/6 |

### Why the periodic check changed

On Intel, the additional eight steps produced 48 extra retired
instructions in the affected windows on both arms. The cycle and
branch-miss differences changed substantially.

| Periodic B minus A in affected groups | Plain | Prepared |
| --- | ---: | ---: |
| Extra instructions | 48 | 48 |
| Extra branch misses per window | 1.34 | 4.24 |
| Extra cycles per window | 59.5 | 100.6 |
| Estimated change at offset 0 | +0.01879% | +0.08922% |
| Width at offset 0 (percentage points) | 0.11243 | 0.10739 |

For cycles and branch misses, take B and A means over valid windows in
groups numbered 0 modulo 8, subtract within each process, then take
the median across processes and the median across sessions.
`cycles_delta_offset_0` and `branch_misses_delta_offset_0` in
[physical.csv](physical.csv) record the session values. The instruction
check subtracts the medians of eligible B and A windows. The percentage
estimate uses the existing offset vote, so it need not equal a ratio
of the raw summaries.

The offset interval narrowed by only 4.5%, while the estimated local
slowdown grew nearly fivefold. None of the other seven offsets triggered
on either arm. This is consistent with preparation affecting the cost
of the extra work. The measurements cannot attribute the entire
difference to mispredictions. The primary result for the whole process
remained `INCONCLUSIVE` in all six periodic sessions on both arms.

### Why this does not establish 0.01% sensitivity

On Intel, 0.01% of a typical 131600-cycle window is about 13 cycles.
The ordinary A/A difference in branch misses across processes became
slightly more variable with preparation. The lag estimate's worst
two-direction threshold rose from 0.02038% to 0.02405%. Its detection of
one physical extra step fell from 4/6 to 2/6. The primary estimate fell
from 1/6 to 0/6. Neither arm detected the simulated delay confined to
the slowest eighth on Intel, even with the dedicated tail check.
A missed slowdown remains `INCONCLUSIVE`.

## Capture integrity and rejected samples

Both hosts ran the same x86-64 executable (SHA-256
`9d3cc40228f4c6da9b095eee550d12c4adaee64f1fe7069c3f0d4645e18b425e`).
The first Intel launch failed the 10% preflight with one usable plain
process out of six, before any timed condition. The same package passed
on restart. No completed session was replaced. AMD charged four page
allocation retries to the timed runs. Neither service reported cgroup
CPU throttling.

The audit verified all 24 capture files and reconstructed 32230 eligible
processes out of 34837 attempts across 96 physical conditions. Elapsed
times ranged from 18.0004 to 18.0893 seconds including the last process.
The largest absolute difference between native and replayed process
estimates was below 0.000000000001 percentage points.

Across the AMD A/A runs, the switch guard rejected 195548 of 2035200
windows. Its rejection masks alone account for all 445 ineligible
processes out of 2650. In session 3 both arms retained only 93 of 207
processes. Sessions 2, 3 and 4 failed the 90% gate for every physical
condition on both arms. All three remain in the denominator as
`INCONCLUSIVE`. Intel lost 50352 of 4661760 A/A windows to the same
guard, accounting for 186 of 6070 processes. All Intel conditions met
the coverage requirement.

## What changed

The optional `--history` study runs plain `crossover` and a prepared version
called `history` in the same executable. The question is whether giving
each window a similar recent branch history reduces the difference in
mispredictions between A and B. The experiment changes the instructions
leading up to a window. It cannot reset the predictor or isolate it from
other changes in the processor's state.

Before each of 768 windows in a prepared process, the benchmark rotates
the constant `0x9e3779b9` left one bit at each of 64 conditional branches.
A set carry skips a NOP. The 32-bit pattern repeats twice per loop and
the loop runs 16 times. The sequence receives neither the A/B label nor
the workload input. It runs after any control preparation, inside the
context switch check and before the first counter read. The 18-second
budget pays for the sequence even though its instructions are outside
the reported block. The plain control skips it. Neither arm adds a
reference pass over the workload.

Each process runs 48 groups of 16 windows. The first 12 groups share a
seeded A/B order and the next 12 reverse it. The second half repeats this
scheme with a second anchor. Capture and replay check the order and
require exactly 768 preparations for history and zero for crossover.
Matching seeds across arms must give identical labels.

### Why 16 repeats?

A separate Intel A/A pilot interleaved 180 attempts per variant, shuffling
their order and sharing a seed per round. It ranked eligible candidates by
the sample standard deviation of the process estimates times
`sqrt(elapsed seconds / accepted processes)`. A lower score favors both
less scatter and more useful samples per second. At least 90% of attempted
processes had to be usable. The pilot contributed no votes to the six
subsequent sessions.

| Repeats | Accepted | Seconds | SD (percentage points) | Score |
| --- | ---: | ---: | ---: | ---: |
| Plain | 176/180 | 6.355 | 0.11327 | 0.02152 |
| 1 | 178/180 | 6.352 | 0.11696 | 0.02209 |
| 4 | 171/180 | 6.352 | 0.10465 | 0.02017 |
| 16 | 169/180 | 6.425 | 0.09951 | 0.01940 |

The winning pilot score was 9.85% below plain crossover. This exploratory
ranking can favor a lucky run. The fresh sessions above test that choice.

## How to read the results

The Intel Core i7-7500U ran the branch workload on CPU 3. The ASUS Ryzen
5 3600XT ran a 2 MiB pointer chase on CPU 2 to test the same preparation
on memory. A comparison across these two workloads cannot isolate a
difference between CPU vendors.

Each of six sessions per host interleaved both arms and the four
[physical conditions](../phase/README.md#what-the-controls-measure).
Each arm and condition got its own 18 seconds, including startup, warm-up,
capture and retries. The last process can finish just over budget.
Sessions were separated by 20 seconds.

- **A/A** runs 10000 steps on both sides. The interval must include zero.
- **Extra** runs 10001 steps on B. **Periodic** adds eight B steps in
  groups 0, 8, 16, 24, 32 and 40. Both add 0.01% more scheduled work.
  Neither fixes the change in cycles.
- **Positive** keeps the step count fixed. On Intel the first 512 flags
  alternate on A and are random on B. On AMD the benchmark evicts 64
  cache lines before B.
- **Uniform replay** scales the original A/A B cycles by 1.0001 or
  0.9999. Both directions must resolve in the same session to count
  under **Both**. This tests sensitivity to a known shift in captured
  cycles. It does not demonstrate detection of every physical change.
- **Burst replay** adds 0.08% to B cycles in the six periodic groups.
  **Tail replay** adds 0.08% to the slowest eighth of valid B windows per
  process, rounded up. The latter can add more than 0.01% in total.

An eligible process needs at least 44 of 48 groups with at least three
complete quartets per group. Each eligible process gets one vote.
A condition needs at least 24 eligible processes, at least 90% coverage and the full
budget. The primary sign interval and each diagnostic's own A/A interval must
include zero before a diagnostic can report a change. The family
adjustment stays at 0.05/504, with another factor of eight for the
eight group offsets. A missing interval leaves the comparison
`INCONCLUSIVE`. No process is dropped for an unusually high miss count.
The [calibrated and lag estimates](../lags/README.md) reuse earlier
weights. They cannot replace the primary verdict. All detection counts
use six individual sessions, without pooling.

## Reproduction

Follow the [phase study build and capture setup](../phase/README.md#reproduction)
with this revision of [native.cpp](../../../../benchmarks/execution-variance/native.cpp).
Use a fresh directory per host. Keep the same CPU, user-space RDPMC
access, switch tracking, service exit status and checksum steps. Replace
the capture command with the following.

```bash
CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$CPU" python3 "$driver/phase_study.py" "$WORK" --history
```

Collect the `amd` and `intel` directories under a common parent and run
the audit with assertions enabled and the same `PYTHONPATH` as in the
build instructions.

```bash
python3 "$driver/phase_audit.py" --history --lags /path/to/parent
```

The audit checks the raw captures and writes `physical.csv`, `intervals.csv`
and a separate exploratory `combined.csv`. Only the first two files are used
here. The fixed 16-repeat sequence is part of the executable. Running
the study does not repeat the exploratory selection.
