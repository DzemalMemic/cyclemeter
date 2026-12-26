# Cyclemeter experiments on small changes in cycle counts

[Current study and decision](../README.md) · [Current six-session report](../results/variance.html)

## What counts as an improvement?

The question is whether an 18-second comparison of the same two paths can detect a small cycle increase while keeping false alarms low. A narrower interval helps only if the estimator still responds to real extra work. We tracked three different outcomes.

* **Precision** uses the median full width of the corrected physical A/B cycle interval in percentage points (pp). Smaller is better. A width of 0.020 pp centered exactly on +0.010% would still touch zero.
* **Sensitivity** counts the sessions that detected a uniform +0.01% shift injected into captured A/A ratios. Each unshifted interval must include zero. The sign test then needs a strictly positive shifted lower bound.
* **Physical detection** counts sessions with evidence that B took more cycles when we changed its work. An additional iteration is an exact change in loop count. Its cycle cost is unknown. Larger equal-step controls and intermittent injections check for missed regressions of other kinds.

Each row below uses the control collected in that study. Arrows go from control to candidate. Signed changes are relative changes in width, computed before rounding. The two columns refer to different workloads and processors. Do not add savings across rows or rank the processors. These are experimental harness changes. An earlier trial can inform a later design without becoming a library default.

| Within-study comparison | Intel branching, pp | AMD memory, pp |
|---|---:|---:|
| [Quartet to adjacent pairs, replay](adjacent.csv) | 0.06881 → 0.04603 (-33.1%) | 0.05554 → 0.04023 (-27.6%) |
| [Per-window check to primed group](locality.csv) | 0.04395 → 0.04302 (-2.1%) | 0.04799 → 0.04793 (-0.1%) |
| [Adjacent to conditioned](state.csv) | 0.04825 → 0.07180 (+48.8%) | 0.04776 → 0.08589 (+79.8%) |
| [Adjacent to robust](residual.csv) | 0.04393 → 0.03646 (-17.0%) | 0.04360 → 0.04241 (-2.7%) |
| [Layout to extended groups / aligned to huge page](residual.csv) | 0.03503 → 0.03635 (+3.8%) | 0.04209 → 0.03677 (-12.6%) |
| [Empty call to pilot-selected sequence](preparation.csv) | 0.02900 → 0.03022 (+4.2%) | 0.02105 → 0.02331 (+10.8%) |
| [Calibrated score to local correction](local.csv) | 0.02844 → 0.02853 (+0.3%) | 0.02263 → 0.02057 (-9.1%) |
| [Two to four events](events.csv) | 0.03967 → 0.03934 (-0.8%) | 0.02339 → 0.02111 (-9.7%) |
| [Four events to miss adjustment, replay](events.csv) | 0.03934 → 0.03566 (-9.4%) | 0.02111 → 0.02053 (-2.8%) |
| [Mirrored to straight alternation](order.csv) | 0.04069 → 0.03828 (-5.9%) | 0.02053 → 0.02246 (+9.4%) |
| [Separate to shared usage checks](shared.csv) | 0.03882 → 0.04068 (+4.8%) | 0.02378 → 0.01948 (-18.1%) |
| [Usage checks to perf reads](counter.csv) | 0.04139 → 0.04290 (+3.6%) | 0.02264 → 0.02648 (+16.9%) |
| [Usage checks to perf ring](ring.csv) | 0.04196 → 0.04139 (-1.4%) | 0.02152 → 0.01856 (-13.7%) |

## 1. Pair adjacent calls

The original one-call experiment formed a ratio of B and A sums in each complete ABBA or BAAB quartet, took a median across quartets in the group and then took a median across groups. The adjacent replay instead oriented each of the two non-overlapping adjacent pairs as log(B/A) and took the median over those contrasts. Near neighbours can share slow changes in CPU state. Only complete quartets in eligible groups contributed. The process still cast a single vote.

Reusing the same captures held hardware noise constant. It reduced the interval width on both workloads. Intel stayed at 0/6 exact detections and AMD moved from 0/6 to 1/6. There was no increase in independent samples. [Replay data](adjacent.csv)

## 2. Vary the scheduling bracket and warm-up

Checking thread switches once per 16 windows or once per quartet changes how many windows must be discarded after a switch. A separate primed variant ran a 10000-step warm-up per group and charged it to the budget. Intel widths were 0.04395 pp with adjacent pairs, 0.04547 with group checks, 0.04603 with quartet checks and 0.04302 with priming. AMD widths were 0.04799, 0.05023, 0.05759 and 0.04793 pp. Priming left fewer usable votes on both hosts and produced only 0/6 and 1/6 exact hits. [Locality data including adaptive windows](locality.csv)

## 3. Test whether references pay for themselves

Conditioning added a 10000-step reference before each measured window. Matching used the reference cycles to sort A and B separately within each group, preserving distinct AB and BA pools. The allocator compared the three strategies using ten shuffled A/A attempts each. It required nine valid attempts and minimized the 75th percentile of absolute log changes times the square root of seconds per valid attempt. The pilot used part of the 18 seconds.

The median number of usable physical A/B votes fell from 534 to 300 on Intel and 204.5 to 109.5 on AMD with conditioning. Matching gave 294.5 and 109. Allocating the budget recovered some votes, but the respective widths of 0.05053 and 0.06010 pp remained above the adjacent controls. All four strategies recorded 0/6 exact hits on both workloads. Later trials omitted these reference passes. [State study](state.csv)

## 4. Reduce sensitivity to isolated delays

