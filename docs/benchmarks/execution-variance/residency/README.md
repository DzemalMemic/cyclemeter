# Branch prediction and memory access after warm-up

28 December 2026 · AMD Ryzen 5 3600XT (ASUS, CPU 2) and Intel Core i7-7500U (ThinkPad, CPU 3) · Linux x86-64

**Keep the current default.** Buffering improved detection of one extra branch iteration from 1/6 to 5/6 on Intel and from 0/6 to 5/6 on AMD. It did not improve detection of an exact +0.01% cycle shift on either branch test. Intel branching still missed that shift in every session. On AMD memory the narrower A/A interval did not increase positive detections.

These are experiments in the standalone measurement driver. The public Cyclemeter runtime, auto-pilot, CI and decision thresholds are unchanged.

![Adjusted A/A intervals for every session and the target band](intervals.png)

## Results

Each entry counts sessions out of six. The first two columns replay an exact shift on captured A/A data. The next two report real hardware changes. Unresolved positive tests remain `INCONCLUSIVE`. The last two columns are median full interval widths in percentage points.

| CPU and workload | Variant | +0.01% | −0.01% | Extra step | Larger control | A/A centered | A/A width (pp) | A/B width (pp) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Intel branch | control | 0/6 | 0/6 | 1/6 | 6/6 | 6/6 | 0.03895 | 0.03821 |
| Intel branch | late | 0/6 | 0/6 | 1/6 | 6/6 | 6/6 | 0.04219 | 0.03926 |
| Intel branch | buffered | 0/6 | 0/6 | 5/6 | 6/6 | 6/6 | 0.03983 | 0.03624 |
| Intel memory | control | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01397 | 0.01355 |
| Intel memory | late | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 0.01323 | 0.01472 |
| Intel memory | buffered | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 0.01429 | 0.01404 |
| AMD branch | control | 6/6 | 6/6 | 0/6 | 6/6 | 6/6 | 0.01225 | 0.01594 |
| AMD branch | late | 6/6 | 6/6 | 0/6 | 6/6 | 6/6 | 0.01107 | 0.01498 |
| AMD branch | buffered | 6/6 | 6/6 | 5/6 | 6/6 | 6/6 | 0.01216 | 0.01287 |
| AMD memory | control | 3/6 | 2/6 | 0/6 | 6/6 | 6/6 | 0.02055 | 0.01819 |
| AMD memory | late | 4/6 | 2/6 | 0/6 | 6/6 | 6/6 | 0.01984 | 0.02118 |
| AMD memory | buffered | 3/6 | 4/6 | 0/6 | 6/6 | 6/6 | 0.01851 | 0.01745 |

### Why the physical and replay results differ

- **Intel branching.** The buffered extra step cost a median +0.02138% in cycles, compared with +0.01986% in control. Its A/B interval narrowed by 5.2%, while the A/A interval widened by 2.3%. The median branch miss count stayed at 4880 per window. The data do not establish improved predictor accuracy.
- **AMD branching.** The extra step added about six retired instructions in both variants. The median session difference in mean branch misses (B minus A) moved from −1.01 to +0.07 per window. The measured cycle change flipped from −0.02139% to +0.00960%. A change in the physical effect can change detection counts even with similar A/A precision.
- **AMD memory.** Buffering reduced the median A/A width by 9.9% and the A/B width by 4.1%. Negative replay detections rose from 2/6 to 4/6. The measured extra step cost a median +0.00325% with buffering and remained unresolved in all six sessions.
- **Intel memory.** Control detected both signs in 6/6 sessions. Buffering reduced median paired noise slightly but missed one negative replay. A/B width increased by 3.6%.

Across the four workload and CPU combinations, control and buffered each detected 15/24 exact positive shifts. Late warm-up alone detected 16/24. Six sessions per combination provide limited evidence for small differences in hit counts. Selecting a variant on the same data would require a fresh confirmation run.

