# QuickSort on 10000 integers

[Workload, counter settings and reproduction](../../../benchmarks/quicksort/README.md) · [Session data](sessions.csv) · [Summary](summary.csv) · [First ten](first-ten.csv) · [Original first ten, excluded](original-ten.csv)

One executable ran on both machines. Each process performed one warm-up followed by ten sorts of the same input. Each method had 18 seconds in each of six sessions. The tables show medians across the six session statistics, including the median of session p95s. The clock measures the body. Counter scope varies by tool.

![Latency, reported cycles and instructions on two machines](comparison.png)

## How to read the results

* The 84 timed combinations returned 458813 valid sorts from 464620 attempts including the clock baseline. All passed the coverage threshold. Each method stopped after its first process crossing 18 seconds. Actual budgets ranged from 18.0001 to 18.9121 seconds.
* Cyclemeter was closest to the median clock-only time on each machine, +0.57% on AMD and +0.29% on Intel. The Intel difference between Cyclemeter and Google Benchmark was only 0.56 µs. This study does not establish a statistically significant speed advantage. Google Benchmark produced more valid sorts per second on Intel. Cyclemeter produced the most among the six tools on AMD.
* Google Benchmark had lower relative cycle MAD on AMD (0.6514% vs 0.7396% for Cyclemeter). On Intel, perf stat had lower relative cycle MAD (1.3414% vs 1.4091%). Cyclemeter and ankerl::nanobench both reported a median of 1258452 instructions on each host. The counters cover more than the inner sort timer.
* On both hosts, separate traces of the same executable confirmed that Cyclemeter opened `PERF_COUNT_HW_CPU_CYCLES`. ankerl::nanobench 4.7.0 opened `PERF_COUNT_HW_REF_CPU_CYCLES` on Intel. Ryzen rejected that event with `ENOENT`, so ankerl used CPU cycles there. Intel reference cycles advance at a reference rate. A smaller reference count does not mean less core work.
* On AMD, LIKWID and perf stat showed close to twice the elapsed time of the clock baseline even though the cycle counts were much closer. Median cycles divided by median nanoseconds were about 2.2 for those two methods and 4.2 for Cyclemeter. This is consistent with different effective CPU frequencies. The clock was not locked, so the time difference cannot be attributed solely to instrumentation.
* Build details include GCC 14.2.0 with `-O3 -DNDEBUG`, Google Benchmark 1.9.1 with libpfm, LIKWID 5.5.2, PAPI 7.1.0, perf 6.14.11 on AMD and perf 7.0.14 on Intel. The executable SHA-256 was `342718efd4c411a61109b77479f69c85a9cd568bbd0e37c7e97d3341108da6d8` on both hosts.

An auxiliary job was active during part of the original first session on both machines. The entire first session was repeated after the original series and a pause. The original results are excluded from the six-session comparison and available separately. The remaining five sessions are unchanged. No individual observation was replaced.

The sample counts include attempts rejected for thread switches or invalid counters. A method needs at least 24 valid windows and 90% coverage in each session. INCONCLUSIVE rows show descriptive statistics only. These checks assess coverage. They do not certify a difference between tools.

## ASUS · Ryzen 5 3600XT

| Method | Median µs | p95 µs | Reported cycles | Instructions | Valid / attempted | Eligible sessions | Coverage |
|---|---:|---:|---:|---:|---:|---:|---|
| Clock only | 502.926 | 518.177 | — | — | 44352 / 44470 | 6/6 | OK |
| Cyclemeter RDPMC | 505.813 | 520.932 | 2140614.5 | 1258452 | 42498 / 42610 | 6/6 | OK |
| Google Benchmark | 514.357 | 527.46 | 2178909.75 | 1258790 | 42396 / 42480 | 6/6 | OK |
| ankerl::nanobench | 512.832 | 526.247 | 2170902 | 1258452 | 37165 / 37230 | 6/6 | OK |
| PAPI | 513.306 | 526.964 | 2171778 | 1258743 | 41529 / 41630 | 6/6 | OK |
| LIKWID Marker API | 984.319 | 1014.848 | 2157879.5 | 1259645 | 1072 / 1080 | 6/6 | OK |
| perf stat | 999.176 | 1030.444 | 2196425.75 | 1258586 | 7816 / 7920 | 6/6 | OK |

### Spread and throughput

MAD is the median absolute deviation as a percentage of the median. Cycle span is the range of six session medians as a percentage of their median. Throughput includes setup, startup and rejected attempts.

