# Does switching cores widen a cycle interval?

29 December 2026 · Ryzen 5 3600XT memory · Core i7-7500U branching

[Six-session detections](sessions.csv) · [Controlled A/A comparisons](pressure.csv) · [Earlier placement study](../README.md)

**The destination matters even without a mid-run move.** When only
the SMT sibling was busy, starting on the spare and staying there
produced wider median A/A intervals than staying on the primary on
both hosts. The new direct rule avoided all 12 of those moves. It
kept the option to move when another process displaced the benchmark
on the very same logical CPU.

The [whole-loop follow-up](../../steady/README.md) keeps direct
placement and checks how much a single extra step costs compared with
an exact 0.01% change in recorded cycles.

## Controlled A/A results

Each cell is the median width of six corrected intervals in percentage
points. Lower is narrower. The last two columns compare direct placement
with the earlier adaptive policy **in these same sessions**. The change
is the ratio of the two medians minus one, computed before rounding.
The win count compares individual sessions.

| CPU and competitor | Fixed primary | Earlier adaptive | Fixed spare | Direct | Change | Narrower |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD, same logical CPU | 0.02194 | 0.02378 | 0.02058 | 0.02124 | −10.69% | 4/6 |
| AMD, sibling | 0.01602 | 0.02172 | 0.02298 | 0.01373 | −36.77% | 6/6 |
| Intel, same logical CPU | unavailable | 0.03214 | 0.03212 | 0.03170 | −1.35% | 2/6 |
| Intel, sibling | 0.02835 | 0.03162 | 0.03275 | 0.02667 | −15.67% | 5/6 |

The strongest evidence concerns sibling competition. The earlier policy
moved once per session. Direct placement stayed on the primary, as did
the fixed primary control. It collected slightly fewer votes than the
earlier policy (1430 vs 1442 on AMD and 3180 vs 3318 on Intel). The
narrower intervals cannot be explained by collecting more votes.
The difference between direct and fixed primary despite using the same
CPU also shows why the exact percentages should not be generalized.

With a competitor on the same logical CPU, direct placement selected
the spare before the first launch in five of six sessions on each
host. In the remaining session on each host it moved later. Valid
votes rose from 1395 to 1435 on AMD and from 3172 to 3269 on Intel
relative to the earlier controller. On Intel the median width fell
slightly but the median of the six paired percentage changes was
**+1.24%**. There is no consistent narrowing in that case.

All 90 available A/A intervals contained zero. The other six were
`INCONCLUSIVE` on Intel with fixed primary placement and same-CPU
competition (0 valid processes out of 2453). The service reported no
CPU quota throttling for the completed sessions. The two controllers
made 24 and 2 mid-run moves respectively. These checks assess noise
under competition. The separate A/B series ran under normal load.

AMD's second controlled session lost its required 2 MiB page allocation.
The service saved the incomplete capture and timed out while waiting
for another page. A resumed run retained the byte-identical first
session and repeated session 2 from its original seed before completing
sessions 3–6. The partial capture contributed no votes. The six main
A/B sessions on both hosts completed without restarts.

## Why investigate the destination?

In the [earlier controlled runs](../pressure.csv) the controller moved
at launch 19 in every adaptive condition. We compared the fixed and
adaptive captures again, starting at launch 19 in both and stopping at
the shorter capture's final launch. This matches seed indices. Within
each session we measured the median absolute deviation of valid A/A
process votes around their own median. The table shows the median of
the six deviations in percentage points.

| Workload and competitor | Fixed | After the move |
| --- | ---: | ---: |
| AMD, same logical CPU | 0.01847 | 0.02944 |
| AMD, sibling | 0.01747 | 0.02589 |
| Intel, same logical CPU | unavailable | 0.05299 |
| Intel, sibling | 0.04450 | 0.05230 |

Dispersion remained higher after excluding the initial block in each
comparable case. On Intel with a same-CPU competitor, the first 18
launches supplied **zero** valid votes, so they could not have shifted
the median. They still consumed time and counted against coverage.
This retrospective check only explains why mixing the initial votes
is an incomplete explanation. All reported intervals use the original
full captures, including every attempted process.

## Six normal-load A/B sessions per CPU

Every session stayed on the primary CPU, across 1450 AMD and 3463
Intel rounds. All 84 A/A intervals contained zero. AMD retained
12957 of 12957 processes, Intel 29955 of 30824 (97.18%). Every
condition reached 18 seconds, with the longest at 18.075 seconds.
The [existing retry](../../retry/README.md) replaced 38 interrupted
AMD groups, all usable. No process needed the replacement to qualify.

The counts include all six sessions, including `INCONCLUSIVE` outcomes.
The last column is the median local contribution as a percentage of
the full split A window.

| Workload | Change | Intact loop | Split loop, whole | Final steps | Local contribution |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD memory | One extra step in B | 0/6 | 0/6 | 6/6 | +0.00993% |
| AMD memory | Periodic extra work | 6/6 | 5/6 | 6/6 | +0.01038% |
| AMD memory | One extra step in A | — | 1/6 | 6/6 | −0.00991% |
| Intel branching | One extra step in B | 0/6 | 0/6 | 6/6 | +0.01700% |
| Intel branching | Periodic extra work | 0/6 | 0/6 | 6/6 | +0.00945% |
| Intel branching | One extra step in A | — | 0/6 | 6/6 | −0.01707% |

