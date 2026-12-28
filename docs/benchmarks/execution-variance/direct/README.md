# Direct calls and sensitivity to small changes

28 December 2026 · Six sessions per CPU · 18 seconds per condition

**Removing the dispatcher saved instructions, but neither target reached reliable ±0.01% detection.** On Intel branching, the direct variant retired 23 fewer instructions per window and detected neither direction in any session. On AMD memory it retired 25 fewer instructions and detected fewer changes than the buffered comparison. We kept both paths in the experimental driver and left the runtime and CLI unchanged.

![Six adjusted A/A intervals for each variant on Intel and AMD](intervals.png)

## Detection and precision

Each detection count is out of six. The two exact shifts are replays of A/A measurements. Extra step and larger control are separate hardware runs. Every unresolved change remains `INCONCLUSIVE`. Widths are medians of full intervals in percentage points (pp).

| CPU and workload | Variant | +0.01% | −0.01% | Extra step | Larger control | A/A centered | A/A width (pp) | A/B width (pp) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Intel branch | buffered | 0/6 | 0/6 | 0/6 | 6/6 | 6/6 | 0.04234 | 0.04067 |
| Intel branch | direct | 0/6 | 0/6 | 1/6 | 6/6 | 6/6 | 0.04266 | 0.04005 |
| Intel memory | buffered | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01437 | 0.01384 |
| Intel memory | direct | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01363 | 0.01457 |
| AMD branch | buffered | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01106 | 0.01426 |
| AMD branch | direct | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01157 | 0.01609 |
| AMD memory | buffered | 3/6 | 4/6 | 0/6 | 6/6 | 6/6 | 0.01842 | 0.01893 |
| AMD memory | direct | 1/6 | 2/6 | 0/6 | 6/6 | 6/6 | 0.02085 | 0.01985 |

### What limits precision?

| CPU and workload | Median A/A instructions, buffered → direct | Median A/A cycles, buffered → direct | Typical absolute difference in cycles between direct A/A neighbors | 0.01% of the direct median |
|---|---:|---:|---:|---:|
| Intel branch | 60202 → 60179 | 131766 → 131750.5 | 1933.5 | 13.2 |
| AMD memory | 50203 → 50178 | 365186 → 365156.5 | 2579.5 | 36.5 |

Each figure is a median of six session medians. The neighboring differences use complete nonoverlapping pairs. They show the scale of single-pair variation. The decision uses the process-level interval after aggregation. Subtracting the two cycle medians does not establish a speedup.

- On Intel branching the median absolute difference stayed at 44 branch misses per pair. The correlation of signed differences was 0.217 with direct calls. Subtracting an assumed cost per miss could mask real changes in the workload.
- On AMD memory the direct A/A interval widened by 13.1% and the physical A/B interval by 4.9%. The extra step increased the median cycle estimate by 0.00513%. A 0.01% increase in iterations is not a calibrated 0.01% slowdown.
- The smallest uniform shifts clearing zero in both directions across all six direct sessions would have to exceed approximately 0.03377% for Intel branching and 0.01332% for AMD memory. For an A/A interval [L, H] in percent, take the maximum of −100L/(100+L) and 100H/(100+H) across sessions. These retrospective boundaries do not predict future performance.

The next table reports median miss differences, Pearson correlation of signed B minus A differences, and the physical changes in cycles and misses. The phase range spans all eight phase offsets across six sessions for a simulated 0.08% delay on every eighth group of B windows. Adding 100 misses to the same windows left the cycles-only response unchanged.

