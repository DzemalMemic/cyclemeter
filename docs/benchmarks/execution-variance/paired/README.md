# Branch misses and pair preparation

28 December 2026 · Six sessions per processor · 18 seconds per condition

**Keep pair preparation experimental.** On Intel branching, a short predictable loop before every pair narrowed the physical A/B interval by 6.4% compared with buffered capture alone. The A/A interval widened by 2.8%. The new schedule detected an exact +0.01% replay in 0/6 sessions and a physical extra step in 2/6. A tighter interval for one workload does not establish reliable sensitivity to a given change.

[Session measurements](sessions.csv) · [Summary](summary.csv) · [Earlier warm-up experiment](../residency/README.md)

![All adjusted A/A intervals for the three variants and both processors](intervals.png)

## Detection counts and precision

The two replay columns use exact shifts of A/A ratios. Extra step and larger control are hardware measurements. The table counts sessions out of six. Every positive or negative test that did not meet its criterion remained `INCONCLUSIVE`. Widths are medians of full intervals, in percentage points.

| CPU and workload | Variant | +0.01% | −0.01% | Extra step | Larger control | A/A centered | A/A width (pp) | A/B width (pp) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Intel branch | control | 0/6 | 0/6 | 2/6 | 6/6 | 6/6 | 0.04117 | 0.04141 |
| Intel branch | buffered | 0/6 | 0/6 | 0/6 | 6/6 | 6/6 | 0.03903 | 0.04131 |
| Intel branch | paired | 0/6 | 1/6 | 2/6 | 6/6 | 6/6 | 0.04013 | 0.03865 |
| Intel memory | control | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 0.01545 | 0.01491 |
| Intel memory | buffered | 6/6 | 4/6 | 6/6 | 6/6 | 6/6 | 0.01275 | 0.01444 |
| Intel memory | paired | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01539 | 0.01582 |
| AMD branch | control | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01188 | 0.01604 |
| AMD branch | buffered | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01192 | 0.01508 |
| AMD branch | paired | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01223 | 0.01323 |
| AMD memory | control | 3/6 | 3/6 | 1/6 | 6/6 | 6/6 | 0.01944 | 0.02081 |
| AMD memory | buffered | 3/6 | 2/6 | 0/6 | 6/6 | 6/6 | 0.01991 | 0.02129 |
| AMD memory | paired | 5/6 | 0/6 | 0/6 | 6/6 | 6/6 | 0.02035 | 0.02012 |

Intel memory and AMD branching resolved both signs of 0.01% in all six paired sessions. AMD memory resolved five positive shifts but zero negative ones. Counting only positive shifts would overstate reliability. On Intel branching the paired schedule would need a uniform replay slightly above 0.02834% to clear zero in both directions in every one of these six sessions. That is a retrospective calculation from the outermost A/A endpoints, not a guarantee for a future run.

With lower and upper A/A endpoints L and H in percent, the positive replay must exceed −100L/(100+L) percent. The magnitude of a negative replay must exceed 100H/(100+H) percent. This follows from scaling the B/A ratio before converting back to percent.

## How much do misses explain?

When Intel ran the branch workload, the median absolute difference between adjacent A and B windows stayed at 44 branch misses in all three variants. Correlations between signed miss differences and signed cycle differences were modest. Misses alone do not explain most of the variation with a simple linear model.

In a secondary check, we looked at pairs differing by at most five branch misses. The following figures are medians of session medians across the six Intel branch sessions. Counts are totals. The diagnostic columns in the session table start with `aa_close_`.

| Variant | All pairs | Pairs within five misses | Median absolute cycle difference, all | Within five misses |
|---|---:|---:|---:|---:|
| Control | 1120704 | 74558 | 1937.5 | 531.5 |
| Buffered | 1127928 | 75418 | 1922.5 | 563.5 |
| Paired | 1130184 | 75830 | 1948 | 625.5 |

The paired subset still varied by hundreds of cycles. It comprised only 6.7% of the valid pairs. Filtering on this outcome could remove a real change in predictor behavior. No observation was dropped on the basis of its miss count.

The next table reports the extra step's change in cycles and its difference in mean branch misses per window, summarized across sessions. The phase range spans the 48 responses to intermittent costs for each row. It measures the size retained by the estimator, independently of the significance test.

