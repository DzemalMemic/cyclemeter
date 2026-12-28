# How much can the hardest session resolve?

28 December 2026 · Six sessions on each CPU · 18 seconds per condition

**Neither target reliably resolved a 0.01% change.** On the same crossover captures, the experimental signed-rank interval was narrower in all 12 target A/A comparisons. Its widest interval shrank by **19.9% on Intel branching** and **21.4% on AMD memory** relative to the primary sign interval. On AMD memory, the number of sessions resolving both uniform replay directions rose from one to three. Intel branching remained at zero.

On hardware, the primary result for one extra iteration stayed `INCONCLUSIVE` in all six crossover sessions on each target. A diagnostic-only signal in AMD session 3 and a weaker response to delays in the slowest windows are reasons to keep the original decisions.

![Minimum shift to resolve both directions in each of the six crossover sessions](intervals.png)

We defined success before capture as six A/A intervals containing zero, six detections of each signed 0.01% replay, six detections of the larger physical control and no deterioration in either worst-session measure. We included every session and kept the buffered schedule as a separate control.

## Worst sessions

Widths are full intervals in percentage points (pp). The boundary is the smallest magnitude a uniform shift must **exceed** to clear zero in both directions. Lower values are better. S1 to S6 refer to the new run.

| Workload | Method | Median A/A width (pp) | Widest A/A (pp) | Worst boundary (%) | Median A/B width (pp) |
|---|---|---:|---:|---:|---:|
| Intel branching | Sign | 0.042123 | 0.045163 (S6) | 0.026266 (S1) | 0.039327 |
| Intel branching | Signed rank | 0.033839 | 0.036181 (S1) | 0.024825 (S1) | 0.033643 |
| AMD memory | Sign | 0.018532 | 0.022464 (S1) | 0.013702 (S1) | 0.017739 |
| AMD memory | Signed rank | 0.016113 | 0.017646 (S4) | 0.011746 (S3) | 0.014971 |

### What limited each target?

**Intel branching needs less spread.** Even the narrowest signed-rank interval was 0.032286 pp wide. To resolve both directions, the endpoints must fit between about −0.009999% and +0.010001%, a span of roughly 0.020000 pp. Simply moving the interval closer to zero cannot fix this. In session 1 the diagnostic interval ran from −0.024819% to +0.011362%. The worst boundary improved by only 5.5% despite the 19.9% reduction in maximum width.

**AMD memory needs more consistent centering.** All six diagnostic intervals were narrower than 0.020000 pp. Session 3 still extended from −0.011745% to +0.004652%, so it missed the positive replay. Session 4 missed the negative replay. The worst boundary fell by 14.3%. Sessions 2, 5 and 6 resolved both signs.

In the physical AMD memory test in session 3, the diagnostic lower bound was +0.000633%. The primary lower bound was −0.000439%, so the decision stays `INCONCLUSIVE`. One extra step need not cost exactly 0.01% in cycles.

| Target, crossover A/A | Valid processes per session | Lag-one correlation | Quantile asymmetry |
|---|---:|---:|---:|
| Intel branching | 485 to 496 | −0.039 to +0.031 | −0.031 to +0.064 |
| AMD memory | 243 to 245 | −0.098 to +0.072 | −0.020 to +0.092 |

Counts alone do not explain the hardest sessions. Intel session 1 retained 492 processes and AMD session 3 retained 243. Neither CPU showed a consistent direction of serial correlation across all six sessions. These observations do not identify a hardware cause.

### Does the earlier capture tell the same story?

Applying the same two calculations to the [previous six sessions](../crossover/README.md) lowered the worst boundary from 0.028276% to 0.021890% for Intel branching and from 0.013124% to 0.011998% for AMD memory. In that capture the signed-rank diagnostic resolved both directions in 0/6 and 2/6 sessions respectively. The new data show the same direction of improvement in the worst boundary, with different magnitudes. The two runs are kept separate.

## Detection by schedule

Counts are out of six. The first three columns of counts are offline replays of identical A/A captures. “Both” requires both directions to clear zero **in the same session**. The final two columns count physical measurements. Sign rows give the original decisions. Signed-rank rows show what the diagnostic alone would resolve.

