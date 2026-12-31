# Inside a measurement

[Start here](measurement-guide.md) · [Report reference](report-reference.md) · [Short operations](short-operations.md)

For a synchronous raw reading, [`measure_leaf`](measurement-quality.md#leaf-measurement-api) uses the
calling worker's existing counter group. Counter-only modes skip both clock reads. Latency-only
calls use the steady clock without initializing PMU state. The returned value belongs to the caller.
[Async stages](measurement-quality.md#async-request-summary-api) combine finished local readings after
synchronization. They introduce no global request map or shared publication lock.

Follow the `parse_id` [example](measurement-guide.md#integrate-one-region) through the ordinary region API. The code has three separate lifetimes. The process owns region names and configuration, each measuring thread owns its counters and statistics, and one invocation owns its starting readings. Keeping these apart explains why two threads can share a region but cannot share a beginning and an end.

```text
Process      configure → Registry → Region("parse_id", index)
                                      │
Worker       prepare_region → ThreadContext → RegionSamples[index]
                                      │              ↑
Call         begin → Measurement → user code → end → Sample → publish
                                                     │
Collector    collect_report ← merge worker snapshots ─┘
                   ↓
             Report → write_text_report or write_json_report
```

The [cycle slope estimator](short-operations.md#benchmark-and-benchmark_batches) has its own counter group. The Python CLI launches programs and consumes their JSON. Neither runs automatically when a C++ scope ends.

## 1. Set the counting policy

[`configure`](../src/cyclemeter.cpp) builds an [`EventList`](../src/event_list.cpp). Its order is the slot layout used by every worker. Primary events come first, followed by kernel-only events. For example, primary cycles, primary instructions and kernel-only cycles occupy slots 0, 1 and 2. Slot 2 still means kernel cycles if slot 1 cannot open.

| `Options` member | Default | Effect |
| --- | --- | --- |
| `events` | cycles, instructions, branches, branch misses | Primary events measured in user mode by default. An empty list requests no primary counters. |
| `count_kernel_mode` | `false` | Request combined user and kernel counts for the primary slots. |
| `kernel_events` | Empty | Request separate kernel-only slots. The same event may occur once in each list. |
| `exact_samples_per_region` | 0 | Maximum retained values per distribution, also applied to the merged result. Histograms are always updated. |
| `measure_one_in` | 1 | Average interval between selected calls for the ordinary per-thread sampler. |
| `discard_interrupted_samples` | `true` | Exclude observations flagged as interrupted from primary statistics. Valid times still contribute to `all_latency_ns`. |

A zero sampling interval, more than six total slots, duplicates within one scope, or combined counting together with separate kernel events throw `std::invalid_argument`. Supply all the options you want to keep on each call. The first ordinary thread context freezes the ordered event lists, the counting scope (including `count_kernel_mode`) and the exact sample capacity. Changing any of these later throws `std::logic_error`, even after `reset()`. The last two rows can change while recording. For like-for-like comparisons keep them fixed. The environment records their current values only.

[`Registry::region`](../src/registry.cpp) looks up the name under the registry mutex. New entries own a copy of the name and have a permanent index. Two hidden indices hold calibration data. A region can appear with zero samples even if it has only been registered. Reuse a small set of stable names. A label containing a fresh request ID creates a new region and new worker storage as it is used.

## 2. Prepare each worker

[`ThreadContext::current`](../src/thread_context.h) lazily creates the calling thread's context. [`create_for_calling_thread`](../src/thread_context.cpp) sets the thread-local pointer before calibration so that calls made during calibration reuse it. The worker then attaches to the registry and receives a process-local ID.

`prepare_region` runs this setup and allocates that worker's table for the region. It records no user observation and consumes no sampling choice. Preparing a region on the main thread does not prepare the workers. A first nested registration or allocation can mark an already open outer observation as disturbed. Prepare the inner and outer regions on each worker before the measured loop when that first call matters.

### Which hardware values can this thread read?

The performance monitoring unit (PMU) provides hardware event counts. [`platform.h`](../src/platform.h) selects Linux perf for a native Linux build. Other systems and forced portable builds use the [latency-only implementation](../src/portable/counter_group.h). A valid clock does not imply a working PMU.

[`CounterGroup::open`](../src/perf_events/counter_group.cpp) requests events with `perf_event_open` for the calling thread on any CPU. It excludes hypervisor events. The first successfully opened event leads a pinned group. “Pinned” requests PMU scheduling while the thread runs. It does **not** fix the thread to a logical CPU. The CLI uses `taskset` separately for that.

1. An event can fail to open independently. The group remembers each successful slot in group order. The leader needs a mapped metadata page even for system calls so its sequence can be observed. If mapping it fails the group closes.
2. If combined counting opens nothing, Cyclemeter retries with user-only events (`exclude_kernel`). With separate user-only and kernel-only slots, a failed initial group read triggers another attempt with just the user-only slots. The counting scope and the read backend (`user_space` or `system_call`) are independent choices. Inspect actual worker scope and per-event coverage. A requested event may still be missing.
3. The system-call path reads the leader once per snapshot, retrying `EINTR`. It checks the byte count, group count and running time, then maps the returned values back to slots. A malformed or failed read disables this group's access. Later observations may have latency alone.
4. On x86-64, direct `RDPMC` reads require a mapped page with user access for every opened event. Automatic selection compares the fastest of eight trials per method. Direct reads must all succeed and win. `CYCLEMETER_COUNTER_ACCESS=user_space` or `system_call` requests a method before setup. A request cannot provide missing access. Check the report.
5. [`read_page`, `read_pair` and `read_in_user_space`](../src/perf_events/counter_group.h) check the metadata sequence, access bit, hardware index and width. They read the hardware index minus one, sign-extend the value to the advertised width and add the kernel offset. An odd sequence or unusable metadata can fail a snapshot. A changed sequence across the read triggers another page read. A failed direct snapshot drops that observation's counts without changing methods mid-window.

Dense slots **0 and 1** form the first pair. With exactly **0 through 3** active, `read_four` reads a second pair for slots 2 and 3. Each pair loads both descriptors, issues an `LFENCE` before each `RDPMC` and checks the two sequences again. If either changed, the pair retries through individual page reads. Only the group leader provides the coverage gap (`time_enabled - time_running`), including on retry. A failure in either pair invalidates the counter snapshot. The four counter values correspond to successive instants.

Two available events in slots 0 and 2 use the general path. No path assumes which events these slots mean. Hardware counters run across calls. Cyclemeter subtracts snapshots instead of resetting the PMU at each boundary.

### How is the instrument calibrated?

[`measure_instrument_cost`](../src/thread_context.cpp) temporarily forces selection on every call and starts with zero correction. It uses hidden regions and restores the thread's sampling state afterwards.

| Calibration work per thread | What the result estimates |
| --- | --- |
| 256 empty begin/end pairs | Minimum observed latency ticks and minimum count for each slot, independently |
| 64 outer rounds with a measured empty pair inside | Extra counter cost an enclosing region sees per inner measurement |
| 64 outer rounds with 64 skipped pairs inside each | Extra latency and counts for a group of skipped pairs |

The minimum for each field may come from a different round. Calibration estimates recurring overhead. It cannot reverse compiler choices, cache effects, contention or delays caused by data collection. Distinguish this estimate from the cost of running an entire instrumented application. The [quality study](benchmarks/quality/README.md) measures capture, complete empty pairs and whole-tick latency separately.

## 3. Choose and enter the block

[`cyclemeter.h`](../include/cyclemeter/cyclemeter.h) exposes the entry points. The macro name is stringified and its region reference cached in a local static. Using the same name at separate sites intentionally pools their data. Within one lexical scope the generated variable names must also be unique.

| Entry | Exit and consequences |
| --- | --- |
| `CYCLEMETER_BEGIN(id)` | Reach `CYCLEMETER_END(id)` exactly once on the same thread in the same scope. A return or exception can bypass it. |
| `CYCLEMETER_SCOPE(id)` or `ScopedMeasurement guard(region)` | Destruction closes the observation, including normal return and C++ exception unwinding. A thrown operation can therefore contribute a regular, partial-work observation. |
| `begin_measurement()` | Keep its `Measurement` unchanged and pass it to `end_measurement(region, begin)` once. The region is supplied at exit. |
| `ScopedMeasurement guard(region, n)` | Same lifetime, with a separate sampling countdown for this worker and region. Zero throws. |
| `DeferredRecorder::measure` | Runs the callback once on valid use, then queues a selected sample. Publication happens later. See [deferred recording](#6-defer-publication-when-needed). |
| `measure_batch` | All repetitions share a window. A selected throwing batch closes with zero operations and is discarded. [Batch details](short-operations.md#measure_batch). |

`CYCLEMETER_DISABLE=ON` defines `CYCLEMETER_DISABLED` for linked targets. This removes the measurement macros and disables the opt-in pass. Direct C++ calls such as `ScopedMeasurement` still do work.

For automatic instrumentation, [`CYCLEMETER_FUNCTION`](../include/cyclemeter/compiler.h) marks a function. The [LLVM pass](../compiler/instrumentation_pass.cpp) inserts registration and entry/exit calls. [`cyclemeter_compiler_resolve_v2`](../src/compiler_instrumentation.cpp) caches the permanent region pointer. Failed resolution leaves the cache empty for a later call. [`cyclemeter_compiler_enter_v2` and `cyclemeter_compiler_leave_v2`](../src/cyclemeter.cpp) carry the thread and starting measurement across the invocation. An unresolved region has no active thread. The exit then does nothing. See [build instructions and unsupported functions](compiler-instrumentation.md).

### Which calls get sampled?

[`ThreadContext::begin`](../src/thread_context.h) consults a countdown shared by ordinary regions on that worker. `begin_sampled` uses a countdown stored with one worker's region. A recorder owns its own countdown. They draw gaps from the worker's pseudo-random state. A new interval replaces the remaining gap for that sampler.

For interval N, `executions_to_skip_next` multiplies a 31-bit draw by `2 × N − 1` and shifts the product right by 31 bits. This produces a gap between zero and `2 × (N − 1)` inclusive. Rounding makes the probabilities approximate. For more than 2³¹ possible gaps some cannot occur.

With interval 3, a draw skips between 0 and 4 calls before selecting the next. For example, gaps 2, 0, 3 select calls 3, 4 and 8. The first call can be skipped. There is no quota per region or per reporting interval. At interval 1 the gap is always zero. Skipping a measurement never skips the user's operation. An ordinary skipped exit increments `skipped_executions` without a counter or clock observation.

## 4. Capture two boundaries

[`start_measurement`](../src/thread_context.h) saves nesting and disturbance counters. [`capture_before_block` and `capture_after_block`](../src/capture.h) surround the user's code with the following readings, in order.

```text
CPU  schedule sequence  PMU start    time start
                                         │
                                  application work
                                         │
CPU  schedule sequence  PMU end      time end
 ↑            ↑            ↑             │
 └────────────┴────────────┴─────────────┘  exit reads from right to left
```

The clock sits inside the counter reads to keep an expensive system call out of the measured latency. The PMU interval includes clock-reading work. The CPU checks sit outside both windows. A different observed CPU, a changed schedule sequence or a change in the worker's disturbance counter can flag an interruption. Equal CPU IDs cannot rule out migration away and back. A sequence change indicates a metadata update. It does not identify the exact scheduler event.

`gap = time_enabled − time_running` comes from the group leader. If the starting gap is 300 and the ending gap is also 300, the earlier gap alone does not invalidate this measurement. If it grows to 320, the readings no longer cover the full window. Cyclemeter omits those counts instead of scaling them. A backward timestamp independently invalidates latency. [Sample accounting](report-reference.md#account-for-every-execution) shows how these cases combine.

### Convert ticks into elapsed time

| Build | Timestamp path | Conversion during report collection |
| --- | --- | --- |
| Native x86-64 | `LFENCE; RDTSC; LFENCE` at entry and `LFENCE; RDTSC` at exit | Reference elapsed ns divided by elapsed TSC ticks |
| Native Apple Silicon | `mach_continuous_time` | Mach timebase numerator divided by denominator |
| Other or forced portable | `steady_clock` expressed in nanoseconds | 1 ns per stored tick |

[`timestamp.h`](../src/timestamp.h) selects the clock independently of PMU access. On x86-64 [`TimestampClock::now`](../src/timestamp_clock.cpp) tries five reference-clock brackets around a tick read and keeps the narrowest midpoint. The reference is `CLOCK_MONOTONIC_RAW` on Linux and `steady_clock` elsewhere. The comparison starts at clock construction. Early collection can wait for the rest of a 20 ms window.

On Linux x86-64 a shorter window requires an invariant TSC, increasing readings, the same known CPU and a [bracket error check](../src/timestamp_clock.h). Sum the two half-bracket widths rounded up separately. The elapsed reference time must be at least 100,001 times that sum. This bounds the midpoint contribution to the conversion error. It gives no accuracy guarantee for an individual code block. Never substitute a TSC tick count for the `cycles` event.

## 5. Remove estimated overhead and publish

[`ThreadContext::end`](../src/thread_context.h) builds a [`Sample`](../src/sample.h). For an ordinary nested observation it estimates time spent in inner instrumentation and subtracts the calibrated counter cost per inner pair. For skipped pairs it scales the 64-pair calibration with rounding. `publish` subtracts the worker's own empty-pair cost. Corrections saturate at zero. An outer region still includes the **work** done by its nested regions. Summing child and parent costs double counts that work.

Consider an illustrative outer block with one measured child and no skips. The raw latency is 600 ticks. Inner instrumentation used 40 ticks and the outer empty cost is 20 ticks. The corrected latency is 540 ticks, or 270 ns at 0.5 ns per tick. With 1,500 raw cycles, an enclosed-pair estimate of 90 and an empty cost of 30, the cycle sample is 1,380. A raw count of 25 with a correction of 30 would become a measured zero. An unavailable counter would contribute **no observation**.

[`RegionSamples::record`](../src/region_samples.h) counts diagnostics before applying the discard policy. Accepted slots update [count, sum and extrema](../src/statistics.h). Latency and cycle distributions also update [histograms](../src/histogram.h). There is no per-invocation timeline in a region report.

### How two workers contribute to one region

Suppose worker A records two eligible calls with cycle counts 100 and 120.
Worker B records eight eligible calls, of which six supply 200 cycles each.
[`merge_values`](../src/region_samples.cpp) adds the workers' sample counts
and sums. The region has ten eligible calls, eight cycle readings and a mean
of `(100 + 120 + 6 × 200) / 8 = 177.5` cycles. Its cycle coverage is 80%.
Worker B alone has 75% coverage. Averaging the two worker means would give
155 cycles and give disproportionate weight to worker A.

If A and B used different batch sizes for the same region, the merged
`operations_per_sample` becomes zero. The [quality check](../src/report.cpp)
then returns `incomplete`. Keep different batch sizes in separate regions
when a per-operation result is needed.

## 6. Defer publication when needed

[`DeferredRecorder`](../src/cyclemeter.cpp) preallocates a circular queue. It requires its owning thread and a leaf operation. `start` rejects a different worker or an already open measured block with `std::logic_error` before running the callback. Zero capacity or interval throws `std::invalid_argument` at construction. Construction after the worker context has been destroyed throws `std::logic_error`. A selected callback that throws or completes a nested measured or skipped pair produces an incomplete sample. The exception, if any, propagates. The discard policy is captured at finish.

With capacity 2 and interval 1 the following sequence assumes three valid completions.

| Action | Published | Pending, oldest first |
| --- | --- | --- |
| Measure A | None | A |
| Measure B | None | A, B |
| Start C | A | B |
| Finish C | A | B, C |
| Owner calls `flush()` | A, B, C | None |

When the queue is full, `start` calls `drain(1)` before it checks the sampling countdown. This can publish the oldest entry even if the new call will be skipped. Entries from an earlier reset generation are dropped. A true return from `measure` means selected. Only publication makes that sample visible, and filtering may still discard it. Owner destruction flushes pending entries. Calling `flush` from another thread cannot drain the queue. For a final report, arrange a worker-side flush and join or synchronize the workers before collecting.

The [periodic reporter test](../tests/report_test.cpp) uses `DeferredRecorder(block, 1U, 4U)`. The first argument after the region selects every call. The second allows four pending completions. Calls 1 through 4 fill the queue. Each of the next 11 calls publishes just one earlier entry. A poll after call 15 sees **11** observations. After the recorder is destroyed on its owning worker, the next cumulative report sees **15**.

The filter saved by `finish` controls interrupted samples. There is also an unconditional exclusion. On a selected exception or a completed nested measurement pair, `finish` sets the operation count to zero. When [`RegionSamples::record`](../src/region_samples.h) sees that zero, it marks the region incomplete and increments `discarded_samples` even with `discard_interrupted_samples = false`. Valid time can still appear in `all_latency_ns`. Use a separate region for an independent retry when its quality needs to be assessed separately.

## 7. Collect, reset and shut down

[`collect_report`](../src/report.cpp) describes the environment and asks [`Registry::merged_samples`](../src/registry.cpp) for totals. The registry mutex protects registration, worker membership, table growth and traversal. Each worker writes its own table. [`SingleWriterValue`](../src/single_writer_value.h) uses relaxed atomic fields. Its load-then-store updates rely on one writer.

During publication an odd version marks an update and an even version closes it. [`RegionSamples::snapshot`](../src/region_samples.cpp) holds the table mutex, requests a pause and checks for an unchanged even version around its copy. A writer already in flight can force a retry. A writer that observes the copy request can wait on that mutex. Ordinary recording usually avoids locking, but a collector can delay a worker. The registry can acquire a table lock while merging. Allocation and generation clearing finish their individual table work before registry operations. User operations run outside these snapshot locks.

A snapshot combines tables taken at different times. The skip counter updates independently. Environment fields and merged totals can also reflect different instants. Use a worker barrier for an exact application phase boundary. `PeriodicReporter` collects cumulative reports when polled. It owns no timer thread. Subtracting two cumulative medians cannot yield a window median.

- **Worker exit.** Detaching removes the live context and merges current-generation results into finished-worker totals under the registry lock. Later measurements during that thread's teardown are dropped. Finished workers remain visible until reset.
- **Reset.** `forget_samples` clears finished details and advances a generation. A worker clears stale tables when it follows the new generation. Old pending recorder entries are dropped. An ordinary open block can finish after reset and publish in the new generation. Reset between completed phases. It keeps region names, counting choices and lifetime thread counts.

  For example, suppose a worker begins an outer region, another thread calls `reset()`, and the worker then ends the region. `ThreadContext::end` checks for disturbances before `record` follows the new generation. If the worker first notices the reset in that `record` call, it can retain the outer sample. The deciding factor is when the owner first clears its stale tables.

  In [`ResetInsideABlockLeavesThatSampleOut`](../tests/threads_test.cpp), the **same thread** opens the outer block, calls `reset()` and completes an inner measurement before closing the outer block. Publishing the inner measurement calls `start_generation`. Clearing the tables disturbs the still-open outer block. Its report has one interrupted sample and zero accepted `latency_ns` samples under the default filter.
- **Fork.** On supported Unix builds the child handler abandons inherited counters, removes other workers, clears inherited samples and advances the sample generation. If the forking thread was registered as a measuring worker, it reopens and recalibrates its counters after the registry lock is released. Otherwise the child starts with no registered workers. An ordinary block spanning that reopen cannot subtract the parent's counters from the child's. Avoid crossing a fork in measured work.

## Find the corresponding tests

| Question | Executable examples |
| --- | --- |
| Do nested measurements, disabled macros and interrupted windows behave differently? | [Measurement](../tests/measurement_test.cpp) · [Disabled macros](../tests/disabled_macros_test.cpp) |
| Do requested slots and scopes match the report? | [Custom events](../tests/custom_events_test.cpp) · [Combined](../tests/kernel_mode_test.cpp) · [Split](../tests/split_counters_test.cpp) |
| What happens to pending samples, skips or worker state? | [Sampling](../tests/sampling_test.cpp) · [Threads](../tests/threads_test.cpp) · [Fork](../tests/fork_test.cpp) |
| What counts as a coherent copy or an exact percentile? | [Region tables](../tests/region_samples_test.cpp) · [Exact samples](../tests/exact_samples_test.cpp) · [Reports](../tests/report_test.cpp) |
| How does the compiler path preserve an exit? | [Compiler integration](../tests/compiler_instrumentation_test.cpp) |
| How are changes estimated and compared? | [Short operations](../tests/short_benchmark_test.cpp) · [Comparator](../tests/compare_reports_test.py) · [CLI](../tests/cli_test.py) |

See [building and testing](../README.md#building-and-testing) for dependencies and test commands. A portable build can exercise accounting and report logic. It cannot demonstrate PMU access on a particular Linux host.
