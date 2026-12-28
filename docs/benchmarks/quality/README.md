# Cyclemeter measurement quality

[Technical guide](../../measurement-guide.md) · [Adaptive protocol](../adaptive-windows/README.md) · [Earlier comparison with five other tools](../adaptive-windows/six-tools/README.md)

## Six-session results

The two-event capture stage was faster in all six paired sessions on each CPU.
The complete empty scope was slower in six sessions on AMD and five on Intel.
Neither build reached 80 ns. Report the full pair when estimating application overhead.

| Metric | Ryzen before | Ryzen after | i7 before | i7 after |
| --- | ---: | ---: | ---: | ---: |
| Capture, ns | 91.52 | 86.70 | 128.70 | 125.41 |
| Empty BEGIN/END, ns | 113.35 | 113.74 | 165.76 | 167.51 |
| Average sampled tick, ns | 48.59 | 47.06 | 63.18 | 63.13 |
| Sampled tick p99.9, ns | 190 | 190 | 306 | 288.75 |
| Sampled tick p99.99, ns | 230 | 230 | 531.25 | 531 |
| Median QuickSort, µs | 487.31 | 486.74 | 645.29 | 645.93 |
| Median cycles per sort | 2067273 | 2065262 | 2238852 | 2241841 |
| Median retired instructions per sort | 1258451 | 1258451 | 1258452 | 1258452 |
| Relative MAD of process cycle medians | 0.310% | 0.332% | 0.833% | 0.861% |

![Costs and tail latency](cost.png)

Sampling here means that the recorder selects roughly one in 100 calls. The tick percentiles in this table cover **all** timed calls, including those skipped by the recorder. The [tick driver](../../../benchmarks/adaptive/leaf.cpp) sorts 500,000 durations. Ranks 499,500 and 499,950 give p99.9 and p99.99 respectively. Its separate `observed` list contains selected calls only.

The default deferred recorder reduced Intel p99.9 in all six sessions. The additional
64-slot arm measured 190 ns on AMD and 291.5 ns on Intel at p99.9, and 230 ns and
524.25 ns at p99.99. Extra capacity is a visibility and scheduling choice. It did
not beat one slot at p99.9. Keep the one-slot default unless the application has
a useful flush boundary. These are synthetic tick costs, including the application work
and the timer. The periodic telemetry collector was tested separately for correctness.

All 24 QuickSort cells passed coverage. A total of 13340 fresh processes each sorted
ten inputs. Neither host met the 0.30% repeatability goal. The new build had higher
between-process dispersion in six sessions on AMD and four on Intel. The compact
experiment and the earlier [six-tool experiment](../quicksort/README.md) use different
warmups and branch preparation. Their absolute numbers should not be ranked together.

### Detection and repeatability

![Replay and physical results](sensitivity.png)

| Workload | AMD exact replay | AMD physical | Intel exact replay | Intel physical |
| --- | ---: | ---: | ---: | ---: |
| Arithmetic | 6/6 | 6/6 | 6/6 | 6/6 |
| Branching | 6/6 | 6/6 | 0/6 | 0/6 |
| Memory | 0/6 | 0/6 | 0/6 | 0/6 |

The independent replay audit covered 26522 AMD and 16715 Intel process observations.
All 36 A/A intervals included zero. Exact replay and physical controls each yielded
18 detections and 18 INCONCLUSIVE results. This reproduces the aggregate detection
count from the [earlier adaptive series](../adaptive-windows/README.md).
The new adaptive run has no simultaneous legacy sensitivity arm. Ties can make exact
replay artificially easy. A narrow interval or high detection rate on a single input
cannot establish general accuracy.

As a separate functional check, the installed CLI compared a 4096-step loop with
5120 steps. Each CPU ran one branch-counter comparison and one cache-counter
comparison. All four returned REGRESSION with the expected direction near +25%.
The CLI also produced per-event diagnostics and estimates of detectable excess.
These short functional checks do not contribute to the performance rankings.

## What was tested

Both machines ran the same Linux x86-64 Release executables built with GCC 14.2.0. The ASUS uses a Ryzen 5 3600XT pinned to CPU 2. The ThinkPad uses a Core i7-7500U pinned to CPU 3. CPU selection ran separately as a diagnostic. Fixed affinity keeps the workload on the same logical CPU as the earlier runs. The experiment did not disable SMT, force a frequency or change the hosts' PMU policy.

The control is the local QuickSort worktree before the measurement-quality changes, based on `df853a9` with the earlier QuickSort work already applied. Comparing with a clean checkout of `df853a9` would change the workload. The current variant includes the two-event metadata path, the deferred queue and periodic reporting API. These are comparisons of builds, so code layout and optimizer decisions can also contribute. [Binary hashes](binaries.csv) identify the builds.

