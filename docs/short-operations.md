# Measuring short operations

[Start here](measurement-guide.md) · [Inside a measurement](measurement-internals.md) · [Report reference](report-reference.md)

When an empty measurement costs almost as much as your operation, one corrected count is hard to interpret. The [benchmark API](../include/cyclemeter/benchmark.h) offers three different ways to use repeated work.

| Question | Call | Result |
| --- | --- | --- |
| How long does a batch take, and which events occur? | `measure_batch` | Ordinary region report, one sample per selected batch |
| How many cycles does one more operation cost? | `benchmark` or `benchmark_batches` | Separate `BenchmarkResult` with a slope in cycles per operation |
| How does B compare with A within one process? | `paired_cycle_change_percent` and group helpers | A percentage calculated from cycle counts supplied by the caller |

Use repeatable work. Repeating an insertion into a set can turn later iterations into duplicate lookups. Sorting the same buffer can turn the second input into an already sorted one. Decide whether preparation should be measured. Keep the result observable and check the optimized code. If only one invocation is meaningful, measure the [original scope](measurement-guide.md#from-a-c-scope-to-one-observation) and report the limits of its resolution.

## plan_batch and choose_batch_size

`plan_batch` grows the size until a batch reaches the target duration with a stable trial group. The default target is 10 microseconds and the default size limit is 65,536 operations. The target and limit must be positive, otherwise the helper throws `std::invalid_argument`.

The routine times five trials per candidate size on a steady clock, sorts them, and takes the median. A trial group is stable when its median is positive and the fourth sorted time minus the second sorted time is at most 5% of the median. Starting at size 1, each iteration doubles the size or jumps to the limit.

The loop returns in three situations. It returns when the limit is reached, when the median first reaches the target with a stable group, or when the median is already at least eight times the target even without stability. The `BatchPlan` result carries the chosen size, a `target_reached` flag, and a `stable` flag. `choose_batch_size` wraps `plan_batch` and returns the size alone.

Inspect the flags before trusting a run. If only `target_reached` is true, check the size cap and the spread. Reaching the time target alone does not establish stability.

## warm_up

Repeated work changes caches, branch predictors, and sometimes CPU frequency. `warm_up` accepts a callable that performs one whole batch. It runs five batches per window and takes the median. The last three window medians need to be positive and within 3% of the smallest to declare convergence. The default limit is 20 windows and must be positive.

The returned `WarmupResult` carries the number of windows used and the `stable` flag. An unstable warm-up usually points at frequency ramping, a cold cache, or a shared machine.

## measure_batch

`measure_batch(region, size, operation)` records one sample for the whole selected batch. The size must be positive. An exception in a selected batch closes the window with zero operations and is rethrown. [`RegionSamples::record`](../src/region_samples.h) saves any valid elapsed time separately and excludes the partial batch from the regular distributions. [Report assembly](../src/report.cpp) merges that time into `all_latency_ns`.

```cpp
// Inside a function, after configure(). Supply a repeatable do_work().
auto& block = cyclemeter::region("work");
cyclemeter::prepare_region(block);
auto operation = [&] { do_work(); };
const auto plan = cyclemeter::plan_batch(operation);
if (!plan.target_reached || !plan.stable)
    throw std::runtime_error("check the batch size and spread");
const auto batch = plan.size;
const auto warmup = cyclemeter::warm_up([&] {
    for (unsigned i = 0; i < batch; ++i)
        operation();
});
if (!warmup.stable)
    throw std::runtime_error("warm-up did not converge");
for (unsigned sample = 0; sample < 2000; ++sample)
    cyclemeter::measure_batch(block, batch, operation);
```

These checks are an example application policy. For comparisons, plan once on A and reuse the same size in every worker and every run of A and B. Dividing the batch mean by `operations_per_sample` gives the mean cost per operation including loop overhead. Mixed sizes or a failed measured batch set `operations_per_sample` to zero until the region is reset. The comparator rejects such regions and mismatched sizes.

## benchmark and benchmark_batches

`benchmark(name, operation, options)` drives the full estimator. It wraps `benchmark_batches`, which calls back with a size and expects the caller to perform exactly that many operations. Only use repeatable work inside the callback. Do not fork, switch threads, or change the counter configuration there.

The [implementation](../src/benchmark.cpp) opens a separate, cycles-only group. This bypasses the regular region sampler and its empty-pair correction. No region is registered by the estimator. With no counter access it returns `quality == "unavailable"` without calling the operation. Plan for callbacks to run during calibration, conditioning and retries as well as in the final sample.

```cpp
cyclemeter::BenchmarkOptions options;
options.retain_samples = true;
auto estimate = cyclemeter::benchmark("decode", [&] { do_work(); }, options);
estimate.print();
```

| Option | Default | Meaning or accepted range |
| --- | --- | --- |
| `target_relative_error` | 0.001 | Fraction strictly between 0 and 1. The default is 0.1%. |
| `confidence_level` | 0.95 | 0.90 through 0.99 inclusive |
| `max_batch_size` | 65536 | 4 through 65536 operations |
| `runs` | 15 | 9 through 101 slope estimates |
| `samples_per_size` | 11 | 3 through 1000 accepted windows per size per run |
| `seed` | 42 | Pseudorandom order of batch sizes |
| `fixed_batch_step` | 0 | Zero enables planning. Otherwise at most `max_batch_size / 4` rounded down. |
| `retain_samples` | false | Keep each run's `raw_cycles` by ascending size |

Invalid options throw `std::invalid_argument` before doing work. Each cycle window checks the starting CPU, counter reads, nondecreasing cycles, unchanged coverage gap, unchanged schedule sequence and matching ending CPU. Eight failed attempts at one window throw `std::runtime_error`. If a window fails after the callback has run, a retry can invoke `batch(size)` again. `BenchmarkResult::discarded` counts rejected attempts in the measured runs, excluding setup and calibration. Callback exceptions propagate.

## The pilot step

With a zero `fixed_batch_step` the pilot chooses one. The limit is `max_batch_size / 4` so that the four batch sizes stay within the maximum. The pilot starts at step 1 and doubles up to the limit. For example, with a maximum batch of 40 and no early stop it visits steps 1, 2, 4, 8 and 10. For each candidate, `warm_batches` calls the largest batch up to 256 times and stops after the first completed call at or beyond 5 ms. The empty cost is the median of 31 accepted no-op readings. The pilot collects nine cycle counts at each of the four sizes. Visits take three readings per size in ascending, descending and ascending size order. Each visit begins with one unmeasured call at that size. Across these three passes each candidate uses 12 priming calls and 36 accepted readings in addition to warm-up, empty readings and retries.

`detail::pilot_score` sorts each size, takes the median as the per-size value, and uses the eighth minus the second sorted value as the local spread. The signal is the minimum median-to-median rise across the four sizes, with the empty window acting as the zero-operation point. When `signal * target < max(1.0, empty)` the score is infinity, meaning the step is too small to amortize the empty read. Otherwise the score is the larger of `maximum spread / signal` and the relative fit residual. A score within the target returns the step. The best score so far is kept as a fallback. The pilot stops early when the elapsed time plus twice the last candidate's duration reaches 500 milliseconds and a fallback has been found.

If no step meets the target, the best finite candidate is used, or the limit if there was none. The result sets `pilot_limited`. The 500 ms projection is not a hard deadline.

For example, if the last candidate took 100 ms, the projection reserves 200 ms for the next one. After 299 ms the projected total is 499 ms and the pilot can continue. After 300 ms it reaches 500 ms. Provided there is a finite fallback, it stops before doubling again. Independently, reaching the maximum step ends the search.

Even with a fixed step the estimator warms the largest size. Each warm-up window collects five accepted cycle counts and five elapsed times. The timer surrounds `CycleReader::sample`, so a retry adds to elapsed time while only the accepted attempt supplies the cycle count.

The estimator takes the median of each set of five. Starting at window three, it checks the three most recent medians separately for time and cycles. In each series the minimum must be positive and the maximum must be at most 1.03 times the minimum. Warm-up ends as soon as both tests pass. If they still fail at window 20, measurement continues with `warmup_stable = false`. Empty costs before and after the measured runs are medians of 31 no-op samples each.

## Slope from four batch sizes with worked numbers

Each run visits four sizes equal to `step`, `2 * step`, `3 * step`, and `4 * step`. The order is rotated after every pass through the four sizes and reshuffled every four passes, with up to 16 samples collected per size during a pass. Each visit starts with one priming batch outside the counter window. With the default 11 samples per size, each run has four visits. At 17 samples per size it takes two passes, with 16 accepted readings and then one per size. Both visits to a given size include the extra priming call.

`detail::batch_slope` takes the four per-size medians and the step. It forms every pairwise slope, six in total, and returns their median.

Take step 16 and medians 200, 360, 520, and 680 cycles. The pairwise slopes are

```
(360 - 200) / 16 = 10
(520 - 200) / 32 = 10
(680 - 200) / 48 = 10
(520 - 360) / 16 = 10
(680 - 360) / 32 = 10
(680 - 520) / 16 = 10
```

The median is 10 cycles per operation. `relative_fit_residual` then subtracts `10 * 16 * (i + 1)` from each median, giving residuals 40, 40, 40, and 40. The intercept is the median of the residuals, 40, and the largest absolute distance from the intercept divided by `max(1.0, 160)` is zero. The fit is linear.

To see a poor fit, keep the first three medians and change the last to 712. The slopes are 10, 10, 10, 10.667, 11 and 12. The median is about 10.333. The residual calculation uses a step cost of 165.333 cycles. Subtract one, two, three and four step costs respectively. The resulting values are about 34.667, 29.333, 24 and 50.667. Their median is 32. The maximum distance from 32 is about 18.667, so the relative residual is about 0.113. A single poor run contributes to the median residual across runs. Inspect the individual runs before concluding that the work scales linearly.

## Quality labels and failure paths

Each run records its slope and residual. The reported `cycles_per_operation` is the median of the per-run slopes and the reported `relative_residual` is the median of the per-run residuals. The empty window is sampled before and after the runs so that drift during measurement is visible.

With defaults, `samples = 4 × 11 × 15 = 660`. This counts accepted measurement windows. The `discarded` field counts rejected attempts in those runs only. The 660 windows yield 15 slopes for the interval. Pilot, conditioning, warm-up and empty-window calls supply no additional slopes.

The quality label is chosen in the following order.

- `unavailable` when no counter access is available, in which case no runs are collected.
- `below_resolution` when the central slope or the lower interval endpoint is not positive.
- `noisy` when the warm-up did not stabilize or when discarded samples exceed one percent of all samples including discards.
- `calibration_drift` when the absolute difference between the two empty windows is larger than `target_relative_error * cycles_per_operation * batch_step`.
- `nonlinear` when the relative residual exceeds the target.
- `uncertain` when the pilot was limited, the relative uncertainty of the interval exceeds the target, or `cycles_per_operation * batch_step * target_relative_error` is less than one cycle.
- `stable` otherwise.

## Confidence interval and reading the result

`detail::median_interval` is a non-parametric interval from the sign test. For `n` run slopes it picks the largest one-based rank `k` such that `2 × P(Binomial(n, 1/2) < k)` still fits inside `1 - confidence`. The interval is `[values[k - 1], values[n - k]]` after sorting. The routine requires between 9 and 101 runs and a confidence between 0.90 and 0.99.

For the default 15 runs and 95% confidence, sort the 15 slopes. The eighth
is the estimate. Use the fourth and twelfth as endpoints. The combined tail
probability at rank 4 is `2 × (1 + 15 + 105 + 455) / 32768 ≈ 0.0352`.
Moving to rank 5 adds `2 × 1365 / 32768` and exceeds the 0.05 budget.
The 660 accepted windows supply those 15 slopes, so the interval calculation
uses `n = 15`.

Read the result as a pair. `cycles_per_operation` is the median slope and `interval` is a range for the true median assuming independent, identically distributed run slopes. `mad` is the median absolute deviation around the central slope. For a positive center and lower endpoint, `relative_uncertainty` is the larger distance from the center to an endpoint divided by the center. For `below_resolution` the implementation leaves that field at its initial zero. This zero conveys no precision information. The `largest_batch_median` and `largest_batch_p99` summarize the longest batches, with the p99 using nearest rank in raw cycles and falling back to the maximum when fewer than 100 counts are available.

### Check the precision calculation

Suppose the median slope is 10 cycles per operation and its interval is [9.98, 10.01]. The larger distance is 0.02, so the relative uncertainty is 0.02 / 10 = 0.002, or 0.2%. This exceeds the default target of 0.1%. If the earlier quality checks pass, the result is `uncertain` even though the entire interval is positive. The separate resolution test uses the work added by one step. At step 64, `10 × 64 × 0.001 = 0.64` cycles, also below its one-cycle threshold.

The reported `largest_batch_p99` has a different unit. With the defaults, the largest size supplies 165 accepted counts across the 15 runs. Its nearest-rank p99 is count 164 in ascending order, indexed from one. This describes the cost of an entire batch. Dividing it by batch size cannot recover the p99 of individual operations inside the batch.

## The grouped quartet API

For small cycle-level comparisons between an A variant and a B variant, `paired_cycle_change_percent` takes four quartets of cycle counts and returns the B-over-A change in percent. Each `CycleQuartet` carries an order (`abba` or `baab`) and four optional counts in execution order. A quartet is complete only when all four counts are finite and positive. Incomplete quartets are skipped. Fewer than three complete quartets return no estimate.

Inside a complete quartet the helper averages the outer counts, averages the inner counts, and pairs them by order. For ABBA the outer pair is A and the inner pair is B. For BAAB the pairing is reversed. The log ratio uses `log1p((b - a) / a)` when `b` is within the half-to-twice band of `a` and falls back to `log(b) - log(a)` outside that band. With three complete quartets the center is the sorted middle log ratio. With four the center is the mean of the two middle values. The returned percent is `100 * expm1(center)` and non-finite results return no estimate.

```cpp
cyclemeter::CycleQuartet q0{cyclemeter::CycleQuartetOrder::abba,
                            {100.0, 101.0, 102.0, 99.0}};
cyclemeter::CycleQuartet q1{cyclemeter::CycleQuartetOrder::baab,
                            {104.0, 100.0, 101.0, 103.0}};
cyclemeter::CycleQuartet q2{cyclemeter::CycleQuartetOrder::abba,
                            {98.0, 102.0, 103.0, 99.0}};
cyclemeter::CycleQuartet q3{cyclemeter::CycleQuartetOrder::abba,
                            {101.0, 102.0, 101.0, 100.0}};
const auto change = cyclemeter::paired_cycle_change_percent({q0, q1, q2, q3});
```

For the first quartet, A averages 99.5 and B averages 101.5 cycles. All four quartets together give about +2.50%. A single call is one paired observation. To act on a difference, collect independent observations from many processes and build a decision interval across them.

`paired_cycle_groups_percent` combines groups within one process using the log-median of the valid group changes. `trimmed_cycle_groups_percent` trims one fifth from each log tail when at least ten valid groups are present and otherwise falls back to the log median. Pass missing groups as `std::nullopt`. A valid change must be finite and above −100%. Both require a nonempty set of valid groups and at least 90% coverage, so more than one tenth missing or invalid groups returns no estimate. Pick the group estimator before collecting comparison samples and keep it fixed for both controls.

For an adaptive window, provide `choose_cycle_window` with ten independent equal-work A/A process trials at each of the `cycle_window_sizes` (1, 4, 12, 48). Each size needs at least nine valid changes and a positive total duration in nanoseconds including rejected attempts. Score each eligible size with

```text
error = abs(log1p(change_percent / 100))
score = nearest_rank_p75(error) × sqrt(elapsed_seconds / valid_count)
```

For example, let each size take 10 ms in total. Size 1 loses two of its ten trials and fails coverage. Size 4 retains nine changes of 0.5% and rejects one infinite value. Its score is about `0.004988 × sqrt(0.010 / 9) = 0.000166`. With ten changes of 1% each, sizes 12 and 48 both score about `0.009950 × sqrt(0.010 / 10) = 0.000315`. The selector therefore returns 4. This is the boundary case in [`RejectsWindowsBelowNinetyPercentValid`](../tests/short_benchmark_test.cpp).

The smallest score wins. A tie keeps the first eligible size in that order. No eligible size returns `std::nullopt`. Freeze the choice, discard the pilot observations and collect fresh A/A and A/B controls. The [adaptive experiment](../benchmarks/adaptive/experiment.py) can also choose a trimmed center. This pilot is separate from the [process CLI](measurement-guide.md#decide-whether-a-change-is-real).

## Limits and what to avoid

Each measured batch contributes at most one sample. Batch percentiles describe whole batches and cannot recover individual tail latencies. Older reports default to one operation per sample.

The helpers do not pin threads, control CPU frequency, or isolate interrupts. A noisy host or a cold machine can cause unstable warm-ups, discarded samples, drift between the two empty windows, or a nonlinear fit. Read the quality label first and the numbers second.

[Regression tests for the estimators](../tests/short_benchmark_test.cpp) · [Worked CLI comparison](measurement-guide.md#run-a-comparison)