| Workload | Schedule | Method | +0.01% | −0.01% | Both | Extra step | Larger control |
|---|---|---|---:|---:|---:|---:|---:|
| Intel branching | Crossover | Sign | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| Intel branching | Crossover | Signed rank | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| Intel branching | Buffered | Sign | 0/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| Intel branching | Buffered | Signed rank | 2/6 | 0/6 | 0/6 | 0/6 | 6/6 |
| AMD memory | Crossover | Sign | 2/6 | 5/6 | 1/6 | 0/6 | 6/6 |
| AMD memory | Crossover | Signed rank | 4/6 | 5/6 | 3/6 | 1/6 | 6/6 |
| AMD memory | Buffered | Sign | 3/6 | 3/6 | 1/6 | 0/6 | 6/6 |
| AMD memory | Buffered | Signed rank | 4/6 | 3/6 | 1/6 | 0/6 | 6/6 |
| AMD branching | Crossover | Sign | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| AMD branching | Crossover | Signed rank | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| AMD branching | Buffered | Sign | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| AMD branching | Buffered | Signed rank | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory | Crossover | Sign | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory | Crossover | Signed rank | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory | Buffered | Sign | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel memory | Buffered | Signed rank | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

## Could the estimate hide a regression?

We replayed an extra 0.08% cost on B windows in every eighth group at each of eight offsets. We also applied the same cost only to the slowest eighth of eligible B windows in each process, rounding the count up. These are response magnitudes. A detectable shift requires the interval to clear zero as well.

The phase range covers all 48 session and offset combinations for each row. For a session center moving from x to y in percent, the response is `100 * (y - x) / (100 + x)`. This compares session centers directly. The earlier [crossover report](../crossover/README.md) instead took the median of individual process responses. The untrimmed reference gives each eligible process its full added B cycles divided by its original B cycles, then takes the median across processes. All columns except the phase range show medians across six sessions. Values are percentages.

| Crossover workload | Method | Eight phases | Slowest eighth | Untrimmed tail | Extra step on hardware |
|---|---|---:|---:|---:|---:|
| Intel branching | Sign | 0.008558 to 0.012428 | 0.000671 | 0.010674 | 0.004297 |
| Intel branching | Signed rank | 0.009702 to 0.010295 | 0.000320 | 0.010674 | 0.004350 |
| AMD memory | Sign | 0.008121 to 0.011935 | 0.002121 | 0.010224 | 0.003586 |
| AMD memory | Signed rank | 0.009150 to 0.010342 | 0.001870 | 0.010224 | 0.003578 |

A robust center can absorb most of a delay that affects only slow windows. Inspect total cycles and the original slow windows before ruling out an intermittent regression. The untrimmed reference also retains noise and supplies no separate verdict.

## What changed

The [previous crossover study](../crossover/README.md) changed the order of A and B. This experiment changes how the captured process results are combined. We fixed the analysis plan before the new run and kept both the crossover and buffered schedules. We score each capture twice. The second calculation runs offline and uses no extra measurements.

Each host ran six sessions. Each session included branching and memory, both schedules and three physical conditions. Each of those 12 conditions had its own 18 seconds including process startup and rejected attempts. The last attempt runs to completion. The initial smoke test and the 20-second pauses between sessions sit outside the budget. The Ryzen 5 3600XT used logical CPU 2 and the Core i7-7500U used logical CPU 3.

A/A runs identical workloads. The small physical A/B test compares 10000 steps with 10001. This adds 0.01% **work**. Its cycle cost depends on the processor and workload. A larger positive control changes branch predictability or cache residency at equal length. RDPMC captures cycles, retired instructions, branch misses and cache misses. Misses never select or adjust votes.

### One vote per process

Each process runs 48 groups of 16 windows. A usable quartet must be complete, a group needs at least three usable quartets, and a process needs at least 44 usable groups. Each eligible process supplies one robust percentage change. Each condition needs at least 24 valid processes, 90% coverage and 18 seconds. Both methods use exactly the same eligible processes.

* **Primary.** The median and a two-sided sign-test interval use the ordered changes. The existing crossover decisions and every `INCONCLUSIVE` remain in [sessions.csv](sessions.csv).
* **Diagnostic.** For each change `v` in percent, compute `x = log1p(v / 100)`. Form the Walsh averages `(x[i] + x[j]) / 2` for all `i <= j`, including the diagonal. Their median is the Hodges–Lehmann pseudomedian on the log scale. The center and endpoints return to percent via `100 * expm1(x)`. The number of independent units used for inference remains the number of processes.