## Hardware diagnostics

| CPU and workload | Variant | Paired noise (%) | Cycle span (%) | Branch misses | Cache misses | A/B processes |
|---|---|---:|---:|---:|---:|---:|
| Intel branch | control | 1.4685 | 7.337 | 4880.0 | 0.0 | 492.0 |
| Intel branch | late | 1.4711 | 7.310 | 4880.0 | 0.0 | 492.0 |
| Intel branch | buffered | 1.4707 | 7.339 | 4880.0 | 0.0 | 491.5 |
| Intel memory | control | 0.3746 | 2.827 | 2.0 | 12.0 | 202.0 |
| Intel memory | late | 0.3691 | 2.859 | 2.0 | 2.0 | 202.0 |
| Intel memory | buffered | 0.3688 | 2.821 | 2.0 | 0.5 | 202.0 |
| AMD branch | control | 0.6455 | 12.420 | 1758.0 | 0.0 | 1057.0 |
| AMD branch | late | 0.6292 | 12.156 | 1751.0 | 0.0 | 1060.0 |
| AMD branch | buffered | 0.6247 | 12.161 | 1755.5 | 0.0 | 1057.5 |
| AMD memory | control | 0.6946 | 2.617 | 3.0 | 10544.0 | 245.0 |
| AMD memory | late | 0.6940 | 2.590 | 3.0 | 10543.5 | 245.0 |
| AMD memory | buffered | 0.6865 | 2.572 | 3.0 | 10544.5 | 245.0 |

Miss counts are medians per A/A window, summarized across sessions. Compare them within the same host and workload. The two processors can map generic events differently. Buffered windows recorded three additional retired instructions on both processors, from 60199 to 60202 for branching and 50200 to 50203 for memory. The workload function is shared. The compiled measurement paths differ, so buffering cannot be treated as a zero-cost change.

### Does warm-up affect only the beginning?

The [startup diagnostic](startup.csv) compares group 1 with groups 2–48 on eligible A/A processes with a valid first group. Within each process it takes the median absolute log ratio of nonoverlapping adjacent pairs, then the median across processes, converts to a percentage and reports the median of six sessions. Signed B/A changes are recorded separately. The primary estimates keep every eligible group.

| CPU and workload | First group, control → buffered | Remaining groups, control → buffered |
|---|---:|---:|
| Intel branch | 1.4700% → 1.3989% | 1.3559% → 1.3328% |
| Intel memory | 0.7114% → 0.4583% | 0.3424% → 0.3542% |
| AMD branch | 1.4924% → 0.9203% | 0.6214% → 0.6051% |
| AMD memory | 0.9658% → 0.7965% | 0.6918% → 0.6887% |

The largest reductions occur in the first group. On Intel memory the later groups became slightly noisier. The startup statistic weights processes equally, while the paired-noise column above pools all eligible pairs in each session.

## What changed

The three variants share one executable. Each process measures A and B on the same logical CPU. All variants use the same input, A/B schedule generator, 48 warm-up calls and estimator.

- **control** warms the workload before setting up measurement.
- **late** moves that warm-up after counter initialization, schedule generation and switch-ring allocation. The memory warm-up also walks the entire 2 MiB chain once, as in control.
- **buffered** keeps the late warm-up and saves 16 raw samples in a 64-byte-aligned array local to the measuring thread. It validates each sample after the group and zeros any span rejected by the switch guard. The buffer never spans groups. There is no new writer thread or extra reference pass.

Both changes aim to reduce interference between the harness and the workload. Neither sets CPU predictor state directly. The branch test executes a real conditional on a fixed sequence of pseudo-random flags. The memory test follows a shuffled cycle of 32768 cache-line-sized nodes in a verified 2 MiB anonymous huge page.

## How to read the results

