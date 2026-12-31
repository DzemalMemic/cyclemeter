# Read a Cyclemeter report

[First measurement](measurement-guide.md#build-and-read-the-example) · [How a sample is taken](measurement-internals.md) · [Paired comparisons](measurement-guide.md#run-a-comparison)

Start with the unit, the population and the measurement source. A row saying “median 400” could mean 400 ns per call, 400 cycles per batch, or a histogram estimate for only the workers with functioning counters. Inspect these fields before comparing values.

| Question | Inspect |
| --- | --- |
| Which code and how much work? | `name`, `operations_per_sample` and the actual call sites |
| Which readings were possible? | `environment`, `worker_counters`, event lists and scopes |
| Which calls contributed? | `skipped_executions`, `discarded_samples`, `counter_eligible_samples`, then each metric's `samples` |
| How were the values summarized? | `percentiles_exact`, median, mean, p90, p95, p99, p99.9, p99.99, MAD and interval |
| Can I compare this with a different build? | Diagnostics, equivalent inputs, settings and an independent [A/A control](measurement-guide.md#decide-whether-a-change-is-real) |

## Walk through a real file

After running the [conversion example](measurement-guide.md#integrate-one-region), run this from the directory containing `parse.json`. A C++ report has `schema_version: 2`, one `environment` object and a `regions` array. The comparison tool's `summary.json` has a different shape.

```sh
python3 - <<'PY'
import json
from pathlib import Path

report = json.loads(Path("parse.json").read_text())
assert report["schema_version"] == 2
env = report["environment"]
region = next(r for r in report["regions"] if r["name"] == "parse_id")
eligible = region["counter_eligible_samples"]
attempts = eligible + region["discarded_samples"]
print("Clock", env["timestamp_source"], "access", env["counter_access"])
print("Published", attempts, "skipped", region["skipped_executions"])
print("Operations per sample", region["operations_per_sample"])
for key in ("latency_ns", "all_latency_ns", "cycles", "kernel_cycles"):
    dist = region[key]
    if dist["samples"]:
        method = "exact" if dist["percentiles_exact"] else "histogram"
        print(key, dist["samples"], "median", dist["median"], method)
    else:
        print(key, "no readings")
for scope in ("events", "kernel_events"):
    for name, event in region[scope].items():
        coverage = f'{100 * event["samples"] / eligible:.2f}%' if eligible else "undefined"
        print(scope, name, "coverage", coverage)
print("Quality", region["quality"])
PY
```

The default example requests two events and makes 1,000 attempts. A latency-only machine can report 1,000 times, zero cycle readings and `incomplete` quality because requested events are missing. If elapsed time is your only goal, clear `options.events` before configuring and leave `kernel_events` empty. This changes the measurement contract, so use the same configuration for every run.

## Account for every execution

[`RegionSamples::record`](../src/region_samples.h) receives only selected observations. The sampler has already decided which invocations to skip. The recording code checks admission first, then the validity of each measurement.

```text
completed, published invocations of one region
├─ skipped_executions                         no clock or event readings
└─ published measurement attempts
   ├─ discarded_samples                       valid time → all_latency_ns only
   └─ counter_eligible_samples
      ├─ valid time                           → latency_ns and all_latency_ns
      └─ each valid event slot                → its own statistics
```

The two branches below eligible overlap. A call can supply time, events, both or neither. Count invocations after all work ends and the owning workers have flushed pending samples. For a batch, one invocation covers a whole batch. Live snapshots can omit work still in flight.

| Field or calculation | Meaning |
| --- | --- |
| `skipped_executions` | The user's operation ran without selection. A skip is neither an interruption nor a discard. |
| `counter_eligible_samples + discarded_samples` | Published attempts, including attempts with no usable reading |
| `interrupted_samples` | Attempts with a schedule change, instrument disturbance or observed migration. Several reasons can describe one interruption. |
| `discarded_samples` | Actual exclusions, including zero-operation completions and interruptions filtered at the time. |
| `latency_ns.samples` | Admitted observations with valid timestamps |
| `all_latency_ns.samples` | Valid times from admitted and discarded observations. This still omits skipped calls and invalid timestamps. |
| `100 × event.samples / counter_eligible_samples` | Event coverage as a percentage. Undefined when the denominator is zero. |
| `100 × interrupted_samples / (counter_eligible_samples + discarded_samples)` | Interruption percentage among published attempts. Undefined with no attempts. |

**Worked example.** Suppose 1,000 ordinary calls complete. The sampler skips 800. Of the 200 attempts, six have an interruption and the filter discards all six. Assume all six have valid times. Among the remaining 194, one has a backward clock but valid counters. Two others have failed reads and three have coverage gaps, all with valid times. Assume all other event slots work.

- The filtered latency distribution contains 193 observations. The all-latency distribution contains 199.
- Cycles have 189 observations. Their coverage is `189 / 194 = 97.42%`, even though there are 193 filtered times.
- The interruption rate is `6 / 200 = 3%`. Skips never enter that denominator.
- Quality is `incomplete`. Missing readings are checked before the noise rule. Summing all reason counters would double count any overlapping failures.

### Diagnose the missing observations

| Diagnostic | Trigger | What to check |
| --- | --- | --- |
| `counter_schedule_changes` | The leader's metadata sequence differs across boundaries. | Check CPU placement and competing load. The sequence alone cannot identify the cause. |
| `instrument_disturbances` | Setup or bookkeeping changes the worker's disturbance counter inside the measurement. | Register and prepare nested regions before starting their parent. |
| `cpu_migrations` / `cpu_observations` | Both boundary CPU IDs were available and differed / both were available. | Check affinity. Zero observations means migration evidence is absent. |
| `counter_read_failures` | A snapshot failed, or a valid start lost counter access before the end. | Compare access and availability per worker. A group unavailable from the start need not report a failed read. |
| `counter_coverage_gaps` | Enabled time minus running time changed between two valid counter snapshots. | Reduce the requested event set and repeat the control. |
| `invalid_timestamps` | End tick precedes start tick. | Inspect clock source, invariance and migration. Valid counters can survive. |
| `operations_per_sample == 0` | Mixed accepted batch sizes or an incomplete selected operation. | Check exceptions, deferred nesting and batch sizes across workers. Start a clean phase after fixing the cause. |

## Know what each event means

The [event mapping](../src/perf_events/counter_group.cpp) requests Linux perf identifiers. Availability and the exact hardware implementation depend on the processor, kernel and virtualization environment. These numbers describe the measuring thread in the selected scope. A task handed to another thread needs its own measurement there.

| Field | Linux perf request | Interpretation |
| --- | --- | --- |
| `cycles` | `PERF_COUNT_HW_CPU_CYCLES` | Processor cycles during counted execution. Clock ticks used to measure latency are separate. |
| `instructions` | `PERF_COUNT_HW_INSTRUCTIONS` | Retired instructions. A stable code path often has a repeatable count. |
| `branches` | `PERF_COUNT_HW_BRANCH_INSTRUCTIONS` | Branch instructions counted by the PMU |
| `branch_misses` | `PERF_COUNT_HW_BRANCH_MISSES` | Mispredicted branches. Compare with branch volume. |
| `cache_references` | `PERF_COUNT_HW_CACHE_REFERENCES` | Generic cache accesses. Verify the PMU mapping before naming a specific cache level. |
| `cache_misses` | `PERF_COUNT_HW_CACHE_MISSES` | Generic cache misses. These counts alone cannot recover bytes transferred. |
| `l1_data_misses` | `L1D` read miss | First-level data cache read misses |
| `l1_instruction_misses` | `L1I` read miss | First-level instruction cache read misses |
| `data_tlb_misses` | `DTLB` read miss | Misses in cached data address translations |
| `instruction_tlb_misses` | `ITLB` read miss | Misses in cached instruction address translations |
| `frontend_stall_cycles` | `PERF_COUNT_HW_STALLED_CYCLES_FRONTEND` | Cycles attributed to front-end stalls |
| `ref_cycles` | `PERF_COUNT_HW_REF_CPU_CYCLES` | Reference cycles where supported. Compare with ordinary cycles under the same scope. |

The four read-miss requests use `PERF_TYPE_HW_CACHE` with the cache ID, read operation and miss result. The others use `PERF_TYPE_HARDWARE`. The [event names](../src/event_name.cpp) are also the JSON keys.

### Compute ratios on compatible data

For the same region, scope and fully covered population with positive denominators, use the following ratios of means. They weight calls by their denominator. They can differ from the mean of per-call ratios.

| Quantity | Calculation | Example |
| --- | --- | --- |
| Instructions per cycle (IPC) | instructions / cycles | 3,000 / 2,000 = 1.5 |
| Cycles per instruction (CPI) | cycles / instructions | 2,000 / 3,000 ≈ 0.667 |
| Branch miss rate | 100 × branch misses / branches | 12 / 400 → 3% |
| Cache miss rate | 100 × cache misses / cache references | 5 / 200 → 2.5% |
| Cycles per reference cycle | cycles / reference cycles | 2,000 / 1,600 = 1.25 |

Use `events.cycles.mean` or `cycles.mean` for IPC, never the median used by the CLI regression test. [Text output](../src/text_report.cpp) can display a ratio even when some counts are missing. Inspect coverage before using it. A ratio of 1.25 cycles per reference cycle does not establish a clock speed in GHz. A rise from 3% to 4% is one percentage point, or about 33% relative. The CLI miss diagnostic reports the median paired difference in **percentage points**.

For example, unchanged instructions with higher cycles and more branch misses is a reason to test branch behavior. Hold the inputs and compiler fixed, change only the suspected branch and rerun the control. A correlated count cannot by itself identify a cause.

## Understand the JSON and C++ views

[`report.h`](../include/cyclemeter/report.h) defines the in-memory types. [`json_report.cpp`](../src/json_report.cpp) serializes them. [`report.cpp`](../src/report.cpp) creates the summaries. Collect once and pass the same `Report` to both writers when comparing text and JSON.

- **Exact retention.** `environment.exact_samples_per_region` limits each distribution on each worker and again on merge. Zero selects histograms only. Two workers can each fit within the limit while their merged values overflow it. Read `percentiles_exact` on each distribution to determine which method was used.
- **Environment.** `timestamp_source`, `nanoseconds_per_tick` and `invariant_timestamps` describe time conversion. `measure_one_in` and `interrupted_samples_discarded` are current global settings. Region overrides and buffered sampling intervals are not encoded there. Record those in the experiment notes.
- **Scope.** `events` and `kernel_events` are requested name arrays in the environment. In each region they are maps of ranges. Primary values can include kernel work when combined mode was requested and granted. Separate kernel-only values live under `kernel_events` and `kernel_cycles`. Check `kernel_mode_requested` and `kernel_mode_counted` together.
- **Worker identity.** The top-level `counter_access`, `kernel_mode_counted` and `compensated_cost` describe the first worker's profile. `worker_counters[]` gives each process-local `worker_id`, access, kernel mode, latency count, event counts and per-region coverage. `available` is current or final availability. An event can have earlier readings and no longer be available. A worker's region list includes only regions with eligible samples.
- **Thread counts.** `measured_threads` and `threads_without_counters` include finished threads in the process lifetime. A reset clears finished-worker details but keeps lifetime counts. Do not expect the worker array length to equal the lifetime count after a reset.
- **Ranges and distributions.** `event(...)` and `kernel_event(...)` return a range with `samples`, `minimum`, `mean` and `maximum`. An absent event returns an empty range. `cycles`, `kernel_cycles`, `latency_ns` and `all_latency_ns` also have percentiles and uncertainty fields. The cycles range and distribution describe the same primary values. Do not add them together.
- **Batch diagnostics.** The optional `benchmark` object is supplied by benchmark callers. `warmup_windows` and `warmup_stable` describe warm-up. Given at least 100 samples on each side, `empty_cycles_before` and `empty_cycles_after` are residual medians. `minimum_reliable_cycles = 20 × max(1, before.p90, after.p90)`. Otherwise the three cycle fields are null in JSON. This is a resolution check. The separate [slope result](short-operations.md#quality-labels-and-failure-paths) has its own quality rules.
- **Missing fields.** Inspect `samples` before using a number. Empty distributions can serialize numeric zeros. JSON uses `null` for unavailable MAD, outlier counts and median intervals, and for nonfinite floating-point output. The C++ summary uses flags and sample counts to indicate availability.

## Reproduce the statistics

In schema 2, `p50` aliases `median` in JSON. The additional fields `p95`, `p999` and `p9999` use
the same units and rank rule as `p99`. Old files can lack these fields. The raw API can report a
tail equal to the maximum on small populations. [Snapshot analysis](measurement-quality.md) flags short
tails and the optional paired latency guard requires exact single-operation evidence.

For six illustrative sorted cycle counts `[10, 11, 12, 14, 15, 98]`, the mean is `160 / 6 ≈ 26.67`. Exact percentiles take the value at one-based rank `ceil(p × n)`. The median is the third value, 12. Both p90 and p99 are 98. Six observations give little detail about a tail.

The sorted absolute deviations from 12 are `[0, 1, 2, 2, 3, 86]`. The median absolute deviation (MAD) is 2. An outlier has deviation strictly above `3.5 × 1.4826 × MAD`, about 10.38 here. Only 98 is flagged. It stays in the distribution. When MAD is zero, any nonzero deviation is flagged.

The median interval in `median_ci95` uses one-based ranks `r` and `n + 1 − r`, where `r = max(1, ceil(n / 2 − sqrt(n × ln(40) / 2)))`. At six observations this gives [10, 98]. From six through eleven samples the two endpoints still use the outermost ranks. At twelve they move to the second and eleventh ranks. Below six the field is null. This conservative interval assumes independent, identically distributed samples. A tight interval does not detect systematic error. The CLI uses a [different interval on process pairs](measurement-guide.md#what-the-estimated-detection-floor-means).

[Histogram storage](../src/histogram.cpp) always records the full population. Exact storage keeps at most the configured number of values per distribution and worker, then enforces that limit again during merging. If two workers each contribute 600 observations to a limit of 1,000, each can fit alone but the merged 1,200 cannot. Percentiles then use the full histogram. They never use just the first 1,000. Counts, means and extrema still use the tallies.

The [bucket layout](../src/histogram.h) represents values 0 through 63 individually. It uses 32 buckets for each subsequent doubling. For example, 100 and 101 occupy the same bucket, represented by 101 before clamping to observed extrema. Interval endpoints use outer bucket edges, also clamped. Time conversion happens after the raw-tick statistics. Histogram mode sets `percentiles_exact` to false and leaves MAD and outlier counts unavailable.

## Act on the quality label

`RegionReport::quality()` returns the **first** matching rule. Inspect the individual diagnostics even when an earlier rule wins.

| In order | Condition | Suggested action |
| --- | --- | --- |
| `incomplete` | Operations per sample is zero | Repair incomplete work or use one size per region. |
| `insufficient` | Fewer than 100 accepted valid times | Collect more representative work and check the selection rate. |
| `incomplete` | Timestamp errors, read failures, gaps or any requested event below eligible coverage | Check the worker and event, then isolate the failing group. |
| `incomplete` | Benchmark with primary cycles but no usable residual calibration | Collect enough empty observations on each side. |
| `below_resolution` | Benchmark median cycles below the calibrated minimum | Try a larger repeatable batch. |
| `noisy` | Unstable benchmark warm-up, more than 1% interruptions, nonpositive latency or available primary cycle median, or p90 above 1.25 times its median in either distribution | Check workload mix, warm-up and CPU pressure. |
| `stable` | All checks above passed | Check comparability and repeatability before making a regression decision. |

A variable production workload can legitimately look noisy. For a live service, inspect `all_latency_ns` alongside the filtered values and also measure application-level latency, including queued and skipped work. For an optimization decision, proceed to the [A/A and A/B workflow](measurement-guide.md#run-a-comparison).
