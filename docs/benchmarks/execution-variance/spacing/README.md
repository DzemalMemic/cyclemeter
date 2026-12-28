# Can we locate a small change among the slowest windows?

28 December 2026 · Six fresh sessions per CPU · 18 seconds per condition

**The spacing scan located an abrupt change in all six crossover sessions on Intel branching and AMD memory.** We replayed each process with a 0.08% slowdown confined to its slowest eighth of B windows. The median cost added across all B windows was 0.010673% on Intel branching and 0.010294% on AMD memory. The gap widened at the expected boundary in every session. The absolute cost of the slowest eighth was conclusive on AMD memory in 6/6 sessions and remained `INCONCLUSIVE` on Intel branching in 6/6.

The scan also located a step in the slowest tenth and a single spike per process. **A gradual increase of similar total cost escaped both checks in all six Intel branching sessions.** On AMD memory the absolute check detected the gradual increase in all six sessions, while the scan flagged three. The earlier cost estimates remain important.

This is a diagnostic improvement for particular shapes of simulated delay. The primary verdict for one extra iteration stayed `INCONCLUSIVE` on both targets in every crossover session. Cyclemeter's library instrumentation and CLI verdicts are unchanged.

![Absolute costs, wider gaps and the response near the slowest eighth](spacing.png)

## Which patterns showed up?

Every cell gives two counts out of six sessions. The first counts **increases in the absolute cost of the slowest eighth**. The second counts **sessions with a wider gap** at one or more of 96 boundaries. The two checks answer different questions and can disagree. Zero detections can mean insufficient evidence.

### Crossover schedule

| Workload | Slowest eighth | Slowest tenth | Gradual ramp | One spike | Uniform |
| --- | ---: | ---: | ---: | ---: | ---: |
| Intel branching | 0/6 · 6/6 | 0/6 · 6/6 | 0/6 · 0/6 | 0/6 · 6/6 | 0/6 · 0/6 |
| AMD memory | 6/6 · 6/6 | 6/6 · 6/6 | 6/6 · 3/6 | 6/6 · 6/6 | 0/6 · 0/6 |
| Intel memory | 6/6 · 6/6 | 6/6 · 6/6 | 6/6 · 3/6 | 6/6 · 6/6 | 0/6 · 0/6 |
| AMD branching | 3/6 · 6/6 | 3/6 · 6/6 | 3/6 · 0/6 | 3/6 · 6/6 | 0/6 · 0/6 |

The actual percentages added to total B cycles in the crossover replays were as follows.

| Workload | Slowest eighth | Slowest tenth | Gradual ramp | One spike | Uniform |
| --- | ---: | ---: | ---: | ---: | ---: |
| Intel branching | 0.010673% | 0.010912% | 0.010860% | 0.010000% | 0.010000% |
| AMD memory | 0.010294% | 0.010443% | 0.010325% | 0.010000% | 0.010000% |

### Buffered schedule

| Workload | Slowest eighth | Slowest tenth | Gradual ramp | One spike | Uniform |
| --- | ---: | ---: | ---: | ---: | ---: |
| Intel branching | 0/6 · 6/6 | 0/6 · 6/6 | 0/6 · 0/6 | 0/6 · 6/6 | 0/6 · 0/6 |
| AMD memory | 6/6 · 6/6 | 6/6 · 6/6 | 6/6 · 4/6 | 6/6 · 6/6 | 0/6 · 0/6 |
| Intel memory | 5/6 · 6/6 | 5/6 · 6/6 | 5/6 · 3/6 | 5/6 · 6/6 | 0/6 · 0/6 |
| AMD branching | 3/6 · 6/6 | 3/6 · 6/6 | 3/6 · 0/6 | 3/6 · 6/6 | 0/6 · 0/6 |

### All six crossover sessions on the two targets

The absolute cost, cut 48 and interval columns refer to a simulated 0.08% increase in the slowest eighth. The interval is for the percentage change in the **spacing ratio** at that boundary. The last two columns show separate uniform shifts across all B windows using the earlier Typical estimate.

