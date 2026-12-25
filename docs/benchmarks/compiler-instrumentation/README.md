# Compiler-assisted instrumentation overhead

## Original measurements

Each build runs the same non-inlined C++ function with a small integer workload.
The Release targets use the same optimization settings. Each of 24 rounds runs
an uninstrumented baseline, two copies of the manual scoped-marker variant, and
the compiler-inserted variant in a seeded, shuffled order. Each run warms up for
4096 calls and measures 1,000,000 calls. The script checks the return checksum
across all four variants.

| Host | Metric per call | Baseline | Manual | Compiler | Compiler vs. manual, paired median [95% interval] | Verdict |
|---|---|---:|---:|---:|---:|---|
| Apple M4 | Wall time (ns) | 0.68 | 46.40 | 46.45 | +0.27% [−0.53%, +1.07%] | INCONCLUSIVE |
| Ryzen 5 3600XT | Wall time (ns) | 1.20 | 125.62 | 126.43 | +0.70% [+0.09%, +1.67%] | INCONCLUSIVE |
| Ryzen 5 3600XT | User cycles | 6.31 | 534.60 | 537.98 | +0.65% [+0.02%, +1.36%] | INCONCLUSIVE |
| Ryzen 5 3600XT | Retired user instructions | 13.86 | 786.78 | 801.84 | +1.91% [+1.91%, +1.91%] | Higher |

The median added wall time relative to the uninstrumented variant was **45.72 ns manual
and 45.77 ns compiler-inserted** on the M4, and **124.31 ns manual and 125.21 ns
compiler-inserted** on the Ryzen. Added overhead and relative changes are calculated
within rounds before summarizing, so they can differ from arithmetic on the displayed
arm medians. Wall time measures the inner loop. Linux PMU figures come from process-wide
`perf stat` user-space counters with 100% coverage and include startup and warmup,
amortized over the measured calls.

The comparison uses a distribution-free sign-test interval for the per-round
compiler/manual change and a manual/manual A/A noise interval. A direction is
reported when the A/A interval contains zero and the comparison interval lies
entirely beyond it. Both wall-time intervals and the Linux cycle interval overlap
their A/A ranges. The Linux instruction increase is about 15 retired instructions
per call on this workload.

## Raw results and reproduction

- [Apple M4, macOS 26.6.2, arm64, LLVM/Clang 21.1.8, portable backend](m4-clang21.json)
- [Ryzen 5 3600XT, Ubuntu x86-64, LLVM/Clang 20.1.2, RDPMC, pinned to CPU 2](ryzen-3600xt-clang20.json)

Build the [LLVM pass and benchmark targets](../../compiler-instrumentation.md) in
Release, then run:

```sh
python3 benchmarks/compiler_instrumentation.py build --output m4.json
taskset -c 2 python3 benchmarks/compiler_instrumentation.py build --perf --output linux.json
```

The earlier empty-scope benchmarks use different workloads and continue to report
their original results.

## Overhead after the compiler pass and clock changes

The first follow-up reran the original benchmark executable and rebuilt the same
workload with the new implementation. These values are median added wall time
relative to the bare call, calculated within each round.

| Host | Previous compiler scope | Optimized manual scope | Optimized compiler scope | Optimized compiler vs. manual |
|---|---:|---:|---:|---|
| Apple M4 | 45.92 ns | 26.05 ns | 26.55 ns | INCONCLUSIVE |
| Ryzen 5 3600XT | 124.58 ns | 123.71 ns | 124.94 ns | Higher |

The controlled run adds compiler barriers with register dependencies before and
after the arithmetic in all variants to keep that work inside the measured block.
It retains the 24 seeded rounds, 1,000,000 calls per arm and full sampling.
The manual arm uses `CYCLEMETER_SCOPE`, except in the rows marked
`CYCLEMETER_BEGIN/END`. The interval is for total wall time, with the direction
determined against the matching manual/manual A/A interval.

| Host and build | Manual added time | Compiler added time | Paired change [95% interval] | Verdict |
|---|---:|---:|---:|---|
| M4 Release, previous implementation | 46.17 ns | 46.25 ns | +0.17% [−0.30%, +0.60%] | INCONCLUSIVE |
| M4 Release, optimized | 27.95 ns | 26.81 ns | −3.90% [−4.30%, −3.59%] | Lower |
| M4 Release, `CYCLEMETER_BEGIN/END` | 26.29 ns | 27.07 ns | +2.63% [+2.11%, +3.20%] | Higher |
| M4 Release + LTO, first series | 18.01 ns | 18.20 ns | +0.95% [+0.73%, +1.24%] | Higher |
| M4 Release + LTO, repeat | 17.84 ns | 17.97 ns | +0.69% [+0.41%, +1.05%] | INCONCLUSIVE |
| M4 Release + LTO, `CYCLEMETER_BEGIN/END` | 17.54 ns | 17.64 ns | +0.88% [−0.52%, +2.05%] | INCONCLUSIVE |
| Ryzen Release, previous implementation | 124.05 ns | 124.80 ns | +0.63% [+0.31%, +0.99%] | INCONCLUSIVE |
| Ryzen Release, optimized | 123.51 ns | 124.86 ns | +0.99% [+0.14%, +1.52%] | INCONCLUSIVE |
| Ryzen Release, `CYCLEMETER_BEGIN/END` | 124.23 ns | 124.62 ns | +0.28% [−0.20%, +0.94%] | INCONCLUSIVE |

On Ryzen, disassembly showed that the previous entry wrapper saved and restored
three registers on the cached path, stored the region in stack state and called
the shared begin routine. The exit wrapper reloaded the region, checked it and
tail-jumped to the shared end routine. The pass now checks the cache at the call
site, uses the registration routine on a miss, and reuses the entering thread's
context on exit. In the controlled run, the compiler scope went from about 15
extra instructions per call to about 4 fewer than the manual scope (−0.52%).
It used 1.01% more cycles in the optimized scoped comparison. Against the
explicit markers it retired about 2 fewer instructions and the cycle result was
INCONCLUSIVE.

The M4 clock probe measured 12.66 ns per `steady_clock` read and 3.71 ns per
direct Mach continuous-clock read. Conversion to nanoseconds now happens at
report time. The observed clock tick was 125/3 ns. The average cost per call is
calculated across a million calls and can be shorter than one clock tick.
The optional LTO build uses `-DCMAKE_INTERPROCEDURAL_OPTIMIZATION=ON` without
changing the sampling rate. A separate M4 run with `Options::measure_one_in = 2`
averaged 12.51 ns of added overhead per invocation of the compiler scope,
including the roughly half of invocations that were sampled out.

[Raw M4 repetitions](m4-overhead-rerun.json) · [Raw Ryzen repetitions](ryzen-overhead-rerun.json)