| Method | Latency MAD % | Cycle MAD % | Instruction MAD % | Cycle span % | Valid sorts/s |
|---|---:|---:|---:|---:|---:|
| Clock only | 0.9688 | — | — | — | 410.5 |
| Cyclemeter RDPMC | 0.9999 | 0.7396 | 0 | 0.0787 | 393.3 |
| Google Benchmark | 0.8896 | 0.6514 | 0 | 0.0474 | 392.3 |
| ankerl::nanobench | 0.9242 | 0.6559 | 0 | 0.0768 | 344 |
| PAPI | 0.9289 | 0.6702 | 0 | 0.1194 | 384.2 |
| LIKWID Marker API | 1.3387 | 0.7853 | 0 | 0.2884 | 9.5 |
| perf stat | 2.5831 | 0.753 | 0.000079 | 0.1442 | 72.1 |

## ThinkPad · Core i7-7500U

| Method | Median µs | p95 µs | Reported cycles | Instructions | Valid / attempted | Eligible sessions | Coverage |
|---|---:|---:|---:|---:|---:|---:|---|
| Clock only | 644.383 | 670.235 | — | — | 43398 / 44060 | 6/6 | OK |
| Cyclemeter RDPMC | 646.277 | 673.288 | 2246266 | 1258452 | 40666 / 42150 | 6/6 | OK |
| Google Benchmark | 646.833 | 673.522 | 2248955.75 | 1258791 | 41860 / 42580 | 6/6 | OK |
| ankerl::nanobench | 648.506 | 682.279 | 1869813 | 1258452 | 38686 / 39290 | 6/6 | OK |
| PAPI | 649.02 | 683.04 | 2249184.75 | 1258743 | 38654 / 39240 | 6/6 | OK |
| LIKWID Marker API | 650.216 | 686.471 | 2258977 | 1259851 | 31735 / 32670 | 6/6 | OK |
| perf stat | 665.854 | 689.533 | 2316392 | 1258580 | 6986 / 7210 | 6/6 | OK |

### Spread and throughput

MAD is the median absolute deviation as a percentage of the median. Cycle span is the range of six session medians as a percentage of their median. Throughput includes setup, startup and rejected attempts.

| Method | Latency MAD % | Cycle MAD % | Instruction MAD % | Cycle span % | Valid sorts/s |
|---|---:|---:|---:|---:|---:|
| Clock only | 1.3968 | — | — | — | 401.5 |
| Cyclemeter RDPMC | 1.4266 | 1.4091 | 0 | 0.1517 | 376.2 |
| Google Benchmark | 1.4583 | 1.4414 | 0 | 0.2048 | 387.4 |
| ankerl::nanobench | 1.5604 | 1.3905 | 0 | 0.1618 | 358 |
| PAPI | 1.6243 | 1.4671 | 0 | 0.1183 | 357.6 |
| LIKWID Marker API | 1.6855 | 1.4888 | 0 | 0.1369 | 293.7 |
| perf stat | 1.4086 | 1.3414 | 0.000079 | 0.3073 | 64.4 |

## Ten consecutive sorts

The first measured process of the clean session 1 is shown in order. Each sort gets an identical unsorted input. The plots use independent vertical scales to show variation. The tables preserve rejected rows.

![First ten sequential readings per machine and method](first-ten.png)

### ASUS · Ryzen 5 3600XT

<details>
<summary>Clock only</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 511.029 | — | — | valid |
| 2 | 504.857 | — | — | valid |
| 3 | 514.284 | — | — | valid |
| 4 | 506.68 | — | — | valid |
| 5 | 508.975 | — | — | valid |
| 6 | 514.004 | — | — | valid |
| 7 | 522.22 | — | — | valid |
| 8 | 513.994 | — | — | valid |
| 9 | 513.723 | — | — | valid |
| 10 | 508.323 | — | — | valid |

</details>

<details>
<summary>Cyclemeter RDPMC</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 491.912 | 2112350 | 1258451 | valid |
| 2 | 489.998 | 2083868 | 1258452 | valid |
| 3 | 484.718 | 2080754 | 1258451 | valid |
| 4 | 488.546 | 2078997 | 1258452 | valid |
| 5 | 488.636 | 2096372 | 1258451 | valid |
| 6 | 487.164 | 2065376 | 1258452 | valid |
| 7 | 481.473 | 2066866 | 1258451 | valid |
| 8 | 488.706 | 2077857 | 1258452 | valid |
| 9 | 489.848 | 2102936 | 1258451 | valid |
| 10 | 489.027 | 2080888 | 1258452 | valid |

