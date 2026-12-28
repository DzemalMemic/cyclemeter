# Can a tighter interval hide intermittent regressions?

28 December 2026 · Six sessions per CPU · 18 seconds per condition

**Yes.** On AMD memory, a delay concentrated in the slowest eighth raised the estimated total cost by 0.010263%. The new estimate of the typical change moved only 0.001251%. Measuring the cost of the slowest eighth separately picked up the delay in all six sessions on AMD memory. On Intel branching the same check remained `INCONCLUSIVE` in all six.

These delays were injected into fresh hardware measurements during replay. The new calculations run offline. They neither add instructions to the measured code nor replace the primary decision.

![Worst uniform change needed in each session and sensitivity to intermittent costs](intervals.png)

## How close did we get to 0.01%?

We scored the same crossover captures three ways. **Sign** is the primary analysis, **Walsh** the previous signed-rank diagnostic and **Typical** the new weighted estimate. The first two detection columns are uniform replays. **Both** counts sessions that resolved each direction separately on the same A/A data. **Extra step** and **Larger control** are physical measurements. Widths are in percentage points (pp). The boundary is the size a uniform change must exceed to resolve either direction in the hardest session.

| Workload | Estimate | +0.01% | −0.01% | Both | Extra step | Larger control | Median width (pp) | Worst boundary (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Intel branching | Sign | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0.040572 | 0.026039 |
| Intel branching | Walsh | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0.033466 | 0.022248 |
| Intel branching | Typical | 1/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0.030871 | 0.021750 |
| AMD memory | Sign | 1/6 | 4/6 | 1/6 | 0/6 | 6/6 | 0.020805 | 0.015190 |
| AMD memory | Walsh | 4/6 | 3/6 | 2/6 | 0/6 | 6/6 | 0.018599 | 0.012055 |
| AMD memory | Typical | 5/6 | 4/6 | 3/6 | 0/6 | 6/6 | 0.017274 | 0.010750 |
| Intel memory | Sign | 5/6 | 6/6 | 5/6 | 6/6 | 6/6 | 0.014614 | 0.010212 |
| Intel memory | Walsh | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.012160 | 0.008759 |
| Intel memory | Typical | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.009297 | 0.006473 |
| AMD branching | Sign | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.011657 | 0.008577 |
| AMD branching | Walsh | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.009586 | 0.007262 |
| AMD branching | Typical | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.014067 | 0.008710 |

Compared with Walsh, Typical narrowed the A/A interval in each of the six sessions on both targets. Median width fell by 7.75% on Intel branching and 7.13% on AMD memory. The widest interval narrowed by 9.23% and 12.95% respectively. The worst two-way boundary improved less, by 2.24% and 10.82%. An interval can narrow while moving away from zero.

Adding one real step produced median Typical estimates of +0.007729% on Intel branching and +0.004708% on AMD memory. All six crossover sessions on each target remained `INCONCLUSIVE` for that step. On the other workloads, Intel memory and AMD branching, all three calculations detected the extra step in every session. AMD branching also shows a cost of the new estimate. Its median interval widened from 0.009586 to 0.014067 pp.

## Where did the intermittent costs go?

We tried two patterns on each session's A/A capture. In the tail replay we added 0.08% to the slowest eighth of eligible B windows in each process. In the periodic replay we added 0.08% to B in every eighth group, testing each of eight possible offsets separately. Both patterns add roughly 0.01% overall. The exact total depends on the cycle share of the affected windows. The 48 periodic cases reuse six captures and do not represent 48 independent sessions.

Response is the median relative change in the estimate after injection. Resolved counts require the matching baseline to include zero and the replay interval to exclude zero in the expected direction. The phase result tests the affected offset with a correction for all eight offsets. The table reports each diagnostic separately.

| Workload | Estimate | Tail response (%) | Tail resolved | Periodic response (%) | Periodic resolved |
|---|---|---:|---:|---:|---:|
| Intel branching | Typical | 0.000117 | 0/6 | 0.009754 | 8/48 |
| Intel branching | Total | 0.010683 | 0/6 | 0.009998 | 0/48 |
| Intel branching | Slow | 0.080000 | 0/6 | 0.010234 | 0/48 |
| Intel branching | Phase | — | — | 0.080000 | 48/48 |
| AMD memory | Typical | 0.001251 | 0/6 | 0.009517 | 35/48 |
| AMD memory | Total | 0.010263 | 0/6 | 0.010011 | 0/48 |
| AMD memory | Slow | 0.080000 | 6/6 | 0.010527 | 0/48 |
| AMD memory | Phase | — | — | 0.080000 | 48/48 |
| Intel memory | Typical | 0.001463 | 0/6 | 0.008349 | 48/48 |
| Intel memory | Total | 0.010206 | 0/6 | 0.009995 | 0/48 |
| Intel memory | Slow | 0.080000 | 5/6 | 0.010407 | 0/48 |
| Intel memory | Phase | — | — | 0.080000 | 48/48 |
| AMD branching | Typical | 0.000697 | 0/6 | 0.009874 | 48/48 |
| AMD branching | Total | 0.010992 | 0/6 | 0.009993 | 0/48 |
| AMD branching | Slow | 0.080000 | 2/6 | 0.008674 | 0/48 |
| AMD branching | Phase | — | — | 0.080000 | 48/48 |

The periodic check recovered the local 0.08% change at all eight offsets in every crossover session on both targets. A delay that occurs at arbitrary times need not follow this pattern. For the tail replay the Slow estimate also moved by the full 0.08%, but its median A/A width was 0.331785 pp on Intel branching and 0.084113 pp on AMD memory. The Intel data are still too noisy to distinguish that tail change from zero. A quiet typical estimate cannot rule out a costly tail.

## All six crossover sessions

The first three numeric estimates show the two-way boundary in percent. The last two columns report the periodic and tail replays using their respective diagnostics.

| Workload | Session | Sign (%) | Walsh (%) | Typical (%) | Periodic by phase | Slowest eighth |
|---|---:|---:|---:|---:|---:|---:|
| Intel branching | 1 | 0.021158 | 0.018719 | 0.017350 | 8/8 | INCONCLUSIVE |
| Intel branching | 2 | 0.026039 | 0.022248 | 0.021750 | 8/8 | INCONCLUSIVE |
| Intel branching | 3 | 0.020745 | 0.021019 | 0.017427 | 8/8 | INCONCLUSIVE |
| Intel branching | 4 | 0.024644 | 0.017389 | 0.016740 | 8/8 | INCONCLUSIVE |
| Intel branching | 5 | 0.024317 | 0.018930 | 0.021306 | 8/8 | INCONCLUSIVE |
| Intel branching | 6 | 0.021925 | 0.018236 | 0.017143 | 8/8 | INCONCLUSIVE |
| AMD memory | 1 | 0.010254 | 0.010491 | 0.008820 | 8/8 | DETECTED |
| AMD memory | 2 | 0.014485 | 0.012055 | 0.010274 | 8/8 | DETECTED |
| AMD memory | 3 | 0.015190 | 0.010753 | 0.010602 | 8/8 | DETECTED |
| AMD memory | 4 | 0.011360 | 0.011957 | 0.010750 | 8/8 | DETECTED |
| AMD memory | 5 | 0.011775 | 0.009752 | 0.009747 | 8/8 | DETECTED |
| AMD memory | 6 | 0.009827 | 0.008664 | 0.009105 | 8/8 | DETECTED |

Intel session 2 had the highest Typical boundary. Its A/A interval ran from −0.008871% to +0.021755%. AMD session 4 had the highest memory boundary, with limits of −0.006770% and +0.010751%. A uniform slowdown of 0.01% would move both intervals above zero. A speedup of the same size would leave zero inside both intervals.

### Buffered schedule

We also retained the second schedule. The direction and extra-step columns use Typical. The last two columns use Phase and Slow respectively.

| Workload | Estimate | +0.01% | −0.01% | Both | Extra step | Periodic by phase | Slowest eighth |
|---|---|---:|---:|---:|---:|---:|---:|
| Intel branching | Typical | 0/6 | 0/6 | 0/6 | 0/6 | 47/48 | 0/6 |
| AMD memory | Typical | 3/6 | 6/6 | 3/6 | 1/6 | 48/48 | 6/6 |
| Intel memory | Typical | 6/6 | 6/6 | 6/6 | 6/6 | 48/48 | 6/6 |
| AMD branching | Typical | 6/6 | 6/6 | 6/6 | 6/6 | 48/48 | 3/6 |

Neither schedule met the adoption criteria. The new estimates remain experimental. Keep the primary verdict and inspect the untrimmed sums, maxima and localized changes before drawing a conclusion about rare delays.

## Method

We kept the [physical schedules](../crossover/README.md) and the [previous signed-rank diagnostic](../walsh/README.md). A and B run on the same thread. The two schedules are crossover and buffered. The tests ran on logical CPU 2 of the Ryzen 5 3600XT and CPU 3 of the Core i7-7500U with the same Release executable. Each session gives each workload, schedule and physical condition its own 18 seconds including startup and rejected attempts. The last attempt can finish. The pilot and 20-second gaps between sessions are separate.

A/A compares identical workloads. The small physical change adds a step to 10000 steps. Its effect on cycles is unknown. The larger control changes branch predictability or cache residency at equal work length. RDPMC records cycles, retired instructions, branch misses and cache misses. No miss count selects a window or reduces its measured cost.

### How to read the estimates

The primary sign test and the previous Walsh calculation use the original robust change per process. We used two earlier A/A captures to choose the following fixed calculations before opening the new data. Each uses the same eligible processes as the primary comparison.

* **Typical** combines the original adjacent-window estimate with a less variable part of the cycle distribution. Sort eligible cycle counts independently for A and B. Take the mean log cycle count within the specified rank band on each side and subtract A from B. Combine this difference with the original log vote using the weights below. Convert the result back to percent with `100 * expm1(x)`. A uniform change multiplies every B value by the same factor, preserving its position within B. Both log estimates then move by the full log shift.
* **Total** measures `100 * (sum(B) - sum(A)) / sum(A)` using every eligible cycle. Each process still contributes one percentage. The separate [cycle table](cycles.csv) retains sums over **all** eligible windows in a condition and the largest window on each side. Check it for a spike confined to a single process.
* **Slow** applies the same formula to the most expensive `ceil(n/8)` windows on each side, with `n` eligible windows per side. The slowest A and B windows can come from different groups. This measures the cost of the upper eighth. It is not a p99 latency measurement.
* **Phase** groups windows by group index modulo eight. Each process starts with 48 groups. Each offset has six groups before rejection. The audit scores the original adjacent-window estimator with the other seven offsets masked out. All eight offsets are reported. Only groups at the affected offset contribute to that offset's periodic replay.

| Workload | Rank band, upper bound excluded | Original log vote | Rank band |
|---|---:|---:|---:|
| Branching | 0% to 35% | 25% | 75% |
| Memory | 7.5% to 17.5% | 60% | 40% |

Cutoffs round to the nearest integer with ties to even. Multiplying the window count by the numerator before dividing by 40 preserves exact half ranks. These choices are workload-specific. Other CPUs and workloads need independent validation.

### What counts as evidence?

Only complete quartets contribute. A group requires at least three complete quartets and a process needs at least 44 of 48 groups. This leaves at least two groups at each offset. The original gates require at least 24 accepted processes, 90% coverage and the full time budget. The rejected processes stay in the denominator. The original verdicts remain in [sessions.csv](sessions.csv). No diagnostic changes an `INCONCLUSIVE`.

For the new estimates we use the [Walsh pseudomedian and signed-rank interval](../walsh/README.md#one-vote-per-process). The calculation assumes independent, continuous, symmetric log changes across processes. A nominal 95% family correction uses a factor of 504 for the 432 main physical intervals. The eight offsets use a separate, more conservative factor of 4032. No offset is selected for a combined verdict. Failed eligibility, an uncertified cutoff, zero log votes or tied absolute log votes withhold the affected interval. A slowdown flag requires the corresponding A/A interval to include zero and the test interval to lie strictly above zero.

The uniform replays multiply every B/A ratio by 1.0001 or 0.9999. For A/A endpoints L and H in percent, a uniform shift must strictly exceed `max(-100L/(100+L), 100H/(100+H))` in magnitude to resolve both signs. We report the largest such boundary across six sessions. A smaller number is better. The diagnostic response to an injected delay is `100 * (after - before) / (100 + before)`, with both session centers expressed in percent.

Before capture we required centered A/A intervals, six detections in each uniform direction, all larger controls detected, no loss on intermittent delays and no deterioration in the worst session. We kept each analysis separate. The replays characterize sensitivity on existing data and supply no independent hardware confirmations.

## Verification and recovery

The same Release binary ran on both machines (SHA-256 `eadf3f20928e3cf7413c77bbe563796e8076d92c9e7c4db09f30cc3b913372c1`). The 144 completed conditions took 18.00056 to 18.09161 seconds each. AMD accepted 46554 of 46554 processes and Intel accepted 24757 of 25462. Minimum coverage per condition was 94.31%.

The AMD service stopped during session 4 when it could not confirm 2 MiB pages. We checked the hashes of all 12 files from completed sessions 1 to 3, discarded the incomplete fourth session and ran sessions 4 to 6 with the same page requirement. We retained every complete session.

Local replay matched all 48 primary comparisons from the two services. Independent checks reconstructed the cycle totals, signed-rank cutoffs, 288 signed uniform shifts for the three new estimates and 1152 physical phase intervals. All 528 diagnostic A/A intervals included zero and all 528 corresponding larger controls were detected. These checks share captures.

One of 432 physical intervals for Typical, Total and Slow was unavailable. In the buffered AMD branching extra-step run in session 6, one of 1048 processes had identical upper-eighth sums on A and B. Its zero log vote withheld the Slow interval. The row stays `INCONCLUSIVE` with blank bounds. The cycle totals remain available.

## Reproduce the results

Follow the [Linux build and capture procedure](../paired/README.md#reproduction) with `--crossover` in place of `--paired`. Start with fresh output directories. Put the two verified captures under `amd/` and `intel/`. Set `repo` to your checkout and run these commands from the parent of those directories with NumPy installed and Python assertions enabled.

```bash
set -eu
study="$repo/benchmarks/execution-variance"
export PYTHONPATH="$repo/tools:$study"
python3 -B "$study/residency_audit.py" --crossover
python3 -B "$study/walsh.py"
python3 -B "$study/intermittent.py"
python3 -B -m unittest discover -s "$study" -p test_intermittent.py
```

[Primary sessions](sessions.csv) · [Primary summary](summary.csv) · [Previous estimator on these captures](walsh.csv) · [All diagnostic intervals and replays](intermittent.csv) · [Cycle sums and maxima](cycles.csv)

Join the tables by host, workload, session and mode. The new diagnostic file also identifies the channel and condition. For A/A rows, `plus` and `minus` describe uniform replays. For `replay_0` through `replay_7` and `replay_tail`, `status` refers to the injected cost and `response_pct` reports how much the center moved. The phase-specific rows use the matching offset. A blank cell denotes an unavailable or inapplicable metric. The public library, CLI and CI configuration are unchanged.