The first robust estimator used every neighbouring opposite-label contrast in eligible complete quartets within a group. Starting at the median log ratio, five weighted mean updates used a symmetric weight of `1 / (1 + ((x − center) / 0.015)²)`. A large residual receives less weight regardless of its sign. This can reduce the influence of a rare real slowdown, which motivates the intermittent controls below.

Intel improved from 1/6 to 5/6 at a replayed +0.02%, while +0.01% remained at 0/6. Changing layout gave 0.03503 pp. Extending to 192 groups gave 0.03635 pp with only 143.5 median votes. On AMD, keeping the allocation aligned and verifying 2 MiB huge-page backing raised usable votes from 205.5 to 239.5 versus ordinary pages. The +0.02% replay count fell from 4/6 to 3/6 despite a tighter interval. [Residual and memory variants](residual.csv)

## 5. Control recent instruction history and local drift

A separate [A/A pilot](preparation-pilot.csv) compared a loop, three jump sequences and a dependent chain of additions against an empty preparation call. It selected 1024 dependent additions on Intel and a 128-iteration loop on AMD. In [six fresh sessions](preparation.csv), the Intel replay stayed at 1/6 and AMD fell from 4/6 to 3/6. Both physical intervals widened. That trial used two hardware counters and explicit scheduler calls. The current trial measures a different sequence with four counters and a switch ring.

A second prototype adjusted centered log counts using opposite-label contrasts separated by 1, 2, 3, 4, 6 or 12 slots. Weights were fitted to earlier A/A sessions 1–3 and frozen before collection. The correction was capped at one quarter of the control scale. Compared with the calibrated score, [local correction](local.csv) reduced exact hits from 1 to 0 on Intel and 4 to 3 on AMD. AMD detected the extra physical iteration twice versus zero for its control. The present study uses the earlier calibrated score without this local correction.

## 6. Check whether miss counters explain noise

For each process, we correlated differences in cycles and misses across non-overlapping adjacent B−A pairs. Constant series have no defined correlation. The median across processes and then sessions gave the following [A/A Pearson coefficients](correlations.csv).

| Workload | Cycles vs branch misses | Cycles vs cache misses | Branch vs cache misses |
|---|---:|---:|---:|
| Intel branching | 0.238 | 0.032 | 0.006 |
| AMD memory | 0.179 | 0.759 | 0.246 |

The stronger association on AMD motivated an offline correction. It centered and clipped miss differences, fitted a ridge model on separate A/A pilot data and capped the correction. A restricted version kept one miss counter per host and penalized responses to intermittent pilot changes. The [same four-event samples](events.csv) were rescored offline. Two-event captures were separate timed runs. Neither adjustment improved the +0.01% hit counts over the four-event reference.

The risk shows up in a [stress replay](events-stress.csv). In group 0 of each eight-group block we added 0.08% to B and 100 extra branch misses on Intel or 225 extra cache misses on AMD. The table gives the median response across six sessions for the rows with `every=8`, `amount=1`, `phase=0` and `cost=True`.

| Workload | Original | Miss adjustment | Restricted |
|---|---:|---:|---:|
| Intel branching | +0.00979% | +0.00117% | +0.01013% |
| AMD memory | +0.00956% | +0.02032% | +0.00937% |

The primary adjustment hid about 88% of the Intel response and more than doubled the AMD response. Miss counters therefore remain diagnostics. A change in misses may be the cause of a real slowdown.

## 7. Change acquisition order

The control reversed the starting label after eight slots. Straight alternation produced 15 eligible neighbouring contrasts instead of 14 per complete group. It also paired opposite schedules across consecutive groups, precomputed iteration counts and postponed validation to group end. A separate pilot ran 160 A/A attempts per candidate and host. The alternative bracket lengths were pilot candidates. The [six timed sessions](order.csv) compared straight ordering and control with the same bracket length on each host.

Intel physical detections fell from 5/6 to 2/6 even though the interval narrowed. AMD replay detections moved from 2/6 to 3/6 while physical detections stayed at zero. These changes cannot be assigned to one of the bundled optimizations. The following studies kept mirrored alternation and immediate validation.

## 8. Remove system calls from the measured sequence

* **Shared snapshots.** The original checks called `getrusage(RUSAGE_THREAD)` on both sides of each bracket. A shared snapshot at each group boundary reduced calls from 96 on Intel and 384 on AMD to 49. The next group inherited a switch in the gap. On AMD rejection also became coarser, from four to 16 windows. AMD exact detections fell from 3/6 to 2/6. [Boundary experiment](shared.csv)
* **Software counter.** A per-thread `PERF_COUNT_SW_CONTEXT_SWITCHES` event counted switches. Replacing each usage call with a read of the aggregate kept the same 96 or 384 boundary calls. AMD physical hits fell from 3/6 to 1/6. Intel rose from 0/6 to 1/6. Both median widths increased. [Counter experiment](counter.csv)
* **Asynchronous publication.** The kernel wrote switch records to a private per-thread mapping. The measuring thread took 96 or 384 snapshots of the published head without a syscall at either boundary. A single aggregate read after capture checked the records. AMD narrowed its physical interval from 0.02152 to 0.01856 pp, but exact positive hits fell from 4/6 to 3/6. Intel recorded 0/6 for both. All larger positive controls in these three studies were detected. [Ring experiment](ring.csv)

The ring removed boundary system calls while preserving the original rejection granularity. It became the common baseline for the [new experiment](../README.md). Historical files here contain summaries. The accompanying raw archive covers only the new experiment.
