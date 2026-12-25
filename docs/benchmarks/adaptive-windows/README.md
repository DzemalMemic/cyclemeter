# Adaptive windows and deferred recording

The two experiments used Linux RDPMC with cycles and retired instructions on a
Ryzen 5 3600XT (CPU 2) and a Core i7-7500U (CPU 3). The [six-tool study](six-tools/README.md)
ran separately on revision `df2317f` before these additions. Its counts cannot serve as
a control for this run.

## A/B windows

![Detections by window length](windows.png)

Six sessions per host covered arithmetic, branching and memory. Each of the 36 combinations
had both an A/A control and a physical A/B test. Each method had 18 seconds per control,
including rejected attempts and process startup. The last attempt could finish beyond the
budget. The adaptive method charged the full pilot time to each control.

| Method | A/A intervals | A/A outside zero | Exact replay hits | A/B intervals | Physical hits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standard, 48 calls | 34/36 | 0/34 | 8/36 | 33/36 | 11/36 |
| Fixed 48 | 36/36 | 0/36 | 6/36 | 36/36 | 12/36 |
| Fixed 12 | 36/36 | 0/36 | 6/36 | 36/36 | 12/36 |
| Fixed 4 | 36/36 | 0/36 | 12/36 | 36/36 | 19/36 |
| Fixed 1 | 36/36 | 0/36 | 18/36 | 36/36 | 18/36 |
| Adaptive | 36/36 | 0/36 | 18/36 | 36/36 | 18/36 |

Standard (`public`) records named regions. All fixed and adaptive modes use the same
benchmark-only direct counter capture. Comparing standard with adaptive changes both
the capture path and window length. Fixed one-call windows matched adaptive detection
and four-call windows detected one more physical control.

The pilot shuffled ten A/A trials per size. It selected one call 28 times, four calls
four times, 12 calls three times and 48 calls once. The choice stayed fixed for fresh A/A
and A/B attempts in the session. Pilot samples never entered the final interval.
See the [selector formula](../../../README.md#adaptive-ab-windows).

Each process ran both sides with 768 measured calls. A group comprised 16 windows in
four shuffled quartets, two ABBA and two BAAB. Each attempt used 48 divided by the
window length in groups. Each group needed three complete quartets. The median of
their log-ratios estimated the group effect. One process supplied a single observation
from the median across groups, requiring at least 90% valid groups.

Intervals required at least 24 valid attempts and 90% coverage. The two-sided sign test
used a 95% family confidence target. We kept the earlier Bonferroni divisor of 504 for
the 432 cells here. A positive detection requires a strictly positive lower endpoint.
An unresolved change or missing interval stays `INCONCLUSIVE`.

- **Exact replay** multiplies B cycles by 1.0001 in A/A attempts whose original session
  interval includes zero. All 12 adaptive arithmetic A/A intervals collapsed to zero
  because of ties. These results cannot establish general sensitivity to a 0.01% change.
- **Physical control** increases the workload from 10000 to 10001 steps. This is an exact
  change in work. Its effect on cycles can be larger or smaller.

For both controls, adaptive windows detected 6/6 on AMD arithmetic, AMD branching
and Intel arithmetic, and 0/6 on Intel branching and both memory workloads.
[All sessions, pilot times and interval endpoints](windows.csv)

## Synthetic ticks

![Whole-tick p99.9 across recording modes](ticks.png)

Each round rotated four modes. After 10000 warmup calls, each mode ran 500000 calls
for throughput and another 500000 for individual timings. Active modes sampled one
call in 100 on average. Each p99.9 includes all ticks, including skipped calls, and
the outer timer. The recording-off reference gives context. Subtracting its percentile
from another mode's percentile would not isolate instrumentation cost.

| Host | Standard p99.9 | DeferredRecorder p99.9 | Median paired change | Adjusted interval |
| --- | ---: | ---: | ---: | ---: |
| AMD | 210 ns | 185.5 ns | −9.74% | [−18.57%, −5.00%] |
| Intel | 288 ns | 236.5 ns | −17.36% | [−27.52%, −6.47%] |

Times are medians of 12 rounds. Percentage changes are medians of within-round ratios.
The sign intervals cover 12 comparisons across two CPUs, two references and three
metrics. At p99.99, both comparisons against standard recording were `INCONCLUSIVE`.
Against the prior prototype on Intel, p99.9 fell 18.64% while mean time rose 8.12%.

In the CSV files, `candidate` is the public `DeferredRecorder`, `deferred` is the prior
prototype, and `standard` is begin/end recording. The `ns` column is mean throughput
time per tick. The `p999_ns` and `p9999_ns` columns record p99.9 and p99.99.
[AMD rounds](amd-ticks.csv) · [Intel rounds](intel-ticks.csv) · [All paired changes](tick-comparisons.csv)

## Reproduction

Regenerate the three figures from the repository root with Python 3.10+ and Matplotlib.
The plotting script checks the four normalized width scores against matched sessions.

```sh
python3 docs/benchmarks/adaptive-windows/plot.py
PYTHONPATH="$PWD/tools" python3 -m unittest discover -s benchmarks/adaptive
```

To collect new data, use a Linux x86 host with RDPMC access for both events. Run
the following from the repository root on each host. Choose a free logical CPU and
a new output directory. The [benchmark programs](../../../benchmarks/adaptive)
use internal capture APIs and should be built against the same checkout as the library.

```sh
root=$PWD
cpu=2
out=$(mktemp -d)
cmake -S . -B "$out/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF
cmake --build "$out/build" --target cyclemeter
for name in windows leaf; do
    g++ -O3 -DNDEBUG -std=c++17 -Iinclude -Isrc "benchmarks/adaptive/$name.cpp" \
        "$out/build/libcyclemeter.a" -pthread -o "$out/$name"
done
echo "$out"
(cd "$out" && taskset -c "$cpu" bash "$root/benchmarks/adaptive/run.sh")
```

Keep the two output directories as `amd` and `intel` under a fresh results directory.
Run the following there with `root` set to the absolute repository path. The audit
checks the raw quartet counts, pilot choices and session summaries before exporting
`windows.csv`. Each host also writes its own `ticks.csv`.

```sh
PYTHONPATH="$root/tools" python3 "$root/benchmarks/adaptive/audit.py"
```