</details>

<details>
<summary>Google Benchmark</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 518.823 | 2207323 | 1258790 | valid |
| 2 | 509.595 | 2188301 | 1258789 | valid |
| 3 | 513.473 | 2168132 | 1258790 | valid |
| 4 | 503.284 | 2161122 | 1258789 | valid |
| 5 | 509.656 | 2168867 | 1258790 | valid |
| 6 | 502.753 | 2158832 | 1258789 | valid |
| 7 | 503.525 | 2143872 | 1258790 | valid |
| 8 | 503.324 | 2161364 | 1258789 | valid |
| 9 | 507.291 | 2162471 | 1258790 | valid |
| 10 | 502.262 | 2156830 | 1258789 | valid |

</details>

<details>
<summary>ankerl::nanobench</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 527.119 | 2229062 | 1258451 | valid |
| 2 | 524.164 | 2203655 | 1258452 | valid |
| 3 | 515.537 | 2179913 | 1258452 | valid |
| 4 | 514.154 | 2186973 | 1258451 | valid |
| 5 | 513.643 | 2185723 | 1258452 | valid |
| 6 | 508.504 | 2160404 | 1258451 | valid |
| 7 | 508.193 | 2158305 | 1258452 | valid |
| 8 | 500.018 | 2123714 | 1258451 | valid |
| 9 | 499.457 | 2126030 | 1258452 | valid |
| 10 | 498.525 | 2140087 | 1258451 | valid |

</details>

<details>
<summary>PAPI</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 518.332 | 2204191 | 1258742 | valid |
| 2 | 522.961 | 2180417 | 1258743 | valid |
| 3 | 511.289 | 2169831 | 1258742 | valid |
| 4 | 514.084 | 2163588 | 1258743 | valid |
| 5 | 511.871 | 2172362 | 1258742 | valid |
| 6 | 518.212 | 2184048 | 1258743 | valid |
| 7 | 509.035 | 2152137 | 1258742 | valid |
| 8 | 509.856 | 2156158 | 1258743 | valid |
| 9 | 512.822 | 2166608 | 1258742 | valid |
| 10 | 511.96 | 2154730 | 1258743 | valid |

</details>

<details>
<summary>LIKWID Marker API</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 793.163 | 2184615 | 1259645 | valid |
| 2 | 780.94 | 2164351 | 1259657 | valid |
| 3 | 782.734 | 2176255 | 1259647 | valid |
| 4 | 790.258 | 2181720 | 1259645 | valid |
| 5 | 784.777 | 2177835 | 1259645 | valid |
| 6 | 770.129 | 2155947 | 1259644 | valid |
| 7 | 768.988 | 2134431 | 1259645 | valid |
| 8 | 775.9 | 2154973 | 1259645 | valid |
| 9 | 780.048 | 2167144 | 1259656 | valid |
| 10 | 772.705 | 2143789 | 1259645 | valid |

</details>

<details>
<summary>perf stat</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 511.469 | 2175299 | 1258586 | valid |
| 2 | 579.378 | 2181607 | 1258587 | valid |
| 3 | 643.48 | 2180872 | 1258586 | valid |
| 4 | 506.46 | 2193278 | 1258586 | valid |
| 5 | 1012.519 | 2211664 | 1258586 | valid |
| 6 | 1007.779 | 2197259 | 1258587 | valid |
| 7 | 1018.19 | 2193619 | 1258589 | valid |
| 8 | 1008.942 | 2196481 | 1258587 | valid |
| 9 | 1015.734 | 2206475 | 1258586 | valid |
| 10 | 997.21 | 2171560 | 1258587 | valid |

</details>

### ThinkPad · Core i7-7500U

<details>
<summary>Clock only</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 663.954 | — | — | valid |
| 2 | 661.069 | — | — | valid |
| 3 | 670.789 | — | — | valid |
| 4 | 661.15 | — | — | valid |
| 5 | 652.994 | — | — | valid |
| 6 | 656.509 | — | — | valid |
| 7 | 667.205 | — | — | valid |
| 8 | 651.49 | — | — | valid |
| 9 | 644.796 | — | — | valid |
| 10 | 662.54 | — | — | valid |

</details>