| Workload | Session | Absolute cost | Cut 48 | Low | Median | High | Typical +0.01% | Typical −0.01% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branching | 1 | INCONCLUSIVE | WIDER | 0.063580% | 0.091530% | 0.112880% | INCONCLUSIVE | INCONCLUSIVE |
| Intel branching | 2 | INCONCLUSIVE | WIDER | 0.055185% | 0.077443% | 0.106358% | INCONCLUSIVE | INCONCLUSIVE |
| Intel branching | 3 | INCONCLUSIVE | WIDER | 0.048611% | 0.075567% | 0.102219% | INCONCLUSIVE | INCONCLUSIVE |
| Intel branching | 4 | INCONCLUSIVE | WIDER | 0.042110% | 0.070087% | 0.099044% | DETECTED | INCONCLUSIVE |
| Intel branching | 5 | INCONCLUSIVE | WIDER | 0.054719% | 0.079410% | 0.104748% | INCONCLUSIVE | INCONCLUSIVE |
| Intel branching | 6 | INCONCLUSIVE | WIDER | 0.055623% | 0.091962% | 0.116644% | INCONCLUSIVE | INCONCLUSIVE |
| AMD memory | 1 | DETECTED | WIDER | 0.070826% | 0.081113% | 0.089817% | DETECTED | DETECTED |
| AMD memory | 2 | DETECTED | WIDER | 0.065507% | 0.077214% | 0.090511% | DETECTED | DETECTED |
| AMD memory | 3 | DETECTED | WIDER | 0.063023% | 0.077324% | 0.088716% | INCONCLUSIVE | INCONCLUSIVE |
| AMD memory | 4 | DETECTED | WIDER | 0.066744% | 0.079946% | 0.097193% | INCONCLUSIVE | INCONCLUSIVE |
| AMD memory | 5 | DETECTED | WIDER | 0.071188% | 0.080074% | 0.094641% | INCONCLUSIVE | INCONCLUSIVE |
| AMD memory | 6 | DETECTED | WIDER | 0.067888% | 0.083711% | 0.096127% | INCONCLUSIVE | INCONCLUSIVE |

## Uniform changes and physical controls

Sign is the original decision method. Typical is the [earlier experimental estimate](../intermittent/README.md). The ±0.01% columns use uniform replays of measured A/A. Both counts sessions that resolved both signs. Extra step and Larger control are physical measurements. The last column reports the median A/A interval width in percentage points.

### Crossover comparisons

| Workload | Estimate | +0.01% | −0.01% | Both | Extra step | Larger control | Median width (pp) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branching | Sign | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0.036807 |
| Intel branching | Typical | 1/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0.030674 |
| AMD memory | Sign | 2/6 | 1/6 | 1/6 | 0/6 | 6/6 | 0.039932 |
| AMD memory | Typical | 2/6 | 2/6 | 2/6 | 1/6 | 6/6 | 0.036165 |
| Intel memory | Sign | 5/6 | 5/6 | 4/6 | 6/6 | 6/6 | 0.015358 |
| Intel memory | Typical | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.009570 |
| AMD branching | Sign | 6/6 | 4/6 | 4/6 | 6/6 | 6/6 | 0.015777 |
| AMD branching | Typical | 3/6 | 2/6 | 2/6 | 6/6 | 6/6 | 0.025216 |

### Buffered comparisons

| Workload | Estimate | +0.01% | −0.01% | Both | Extra step | Larger control | Median width (pp) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intel branching | Sign | 1/6 | 0/6 | 0/6 | 0/6 | 6/6 | 0.037545 |
| Intel branching | Typical | 1/6 | 0/6 | 0/6 | 1/6 | 6/6 | 0.030617 |
| AMD memory | Sign | 0/6 | 2/6 | 0/6 | 0/6 | 6/6 | 0.036776 |
| AMD memory | Typical | 2/6 | 2/6 | 1/6 | 0/6 | 6/6 | 0.035956 |
| Intel memory | Sign | 5/6 | 6/6 | 5/6 | 6/6 | 6/6 | 0.014097 |
| Intel memory | Typical | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.009937 |
| AMD branching | Sign | 3/6 | 4/6 | 1/6 | 6/6 | 6/6 | 0.016188 |
| AMD branching | Typical | 3/6 | 2/6 | 2/6 | 6/6 | 6/6 | 0.024704 |

### What happened to spacing on hardware?

The pairs below again give **absolute cost increases · wider gaps**. The hardware controls change real work or processor state. They do not impose a known step at a particular rank.

**Crossover**

