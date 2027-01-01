# Cyclemeter

Measure **CPU cycles, retired instructions and latency** inside a named block of C++ code.
Compare two versions of the same block and get a confidence interval for the change in cycles.

[Try the CSV parser](#try-the-csv-parser-demo) · [Start measuring](docs/measurement-guide.md) · [Compare six tools](#six-tools-at-a-glance) · [Benchmark overview](#benchmark-overview)

## Why Cyclemeter?

- **Find the cost of a code change.** Measuring our [CSV parser by stage](#measure-the-parser-by-stage)
  exposed a redundant digit scan. Removing it saved **3365 cycles per 256 records (11.55%)**
  on a Ryzen 5 3600XT while keeping the same input validation.
- **Measure a hot path selectively.** Mark a region with `CYCLEMETER_BEGIN` and `CYCLEMETER_END`
  or use the [LLVM pass](docs/compiler-instrumentation.md). [Sample each region](#sampling-one-region-at-a-different-rate)
  at its own rate to limit the cost of collecting counters.
- **Check the noise first.** The [comparison workflow](docs/measurement-guide.md#run-a-comparison)
  measures the baseline against itself (A/A) before comparing the candidate (A/B).
  If the evidence is too weak to decide, the result stays `INCONCLUSIVE`.

### Six tools at a glance

- **Narrowest A/B intervals overall.** In the [A/B study](docs/benchmarks/adaptive-windows/six-tools/README.md),
  Cyclemeter ranked first among the four tools that covered every CPU and workload
  combination. Across 32 matched comparisons, its normalized interval width was
  **0.9248**, followed by **0.9418** for ankerl::nanobench.
- **Lowest observed median latency on both CPUs.** In a separate
  [QuickSort study](docs/benchmarks/quicksort/README.md) on 10000 integers,
  Cyclemeter recorded **505.81 µs on AMD** and **646.28 µs on Intel**.
  The Intel gap to Google Benchmark was just **0.56 µs**. These results do not
  establish a statistically significant speed advantage.

| Tool | A/B intervals | Width index ↓ | AMD QuickSort (µs) ↓ | Intel QuickSort (µs) ↓ |
| --- | ---: | ---: | ---: | ---: |
| **Cyclemeter RDPMC** | 35/36 | **0.9248** | **505.81** | **646.28** |
| ankerl::nanobench | 35/36 | 0.9418 | 512.83 | 648.51 |
| Google Benchmark | 35/36 | 1.0168 | 514.36 | 646.83 |
| PAPI | 35/36 | 1.0678 | 513.31 | 649.02 |
| perf stat | 11/36 | — | 999.18 | 665.85 |
| LIKWID Marker API | 7/36 | — | 984.32 | 650.22 |

Both studies used six sessions per CPU and 18 seconds per method and condition.
The A/B study covered arithmetic, branching and memory on a Ryzen 5 3600XT and a
Core i7-7500U. A lower width index means a tighter estimate, and a dash means
insufficient coverage. CPU frequency was not locked during QuickSort.

![Cyclemeter led on A/B interval width. Google Benchmark had the lowest QuickSort cycle spread on AMD and perf stat on Intel.](docs/benchmarks/benchmark-overview.png)

**Cycle stability.** Google Benchmark had the lowest QuickSort cycle spread on AMD
(0.6514% vs 0.7396% for Cyclemeter). On Intel, perf stat led (1.3414% vs 1.4091%).
We excluded ankerl::nanobench from the Intel stability ranking because it counted
reference cycles on that CPU. Cyclemeter's first ten sorts on each CPU
differed by just [one retired instruction](docs/benchmarks/quicksort/first-ten.csv).

[QuickSort data](docs/benchmarks/quicksort/summary.csv) · [A/B data](docs/benchmarks/adaptive-windows/six-tools/comparison.csv)

**Detection limit.** A uniform 0.01% increase in cycles is still difficult to detect.
In the six-tool study, standard Cyclemeter detected 6 of 36 simulated increases at
that level. The other 30 were `INCONCLUSIVE`.
In a [separate Cyclemeter-only study](docs/benchmarks/tuning/README.md), adaptive windows
detected 17 of 36. In that study, all 72 A/A intervals included zero.

[How the code works](docs/measurement-internals.md) · [Read a report](docs/report-reference.md) · [Short operations](docs/short-operations.md) · [Quality study](docs/benchmarks/quality/README.md) · [Run the comparison](docs/benchmarks/tuning/README.md#reproduction)

## Try the CSV parser demo

From this checkout, run one command on Linux with access to hardware performance counters, Bash,
Python 3, CMake 3.16+, a C++17 compiler and a build tool:

```sh
bash examples/parser_demo/run.sh
```

Both parsers produce the same checksum. The baseline scans the digits before
conversion. The candidate validates and converts each unsigned decimal field in
one pass with `std::from_chars`, requiring a successful conversion of the whole
field. The demo checks repeatability with A/A before comparing the baseline and
candidate in A/B. Open the printed
`comparison/report.html` path for the confidence intervals and verdict.
The live demo preserves the comparison exit codes: 0 for `OK`, 1 for
`REGRESSION`, 2 for `NOT COMPARABLE` or an execution error, and 3 for
`INCONCLUSIVE`.

[Download the recorded HTML report](https://github.com/DzemalMemic/cyclemeter/releases/download/v0.1.0/parser-demo.html)
or render it locally with Bash and Python 3:

```sh
bash examples/parser_demo/run.sh --recorded
```

The preview renders the v0.1.0 RDPMC run on a Ryzen 5 3600XT using 12 pairs
per phase. The v0.1.0 candidate added the duplicate scan and used **29.61% more
cycles**, with a corrected interval of **+27.50% to +40.16%**. The preview reads saved summaries.

### Measure the parser by stage

On Linux with hardware counters, run:

```sh
bash examples/parser_demo/run.sh --stages
```

The staged run measures `find_commas`, `validate_digits`, and
`convert_numbers` separately over batches of 256 records. Both parsers check for
empty fields and verify the same checksum. The baseline also scans the ASCII
digits before conversion. Open the printed `comparison/report.html` for the
paired results. Run without `--stages` to measure the full per-record parser.
The separate batch passes change data locality, so their timings describe the
staged run.

The [stage breakdown](docs/benchmarks/parser-demo/stage-breakdown.html) shows
where the extra digit pass spent cycles and instructions. The
[optimization report](docs/benchmarks/parser-demo/validation-optimization.html)
shows how combining validation and conversion reduced whole-parser cycles by
**11.55%** in the paired Ryzen 5 3600XT run.

### Link Cyclemeter from CMake

After [installing Cyclemeter](#building-and-testing), point `CMAKE_PREFIX_PATH`
at the installation prefix when configuring your project.

```cmake
cmake_minimum_required(VERSION 3.16)
project(my_app LANGUAGES CXX)

find_package(cyclemeter 0.1 CONFIG REQUIRED)
add_executable(my_app main.cpp)
target_link_libraries(my_app PRIVATE cyclemeter::cyclemeter)
```

The [standalone parser CMake project](examples/parser_demo/CMakeLists.txt) uses
the same installed package.

### Choose what to measure

- Use a named region for compensated statistics. Use the [leaf API](docs/measurement-quality.md#leaf-measurement-api)
  to get raw values directly, including a mode that reads cycles and instructions without a clock.
- For a request spanning several workers, [join completed stages](docs/measurement-quality.md#async-request-summary-api).
  The summary separates queue time, overlapping worker time and end-to-end latency.
- To limit overhead, [calibrate sampling](docs/measurement-quality.md#run-a-sampling-pilot)
  on a repeatable workload before choosing a fixed interval. If no tested interval meets the
  runtime, p99.9 and coverage requirements, the plan stays `INCONCLUSIVE`.
- [Local development packages](packaging/README.md) support Conan, vcpkg and Homebrew.

## Benchmark overview

Each row links to its workload and evidence. The six-tool studies and the later
Cyclemeter-only runs used separate sessions. Rankings apply to the stated comparison.

| Category | Observed result or supported workflow | Evidence |
| --- | --- | --- |
| A/B precision | Narrowest aggregate normalized interval width, 0.925, in 32 matched comparisons across the four tools with complete workload coverage. | [Six tools](docs/benchmarks/adaptive-windows/six-tools/README.md) |
| Retired instructions | A range of one instruction in the first ten consecutive QuickSort measurements on each CPU. This measures repeatability. | [First ten observations](docs/benchmarks/quicksort/first-ten.csv) |
| QuickSort median latency | Lowest observed median of six counter tools on both CPUs, 505.81 µs on AMD and 646.28 µs on Intel. Google Benchmark had lower cycle dispersion on AMD and perf stat on Intel. | [10000 integers](docs/benchmarks/quicksort/README.md) |
| Detection of +0.01% | 17/36 exact replays detected, 19 INCONCLUSIVE. Adding one step on hardware yielded 18/36 detections. | [Adaptive controls](docs/benchmarks/tuning/windows.csv) |
| RDPMC overhead | Empty blocks with four events measured 176.93 ns on AMD and 263.99 ns on Intel. Two events measured 122.68 ns and 165.90 ns respectively. | [Paired reads](docs/benchmarks/execution-variance/paired-reads/README.md) · [Earlier controls](docs/benchmarks/tuning/empty.csv) |
| Runtime sampling | Per-region intervals, optional deferred publication and a pilot for runtime, tail and coverage limits. | [Sampling protocol](#deferred-recording-in-a-hot-loop) |
| LLVM instrumentation | An optional compiler pass inserts region hooks. The benchmark includes a manual control and an uninstrumented baseline. | [Compiler results](docs/benchmarks/compiler-instrumentation/README.md) |
| Statistical reliability | The CLI checks A/A before A/B, accounts for planned checks and retains INCONCLUSIVE when the evidence is insufficient. | [Decision rules](docs/measurement-guide.md#decide-whether-a-change-is-real) |

### How much does the clock cost?

In six 18-second sessions per mode, returning **cycles and instructions without timing**
cost **70.21 ns on AMD** and **128.59 ns on Intel** per empty call. The same raw leaf
with timing cost 114.42 ns and 163.61 ns. Omitting latency saved 38.63% and 21.40%.
These paths return raw values directly. The usual named region still compensates
measurement cost and publishes statistics.

![Cost per empty call in six modes on AMD and Intel](docs/benchmarks/leaf-study/overhead.png)

[Individual-call tails, 15 workloads and incomplete samples](docs/benchmarks/leaf-study/README.md)
· [Measurement modes and usage](docs/measurement-quality.md)

### Can we detect a 0.01% change?

In a separate repeat of the mirrored A/B experiment, we scaled the recorded B cycles
by exactly ±0.01%. **AMD memory resolved both directions in 6/6 sessions.** Intel
branching resolved a slowdown in 0/6 and a speedup in 1/6. On hardware, adding one
step per 10000 left the whole-loop result `INCONCLUSIVE` in all six sessions on both
CPUs. The extra step changes the amount of work by 0.01%. Its cost in cycles can vary.

![Detections in six sessions for exact replays, extra work and recurring bursts](docs/benchmarks/leaf-study/sensitivity.png)

A recurring slowdown was visible at its known position in 6/6 sessions on each host.
The whole-loop test detected it in 6/6 on AMD and 0/6 on Intel.
[Control results and interval widths](docs/benchmarks/leaf-study/README.md#sensitivity-controls)
· [A/A and A/B ranges for 15 workloads](docs/benchmarks/leaf-study/ranges.png)

### How stable are four-counter measurements?

In [six sessions per CPU](docs/benchmarks/execution-variance/paired-reads/README.md),
reading the counters in pairs cut empty-block overhead on AMD from 180.71 to
176.93 ns. With two counters the AMD cost rose by 0.45 ns. Between-process
cycle scatter fell on Intel memory and rose on the other three workloads.

The primary test resolved both simulated ±0.01% shifts in 8/24 sessions
versus 7/24 on v0.1.4. The offline calibrated estimate resolved 11/24
on either build. Intel branching and AMD memory stayed at 0/6 each.
The extra physical step was detected in 13/24 sessions on both builds
by the primary test. The offline estimate never overrides `INCONCLUSIVE`.

![Paired reads compared with v0.1.4 and offline estimates on identical samples](docs/benchmarks/execution-variance/paired-reads/paired-reads.png)

### Does isolating a physical core help?

The [placement study](docs/benchmarks/execution-variance/placement/README.md)
compared six policies at 18 seconds per condition. With plain CPU pinning,
6/6 Intel branch and 4/6 AMD memory sessions had usable A/A intervals.
A private Linux core scheduling cookie left none on either host. On Intel,
moving a competing task from another core to the SMT sibling narrowed
intervals but raised measured cycle cost by a median 0.125% across six
paired sessions. No policy resolved both simulated ±0.01% cycle shifts
in the same session with the primary check. Unresolved changes remain
`INCONCLUSIVE`.

![CPU placement, endpoint frequency and cycle sensitivity](docs/benchmarks/execution-variance/placement/placement.png)

### Can Cyclemeter detect one extra step in 10000?

In [six physical sessions on each CPU](docs/benchmarks/execution-variance/stage/README.md),
measuring the final steps detected periodic extra work in **6/6 Intel
branching sessions** and **4/6 AMD memory sessions**. The median local
contributions were +0.00926% and +0.01047% of the full baseline.
The intact loop detected the periodic change in **0/6 on both CPUs**.
Two AMD sessions stayed `INCONCLUSIVE` after too many context switches.
The extra probe changes execution, so keep the intact result when
judging the whole operation.

![Local and whole-window cycle intervals for steady, periodic and reversed work](docs/benchmarks/execution-variance/stage/intervals.png)

In a [follow-up on interrupted groups](docs/benchmarks/execution-variance/stage/retry/README.md),
one optional retry recovered **124 of 319** otherwise lost AMD process
votes. The final steps detected periodic extra work in 5/6 AMD sessions
and 6/6 Intel sessions. The intact loop detected it in 3/6 and 1/6
respectively. The AMD split A/A control missed the 90% coverage gate
in session 6, leaving its split comparisons `INCONCLUSIVE`.

In [six controlled A/A sessions per CPU](docs/benchmarks/execution-variance/stage/placement/README.md),
a competing process on the same logical CPU left Intel with **0 valid
votes out of 2453**. Allowing the Linux benchmark to move between
rounds recovered **3159 out of 3373**. AMD collected **39.2% more**
valid votes. Median intervals widened where both policies produced
intervals, so fixed placement remains the default.

In six separate A/B sessions per CPU under normal load, neither host
needed a move. The final steps detected periodic extra work in 6/6
sessions on both CPUs. The intact loop detected it in 5/6 AMD and
0/6 Intel sessions. One steady extra step in 10000 remained
`INCONCLUSIVE` for the intact loop in all 12 sessions.

A [four-policy follow-up](docs/benchmarks/execution-variance/stage/placement/direct/README.md)
compared the original adaptive policy with checking **direct CPU
competition** before the first sample. With only a busy SMT sibling,
the new policy stayed on the primary CPU. Median A/A interval widths
fell **36.8% on AMD** and **15.7% on Intel** relative to the earlier
adaptive rule in the same experiment. Same-CPU contention on Intel
showed no consistent narrowing.

In the new normal-load A/B series, the intact loop detected periodic
extra work in 6/6 AMD and 0/6 Intel sessions. Neither host changed
cores. A steady extra step per 10000 remained `INCONCLUSIVE` in all
12 intact-loop comparisons. A 0.01% change in step count does not
guarantee a 0.01% change in cycles.

A [whole-loop study](docs/benchmarks/execution-variance/stage/steady/README.md)
compared 10000 steps with 10001. An offline diagnostic narrowed the
median interval **24.6% on AMD** and **18.4% on Intel**. The physical
change remained `INCONCLUSIVE` in all 12 intact comparisons. In a
separate replay with exactly +0.01% added to B cycles, the diagnostic
resolved 5/6 AMD and 1/6 Intel sessions. The primary interval resolved
4/6 and 1/6 respectively.

[Strict A/B alternation](docs/benchmarks/execution-variance/stage/alternate/README.md)
reduced the spread of Intel A/A branch-miss differences by **22.3%**
and narrowed the primary A/A cycle interval by **12.0%**. With one
extra step, the interval widened by **5.7%**. Both schedules detected
the larger Intel regression in 6/6 sessions and the extra step in 0/6.
The alternative is opt-in.

In [six fresh Intel sessions](docs/benchmarks/execution-variance/stage/center/README.md),
the votes around the median spread out even as the overall variation
fell. Comparing windows three, five and seven positions apart narrowed
the median sign interval by **9.9%** on the same alternating captures.
The extra step in the full loop remained `INCONCLUSIVE` in all six.
This offline diagnostic leaves the primary decision unchanged.

### What if the slowdown recurs every eighth group?

In [six new sessions per host](docs/benchmarks/execution-variance/stage/bursts/README.md),
the mirrored schedule detected eight extra steps at the affected
position in **5/6 Intel** and **6/6 AMD** sessions. The primary
whole-loop test detected that periodic change in 0/6 and 6/6,
respectively. One extra step in every window remained `INCONCLUSIVE`
on both hosts. The optional `--bursts` audit leaves the primary
verdict and slow-window checks intact.

### Can lower noise reveal a real regression?

In the [first six sessions per CPU](docs/benchmarks/execution-variance/stage/stability/README.md),
an optional offline estimate reduced the spread of Intel branching results
across processes by **28.7%** with alternating A/B windows. It resolved
an exact **+0.01%** cycle increase in **5/6 replays**, up from 0/6.
One real extra iteration added a median of six retired instructions, but its cycle
effect stayed `INCONCLUSIVE` in every session on Intel and AMD.

For two extra iterations under mirrored crossover, the diagnostic detected
the change in **6/6 sessions on each CPU**. The primary test detected
3/6 on Intel and 0/6 on AMD. The existing signed-rank test already
reached 6/6 on Intel.

The [follow-up study](docs/benchmarks/execution-variance/stage/stability/agreement/README.md)
separates agreement on direction from agreement on size. The diagnostic
identified **24/24 larger regressions**, up from **19/24** under the
previous rule on the same captures. The primary test already caught all
24. The change preserved every previously reported interval. In six
fresh sessions per CPU, one extra iteration still gave `INCONCLUSIVE`.

### Can Cyclemeter resolve 0.01% when miss counts stay fixed?

In [six pinned sessions per CPU](docs/benchmarks/execution-variance/miss-contrast/README.md),
the new offline diagnostic resolved both simulated ±0.01% shifts in
**6/6 Intel branching sessions and 0/6 AMD memory sessions**. The
primary cycle interval resolved both directions in 0/6 on each host.
The replay kept miss counts fixed. A small change in misses alone could
suggest a change in cycles, so the diagnostic cannot override
`INCONCLUSIVE`. The primary check caught the larger physical regression
in all 12 sessions.

![Session thresholds for uniform cycle changes at fixed miss counts](docs/benchmarks/execution-variance/miss-contrast/resolution.png)

### What happened with the SMT sibling offline?

In the [physical isolation study](docs/benchmarks/execution-variance/placement/physical/README.md),
AMD memory detected **both simulated ±0.01% shifts in 4/6 sessions**
with local boost disabled and 3800 MHz limits, versus 0/6 with plain
pinning. The other two offline sessions missed the coverage gate.
The physical periodic test improved from 2/6 to 4/6. One extra step
per window stayed `INCONCLUSIVE`. Intel branching reached 0/6 for
both simulated directions. Observed frequencies varied despite equal
minimum and maximum limits. All original CPU settings were restored.

![Session coverage, endpoint clock and cycle detection threshold with physical SMT isolation](docs/benchmarks/execution-variance/placement/physical/physical.png)

### Can A/B order reduce branch-miss noise?

We [balanced adjacent groups](docs/benchmarks/execution-variance/mirrored/README.md)
using the same executable and no extra predictor training. On Intel,
the median A/A interval narrowed by 9.2%, but the scatter in branch-miss
differences improved in only three of six sessions. Neither order reliably
detected ±0.01% in cycles. The paired cost check was `INCONCLUSIVE` in all
six Intel sessions. AMD memory had four usable sessions. The remaining
two missed the 90% coverage requirement. The new order stays optional.

![Intel branch-miss variation and paired cycle cost intervals](docs/benchmarks/execution-variance/mirrored/intel.png)

### Does preparing the branch predictor help?

In [six sessions per host](docs/benchmarks/execution-variance/branch-history/README.md),
a fixed branch sequence before each window narrowed the median Intel
A/A interval by 11.2%. Neither version resolved both directions of a
0.01% cycle change in any session. A separate check caught periodic
extra work in 6/6 prepared Intel sessions versus 0/6 with plain crossover,
but the measured cost of those extra steps also grew. On AMD memory,
three sessions failed the coverage check and remain `INCONCLUSIVE`.
The preparation stays experimental.

![Cycle thresholds with and without branch preparation on Intel and AMD](docs/benchmarks/execution-variance/branch-history/resolution.png)

### How close is Intel branching to 0.01%?

In [six fresh sessions per processor](docs/benchmarks/execution-variance/lags/README.md),
the offline lag estimate detected one extra branch-loop step in 5/6
sessions on each schedule. That step cost about 0.018% more cycles at
the median. A uniform ±0.01% change remained unresolved in at least one
direction in every Intel session. On AMD memory, crossover resolved both
directions in 4/6 sessions. The lag estimate missed delays confined to
the slowest eighth, so the report also shows tail and periodic checks.
The primary verdict is unchanged.

![Individual 18-second thresholds for both directions on Intel and AMD](docs/benchmarks/execution-variance/lags/resolution.png)

### Does the order of A and B matter?

In the [six-session phase study](docs/benchmarks/execution-variance/phase/README.md),
balancing A/B order at each recurring position narrowed the median
primary interval by 12.6% on Intel branching and widened it by 8.0% on
AMD memory. With eight extra steps every eighth group on AMD, the new
schedule detected a slowdown in 3/6 whole-process comparisons. Looking
specifically at the affected groups detected it in 6/6. Intel showed
the additional instructions but no conclusive periodic cycle slowdown.
A uniform ±0.01% change remains unresolved in many 18-second sessions.

![Six sessions with crossover and phase schedules on Intel and AMD](docs/benchmarks/execution-variance/phase/phase.png)

### Where did the slowest windows change?

The [spacing scan](docs/benchmarks/execution-variance/spacing/README.md) checks
96 boundaries in the slowest quarter. In six new crossover sessions per CPU,
we simulated a 0.08% delay in the slowest eighth of B windows, adding about
0.01% to total cycles. The gap widened at the expected boundary in **6/6**
sessions on both Intel branching and AMD memory. The absolute cost increase
for that eighth was conclusive in **0/6** and **6/6** respectively.

A gradual delay of similar total cost escaped both checks on Intel branching.
A wider gap can also arise when faster windows improve. The offline `WIDER`
label never changes an `INCONCLUSIVE` verdict.

![Slow-window costs and spacing changes across six sessions](docs/benchmarks/execution-variance/spacing/spacing.png)

### Can we see a regression that only affects some windows?

In [six fresh sessions per CPU](docs/benchmarks/execution-variance/intermittent/README.md),
a new offline estimate resolved both uniform ±0.01% replays in **3/6** AMD
memory sessions, up from **2/6** with the previous signed-rank estimate.
Intel branching stayed at **0/6**. Adding one real step remained
`INCONCLUSIVE` in all six crossover sessions on both targets.

A separate check found a simulated 0.08% delay in every eighth group at all
eight offsets on both targets. When the delay affected only the slowest eighth
of windows, the slow-window check detected it in **6/6** AMD memory sessions
and **0/6** Intel branching sessions. The primary verdict is unchanged.

![Uniform and intermittent changes across six crossover sessions](docs/benchmarks/execution-variance/intermittent/intervals.png)

### Can we resolve 0.01% in the worst session?

In [six new sessions on each CPU](docs/benchmarks/execution-variance/walsh/README.md),
an offline signed-rank calculation narrowed the widest A/A interval by **19.9%
on Intel branching** and **21.4% on AMD memory**. Both calculations used the
same 18 seconds of crossover data per condition.

On AMD memory the diagnostic resolved both ±0.01% replays in **3/6** sessions,
up from **1/6** with the primary method. Intel branching stayed at **0/6**.
On hardware, adding one iteration remained `INCONCLUSIVE` in every primary
comparison on these two targets. The diagnostic also understated delays in
slow windows, so it remains outside the CLI decision path.

![Boundary for resolving both replay directions in each crossover session](docs/benchmarks/execution-variance/walsh/intervals.png)

[Primary results](docs/benchmarks/execution-variance/walsh/sessions.csv) ·
[Signed-rank estimates](docs/benchmarks/execution-variance/walsh/walsh.csv) ·
[Slow-window checks](docs/benchmarks/execution-variance/walsh/README.md#could-the-estimate-hide-a-regression)

### Does reversing A and B in blocks improve detection?

[Six sessions on each host](docs/benchmarks/execution-variance/crossover/README.md)
compared two schedules with the same 18 seconds per condition. On AMD memory,
the new order narrowed the median A/A interval by **10.4%**. Exact +0.01% replays
went from 3/6 to 4/6 detections. Intel branching went from 0/6 to 1/6.
The hardest session on each target still needed a larger shift than with buffered capture.
The schedule remains experimental.
The audit also shows untrimmed cycle totals to expose delays in slow windows.
Unresolved comparisons remain `INCONCLUSIVE`.

![Six adjusted intervals per schedule for branching and memory](docs/benchmarks/execution-variance/crossover/intervals.png)

[All sessions](docs/benchmarks/execution-variance/crossover/sessions.csv) ·
[Intermittent regressions](docs/benchmarks/execution-variance/crossover/README.md#where-would-an-intermittent-regression-show-up)

### Does a direct call improve sensitivity?

In [six earlier sessions on each CPU](docs/benchmarks/execution-variance/direct/README.md),
removing the benchmark dispatcher saved 23 retired instructions per branch window
and 25 per memory window. With 18 seconds per condition, Intel branching resolved
**0/6** exact +0.01% replays with either path. AMD memory resolved **1/6** with
direct calls and **3/6** with buffered dispatch. Both paths resolved both signs
in 6/6 on AMD branching and Intel memory. All 48 larger controls were detected.
Unresolved comparisons remain `INCONCLUSIVE`.

![Buffered and direct A/A intervals over six sessions](docs/benchmarks/execution-variance/direct/intervals.png)

[Session data](docs/benchmarks/execution-variance/direct/sessions.csv) ·
[Why lower percentiles can hide stalls](docs/benchmarks/execution-variance/direct/README.md#would-lower-percentiles-help)

### Can branch preparation resolve a 0.01% change?

In a separate [four-counter experiment](docs/benchmarks/execution-variance/paired/README.md),
a predictable loop before each A/B or B/A pair narrowed the Intel branching A/B interval
by 6.4% versus buffered capture, while the A/A interval widened by 2.8%.
The paired variant detected an exact +0.01% replay in **0/6 Intel branching sessions**.
It detected a real extra iteration in 2/6. On Intel memory and AMD branching it resolved
both signs of the replay in 6/6. AMD memory was asymmetric at 5/6 positive and 0/6 negative.
The variant remains experimental. Miss counts never change the verdict.

![Adjusted A/A intervals by session with the ±0.01% target band](docs/benchmarks/execution-variance/paired/intervals.png)

[Full results and method](docs/benchmarks/execution-variance/paired/README.md) ·
[Session data](docs/benchmarks/execution-variance/paired/sessions.csv) ·
[Warm-up and buffered validation](docs/benchmarks/execution-variance/residency/README.md)

### Measurement quality on AMD and Intel

[Six sessions on each host](docs/benchmarks/tuning/README.md) gave each method 18 seconds.
All **72 A/A intervals included zero**, including 36 fresh checks with separate pilots.
The exact +0.01% replay produced **17/36 detections**, down from 18/36 in the
[preceding run](docs/benchmarks/quality/README.md). Replaying the old median on the
same new samples also gave 17/36. The change in count cannot be attributed to the estimator.

![Exact replay and physical control detections by CPU, workload and session](docs/benchmarks/tuning/sensitivity.png)

The new pilot narrowed the median A/B interval width for AMD memory by **8.7%**
on the same data. All six memory results still came back INCONCLUSIVE on each CPU.
The hardware control adds one step to 10000. Its cycle cost depends on the workload.
[Same-sample comparison](docs/benchmarks/tuning/median-reference.csv) ·
[Independent A/A checks](docs/benchmarks/tuning/holdouts.csv)

![Two-event empty pairs and whole-tick p99.9 and p99.99 by session](docs/benchmarks/tuning/cost.png)

The full empty pair was cheaper in all six AMD sessions. Intel showed no consistent
gain. At one sample per 100 calls on average, synthetic tick p99.9 stayed at 190 ns
on AMD and rose from 293.75 to 298.25 ns on Intel.

![QuickSort relative MAD across processes for compact and packed preparation](docs/benchmarks/tuning/dispersion.png)

Compact preparation had lower median cycle dispersion than the new packed variant
on both hosts. Neither met the repeatability target.
[Ten consecutive sorts per arm](docs/benchmarks/tuning/first-ten.csv) ·
[Protocol and limitations](docs/benchmarks/tuning/README.md#protocol)

## What Cyclemeter measures

A small C++ library that measures what a block of code costs the processor. You mark a block, run the program, and
get a report with, for every block:

- **core cycles** and **retired instructions** for the measuring thread, with optional separate user and kernel counts,
- **branches**, **cache misses**, **TLB misses** or other processor events of your choice,
- **elapsed time**, from the time-stamp counter, Mach continuous clock or steady clock.

Elapsed time includes waits. Hardware events count work while the measuring thread runs in the chosen
scope. A thread without hardware access can still report latency. To check a change, compare the
[paired measurements](docs/measurement-guide.md#run-a-comparison) against an explicit limit.

```cpp
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <iostream>

void on_message(const Message& message)
{
    CYCLEMETER_BEGIN(message_validation);
    validate(message);
    CYCLEMETER_END(message_validation);
}

int main()
{
    run();
    cyclemeter::write_text_report(std::cout, cyclemeter::collect_report());
}
```

```
cyclemeter report
    counters      read with a system call, user mode
    threads       1 measured
    timestamps    tsc, 4,193.7 MHz (not marked invariant by the processor)
    compensated   30.0 ns, 359 cycles, 141 instructions per measurement

sum_of_squares
    samples                             9,995  interrupted 5 (not in the statistics)
    latency ns                min         381  median         431  p90         603  p99         816  max      54,702  mean       488.8
    cycles                    min       1,770  median       1,936  p90       2,720  p99       3,552  max      12,423  mean     2,139.0
    instructions              min       9,735  mean     9,735.0  max       9,737  4.55 per cycle
    branches                  min         512  mean       512.0  max         513
    branch misses             min           0  mean         0.5  max          19  0.10 % of branches
```

Contents: [Why measure this way](#why-measure-this-way) · [Benchmark results](#benchmark-results) ·
[Requirements](#requirements) ·
[Quick start](#quick-start) · [Measuring a block](#measuring-a-block) · [Reading the report](#reading-the-report) ·
[Choosing what to count](#choosing-what-to-count) · [Sampling a hot path](#sampling-a-hot-path) ·
[Counting kernel mode](#counting-kernel-mode) · [Comparing two runs](#comparing-two-runs) ·
[Using Cyclemeter in your project](#using-cyclemeter-in-your-project) · [Getting trustworthy numbers](#getting-trustworthy-numbers) ·
[How a sample is taken](#how-a-sample-is-taken) · [Limits](#limits) · [Troubleshooting](#troubleshooting) ·
[Building and testing](#building-and-testing) · [Security](#security) · [Layout](#layout)

## Why measure this way

A clock measures elapsed time. A lock wait, a competing thread or a frequency change can move that
number between runs. Hardware events help distinguish changes in executed work from changes in its cost.

| Number | What it tells you | How stable it is |
| --- | --- | --- |
| Instructions | How many instructions retired in the selected scope. | Often repeatable for a fixed execution path. |
| Cycles | What the work really cost the processor, including cache misses and mispredicted branches. | Check the spread and repeatability of the median. |
| Latency | How long the caller waited, including everything that delayed the thread. | Noisy, with a long tail on shared machines. |

Measured in a KVM guest while this library was developed, on a block of pure computation (200,000 samples):

| | minimum | median | p99.9 | worst sample with another thread competing for the core |
| --- | --- | --- | --- | --- |
| `std::chrono::steady_clock` | 1,271 ns | 1,332 ns | 16,064 ns | 3,525,128 ns |
| cycles | 6,069 | 6,229 | 8,986 | 26,883 |
| instructions | 13,027 | 13,027 | 13,028 | 13,030 |

The clock's worst sample is more than 2,600 times its median. The instruction count moved by three.

What this gives a benchmark:

- **Regression limits.** The default instruction limit is 1%. Verify repeatability for your workload
  before [comparing two runs](#comparing-two-runs).
- **Diagnostic clues.** When cycles differ with similar instruction counts, examine cache misses, TLB
  misses and branch mispredictions. Test a suspected cause with a [controlled change](#choosing-what-to-count).
- **Blocks inside the real program.** You measure the code where it runs, under real load and with real data,
  not a copy of it in a tight loop that has a warm cache and a trained branch predictor.
- **Measurement overhead.** Cyclemeter subtracts an estimate of its own cost from the reported values.
  The application still pays the runtime cost. The default filter excludes observed interruptions.
- **No cost when it is off.** With `CYCLEMETER_DISABLED` the macros compile to nothing, so the marks can stay in
  the code.

How it relates to the tools a C++ project usually has already:

| Tool | Answers | Cyclemeter adds |
| --- | --- | --- |
| A clock around the block (`std::chrono`) | How long this call took. | Cycles and instructions alongside latency. |
| Google Benchmark | How long a function takes in isolation, in a loop. | Counters per block, inside the real program as well as in a benchmark. |
| `perf stat`, `perf record` | Counters for the whole process, or where samples land. | Compensated counts for selected executions of a named block, with cycle percentiles. |
| A trace profiler | When each scope ran and how long, on a timeline. | What each scope cost the processor, summarised over all executions. |

## Benchmark results

### Deferred recording and tail latency

![Median whole-tick p99.9 in nanoseconds for DeferredRecorder, standard recording, the prior prototype and recording off](docs/benchmarks/adaptive-windows/ticks.png)

With cycles and retired instructions sampled once per 100 calls on average,
[`DeferredRecorder`](#deferred-recording-in-a-hot-loop) reduced p99.9 latency in **12/12 rounds**
on each host compared with standard recording. Median p99.9 fell from **210 to 185.5 ns**
on AMD and **288 to 236.5 ns** on Intel. These times include the synthetic tick and timer.
The p99.99 comparison remained `INCONCLUSIVE` on both hosts.
[Round data and paired changes](docs/benchmarks/adaptive-windows/README.md#synthetic-ticks)

### Instrumentation overhead

The following earlier study used different builds and host-native compilers.
[Current matched two-event results](docs/benchmarks/tuning/README.md) are reported separately.

![Baseline and updated RDPMC cost with one, two and four events, plus synthetic tick timings](docs/benchmarks/rdpmc-sampling/linux.png)

With cycles and retired instructions enabled, the median empty pair fell from **126.2 to
115.9 ns** on AMD and from **188.9 to 165.8 ns** on Intel. The four-event default
also counts branches and branch misses. Its median was **163.4 ns** on AMD and **255.1 ns**
on Intel. A per-region sampling interval of 100 reduced the average cost of the synthetic
tick, but its p99.9 remained above the uninstrumented baseline on both hosts.
[See the 15 paired rounds and the measured tails](docs/benchmarks/rdpmc-sampling/README.md#linux-rdpmc).

#### Apple M4

![Apple M4 empty begin/end overhead and synthetic tick wall time with global and per-region sampling](docs/benchmarks/rdpmc-sampling/m4.png)

Across 11 Apple M4 Release runs, an empty pair took **26.0 ns** with the native clock,
**23.9 ns** with native LTO and **45.1 ns** with the portable clock. These runs measure
wall time only. The [earlier portable series](docs/benchmarks/instrument-overhead.png)
reported 47.7 ns.

A synthetic tick took **43.9 ns** without instrumentation and **66.5 ns** when measured
on every call. Sampling one tick in 100 gave **44.1 ns** globally and **45.6 ns** with
a [per-region interval](#sampling-one-region-at-a-different-rate).
See [raw timings, throughput and tail latency](docs/benchmarks/rdpmc-sampling/README.md).

### Compiler-assisted function instrumentation

With the optional Clang/LLVM pass, `CYCLEMETER_FUNCTION("label")` measures a selected C++
function using Cyclemeter’s existing runtime. See the [build and usage guide](docs/compiler-instrumentation.md).

In 24 Release rounds per build with every invocation measured, the median added wall time was:

| Host and build | Manual scope | Compiler-inserted scope | Paired wall-time result |
|---|---:|---:|---|
| Apple M4, Release | 27.95 ns | 26.81 ns | Compiler scope lower |
| Apple M4, Release + LTO | 18.01 ns | 18.20 ns | Compiler scope higher |
| Apple M4, Release + LTO repeat | 17.84 ns | 17.97 ns | INCONCLUSIVE |
| Ryzen 5 3600XT, Release | 123.51 ns | 124.86 ns | INCONCLUSIVE |

The compiler scope retired about 4 fewer instructions per call than the manual scope on
the Ryzen, compared with about 15 extra before the optimization. The benchmark also
covers explicit `CYCLEMETER_BEGIN/END` markers. [Method, intervals, and raw results](docs/benchmarks/compiler-instrumentation/README.md).

### Cycle-count agreement and repeatability on Linux

![Paired cycle-count differences versus perf stat and repeatability for all three tools at 10, 100 and 1,000 rounds](docs/benchmarks/reference-cycles.png)

In 24 paired comparisons per workload on a Ryzen 5 3600XT, Cyclemeter's median difference
from `perf stat` was **+0.276%** at 10 rounds, **+0.005%** at 100 and **+0.008%** at 1,000.
The 90th percentile of the absolute difference was **1.67%** at 10 rounds and **0.40%**
at 1,000. The bottom row shows each tool's run-to-run spread around its own median.

### Per-block instrumentation overhead on Linux

![Added wall time for one measurement window per block with Cyclemeter, perf stat and LIKWID](docs/benchmarks/reference-overhead.png)

With one measurement window per block, median added wall time across the three workloads was
**128–129 ns** with Cyclemeter RDPMC, about **27 µs** with LIKWID Marker API, and **55–56 µs**
with `perf stat` controlled by an acknowledged enable/disable pair for every block.
The plain workload took about **9 ns** at 10 rounds and **1.43 µs** at 1,000 rounds.

### RDPMC sensitivity

![A/A interval below the +0.05% threshold and positive-control interval entirely above it](docs/benchmarks/rdpmc-sensitivity.png)

With a fixed batch of 2,048 and 24 pairs per control, A/A measured **+0.0023%** in cycles.
Increasing the workload from 1,000 to 1,001 rounds measured **+0.0811%**. The positive-control
95% interval was **+0.0688% to +0.1034%**, above the **+0.05%** threshold.

A follow-up matrix with 24 pairs per control found **+0.0784%** in cycles for
**+0.1%** nominal work, with a 95% interval of **+0.0591% to +0.1019%**.
The **+0.05%** workload was INCONCLUSIVE at the **+0.05%** cycle threshold.
The same session found no clear wall-time gain from an experimental grouped RDPMC read.
See the [sensitivity matrix and overhead measurements](docs/benchmarks/README.md#fixed-batch-sensitivity-and-a-grouped-rdpmc-experiment).

### Same-process comparison with Google Benchmark on AMD and Intel

![Median interval widths and detection counts for Cyclemeter and Google Benchmark across arithmetic, branching and memory on AMD and Intel](docs/benchmarks/same-process/cross-host.png)

At **+0.01% nominal work**, Cyclemeter had the narrower cycle-change interval in **28 of 35**
workload and session combinations with an interval for both tools. That includes all 17
comparable combinations on Intel.
One Intel memory session had too few valid Cyclemeter pairs and stayed `INCONCLUSIVE`.
All 72 A/A intervals in the cross-host series included zero.

![Corrected cycle-change intervals for all six AMD arithmetic sessions in each series. Hollow markers indicate INCONCLUSIVE results](docs/benchmarks/same-process/amd-arithmetic.png)

In AMD arithmetic, Google Benchmark detected a positive cycle change in **4/6** sessions in both
series. Cyclemeter went from **1/6** to **6/6** with the same executable and time budget.
The repeat's median full interval width was **0.01112 percentage points** for Cyclemeter
and **0.01259** for Google Benchmark. All 24 AMD arithmetic A/A intervals across both
series included zero.

![Counter diagnostic showing about 576 extra retired instructions per window for all three paths and cycle-effect differences whose intervals span zero](docs/benchmarks/same-process/counter-diagnostics.png)

The separate diagnostic measured about **576 extra retired instructions per window** with
Cyclemeter RDPMC, Cyclemeter `read()`, and Google Benchmark. The cycle-effect differences
between paths were `INCONCLUSIVE` in this diagnostic. The +0.01% control adds one workload
step per 10,000. Cycle effects depend on the workload and host.
See the [methods, session data and plots](docs/benchmarks/same-process/README.md).

### QuickSort with six tools on AMD and Intel

Each process sorted the same **10000 unsigned integers** ten times, restoring the input before every sort.
We ran six sessions with an 18-second budget per method and session. A shared clock timed the sort body.
All 84 combinations of host, session and method passed the coverage check, including the clock-only baseline.

![QuickSort latency, reported cycles and retired instructions across six tools and a clock-only baseline](docs/benchmarks/quicksort/comparison.png)

| Cyclemeter RDPMC | Median latency | p95 latency | Core cycles | Retired instructions | Valid sorts |
|---|---:|---:|---:|---:|---:|
| Ryzen 5 3600XT | 505.81 µs | 520.93 µs | 2140614.5 | 1258452 | 42498 / 42610 |
| Core i7-7500U | 646.28 µs | 673.29 µs | 2246266 | 1258452 | 40666 / 42150 |

Cyclemeter had the lowest observed median sort latency among the six counter tools on both machines.
The clock-only medians were 502.93 µs and 644.38 µs. These differences include changes in execution
conditions. They do not isolate instrumentation overhead. Google Benchmark had the lowest relative
median absolute deviation in core cycles on AMD. On Intel, perf stat had the lowest.

![Ten consecutive QuickSort readings for each tool on both machines](docs/benchmarks/quicksort/first-ten.png)

The first ten Cyclemeter readings differed by only one retired instruction on each machine, while
cycles varied from 2065376 to 2112350 on AMD and 2225479 to 2324996 on Intel. The counters
have different boundaries across tools. In a separate check, ankerl::nanobench used **reference
cycles** on Intel and core cycles on AMD. Reference cycles cannot be ranked alongside core cycles.

[All six tools, ten readings per tool, coverage and repeat protocol](docs/benchmarks/quicksort/README.md) ·
[Benchmark source and reproduction](benchmarks/quicksort/README.md)

### Six-tool comparison on AMD and Intel

![Relative interval width, exact replay detections and physical detections for six tools](docs/benchmarks/adaptive-windows/six-tools.png)

Four tools returned A/B intervals across every CPU and workload combination. In their
**32 matched comparisons**, standard Cyclemeter had the narrowest normalized intervals
overall (**0.925**), followed by ankerl::nanobench (**0.942**). Only one comparison had
intervals from all six tools, so the width ranking excludes perf stat and LIKWID.

Cyclemeter detected **6/36** exact +0.01% cycle shifts in replay and **5/36** physical
controls. Google Benchmark and ankerl::nanobench each detected **6/36** physical controls.
The physical test adds one step to 10000. The actual cycle change varies by workload.
All 35 available Cyclemeter A/A intervals included zero.

[Coverage and session data](docs/benchmarks/adaptive-windows/six-tools/README.md) ·
[Previous six-tool run](docs/benchmarks/rdpmc-sampling/README.md#six-tool-comparison) ·
[Earlier pooled comparison](docs/benchmarks/six-tools/README.md)

### Adaptive A/B window results

![Cyclemeter detections out of 36 for adaptive, fixed and standard windows on AMD and Intel](docs/benchmarks/adaptive-windows/windows.png)

In a separate Cyclemeter-only run, each method had **18 seconds per workload and control**,
including calibration for the [adaptive selector](#adaptive-ab-windows). A and B shared a process.
Compared with standard region recording, adaptive windows raised detections from **8 to 18/36**
in the exact +0.01% replay and from **11 to 18/36** on hardware. The remaining **18/36**
in each adaptive test were `INCONCLUSIVE`.

Fixed one-call windows matched both adaptive totals. The selector chose one call in 28/36
cases. All adaptive detections came from arithmetic on both CPUs and branching on AMD.
Tied arithmetic counts made small shifts particularly easy to detect in replay.
[Window choices, controls and reproduction steps](docs/benchmarks/adaptive-windows/README.md)

### Execution variance on Intel branching and AMD memory

![A/B interval widths and exact +0.01% replay detections on Intel and AMD](docs/benchmarks/execution-variance/variance.png)

A follow-up [execution variance study](docs/benchmarks/execution-variance/README.md)
tested a fixed instruction sequence before each measurement. Each of six sessions
allowed 18 seconds per condition. Exact **+0.01%** replay detections stayed at **0/6** on
Intel branching and changed from **3/6 to 2/6** on AMD memory. Both methods
detected every larger physical control. The fixed sequence remains experimental.
The [experiment history](docs/benchmarks/execution-variance/history/README.md)
compares each change with its own control and explains why some narrower intervals
still missed real costs.

### Intel quartet estimator

Six Intel Core i7-7500U sessions used **18 seconds per configuration, workload and control**.
Both Cyclemeter estimators used the same RDPMC windows, with A and B measured in one process.

#### Precision

![Paired interval widths for all six Intel sessions, showing pooled ratios and medians of quartet log-ratios](docs/benchmarks/intel-quartets/precision.png)

On CPU 3 the median full interval narrowed from **0.04178 to 0.03516 percentage points**
for arithmetic with a fresh process and from **0.20302 to 0.06739** with a resident process.
The resident memory interval narrowed from **0.11089 to 0.09014**.

#### Detection

![Detection counts for the physical control and the exact cycle-change replay, separating INCONCLUSIVE results with and without an interval](docs/benchmarks/intel-quartets/detection.png)

The quartet estimator returned `INCONCLUSIVE` in all **42** physical controls with
**+0.01% nominal work**. The pooled estimator detected one. The separate A/A replay
of **+0.01% cycles** gave zero detections for both estimators. All 34 available
unshifted A/A intervals included zero. See the [protocol and session data](docs/benchmarks/intel-quartets/README.md).


See the [benchmark data, methods and commands](docs/benchmarks/README.md) to audit the figures,
regenerate them or repeat the measurements.

## Requirements

- GCC or Clang with C++17 and CMake 3.16 or later. The default build requires no third-party libraries.
- Linux uses `perf_event_open` for hardware events when the PMU, kernel and process permissions allow it.
  Linux x86-64 can use RDPMC. Other Linux architectures use grouped system calls where counters are available.
  Platforms without the Linux backend report latency only.
- Counter access depends on `kernel.perf_event_paranoid`, capabilities such as `CAP_PERFMON`, and any
  container policy. A latency-only report identifies unavailable counters.
- For the tests: GoogleTest. For the comparison tool and its tests: Python 3. For `scripts/verify.sh`: Ninja,
  `g++` and `clang++-19`.

## Quick start

```sh
cmake -S . -B build
cmake --build build -j

./build/examples/cyclemeter_basic_usage              # two blocks and their report; --json for JSON
./build/examples/cyclemeter_custom_events            # why equal instructions cost different cycles
./build/benchmarks/cyclemeter_instrument_benchmark   # cost and accuracy of the instrument on this machine
```

With [`just`](https://github.com/casey/just): `just build`, `just test`, `just example`, `just benchmark`,
`just verify`.

To try it on your own code without touching a build system, compile one file against the built library:

```sh
g++ -std=c++17 -O2 my_test.cpp -I include -L build -lcyclemeter -pthread -o my_test && ./my_test
```

### Measure a baseline and candidate from one command

Install Cyclemeter with `cmake --install build --prefix "$PWD/install"`. Use the
installed CLI with Python 3. On Linux the comparison pins both processes to one CPU.
Each command must write one Cyclemeter JSON report to stdout.

```sh
./install/bin/cyclemeter doctor
./install/bin/cyclemeter compare './baseline --json' './candidate --json' \
    --region work --max-cycles-increase 0.1% --precision 0.05% --output comparison
./install/bin/cyclemeter report earlier/summary.json comparison/summary.json --output history.html
```

To inspect one instrumented application or combine saved comparisons, use a new output
path for each command. The snapshot includes percentiles through p99.99, the worst sample
and available event ratios. Short tail populations are flagged.

```sh
./install/bin/cyclemeter run --output report.json ./application --json
./install/bin/cyclemeter analyze report.json --html snapshot.html
./install/bin/cyclemeter dashboard comparison --output dashboard.html
```

The doctor runs a small counter probe and reports the actual backend and the number of
valid cycle and instruction samples. On Linux it also reports the selected CPU and
visible sibling utilization, interrupt deltas and endpoint frequency changes. Noise warnings
are advisory. For reproducible runs, use the same explicit `--cpu`.
A portable build can run the doctor and display saved comparisons. Its latency-only
reports cannot support hardware-counter comparisons.

The comparison first runs the baseline against itself (A/A). Both bounds for each metric
must lie inside the corresponding symmetric tolerance and the interval must include zero
before the A/B phase starts. Each phase uses fresh processes in alternating order and can evaluate after 12,
24, 48 or 96 pairs, up to `--max-pairs` (default 48 per phase). Build both commands with
comparable settings. For short repeatable work, use the same fixed batch in each command.

`--max-cycles-increase` sets the regression threshold, in percent. `--precision`
optionally limits both distances from the cycle-change median to the interval bounds,
in percentage points. Set `Options::exact_samples_per_region` high enough to retain all
cycle samples when using this option. The intervals use the exact sign test with a Bonferroni correction
for all planned checks and metrics in each phase. Their coverage assumes independent
paired changes from a common distribution. CPU affinity alone cannot ensure these conditions.

An A/A cycle row includes `detection_floor_pp`, a planning estimate of the excess above
the decision boundary for 80% empirical sign-test power at this pair count. A null value
means the estimate is unavailable. The estimate never overrides the verdict.
The report also separates the achieved interval radius from the requested precision and
shows the uniform slowdown and speedup that would move this A/A interval past zero.
Fully covered pairs of events enable IPC and branch or cache miss-rate diagnostics.
The optional [`--max-p999-increase` guard](docs/measurement-quality.md#precision-and-tail-decisions)
checks both accepted and all observed latency. Each tail requires at least 10000 exact,
single-operation observations in each process.
[Assumptions and examples](docs/measurement-guide.md#what-the-estimated-detection-floor-means)

The CLI keeps all raw reports in `aa/` and `ab/`, along with `summary.json` and a
standalone `report.html`. The `report` command combines saved summaries into expandable
historical comparisons. Only compare historical runs with matching workloads and hardware.
Exit codes are 0 for OK, 1 for a confirmed A/B regression, 2 for incomplete or
incompatible measurements and 3 for INCONCLUSIVE, including an unresolved A/A check.
The existing `cyclemeter-run` and `cyclemeter-compare` remain available for fixed runs.

## Measuring a block

| | |
| --- | --- |
| `CYCLEMETER_BEGIN(name);` … `CYCLEMETER_END(name);` | Measure the statements in between. Both must be in the same scope, and the end must be reached. |
| `CYCLEMETER_SCOPE(name);` | Measure from this line to the end of the enclosing scope. Use it where the block can return or throw early. |
| `cyclemeter::region("name")`, `begin_measurement()`, `end_measurement(region, begin)` | The same without macros, for names built at run time. Look a region up once and keep the reference. |
| `cyclemeter::ScopedMeasurement` | RAII form of the function pair. |
| `cyclemeter::configure(options)` | Choose events, kernel mode, sampling, interrupt filtering and exact percentile capacity. |
| `cyclemeter::collect_report()` | Statistics of every region, combined over all threads, as plain structs. |
| `write_text_report`, `write_json_report` | Print a report for people or for tools. |
| `cyclemeter::reset()` | Forget all samples of all threads, for example after a warm-up phase. |

Rules that matter:

- **One thread per measurement.** A measurement begins and ends on the same thread, because counters belong to a
  thread.
- **Regions are shared.** Every thread that runs a block adds to the same statistics. The report combines running
  and finished threads.
- **Blocks can be nested.** An enclosing block is charged for the code inside its inner blocks, but not for
  measuring them. A few instructions per inner block remain, from its call site.
- **The name is the identity.** Two call sites that use the same name feed the same region.

```cpp
// A block that can leave early:
Result handle(const Request& request)
{
    CYCLEMETER_SCOPE(handle_request);
    if (!request.valid())
        return Result::rejected();
    return process(request);
}

// A name known only at run time:
cyclemeter::Region& block = cyclemeter::region("symbol." + symbol_name);   // once, outside the hot path
...
const cyclemeter::Measurement begin = cyclemeter::begin_measurement();
price(symbol);
cyclemeter::end_measurement(block, begin);
```

`collect_report()` returns plain structs, so a program can also use the numbers itself:

```cpp
for (const cyclemeter::RegionReport& region : cyclemeter::collect_report().regions)
{
    const double instructions = region.event(cyclemeter::HardwareEvent::instructions).mean;
    const double cycles = region.cycles.median;
    ...
}
```

## Reading the report

The head describes the run:

| Line | Meaning |
| --- | --- |
| `counters` | The read method is user space (`RDPMC`), a system call, or `unavailable, latency only`. When available, the suffix identifies user mode, combined user and kernel mode, or a fallback to user mode after a kernel refusal. A separate kernel request shows `kernel-only events requested` or `separate user and kernel events requested`. Check the sample counts to see what was actually recorded. |
| `sampling` | Shown when only one execution in N is measured, see [Sampling a hot path](#sampling-a-hot-path). |
| `threads` | How many threads measured, and how many of them had no counters. |
| `timestamps` | The clock behind latency and its frequency. A note appears when the processor does not mark its time-stamp counter as invariant, which is common in virtual machines. |
| `compensated` | Empty-pair estimates for the first worker. Each worker already applied its own correction. |

Each region then shows:

| Line | Meaning |
| --- | --- |
| `samples` | Valid latency samples. `interrupted` counts executions affected by a counter schedule change, CPU migration or instrument setup. These are excluded by default. `skipped` counts executions passed over by sampling. |
| `quality` | A diagnostic for repeatable workloads and the number of CPU migrations observed at measurement boundaries. |
| `latency ns` | Wall-clock time of the retained executions. |
| `all measured latency ns` | Includes valid times for discarded interruptions and incomplete operations. Shown when their inclusion adds readings. |
| `sample quality` | Counter schedule changes, instrument disturbances, counter read failures, counter coverage gaps and invalid timestamps. One sample can contribute to multiple counts. |
| `cycles` | Primary processor cycles, using user mode by default or legacy combined counting when requested and available. |
| `kernel cycles` and `kernel <event>` | Independent kernel-only readings requested through `Options::kernel_events`. |
| `instructions` | Retired instructions, with instructions per cycle when available. Check common coverage before interpreting this ratio. |
| other events | Minimum, mean and maximum per execution, with ratios such as misses as a share of branches or cache references. For `ref_cycles`, matching cycle and reference sample counts and a positive reference mean enable cycles per reference cycle. |

How to read it:

- Check [sample accounting](docs/report-reference.md#account-for-every-execution) before reading the numbers.
- Compare **instructions** for equivalent inputs and counting scopes. A change can point to a different code path.
- Use **median cycles** for typical processor cost. Check p99 for occasional expensive executions.
- Higher **latency** with similar cycles can indicate waiting, frequency changes or differences in coverage.
- Percentiles normally use the midpoint of a histogram bucket. A small change can stay within one bucket.
  Set `Options::exact_samples_per_region` before the first measurement to retain exact values for latency
  and both cycle distributions. The limit applies to each worker and to the merged region. If a distribution exceeds the limit,
  its percentiles use the histogram. The JSON field `percentiles_exact` identifies the method used.
- JSON schema version 2 adds `kernel_cycles` and `kernel_events` alongside the primary fields. Each region
  reports `counter_eligible_samples`, the measured executions admitted by the interrupt filter, including
  executions with unavailable counters or backward timestamps. Skipped executions are outside that denominator.
- `environment.worker_counters` lists each worker's read method, primary combined-mode flag and event
  availability. Its `regions` array includes eligible executions and valid counts for each primary and
  kernel event. An event with zero valid samples is unavailable for that comparison. Read failures and
  coverage gaps exclude affected hardware readings; a backward timestamp excludes only latency.
- Live reports snapshot one worker's region at a time. Collect CI reports after all work has finished so the
  counts describe the same run across all workers and regions.

### Measurement quality

`RegionReport::quality()` and the JSON field `quality` use the first matching rule below.

| Value | Condition |
| --- | --- |
| `incomplete` | Retained batches have mixed sizes or a measured batch threw an exception. |
| `insufficient` | Fewer than 100 valid latency samples remain. |
| `incomplete` | Any invalid timestamp, failed counter read, counter coverage gap or requested primary or kernel event with fewer readings than eligible samples. |
| `incomplete` | A benchmark measuring primary cycles has fewer than 100 residual cycle readings in either calibration window. |
| `below_resolution` | The benchmark median falls below the estimated minimum batch cost described below. |
| `noisy` | Benchmark warm-up reached its limit without converging. |
| `noisy` | More than 1% of measured executions were interrupted, or latency or measured primary cycles have a nonpositive median or p90 above 1.25 times the median. |
| `stable` | None of the above. |

Each latency and cycle distribution includes a conservative 95% interval for its population median.
JSON `median_ci95` holds the two endpoints in the same units as the distribution. It is `null`
below six samples. C++ exposes `median_low` and `median_high` when `samples >= 6`.
For n observations the lower one-based rank is `max(1, ceil(n/2 - sqrt(n*ln(40)/2)))`.
The upper rank is `n+1` minus the lower rank. This uses a Hoeffding bound on the two binomial tails,
with the observed extremes for small samples. Histogram intervals extend to the outer bucket
edges within the observed range. Coverage assumes independent, identically distributed samples.
Successive measurements can share cache and scheduler effects. Use independent paired runs
for regression decisions. The interval describes sampling uncertainty and cannot detect systematic bias.

Exact distributions also report median absolute deviation (`mad`) and an `outliers` count.
Both medians use nearest rank. A value is flagged when its absolute deviation exceeds
`3.5 * 1.4826 * MAD`. With zero MAD, every value different from the median is flagged.
The original values remain in all statistics. In histogram mode both JSON fields are `null`.
Check `percentiles_exact` before using their C++ values.

This is a diagnostic for repeated work of similar cost. Variable inputs can legitimately look noisy.
A stable result does not establish absolute accuracy. Inspect kernel distributions separately.
`discarded_samples` counts actual exclusions even if the filter was changed mid-run. The interruption
rate uses `counter_eligible_samples + discarded_samples`. A single execution can have several causes
and contributes at most once to the interruption count.

On Linux with the perf backend compiled in, Cyclemeter reads the CPU ID outside the counter windows.
`cpu_observations` counts pairs with two valid IDs. Different endpoints increment `cpu_migrations`.
Zero observations means migration data is unavailable. A thread that returns to the original CPU
between reads can go undetected. Virtual CPU IDs cannot show host thread movement.

The JSON report carries the same data. New fields extend schema version 2. Rebuild applications
against the matching library when updating the C++ headers. This abbreviated example
omits the newer `p50` (median), `p95`, `p999` (p99.9) and `p9999` (p99.99) fields.

```json
{
  "schema_version": 2,
  "environment": {"counter_access": "system_call", "kernel_mode_requested": false, "kernel_mode_counted": false,
                  "measure_one_in": 1, "events": ["cycles", "instructions", "branches", "branch_misses"],
                  "measured_threads": 1, "threads_without_counters": 0, "timestamp_source": "tsc", "...": "..."},
  "regions": [
    {"name": "sum_of_squares", "interrupted_samples": 5, "skipped_executions": 0, "counter_eligible_samples": 9995,
     "cpu_observations": 10000, "cpu_migrations": 0, "discarded_samples": 5, "quality": "noisy", "operations_per_sample": 1,
     "latency_ns": {"samples": 9995, "minimum": 381, "mean": 488.8, "median": 431, "p90": 603, "p99": 816, "maximum": 54702},
     "cycles": {"samples": 9995, "minimum": 1770, "mean": 2139, "median": 1936, "p90": 2720, "p99": 3552, "maximum": 12423},
     "events": {"cycles": {"...": "..."}, "instructions": {"samples": 9995, "minimum": 9735, "mean": 9735, "maximum": 9737}}}
  ]
}
```

## Choosing what to count

By default a thread counts cycles, instructions, branches and branch misses. `Options::events` replaces that
list with up to six events, chosen before the first measurement:

```cpp
cyclemeter::Options options;
options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions,
                  cyclemeter::HardwareEvent::cache_misses, cyclemeter::HardwareEvent::l1_data_misses,
                  cyclemeter::HardwareEvent::data_tlb_misses};
cyclemeter::configure(options);
```

| Event | Counts |
| --- | --- |
| `cycles`, `instructions` | Processor cycles and instructions of the thread, in user mode. |
| `ref_cycles` | Reference cycles from Linux `PERF_COUNT_HW_REF_CPU_CYCLES`, independent of frequency scaling where supported. |
| `branches`, `branch_misses` | Branches executed, and those the processor predicted wrongly. |
| `cache_references`, `cache_misses` | Linux generic cache references and misses. The hardware mapping depends on the processor. |
| `l1_data_misses`, `l1_instruction_misses` | Reads that missed the first-level data or instruction cache. |
| `data_tlb_misses`, `instruction_tlb_misses` | Address translations that missed the TLB. |
| `frontend_stall_cycles` | Cycles in which the processor could not supply instructions to execute. |

To observe frequency effects, request `HardwareEvent::cycles` and `HardwareEvent::ref_cycles`
together. They share a counter group. Compare their mean-count ratio across runs with matching
coverage and a positive reference count. The text report shows this ratio for primary events.
It is a relative measure over the counting window. It cannot identify every transition or
establish the physical clock speed of a virtual CPU. An unavailable event has zero samples.

Cycles are reported with percentiles, the others with minimum, mean and maximum. An event the processor or
hypervisor does not offer is reported as "not measured". Fewer events make each measurement cheaper. All threads
of a process count the same events, and the choice is final once any thread has measured; `configure()` throws
`std::logic_error` on a later change and `std::invalid_argument` for more than six events or a repeated one.

Events help investigate why equal instruction counts can cost different numbers of cycles. `examples/custom_events.cpp`
reads the same 65,536 values in memory order and in shuffled order:

```
read_in_memory_order
    cycles                    min      96,648  median     111,616  p90     141,312  p99     174,080  max     184,628  mean   116,617.2
    instructions              min     311,310  mean   311,310.2  max     311,313  2.67 per cycle
    cache misses              min         118  mean       229.1  max         602
    l1 data misses            min       8,743  mean     8,866.2  max       9,080
    data tlb misses           min         112  mean       120.0  max         138

read_in_shuffled_order
    cycles                    min   1,925,343  median   2,260,992  p90   2,588,672  p99   2,785,280  max   3,715,656  mean 2,305,817.0
    instructions              min     311,311  mean   311,313.6  max     311,318  0.14 per cycle
    cache misses              min      96,730  mean   107,092.8  max     118,832
    l1 data misses            min      70,372  mean    70,738.2  max      71,347
    data tlb misses           min      51,380  mean    52,070.1  max      53,027
```

The same instructions, twenty times the cycles, and the counters name the cause.

## Sampling a hot path

Measuring a block costs more than a short block does. On a path that runs for every message or request, that
cost slows the program down and changes what is being measured: caches and branch predictors then see the
instrument as much as the code. `Options::measure_one_in` measures one execution in N and only counts the
others:

```cpp
cyclemeter::Options options;
options.measure_one_in = 100;
cyclemeter::configure(options);
```

```
cyclemeter report
    counters      read with a system call, user mode
    sampling      one execution in 100 is measured, chosen at random
    ...
spin_1000
    samples                                53  skipped 4,947 (counted, not measured)
    instructions              min      11,005  mean    11,005.0  max      11,006  1.73 per cycle
```

- **Which executions are measured is random**, with N as the average distance. A fixed "every hundredth
  call" can fall in step with a pattern in the calls, and would then always measure, say, the first item of a
  batch.
- **A measured execution is measured exactly as without sampling.** Its numbers mean the same and can be
  compared with a run that measured every execution.
- **A skipped execution costs a few nanoseconds** (5 to 6 ns on the development machine, against
  10 to 13 µs for a measured one there). It reads neither counters nor the clock; it only counts
  itself, so the report still knows how often the block ran.
- **Nested scopes.** Cyclemeter estimates the cost of skipped inner measurements using the global
  begin/end path. A scope with an explicit interval also looks up its region on entry. Some of that
  work can remain in the enclosing measurement.
- **Global default.** The process-wide interval applies to ordinary scopes, begin/end pairs and
  compiler instrumentation. Threads pick up a changed interval at their next ordinary measurement.
- **Percentiles need samples.** With one execution in 1,000 measured, a p99 means something only after some
  hundred thousand executions.

### Deferred recording in a hot loop

Use one `DeferredRecorder` per thread for a non-nested region. Its random sampling interval is
independent of global sampling. By default, a selected sample is published on the next invocation,
including a skipped one. The work still costs time. Flush on the owning thread before reading a report.

```cpp
cyclemeter::DeferredRecorder recorder(cyclemeter::region("tick"), 100);
for (auto& tick : ticks)
    recorder.measure([&] { process(tick); });
recorder.flush();
```

A third constructor argument sets a positive buffer capacity. At capacity the next call
publishes just the oldest entry. A larger buffer postpones visibility and adds work to
an explicit flush. The destructor flushes all remaining samples. A reset invalidates pending samples. A selected operation
that throws is discarded and the exception propagates. Do not nest instrumentation inside the
callback, use the recorder inside a measured block, or pass it to another thread.

### Periodic monitoring

Call `cyclemeter::PeriodicReporter::poll()` on one existing telemetry thread.
The first call returns a cumulative report. Calls before the next interval return
`std::nullopt`. The reporter does not start a thread or reset samples.
[Worker flushes, snapshot costs and a C++ example](docs/measurement-guide.md#sample-a-hot-loop-and-collect-snapshots)

### Sampling one region at a different rate

Use an explicit interval on a hot path while keeping the global default for other calls.

```cpp
void on_tick()
{
    static auto& tick = cyclemeter::region("tick");
    const cyclemeter::ScopedMeasurement measurement(tick, 100);
    // Process this tick.
}
```

The second argument overrides the global rate for this scope. Each thread keeps a separate
random countdown for each region. A changed interval starts a new countdown. Use 1 to measure
every call. Zero throws `std::invalid_argument`. The report header describes the global setting.
Check `skipped_executions` and the measured and discarded counts for each region. Calls with the
same name share one result, even if some use the global rate.

## Counting kernel mode

Choose the event lists before the first measurement. The primary list uses user mode by default. For
independent counts in the same measured block, request an event in both lists.

```cpp
cyclemeter::Options options;
options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
options.kernel_events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
cyclemeter::configure(options);
```

- Clear `options.events` to measure kernel events only. Read results through `RegionReport::kernel_cycles`
  and `RegionReport::kernel_event()`.
- `Options::count_kernel_mode` retains the combined user-and-kernel mode for primary events, with user-only
  fallback. It cannot be combined with `kernel_events`; `configure()` rejects that combination.
- Both lists use one pinned group with up to six configured slots. An event in both lists consumes two slots.
  Hardware can support fewer simultaneous events. If a split group fails its initial read, Cyclemeter tries
  the primary events alone. A denied kernel event stays unmeasured. Check valid sample counts in the report.
- Kernel access generally requires `CAP_PERFMON` or a system policy that permits kernel profiling. Kernel
  counts can include system calls, page faults and interrupt handling on the measuring thread. Grouped
  `read()` can itself contribute kernel work to a measurement. Calibration subtracts a minimum observed
  cost; measure the remaining variation on the host and backend used for the benchmark.
- Compare independent kernel results with `cyclemeter-compare before.json after.json --counter-scope kernel`.

## Comparing two runs

`tools/compare_reports.py` (installed as `cyclemeter-compare`) reads two JSON reports and exits with status 1
when a region grew beyond the limits. It compares the mean of instructions and the median of cycles.

```
$ ./my_benchmark --json > before.json        # write_json_report() on the old code
$ ./my_benchmark --json > after.json         # and on the new code
$ tools/compare_reports.py before.json after.json
                           instructions (mean)                         cycles (median)
region                 baseline     candidate     change         baseline     candidate     change
sum_of_squares           24,583        24,583    +0.00 %            4,161         4,161    +0.00 %
reverse_numbers           7,579         7,806    +3.00 %!           1,296         1,296    +0.00 %

REGRESSION in 1 region(s) beyond the limits (instructions +1 %, cycles +5 %): reverse_numbers
```

| Option | Meaning |
| --- | --- |
| `--max-instructions-increase PERCENT` | Allowed growth of mean instructions per region. Default 1. |
| `--max-cycles-increase PERCENT` | Allowed growth of median cycles per region. Default 5. |
| `--require-region NAME` | Require this region in both reports and scope the comparison to the named regions. Repeat to add regions. The default checks every baseline region that measured instructions or cycles. |
| `--require-event NAME` | Require this event in each selected region of both reports. Repeat to add events. |
| `--min-samples N` | Minimum valid samples per required event in each selected region and report. Default 1. |
| `--require-exact-cycles` | Require cycle percentiles computed from all samples in both reports. |
| `--counter-scope primary\|kernel` | Select primary counters (default) or independent kernel-only counters. |
| `--min-counter-coverage PERCENT` | Require this valid-sample percentage in both reports. The default rejects a decrease wherever coverage is known. |
| `--pair BEFORE AFTER` | Add an independent pair. Repeated comparisons require at least six pairs including the first two positional files. |
| `--max-interrupted-percent PERCENT` | Limit interrupted executions as a share of all measured executions before filtering. Skipped executions do not count. Uses the eligible count and actual discards, falling back to the filter setting for older reports. |
| `--require-stable` | Require a `stable` quality rating for each selected region on both sides. |
| `--max-smt-busy PERCENT` | Require the busiest visible sibling CPU to stay within this utilization limit for each run. |
| `--max-interrupts COUNT` | Limit the selected CPU's interrupt delta for each process run. Softirqs are tracked separately. |
| `--max-frequency-change PERCENT` | Limit the absolute percentage change from start to end frequency for each process run. |
| `--report-only` | Print regressions and coverage problems without failing an otherwise readable comparison. |

| Exit status | Meaning |
| --- | --- |
| 0 | Everything comparable stayed within the limits. |
| 1 | A comparable region grew beyond a limit. |
| 2 | Reports were unreadable or measurements were incomplete or incompatible. |
| 3 | A repeated comparison is inconclusive and no regression was confirmed. |

Candidate-only regions are listed. Missing required regions, a different or unavailable requested combined
scope, and mixed exact/histogram cycle percentiles make the selected comparison incomplete. Coverage is
checked for each required event across the region and against the least-covered participating worker when
both reports contain worker detail. An explicit coverage floor lets CI tolerate a measured amount of loss.
Older reports can still be compared using their region latency count as a coverage approximation.

As a check in CI:

1. Build the benchmark on the target branch and write `baseline.json`.
2. Build it on the change and write `candidate.json`, on the same machine.
3. Require the guard's regions, events and sample counts. Set the cycle limit using repeated runs of the same
   build on the runner. This command requires both counters and exact cycle percentiles.

   ```sh
   tools/compare_reports.py baseline.json candidate.json \
     --require-region message_validation --require-event cycles --require-event instructions \
     --min-samples 1000 --require-exact-cycles
   ```

Instructions are comparable between machines with the same processor family and the same binary. Cycles are
comparable only on the same machine.

## Repeated measurements on Linux

Build both versions with the same compiler and flags. First run the same binary on both sides (A/A).
Choose a CPU allowed by `taskset -pc $$` and a new output directory for each run.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCYCLEMETER_BUILD_BENCHMARKS=ON
cmake --build build --target cyclemeter_accuracy
bench=build/benchmarks/cyclemeter_accuracy
export CYCLEMETER_COUNTER_ACCESS=system_call
batch=$(taskset -c 4 "$bench" 1000 1 calibrate)
python3 tools/run_pairs.py --cpu 4 --pairs 12 --output run-aa \
    "$bench 1000 2000 measure $batch" "$bench 1000 2000 measure $batch" \
    --min-samples 1900 --require-exact-cycles --min-counter-coverage 99.9 --max-interrupted-percent 1
```

For a positive control (A/B), change the second command to `"$bench 1020 2000 measure $batch"` and use a new
directory. This adds 2% more loop iterations. The amount of extra work depends on the compiler.
Then replace both commands with your own programs. Each must write one Cyclemeter JSON report
to stdout. Send diagnostic output to stderr. Commands are split into arguments without a shell.
The runner uses Linux `taskset`, alternates A/B and B/A and starts a fresh process for each run.
Choose a fixed counter backend for repeatability. Check the reported method because a requested
backend may be unavailable. Affinity cannot reserve a physical core on a shared host.

`tools/run_pairs.py` installs as `cyclemeter-run`. Its default is 12 pairs, with a 300-second timeout
per process (`--timeout`). Options after the two commands go to the comparator. Saved reports include
the requested CPU, model, kernel, architecture, hypervisor flag, governor when available, UTC start,
elapsed time, pair, position, side and executable SHA-256. The hash covers the executable only.
Keep the input, scripts, linked libraries and build settings fixed. A failed run leaves partial
reports in place and returns 2.

Both the paired runner and the reference script accept `--cpu auto`. They sample `/proc/stat`
over three 100 ms windows. Among allowed CPUs with complete load data they prefer known
topology and minimize the busiest window for the CPU plus visible SMT siblings.
Ties favour lower total family load, lower individual load and then lower CPU number.
The choice stays fixed across pairs. Unknown topology falls back to individual load.
For comparisons across separate invocations, pin the same explicit CPU in both.

`environment.host.smt_siblings` lists the other logical CPUs sharing the core according to
Linux topology. `run.noise.smt_busy_percent` is their highest busy percentage during the run.
Idle and I/O wait are counted as idle. Steal time counts as unavailable. Hidden topology,
no visible siblings or an insufficient sampling interval produces `null`. A guest sees only
the topology exposed by the hypervisor. Activity can include unrelated processes.

The runner records `run.noise` outside the measured code. It reads the selected CPU's
`/proc/interrupts` and `/proc/softirqs` columns before and after each command. Deltas cover
the whole process lifetime and include unrelated activity on that CPU. They cannot identify
a specific interrupted sample. `start_khz` and `end_khz` come from `scaling_cur_freq`.
`frequency_change_percent` is the absolute endpoint difference divided by the initial frequency
and multiplied by 100. It can miss intervening changes. `frequency_transitions` records the delta
of the cpufreq policy's `stats/total_trans` when exported. Unavailable readings and reset counters
produce `null`. A requested guard fails if its evidence is missing. Choose limits from A/A runs
of comparable duration on the target CPU.

To compare saved reports, pass the first two files as usual, then add `--pair BEFORE AFTER` for
each further pair in order. Use at least six independent pairs. Each file must be distinct.
The comparator checks settings across all reports, including counter access, event lists, exact
percentiles and available host metadata. It also checks each side's executable hash and the pair
labels when run metadata is present.

For each region and metric the comparator takes the percentage change **within each pair**, then
reports the median and a two-sided, distribution-free confidence interval based on binomial ranks.
Coverage is at least 95% for an independent sample of changes from a common distribution. This is
per metric, without adjustment for testing many regions. Repeated samples inside a single process
are one run. Correlated load or a systematic order effect can invalidate the interval.

- The upper bound at or below the limit passes. A lower bound above it confirms a regression.
- An interval spanning the limit is inconclusive. Check host load and repeat with more pairs.
- Incompatible data takes precedence over a regression, which takes precedence over uncertainty.
  No pairs are silently dropped. `--report-only` keeps the output and suppresses comparison failures.

### Preparing a region before a hot loop

After configuring Cyclemeter, call `cyclemeter::prepare_region(block)` on each thread that
will measure `block`. This optional call initializes the thread's counters, calibrates the
instrument on first use and allocates the region's sample storage. Like the first measurement,
it fixes the counter options. Call it outside timed blocks, before warming up the workload.
It records no sample and consumes no sampling slot. Repeating it preserves existing samples.
Setup still costs time and can affect cache state.

### Batching short operations

Use the opt-in helpers in `<cyclemeter/benchmark.h>` for repeatable work. Normal measurements
execute the block once. Calibration actually calls the operation, so keep its effects observable
to the compiler and make sure repetition is safe. Restore any required input state before recording.

```cpp
auto& block = cyclemeter::region("work");
auto operation = [&] { do_work(); };
const auto plan = cyclemeter::plan_batch(operation);
const auto batch = plan.size;
const auto warmup = cyclemeter::warm_up([&] {
    for (unsigned i = 0; i < batch; ++i)
        operation();
});
// Inspect plan.target_reached, plan.stable and warmup.stable before trusting the run.
for (unsigned sample = 0; sample < 2000; ++sample)
    cyclemeter::measure_batch(block, batch, operation);
```

Calibration times five trials per size using a steady clock, starting at one operation and doubling
up to the limit. A stable trial group has a positive median and a difference between its fourth
and second sorted times of at most 5% of that median. Once the median reaches the target, noisy
groups continue doubling until stable, at eight target durations or at the size limit.
`plan_batch` returns the size, target status and stability. `choose_batch_size` returns the size alone.
The target and limit default to 10 microseconds and 65,536 operations. Both must be positive.

`warm_up` takes a callable for a whole batch. Each window times five batches. It stops when the
last three window medians are positive and within 3% of the smallest, or at the window limit
(default 20, must be positive). Inspect `windows` and `stable` in the result. All calibration and
warm-up calls execute the supplied code outside the helper's recording loop. Restore input state
before recording. Repeated work can change cache locality and branch prediction.
Each measured batch contributes at most one sample. Divide the batch mean by
`operations_per_sample` for mean cost per operation, including loop overhead. Batch percentiles
describe whole batches and cannot recover individual tail latencies.

Use the same size in every worker and every run. A zero size throws `std::invalid_argument`.
An exception from the operation closes the measurement and propagates to the caller. The partial
batch is excluded from the regular distributions and its valid latency remains in `all_latency_ns`.
Mixed sizes or a failed measured batch set `operations_per_sample` to zero until reset. The comparator
rejects such regions and mismatched sizes. Older reports default to one operation per sample.

### Reference measurements

`cyclemeter_accuracy [rounds [samples [mode [batch|auto]]]]` defaults to 1,000 rounds per
operation, 2,000 samples (up to 1,000,000), mode `measure` and batch size one. `auto` calibrates
the batch size. `calibrate` prints the size for reuse. `measure` requests user cycles and instructions,
`split` adds independent kernel counts, `frequency` requests reference cycles alongside user cycles
and instructions, and `plain` runs without markers. The arithmetic workload
does not exercise kernel costs. Use a system call workload for those.

For example, run `taskset -c 4 "$bench" 1000 2000 frequency auto` to check reference counter support.
The standalone benchmark warms up the selected batch and collects 128 empty measurements on each
side of the workload. `region.benchmark` contains warm-up status, the two residual median costs in
cycles after ordinary compensation, and `minimum_reliable_cycles`. The threshold is 20 times
the larger residual p90 with a one-cycle floor before multiplication. This budgets 5% for residual
instrument cost. It is a heuristic per batch. No second subtraction takes place. Missing calibration
values are `null`. For `below_resolution`, increase the batch size and repeat. Normal application
measurements do not run these extra probes. Applications can attach `BenchmarkDiagnostics` to a
region report using their own warm-up and empty-window summaries.

The Linux reference script needs Python 3, `perf stat` and permission to count user events.
Repeat `--cpu` and `--rounds` to test CPUs and workload sizes sequentially. Use available CPU IDs.

```sh
python3 benchmarks/perf_reference.py "$bench" --cpu 4 --cpu 6 --pairs 12 --samples 2000 \
    --rounds 10 --rounds 100 --rounds 1000 --output reference.json
```

For each CPU and size R, the script calibrates one common batch size B or uses `--batch B`.
It measures R and 2R rounds with the same number of batches, alternating the order between
pairs. Each tool runs the same batch function in a separate process. Grouped `perf stat` uses
`instructions:u` and `cycles:u`. By default, `--perf-window controlled` starts with counters disabled.
After warm-up the child requests enable and disable around the batch loop using `perf stat --control`
and waits up to five seconds per acknowledgement. Failure stops the comparison. Some control
instructions still fall inside the window. Use `--perf-window process` for older binaries or perf
versions. This counts the entire plain process including its fixed warm-up. The other tools use markers.
For each tool, `(mean count per batch at 2R - mean count per batch at R) / B` estimates the
incremental cost of R extra rounds per operation. Fixed warm-up, outer loop and marker costs cancel
to the extent that they repeat. This does not estimate the absolute cost of one short call.

For each event, the script reports the median signed and median absolute percentage difference
relative to each reference, the p90 absolute difference, the MAD of signed differences in percentage
points and flagged one-based pair numbers. The flag rule matches the distribution rule above, using
the average of the two middle observations for even pair counts. A stable individual run can still
belong to an anomalous pair. `--output` saves a new JSON file with per-CPU settings, paired readings,
noise diagnostics, incremental counts and summaries including the largest absolute difference. Missing or multiplexed perf counts, non-increasing
counts, inconsistent counter access, migrations, counter or timestamp failures, incomplete event
coverage and fewer than 95% retained Cyclemeter batches fail the comparison. Inspect the saved
quality labels and interruptions. Noisy pairs remain visible. Run-to-run load and the different
counting windows can affect agreement, especially for cycles.

For an optional LIKWID reference, build against a LIKWID installation with the perf_event backend.

```sh
cmake -S . -B build-ref -DCMAKE_BUILD_TYPE=Release -DCYCLEMETER_BUILD_BENCHMARKS=ON \
    -DCYCLEMETER_BENCHMARK_LIKWID=ON
cmake --build build-ref --target cyclemeter_accuracy
python3 benchmarks/perf_reference.py build-ref/benchmarks/cyclemeter_accuracy \
    --cpu 4 --likwid required --output reference-likwid.json
```

`--likwid auto` uses the Marker API when the benchmark reports `likwid-perf` in `capabilities`
mode. Otherwise it warns and continues with perf alone. `required` fails without support and
`off` skips LIKWID. Once selected, a failed marker run fails the comparison. The script sets
the process, CPU and two user events for the `likwid` mode. Check support and event meanings on
the target processor. The AMD and Intel defaults can be overridden with
`--likwid-events 'EVENT:COUNTER,EVENT:COUNTER'` in instructions, cycles order. All three tools
can share the same kernel and hardware counters. Agreement cannot establish their absolute accuracy.

### Estimating cycles for very short operations

Use `<cyclemeter/benchmark.h>` for a synchronous benchmark with its own user-mode cycle counter.
This does not reset application regions or change their event selection. Use only repeatable
work with observable effects. The pilot, warm-up and retries also execute the callback.
Keep it on the calling thread and do not fork inside it.

```cpp
cyclemeter::BenchmarkOptions options;
options.target_relative_error = 0.001;  // 0.1%
options.confidence_level = 0.95;
options.retain_samples = true;
auto result = cyclemeter::benchmark("lookup", [&] { do_work(); }, options);
result.print();
```

`benchmark_batches(name, batch, options)` lets the caller supply the loop. Each call to
`batch(n)` must do exactly n operations. The result estimates steady-state cycles per operation,
including loop costs. Repetition changes cache state, prediction and overlap between operations.
Use ordinary regions for individual latency, instructions or kernel measurements.

The defaults are 15 runs (9–101), 11 samples per size (3–1,000), seed 42, maximum batch
65,536 (4–65,536), and the target and confidence shown above. The target must be in (0, 1)
and confidence in [0.90, 0.99]. Invalid options throw `std::invalid_argument`.
When no counter opens, `quality` is `unavailable`, `runs` is empty and no work executes.
The reader uses the usual RDPMC or system-call selection. It retries invalid counter reads,
schedule changes, coverage gaps and observed CPU changes up to eight attempts per window.
Eight failed attempts throw `std::runtime_error`. Callback exceptions propagate.

With `fixed_batch_step = 0`, the pilot doubles the step from one up to `max_batch_size / 4`
rounded down. At each step it warms up the largest batch before recording an empty-window
median and nine samples at each of the four sizes. Three sweeps alternate between ascending and
descending size. Each visit has one unmeasured conditioning batch and three measured batches.

The signal is the smallest increase between adjacent size medians or between the empty
median and the smallest size median. The pilot stops when `signal * target_relative_error`
covers one cycle, the empty cost and the spread from the second to the eighth sorted count
at every size. The fit residual across the four medians must also stay within the target.
Once a candidate's signal covers the read cost, the pilot can stop early when elapsed pilot time
plus twice the last candidate's duration reaches 500 ms. This estimates the cost of trying the
next, larger step. If no tested step passes, `pilot_limited` is true and the pilot uses the qualifying
step with the smallest worst relative spread or fit residual, keeping the smaller step on ties.
If no step's signal covers the read cost, it searches through the batch size limit and uses it.
A positive fixed step skips the pilot.

Warm-up repeats the largest batch until five milliseconds have elapsed or 256 calls have completed.
The time check is between calls. After step selection, it also measures five largest batches per
window. Cycle and elapsed-time medians must each agree within 3% of their respective minima
for three consecutive windows, with at most 20 windows. `warmup_windows` counts this second phase.

Each run visits four sizes (one to four times the step). At each visit the callback executes
one unmeasured batch followed by up to 16 measured batches of the same size. Longer visits
reduce size changes but may also cluster observations during a disturbance. The order is
shuffled every four visits to each size and rotated after each pass through the sizes. The
last group can be partial. Conditioning calls stay outside the recorded sample count and
the raw P99. Every valid count at the largest size contributes to its P99, including slow observations.

The median of the six pairwise slopes between the four batch medians estimates cycles per
operation. A constant measurement cost cancels. The two 31-sample empty medians measure calibration drift
without a second subtraction. `runs` holds the medians, slopes and fit residuals. Enable
`retain_samples` to keep all accepted counts grouped by size. `samples` and `discarded`
cover the final measurement phase only.

| Result | Interpretation |
|---|---|
| `cycles_per_operation`, `mad` | Median and median absolute deviation of run slopes, in cycles per operation |
| `interval` | Two-sided binomial rank interval for the median assuming independent runs from a common distribution |
| `relative_uncertainty` | Larger distance from the median to either bound, divided by a positive median |
| `relative_residual` | Median across runs of the largest absolute deviation from the fitted line with median intercept, divided by the estimated cost of one step (at least one cycle) |
| `calibration_drift` | Absolute change in empty-window median, in cycles |
| `pilot_limited` | True when the automatic pilot reached its size or time budget without meeting its target |
| `largest_batch_median`, `largest_batch_p99` | Median and nearest-rank P99 of all accepted raw counts at four times the step, in cycles, even when `retain_samples` is false |

With fewer than 100 largest-batch samples, nearest-rank P99 equals the sample maximum.

Quality checks apply in order. A nonpositive median or lower bound gives `below_resolution`.
Failed warm-up or more than 1% rejected attempts gives `noisy`. Drift exceeding the target
fraction of one step gives `calibration_drift`. Excess relative residual gives `nonlinear`.
A limited pilot, an interval exceeding the target or a budget below one cycle per step gives `uncertain`.
Otherwise the result is `stable`. Correlated runs and systematic effects can invalidate the
uncertainty estimate. A narrow interval alone cannot establish accuracy.

```sh
"$bench" 10 1980 short auto
"$bench" 10 1980 short 2048
```

The standalone `short` mode uses the pilot when the size is omitted or `auto`. An explicit
maximum size B must be divisible by four and fixes the step at B/4. The sample budget
(180–60,000) rounds down to complete groups of 60. JSON includes the actual count, per-run
slopes, raw counts by ascending size, pilot status and largest-batch statistics. Missing
counters or a failed read sequence return status 2.

### Same-process A/B cycle estimates

Use `cyclemeter::paired_cycle_change_percent` from `<cyclemeter/benchmark.h>` when the benchmark
measures A and B in one process. Pass four `CycleQuartet` values with their chronological cycle
counts, labeled `CycleQuartetOrder::abba` or `CycleQuartetOrder::baab`. Use two of each order
for a balanced attempt and leave invalid windows unset. Each complete quartet contributes
`log((B1 + B2) / (A1 + A2))`. The function converts the median log-ratio to a percent change.

An attempt with fewer than three complete quartets has no estimate. Collect independent attempts
and keep the result `INCONCLUSIVE` when coverage or the decision interval is insufficient.
The function returns a single paired observation.

### Adaptive A/B windows

For a repeatable workload, keep the total work fixed while varying how often A and B alternate.
A four-quartet group has 16 windows. For 768 measured calls per attempt, use
`48 / calls_per_window` groups. Pass each group's `paired_cycle_change_percent` result, including
missing estimates, to `paired_cycle_groups_percent`. It returns **one** median log-ratio converted
to percent for the whole attempt, requiring at least 90% valid groups.

Before measuring a comparison, collect 10 independent A/A attempts at each of 1, 4, 12 and 48
calls per window. Fill one `CycleWindowTrials` per size in `cycle_window_sizes` order with the
percent changes and total elapsed time including rejections. Pass the array to `choose_cycle_window`.
It needs nine valid attempts per eligible size and minimizes the 75th percentile of absolute log
errors times the square root of seconds per valid attempt. Ties favor shorter windows.

Charge calibration to the budget, exclude pilot samples from the interval, and freeze the choice
for fresh A/A and A/B measurements. Keep `INCONCLUSIVE` if no size qualifies or the decision
interval is insufficient. This opt-in API leaves the single-operation batch pilot unchanged.

## Using Cyclemeter in your project

Follow [Building and testing](#building-and-testing) to link the library. Place
`CYCLEMETER_SCOPE(name)` at the start of each block you want to measure. The marker records a sample
when the scope exits, subject to your sampling settings.

For a benchmark, warm up the workload, then call `cyclemeter::reset()` before the measurement loop.
After the workload finishes, pass the result of `cyclemeter::collect_report()` to
`cyclemeter::write_json_report()` with an output stream. Use the same inputs and build settings for
the baseline and candidate. See [Comparing two runs](#comparing-two-runs) for the comparison command.

In a running application, start with a few representative blocks. Use `Options::measure_one_in` to
sample frequently called blocks and collect a report at the end of the workload or phase you want to
measure. To measure a separate phase, save the current report before resetting.

## Getting trustworthy numbers

- **Measure the build you ship.** Release configuration, the same compiler and flags.
- **Warm up, then `reset()`.** The first executions fill caches and train the branch predictor.
- **Collect many samples.** Compare medians and minimums, never single samples. A few thousand executions are a
  reasonable start.
- **Keep the thread on one core** when you can (`taskset -c N ./benchmark`), and keep the machine quiet.
- **Compare on the same machine.** Cycles and latency depend on the processor, its frequency and its caches.
- **Short blocks: measure a batch.** Put a loop of executions inside one begin/end pair and divide. The
  instrument benchmark shows that both ways agree.
- **Check the report head.** `counters unavailable`, a thread without counters, or many interrupted samples mean
  the numbers below need care.
- **Prefer bare metal for absolute numbers.** A shared virtual machine adds noise to cycles and far more to
  latency; instructions stay stable there.

## How a sample is taken

```
CPU | schedule sequence | counters | timestamp | ... block ... | timestamp | counters | schedule sequence | CPU
```

- **Counters.** Each thread opens one pinned `perf_event` group with the chosen events (user mode, and kernel
  mode on request) the first time it measures. The counters never stop; a sample is the difference of two readings. They are read
  with `RDPMC` in user space when that is possible and faster, otherwise with one `read()` system call. The
  choice is made per thread. On x86, execution fences order the RDPMC snapshots. Failed reads keep their
  recorded latency without retrying a different backend within the sample. A change in the difference
  between enabled and running time invalidates the hardware counts for that sample.
- **Timestamps.** The two timestamp reads sit inside the counter reads. Native x86-64 builds use
  `LFENCE; RDTSC; LFENCE` at entry and `LFENCE; RDTSC` at exit. The calibration reference is
  `CLOCK_MONOTONIC_RAW` on Linux and `std::chrono::steady_clock` elsewhere. Apple Silicon builds
  use `mach_continuous_time` with the Mach timebase. Other targets and forced portable builds use
  `std::chrono::steady_clock`. On Linux x86-64 an invariant TSC can use a comparison shorter than 20 ms when both endpoint
  readings are on the same CPU and the clock brackets bound the relative endpoint error to 10 parts per million.
  Otherwise a report collected early waits for the 20 ms comparison window.
  See the [calibration and six-session comparison](docs/benchmarks/tsc-calibration/README.md).
- **Interrupted samples.** A change in the kernel's counter metadata sequence flags a metadata update
  during capture. A different CPU at the two observations also flags the sample. Interrupts without
  a metadata update and a move away and back between observations can go undetected.
  A sample also counts as interrupted when the instrument had to do one-time setup inside the block, such as
  the first use of a region there. The filtered statistics exclude these samples by default. Their valid
  latency readings remain in `all_latency_ns`.
- **Compensation.** Every thread first measures an empty block 256 times. The minimum for each quantity
  estimates recurring overhead. The worker subtracts that estimate with a floor of zero. Residual bias can
  remain in either direction. See the [worked calculation](docs/measurement-internals.md#5-remove-estimated-overhead-and-publish).
- **Nested blocks.** A thread counts the begin/end pairs it completes and clocks the time it spends in
  those made inside another measurement. An enclosing block subtracts that time, and one calibrated pair
  cost per inner pair, from its own sample.
- **Sampling.** After each measured execution a thread draws at random how many executions to leave
  unmeasured, between 0 and 2 (N − 1). A skipped begin/end pair only counts itself in its region. What it
  costs is calibrated as well, 64 skipped pairs inside one measured block, so that an enclosing block can
  subtract it.
- **Recording.** Each worker publishes a sample and its diagnostics under one version number.
  The uncontended publication path takes no mutex. A live collector requests a pause for that worker's
  region and retries if a write overlapped its copy. Collecting large exact distributions can delay
  the worker. Prefer collection between runs. The default histogram uses 32 buckets per power of two.
  Exact mode stores bounded values and sorts them during collection.
- **fork().** The child closes the counters it inherited, which still count the parent's threads, opens its own
  and starts without samples.

## Limits

Historical measurements from the KVM development guest before coherent live snapshots (AMD Zen 4,
counters read with a system call):

| | |
| --- | --- |
| One begin/end pair | 10 to 13 µs of wall-clock time, spent outside the measured window |
| A begin/end pair that sampling skips | 5 to 6 ns |
| Left in an empty block after compensation | 0 instructions, 5 to 50 cycles, 10 ns |
| Measuring every call against one batch of 1,000 calls | 11,015 against 11,017 instructions per call; 6,080 against 6,095 cycles |
| A block with 10 measured blocks inside, against the same block unmeasured inside | +0.5 % instructions, +0.7 µs latency, +16 to 24 % cycles |

Measure the cost of a pair on the CPU and counter backend used by your benchmarks. The values above come
from the KVM development machine.

In five historical alternating Release runs on macOS arm64 with the portable clock and counters disabled, the median
empty pair took 34.6 ns before coherent live snapshots and 49.4 ns with a mutex per sample. The skipped pair took about
4 ns in both builds. These figures describe the portable benchmark on that host.

Known limits:

- The resolution limit depends on the measured overhead. Check `minimum_reliable_cycles` when calibrated. For short blocks, [measure a batch](docs/short-operations.md).
- Cycles do not include waiting. A block that blocks on a lock or on I/O shows it in latency only.
- Primary hardware events count user-mode work by default. Use the explicit kernel list or combined mode
  to observe kernel instructions and cycles.
- Counters belong to a thread. Work handed to another thread has to be measured there.
- Every measuring thread calibrates itself when it starts, which takes a few milliseconds where counter reads
  are slow. Programs that start many short-lived measuring threads pay that each time.
- `Options::measure_one_in` sets the global default. Each thread shares one countdown across ordinary regions.
  [Explicit intervals](#sampling-one-region-at-a-different-rate) use a separate countdown per thread and region.
  Each `DeferredRecorder` owns its own countdown.
- An enclosing block still carries roughly a hundred cycles per measured block inside it on the development
  machine. Compare instructions, not cycles, for blocks that contain other measured blocks.
- Each measuring thread uses one of the processor's counters per chosen event (commonly 6 or 8 exist) and one
  file descriptor per event. A thread that cannot open its counters measures latency only and is reported in
  the `threads` line.
- The default uses about 46 KiB per region and thread that executed it. Exact mode reserves three arrays of 8-byte
  values per region and thread, each with `exact_samples_per_region` entries. Kernel cycles add a histogram
  and, in exact mode, a fourth array.
- Processors that mix two kinds of cores (performance and efficiency) are not handled: the counters are opened
  for one kind only.
- As a shared library it must stay loaded: it registers `fork()` handlers that cannot be removed.
- A block spanning `fork()` loses its counter deltas in the child. It is interrupted and filtered by default.
  With `discard_interrupted_samples = false` the child can retain its valid latency. See the [fork tests](tests/fork_test.cpp).

## Troubleshooting

| Symptom | Cause and remedy |
| --- | --- |
| `counters      unavailable, latency only` | The process may not open counters. Check `sysctl kernel.perf_event_paranoid` (needs 2 or lower, or `CAP_PERFMON`), that the machine has a performance monitoring unit (`perf stat true` works), and that a container's seccomp profile allows `perf_event_open`. |
| `threads … without hardware counters` | Those threads could not open counters, usually because file descriptors ran out. Raise `ulimit -n` or choose fewer events. |
| An event shows `not measured` | Check the event list, counting scope, worker availability and sample counts. Unsupported events, failed reads and incomplete coverage can all leave a slot without observations. |
| Most samples are `interrupted` | The block sleeps, waits, or runs long enough to be switched out, or the machine is overloaded. For blocks that wait on purpose, turn `discard_interrupted_samples` off. |
| The program runs much slower while measuring | Counter reads can be expensive in a virtual machine. Check the backend and empty-pair cost. Try fewer events or larger batches and compare with an uninstrumented run before drawing conclusions. |
| `timestamps … (not marked invariant by the processor)` | Usual in virtual machines. Latency then depends on how steady that counter is on the machine; cycles and instructions are not affected. |
| `std::logic_error` from `configure()` | The events or kernel mode were changed after a thread had measured. Choose both before the first measurement; `measure_one_in` and `discard_interrupted_samples` may change later. |
| `user mode only (the kernel refused to count kernel mode)` | The process may not count kernel events. For a dedicated benchmark that needs them, grant `CAP_PERFMON` to the measuring process or service. |
| Mean and maximum jump with `count_kernel_mode` | Interrupts that arrive during a block are counted with it. Compare minimum and median. |
| Numbers of a nested block look inflated | First check instructions; cycles of an enclosing block keep a small cost per inner block. See [Limits](#limits). |
| `CYCLEMETER_COUNTER_ACCESS=user_space` or `=system_call` | Environment variable that overrides how counters are read, for diagnosis. |

## Building and testing

```sh
just build        # configure and build the library, benchmark and examples
just test         # unit tests and the tests of the comparison tool
just verify       # every configuration, see below
just benchmark    # cost and accuracy of the instrument on this machine
just example      # both examples
just compare before.json after.json
```

The test build needs an installed GoogleTest package.

```sh
cmake -S . -B build-tests -DCYCLEMETER_BUILD_TESTS=ON
cmake --build build-tests -j
(cd build-tests && ctest --output-on-failure)
```

Using it from another CMake project:

```cmake
add_subdirectory(third_party/cyclemeter)
target_link_libraries(my_target PRIVATE cyclemeter::cyclemeter)
```

or, after `cmake --install build --prefix /opt/cyclemeter`:

```cmake
find_package(cyclemeter CONFIG REQUIRED)   # Configure the consumer with -DCMAKE_PREFIX_PATH=/opt/cyclemeter.
target_link_libraries(my_target PRIVATE cyclemeter::cyclemeter)
```

| CMake option | Effect |
| --- | --- |
| `CYCLEMETER_DISABLE` | The `CYCLEMETER_*` macros compile to nothing in every target that links the library. |
| `CYCLEMETER_FORCE_PORTABLE` | Use only `std::chrono`: no counters, no TSC. |
| `CYCLEMETER_BENCHMARK_LIKWID` | Off by default. Adds the optional LIKWID mode to the accuracy benchmark. |
| `CYCLEMETER_BUILD_TESTS` | Off by default. Enable to build the GoogleTest suite. |
| `CYCLEMETER_BUILD_BENCHMARKS`, `CYCLEMETER_BUILD_EXAMPLES` | On by default only for the top-level project. Examples include basic usage, custom events and, when enabled, compiler instrumentation. |
| `CYCLEMETER_BUILD_LLVM_PASS` | Off by default. Build the [function instrumentation pass](docs/compiler-instrumentation.md) with matching Clang and shared LLVM 20 or 21. |
| `CYCLEMETER_INSTALL` | Generate install rules; on by default only when top-level. |

The tests cover the histogram, the per-thread recording, measuring and compensation, nesting, threads that start
and finish, `reset()`, `fork()`, threads without counters, the choice of events, sampling, kernel-mode counting,
both report writers and the comparison tool. Tests that need hardware counters skip themselves where there are none.
Set `CYCLEMETER_REQUIRE_SPLIT_COUNTERS=1` on a kernel-capable Linux test runner to make the split-counter test
fail if the independent user and kernel counters cannot be read.

Cyclemeter CI builds and tests the Linux backend on Ubuntu and the portable backend on macOS with
`-Werror`. The Ubuntu job checks tracked C++ files with `clang-format-19` and runs `clang-tidy-19`
using the build's compilation database. The regular jobs leave the optional LLVM pass disabled.

The separate Cyclemeter Linux PMU workflow uses the `cyclemeter-pmu` runner on `main`. It runs on
Tuesdays at 12:13 in `Europe/Sarajevo`. The `linux_pmu` input is enabled by default in manual runs.
On a Linux x86-64 machine with PMU access, run `bash scripts/verify-pmu.sh build`
after building with tests and benchmarks enabled. It checks the backend reported by ordinary regions
and automatic batches before running the tests with each backend.

The hardware job also runs the RDPMC sensitivity check with a fixed batch of 2,048 operations and
24 pairs each for A/A and a positive control (1,001 workload rounds versus 1,000). The upper bound
of the A/A interval must be at most +0.05% in cycles. The lower bound of the positive-control interval
must exceed +0.05%. When the lower bound is at or below the threshold and the upper bound exceeds it,
the result is `INCONCLUSIVE` (exit 3 unless either control definitively fails). To run the same check
locally, use
`python3 tools/check_rdpmc_sensitivity.py build/benchmarks/cyclemeter_accuracy --output rdpmc-results`.

`scripts/verify.sh` prints one line per step and exits nonzero if any step fails:

- GCC and Clang with warnings as errors,
- AddressSanitizer with UndefinedBehaviorSanitizer, and ThreadSanitizer,
- counters read in user space, forced,
- the portable fallback without counters,
- a shared library,
- the formatting check,
- an installed package used by another project, and the library added as a subdirectory of a C++23 project with marks enabled and disabled.

## Security

Use a dedicated account for a self-hosted PMU runner. The project's runner grants that service
`CAP_PERFMON` and admits only the Linux PMU job from the canonical workflow on `main`.
Keep PMU access scoped to the benchmark process or service. Without PMU access, Cyclemeter
can still report latency.

Use reports from trusted benchmark runs. The comparison gate rejects duplicate JSON keys
and invalid counter statistics as unreadable reports with exit status 2.

## Layout

```
include/cyclemeter/   measurement, reporting, benchmark and compiler annotation headers
compiler/             optional LLVM function instrumentation pass
src/                  measuring, per-thread recording, statistics, report writers
src/perf_events/      counters through Linux perf_event_open and RDPMC
src/portable/         stand-in where no counters can be read
tools/                paired Linux runner, JSON comparisons, counter probe and doctor CLI
tests/                unit tests
benchmarks/           what the instrument costs and how well it reproduces a known workload
examples/             basic usage, and choosing events
scripts/              verify.sh: every build configuration
```

## License

Cyclemeter is distributed under the [MIT License](LICENSE).