The signed-rank calculation assumes independent, continuous log changes symmetric about a common location. Asymmetry can move the pseudomedian away from the median. A narrower interval alone cannot establish greater accuracy. See the [Wilcoxon test documentation](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/wilcox.test.html) and the [signed-rank distribution](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/SignRank.html).

Both methods use a nominal 95% family confidence level and the original factor of 504. The diagnostic inverts the signed-rank distribution for `n` processes. Under the null, each rank from 1 through `n` independently enters a sum with probability one half. Choose the largest integer `k` with cumulative probability at most `1 / (40 * 504)`. The zero-based endpoints are Walsh order statistics `k` and `n * (n + 1) / 2 - 1 - k`. The computation rounds the cumulative probabilities down in units of `2^-60` and checks an upper error bound of `n` units before returning a cutoff. Comparing these two procedures is exploratory. We never choose whichever interval happens to be narrower.

The diagnostic withholds the interval for an uncertified cutoff, more than 2048 processes, invalid changes, zero log changes or tied absolute log changes. Its physical and replay flags require its own A/A interval to contain zero. A missing interval cannot produce a positive flag. The summaries require all six sessions. The two descriptive checks in [walsh.csv](walsh.csv) are the lag-one correlation of accepted log votes and quantile asymmetry `(q90 + q10 - 2 * q50) / (q90 - q10)`. Small values establish neither independence nor symmetry. They never alter eligibility.

### Reading the boundary

We replay a uniform change by multiplying every A/A ratio by 1.0001 or 0.9999. With A/A endpoints L and H in percent spanning zero, the positive replay must move L strictly above zero and the negative replay must move H strictly below zero. The absolute shift needed to resolve **both** directions must exceed

```text
max(-100 * L / (100 + L), 100 * H / (100 + H))
```

A wide interval or an interval displaced from zero can give a high boundary. The widest interval and the highest boundary can occur in different sessions. The boundary describes these observations and gives no guarantee for a future run.

## Verification

Both background services completed all six sessions with no CPU quota throttling. The AMD run retained 46837 of 46837 process attempts and the Intel run retained 24714 of 25445. Coverage was at least 94.89% in every condition. The 144 timed conditions lasted between 18.00001 and 18.09091 seconds each.

We verified both capture manifests and the identical Release executable on the two hosts. Its SHA-256 was `eadf3f20928e3cf7413c77bbe563796e8076d92c9e7c4db09f30cc3b913372c1`. Replaying the raw counters reproduced each valid vote within 0.000000001 percentage points and matched every server decision.

Both procedures produced all 144 intervals. All 48 A/A intervals per method contained zero and all 48 larger controls per method cleared zero. An independent integer subset-count calculation checked the signed-rank cutoffs for all 45 observed process counts. A separate full sort verified the 144 diagnostic intervals, and sums of signed ranks reproduced the results of all 96 directional replays.

## Reproduce the audit

Use the [Linux build and capture procedure](../paired/README.md#reproduction) with `--crossover` in place of `--paired` in the capture and audit commands. Keep a fresh output directory on each host. With both captures under `amd/` and `intel/`, set `repo` to the checkout and run from the directory containing both captures. Use Python with NumPy and assertions enabled.

```bash
set -eu
study="$repo/benchmarks/execution-variance"
export PYTHONPATH="$repo/tools:$study"
python3 -B "$study/residency_audit.py" --crossover
python3 -B "$study/walsh.py"
python3 -B -m unittest discover -s "$study" -p test_walsh.py
```

Both scripts verify the capture manifests, elapsed budgets, process scores, rejection masks and recorded decisions. The first writes the primary [sessions](sessions.csv) and [summary](summary.csv). The second writes the [signed-rank diagnostic](walsh.csv). Join rows by host, workload, session and mode. In the diagnostic file, `aa_*`, `ab_*` and `positive_*` interval columns belong to the signed-rank calculation. The `sign_limit_pct` and `walsh_limit_pct` columns give the two retrospective boundaries. Boolean `walsh_*` flags describe the diagnostic only. The CLI and library defaults are unchanged.
