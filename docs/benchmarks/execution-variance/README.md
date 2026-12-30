# Cyclemeter | Can a fixed sequence before capture reduce execution noise?

[Measuring the final steps](stage/README.md) · [Cycle sensitivity at comparable miss counts](miss-contrast/README.md) · [CPU placement and SMT](placement/README.md) · [Mirrored A/B order](mirrored/README.md) · [Branch history](branch-history/README.md) · [Within-group lags](lags/README.md) · [Periodic slowdowns and A/B order](phase/README.md) · [Paired RDPMC reads](paired-reads/README.md) · [Slow-window spacing](spacing/README.md) · [Intermittent regressions](intermittent/README.md) · [Worst-session sensitivity](walsh/README.md) · [Crossover schedules and untrimmed totals](crossover/README.md) · [Direct calls and slow windows](direct/README.md) · [Follow-up on warm-up timing and buffered capture on both CPUs](residency/README.md) · [Branch misses and pair preparation](paired/README.md)

[HTML charts and all session decisions](results/variance.html) · [Earlier experiments and before/after comparisons](history/README.md) · [Session measurements](results/sessions.csv) · [Summary](results/summary.csv) · [Original plan](plan.txt)

Linux x86-64 study, 26 December 2026. This experiment uses Cyclemeter [f8272624](https://github.com/DzemalMemic/cyclemeter/tree/f827262480a9ee69e8ae3af7751ac657edef0541) in a standalone measurement driver. No library, auto-pilot or CI settings changed. All changes discussed here apply to the benchmark unless stated otherwise.

![Interval width and exact replay detections for the control and fixed sequence](variance.png)

## Decision

**Keep the control.** The fixed sequence missed the primary target on both workloads. The target required six exact +0.01% detections in six sessions on each host, zero A/A flags and all larger physical regressions detected. The Intel replay stayed at 0/6. AMD went from 3/6 to 2/6. Every larger positive control was detected, and all unmodified control and fixed A/A intervals included zero.

Intel's physical extra step was detected more often with the fixed sequence, rising from 1/6 to 3/6. The full A/B interval widened by 7.2% and the median observed change moved from +0.01637% to +0.01710%. On AMD the full interval narrowed by 2.3%, but extra-step detections fell from 4/6 to 3/6. The corresponding median shifts were +0.01192% and +0.01144%. These observations do not establish a general improvement in sensitivity.

The first tested positive replay size that cleared zero in all six sessions was **+0.025% on Intel** and **+0.015% on AMD** for both methods. This describes one set of A/A captures. It does not establish a detection guarantee or the minimum detectable effect on other runs.

| Workload | Variant | Exact +0.01% | Exact −0.01% | Extra step | Larger regression | A/A flags |
|---|---|---:|---:|---:|---:|---:|
| Intel branch | control | 0/6 | 0/6 | 1/6 | 6/6 | 0/6 |
| Intel branch | fixed | 0/6 | 0/6 | 3/6 | 6/6 | 0/6 |
| AMD memory | control | 3/6 | 2/6 | 4/6 | 6/6 | 0/6 |
| AMD memory | fixed | 2/6 | 3/6 | 3/6 | 6/6 | 0/6 |

Each cell counts session decisions separately. The exact shifts are offline replays. Every extra-step result without a positive detection remains INCONCLUSIVE.

### Precision and cost

| Workload | Metric | Control | Fixed | Relative change |
|---|---|---:|---:|---:|
| Intel branch | A/A interval width (pp) | 0.04214 | 0.03985 | -5.42% |
| Intel branch | A/B interval width (pp) | 0.03991 | 0.04279 | +7.22% |
| Intel branch | A/B process standard deviation (pp) | 0.10166 | 0.10343 | +1.73% |
| Intel branch | Valid A/B processes per session | 488.5 | 488.5 | +0.00% |
| Intel branch | Milliseconds per valid A/B process | 37.015 | 36.926 | -0.24% |
| Intel branch | Retired instructions per A/A window | 60196 | 60196 | +0.00% |
| Intel branch | Windows at median count (%) | 96.07 | 96.07 | +0.00% |
| Intel branch | Cycles per A/A window | 131757.5 | 131721.5 | -0.03% |
| Intel branch | A/A cycle spread (%) | 7.2452 | 7.3426 | +1.35% |
| Intel branch | Median CPI | 2.1888 | 2.1882 | -0.03% |
| Intel branch | A/A CPI spread (%) | 7.2452 | 7.3422 | +1.34% |
| Intel branch | Adjacent CPI difference (%) | 1.4903 | 1.4642 | -1.75% |
| AMD memory | A/A interval width (pp) | 0.02119 | 0.02199 | +3.77% |
| AMD memory | A/B interval width (pp) | 0.02071 | 0.02023 | -2.32% |
| AMD memory | A/B process standard deviation (pp) | 0.03332 | 0.03545 | +6.37% |
| AMD memory | Valid A/B processes per session | 245.0 | 245.0 | +0.00% |
| AMD memory | Milliseconds per valid A/B process | 73.562 | 73.712 | +0.20% |
| AMD memory | Retired instructions per A/A window | 50200 | 50200 | +0.00% |
| AMD memory | Windows at median count (%) | 91.34 | 91.35 | +0.00% |
| AMD memory | Cycles per A/A window | 365443.0 | 365380.0 | -0.02% |
| AMD memory | A/A cycle spread (%) | 2.5087 | 2.4612 | -1.89% |
| AMD memory | Median CPI | 7.2797 | 7.2785 | -0.02% |
| AMD memory | A/A CPI spread (%) | 2.5083 | 2.4608 | -1.89% |
| AMD memory | Adjacent CPI difference (%) | 0.6690 | 0.6655 | -0.53% |

Values are medians across six sessions, except milliseconds per valid process, which divides the total time by the total number of usable votes. This cost includes startup and failed attempts. Relative changes use unrounded values. A negative change in interval width means a tighter estimate.

### Replay sensitivity at larger shifts

| Workload | Variant | +0.01% | +0.015% | +0.02% | +0.025% | +0.03% | +0.04% | +0.05% |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Intel branch | control | 0/6 | 1/6 | 4/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| Intel branch | fixed | 0/6 | 2/6 | 4/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| AMD memory | control | 3/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |
| AMD memory | fixed | 2/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 |

Only +0.01% was the primary target. The additional columns describe these same recorded A/A intervals at larger shifts. For a shift of d percent and lower endpoint L percent the shifted endpoint is `L + (1 + L / 100) × d`. These are descriptive checks without any new hardware observations or changes to the original decisions.

### Does a single prelude change the next call?

| Workload | Arm | Window 6 | Window 7 | Window 8 | Intervals excluding zero at 7 |
|---|---|---:|---:|---:|---:|
| Intel branch | Placebo | +0.01438% | +0.04589% | -0.00471% | 0/6 |
| Intel branch | One prelude | -0.00294% | -0.03061% | +0.02302% | 0/6 |
| AMD memory | Placebo | -0.01639% | -0.01543% | +0.00933% | 0/6 |
| AMD memory | One prelude | +0.01102% | +0.01809% | +0.00507% | 0/6 |

Values are median changes in cycles relative to the matching window in the paired group. The placebo assigns the same positions to untreated data. The probe is an independent A/A condition.

### What the measurements tell us

* The median retired instruction count was identical between the two A/A arms on each host. In the physical A/B test, the extra step added about six retired instructions on Intel and five on AMD. The extra work really ran.
* Neighbouring windows became slightly more similar in CPI on Intel (−1.75%) and AMD (−0.53%). Across all eligible windows the middle 80% CPI spread grew by 1.34% on Intel and fell by 1.89% on AMD. Improving one local metric did not lead to better detection. Results depend on which spread is measured.
* None of the twelve randomized window-7 probe intervals excluded zero. The six placebo intervals on each host also included zero. This provides no clear evidence of a systematic one-window effect at this budget. A smaller effect could remain unresolved.
* On the fixed arm the eight phase medians for the intermittent replay ranged from +0.00967% to +0.01005% on Intel and +0.00949% to +0.00980% on AMD. The point estimator responded to the injected change even when the intervals were too wide for a detection.
* The 84 conditions lasted 18.0005–18.0713 seconds each including the final crossing attempt. The services recorded 31587 attempts. They accepted 20487 of 21379 on Intel and 10208 of 10208 on AMD. The independent score replay differed by less than 0.000000000001 percentage points. All 24 larger physical controls were detected. None of the 24 ordinary A/A intervals excluded zero. Probe runs are separate.

## Why count both cycles and instructions?

A loop may retire the same instructions each time and still take different numbers of cycles. For a measured window, cycles equal retired instructions multiplied by cycles per instruction (CPI). We first [replayed the previous switch-ring A/A data](history/baseline.csv), checking the source hashes and using the original eligibility masks. Both labels ran the same 10000 steps.

| Prior control, median of six sessions | Range of instruction counts | Share exactly at session median | Middle 80% cycle spread | Middle 80% CPI spread | Typical adjacent CPI difference |
|---|---:|---:|---:|---:|---:|
| Intel branching | 60195–60197 | 96.07% | 7.3220% | 7.3220% | 1.4997% |
| AMD memory | 50196–50198 | 91.43% | 2.4357% | 2.4354% | 0.6679% |

The prior median window took about 131761 cycles on Intel and 365561 on AMD. A 0.01% signal would be about 13 and 37 cycles respectively. The variation was mostly in the time to execute the work. The counts alone cannot tell us which processor unit caused the variation. The [miss-counter study](history/README.md#6-check-whether-miss-counters-explain-noise) explains why simply subtracting the effect of misses could hide a real regression.

## What changed in the benchmark?

We tested whether giving the CPU a repeatable, short sequence immediately before a measured region could reduce the influence of preceding work. Both variants use one executable and the same measurement, order and rejection paths.

| Arm | Preparation outside the counter interval | Windows receiving it per process |
|---|---|---:|
| Control | Usual warm-up only | 0 |
| Fixed | MFENCE, a register-only counter starting at 256 with DEC/JNZ until zero, then LFENCE | 768 |
| Probe | Same sequence only before window 7 in one randomly chosen group of each consecutive pair | 24 |

The prelude uses no workload data and makes no reference pass. It runs before any positive-control setup. The direct cost therefore consumes part of the time budget without being charged to the measured region. A counter recorded each invocation and both builds emitted the intended loop. This intervention combines a function call, fences, a loop and an extra delay. It cannot identify their effects separately or guarantee identical predictor or cache state.

* **Intel Core i7-7500U, logical CPU 3.** A fixed pseudorandom input drives the branch workload. The larger physical positive control replaces the first 512 alternating branch decisions in A with the original pseudorandom decisions in B.
* **ASUS AMD Ryzen 5 3600XT, logical CPU 2.** The workload follows dependent pointers in a 2 MiB chain of 64-byte nodes. Every process verifies huge-page backing. The positive control flushes 64 selected cache lines before B.

The hosts and workloads vary together. The Intel result describes this branching test and the AMD result describes this memory test. CPU affinity, governors and host settings stayed as they were. Frequency changes, other activity and shared execution resources remain possible sources of variation. [LLVM benchmarking guidance](https://releases.llvm.org/19.1.0/docs/Benchmarking.html) and [Google Benchmark variance guidance](https://github.com/google/benchmark/blob/main/docs/reducing_variance.md).

## Timing and assignment

Each host ran six sessions. The seven conditions in a session were control and fixed for A/A, A/B and the larger positive control, plus the A/A probe. Each condition received **18 seconds**. The nominal timed work per host was 756 seconds. Conditions still below budget were shuffled each round. A common seed per case and round assigned the same label order to competing methods. Faster arms could complete more attempts.

The clock covered process startup, mapping, warm-up, preparation, counter access, validation, rejected processes, scoring and receipt of the result. Collection stopped after the first completed attempt crossing the budget. The initial sanity check, writing JSON records, five 20-second gaps, archiving and offline analysis were separate. The sanity check used 11000 B steps and never selected a candidate.

A and B ran in the same process. After warm-up each process attempted 48 groups of 16 single-call windows. The schedule was `ABABABABBABABABA` or its complement, with a randomized first label per group. The driver used per-thread RDPMC reads for cycles, retired instructions, branch misses and generic cache misses. Only the cycle count had its calibrated measurement cost subtracted. No CPI or miss threshold excluded slow calls.

The prelude is outside the event counter window but inside the interval watched for context switches. [`capture_group`](../../../benchmarks/execution-variance/native.cpp) takes the opening switch snapshot, performs the prelude if selected, prepares the positive control when requested and only then reads the starting counters. A switch during the prelude can invalidate the span even though the prelude's own work is outside the reported counter delta.

## Measurement integrity

A per-thread Linux perf event published switch records to a 16-page ring. At each scheduling boundary the measuring thread read the published head with acquire ordering. A changed head invalidated every window in that bracket. A bracket contained 16 windows on Intel or four on AMD, giving 96 or 384 snapshots per process. No additional user thread reads or frees the buffer. The owner disables the event before validating records and releases the mapping after use. A gap between brackets can contribute a switch to the total without invalidating a measured window.

With 4 KiB pages, the data area can hold 4095 complete OUT/IN pairs before the rejection limit. A failed open, incomplete coverage, malformed record, full buffer or disagreement with the final aggregate prevents publication. The kernel-facing protocol follows the [Linux perf ring documentation](https://docs.kernel.org/userspace-api/perf_ring_buffer.html) and [perf_event_open](https://man7.org/linux/man-pages/man2/perf_event_open.2.html). This check cannot detect every interrupt.

Per-window checks also cover latency validity, observed CPU, migration, scheduling changes, read failures, counter coverage and cycle counts at or below calibrated cost. A missing or oversized event in an otherwise valid window aborts the attempt. Every retained quartet needs four valid windows. A group requires at least three complete quartets and a process requires 44 eligible groups out of 48.

## Scoring, intervals and INCONCLUSIVE

1. Inside each eligible group, form log(B/A) for adjacent opposite labels in complete quartets. A complete group supplies 14 overlapping contrasts. The process supplies one vote.
2. Start at their median and perform five symmetric weighted updates. For residual `r`, the weight is `1 / (1 + (r / s)²)`. The inherited scale `s` is 0.015 for Intel and 0.003 for AMD. A previously fitted cycle-only correction uses residuals and the pair's mean log-cycle level, capped at ±0.25 times the scale. Coefficients were frozen before the new experiment. Convert the final log ratio to a percent with `100 × expm1(value)`.
3. Each condition needs at least 24 valid processes, at least 90% valid attempts and the full time budget. Sort votes and invert a two-sided sign test for the median, retaining the previous family correction of 0.05 / 504. Choose the largest rank k for which the binomial lower tail through k−1 is at most 0.05 / (2 × 504). Use the kth smallest and kth largest observations. This assumes independent process votes. The report includes a lag-one diagnostic.
4. A positive A/B claim requires the lower endpoint to exceed zero. With insufficient evidence, the verdict stays **INCONCLUSIVE**. An A/A interval excluding zero is flagged separately. We never pool sessions to force a detection. Six sessions describe these measurements and cannot establish a universal success rate.

### Which signal did we detect?

* A/A uses 10000 steps for both labels. Exact replays multiply each A/A ratio by 1.0001 or 0.9999. A hit requires the unshifted interval to contain zero and the shifted interval to exclude zero in the expected direction. These are synthetic sensitivity checks.
* Physical A/B uses 10000 steps for A and 10001 for B. The work count rises by 0.01%. Its measured cycle cost depends on the extra step.
* Larger physical controls keep 10000 steps on both sides and change the branch or cache conditions described above. The stored case number 10001 selects the positive decision rule in these arms.
* [Intermittent replay](results/stress.csv) adds 0.08% to B in one group of eight at each possible phase, alongside a uniform +0.01% check. Response is the percent change in the estimated ratio. It measures attenuation or amplification separately from the detection rate.

### Spread and probe diagnostics

Within each A/A session, compute `100 × (P90 − P10) / median` on retained windows for each count and CPI. CPI divides calibrated cycles by raw retired instructions. A zero denominator leaves the spread undefined. For consecutive non-overlapping pairs, the typical difference is `100 × expm1(median(abs(log(second / first))))`. A percentage of windows exactly at the median describes multiplicity only. An interpolated median can match no observations. These diagnostics never feed the score.

For example, filter [the session rows](results/sessions.csv) to `host=intel`, `mode=fixed` and `case=10000`. Take the median of the six `cpi_span_pct` values to reproduce the dashboard's **7.3422%** CPI spread. The median of `cycles_span_pct` for those same rows is **7.3426%**. The latter describes cycles per window. For CPI, [`metrics`](../../../benchmarks/execution-variance/variation.py) divides each window's cycles by its instruction count before computing percentiles. The two spreads need not match.

The [randomized probe](results/probes.csv) compares window 7 between two consecutive groups, one treated and one untreated. It averages matched log ratios within each eligible process, keeping only complete matching quartets. The same analysis at windows 6 and 8 checks timing. The placebo uses the hypothetical assignment on ordinary A/A data. A probe effect measures how preparation changes subsequent work, including the cost of the altered control flow. It does not measure the duration of the preparation itself.

## Verification and reproduction

The [standalone study](../../../benchmarks/execution-variance) includes the Linux driver, the replay logic and the regression tests. The repository contains the verified session tables and report. The 157 MiB raw capture archive and the original host receipts are kept separately. The commands below use the published checkout alone. Run them at the repository root with Python 3.12 or newer, NumPy, Matplotlib and C++17. Keep assertions enabled.

```sh
set -e
repo=$PWD
study="$repo/benchmarks/execution-variance"
docs="$repo/docs/benchmarks/execution-variance"
export PYTHONPATH="$repo/tools"
python3 -B -m unittest discover -s "$study"
out=$(mktemp -d)
for name in test_native test_score test_guard; do
    c++ -std=c++17 -O2 -Wall -Wextra -Werror "$study/$name.cpp" -o "$out/$name"
    "$out/$name"
done
(cd "$docs" && python3 -B dashboard.py && python3 -B plot.py)
```

The dashboard rebuilds the HTML and summary from the published session, probe, stress and historical tables. The plot reads the rebuilt summary. These are separate benchmark checks and do not run as part of the regular build.

Each Linux host ran four native checks, including the ring protocol test, and 87 Python tests. Both exercise programs saw 32/32 deliberate sleeps. The AMD host observed 50 preemptions and Intel observed 52 during that check. Two independent adaptive smoke paths also ran per host. The replay suite adds three NumPy tests for dispersion and six checks of the record decoder, masks and analysis. It also compares native scores with an independently implemented NumPy calculation.

### Files and responsibilities

| File | What to check |
|---|---|
| `native.cpp` | Workload, allocation, prelude assembly, counter reads, validity masks and the output record |
| `thread_switch_ring.h`, `guard.h` | Per-thread event lifetime, ring validation and bracket rejection |
| `native.h`, `estimate.py`, `constants.py` | C++ estimator, independent numerical replay and frozen calibration |
| `run.py`, `experiment.py`, `tools/compare_reports.py` | Assignment, per-condition clock, minimum coverage and sign interval |
| `variation.py`, `audit.py`, `reproduce.py` | CPI and count spread, session audit, synthetic shifts and decision checks |
| `dashboard.py`, `history_table.py`, `plot.py` in this directory | HTML, historical comparisons and README figure from verified CSVs |
| `results/{amd,intel}/` in the separate capture bundle | Session JSON, switch checks, build digests, disassembly, smoke test output and invocation ID |

The raw archives hold one JSONL stream per host and session. Every line contains the mode, case, seed, elapsed seconds, optional process score, marker vector and base64 event payload. The marker records huge-page status, boundary count, backend, prelude count and verified switch total. Each of 48 groups contains a little-endian 16-bit B mask, an assignment byte, a quartet rejection mask byte and 16 sets of four unsigned little-endian 32-bit counts. Rejected windows have zero counts. The audit checks the session digests, order, seeds, assignment, eligibility, score, decision and time cutoffs. It reconstructs 84 timed cells, 216 stress rows and 96 probe contrasts.

For a raw replay with the original capture bundle, run `python3 -B "$study/audit.py"` from the directory containing `results/amd` and `results/intel` with the same `PYTHONPATH`. Each host folder needs its `raw.tar.gz`, `raw.sha256`, `series.log`, `series.status` and six session JSON summaries. The audit writes three CSVs to the bundle's results directory.

### Collect on compatible hardware

Use a fresh output directory on each Linux x86-64 host with permitted per-thread perf events and RDPMC. These commands use the same shell variables as above. Set `cpu=3` and `work=branch` for the study's Intel host or `cpu=2` and `work=memory` for its AMD host. Check topology on other machines. The memory experiment requires 2 MiB huge-page backing.

```sh
set -e
cd "$(mktemp -d)"
cmake -S "$repo" -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DCYCLEMETER_BUILD_TESTS=OFF -DCYCLEMETER_BUILD_BENCHMARKS=OFF -DCYCLEMETER_BUILD_EXAMPLES=OFF
cmake --build build --target cyclemeter
g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Werror -I"$repo/include" -I"$repo/src" -I"$repo/benchmarks/adaptive" "$study/native.cpp" build/libcyclemeter.a -pthread -o native
g++ -std=c++17 -O2 -Wall -Wextra -Werror "$study/test_thread_switch_ring.cpp" -o test_ring
./test_ring
g++ -std=c++17 -O2 -Wall -Wextra -Werror "$study/live.cpp" -o live
taskset -c "$cpu" ./live
CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$cpu" python3 -BSu "$study/run.py" "$work"
```

The driver writes `session-1.jsonl` through `session-6.jsonl` and corresponding summary JSON files in its current directory. It refuses to overwrite a raw stream. The original service receipts refer only to the archived captures. Retain separate logs, digests and exit statuses for a new collection.
