# Measurement quality

Use the regular region API for compensated, aggregated statistics. Use a leaf when the application already
owns the output buffer. To compare builds, start with a fresh [A/A
control](measurement-guide.md#run-a-comparison).

## Leaf measurement API

`<cyclemeter/leaf.h>` exposes four selectable modes through `LeafMode` (`latency`, `cycles`,
`cycles_instructions`, `full`). `leaf_options(mode)` returns an `Options` value whose `events` vector only
requests the counters needed by the chosen mode. Configure the process with this value once before the
first measurement so that unused events are not opened.

`measure_leaf(mode, operation)` runs a synchronous callable once on the calling thread and returns a
`LeafSample`. The three fields `cycles`, `instructions` and `latency_ns` are each
`std::optional<std::uint64_t>`. Exceptions thrown by the operation propagate without a retry. Use a
separate empty callable to quantify the residual cost of this path.

```cpp
#include <cyclemeter/leaf.h>

// Once per process, before starting workers
cyclemeter::configure(cyclemeter::leaf_options(cyclemeter::LeafMode::cycles_instructions));
// On the worker
auto sample = cyclemeter::measure_leaf(cyclemeter::LeafMode::cycles_instructions, [&] { update(); });
if (sample.cycles && sample.instructions)
    save_counts(*sample.cycles, *sample.instructions);
```

Use the union of events required by all workers. `latency` only takes clock readings. `cycles` and
`cycles_instructions` skip both clock reads but read the configured counter group. Select the
corresponding configuration for minimum cost. `full` also measures elapsed time. These raw modes always
execute and attempt to observe one synchronous call. Do not suspend, fork, or nest instrumentation inside
a measured leaf. Outer samples can otherwise include instrumentation work.

### Raw counts and publication

`measure_leaf` returns raw inclusive counts. It does not publish into the process registry and does not
subtract the ordinary BEGIN/END calibration. The application forwards a completed `LeafSample` to its
collector through its own queue or future. The separate `DeferredRecorder` buffers selected samples for
publication into ordinary Cyclemeter regions. Its calibration, selection interval and aggregation do not
apply to raw leaf values.

### Full coverage of a leaf reading

When a mode requests counters, `capture_leaf` reads the registered per-thread group, records the active
CPU and schedule sequence, runs the operation, and then calls `capture_after_block`. A leaf reading is
only written into `LeafSample::cycles` or `LeafSample::instructions` when `cpu_observed` holds and none of
`cpu_migrated`, `schedule_changed`, `counter_read_failed` or `counter_coverage_gap` are set, and when the
matching slot reports `counts()`. Otherwise the optional stays empty. The latency reading from
`steady_clock` is independent of these checks and `latency_ns` is still written when `mode` includes
timing and the end time is not earlier than the start.

## Async request summary API

`<cyclemeter/async.h>` defines `AsyncStage`, which pairs a `request_id` and `stage_id` with the three
steady-clock points `queued`, `started`, `finished` and a `LeafSample work`. All timestamps must belong to
one process.

`measure_stage(request_id, stage_id, queued, operation)` records `started` from `steady_clock::now()`,
invokes `measure_leaf(LeafMode::full, operation)`, then records `finished` from `steady_clock::now()`.

`summarize_request(request_id, submitted, completed, expected_stages, stages)` is intended to be called
after workers have joined. It requires a positive `expected_stages` count matching the vector size,
distinct `stage_id` values, `submitted <= completed`, and for every stage `queued >= submitted`, `queued
<= started`, `started <= finished`, `finished <= completed`, and `request_id` equal to the request
argument. Violations throw `std::invalid_argument`. Arithmetic overflow in a total throws
`std::overflow_error`.

The returned `AsyncSummary` reports `end_to_end`, `total_queue`, `total_worker_time`, and `busy_time`,
which is computed over the union of worker intervals after sorting stages by `started`. `cycles` and
`instructions` start at zero and accumulate the matching optional from each stage.

### Guard when a stage sample is unavailable

`add(sum, value)` resets the running total when the per-stage optional is empty. A single stage without a
counter reading therefore clears only the affected total in `AsyncSummary`, leaving the other total and
every time field intact.

For example, if two workers run during [2, 10] and [6, 12] ns of a 13 ns request, `total_worker_time` is
14 ns, `busy_time` is 10 ns and `end_to_end` is 13 ns. The 4 ns overlap counts twice in worker time.
Worker intervals include measurement overhead and wait time on the worker. Queue times are summed and can
overlap. Use the same steady clock for all timestamps. Pass complete stages through a synchronized
channel, then aggregate once after joining. Keep stages disjoint on each worker. There is no cross-thread
subtraction of PMU values or implicit publication to the region registry.

## `cyclemeter run` for single instrumented workloads

`cyclemeter run -- <application> [args]` launches an instrumented program without a shell, captures its
JSON report from stdout, validates it with `snapshot_rows`, and writes it to `--output` (default
`report.json`). The default `--timeout` is 300 seconds. The output path must not already exist.

`run` also understands `--plan <sampling.json>`. When a plan is supplied, the subcommand loads it,
requires `status == 0` and a `one_in` integer in `[1, 2**32 - 1]`, exports `CYCLEMETER_PILOT_ONE_IN` to
the child, and after parsing the report rejects any mismatch with `environment.measure_one_in`.

## `cyclemeter analyze` for snapshots

`cyclemeter analyze <report.json>` reads a schema 2 report and emits one text row per region and metric.
For each of `cycles`, `latency_ns` and `all_latency_ns` it prints the sample count, whether percentiles
are exact or histogram based, the recorded p50, p90, p95, p99, p99.9, p99.99 and worst, and marks a
quantile `INCONCLUSIVE` when the sample count is below its minimum (10000 for p99.9 and 100000 for
p99.99). It also prints `ipc`, `branch_misses`, `cache_misses` when they can be computed and a collection
row with `operations_per_sample`, `discarded_samples`, `skipped_executions`, `cpu_migrations`. With
`--html <path>` it writes the same rows into a self-contained HTML file. A snapshot shows per-sample
observations only and does not establish a regression.

## `cyclemeter optimize` sampling protocol

`cyclemeter optimize -- <application> [args]` repeatedly launches a cooperating pilot that reads
`CYCLEMETER_PILOT_ONE_IN` from the environment and prints one JSON record to stdout. The record must
contain integer `one_in`, `operations`, `selected`, `valid` fields with `0 <= valid <= selected <=
operations`, positive `elapsed_ns` and `p999_ns`, and must satisfy `selected == 0` when `one_in == 0` and
`selected == operations` when `one_in == 1`.

Options cover `--runtime-budget`, `--tail-budget`, `--coverage`, `--minimum-valid`, `--rounds` and
`--intervals`. The driver rejects a run with fewer than 3 rounds, a non-positive `minimum-valid`, a
coverage outside `(0, 100]`, or an interval outside `[1, 2**32 - 1]`. For every tested interval it
performs at least three paired rounds against a control run with the environment variable set to `0`,
reverses the control order on alternate rounds, and refuses to continue when the control recorded samples
or the operation count changed.

For each paired round `evaluate` computes the runtime shift from `elapsed_ns`, the tail shift from
`p999_ns`, and the valid fraction from `valid / max(1, selected)`. A round passes when the pilot captured
at least 10000 operations, `valid >= minimum`, coverage reaches the target, and both budgets hold. The
frozen interval is the densest tested value that passes in every round. The plan is written to `--output`
(default `sampling.json`) with `one_in`, `status` (`0` when frozen, `3` when inconclusive), the applied
budgets, and the per-round evidence.

### Run a sampling pilot

Build with examples enabled and [install the CLI](../README.md#building-and-testing). Run the following
from the project root with the installation's `bin` on PATH. The example uses a fixed recurrence and
samples the duration of individual calls, including instrumentation, on the outside. Its `valid` count
describes latency coverage. A PMU pilot should count only calls with all required events available.

```sh
cyclemeter optimize --runtime-budget 1 --tail-budget 5 --rounds 4 --intervals 1,10,100,1000 \
  --output sampling.json ./build/examples/cyclemeter_sampling_pilot --pilot
# Continue only if optimize returned 0.
cyclemeter run --plan sampling.json --output report.json ./build/examples/cyclemeter_sampling_pilot
cyclemeter analyze report.json --html snapshot.html
```

For this example each round has 200000 operations. The default floors are 100 valid samples and 99%
coverage of selected calls. Compute p99.9 over **all** operation times in each pilot process, including
unselected calls. Use identical, repeatable inputs and independent processes. A plan applies to that
workload and host only. Repeat on a fresh validation set before adopting a production setting.
The interval stays fixed during subsequent collection. `run` checks the reported global interval.
A per-region override still takes precedence. Running `optimize` repeats the command and all its side
effects, so use a dedicated pilot.

## Precision and tail decisions

```sh
cyclemeter compare './baseline --json' './candidate --json' --precision 0.01 \
  --max-p999-increase 5 --output trial
cyclemeter dashboard trial --output comparisons.html
```

The cycle row includes `interval_radius_pp`, the larger distance from the median to either endpoint.
It is in percentage points. The requested radius and the allowed increase are independent.
For a finite A/A interval with `−100 < L < 0 < H`, the positive magnitudes needed to just touch zero
under a uniform multiplicative shift in B are `−100 L / (100 + L)` for a slowdown and
`100 H / (100 + H)` for a speedup. The shift must strictly exceed the respective boundary to exclude zero.
For example [−1%, +1%] needs a slowdown above 1.0101% or a speedup above 0.9901% (rounded).
An uncentered or degenerate interval reports unavailable. These are retrospective sensitivities,
separate from the existing [empirical power estimate](measurement-guide.md#what-the-estimated-detection-floor-means).
Neither result certifies future precision.

The optional guard adds two rows per region. `p999` uses accepted latency and `all_p999` includes
valid times from interrupted or discarded calls. Set `Options::exact_samples_per_region` high enough
for all workers combined. Each row needs positive, exact p99.9 values from at least 10000 single-operation
samples per process. The comparison uses within-pair relative changes and the existing corrected sign
interval, counting both planned rows even if one is unavailable. A/A must pass both guards before A/B.
Missing tail evidence keeps an otherwise passing comparison `INCONCLUSIVE`. A confirmed A/B regression
still takes priority. The maximum and p99.99 are descriptive. No tail guard can detect a slowdown in
an unmeasured call or guarantee detection of events rarer than its quantile.

IPC uses matched instructions and cycle means with full coverage and a positive cycle denominator.
A drop in IPC alongside a rise in branch misses suggests checking the same workload with a different
branch distribution. A rise in cache misses suggests varying the working set. Neither observation
establishes causation. No observation is discarded or discounted because of these event counts.

`dashboard` scans for `summary.json` under the named directory, orders saved phases by start time,
and renders static HTML. It does not pool estimates, launch applications or alter stored verdicts.
