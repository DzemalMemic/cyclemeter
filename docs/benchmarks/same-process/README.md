# Same-process cycle measurements on AMD and Intel

The comparison used Cyclemeter at revision `2a253395093d4cadabca2380cafefd74d88e0721`
with RDPMC and Google Benchmark 1.9.1 with libpfm performance counters. Both used
thread-local Linux hardware cycles and instructions in user mode. On AMD, libpfm
resolved `CYCLES` and `INSTRUCTIONS` to the same generic perf events used by Cyclemeter.
The harness was built with GCC 14.2.0 and `-O3 -march=x86-64 -DNDEBUG`. Both hosts and
the AMD repeat used the executable with SHA-256
`24dcfa2fda64f7ed8231a0f84ea645c6af514c795e860dacd1be1e0a3ab724bf`.

| Host | Linux kernel | Logical CPU | Governor | SMT sibling busy during the cross-host series |
| --- | --- | ---: | --- | ---: |
| AMD Ryzen 5 3600XT | 6.14.0-37-generic | 2 | `schedutil` | 4.6–8.4% |
| Intel Core i7-7500U | 7.0.0-48-generic | 3 | `powersave` | 3.9–4.3% |

The arithmetic workload is a dependent integer xorshift loop. Branching uses a data-dependent
branch, and memory uses a dependent load chain through a warmed 2 MiB working set. A/A uses
10,000 steps on both sides. The positive control uses 10,000 for A and 10,001 for B, a
**+0.01% increase in steps**. The corresponding cycle change can vary across workloads.

Each host ran six sessions with distinct random seeds and 20-second pauses. A and B ran
in the same process for each attempt, in four balanced ABBA/BAAB quartets with 48 calls per
window. A pair needed at least three complete quartets. The 18-second budget per tool,
workload and control includes the time spent on rejected attempts. The last attempt can
take the total slightly above budget. Each session interval also requires at least 24
valid pairs and 90% valid attempts.

The session median intervals use a sign test with a Bonferroni correction over the 144
planned cross-host intervals. The AMD repeat reused that correction for comparability.
A positive control is `DETECTED` when a valid corrected interval is entirely above zero.
Insufficient coverage or a positive-control interval whose lower bound is at or below
zero yields `INCONCLUSIVE`. Interval widths are in percentage points (pp).

## Cross-host results

| Host | Workload | Cyclemeter median width (pp) | Google Benchmark median width (pp) | Narrower sessions CM / GB | Detections CM / GB |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD | Arithmetic | 0.01215 | 0.01208 | 3 / 3 | 1 / 4 |
| AMD | Branching | 0.16961 | 0.38469 | 6 / 0 | 6 / 1 |
| AMD | Memory | 0.11200 | 0.10817 | 2 / 4 | 0 / 0 |
| Intel | Arithmetic | 0.03002 | 0.04523 | 6 / 0 | 0 / 0 |
| Intel | Branching | 0.17429 | 0.24795 | 6 / 0 | 0 / 0 |
| Intel | Memory | 0.09858 | 0.15624 | 5 / 0 | 1 / 0 |

Widths summarize available intervals. Counts for narrower intervals use only sessions in
which both tools have an interval. One Intel memory result lacked sufficient Cyclemeter pairs,
so that row has five paired comparisons and six sessions per tool. All 72 cross-host A/A
intervals included zero. For AMD branching, the median measured cycle effects were
+0.15341% for Cyclemeter and +0.18247% for Google Benchmark, despite the nominal +0.01%
increase in steps. The relative interval widths and detection counts describe these workloads,
hardware and measurement windows.

## AMD arithmetic repeat

The repeat used the same host, executable, randomization protocol, session budget and
interleaved branching and memory workloads. The table reports the positive control.

| Series | Tool | Detections | Median cycle effect (%) | Median full width (pp) | Valid pairs | A/A intervals including zero |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Initial | Cyclemeter | 1/6 | +0.00580 | 0.01215 | 6,405 | 6/6 |
| Initial | Google Benchmark | 4/6 | +0.00788 | 0.01208 | 6,549 | 6/6 |
| Repeat | Cyclemeter | 6/6 | +0.00666 | 0.01112 | 6,415 | 6/6 |
| Repeat | Google Benchmark | 4/6 | +0.00863 | 0.01259 | 6,541 | 6/6 |

Google Benchmark's initial advantage persisted when restricted to attempt blocks with a
valid pair from both tools. The repeat changed the detection counts with the same
executable. On this small signal, both the estimated effect and the interval width affect
which side of zero the lower bound lands on.

## AMD counter diagnostic

A separate build captured both counters per window and used 144 attempts for each of the
three measurement paths at 0, 1, 10 and 100 additional steps. The compiled arithmetic loop
has 12 retired instructions per step, so an extra step in each of 48 calls adds 576
instructions per window. Cyclemeter's `read()` backend provides a second reading method
for the same event group configuration.

| Path | Accepted pairs at +1 | Median added instructions per window | Median cycle effect (%) | Paired cycle effect difference from RDPMC (pp) |
| --- | ---: | ---: | ---: | ---: |
| Cyclemeter RDPMC | 142/144 | 576.00 | +0.00395 | — |
| Cyclemeter `read()` | 141/144 | 576.00 | +0.00542 | −0.00217 [−0.02193, +0.01800] |
| Google Benchmark | 142/144 | 575.88 | +0.00855 | −0.00064 [−0.02482, +0.02226] |

The last column summarizes within-block differences where both paths returned a valid
pair. The exploratory sign intervals use a Bonferroni factor of 24. All eight backend
contrasts across the four step counts included zero. The instruction counts confirm the
added work. The cycle diagnostic leaves a systematic backend difference inconclusive.

## Data and figure reproduction

- [Cross-host sessions](cross-host-sessions.csv) contains 144 session and control rows.
- [AMD repeat sessions](amd-rerun-sessions.csv) contains 72 rows, including the interleaved workloads.
- [AMD counter diagnostic](counter-diagnostics.csv) contains all 12 diagnostic combinations and the two contrasts against RDPMC per control.

Empty interval fields in the session CSVs mean the coverage gate withheld an interval.
With Matplotlib installed, run `python3 docs/benchmarks/same-process/plot.py` from the
repository root to regenerate the three PNGs.