Each machine runs six sessions. The workloads alternate order between sessions. Within each workload the driver shuffles the active conditions on each pass and shares a schedule seed within each case. Each variant receives 18 seconds separately for A/A, the physical extra step and the larger positive control. Process startup, warm-up and discarded attempts consume the budget. The last attempt finishes even if it crosses 18 seconds. The startup smoke test and the 20-second gaps between sessions are separate.

- **A/A** runs 10000 steps on each side. The interval must include zero for the session to count as a detection on any test.
- **±0.01%** scales each valid A/A process ratio by 1.0001 or 0.9999 offline. A detection requires the entire shifted interval to lie on the expected side of zero. Both signs use the same A/A observations.
- **Extra step** runs 10000 steps against 10001 on hardware. That changes the amount of work by 0.01%. Its cycle cost can differ.
- **Larger control** keeps both lengths at 10000. For branching, A alternates the first 512 flags and B uses the original flags. For memory, the driver flushes 64 selected cache lines before B. These perturbations happen outside the timed region. Both physical tests require a strictly positive lower bound.

The driver reads cycles, retired instructions, branch misses and cache misses via RDPMC. A switch rejects 16 windows on the branch workload or four on memory. Only complete quartets count. A group needs three valid quartets out of four, and an independent process needs 44 eligible groups out of 48 to contribute one estimate. A session requires at least 24 valid process estimates, 90% coverage and the full budget. The process score uses the existing robust estimator of adjacent log ratios. The scorer uses the branch coefficients and scale 0.015 on both CPUs for branching, and the memory coefficients and scale 0.003 on both CPUs for memory. No fit used these sessions. The two-sided sign-test interval for the median retains the 95% family confidence level and Bonferroni adjustment for 504 comparisons. Unresolved comparisons stay `INCONCLUSIVE`. Miss counts are diagnostic only. The analysis never removes cycles because of a predictor or cache miss.

The [session table](sessions.csv) retains all bounds, decisions, durations, counts and hardware diagnostics. The [summary](summary.csv) gives counts out of six and medians across sessions. Widths are full interval widths in percentage points. Paired noise is the median absolute log difference between adjacent valid windows converted to a percentage. The cycle span is (p90 − p10) divided by the median, in percent.

## Verification and reproduction

Both services completed successfully with identical native binaries (SHA-256 `30fbfc84c1bf8385371ade5bea2c9560a3d50e840291a72c135f15678b31830a`). All 216 conditions ran for 18.000–18.089 seconds after rounding. There were 70516 valid process estimates in 70517 attempts on AMD and 37446 in 38403 on Intel. Minimum coverage across conditions was 94.70%. Neither service reported CPU quota throttling.

All 72 A/A intervals included zero. All 72 larger regressions were detected. Offline reconstruction verified the stored decisions, with a maximum absolute difference below 0.000000001 percentage points for individual process estimates. The switch test on each host observed all 32 voluntary sleeps and 50 forced preemptions.

The driver uses the local changes on base `df853a9cce7f9c961d0f4bd2e7b53c970e6a3111`. From the repository root, build the Release static library and compile the driver with `g++ -std=c++17 -O3 -DNDEBUG -Iinclude -Isrc -Ibenchmarks/adaptive benchmarks/execution-variance/native.cpp build/libcyclemeter.a -pthread -o native`. Place `native`, `residency.py`, `run.py`, `experiment.py`, `state_study.py` and `tools/compare_reports.py` together in an empty directory on each host. Select a CPU with working per-thread RDPMC and switch tracking. Run `CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$cpu" python3 -BSu residency.py` once per host. The runner creates new session files exclusively. Save a successful service exit code in `series.status` and generate the session manifest from each output directory with `sha256sum {memory,branch}/session-*.json{,l} >results.sha256` in Bash. For offline verification place the host directories under `amd/` and `intel/`, put `tools` and `benchmarks/execution-variance` on `PYTHONPATH`, then run `residency_audit.py` with NumPy and assertions enabled from their parent directory.
