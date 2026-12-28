# Reversing A and B in blocks

28 December 2026 · Six sessions per CPU · 18 seconds per condition

**The new order narrowed the typical interval on both target workloads. Neither met the ±0.01% target.** For AMD memory the median A/A width fell by 10.4% and the physical A/B width by 12.1% relative to buffered capture. For Intel branching the reductions were 9.6% and 3.3%. Six sessions on these two CPUs describe this run. They do not establish a general improvement across machines.

| Target | +0.01% replay, buffered → crossover | −0.01% replay, buffered → crossover | Extra iteration on hardware, buffered → crossover |
|---|---:|---:|---:|
| Intel branch | 0/6 → 1/6 | 0/6 → 0/6 | 0/6 → 0/6 |
| AMD memory | 3/6 → 4/6 | 2/6 → 3/6 | 0/6 → 0/6 |

The extra iteration added an estimated 0.00863% in cycles on Intel branching and 0.00394% on AMD memory, using medians of the six crossover session estimates. Neither change cleared the decision threshold in any session. All unresolved cases remain `INCONCLUSIVE`.

![Six adjusted A/A intervals for each schedule and workload](intervals.png)

## Detection and precision

Counts are out of six sessions. The two signed shifts are exact offline replays of A/A observations. The extra step and larger control are hardware measurements. Widths are medians of full intervals in percentage points (pp). On AMD branching the median physical A/B width increased slightly from 0.01439 to 0.01443 pp.

### Did individual measurements get more stable?

No consistent improvement appeared in neighboring A/A measurements. The median absolute difference between paired windows rose from 1959.5 to 1970.5 cycles on Intel branching and from 2590 to 2632.5 cycles on AMD memory. These numbers are medians of the six session medians. The narrower median interval describes the aggregate estimate across processes.

The hardest session also matters. For A/A bounds [L, H] in percent, a uniform shift in either direction must exceed the larger of −100L/(100+L) and 100H/(100+H) in magnitude to resolve both signs. Taking the maximum across the six sessions gives these retrospective boundaries.

| Workload | Buffered | Crossover |
|---|---:|---:|
| Intel branching | 0.025660% | 0.028276% |
| AMD memory | 0.012563% | 0.013124% |

The worst observed boundary rose on both target workloads. These boundaries are calculated from the recorded intervals and do not predict sensitivity on a future run. We kept crossover opt-in.

| CPU and workload | Variant | +0.01% | −0.01% | Extra step | Larger control | A/A centered | A/A width (pp) | A/B width (pp) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Intel branch | buffered | 0/6 | 0/6 | 0/6 | 6/6 | 6/6 | 0.03890 | 0.04092 |
| Intel branch | crossover | 1/6 | 0/6 | 0/6 | 6/6 | 6/6 | 0.03518 | 0.03958 |
| Intel memory | buffered | 5/6 | 6/6 | 5/6 | 6/6 | 6/6 | 0.01386 | 0.01498 |
| Intel memory | crossover | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01257 | 0.01133 |
| AMD branch | buffered | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01169 | 0.01439 |
| AMD branch | crossover | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 0.01144 | 0.01443 |
| AMD memory | buffered | 3/6 | 2/6 | 0/6 | 6/6 | 6/6 | 0.02060 | 0.02162 |
| AMD memory | crossover | 4/6 | 3/6 | 0/6 | 6/6 | 6/6 | 0.01845 | 0.01900 |

## Method

Both variants use the same buffered capture path. They call the same workload through `work_window` and validate each group after its 16 windows. A and B run on the same thread. The schedule inside a group is `ABABABABBABABABA` or its inverse. Only the choice of the starting side across the 48 groups changes.

- **Buffered** chooses a starting side for each group from the process seed.
- **Crossover** uses the buffered starting side at group 0 for groups 0–11 and exchanges A and B for groups 12–23. It repeats this rule with the starting side at group 24 for groups 24–35 and the opposite for groups 36–47.

