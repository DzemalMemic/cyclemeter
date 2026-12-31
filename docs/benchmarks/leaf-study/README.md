# Which costs can we avoid?

**Six sessions on each CPU, 18 seconds per condition.** When the caller needs cycles and
retired instructions, skipping the two clock reads reduced the median cost of a raw
measurement by **38.63% on AMD** and **21.40% on Intel**. The two modes have different
outputs. An application that also needs latency must keep a clock.

[Overhead](overhead.csv) · [All A/A and A/B measurements](measurements.csv) ·
[Block totals](blocks.csv) · [Observed ranges](ranges.csv) ·
[Protocol and reproduction](../../../benchmarks/quality/README.md)

## Cost of one empty call

![Median empty-call cost and the six-session range on both CPUs](overhead.png)

| Mode | AMD median ns | Intel median ns | AMD p99.9 ns | Intel p99.9 ns |
| --- | ---: | ---: | ---: | ---: |
| Published region, two events | 110.53 | 170.90 | 170.5 | 471 |
| Full leaf, two events and time | 114.42 | 163.61 | 186 | 511.5 |
| Leaf, two events without time | 70.21 | 128.59 | 120.5 | 428 |
| Leaf, cycles only | 49.36 | 77.43 | 95 | 357.5 |
| Leaf, latency only | 47.29 | 48.38 | 100 | 281.5 |
| Published region, one in 100 | 14.07 | 17.58 | 140.5 | 250.5 |

The median column uses 512-call batches, then takes the median of six session medians.
The p99.9 column takes the median of six **individual-call** p99.9 values, including the
outer clock reads. Do not subtract one column from the other. The empty workload also
includes the driver's validity checks. For sampling, most calls do no measurement.

[Raw leaf measurements](../../measurement-quality.md#leaf-measurement-api) return
optional values directly. The normal region API compensates measurement cost and updates
per-worker statistics. The full leaf took more time than the published region on AMD.
On Intel, the full leaf had a lower median and a higher individually timed p99.9.
Use the mode required by the application. These numbers do not predict the throughput
of a production trading system.

## How much does the input matter?

![Six-session ranges for cycles with matching A/A and A/B inputs](ranges.png)

The experiment includes **360 workload conditions** and **72 empty-call conditions**.
In each workload process, A and B share the input, address and CPU. Input seeds and
offsets change across sessions. A/A uses 10000 steps on both sides and A/B adds one
step to B. The expected increase in the step count is 0.01%. The cycle effect depends
on the actual step, the compiled code and the processor.

The Intel random-branch A/A range was −0.00524% to +0.01355%. The physical A/B range
was −0.01796% to +0.01934%. On AMD with a 2 MiB allocation the respective ranges were
−0.00473% to +0.00861% and +0.00598% to +0.02070%. In both cases they overlap.
Six sessions give too few independent votes for a family-wide decision over 30 conditions
per CPU, so all cells retain `INCONCLUSIVE`. The chart shows descriptive ranges.

### What the baseline actually measured

Each cell is the median of 12 per-process A means, including A/A and A/B, rounded to
the nearest unit. The means use all accepted quartets and include raw measurement cost.

| Workload | AMD cycles | AMD instructions | AMD ns | Intel cycles | Intel instructions | Intel ns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random branch | 68249 | 85333 | 16015 | 122918 | 85332 | 35223 |
| Predictable branch | 30289 | 90333 | 7128 | 40791 | 90332 | 11627 |
| Random branch with SMT competitor | 79986 | 85333 | 18945 | 150649 | 85332 | 43501 |
| 2 MiB pointer walk | 377490 | 40333 | 86985 | 414968 | 40333 | 119176 |
| JSON numeric field | 545487 | 1395345 | 130209 | 1037165 | 1560342 | 297990 |
| Order book update | 1856481 | 860468 | 433998 | 2030705 | 990605 | 583697 |

The random-branch median instruction count stayed the same with the sibling active.
Cycles increased on both CPUs. This experiment changes sibling load. It cannot attribute
the increase to any single shared resource. The numeric field and book kernels are
synthetic. Cross-host instruction counts can also vary with compiler and library builds.

### Missing observations

Each condition contains 36 half-second blocks. In AMD session 2 a single block had
no usable quartet in each of three conditions, the 64 MiB A/A and A/B runs and the
book A/B run. Their partial totals remain in the tables, and the corresponding six-session
ranges are marked incomplete. In AMD session 6 the book A/B run rejected 7854 of
9986 quartets (78.65%). Surviving measurements can be biased by such losses.
No session was replaced because it had high variance or an unfavorable result.

## Sensitivity controls

![Sessions resolving a uniform change, physical work and a periodic burst](sensitivity.png)

We repeated the [established process study](../execution-variance/stage/bursts/README.md#method)
on AMD memory and Intel branching. Each CPU ran six sessions of 17 conditions with
18 seconds per condition, including process startup and retries. Each eligible process
contributes one vote. The table uses the mirrored schedule and the primary whole-loop
estimate except where the position is named. The [1872 interval rows](control.csv)
include all schedules and diagnostics. Several rows share the same observations.

| Check | AMD memory | Intel branching |
| --- | ---: | ---: |
| A/A interval contains zero | 6/6 | 6/6 |
| Median A/A interval width, percentage points | 0.011245 | 0.030377 |
| Replay with B cycles multiplied by 1.0001 | 6/6 | 0/6 |
| Replay with B cycles multiplied by 0.9999 | 6/6 | 1/6 |
| One extra step per 10000 | 0/6 | 0/6 |
| Eight extra steps every eighth group, whole loop | 6/6 | 0/6 |
| Same burst, affected position only | 6/6 | 6/6 |
| Larger positive control | 6/6 | 6/6 |

The two replays scale B in the same A/A captures. The [directional thresholds](../../measurement-quality.md#precision-and-tail-decisions)
predicted the observed replay decisions in all 12 primary A/A intervals. These thresholds
describe the captured noise. A physical step need not cost the average number of cycles.
Every one-step trial stayed `INCONCLUSIVE`. The periodic control targets offset 0
in advance. A detection there never replaces the whole-loop decision.

Both hosts ran the same control binary (SHA-256
`311f2f8648d9a9226565604a752ed5bcd8cbd922a4f52eb69b368496a3beefd6`).
The control path did not use the new leaf API, so differences from earlier sessions
cannot be attributed to that API. The Intel run completed continuously. The AMD service
reached its time limit after four complete sessions. We verified their hashes and
resumed with sessions 5 and 6. A failed preflight contributed no votes. All 36 capture
files passed checksum verification and the interval audit.

## Environment and verification

| Host | Linux | Compiler | Workload CPU | SMT peer |
| --- | --- | --- | ---: | ---: |
| ASUS, Ryzen 5 3600XT | 6.14.0-37-generic | GCC 14.2.0 | 2 | 8 |
| ThinkPad, Core i7-7500U | 7.0.0-48-generic | GCC 15.2.0 | 3 | 1 |

Both hosts used the same [source](../../../benchmarks/quality/workloads.cpp), C++17, `-O3 -DNDEBUG`
and Linux user-space PMU reads. Frequency was not locked. The source was built separately on
each host. [File fingerprints](builds.csv) identify the binaries and driver.
Each server checked a pilot and six manifests, with 36 timed conditions per session.
The four expanded-study CSV tables contain all 72 overhead observations, 360 A/A and A/B
condition summaries, 12960 block records and 30 cross-session ranges.