Each host ran six sessions separated by 20 seconds. Each condition had 18 seconds per session, including process startup and rejected attempts. The last process started in budget was allowed to finish. No missing pairs were replaced. Every session ran adaptive controls first, then shuffled the remaining methods in repeated rounds, dropping a method from the schedule only after exhausting its budget.

## Reading the tables

* [Empty regions](empty.csv) use cycles and retired instructions. After 2000 warmups, the driver times 300000 iterations of each operation. Snapshot is two group reads. Capture also includes scheduling and timestamp work. The full pair includes recording. The numbers are nested measurements and cannot be summed.
* [Synthetic ticks](ticks.csv) use the same two events and a randomized sampling interval averaging 100. Each process warms up with 10000 calls, measures throughput on 500000 calls including the final flush, then times another 500000 individual calls. Percentiles include skipped and selected calls and the outer timer. The final explicit flush is outside the individual call distribution. The control and candidate use one pending slot. A third arm uses 64 slots. Only the oldest entry is published on a full queue at the next call. This avoids a bulk drain on the hot path. The first pilot used a different bulk-drain prototype, which produced long p99.99 tails. The pilot is excluded.
* [QuickSort](quicksort.csv) uses the compact branch preparation, 12 warmups and ten verified sorts of the same 10000 integers per process. The clock covers the sort body. Counter boundaries also include the surrounding timer and thread-switch checks. A usable sort requires both counts and no observed switch. Between-process scatter is 100 times the median absolute deviation of process cycle medians divided by their median. Each process contributes one median if it has a valid sort. [First ten](first-ten.csv) retains the first process in the first session, including invalid observations.
* [Adaptive intervals](windows.csv) use A and B in the same process. Each workload checks 1, 4, 12 and 48 calls per window with ten pilot attempts each. Both controls pay the full pilot time. Fresh A/A and A/B samples then use the selected length. Each process contributes one observation from balanced ABBA and BAAB quartets. See the [estimator and coverage rules](../adaptive-windows/README.md#ab-windows). The earlier divisor of 504 is retained. A/A must include zero before either detection counts. The exact replay shifts the B cycle counts by 0.01%. The physical control adds one step to 10000. Its cycle shift depends on the workload.
* For tick, empty and sort results, a session needs 24 valid measurements and at least 90% coverage. Session timing estimates are medians across processes for empty or tick drivers and across valid sorts for QuickSort. Summary values are medians of six session estimates. Differences are descriptive. With only six sessions and several metrics, these rankings do not certify a speedup. A missing control or insufficient coverage stays INCONCLUSIVE.

## Reproduction

The campaign uses the existing [QuickSort build](../../../benchmarks/quicksort/README.md), [adaptive drivers](../../../benchmarks/adaptive) and CMake target `cyclemeter_rdpmc_overhead`. Build both Release trees with identical options and dependencies. Put the control's binaries in `base/` and the candidate's in `new/` under a fresh per-host output directory. Each directory needs `quicksort`, `leaf`, and `empty` (the renamed RDPMC driver). Place a symlink named `windows` to the candidate's adaptive driver in the output directory. Run under an account permitted to read its own hardware counters. The script pins itself after recording the automatic recommendation.

```sh
root=/absolute/path/to/cyclemeter
export PYTHONPATH="$root/tools:$root/benchmarks/adaptive:$root/benchmarks/quicksort"
export CYCLEMETER_COUNTER_ACCESS=user_space
# Use the selected CPU number on each host. Run from the fresh output directory.
python3 -Bu "$root/benchmarks/quality/campaign.py" 2 full && echo 0 >series.status
```

The example uses `full` for both the adaptive experiment and the paired driver campaign. For a partial run, `adaptive` runs only the former and `paired` runs only the latter. The separate `tuned` phase uses adaptive estimator selection, the tuned method list and an additional A/A control with a fresh pilot. Keep the output of each run separate. A partial run does not supply every file required for full verification.

Keep the JSON, JSONL and series.status files under separate `amd/` and `intel/` directories. From their parent directory with the same PYTHONPATH, run the verifier. It checks the adaptive pilots and replays every process, validates the randomized method order and budgets, reconciles tick coverage and checksums, and writes CSV files. Assertions must be enabled.

```sh
python3 -B "$root/benchmarks/quality/verify.py"
# Place the generated CSVs beside plot.py before rebuilding the figures.
python3 "$root/docs/benchmarks/quality/plot.py"
```

The figures require Matplotlib. Tests of the CLI, sampling and reporting run with the project's existing CTest suite. No changes to CI are required.