Periodic work adds eight steps every eighth group. That and one extra
step per 10000 both change the **step count** by 0.01% on average.
The CPU determines the cycle cost. The intact periodic median on AMD
was +0.01092%. Every interval excluded zero and included +0.01%.
On Intel the median was +0.00538% and every interval included both
zero and +0.01%. Median periodic widths were 0.01884 and 0.03297
percentage points respectively. The intact loop caught the larger
positive control in all 12 sessions.

The earlier series detected periodic work in 5/6 AMD and 0/6 Intel
intact sessions. Neither series moved under normal load, so the extra
AMD detection cannot be attributed to a different core. One steady
extra step stayed `INCONCLUSIVE` for the intact loop on both hosts.
A local detection alone does not establish a whole-loop regression.

## Choosing a CPU before collecting samples

The Linux stage driver accepts `--direct` with `--spare CPU SIBLING`.
On its first call it reads a baseline and two additional observations
60 ms apart. These waits count against the first round, split among
its active conditions. Later calls read one observation per round.

The controller subtracts its own CPU time and the CPU time of its
completed children as in the [previous study](../README.md). Direct
mode keeps each logical CPU's busy fraction separate. Two successive
observations must meet both conditions.

- Other activity on the active logical CPU occupies at least 0.20
  of one logical CPU.
- That fraction exceeds the quietest pair's **combined** activity
  by at least 0.15 of one logical CPU.

A busy sibling alone cannot trigger a move. A busy sibling on a
candidate core still makes that destination less attractive. An
unusable tick delta, a quiet round or a move resets the streak.
If a later round meets the rule the next round can still move.
A/B labels, measured cycle counts and the direction of a change
never enter the decision.

No running native process migrates by request of the controller.
The thread changes its own affinity between launches, then waits
for each child to exit. The load generator remains on its original
logical CPU. The controller closes its input and waits for it before
starting the next load. The study does not reserve CPUs or adjust
host settings.

Without `--direct`, `--spare` keeps the original combined-load rule.
Without spares, the driver uses fixed placement. Passing `--direct`
alone is a configuration error. These options affect the study driver
only. The [validity and decision rules](../README.md#what-counts-as-detection)
are unchanged, including `INCONCLUSIVE`.

## Controls and limits

The controlled experiment uses the same pair of physical cores for
four policies within each workload. The second CPU pair is the most
frequent destination from the previous controlled series. The AMD
primary and spare in this control share L3. The separate normal-load
A/B series on AMD uses a spare in the other L3 domain.

| CSV policy | Starting point and rule |
| --- | --- |
| `fixed` | Stay on the original CPU |
| `adaptive` | Start on the original CPU and apply the combined-load rule every nine launches |
| `destination` | Start and stay on the configured spare |
| `direct` | Check direct competition before starting and every nine launches thereafter |

We rotate the four policies and reverse their order in each successive
pair of sessions. A single competitor requests 1.4 ms of work every
4 ms, first on the original logical CPU and then on its sibling. It
runs across all four policies for a given target. Each policy has
18 seconds per target and uses the same prefix of seeds. The last
process is allowed to finish. A fixed destination helps distinguish
persistent differences between cores from the transition itself.
It also changes proximity to the competitor. Core speed, interrupts,
shared resources and the initial wait can all affect these comparisons.
Six sessions do not isolate an individual microarchitectural cause.

In direct captures the first two history entries precede the first
measured round. Each subsequent entry contains the chosen pair index
and a flat load vector ordered by CPU and sibling for each pair, or
null if the observation was unusable. The audit replays all entries.
`first_cpu` identifies the first measured CPU. `core_moves` excludes
the initial choice. Fixed policies make no selector calls. In
`sessions.csv`, count placement totals once per session and process
counts only on the `whole` channel.

## Reproduce

Use the [same binaries and shell setup](../README.md#reproduce) on
Linux. Run one stage command per host in the original wrapper, keeping
the placement files in the checksum list. The controller and raw
capture logs are separate from the published CSVs.

```bash
export CYCLEMETER_COUNTER_ACCESS=user_space
# AMD
python3 -u "$driver/stage_study.py" memory 2 8 --retry-switches \
  --spare 3 9 --direct >series.log 2>&1
# Intel
python3 -u "$driver/stage_study.py" branch 3 1 \
  --spare 2 0 --direct >series.log 2>&1

# In each capture directory
sha256sum session-*.json session-*.jsonl placement-*.json >results.sha256
# After collecting both directories
python3 "$driver/stage_audit.py" /path/to/parent sessions.csv --retry-switches --placement
```

Use the [controlled comparison procedure](../README.md#controlled-aa-comparison)
in fresh directories. In its Bash loop, select the matching arguments
and replace the invocation with the command below. Keep the pause,
per-session filenames and hashes.

```bash
args=(--work memory --pair 2 8 --pair 1 7) # AMD
# args=(--work branch --pair 3 1 --pair 2 0) # Intel
python3 -u "$driver/pressure_study.py" "${args[@]}" --session "$n" \
  --busy-us 1400 --compare-placement

# After collecting both directories
python3 "$driver/pressure_audit.py" pressure.csv intel/pressure-*.jsonl amd/pressure-*.jsonl
```