| CPU and workload | Variant | Median absolute miss difference | Correlation | Extra step, cycles (%) | Extra step, miss difference | Positive control, cycles (%) | Phase range (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| Intel branch | buffered | 44.0 | 0.216 | 0.01263 | 0.344 | 4.032 | 0.00952 to 0.01020 |
| Intel branch | direct | 44.0 | 0.217 | 0.01471 | 0.576 | 3.999 | 0.00962 to 0.01025 |
| Intel memory | buffered | 1.0 | 0.153 | 0.01184 | -0.000 | 4.496 | 0.00878 to 0.01006 |
| Intel memory | direct | 0.0 | 0.077 | 0.01128 | -0.004 | 4.488 | 0.00886 to 0.01059 |
| AMD branch | buffered | 18.0 | 0.554 | 0.03773 | 0.988 | 7.149 | 0.00960 to 0.01042 |
| AMD branch | direct | 17.0 | 0.549 | 0.03102 | 0.762 | 7.060 | 0.00952 to 0.01037 |
| AMD memory | buffered | 0.0 | 0.188 | 0.00366 | 0.002 | 6.168 | 0.00926 to 0.01033 |
| AMD memory | direct | 0.0 | 0.190 | 0.00513 | 0.001 | 6.165 | 0.00929 to 0.01062 |

## What changed in the measured window

The buffered arm calls `work_window`, which selects the workload and loops once. The direct arm chooses the branch or memory capture function before entering the 48 groups. Inside the counters it makes one direct call to the same compiled workload method. The Release disassembly confirmed that both paths reached the same two method addresses. Both arms use the original warm-up and validate the samples after each 16-window group. This changes the benchmark harness only. Arithmetic is outside this experiment.

As in the [previous study](../paired/README.md#design), the same thread runs A and B in mirrored order. Cyclemeter reads cycles, retired instructions, branch misses and cache misses via RDPMC. Each complete quartet survives or fails together. A context switch rejects 16 branch windows or four memory windows. At least three complete quartets qualify a group, and at least 44 of 48 groups qualify a process for one vote. Neither miss counter selects samples or corrects cycles.

Each host ran six sessions. Each arm on each workload received **18 seconds separately** for A/A, a physical extra step and a larger physical control. The driver counts startup, warm-up and rejected attempts, finishes the last attempt and retains every session. The smoke test and 20-second pauses between sessions are separate. Both variants share the same pass seed within a case.

The adjusted 95% median interval still uses the sign test and the original Bonferroni factor of 504. A decision requires the full time budget, at least 24 votes, at least 90% process coverage and an A/A interval containing zero. Insufficient evidence stays `INCONCLUSIVE`.

The two signed replays scale the measured A/A ratios by 1.0001 or 0.9999. The physical extra step takes the run from 10000 to 10001 iterations. That changes the amount of work by 0.01% and can produce a different change in cycles. The larger control keeps both lengths at 10000 and changes branch predictability or cache residency. The success target was six detections in each replay direction, six A/A intervals including zero and six larger controls detected for each workload and host.

## Would lower percentiles help?

We chose a secondary estimate using earlier buffered A/A data before inspecting the new captures. For each direct process, take the mean of the B minus A differences at integer percentiles of log cycles, P5 through P45 for branching and P5 through P20 for memory. Use linear interpolation and eligible windows only. Average this gap with the original log vote, then convert back to percent. This is an offline diagnostic. Its analysis time is outside the measurement budget. It retains rejected processes in the coverage denominator and leaves the stored decisions untouched.

For the slowest-eighth test, add 0.08% to the slowest eighth of eligible B windows per process, rounding the number of windows up. The last two columns show the median response over six session medians of process changes. These numbers measure response magnitude, not detection probability.

| CPU and workload | +0.01% | −0.01% | Extra step | Larger control | A/A centered | A/A width (pp) | A/B width (pp) | Slowest eighth, direct (%) | Slowest eighth, blend (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Intel branch | 1/6 | 0/6 | 0/6 | 6/6 | 6/6 | 0.038564 | 0.039513 | 0.000311 | 0.000155 |
| Intel memory | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.009967 | 0.009238 | 0.002003 | 0.001001 |
| AMD branch | 5/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.014078 | 0.018370 | 0.002700 | 0.001350 |
| AMD memory | 3/6 | 3/6 | 0/6 | 6/6 | 6/6 | 0.019925 | 0.021847 | 0.001635 | 0.000818 |

On Intel branching this narrowed the median A/A interval from 0.04266 to 0.03856 pp but resolved only one positive replay and no negative replays. On AMD memory both replay counts reached 3/6 while the physical A/B interval widened. On AMD branching the blend missed a positive replay that both live methods resolved.

The blend roughly halved the already small response to slowest-eighth delays on every workload. Those delays leave the lower percentiles unchanged, so only half the log estimate responds. For a delay in every eighth group instead, Intel memory retained 0.00736% to 0.00864% with the blend versus 0.00886% to 0.01059% with the direct vote over 48 session and phase combinations. **Keep this diagnostic out of the decision path.** Check the latency distribution separately when stalls are a concern.

## Verification

Both services finished all six sessions. We checked all 144 timed conditions, including 46981 eligible AMD processes out of 46981 and 24813 eligible Intel processes out of 25524. Durations ranged from 18.00066 to 18.09065 seconds, with minimum coverage of 94.48%. No CPU quota throttling was recorded. All 48 A/A intervals contained zero and all 48 larger controls were detected. The independent Python replay reproduced the native votes within 0.000000001 percentage points and matched all server decisions.

A fresh Release build reproduced the measured binary byte for byte. Its SHA-256 was `db1cd1751d08e6e747c2114f7e5426f93421ed07d3534522ed467ad23566a57b`. Exact binary identity depends on the build environment.

## Reproduce the comparison

Use the [Linux x86-64 build and capture procedure](../paired/README.md#reproduction) with a fresh output directory and replace `--paired` with `--direct` on **both** commands. The selection applies only to the experimental benchmark. The public Cyclemeter CLI and library defaults are unchanged. The study used logical CPU 2 on the Ryzen 5 3600XT and CPU 3 on the Core i7-7500U. The same Release executable ran on both hosts.

With the two complete captures under `amd/` and `intel/`, run the following from their parent directory. Set `repo` to the absolute path of this checkout. Python needs NumPy and assertions enabled.

```bash
set -eu
study="$repo/benchmarks/execution-variance"
export PYTHONPATH="$repo/tools:$study"
python3 -B "$study/residency_audit.py" --direct
python3 -B "$study/rank_replay.py"
```

The first command validates both manifests, the randomized order, masks, elapsed budgets, votes and stored decisions before producing [sessions.csv](sessions.csv) and [summary.csv](summary.csv). The second generates [rank-replay.csv](rank-replay.csv) for offline diagnosis. It has no bearing on the original decisions.
