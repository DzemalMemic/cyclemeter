# Optimized Cyclemeter on ASUS

Time per attempt accounted for most of the sample-count gap in the previous campaign.
An unconditional 20 ms minimum TSC comparison window introduced roughly 7–8 ms of
sleep while building each short Cyclemeter report. The Linux x86 fast path permits a
shorter same-CPU comparison on invariant TSC when endpoint bracketing bounds its
relative endpoint error to 10 ppm. The fallback still waits for the 20 ms window.

At a 12 ms calibration age, median calibration call time fell from 8,014.7 µs to
1.24 µs. Eight optimized scales differed by at most 0.862 ppm from a 150 ms reading
on the same host. The immediate-call probe still waited about 20 ms.

The paired startup diagnostic measured 25.239 ms for the original process and
16.843 ms for the optimized process. Median paired saving was 8.401 ms
with an interval of [8.168, 8.470] ms.

## Same-process +0.01% nominal workload control

| Session | Cyclemeter width (pp) | Google Benchmark width (pp) | Cyclemeter | Google Benchmark |
| ---: | ---: | ---: | --- | --- |
| 1 | 0.00928 | 0.00967 | DETECTED | DETECTED |
| 2 | 0.00970 | 0.01257 | DETECTED | DETECTED |
| 3 | 0.01014 | 0.01016 | INCONCLUSIVE | DETECTED |
| 4 | 0.00982 | 0.01087 | DETECTED | DETECTED |
| 5 | 0.00836 | 0.01017 | DETECTED | DETECTED |
| 6 | 0.01281 | 0.01119 | DETECTED | INCONCLUSIVE |

The optimized Cyclemeter had a narrower interval in five sessions and its median
full width was 0.00976 pp versus Google Benchmark's 0.01052 pp. The paired
between-session interval for the difference in widths spans zero.

Each tool detected a positive cycle change in five sessions. Cyclemeter session 3
and Google Benchmark session 6 remain INCONCLUSIVE. All twelve A/A intervals
contain zero. Detection means that the cycle-change interval is entirely above zero.
The six sessions provide observations on this host and workload.

At 18 seconds per tool and condition, Cyclemeter kept 6,284 of 6,385 positive-control
pairs, up from 4,183 of 4,274 in the preceding campaign. Google Benchmark kept
6,446 of 6,511 pairs. All sessions ran on the same AMD Ryzen 5 3600XT on CPU 2.

## Protocol and data

Each session used 18 seconds per tool and control. Both variants ran in one process
with four balanced ABBA/BAAB quartets and 48 workload calls per window. The A/A
control used 10,000 rounds on both sides. The +0.01% nominal-work control used
10,000 rounds for A and 10,001 for B. Each accepted observation retained at least
three complete quartets. The six sessions used separate seeds and 20-second pauses.
The interval calculations use the sign test with a Bonferroni correction across
the 24 method, session and control combinations.

- [All 24 session and control rows](sessions.csv)
- [Full machine-readable summary](summary.json)
- [Paired startup timing records](startup-profile.json)
- [Calibration timing and scale probes](clock-probes.csv)

The raw evidence archive has SHA-256 `3d61c9436755e8d7b5cfc234e71c203a402f20ad0b8c1461dab601a8984823c1`.
