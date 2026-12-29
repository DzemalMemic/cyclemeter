# Can changing A/B order reduce variation in branch misses?

28 December 2026 · Six sessions per CPU · 18 seconds per condition

**The mirrored order did not reliably reduce variation on Intel.** The
median session standard deviation of the B minus A branch-miss difference
moved from 3.3820 to 3.3746 misses per window, a 0.22% decrease. Three
sessions improved and three worsened. Accounting for eligible process
count, SD/√n went from 0.1520 to 0.1522. Neither schedule resolved a
uniform ±0.01% cycle change in both directions in any Intel session.

[Physical results and cost checks](physical.csv) · [Interval decisions](intervals.csv) · [Reproduction](#reproduction)

The same executable measured the same inputs with no extra preparation.
Both schedules reported the same median instruction count in the paired
A/A comparisons. Neither the median nor the mean cycle comparison could
establish equivalence at ±0.01% on Intel. The schedule is an opt-in
benchmark experiment. The Cyclemeter library and CLI are unchanged.

## Intel results

The median primary A/A interval narrowed by 9.2%, from 0.04080 to
0.03705 percentage points. This width still exceeds the entire 0.02
percentage point span from −0.01% to +0.01%. The more sensitive offline
lag estimate widened slightly. It detected a physical extra step in
6/6 plain sessions and 3/6 mirrored sessions. The primary result was
2/6 on each schedule.

Both orders detected the large physical regression in all six sessions.
Neither detected the physical periodic slowdown at the affected positions.
A simulated 0.08% burst at the same positions was detected by that
specific check in 6/6 sessions on each arm. The dedicated tail check
missed the slowdown applied to the slowest eighth. These unresolved
changes remain `INCONCLUSIVE`.

![Branch-miss differences per session and paired intervals for cycle cost](intel.png)

Each segment on the left connects the two session values. On the right,
the shaded band is ±0.01%. Each interval would have to fit entirely
inside this band to establish equivalent cycle costs at that margin.

## AMD memory

All A/A attempts in the first four sessions passed the process checks.
After the interruption, the plain and mirrored orders retained 140/228
and 134/227 processes in session 5, then 168/231 and 169/232 in session 6.
Switch rejection masks explain all 307 lost A/A processes. Neither
order reached 90% coverage in these two sessions. Both sessions remain
`INCONCLUSIVE` for all detection counts.

Only four sessions contributed to the AMD interval widths. The primary
width moved from 0.05711 to 0.05658 percentage points. The offset check
saw the periodic extra work in all four usable sessions on each arm,
while the primary result stayed unresolved. No session resolved both
directions of the uniform 0.01% cycle change.

## Detection at 18 seconds

Width is the median A/A interval width in percentage points. Worst is
the largest shift threshold among the centered sessions. Missing A/A
controls count against detection and have no threshold.

| Host and arm | Estimate | Centered | Width | Worst | +0.01% | −0.01% | Both | Extra | Positive |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel plain | Primary | 6/6 | 0.04080 | 0.02605% | 0/6 | 0/6 | 0/6 | 2/6 | 6/6 |
| Intel plain | Calibrated | 6/6 | 0.03064 | 0.02071% | 0/6 | 1/6 | 0/6 | 5/6 | 6/6 |
| Intel plain | Lags | 6/6 | 0.02890 | 0.02013% | 0/6 | 1/6 | 0/6 | 6/6 | 6/6 |
| Intel mirrored | Primary | 6/6 | 0.03705 | 0.02757% | 0/6 | 0/6 | 0/6 | 2/6 | 6/6 |
| Intel mirrored | Calibrated | 6/6 | 0.03121 | 0.02197% | 1/6 | 0/6 | 0/6 | 3/6 | 6/6 |
| Intel mirrored | Lags | 6/6 | 0.02974 | 0.02015% | 1/6 | 0/6 | 0/6 | 3/6 | 6/6 |
| AMD plain | Primary | 4/6 | 0.05711 | 0.03554% | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 |
| AMD plain | Calibrated | 4/6 | 0.04218 | 0.02896% | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 |
| AMD plain | Lags | 4/6 | 0.04188 | 0.02883% | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 |
| AMD mirrored | Primary | 4/6 | 0.05658 | 0.03313% | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 |
| AMD mirrored | Calibrated | 4/6 | 0.04696 | 0.02512% | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 |
| AMD mirrored | Lags | 4/6 | 0.04648 | 0.02504% | 0/6 | 0/6 | 0/6 | 0/6 | 4/6 |

For A/A endpoints L and H expressed in percent, the absolute uniform
change must exceed `max(−100L/(100+L), 100H/(100+H))` to clear zero in
both directions. Decisions use the unrounded endpoints.

![Threshold for a two-direction uniform cycle change per session](resolution.png)

## What happened to branch misses?

For each eligible process we average branch misses per valid window
separately for A and B. The SD column measures how much the B minus A
difference varies across processes in one A/A session. Entries are
medians across all six sessions for descriptive counts and dispersion,
including eligible processes in sessions below 90% coverage. The last
column uses only sessions with available lag estimates. It correlates
those estimates with
miss differences across processes, using branch misses on Intel and
cache misses on AMD. The audit never subtracts their cost.

| Host and arm | Eligible processes | Misses A | Misses B | SD of B − A | Cycles/window | Correlation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel plain | 494.5 | 4878.65 | 4878.42 | 3.382 | 131700 | 0.72 |
| Intel mirrored | 490 | 4878.80 | 4878.99 | 3.375 | 131687 | 0.70 |
| AMD plain | 225 | 3.17 | 3.17 | 0.048 | 373052 | 0.53 |
| AMD mirrored | 223.5 | 3.18 | 3.18 | 0.053 | 373228 | 0.54 |

## Intermittent regressions

Offset 0 covers groups 0, 8, 16, 24, 32 and 40. Its results describe
those groups only. The slowest eighth is a separate diagnostic.

| Host and arm | Periodic primary | Periodic offset 0 | Burst primary | Burst offset 0 | Tail primary | Tail slow eighth | Tail total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel plain | 0/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 | 0/6 |
| Intel mirrored | 0/6 | 0/6 | 0/6 | 6/6 | 0/6 | 0/6 | 0/6 |
| AMD plain | 0/6 | 4/6 | 0/6 | 2/6 | 0/6 | 4/6 | 0/6 |
| AMD mirrored | 0/6 | 4/6 | 0/6 | 4/6 | 0/6 | 4/6 | 0/6 |

## Why change the order?

In the first plain Intel A/A session of the [previous experiment](../branch-history/README.md),
positions 0 and 6 averaged about 4888 branch misses per window. Most
other positions averaged about 4878. Both positions have the same
A/B label within a group. Which side gets those positions can matter
when conditions drift or the scheduler interrupts a process. This
observation motivated the schedule. It does not establish why the
positions differ.

Plain crossover starts 12 groups on the same side, then reverses the
starting side for 12 groups. It repeats this with a second anchor.
The new schedule starts the first eight groups in the order
`A B B A B A A B` or its complement. Each non-overlapping pair of
groups starts once on each side. Each block of four also balances the
average position. Six sweeps cover all 48 groups. Sweeps 1, 2 and 4
(counting from zero) invert the order, so each offset modulo eight has
three groups in each orientation before switch losses.

The driver chooses the orientation using the low bit of each randomized
round's seed for the condition. It passes seed 21 for an even bit or
151 for an odd bit to the existing native `phase` mode. These are the
first positive seeds that emit masks `0x96` and `0x69` respectively
with the tested libstdc++ build, read least significant bit first.
The input generator has its own fixed seed. The schedule never reads
the measured costs to choose the next orientation.

The [capture driver](../../../../benchmarks/execution-variance/run.py)
and [audit](../../../../benchmarks/execution-variance/audit.py)
check all 48 emitted labels against the original random seed. Both
arms require zero preparation sequences. The executable still makes
the same 48 warm-up calls. There is no extra predictor training,
miss subtraction or filtering by miss count. A different order can
still change the state seen by a real workload. Fixed code alone
cannot establish equal execution cost.

## What the numbers mean

The Intel Core i7-7500U ran branching on CPU 3. The ASUS Ryzen 5 3600XT
ran the 2 MiB pointer chase on CPU 2. Each session interleaved both
orders with the [same four conditions](../phase/README.md#what-the-controls-measure).
Each combination received 18 seconds of observed process time including
startup, checks and warm-up. The last process can finish just over budget.
A separate 10% preflight preceded the timed runs. Sessions were 20 seconds
apart. All six sessions stay in the denominator.

- **Extra** adds one step to 10000 in every B window. **Periodic** adds
  eight in every eighth group. Both add 0.01% scheduled work. The
  processor determines the cycle cost. **Positive** holds the length
  fixed and changes predictability or memory residency.
- **Uniform replay** applies exactly +0.01% or −0.01% to the B cycles
  of an A/A capture. **Both** requires detection of each direction in
  the same session. These are replays, not additional physical runs.
- **Burst** adds 0.08% to the B cycles in groups numbered 0 modulo 8.
  **Tail** adds 0.08% to the slowest eighth of eligible B windows per
  process, rounded up. Local and untrimmed results remain separate.
- The primary sign interval uses the original 0.05/504 adjustment.
  A usable process requires 44 of 48 groups with at least three valid
  quartets each. A condition needs 24 eligible processes and 90%
  coverage. A missing or failed A/A control blocks a detection.
  [Lag and calibrated estimates](../lags/README.md) use frozen weights.
  Neither can override an `INCONCLUSIVE` primary result.

## Paired check of actual cost

**SD** is the sample standard deviation across eligible processes of
mean B minus mean A branch misses per window. **SD/√n** puts it in
the context of the number of eligible processes. This is a descriptive
scale under independence, not a confidence interval. Raw miss variation
within a process is reported separately.

The second table for each CPU compares A/A processes in the **same
randomized round**. Match before rejecting invalid processes. Once
either arm finishes, later attempts have no partner. Keep at least
24 pairs and 90% of common rounds. For each pair, compare the median
and the untrimmed mean of valid window cycles, in percent of plain
crossover. Instructions are differences of process medians. Miss SD
is the difference between within-process sample standard deviations
of misses per window. Positive values mean the mirrored value was higher.

Each cell reports the median difference with its family-adjusted sign
interval. The cycle cost check requires both A/A controls to cover zero
and both cycle intervals to fit strictly inside ±0.01%. A wide interval
containing zero is insufficient. This check describes A/A cycle costs
and cannot establish equivalence on arbitrary workloads. It does not
change the A/B verdict.

### Intel branching

| Session | Plain n | Mirrored n | SD plain | SD mirrored | SD/√n plain | SD/√n mirrored | Cost check |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 494 | 496 | 3.4149 | 3.2777 | 0.1536 | 0.1472 | INCONCLUSIVE |
| 2 | 490 | 491 | 3.4873 | 3.1701 | 0.1575 | 0.1431 | INCONCLUSIVE |
| 3 | 495 | 489 | 3.2037 | 3.4664 | 0.1440 | 0.1568 | INCONCLUSIVE |
| 4 | 495 | 485 | 3.3491 | 3.3784 | 0.1505 | 0.1534 | INCONCLUSIVE |
| 5 | 497 | 498 | 3.4200 | 3.3707 | 0.1534 | 0.1510 | INCONCLUSIVE |
| 6 | 488 | 489 | 3.0779 | 3.4082 | 0.1393 | 0.1541 | INCONCLUSIVE |

| Session | Paired rounds | Median cycles (%) | Mean cycles (%) | Instructions | Miss SD |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 482/508 | -0.0184 [-0.0768, 0.0479] | -0.0440 [-0.1479, 0.0999] | 0.0 [0.0, 0.0] | 0.028 [-0.488, 0.543] |
| 2 | 473/508 | -0.0091 [-0.0836, 0.0483] | -0.0692 [-0.1714, 0.0558] | 0.0 [0.0, 0.0] | 0.049 [-0.386, 0.468] |
| 3 | 478/509 | 0.0010 [-0.0599, 0.0696] | -0.0117 [-0.1590, 0.1208] | 0.0 [0.0, 0.0] | -0.022 [-0.429, 0.448] |
| 4 | 475/508 | -0.0190 [-0.0890, 0.0396] | -0.0586 [-0.1915, 0.0650] | 0.0 [0.0, 0.0] | 0.133 [-0.344, 0.469] |
| 5 | 486/509 | 0.0011 [-0.0601, 0.0628] | 0.0170 [-0.1256, 0.1704] | 0.0 [0.0, 0.0] | 0.016 [-0.435, 0.375] |
| 6 | 471/509 | -0.0057 [-0.0784, 0.0540] | -0.0329 [-0.2032, 0.1099] | 0.0 [0.0, 0.0] | 0.148 [-0.233, 0.538] |

### AMD memory

| Session | Plain n | Mirrored n | SD plain | SD mirrored | SD/√n plain | SD/√n mirrored | Cost check |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 225 | 226 | 0.0483 | 0.0501 | 0.0032 | 0.0033 | INCONCLUSIVE |
| 2 | 227 | 227 | 0.0519 | 0.0565 | 0.0034 | 0.0037 | INCONCLUSIVE |
| 3 | 225 | 223 | 0.0492 | 0.0566 | 0.0033 | 0.0038 | INCONCLUSIVE |
| 4 | 225 | 224 | 0.0474 | 0.0662 | 0.0032 | 0.0044 | INCONCLUSIVE |
| 5 | 140 | 134 | 0.0394 | 0.0305 | 0.0033 | 0.0026 | INCONCLUSIVE |
| 6 | 168 | 169 | 0.0367 | 0.0288 | 0.0028 | 0.0022 | INCONCLUSIVE |

| Session | Paired rounds | Median cycles (%) | Mean cycles (%) | Instructions | Miss SD |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 225/225 | 0.0462 [-0.1788, 0.2520] | 0.0295 [-0.1694, 0.2474] | 0.0 [0.0, 0.0] | 0.003 [-0.069, 0.062] |
| 2 | 227/227 | 0.0830 [-0.0973, 0.2829] | 0.0708 [-0.0803, 0.2733] | 0.0 [0.0, 0.0] | 0.011 [-0.031, 0.103] |
| 3 | 223/223 | 0.0982 [-0.1885, 0.2980] | 0.0386 [-0.1378, 0.2612] | 0.0 [0.0, 0.0] | 0.027 [-0.051, 0.061] |
| 4 | 224/224 | 0.0149 [-0.1667, 0.2256] | 0.0480 [-0.1125, 0.2173] | 0.0 [0.0, 0.0] | -0.020 [-0.083, 0.037] |
| 5 | 117/227 | — | — | — | — |
| 6 | 157/231 | — | — | — | — |

## Capture integrity

Intel completed six uninterrupted sessions. The ASUS service waited
for lower CPU load before capture. Its initial startup stopped before
any timed work because the memory mapping lacked a confirmed 2 MiB
page. The next service passed preflight and completed sessions 1–4.
Those four sessions incurred 95 retries before capture, charged to
their respective conditions.

During session 5, repeated allocation failures exhausted the retry
limit. Incomplete attempts were kept separate. A temporary check for
several simultaneous huge pages also delayed the restart. The resumed
service checked a single private 2 MiB mapping before each outstanding
session, released it and used the original executable. Each timed
process independently verified its own 2 MiB mapping. No page-size
fallback, system-wide configuration change or replacement of a
completed session was used. The gap between sessions 4 and 5 was
longer than the usual 20 seconds, so machine load could differ.

The audit rechecked the original SHA-256 digests of the first four
session pairs after recovery. On each host, separate checks verified
both orientations from the raw label bits, rejected a missing round
entry and rejected a changed seed. All reported intervals use the
individual session's budget. The pooled results are excluded.

Across both CPUs, 33172 of 35213 process attempts supplied votes. The
audit verified 96 conditions and 1440 individual interval records.
No attempt began once its condition had used 18 seconds. Each final
attempt ran to completion. Intel's longest condition took 18.036 seconds.
The plain AMD A/A control in session 1 took 19.005 seconds because its
last attempt started at 17.937 seconds and spent 1.068 seconds including
allocation retries. The two periodic conditions in the same session
took 18.166 seconds each. All other conditions finished within 18.1
seconds. Sessions 5 and 6 required no allocation retries in their
completed runs.

## Reproduction

Use the [phase study build and capture setup](../phase/README.md#reproduction).
Build once for Linux x86-64, run the same executable on both hosts
with user-space RDPMC and perf switch records, and use a fresh parent
directory. This study reused the previous executable with SHA-256
`9d3cc40228f4c6da9b095eee550d12c4adaee64f1fe7069c3f0d4645e18b425e`.
Set `HOST=amd CPU=2 WORK=memory` or `HOST=intel CPU=3 WORK=branch`.
Keep the repository paths and `PYTHONPATH` from the build instructions.

```bash
set -eu
mkdir "$HOST"
cp native "$HOST/"
cd "$HOST"
trap 'echo $? >series.status' EXIT
CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$CPU" \
  python3 "$driver/phase_study.py" "$WORK" --mirrored
sha256sum "$WORK"/session-*.json{,l} >results.sha256
```

Bring the two host directories under one parent. Run the following
with NumPy installed and Python assertions enabled.

```bash
python3 "$driver/phase_audit.py" --mirrored --lags /path/to/parent
```

The audit verifies the service results, checksums, round seeds, labels,
counter records, budgets and process votes. The paired cost fields
appear on the mirrored A/A rows of `physical.csv`. This report uses
individual session decisions from `intervals.csv` and excludes pooled
results. The `--history` and `--mirrored` options are mutually exclusive.

The C++ standard does not specify the exact permutation produced by
`std::shuffle` for a given generator. A different mapping triggers
`bad mirrored order` during capture. Use the recorded toolchain or
verify a new mapping in a separate experiment. Keep the validation
enabled.
