# Six-tool comparison · 25 December 2026

Cyclemeter had the narrowest normalized A/B intervals among the four tools with coverage across all six CPU and workload combinations. The four tools shared **32 of 36** eligible sessions. In a separate replay using each tool’s A/A measurements, Cyclemeter detected an exact **+0.01%** cycle increase in **6 of 36** sessions. The other 30 remained **INCONCLUSIVE**. These results do not establish reliable detection across workloads.

| Tool | Relative interval width ↓ | A/B intervals | Exact replay hits | Physical hits | A/A intervals | A/A outside zero |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cyclemeter RDPMC | 0.9248 | 35/36 | 6/36 | 5/36 | 35/36 | 0/35 |
| ankerl::nanobench | 0.9418 | 35/36 | 5/36 | 6/36 | 36/36 | 0/36 |
| Google Benchmark | 1.0168 | 35/36 | 4/36 | 6/36 | 36/36 | 0/36 |
| PAPI | 1.0678 | 35/36 | 2/36 | 2/36 | 34/36 | 0/34 |
| perf stat | — | 11/36 | 0/36 | 0/36 | 10/36 | 0/10 |
| LIKWID Marker API | — | 7/36 | 1/36 | 0/36 | 5/36 | 0/5 |

**Precision.** For each matched A/B session, divide the full interval width by the median width of the four tools. Geometrically average within each CPU and workload, then geometrically average the six groups with equal weights. A lower number means a narrower interval. Accuracy requires a separate check. There was only one A/B session where all six tools returned intervals. Partial coverage does not support a six-way precision ranking.

**Detection.** Replay multiplies B counts in A/A data by 1.0001. It requires the unmodified interval to include zero and the shifted lower endpoint to exceed zero. The separate hardware test adds one step to 10000. The actual cycle change varies by workload. All detection denominators include missing intervals. Unresolved cases remain INCONCLUSIVE.

## Median full A/B interval width in percentage points

Values in parentheses are the number of sessions with intervals out of six. Widths below use all available intervals per tool. The score above uses only matched sessions.

| CPU | Workload | Cyclemeter RDPMC | ankerl::nanobench | Google Benchmark | PAPI | perf stat | LIKWID Marker API |
| --- | --- |  ---: | ---: | ---: | ---: | ---: | ---: |
| AMD | arithmetic | 0.01875 (6) | 0.01754 (6) | 0.01860 (6) | 0.01961 (6) | 0.07906 (5) | — (0) |
| AMD | branch | 0.21126 (6) | 0.22716 (6) | 0.25813 (6) | 0.24639 (6) | 1.19402 (4) | — (0) |
| AMD | memory | 0.10243 (6) | 0.11442 (6) | 0.10746 (6) | 0.11162 (6) | — (0) | — (0) |
| INTEL | arithmetic | 0.04241 (6) | 0.03393 (6) | 0.04278 (5) | 0.04685 (6) | 2.15357 (2) | 0.03798 (2) |
| INTEL | branch | 0.22947 (6) | 0.22767 (6) | 0.23984 (6) | 0.26878 (6) | — (0) | 0.28699 (4) |
| INTEL | memory | 0.10632 (5) | 0.11767 (5) | 0.12403 (6) | 0.13726 (5) | — (0) | 0.11400 (1) |

## Reproducibility

Cyclemeter [df2317f](https://github.com/DzemalMemic/cyclemeter/commit/df2317fc0045098af8c106271b3f47bd39e21b6e). Ryzen 5 3600XT on CPU 2 and Core i7-7500U on CPU 3. Six sessions per host, three workloads and 18 seconds per method, workload and control including rejected attempts. The same executable ran on both hosts. A/B shared a process. Each process had four balanced ABBA/BAAB quartets with 48 calls per window. The estimator uses the median quartet log-ratio, at least three valid quartets, 24 valid pairs and 90% pair coverage. Sign intervals target 95% family confidence with Bonferroni correction for the original 504 cells including a seventh experimental arm. Only the six tools are shown here.

[Session data](sessions.csv) · [Summary](comparison.csv).