Each slot in a full 24-group block receives A and B 12 times each. This can balance costs tied to a slot. Rejections can break that balance. The two starting sides are derived from the seed and may agree. Repeating an order for 12 groups may also couple it to a periodic disturbance. One process still supplies at most one vote.

We chose a half-block length of 12 by relabelling earlier buffered A/A data from the [direct-call study](../direct/README.md). We tried lengths of 1, 2, 3, 4, 6, 8, 12 and 24 groups. For the 12-group option, the mean of six within-session standard deviations of process votes fell from 0.10434 to 0.10262 percentage points on Intel branching and from 0.03145 to 0.02924 on AMD memory. Those exploratory replays reuse the old timings. Only the new measurements test the physical order.

### Budget and decisions

Each CPU ran six sessions with separate 18-second budgets for A/A, the extra iteration and the larger control for each workload and schedule. The driver shuffles active conditions, shares seeds across schedules for each case on the same pass, counts process startup and rejected attempts, and lets the last attempt finish. Workload order alternates between sessions, with 20 seconds between sessions. The initial smoke test is separate.

The four RDPMC events are cycles, retired instructions, branch misses and cache misses. The switch guard covers 16 windows for branching and four for memory. Every usable quartet must be complete, a group needs at least three of its four quartets and a process needs 44 of 48 groups. The same robust estimator scores adjacent opposite-label log ratios. Miss counts never select windows or adjust the reported cycle difference.

The sign-test interval for the median keeps the original 95% family confidence level with a Bonferroni factor of 504. Decisions need the full budget, 24 or more valid process votes, at least 90% coverage and an A/A interval containing zero. The exact replays multiply A/A ratios offline by 1.0001 or 0.9999. The shifted interval must strictly clear zero in the relevant direction. A physical extra iteration changes the workload from 10000 to 10001 steps. Its cycle cost can differ from 0.01%. The larger physical control changes branch predictability or cache residency at equal length. The target was six centered A/A intervals, six detections in each replay direction and six larger controls detected for each workload on both hosts.

## Where would an intermittent regression show up?

The robust vote estimates a typical change. A delay that affects only slow windows can have little effect on this vote. To make those costs visible, the audit now also reports the median across eligible processes of

```text
100 × (sum of B cycles − sum of A cycles) / sum of A cycles
```

Each process contributes one percentage. The sums use every window in its eligible complete quartets with no trimming or correction for misses. Invalid processes remain in the coverage denominator. The total and the robust estimate can differ in either direction. The totals are diagnostic, have no independent detection claim and cannot change an `INCONCLUSIVE` result.

For the tail check, we increased the cycle cost of the slowest eighth of eligible B windows per A/A process by 0.08%, rounding the window count up. The total response equals 100 times the added cycles divided by the original B total for that process. Since the slowest windows carry at least one eighth of the cycles, the total response must be at least 0.01%. The robust response measures how far the process vote moved after the same perturbation. The table shows medians across the six session medians. These are response magnitudes, not detection rates.

