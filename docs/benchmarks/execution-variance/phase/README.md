# Can a different A/B order reveal a short slowdown?

28 December 2026 · Intel Core i7-7500U branching · AMD Ryzen 5 3600XT memory

[Physical counts and scatter](physical.csv) · [Session intervals](intervals.csv) · [Six-session diagnostics](combined.csv)

**The phase schedule narrowed Intel's median primary interval by 12.6%
but widened AMD's by 8.0%.** Neither schedule consistently resolved both
directions of a uniform 0.01% cycle change in 18 seconds on both hosts.
Keep crossover as the control. The useful improvement for intermittent
costs was to examine recurring positions separately.

![Whole-process A/A intervals and measured periodic work at offset zero, six sessions per CPU](phase.png)

## Single-session results

Widths are medians of six A/A intervals in percentage points. The next
three columns count uniform cycle replays. Extra and Periodic count
physical measurements. Every denominator is six, including runs that
did not meet coverage. The two schedules used the same binary.

| Target | Schedule | Primary width | +0.01% | −0.01% | Both | Extra | Periodic | Periodic at offset 0 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branch | Crossover | 0.04317 | 0 | 0 | 0 | 2 | 0 | 0 |
| Intel branch | Phase | 0.03772 | 0 | 1 | 0 | 3 | 0 | 0 |
| AMD memory | Crossover | 0.01952 | 5 | 2 | 2 | 0 | 5 | 5 |
| AMD memory | Phase | 0.02108 | 1 | 4 | 0 | 0 | 3 | 6 |

All 24 primary A/A intervals contained zero. All 24 large positive
controls were detected. One AMD crossover Periodic capture (session 5)
had 212/240 eligible votes, or 88.3%. It stays `INCONCLUSIVE` for all
channels, including the combined comparison that requires that capture.

- **AMD memory.** With Phase, the affected groups cost a median 0.1035%
  more cycles across sessions. Their intervals excluded zero in 6/6
  sessions. The whole-process estimate detected the change in 3/6.
  The median retired-instruction difference was +40 at offset 0 and
  zero at each other offset. With one extra step everywhere, it was
  +5 throughout, but the primary cycle test detected no slowdown.
- **Intel branching.** The affected groups had +48 instructions at
  offset 0 and zero elsewhere. No session established a slowdown
  there. Even the direction of the measured cycle shift varied. One extra
  step everywhere added six instructions throughout. With Phase, the
  primary estimate detected that change in 3/6 sessions and the offline
  calibrated estimate in 5/6. These are different physical effects.

### Which delays can be missed?

For the same Phase captures, injecting a known 0.08% cycle delay every
eighth group gave 6/6 local detections on each host. The primary test
detected 0/6 on Intel and 1/6 on AMD. Across all eight possible offsets
tested separately, local detection reached 47/48 scenarios on Intel
and 48/48 on AMD. Crossover reached 48/48 on both. These exploratory
replays share the same six sessions.

A delay on the slowest eighth is a different problem. The slow-window
diagnostic detected that replay in 6/6 Phase sessions on AMD and 0/6 on
Intel. The primary and calibrated channels missed it in all Phase sessions
on both CPUs. Even a narrow interval for typical costs can miss a tail
regression. No diagnostic can clear another channel's unresolved result.

### Precision and raw scatter

| Target | Schedule | Within-process MAD | Between-process MAD | Calibrated width (pp) | Both directions, calibrated | Both directions, Typical |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Intel branch | Crossover | 0.815% | 0.171% | 0.03045 | 0/6 | 0/6 |
| Intel branch | Phase | 0.819% | 0.161% | 0.02984 | 0/6 | 0/6 |
| AMD memory | Crossover | 0.673% | 0.297% | 0.01603 | 5/6 | 6/6 |
| AMD memory | Phase | 0.676% | 0.300% | 0.01669 | 2/6 | 3/6 |

Within-process scatter uses the median absolute deviation (MAD) of
eligible window cycles divided by that process's median. Between-process
scatter uses the MAD of process medians divided by their median. The
table reports medians across A/A sessions. Typical resolved both uniform
directions on AMD crossover in this capture, but missed the slowest-eighth
replay there in 6/6. We did not select an estimator from these outcomes.

In the separate 108-second signed-rank diagnostic using the original
process votes, both schedules resolved both uniform directions on both
machines. This is one pooled result per schedule and CPU. It gives no
estimate of the success rate across independent 108-second runs.

### Capture checks

The audit reconstructed 34758 accepted process votes from 35960 attempts
in 96 conditions. Each condition took 18.0004–18.0725 seconds, rounded
outward. The largest discrepancy between the native and replayed
estimates was below 0.000000000001 percentage points. Neither service
reported CPU throttling in its cgroup.

The initial AMD launch stopped before completing its first session when
Linux could not confirm a 2 MiB page. The incomplete run was kept apart
and the full series restarted. The completed AMD series charged 37
allocation retries to the affected conditions. The Intel series needed
none. No completed session was replaced.

## What changed

The [crossover](../crossover/README.md) control holds one A/B orientation
for 12 groups and reverses it for 12. It repeats this with a second seed
position. This balances the whole process, but a disturbance at groups
0, 8, 16, 24, 32 and 40 can still land more often on one orientation.

The experimental `phase` schedule takes eight seeded orientations and
repeats them in six sweeps. Sweeps 1, 2 and 4 (zero-based) reverse the
labels. Each position modulo eight now gets three groups in each
orientation before any switch losses. The sweep numbers for the two
orientations sum to 7 and 8, keeping their average placement close.
Each group still has eight A and eight B windows, with four AB pairs
followed by four BA pairs or the reverse. Neither schedule trains the
predictor with extra reference passes. This is a benchmark experiment.
It does not change the library or CLI defaults.

