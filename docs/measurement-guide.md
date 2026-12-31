# How Cyclemeter measures a change

Cyclemeter answers two questions about a named block of C++ code. How much time elapsed on the calling thread? How much processor work did that thread do? A thread waiting on a lock can take longer while retiring fewer instructions. A faster CPU can finish the same work in less time. Start by deciding which question matters.

| What you need | Where to start | What you get |
| --- | --- | --- |
| A first working measurement | [Build and read the example](#build-and-read-the-example) | Text and JSON from a real C++ program |
| An instrumented application | [Integrate one region](#integrate-one-region) · [LLVM pass](compiler-instrumentation.md) | One observation per selected execution |
| The code behind a number | [Inside a measurement](measurement-internals.md) | Source walkthrough from registration to worker exit |
| Help interpreting missing or noisy results | [Read the report](report-reference.md) | JSON fields, calculations, edge cases and diagnostic steps |
| A very small repeatable operation | [Short operations](short-operations.md) | Batches, cycles per operation and within-process estimates |
| A production hot loop | [Sampling and snapshots](#sample-a-hot-loop-and-collect-snapshots) | Bounded buffering and explicit publication |
| A regression decision | [Run a comparison](#run-a-comparison) · [Decision rules](#decide-whether-a-change-is-real) | A repeatability control, paired changes and exit status |
| Evidence for published numbers | [Benchmark index](benchmarks/README.md) · [Quality study](benchmarks/quality/README.md) · [Tuning](benchmarks/tuning/README.md) · [Branch misses](benchmarks/execution-variance/paired/README.md) | Workloads, hardware, methods and limits |

## Build and read the example

Run these commands from the repository root with CMake 3.16 or newer, a C++17 compiler and a single-configuration build tool. Use Python 3 for the command-line tools. The example and library work without Linux hardware counters.

```sh
cmake -S . -B build-guide -DCMAKE_BUILD_TYPE=Release \
  -DCYCLEMETER_BUILD_EXAMPLES=ON -DCYCLEMETER_BUILD_BENCHMARKS=OFF \
  -DCYCLEMETER_INSTALL=ON -DCMAKE_INSTALL_PREFIX="$PWD/install-guide"
cmake --build build-guide --parallel 2
cmake --install build-guide
./build-guide/examples/cyclemeter_basic_usage
./build-guide/examples/cyclemeter_basic_usage --json > example.json
python3 -m json.tool example.json
./install-guide/bin/cyclemeter doctor
```

On Apple Silicon, if CMake targets Intel but your dependencies are native, add `-DCMAKE_OSX_ARCHITECTURES=arm64` to both configure commands for the library and your application. This also applies to the GoogleTest build when enabling tests.

The two example commands start separate processes. Their numbers can differ. In [basic_usage.cpp](../examples/basic_usage.cpp), the vector of 4,096 integers is built once, before the loop. Each of 10,000 iterations visits two regions.

1. `sum_of_squares` starts after `CYCLEMETER_BEGIN` takes its readings. The call and the addition to the checksum are inside the boundaries. The vector initialization is outside.
2. `reverse_numbers` starts at `CYCLEMETER_SCOPE`. The temporary vector is constructed **after** the guard. C++ destroys it **before** the guard, so allocation, copying, checksum update and destruction all contribute. To exclude destruction, use a previously allocated output buffer and measure only the operation that fills it.
3. Collection and printing run once after the loop. For each region expect 10,000 published attempts with default sampling. Add `counter_eligible_samples` and `discarded_samples` to check. Check `latency_ns.samples` and `cycles.samples` separately.

On Apple Silicon expect `mach_continuous_time` and unavailable hardware counters. Add `-DCYCLEMETER_FORCE_PORTABLE=ON` at configure time for a `steady_clock` build. On Linux inspect the probe's valid sample counts. The doctor can exit successfully after diagnosing zero usable counters. You can still learn the comparison workflow from the [recorded example](#run-a-comparison).

## Integrate one region

Here is a complete small application. Save it as `main.cpp` next to the following `CMakeLists.txt` in a new directory named `guide-app` under the checkout. It measures an integer conversion, including assignment of the conversion result. Input selection, validation and output stay outside. Real benchmarks should use representative inputs and check the optimized code.

```cpp
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <charconv>
#include <cstdint>
#include <iostream>
#include <string_view>
#include <system_error>

int main(int argc, char** argv)
{
    const std::string_view input = argc > 1 ? argv[1] : "42719";
    cyclemeter::Options options;
    options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    options.exact_samples_per_region = 1000;
    cyclemeter::configure(options);

    auto& parse = cyclemeter::region("parse_id");
    cyclemeter::prepare_region(parse);
    std::uint64_t checksum = 0;
    const char* const end = input.data() + input.size();
    for (int i = 0; i < 1000; ++i)
    {
        unsigned value = 0;
        std::from_chars_result result{};
        {
            cyclemeter::ScopedMeasurement measure(parse);
            result = std::from_chars(input.data(), end, value);
        }
        if (result.ec != std::errc{} || result.ptr != end)
            return 1;
        checksum += value;
    }
    std::cerr << "checksum " << checksum << '\n';
    cyclemeter::write_json_report(std::cout, cyclemeter::collect_report());
}
```

```cmake
cmake_minimum_required(VERSION 3.16)
project(guide_app LANGUAGES CXX)
find_package(cyclemeter CONFIG REQUIRED)
add_executable(guide_app main.cpp)
target_link_libraries(guide_app PRIVATE cyclemeter::cyclemeter)
```

From the checkout root, use the installation created above.

```sh
cmake -S guide-app -B build-app -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$PWD/install-guide"
cmake --build build-app --parallel 2
./build-app/guide_app 42719 > parse.json
```

Expect `checksum 42719000` on standard error and one JSON document on standard output. Passing `42x` exits with status 1 before producing a report. This is an application error. A comparison runner treats a failing process as a failed measurement. To study invalid records, count expected failures explicitly and make both programs process the same input set.

Run the [JSON inspection script](report-reference.md#walk-through-a-real-file) on `parse.json` to check the population.

The operation is intentionally small. A zero corrected count or a median near the empty cost is a reason to try [batching](short-operations.md). An exact median describes the retained observations. It cannot remove instrumentation bias.

### When the median is zero

In one native Apple Silicon run of this example the report showed all 1,000 valid times, an exact median of 0 ns and no cycle readings. The same run reported about 41.67 ns per clock tick. The two zeros below have different meanings. These are observations from that run, not expected performance values.

```text
latency_ns.samples  1000    latency_ns.median  0    percentiles_exact  true
cycles.samples         0    counter_access     unavailable
```

The first line means at least half the corrected intervals were zero at the clock's resolution. The second means there is no cycle estimate. To make more work visible between clock readings, add `#include <cyclemeter/benchmark.h>` to `main.cpp` and replace the entire outer `for` loop with the following. Keep the checksum and report statements after the loop.

```cpp
    for (int i = 0; i < 1000; ++i)
    {
        cyclemeter::measure_batch(parse, 64, [&] {
            unsigned value = 0;
            const auto result = std::from_chars(input.data(), end, value);
            if (result.ec != std::errc{} || result.ptr != end)
                throw std::invalid_argument("expected an unsigned integer");
            checksum += value;
        });
    }
```

Rebuild with `cmake --build build-app --clean-first --parallel 2` and run `./build-app/guide_app 42719 > batch.json`. The valid input now produces `checksum 2734016000` and 1,000 attempts of 64 operations each. Divide `latency_ns.mean` by 64 for average nanoseconds per operation in this loop. This version includes validation, accumulation and loop overhead. Its p99 is for a **batch**. In the same local exercise the batched median was 250 ns and the mean was 251.25 ns, or about 3.93 ns per conversion including the surrounding work. The two versions illustrate resolution and cannot serve as an equal-work A/B pair. For this exercise use valid input. An invalid conversion in the replacement loop throws and the example has no exception handler.

## From a C++ scope to one observation

```cpp
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

void handle_message()
{
    CYCLEMETER_SCOPE(parse);
    // Parse one complete message here.
}
```

A name identifies a shared region. A measurement belongs to the calling thread. An ordinary scope closes on a normal return or exception. A measured return expression runs before scope destruction. Do not move a measurement between threads or span a coroutine suspension that can resume elsewhere. Measure each synchronous stage separately and use an application clock for end-to-end queueing latency.

On Linux the [counter group](../src/perf_events/counter_group.cpp) opens hardware events for the current thread. Cycles are processor work while the thread runs under the chosen counting policy. Latency includes time spent waiting. A CPU can change frequency, retire several instructions in a cycle or stall on a cache miss. Identical instruction counts can therefore have different latencies and cycle counts. A portable run supplies latency only.

```text
entry   CPU → schedule sequence → counters → start timestamp
                                      work
exit    end timestamp → counters → schedule sequence → CPU
                 ↓
         validation → cost correction → region statistics
```

[Capture](../src/capture.h) places the clock inside the counter window. With mapped counters on x86-64, the [direct read path](../src/perf_events/counter_group.h) handles dense groups of two or four events in pairs. It loads both metadata pages of each pair before issuing the two ordered RDPMC instructions. It checks access, width, slot index and both sequence numbers. A changed sequence triggers another read through the per-page path. Each raw value is sign-extended to the advertised width and combined with its kernel offset. See the [Linux perf interface](https://man7.org/linux/man-pages/man2/perf_event_open.2.html). The group can use a system call when direct access is unavailable.

The ending value minus the starting value gives a raw count. The ordinary measurement path compensates for nested measurements and subtracts a calibrated empty-instrument estimate, saturating at zero. This cannot undo changes to cache state or scheduling. A zero after subtraction is weak evidence for very small blocks. Batch repeated work and check that the batch does not change the workload.

A change in the perf metadata sequence, observed migration or instrument disturbance can mark a sample interrupted. Such samples are discarded by default. A failed read or coverage gap can leave latency available while removing the hardware counts. Compare eligible samples with event coverage. Equal CPU IDs at the boundaries cannot rule out a round trip between them.

## Run a comparison

First try the recorded parser experiment on any supported development machine with Bash and Python. Use a fresh output path each time.

```sh
bash examples/parser_demo/run.sh --recorded guide-preview
```

Open `guide-preview/report.html`. This renders two saved summaries without running the workload. In the [recorded A/A control](../examples/parser_demo/recorded/aa.json), the cycle interval [−0.097%, +1.948%] includes zero and fits inside ±10%. The instruction interval passes too. In the [recorded A/B result](../examples/parser_demo/recorded/ab.json), the median change is +29.61% and even the lower bound of +27.50% exceeds +10%. Twelve pairs therefore give a cycle regression. Rendering a historical regression can itself succeed with exit code 0.

The recorded candidate **added** a digit scan. The live example **removes** that extra pass. These experiments have opposite directions. For the current implementation on Linux with working counters, run one or both commands from the checkout root.

```sh
bash examples/parser_demo/run.sh guide-live
bash examples/parser_demo/run.sh --stages guide-stages
```

The [driver](../examples/parser_demo/run.sh) builds the library, installs it, builds both [parsers](../examples/parser_demo/parser.cpp) against it and runs the comparison. The whole-parser region is `parse_records`. The staged version measures `find_commas`, `validate_digits` and `convert_numbers` in separate passes. Their data locality differs, so adding stage medians does not recover the whole-parser median. Use the checksums to check equal work before interpreting the changes.

Both live modes need Linux. The script builds just the selected pair and runs the comparison without invoking CTest. To check the [shared validation cases](../examples/parser_demo/parser_validation_cases.h) for both pairs, build all four targets in the existing example directory and run the registered tests. Substitute `guide-stages` if that is the run directory you used. The recorded preview creates no build directory.

```sh
cmake --build guide-live/example --config Release
(cd guide-live/example && ctest -C Release --output-on-failure)
```

For your own comparison, replace the two command strings below with instrumented programs that emit one JSON report each. Use the same input, compiler options, region names, event scopes, sampling policy and batch sizes. Select a CPU after checking the machine. Each command is split into arguments and launched without a shell. Keep pipes, redirection and environment assignments outside the command strings.

```sh
./install-guide/bin/cyclemeter doctor --cpu auto
./install-guide/bin/cyclemeter compare './baseline --json' './candidate --json' \
    --cpu auto --region work --max-cycles-increase 0.1% --precision 0.05% --output comparison
```

The example limits are illustrative. Defaults allow a 5% cycle increase and a 1% instruction increase, with no precision gate. `--precision` requires exact cycle percentiles in every selected report. Choose `exact_samples_per_region` for the **merged** count. The default per-process timeout is 300 seconds. Repeat `--region` to select more names. Without it, the comparator selects baseline regions with measured primary cycles or instructions.

### Follow one pair through the tools

1. [cyclemeter_cli.py](../tools/cyclemeter_cli.py) fixes a CPU for this comparison. It starts with two copies of the baseline. A/B starts only after A/A passes. Separate invocations of `doctor --cpu auto` and `compare --cpu auto` can select different CPUs.
2. [run_pairs.py](../tools/run_pairs.py) runs before then after on odd pairs and reverses the order on even pairs. It pins each process with `taskset`, adds host and run metadata and saves files such as `aa/001-before.json`. The side labels retain their meaning when the order reverses. `run.elapsed_ns` includes process startup and shutdown.
3. [compare_reports.py](../tools/compare_reports.py) validates regions, batch sizes, required samples, kernel modes and coverage. Paired checks also compare settings, including host, worker backends and exact versus histogram cycle percentiles. The runner fingerprints the executable at the front of each command. An unchanged interpreter or wrapper does not verify its script, input files or libraries. Preserve those separately.
4. For each selected region and pair, take **median cycles** and **mean instructions** from each process. For a positive baseline A, the change is `100 × (B − A) / A`. For example, 20,000 to 20,060 cycles gives +0.30%. Two zeros give zero change. A positive value after zero gives an unbounded increase. Check resolution before interpreting either case.
5. Each row uses the median of those paired percentages. For an even pair count this averages the two central percentages. Computing a percentage from the medians of the two process populations can give a different answer. By default, latency and miss rates only help explain a result. The optional [p99.9 guard](measurement-quality.md#precision-and-tail-decisions) adds two latency decisions per region.

`cyclemeter compare` explicitly requires at least one sample of both primary cycles and instructions per selected region on each side. The lower-level comparator accepts a baseline with only one of these metrics. The candidate must supply each measured baseline metric and both sides must meet any extra `--require-event` rules. By default a drop in known coverage fails comparison, including the weakest worker when reported on both sides. Equally partial coverage can pass this check. Inspect the percentages even after an OK. For explicit gates such as `--min-counter-coverage 100`, `--require-stable` or kernel-only comparison, use the [lower-level tools](../README.md#comparing-two-runs). A single `cyclemeter-compare` comparison of two JSON files does not perform an A/A control. `cyclemeter-run` collects a fixed number of pairs for the lower-level comparator.

## Diagnose the host

* Auto selection measures three 100 ms windows. For each allowed CPU it sums that CPU's busy percentage with its visible SMT siblings in each window. It prefers known topology, then lower peak family load, lower total family load, lower total individual load and lower CPU number. A family must have data throughout. An explicit CPU bypasses ranking and must be allowed.
* The doctor takes a separate 250 ms snapshot on Linux and probes 256 blocks. At least 10% load on the CPU or its busiest visible sibling and at least 5% absolute endpoint frequency movement raise advisory warnings. These are diagnostic heuristics. A short sample can miss bursts or include unrelated work.
* Comparison diagnostics count processes with a sibling or frequency warning. Activity on the measured CPU during the workload is expected. Missing data do not establish a quiet core. The flags never remove a pair or modify a verdict.
* For branch diagnostics request `branches` and `branch_misses`. For cache diagnostics request `cache_references` and `cache_misses`. Add each pair to cycles and instructions in a separate run if the PMU is short on counters. The rate is 100 times the mean misses divided by the mean references. Both events need full eligible coverage, positive references and a rate in [0, 100] in every report. The diagnostic shows the median of within-pair rate differences in percentage points. It can differ from the difference of the medians. Confirm a suspected cause with a controlled code change.

See [single-run analysis and sampling](measurement-quality.md) for `run`, `analyze`, `optimize` and `dashboard`.

## Decide whether a change is real

Each pair contributes one percentage change per row. The interval assumes independent pairs. The CLI first compares the baseline with itself (A/A). Only a successful calibration permits a comparison with the candidate (A/B). The planned checkpoints are 12, 24, 48 and 96 pairs up to the configured maximum. Each checkpoint reuses the earlier pairs in that phase. An unresolved checkpoint can continue to the next planned size. The default maximum is 48 per phase.

| Stage | Decision |
| --- | --- |
| A/A | Every metric needs an interval containing zero and lying entirely within its symmetric tolerance. A consistent bias inside the tolerance can still fail calibration. |
| A/B | A lower endpoint strictly above the allowed increase confirms a regression. An upper endpoint at or below the limit passes. A straddling interval stays INCONCLUSIVE. |
| Precision | For cycles, either endpoint farther from the median than the requested precision makes that row INCONCLUSIVE. A confirmed instructions regression still counts. |

The precision check runs first for each cycle row. A nonfinite median also fails that check. At an A/B checkpoint, a confirmed regression in any other row takes priority over an unresolved row. If no row confirms a regression, any unresolved row keeps the phase inconclusive. A/A cannot return a regression verdict. Failure to establish repeatability leaves A/B unmeasured.

The automated comparison exits with the following statuses.

| Code | Result | What to do |
| --- | --- | --- |
| 0 | `OK` | Every row passed the chosen limits. This does not prove a speedup. |
| 1 | `REGRESSION` | At least one A/B row confirmed a regression. Inspect its region, metric and limits. |
| 2 | `NOT COMPARABLE` or execution error | Read `problems` or standard error. Fix the inputs, coverage or command before retrying. |
| 3 | `INCONCLUSIVE` | The control or a comparison row remains unresolved and no row established a regression. Inspect the spread and planned pair budget. |

For example, a cycle interval of [+0.03%, +0.08%] straddles a +0.05% limit. The correct result is INCONCLUSIVE even when the median exceeds the limit.

After phase evaluation the CLI saves A/A in `aa/summary.json`, phase data in `aa/` and, when run, `ab/`, plus the final `summary.json` and standalone `report.html`. Check `phase` first. An A/A-only summary says nothing about the candidate. Setup errors can occur before any files exist.

### Reconstruct a decision from a saved run

Open `summary.json` and read `phase`, `status`, `problems` and `checkpoints` before looking at the rows. For each region and metric, compare `low`, `median` and `high` with `limit` in percent. If `precision_pct` is present and non-null, check the larger distance from the cycle median to its two endpoints in percentage points.

For example, suppose an A/B cycle row has `low = 0.12`, `median = 0.16`, `high = 0.23` and `limit = 0.10`. The interval clears the limit, but the larger distance is 0.07 percentage points. With `--precision 0.05%` this cycle row is still inconclusive. With no precision requirement it establishes a regression. The same data would fail A/A calibration because the interval excludes zero.

When a checkpoint has too few pairs for its multiple-comparison correction, the CLI can record status 3 without any interval rows. With `n` pairs and `m` comparisons, even the minimum rank requires `2^n ≥ 40 × m`. Inspect the planned number of checkpoints and the number of rows before increasing the budget.

### What the estimated detection floor means

The automated [Cyclemeter CLI](../tools/cyclemeter_cli.py) adjusts the [paired sign interval](../tools/compare_reports.py) for the planned checkpoints and rows. Running `compare_reports.py` directly with `--pair` uses the same interval calculation with `m = 1` for each row. Both paths require at least six independent pairs. When run metadata is present, each side must keep its own first executable fingerprint across pairs. The two sides can have different fingerprints.

The interval uses ordered paired changes. Let n be the pair count and m the number of planned checks times the number of compared rows. Find the largest r with

```text
2 × P(Binomial(n, 0.5) < r) ≤ 0.05 / m
```

The interval runs from the r-th smallest to the r-th largest value. This is the CLI's paired interval. The [single-region summary](../src/report.cpp) instead uses a conservative rank bound, and can use histogram buckets if exact storage runs out.

The [A/A planning estimate](../tools/cyclemeter_cli.py) asks how much additive shift would push this sign interval past a boundary with at least 80% probability under the empirical noise distribution. Find the greatest integer i with

```text
P(Binomial(n, i/n) ≤ r − 1) ≥ 0.8
```

For zero-indexed sorted A/A changes x, take the larger of −x[i] and x[n−1−i]. The excess must be strictly greater than that boundary because a tie cannot confirm a regression. For example, an estimated excess of 0.02 percentage points over a +0.05% limit suggests a shift above +0.07%. Flat, nonfinite, insufficient or unresolved zero-width empirical data do not give a useful positive estimate.

This estimate assumes independent draws with replacement from the observed A/A distribution at that pair count. It does not model additional precision gates, simultaneous success across regions, early stopping, serial dependence, drift or rare events absent from the sample. It never overrides a decision. Check with fresh A/A runs and both known slowdowns and speedups before treating a number as a practical sensitivity target.

### Choosing a within-process estimate

The [adaptive experiment](../benchmarks/adaptive/experiment.py) keeps the default CLI and the public
`paired_cycle_groups_percent` estimator unchanged. Each process supplies one observation.
An ABBA or BAAB quartet compares the sum for B with the sum for A. Each group combines
at least three complete quartets out of four using the median of their log ratios. At least
90% of groups must be usable. Failed groups stay in the coverage denominator.

For the optional `trimmed_cycle_groups_percent`, convert each valid group change p to
`log1p(p / 100)`. For n ≥ 10, remove the lowest and highest floor(n / 5) values and
return `100 * expm1(mean of the remaining logs)`. Below ten valid groups the estimator
uses the log median. A uniform relative slowdown moves all log ratios together. A rare
stall may barely affect either center. Inspect the raw records, tails and rejected counts
separately when investigating intermittent regressions. In the experimental
[direct-call study](benchmarks/execution-variance/direct/README.md#would-lower-percentiles-help),
adding lower percentiles to the central estimate roughly halved its response to
delays confined to the slowest eighth of B windows. That diagnostic stays outside
the CLI decision path.

The [crossover study](benchmarks/execution-variance/crossover/README.md#where-would-an-intermittent-regression-show-up)
reports the change in total cycles alongside the typical change. The totals give
slow windows their full cost within each eligible process. A gap between these
two estimates is a reason to inspect the distribution and the individual slow
windows. This extra readout is specific to the benchmark audit. It never upgrades
an `INCONCLUSIVE` result.

The [worst-session study](benchmarks/execution-variance/walsh/README.md)
compares the same crossover samples with an exploratory signed-rank interval.
It estimates the Hodges–Lehmann pseudomedian of process log ratios and converts
it back to a percentage. This calculation assumes independent, symmetric log
changes. The interval can narrow while delays in the slowest windows remain
hard to see. Check the untrimmed totals alongside it. The diagnostic has no
effect on the CLI verdict.

The [intermittent regression study](benchmarks/execution-variance/intermittent/README.md)
adds three ways to look for costs that a typical change can hide. Compare the
untrimmed sums and largest windows first. Then check the most expensive eighth
of A and B separately. For periodic work, inspect all eight group offsets.
Each view has its own A/A control. A visible increase can still be
`INCONCLUSIVE` if its interval includes zero. These are offline benchmark
diagnostics. They add no instrumentation to the application.

The [slow-window spacing study](benchmarks/execution-variance/spacing/README.md)
checks whether the gap between neighboring ranks grows in the slowest quarter.
`WIDER` means the gap grew relative to A. This can happen when the faster
windows get faster. Check the absolute cost of the slowest eighth and the
cycle sums before interpreting a warning. A uniform regression leaves the
spacing unchanged, so the primary A/B interval still matters. These labels
appear only in the offline study.

The [paired reads study](benchmarks/execution-variance/paired-reads/README.md)
uses earlier A/A sessions to weight three estimates for the same processor and
workload. The negative power mean gives faster windows more influence. Check
the untrimmed totals and the slowest eighth alongside the calibrated result.
This offline diagnostic cannot change an `INCONCLUSIVE` verdict.

When you know which part changed, measure both the whole window and
that part. The [suffix study](benchmarks/execution-variance/stage/README.md)
measures the final 64 steps of a 10000-step baseline and gives the
change in their cost as a percentage of the whole baseline. For example,
an extra 36 cycles in a 360000-cycle window contributes 0.01%. A change
earlier in the window could offset that cost or increase it further.
Keep the whole-window verdict, including `INCONCLUSIVE`, and check an
unsplit control to quantify the probe's effect. This is an experimental
benchmark protocol. The CLI does not automatically locate a changed loop.

For the memory benchmark, [one optional retry](benchmarks/execution-variance/stage/retry/README.md)
can recover a group lost to thread switches. The driver repeats all 16
windows once if at least two quartets were interrupted. It charges that
time to the original budget and keeps both switch masks. Check coverage
per condition, especially A/A. A recovered group only helps the process
pass when it crosses the 44-group minimum.

When another process keeps a physical core busy, the Linux stage
benchmark accepts [spare SMT pairs](benchmarks/execution-variance/stage/placement/README.md).
For example, `branch 3 1 --spare 2 0` starts on CPU 3 and can move
future rounds to CPU 2 after two consecutive observations of higher
load on the first pair. Check the host's sibling IDs first. Placement
time counts toward the budget. The driver keeps all attempts and
leaves the A/A and A/B criteria unchanged. Omit `--spare` when the
test must stay on one core.

Add [`--direct`](benchmarks/execution-variance/stage/placement/direct/README.md)
to `--spare` to check competition before collecting samples. The first
round pays for two 60 ms observations. A busy SMT sibling alone then
leaves the benchmark on its current CPU. Both threads still count
when choosing a destination. Compare `first_cpu` with the requested
CPU for the initial choice and use `core_moves` for later changes.
Do not interpret more valid processes as a guarantee of a narrower
confidence interval.

Add [`--steady`](benchmarks/execution-variance/stage/steady/README.md)
to both the stage driver and its audit to check how cycle cost changes
with loop length. It adds four separately timed conditions per session.
Use `crossover / extra / whole` for the physical 10000 versus 10001
comparison. Compare `walsh` and `steady` on the same attempts to see
how the interval and the process estimate affect resolution. Check
`total` and `slow` for costs concentrated in a subset of windows.
The A/A columns `uniform_plus` and `uniform_minus` simulate exact
cycle shifts of ±0.01%. Neither these columns nor the diagnostic
channels override an `INCONCLUSIVE` whole-loop result.

To test sensitivity to A/B order, add
[`--alternate`](benchmarks/execution-variance/stage/alternate/README.md)
to the stage driver and audit. It adds four separately timed conditions
with alternating labels through the entire group. Compare `whole` rows
for `crossover` and `alternate`. Check `branch_delta_sd` for variation
in the B minus A miss difference and `width_pp` for cycle uncertainty.
Changing the preceding workload can change the measured cost. Report
both schedules and retain each original verdict. The lag-8 contrast
needed for `steady` is unavailable under strict alternation.

For the [odd-distance analysis](benchmarks/execution-variance/stage/center/README.md),
add `--odd-lags` to the offline `stage_audit.py` command with
`--steady --alternate`. It compares opposite labels three, five and
seven windows apart. Compare `odd_sign` with `whole` and `odd_walsh`
with `walsh` on the same alternating capture. The sign interval
depends on the spacing of process votes around the median. Check
`central_span_pp` alongside `outer_span_pp` when the standard
deviation falls but the interval widens. Keep the primary decision
and check `total` and `slow` for occasional expensive windows.

For [recurring slowdowns](benchmarks/execution-variance/stage/bursts/README.md),
add `--bursts` to the same offline command with `--odd-lags`. The audit
reports `offset_0` through `offset_7` for each intact schedule's A/A,
extra step, periodic and larger regression conditions. Each offset
uses the original group number modulo eight. The `balanced` estimate
weights the eight log ratios equally per process. A local detection
identifies a recurring position. It cannot establish the cost of the
whole loop. Keep `whole` as the primary verdict and inspect `total`
and `slow` for delays that move between positions.

The [miss-count study](benchmarks/execution-variance/miss-contrast/README.md)
asks how small a uniform cycle change would be visible if branch or
cache misses stayed fixed. Its `plus` and `minus` columns describe a
simulated shift. Look at the primary cycle result first for measured
code. A small systematic difference in misses can pass the miss check
and mask a real slowdown. A physical change therefore needs primary
confirmation before the conditional diagnostic can report it. Always
inspect periodic costs and slow windows separately.

The [CPU placement study](benchmarks/execution-variance/placement/README.md)
compares a pinned task with private core scheduling, a utilization hint
and controlled load on the SMT sibling or another core. Check accepted
processes and cycle cost alongside interval width. A narrower interval
can accompany more expensive execution. A utilization clamp cannot
guarantee a fixed frequency. The reported clock samples are taken
after each process exits.

The [offline sibling follow-up](benchmarks/execution-variance/placement/physical/README.md)
reports both requested CPU limits and endpoint frequencies. Check
coverage in every session. Intel cycle scatter fell among accepted
processes, but only one offline session reached the acceptance gate.
On AMD the periodic control and the single extra step gave different
outcomes despite equal added work. Use the replay for exact cycle shifts.

The [mirrored schedule](benchmarks/execution-variance/mirrored/README.md)
balances which side starts each adjacent pair of groups without
training the predictor. Its separate cost check compares both the
median and the untrimmed mean in matched A/A rounds. An interval
that includes zero can still be too wide to demonstrate equivalent
cycle costs. This diagnostic does not change the primary verdict.

The [branch history experiment](benchmarks/execution-variance/branch-history/README.md)
runs an identical sequence of conditional branches before each A and B
window. Compare its miss variation, accepted processes and A/A intervals
with plain crossover. Preparation changes the processor state and costs
wall time. Keep a plain control when a slowdown might depend on the
preceding code. Miss counts are diagnostic only.

The [lag diagnostic](benchmarks/execution-variance/lags/README.md)
compares opposite labels three, five and eight windows apart inside a
group. Each process contributes one vote even when windows are reused.
This offline estimate can narrow the interval for uniform changes while
missing delays on slow calls. Read the total, slowest eighth and group
offsets alongside the primary result.

For a cost that recurs every eighth group, the [phase study](benchmarks/execution-variance/phase/README.md)
also compares the same position across groups. Check all eight positions
and their A/A controls. A local signal can coexist with an unresolved
whole-process estimate. Additional instructions confirm extra work but
do not establish a cycle regression. The pooled 108-second result is a
separate exploratory check and does not replace a single 18-second run.

When adaptive center selection is enabled, the experimental A/A pilot selects the window length first. For lengths 1 and 4, the
same pilot records are replayed through the second estimator. At least nine of ten
attempts must support both. The switch requires the trimmed estimator's 75th percentile
of absolute log errors to be strictly below 80% of the median estimator's corresponding
percentile. Ties keep the median. This 20% margin is a heuristic. The choice is frozen
before fresh A/A and A/B collection. It does not change interval ranks, process counts,
coverage thresholds or the meaning of INCONCLUSIVE.

## Sample a hot loop and collect snapshots

```cpp
// Create once on the worker. Allocate before the hot loop.
cyclemeter::DeferredRecorder tick(cyclemeter::region("tick"), 100, 64);
for (auto& message : messages)
    tick.measure([&] { process(message); });
tick.flush(); // on the owning worker
```

The second argument sets a recorder-specific randomized gap, averaging one measured call per 100. The third sets the maximum number of pending selected samples. Both must be positive. The two-argument overload uses one slot. A full buffer publishes its oldest sample at the next invocation, including a skipped call. A flush or destructor drains all remaining entries in order. A larger buffer delays visibility and increases explicit flush work. The recorder allocates its fixed-size queue at construction. The queue never grows.

Use one worker per recorder. Do not nest measurement inside its operation. If a selected callback throws, the exception propagates and `finish(false)` queues a sample with `operations_per_sample = 0`. When published, this sample is discarded even if the application keeps interrupted observations. A skipped callback also propagates its exception but produces no measured sample. On a reset the generation changes, so an old pending sample cannot be published as new work. Flush before a final snapshot and coordinate worker completion in the application.

```cpp
// Keep this object on an existing telemetry thread and call it from its timer.
cyclemeter::PeriodicReporter reporter(std::chrono::seconds(5));
if (auto snapshot = reporter.poll())
    cyclemeter::write_json_report(destination, *snapshot);
```

Keep the reporter alive across calls. Recreating it inside the timer callback would make every call the first poll. The first poll collects immediately. Later successful polls start a new interval. Late polls produce a single current snapshot. No background thread is created, and no reset is performed. Use a positive interval, a single polling thread and a separate destination for each JSON document. Counts are cumulative since reset. Pending worker samples are invisible until publication. A snapshot is consistent per worker region, with no single simultaneous timestamp across the process. Collection, serialization and synchronization have costs. Keep them outside latency-sensitive code and measure the application's own p99.9 with monitoring enabled and disabled.
