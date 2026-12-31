# Measurement quality protocol

The [published tables](../../docs/benchmarks/leaf-study/README.md) keep two experiments separate.
The established CPU study uses independent process votes. This extension exercises the raw leaf path
and reports descriptive session ranges on different inputs. The default region recorder is unchanged.

## Reproduce on Linux x86-64

Use a dedicated host with RDPMC access and two online logical CPUs from the same physical core.
The `contended` condition intentionally runs a busy worker on the sibling. The script changes no
system settings. Set the CPU pair to the tested topology before launching. These examples assume
the repository root as the working directory.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target cyclemeter --parallel 2
mkdir -p captures/amd
g++ -std=c++17 -O3 -DNDEBUG -Wall -Wextra -Werror -Iinclude \
    benchmarks/quality/workloads.cpp build/libcyclemeter.a -pthread -o captures/amd/workloads
cp benchmarks/quality/run.py captures/amd/
(cd captures/amd && python3 -B run.py 2 8 --pilot && python3 -B run.py 2 8)
```

Repeat on Intel with the paths changed to `captures/intel` and CPU arguments `3 1`.
Bring the two directories together before summarizing. Use fresh output directories.
The pilot uses 0.2 s per condition and is excluded. A session has 36 randomized conditions of
18 seconds each. Initialization and the warm-up are outside the timed window.
The last complete quartet or timing batch can finish just after its deadline.

```sh
python3 -B benchmarks/quality/test_summary.py
python3 -B benchmarks/quality/summarize.py captures results
# Add the aligned control.csv from the separate process study before rendering the figures.
python3 benchmarks/quality/chart.py docs/benchmarks/leaf-study
```

The chart script requires Matplotlib. To regenerate the control rows use the
[existing schedule and audit](../../docs/benchmarks/execution-variance/stage/bursts/README.md#reproduce).
Use fresh validated captures from both hosts, with the same audited native workload, and
the `--retry-switches --placement --steady --alternate --odd-lags --bursts` flags.

## What changes between sessions

The six seeds in [run.py](run.py) are separate from pilot seed 137 and the earlier study's 9137.
Each generates a new shuffled pointer chain and an offset of `4 × (seed mod 1024)` bytes into
a fresh allocation. Within a process A and B use the same allocation, contents and starting
index. Each condition runs in a new process. A/A compares 10000 steps with 10000, A/B with 10001.
We randomize ABBA versus BAAB per quartet. Each half-second block records totals for each side.
A missing, interrupted or unusable PMU window rejects the whole quartet. A valid slow quartet
keeps its full cost. One attempt increments the rejection denominator once.

- `branch` uses the low bit of shuffled indices. `predictable` clears that bit.
  `contended` uses the random branch input while a separate process runs an integer recurrence on
  the sibling. The peer is stopped and joined on exit.
- `l1`, `l2`, `l3` and `ram` use dependent pointer walks over 16 KiB, 128 KiB, 2 MiB and
  64 MiB allocations. Names indicate intended working sets only. Repeated walks touch the same
  prefix of at most 10001 links. Cache residency and DRAM traffic were not measured.
- `scalar` and `simd` sum integers with a scalar compiler barrier or SSE2, respectively.
  One extra integer changes the SIMD remainder. `fix` and `json` parse one numeric field
  from a controlled message shape with `std::from_chars`.
- `hash` looks up prices. `book` updates and restores an existing price level in a sorted map.
  `queue` runs a bounded lock-free enqueue and immediate dequeue on one thread. `allocation`
  allocates, touches and frees an array. These are kernels, not production trading or network tests.

## Report boundaries

A condition's per-side mean is its total divided by twice the number of accepted quartets.
The change is `100 × (B − A) / A` using the untrimmed totals. Per-session data retain attempts,
rejected quartets and every time block. The six session ratios get one vote each in the reported
median and range. A blocked interval within one process would require assumptions about temporal
dependence. With six independent sessions the smallest possible two-sided sign-test p-value is
0.03125. A family of 30 conditions cannot clear the 0.05 Bonferroni threshold, so the expanded
table stays `INCONCLUSIVE` even for large directional ranges. Use the separate process study
to assess detection.

For the empty-call comparison we take the median of batches of 512 calls in each timed process,
then the median across six processes. The raw paths return optional values without publishing
region statistics. `region` publishes each call and `sampled` uses randomized 1 in 100 sampling.
Dual and full request cycles and instructions. Full also reads the steady clock. Every sixteenth
batch is followed by one individually timed call. Its p99.9 includes the two clock boundaries.
The p99.9 of batch averages describes a different population. At least 10000 individually timed
calls are required to label a session's tail descriptive. The worst batch average stays visible.