## What the controls measure

Each session interleaves both schedules and four physical conditions.
Each combination gets 18 seconds including process startup, warm-up,
switch checks and capture. The final process can finish just over budget.
The separate pilot checks that 10% more work is visible before recording.
Sessions are separated by 20 seconds.

| Condition | A | B |
| --- | --- | --- |
| A/A | 10000 steps | 10000 steps |
| Extra | 10000 steps | 10001 steps in every window |
| Periodic | 10000 steps | 10008 steps in groups 0, 8, 16, 24, 32 and 40, otherwise 10000 |
| Positive | 10000 steps | Same length with less predictable branches or colder memory |

Extra and Periodic both add 384 steps to 384000 scheduled B steps per
process. This is 0.01% more **work**. The change in **cycles** depends
on the processor and on which operations ran. The positive control
switches the first 512 branch flags from alternating on A to random on B,
or evicts 64 memory lines before B. Preparation is outside the counter
boundaries. RDPMC reads cycles, retired instructions, branch misses and
cache misses. A perf ring tracks context switches.

For an exact **cycle** shift, the replay scales eligible A/A B cycles
uniformly by 1.0001 or 0.9999. A separate replay adds 0.08% to the slowest
eighth of B windows per process, rounding the number of windows up.
This can add more than 0.01% to the total. Replays reuse the original samples.

After inspecting the Intel physical run, we added a separate exploratory
check. `burst_replay` injects 0.08% into the B cycles of groups 0, 8, …, 40
and recomputes all channels. `offset_plus_008` shows what would happen
if each other offset were the affected one instead, including offset 0
as a cross-check. Each uses its own unrounded A/A endpoints. These are
eight scenarios per session, not eight independent runs. A local change
of 0.08% over one eighth of the groups translates to about 0.01% overall
when the groups have similar costs and losses.

## Reading the tables

The primary sign interval uses one vote per accepted process. A process
needs 44 of 48 groups, each with at least three complete quartets.
An interval requires at least 24 votes, 90% acceptance and the full
time budget. The two-sided error budget is 0.05/504. A/A must include
zero before a positive lower endpoint counts as a slowdown. A negative
replay requires a negative upper endpoint. A/A outside zero blocks the
matching comparisons. An unresolved comparison stays `INCONCLUSIVE`.

The [historically calibrated estimate](../paired-reads/README.md) and
[Typical, total and slowest-eighth costs](../intermittent/README.md)
have separate Walsh intervals. Each also requires its own A/A to
include zero. The eight group offsets are checked separately with
0.05/(504 × 8). Offset 0 is where Periodic adds work. The other seven
remain visible to check for spillover. The instruction columns report
the difference between the B and A medians at each offset. The cycle
sums and maxima include all eligible windows, including the slowest.

The exploratory combined table uses six sessions, **108 seconds per
condition and schedule**. Within each session it ranks absolute log
B/A ratios and assigns weights `1 + floor(8 × rank / n)` starting at
rank zero. It sums the positive and negative weights separately across
sessions. The smaller sum is compared with the distribution under
independent fair signs, using a conservative rounding bound and the same
two-sided 0.05/504 threshold. A replay shifts log ratios before ranking.
Zero or tied absolute log ratios within a session invalidate that test.
The combined A/A and every session's primary and corresponding A/A
checks must pass. Dependence or asymmetry can invalidate the signed-rank
assumptions. These diagnostics never override individual decisions.

## Reproduction

Use Linux x86-64 with user-space PMU access, perf switch records and
2 MiB transparent huge pages. Build once from the repository root and
use the same executable on both hosts. The capture uses the paired
RDPMC implementation on both schedules.

```bash
set -eu
repo=$PWD
driver=$repo/benchmarks/execution-variance
export PYTHONPATH="$repo/tools:$driver"
cmake -S . -B build-phase -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS=-Werror -DCYCLEMETER_FORCE_PORTABLE=OFF
cmake --build build-phase --target cyclemeter
g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Werror \
  -Iinclude -Isrc -Ibenchmarks/adaptive "$driver/native.cpp" \
  build-phase/libcyclemeter.a -pthread -o native
```

Run in a fresh Bash shell per host with the executable and the same
repository paths exported. Set `HOST=amd CPU=2 WORK=memory` or
`HOST=intel CPU=3 WORK=branch`. Keep the service exit code and hashes.

```bash
set -eu
mkdir "$HOST"
cp native "$HOST/"
cd "$HOST"
trap 'echo $? >series.status' EXIT
CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$CPU" python3 "$driver/phase_study.py" "$WORK"
sha256sum "$WORK"/session-*.json{,l} >results.sha256
```

Bring both host directories under one parent. With NumPy installed,
run `python3 "$driver/phase_audit.py" /path/to/parent` with assertions
enabled. The audit checks the raw file hashes, session order, budgets,
switch losses, schedules and process votes. The tables here are derived
data. Replaying them requires the raw JSON and JSONL files. The identical
GCC 15.2.0 executable on both machines had SHA-256
`3d53967c5848a7eeee74c5353fc39d77dab2cab3f187ccfc8bdb4d63be486bd5`.

A failed 2 MiB allocation before measurement can be retried up to eight
times with the same seed, charged to the condition. If allocation still
fails, the runner saves the incomplete capture separately and restarts
the full session up to three times. Other errors stop collection.