| CPU and workload | Schedule | Slowest eighth, robust vote (%) | Slowest eighth, total (%) | Extra step, robust vote (%) | Extra step, total (%) | Larger control, robust vote (%) | Larger control, total (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| Intel branch | buffered | 0.000307 | 0.010670 | 0.008362 | 0.006659 | 4.028982 | 4.027884 |
| Intel branch | crossover | 0.000282 | 0.010669 | 0.008633 | 0.007466 | 4.033094 | 4.014584 |
| Intel memory | buffered | 0.001636 | 0.010227 | 0.011230 | 0.007806 | 4.511089 | 4.535891 |
| Intel memory | crossover | 0.001682 | 0.010227 | 0.011173 | 0.010648 | 4.510993 | 4.536602 |
| AMD branch | buffered | 0.002603 | 0.010933 | 0.035473 | 0.033017 | 7.155047 | 7.056802 |
| AMD branch | crossover | 0.002624 | 0.010937 | 0.037584 | 0.030587 | 7.153377 | 7.057303 |
| AMD memory | buffered | 0.001681 | 0.010227 | 0.006139 | 0.008741 | 6.155189 | 6.194679 |
| AMD memory | crossover | 0.001595 | 0.010227 | 0.003940 | 0.004578 | 6.154659 | 6.203280 |

For Intel branching with crossover, the robust estimate moved by 0.000282% when slow windows alone were delayed. Total cycles showed 0.010669%. AMD memory showed 0.001595% and 0.010227% respectively. An unchanged central estimate cannot rule out delays in slow windows. The total also includes noise, so a visible response to an injected delay does not establish the ability to detect a real regression in six sessions.

### Delays that coincide with branch misses

We separately raised B cycles by 0.08% in one group out of eight at each of the eight possible offsets. The phase range spans six sessions and eight offsets. Adding 100 branch misses to those windows had to reproduce the cycles-only response within 0.000000001 percentage points. The correlation is Pearson's coefficient between signed B minus A differences in branch misses and cycles for complete nonoverlapping A/A pairs. The remaining columns report raw observations from the physical runs.

| CPU and workload | Variant | Median absolute miss difference | Correlation | Extra step, cycles (%) | Extra step, miss difference | Positive control, cycles (%) | Phase range (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| Intel branch | buffered | 44.0 | 0.198 | 0.00836 | 0.404 | 4.029 | 0.00954 to 0.01021 |
| Intel branch | crossover | 44.0 | 0.204 | 0.00863 | 0.528 | 4.033 | 0.00963 to 0.01020 |
| Intel memory | buffered | 1.0 | 0.183 | 0.01123 | -0.002 | 4.511 | 0.00855 to 0.00976 |
| Intel memory | crossover | 1.0 | 0.177 | 0.01117 | -0.001 | 4.511 | 0.00877 to 0.01002 |
| AMD branch | buffered | 18.0 | 0.556 | 0.03547 | 0.974 | 7.155 | 0.00950 to 0.01034 |
| AMD branch | crossover | 18.0 | 0.557 | 0.03758 | 0.983 | 7.153 | 0.00958 to 0.01033 |
| AMD memory | buffered | 0.0 | 0.190 | 0.00614 | 0.004 | 6.155 | 0.00936 to 0.01034 |
| AMD memory | crossover | 0.0 | 0.190 | 0.00394 | 0.001 | 6.155 | 0.00927 to 0.01048 |

## Verification

Across 144 timed conditions, AMD produced 46855 eligible process votes from 46856 attempts and Intel produced 24874 from 25590. The lowest coverage in any condition was 94.31%. Durations ranged from 18.00014 to 18.09076 seconds. Neither service recorded CPU quota throttling.

All 48 A/A intervals contained zero. Both schedules detected all 48 larger controls combined. The Python audit matched all server decisions and reproduced each native vote within 0.000000001 percentage points. Both machines used the same Release binary, reproduced byte for byte in a fresh build with SHA-256 `eadf3f20928e3cf7413c77bbe563796e8076d92c9e7c4db09f30cc3b913372c1`.

## Reproduce the comparison

Use the [Linux x86-64 build and capture procedure](../paired/README.md#reproduction) with a fresh output directory and replace `--paired` with `--crossover` in the capture command and the audit command. The selection applies only to the experimental benchmark. The public Cyclemeter CLI and library defaults are unchanged. The study used logical CPU 2 on the Ryzen 5 3600XT and CPU 3 on the Core i7-7500U. The same Release executable ran on both hosts.

With the two complete captures under `amd/` and `intel/`, run the following from their parent directory. Set `repo` to the absolute path of this checkout. Python needs NumPy and assertions enabled.

```bash
set -eu
study="$repo/benchmarks/execution-variance"
export PYTHONPATH="$repo/tools:$study"
python3 -B "$study/residency_audit.py" --crossover
```

This command verifies session hashes, recorded decisions, time budgets, label sequences, shared anchors and switch rejection masks. It reconstructs each eligible process vote and exports [sessions.csv](sessions.csv) and [summary.csv](summary.csv). The crossover flag is mutually exclusive with the paired and direct studies. The public CLI, library defaults and CI are unchanged.