| Workload | Extra step | Larger control |
| --- | ---: | ---: |
| Intel branching | 0/6 · 0/6 | 6/6 · 0/6 |
| AMD memory | 0/6 · 0/6 | 6/6 · 0/6 |
| Intel memory | 0/6 · 0/6 | 6/6 · 0/6 |
| AMD branching | 0/6 · 0/6 | 6/6 · 0/6 |

**Buffered**

| Workload | Extra step | Larger control |
| --- | ---: | ---: |
| Intel branching | 0/6 · 0/6 | 6/6 · 0/6 |
| AMD memory | 0/6 · 0/6 | 6/6 · 0/6 |
| Intel memory | 0/6 · 0/6 | 6/6 · 0/6 |
| AMD branching | 0/6 · 0/6 | 6/6 · 0/6 |

## How the spacing scan works

For each eligible process we sort the usable windows on A and B independently, slowest first. The sides have the same count `n`, at most 384 each. We check 96 boundaries in the slowest quarter. For boundary `j` from 1 to 96 we set `k = ceil(n * j / 384)` and compare `min(3, k)` windows immediately on each side of the cut. For each side we divide the sum in the slower band by the sum in the faster band. The process contributes one vote per cut, `100 * (ratio_B / ratio_A - 1)`.

With 384 windows per side, cut 48 compares ranks 46–48 with ranks 49–51. If only the slowest eighth takes 0.08% more cycles, the first sum rises and the second is unchanged. The same multiplier applied to every window cancels out. In that replay we reuse the original spacing intervals so exact ties stay tied. We sum the adjacent values directly. Subtracting large running totals produced false steps on constant fractional counts in a regression test.

The two-sided sign test gives a median interval at each cut. Its 95% family correction uses `504 * 96` comparisons, covering all 384 physical and replay rows at all 96 cuts. Ties stay in the sample. The test assumes independent processes. A session contributes at most one widening report per pattern even if several adjacent cuts respond. Every cut remains in the data.

We report `WIDER` only if the primary A/A and the same cut's A/A intervals both contain zero and the trial's lower endpoint is strictly positive. Missing evidence stays `INCONCLUSIVE`. The spacing can widen if the faster band gets faster while the slower band stays put. Always check absolute costs before interpreting a warning. A uniform slowdown can leave the spacing unchanged.

## Measurements and replays

The same Release executable ran on logical CPU 3 of the Intel Core i7-7500U and CPU 2 of the AMD Ryzen 5 3600XT. Each of six sessions on each CPU ran two workloads, two [schedules](../crossover/README.md) and three physical conditions. Each condition received 18 seconds, including startup and rejected attempts. The last attempt could finish. The pilot and 20-second pauses between sessions were separate. A and B used the same thread. No additional reference passes were required.

The three physical conditions were identical work (A/A), one extra step in B (10001 instead of 10000), and a larger positive control. The control changes branch predictability or cache residency while keeping the work length fixed. RDPMC recorded user-space cycles, retired instructions, branch misses and cache misses. We never subtract an estimated cost for a miss.