| CPU and workload | Variant | Median absolute miss difference | Correlation | Extra step, cycles (%) | Extra step, miss difference | Positive control, cycles (%) | Phase range (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| Intel branch | control | 44.0 | 0.214 | 0.02276 | 0.781 | 4.014 | 0.00960 to 0.01017 |
| Intel branch | buffered | 44.0 | 0.206 | 0.01336 | 0.593 | 4.026 | 0.00963 to 0.01032 |
| Intel branch | paired | 44.0 | 0.218 | 0.01710 | 0.763 | 4.033 | 0.00951 to 0.01014 |
| Intel memory | control | 0.0 | 0.120 | 0.01191 | 0.003 | 4.483 | 0.00904 to 0.01023 |
| Intel memory | buffered | 1.0 | 0.107 | 0.01175 | 0.002 | 4.478 | 0.00861 to 0.01039 |
| Intel memory | paired | 1.0 | 0.179 | 0.00955 | 0.001 | 4.442 | 0.00891 to 0.01035 |
| AMD branch | control | 18.0 | 0.545 | 0.02320 | 0.313 | 7.187 | 0.00921 to 0.01043 |
| AMD branch | buffered | 18.0 | 0.560 | 0.03820 | 0.957 | 7.151 | 0.00962 to 0.01041 |
| AMD branch | paired | 17.0 | 0.560 | 0.01320 | 0.110 | 7.144 | 0.00950 to 0.01038 |
| AMD memory | control | 0.0 | 0.239 | 0.00990 | 0.001 | 6.180 | 0.00932 to 0.01026 |
| AMD memory | buffered | 0.0 | 0.200 | 0.00275 | 0.002 | 6.170 | 0.00900 to 0.01023 |
| AMD memory | paired | 0.0 | 0.194 | 0.00188 | 0.001 | 6.170 | 0.00907 to 0.01026 |

The intermittent replay on Intel branching retained a median response between +0.00951% and +0.01014% across the paired sessions and offsets. Adding the miss counts gave the same median responses as adding cycle cost alone. This check does not establish that every real regression will be detected.

## Other diagnostics

Paired noise is the median absolute log ratio of adjacent valid windows, converted to percent. The cycle span is (p90 − p10) divided by the median, in percent. Counts are medians per A/A window. Process counts refer to valid A/B votes. The table summarizes six sessions with medians. Generic PMU events can differ across processors.

| CPU and workload | Variant | Paired noise (%) | Cycle span (%) | Branch misses | Cache misses | A/B processes |
|---|---|---:|---:|---:|---:|---:|
| Intel branch | control | 1.4792 | 7.311 | 4881.0 | 0.0 | 488.5 |
| Intel branch | buffered | 1.4682 | 7.314 | 4881.0 | 0.0 | 491.0 |
| Intel branch | paired | 1.4870 | 7.263 | 4882.0 | 0.0 | 490.5 |
| Intel memory | control | 0.3625 | 2.575 | 2.0 | 10.0 | 199.0 |
| Intel memory | buffered | 0.3601 | 2.606 | 2.0 | 0.0 | 198.0 |
| Intel memory | paired | 0.3461 | 2.578 | 2.0 | 0.0 | 198.0 |
| AMD branch | control | 0.6328 | 12.434 | 1757.0 | 0.0 | 1054.5 |
| AMD branch | buffered | 0.6305 | 12.222 | 1753.0 | 0.0 | 1057.5 |
| AMD branch | paired | 0.6258 | 12.206 | 1752.5 | 0.0 | 1054.0 |
| AMD memory | control | 0.6979 | 2.595 | 3.0 | 10543.5 | 245.0 |
| AMD memory | buffered | 0.7024 | 2.556 | 3.0 | 10556.0 | 245.0 |
| AMD memory | paired | 0.7021 | 2.551 | 3.0 | 10553.5 | 245.0 |

## Verification

All 216 conditions ran for 18.000 to 18.093 seconds after rounding. AMD produced 70350 valid votes in 70350 attempts. Intel produced 37155 in 38190. The lowest condition coverage was 94.09%. Neither service recorded CPU quota throttling. Both hosts ran the same executable, SHA-256 `2a78f07d4dca11bbb2ba6da84d292470a80523784c25f2c49d36aa8f5a276eb8`. Rebuilding from the release source produced the same hash with the study toolchain.

The independent Python audit reconstructed the recorded verdicts and process scores. The largest absolute score error was below 0.000000001 percentage points. All 72 A/A intervals included zero, and all 72 larger physical regressions were detected. This is a finite observation on two specific systems. The driver is separate from the public runtime and the two-event adaptive study.

## Design

The earlier [warm-up study](../residency/README.md) found that preparing the workload after opening the counters mostly helped the first group. It did little for later groups on Intel. A [previous correction](../history/README.md#6-check-whether-miss-counters-explain-noise) that subtracted estimated miss costs also reduced the response to an intermittent Intel regression. Here the time spent on a misprediction stays in the cycle measurement.

One release build runs three variants on the same mirrored schedule. Each group has 16 windows. Four pairs run A then B, and four run B then A. Every process runs 48 groups.

- **Control** warms the workload before measurement setup and validates each window as it finishes.
- **Buffered** warms it after setup and validates a group at a time.
- **Paired** uses the buffered path and calls `fixed_prelude` before each zero-based even slot. A memory fence, a 256-iteration countdown loop and a load fence give the first member of each pair the same preceding sequence regardless of label. The second member follows immediately without another preparation. This tests whether repeating a short branch pattern reduces variability. It does not guarantee a specific predictor state.

The preparation runs 384 times per process, outside the counter windows and inside the context-switch checks. The elapsed time counts toward the budget. A switch invalidates a span of 16 windows on branching or four on memory. The estimator uses only complete quartets. A group needs at least three of its four quartets. An attempt needs 44 eligible groups out of 48 to yield one vote.

The driver pins each process, measures A and B on the same thread and reads cycles, retired instructions, branch misses and cache misses via RDPMC. Each vote uses the existing robust estimate of adjacent opposite-label log ratios. The miss counters have no role in scoring, ordering, filtering or weighting. Correlation is Pearson's coefficient over signed B minus A differences in cycles and branch misses for complete nonoverlapping A/A pairs pooled within a session. It is undefined for constant inputs. The table reports medians across sessions.

## Decisions and safeguards

Each CPU ran six sessions separated by 20 seconds. Workload order reversed between sessions. The driver shuffled active conditions, sharing a schedule seed within a case on each pass. Each variant and workload had separate 18-second budgets for A/A, extra work and a larger control. The last started attempt finishes. Startup, preparation and failed eligibility checks use that budget. The preliminary smoke test is separate.

A decision requires the full budget, 24 or more valid process votes and at least 90% coverage. The two-sided sign-test interval for the median keeps the original 95% family confidence level and Bonferroni factor of 504. Every detection also requires a matched A/A interval containing zero. An unresolved comparison remains `INCONCLUSIVE`.

1. **Exact shift.** A/A uses 10000 steps on both sides. Multiply each valid A/A process ratio by 1.0001 or 0.9999 offline. The shifted interval must lie wholly above or below zero in the expected direction. The two signs reuse the same captures.
2. **Extra work.** A uses 10000 steps and B uses 10001. This adds 0.01% more steps on hardware. It can change branch history, and its cycle cost can even change sign.
3. **Larger regression.** Both sides perform 10000 steps. For branching, A alternates the first 512 flags while B restores their original pseudo-random values. For memory, B starts with 64 selected cache lines flushed. Both physical regressions require a strictly positive lower bound.
4. **Intermittent cost.** Recompute each A/A process after adding 0.08% to B cycles and 100 B branch misses in every eighth group. Repeat at all eight offsets. For each phase compare the median response with the corresponding cycles-only replay to within 0.000000001 percentage points. This tests sensitivity to including miss data. The robust cycle estimator can still attenuate intermittent costs. These replays are diagnostics and supply no additional votes.

## Reproduction

Build the Release library in `build` on Linux x86-64. The driver needs user-space RDPMC for all four events, switch tracking and a verified 2 MiB anonymous huge page for the memory workload. From the repository root on each host choose an available logical CPU and a fresh output directory. The study used CPU 2 on the ASUS Ryzen 5 3600XT and CPU 3 on the ThinkPad Core i7-7500U.

```bash
set -euo pipefail
: "${cpu:?choose a logical CPU}" "${out:?choose a new output directory}"
mkdir "$out"
study="$PWD/benchmarks/execution-variance"
export PYTHONPATH="$PWD/tools:$study"
g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Werror -Iinclude -Isrc \
  -Ibenchmarks/adaptive "$study/native.cpp" build/libcyclemeter.a \
  -pthread -o "$out/native"
(
  cd "$out"
  CYCLEMETER_COUNTER_ACCESS=user_space taskset -c "$cpu" python3 -BSu "$study/residency.py" --paired
  sha256sum {memory,branch}/session-*.json{,l} > results.sha256
  printf '0\n' > series.status
)
```

Collect the two completed output directories as `amd` and `intel` under an empty parent. With the same `study` and `PYTHONPATH` variables, run the audit from that parent using Python with NumPy and assertions enabled.

```bash
python3 -B "$study/residency_audit.py" --paired
```

The audit writes [sessions.csv](sessions.csv) and [summary.csv](summary.csv). Omitting `--paired` on both commands selects the earlier control, late and buffered study. The benchmark flag does not affect the public Cyclemeter CLI or runtime.

The audit validates the session manifests, seeded schedules, switch masks, durations and stored verdicts before reporting results. On a complete capture, zero or one eligible process still yields `INCONCLUSIVE`. One vote is still checked against its raw windows and retains observed counts. Without valid windows those counts are blank. Neither case has an interval. A missing file, mismatched hash or edited verdict fails verification.