<details>
<summary>Cyclemeter RDPMC</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 665.78 | 2300560 | 1258452 | valid |
| 2 | 637.152 | 2225479 | 1258451 | valid |
| 3 | 643.655 | 2248580 | 1258451 | valid |
| 4 | 657.706 | 2268902 | 1258452 | valid |
| 5 | 651.793 | 2263373 | 1258452 | valid |
| 6 | 665.607 | 2324996 | 1258451 | valid |
| 7 | 656.242 | 2274032 | 1258452 | valid |
| 8 | 655.495 | 2277713 | 1258452 | valid |
| 9 | 646.661 | 2258792 | 1258451 | valid |
| 10 | 645.424 | 2240144 | 1258452 | valid |

</details>

<details>
<summary>Google Benchmark</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 700.756 | 2450190 | 1258790 | valid |
| 2 | 674.438 | 2332121 | 1258791 | valid |
| 3 | 671.432 | 2331990 | 1258791 | valid |
| 4 | 677.856 | 2353704 | 1258791 | valid |
| 5 | 640.443 | 2237922 | 1258790 | valid |
| 6 | 664.174 | 2299510 | 1258791 | valid |
| 7 | 665.592 | 2312136 | 1258791 | valid |
| 8 | 652.259 | 2279397 | 1258790 | valid |
| 9 | 653.31 | 2270674 | 1258791 | valid |
| 10 | 667.334 | 2319915 | 1258791 | valid |

</details>

<details>
<summary>ankerl::nanobench</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 638.624 | 1855656 | 1258451 | valid |
| 2 | 647.586 | 1870176 | 1258452 | valid |
| 3 | 638.407 | 1841983 | 1258452 | valid |
| 4 | 632.844 | 1838474 | 1258451 | valid |
| 5 | 658.94 | 1901515 | 1258452 | valid |
| 6 | 638.158 | 1842346 | 1258452 | valid |
| 7 | 629.066 | 1827342 | 1258451 | valid |
| 8 | 648.125 | 1869813 | 1258452 | valid |
| 9 | 663.288 | 1826858 | 1258452 | valid |
| 10 | 637.536 | 1852147 | 1258451 | valid |

</details>

<details>
<summary>PAPI</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 666.118 | 2329317 | 1258742 | valid |
| 2 | 652.016 | 2259312 | 1258743 | valid |
| 3 | 652.818 | 2254770 | 1258743 | valid |
| 4 | 636.797 | 2225114 | 1258742 | valid |
| 5 | 640.546 | 2213244 | 1258743 | valid |
| 6 | 646.294 | 2238323 | 1258743 | valid |
| 7 | 637.713 | 2228209 | 1258742 | valid |
| 8 | 636.829 | 2209650 | 1258743 | valid |
| 9 | 652.243 | 2279032 | 1258742 | valid |
| 10 | 680.251 | 2254625 | 1258743 | valid |

</details>

<details>
<summary>LIKWID Marker API</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 673.803 | 2346352 | 1259851 | valid |
| 2 | 667.862 | 2325603 | 1259851 | valid |
| 3 | 663.664 | 2325297 | 1259850 | valid |
| 4 | 692.899 | 2303391 | 1259851 | valid |
| 5 | 658.664 | 2295160 | 1259851 | valid |
| 6 | 665.495 | 2332464 | 1259852 | valid |
| 7 | 662.329 | 2300291 | 1259851 | valid |
| 8 | 659.672 | 2299492 | 1259851 | valid |
| 9 | 669.1 | 2332923 | 1259851 | valid |
| 10 | 659.969 | 2313768 | 1259850 | valid |

</details>

<details>
<summary>perf stat</summary>

| Sort | µs | Reported cycles | Instructions | Status |
|---:|---:|---:|---:|---|
| 1 | 659.315 | 2299255 | 1258581 | valid |
| 2 | 677.883 | 2378908 | 1258579 | valid |
| 3 | 659.727 | 2308617 | 1258580 | valid |
| 4 | 650.503 | 2266324 | 1258580 | valid |
| 5 | 682.962 | 2362652 | 1258582 | valid |
| 6 | 674.801 | 2353587 | 1258581 | valid |
| 7 | 677.754 | 2341401 | 1258582 | valid |
| 8 | 700.48 | 2354911 | 1258583 | interrupted |
| 9 | 650.628 | 2256232 | 1258582 | valid |
| 10 | 658.789 | 2278180 | 1258581 | valid |

</details>