The [existing eligibility rules](../intermittent/README.md#what-counts-as-evidence) still apply. Only complete quartets count, with at least three per group and 44 of 48 groups per process. A condition must meet the full budget, 90% coverage and 24 accepted processes. A corrected interval can still require more evidence. Rejected attempts count toward time and coverage. We fixed the three-window depth on older A/A captures before reading these results.

We applied each replay separately to the original eligible B cycles within **each process**. A single spike here means one spike per process. It does not model a single event in an entire session.

| Replay | Change to B |
|---|---|
| Slowest eighth | Add 0.08% to each of the slowest `ceil(n / 8)` windows. |
| Slowest tenth | Add 0.10% to each of the slowest `ceil(n / 10)` windows. |
| Gradual ramp | Increase the slowest eighth linearly from zero at its fastest member to 0.16% at its slowest. |
| One spike | Add 0.01% of all B cycles to the single most expensive B window. |
| Uniform | Add 0.01% to every B window. This is a negative control for widening. |

The first three replays target about 0.01% overall. Their exact cost depends on which windows were slow. We report the median percentage added to total B cycles per process, then the median over sessions. Replays reuse measured A/A samples and provide no additional hardware trials.

The absolute comparison sums the slowest eighth of each side and tests the per-process percentage change with the [existing signed-rank interval](../walsh/README.md#one-vote-per-process). It assumes independent, symmetric, continuous changes in log ratios. We keep the factor of 504 and withhold intervals with zero or tied absolute log changes. Both primary and slow-window A/A controls must include zero. This and the spacing scan are separate experiments with separate corrections. No combined rule changes the primary decision.

## What remains unresolved

In the [previous capture](../intermittent/README.md), Typical resolved both uniform directions in 3/6 AMD memory sessions. Here it resolved both in 2/6. The worst boundary for resolving both signs rose from 0.010750% to 0.027252%. Intel branching stayed at 0/6, with a worst boundary of 0.020020%. The absolute changes were harder to resolve than the sharp changes in shape. Different captures cannot isolate the cause of the difference. The new scan runs after capture and cannot alter the earlier estimator's output.

In a separate replay of a 0.08% delay in every eighth group, the existing phase diagnostic resolved 48/48 offsets on Intel branching and 44/48 on AMD memory in the crossover schedule. Eight offsets share each session. These results do not establish reliable detection of arbitrary changes of 0.01%.

## Verification and recovery

All 48 primary A/A intervals contained zero and all 48 larger physical controls were detected. Independent reconstruction from the raw counters matched all 36864 spacing intervals. All 4608 A/A spacing intervals included zero. One of the 384 slow-cost intervals was unavailable. In AMD branching crossover session 3 with one extra step, one of 968 processes had identical upper-eighth sums. Its zero log vote withheld the signed-rank interval. The result remains `INCONCLUSIVE`.

The 144 retained conditions ran for 18.00007 to 18.09225 seconds each. Intel accepted 24828 of 25455 process records, AMD 42802 of 43215. The minimum condition coverage was 94.71%. We verified both captures against the same native SHA-256 digest `eadf3f20928e3cf7413c77bbe563796e8076d92c9e7c4db09f30cc3b913372c1`. Local replay reproduced all 48 server decisions.

On AMD some memory processes failed the 2 MiB page check before measurement. We excluded incomplete attempts in sessions 1, 3 and 4. We retained sessions 1–3 after checking all 12 files against their original copies, then resumed at session 4. In the final three sessions, nine memory records required 28 allocation retries in total. Those nine records consumed 5.875 seconds across eight condition budgets, including the successful attempts. The longest took 2.057 seconds of its 18-second budget. We cannot separate retry time from successful execution time in these records. Even counting each failed allocation as an additional rejection, minimum AMD memory coverage was 96.59%. No page-size requirement or host setting was relaxed.

## Reproduction and data

Use the [Linux capture instructions](../paired/README.md#reproduction) with `--crossover` instead of `--paired`. Collect both verified captures in fresh `amd` and `intel` directories. Run from their parent with NumPy installed, Python assertions enabled and `repo` pointing to the checkout.

```bash
set -eu
study="$repo/benchmarks/execution-variance"
export PYTHONPATH="$repo/tools:$study"
python3 -B "$study/residency_audit.py" --crossover
python3 -B "$study/intermittent.py"
python3 -B "$study/tail_spacing.py"
python3 -B -m unittest discover -s "$study" -p test_tail_spacing.py
```

[Primary sessions](sessions.csv) · [Primary summary](summary.csv) · [Cycle totals and maxima](cycles.csv) · [Typical, total, slow and phase diagnostics](intermittent.csv) · [Absolute upper-eighth costs](slow.csv) · [Every spacing interval](spacing.csv)

Join the tables by host, workload, session and mode. The scan and slow-cost tables add a condition. In the scan, `cut` identifies the boundary and `center_pct` is the median percentage change in the spacing ratio. In the cost table, `added_pct` is the replay's contribution to total B cycles and `center_pct` describes the relative cost of the slowest eighth. Blank fields are inapplicable or unavailable. A/A rows report `CENTERED` when the required intervals contain zero.

[Allocation retries](allocations.csv) lists failed pre-measurement memory allocations for the resumed run, with the original random seed and the elapsed time charged to the final process record. The capture driver normally stops on the first page-size error. The recovery launcher wrapped `run.observe` inside the original timed section for the remaining AMD sessions. It retried only the exact memory error `page size not confirmed`, at most eight times with identical arguments, with a private 2 MiB mapping probe between attempts. The probe requests a huge page, touches its own mapping, asks Linux to collapse it and unmaps it. If it cannot confirm the page, the launcher pauses for 30 ms with exponential backoff. An elapsed-time guard can stop retries early. The benchmark independently checks its own mapping again on every attempt. All other failures remained fatal. No retry depended on an observed cycle value. Only fully completed sessions were used.
