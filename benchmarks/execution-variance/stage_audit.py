"""Contrast whole windows and nested suffixes without promoting local changes to regressions."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from audit import read_session
from compare_reports import median_interval
from core_load import decide
from estimate import evaluate, mask
from experiment import FAMILY, summarize
from intermittent import PHASES, centered, scores, uniform_replay
from lag_estimate import PROFILES, lag_residuals, miss_correlation
from residency_audit import PROFILE, SESSIONS, save
from stability import stability_votes
from stage_study import ALTERNATE_ARMS, ARMS, STEP_SWEEP
from steady import odd_votes, signed_summary, steady_votes
from walsh import critical_indices

STEP_LABELS = {
    9999: "minus1",
    10000: "aa",
    10001: "extra",
    10002: "plus2",
    10004: "plus4",
    10008: "plus8",
}


def suffix_votes(full, tails, signs):
    """One signed contribution per process in percent of the typical full A window."""
    if full.shape[1:] != (48, 16, 4):
        raise ValueError("expected 48 groups of 16 windows with four counters")
    if full.shape != tails.shape or full.shape[:-1] != signs.shape:
        raise ValueError("unmatched suffix")
    if not np.array_equal(full[..., 0] > 0, tails[..., 0] > 0):
        raise ValueError("inconsistent validity masks")
    valid = mask(full)
    eligible = valid.any(axis=2).sum(axis=1) >= 44
    votes = np.full(len(full), np.nan)
    if not eligible.any():
        return votes
    a = valid[eligible] & (signs[eligible] < 0)
    b = valid[eligible] & (signs[eligible] > 0)
    baseline = np.nanmedian(np.where(a, full[eligible, ..., 0], np.nan), axis=(1, 2))

    def by_offset(selected):
        # Each offset occurs six times. With at most four groups lost, each
        # retains both labels. Weight every offset equally, including bursts.
        cycles = np.where(selected, tails[eligible, ..., 0], np.nan)
        return np.nanmedian(cycles.reshape(-1, 6, 8, 16), axis=(1, 3))

    votes[eligible] = 100 * (by_offset(b) - by_offset(a)).mean(axis=1) / baseline
    return votes


def placement_summary(record, count):
    """Replay all affinity choices, including missing samples and pressure resets."""
    pairs, rounds = record["pairs"], record["rounds"]
    direct = record.get("direct", False)
    if type(direct) is not bool:
        raise ValueError("invalid placement mode")
    offset = 2 if direct else 0
    cpus = [cpu for pair in pairs for cpu in pair]
    if (
        len(pairs) < 2
        or any(len(pair) != 2 for pair in pairs)
        or any(type(cpu) is not int or cpu < 0 for cpu in cpus)
        or len(set(cpus)) != len(cpus)
        or count < 1
        or len(rounds) != count + offset
        or not rounds
        or rounds[0] != [0, None]
    ):
        raise ValueError("invalid placement history")
    current = spare_rounds = 0
    previous = False
    for index, loads in rounds:
        if loads is None:
            previous = False
        else:
            size, limit = (len(cpus), 1) if direct else (len(pairs), 2)
            if len(loads) != size or any(
                type(x) not in (int, float) or not 0 <= x <= limit for x in loads
            ):
                raise ValueError("invalid CPU load")
            current, previous = decide(loads, current, previous, direct=direct)
        if type(index) is not int or index != current:
            raise ValueError("unexpected CPU placement")
        spare_rounds += current != 0
    # A pre-capture choice is not a migration between measured rounds.
    rounds = rounds[offset:]
    moves = sum(a[0] != b[0] for a, b in zip(rounds, rounds[1:]))
    summary = dict(rounds=count, core_moves=moves, spare_rounds=spare_rounds)
    if direct:
        summary["first_cpu"] = pairs[rounds[0][0]][0]
    return summary


def verify(folder, work, *, placement=False):
    if (folder / "series.status").read_text().strip() != "0":
        raise ValueError("unsuccessful service")
    finished = [
        s
        for s in (folder / "series.log").read_text().splitlines()
        if s.startswith("Session ") and s.endswith(" finished")
    ]
    if finished != [f"Session {n} {work} finished" for n in SESSIONS]:
        raise ValueError("missing or reordered session")
    expected = {f"session-{n}.{ext}" for n in SESSIONS for ext in ("json", "jsonl")}
    if placement:
        expected.update(f"placement-{n}.json" for n in SESSIONS)
    for entry in (folder / "results.sha256").read_text().splitlines():
        digest, name = entry.split()
        if (
            name not in expected
            or hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest
        ):
            raise ValueError("unexpected or corrupt capture")
        expected.remove(name)
    if expected:
        raise ValueError("incomplete capture")


def summarize_votes(records, accepted, votes, case):
    """Retain all failed attempts and their elapsed time in the coverage check."""
    values = iter(votes)
    samples = [
        (r[0], float(next(values)) if ok else None)
        for r, ok in zip(records, accepted, strict=True)
    ]
    if any(v is not None and not np.isfinite(v) for _, v in samples):
        raise ValueError("invalid vote")
    if next(values, None) is not None:
        raise ValueError("surplus votes")
    return summarize(samples, case)


def recovery(valid, initial):
    """Remove replaced groups to reconstruct first-pass eligibility in the same captures."""
    usable = valid.any(axis=2)
    repeated = np.array(
        [[m.bit_count() >= 2 for m in masks] for masks in initial], dtype=bool
    )
    if repeated.shape != usable.shape:
        raise ValueError("expected one initial mask per group")
    before = (usable & ~repeated).sum(axis=1) >= 44
    after = usable.sum(axis=1) >= 44
    return dict(
        first_valid=int(before.sum()),
        retried_groups=int(repeated.sum()),
        recovered_groups=int((usable & repeated).sum()),
        recovered_processes=int((after & ~before).sum()),
    )


def burst_votes(events, signs, work, arm):
    """Score each of eight offsets independently, then weight their log ratios equally."""
    if (mask(events).any(axis=2).sum(axis=1) < 44).any():
        raise ValueError("expected at least 44 eligible groups per process")
    # Frozen on earlier A/A captures. Every offset retains at least two of six groups.
    weight = {"alternate": 1.0, "crossover": 0.5}[arm]
    result = {}
    logs = []
    for offset in PHASES:
        subset = np.zeros_like(events)
        subset[:, offset::8] = events[:, offset::8]
        center = np.log1p(evaluate(subset, signs, PROFILE[work]) / 100)
        residuals = lag_residuals(
            subset, signs, center, PROFILES[work][0], lags=(3, 5, 7)
        )
        if residuals is None:
            raise ValueError("missing opposite-label pairs at a required distance")
        adjusted = center + weight * residuals.mean(axis=1)
        logs.append(adjusted)
        result[f"offset_{offset}"] = 100 * np.expm1(adjusted)
    result["balanced"] = 100 * np.expm1(np.mean(logs, axis=0))
    return result


def corroborates_direction(primary, diagnostic, case):
    """A magnitude disagreement can still leave a corroborated A/B direction."""
    if case == 10000 or any(
        result.get("low_pct") is None or result.get("high_pct") is None
        for result in (primary, diagnostic)
    ):
        return False
    left = max(primary["low_pct"], diagnostic["low_pct"])
    right = min(primary["high_pct"], diagnostic["high_pct"])
    if left >= right:
        return False
    if STEP_LABELS[case] == "minus1":
        return primary["high_pct"] < 0 and diagnostic["high_pct"] < 0
    return primary["low_pct"] > 0 and diagnostic["low_pct"] > 0


def replay(
    work,
    mode,
    case,
    records,
    stored,
    *,
    retry_switches=False,
    indices=None,
    alternate=False,
    odd_lags=False,
    bursts=False,
    stability=False,
):
    if stability and (not bursts or indices is None):
        raise ValueError("stability requires the offset and signed-rank checks")
    full = np.stack([r[2] for r in records])
    signs = np.stack([r[3] for r in records])
    valid = mask(full)
    accepted = valid.any(axis=2).sum(axis=1) >= 44
    np.testing.assert_array_equal(accepted, [r[1] is not None for r in records])
    votes = np.array([r[1] for r in records if r[1] is not None])
    online = summarize_votes(
        records, accepted, -votes if mode == "reverse_stage" else votes, case
    )
    if online != stored:
        raise ValueError("recorded summary mismatch")
    staged = mode.endswith("stage")
    channels = dict(whole=votes, total=[], slow=[])
    if staged:
        tails = np.stack([r[7] for r in records])
        channels["suffix"] = suffix_votes(full, tails, signs)[accepted]

    metrics = dict(
        full_a_cycles=None,
        full_b_cycles=None,
        instruction_delta=None,
        instructions_a=None,
        branch_misses_a=None,
        cache_misses_a=None,
        suffix_a_cycles=None,
        suffix_b_cycles=None,
        suffix_instruction_delta=None,
    )
    if indices is not None:
        metrics.update(
            branch_misses_delta=None,
            cache_misses_delta=None,
            whole_branch_r=None,
            whole_cache_r=None,
        )
    if alternate:
        metrics.update(branch_delta_sd=None, whole_sd_pct=None)
        if len(votes) > 1:
            metrics["whole_sd_pct"] = float(np.std(votes, ddof=1))
    if odd_lags:
        metrics.update(central_span_pp=None, outer_span_pp=None)
        if not staged and "low_pct" in online:
            p10, p42, p58, p90 = np.quantile(votes, [0.10, 0.42, 0.58, 0.90])
            metrics.update(
                central_span_pp=float(p58 - p42), outer_span_pp=float(p90 - p10)
            )
    if retry_switches:
        metrics.update(recovery(valid, [r[-1] for r in records]))
    if stability:
        metrics.update(
            stability_sd_pct=None,
            stability_gap_low_pct=None,
            stability_gap_high_pct=None,
        )
    if len(votes):
        d, s = full[accepted], signs[accepted]
        np.testing.assert_allclose(
            evaluate(d, s, PROFILE[work]), votes, atol=1e-9, rtol=0
        )
        costs = scores(d, s, votes, work)
        channels.update(total=costs["total"], slow=costs["slow"])
        a = valid[accepted] & (s < 0)
        b = valid[accepted] & (s > 0)
        for column, name in enumerate(
            ("instructions_a", "branch_misses_a", "cache_misses_a"), start=1
        ):
            metrics[name] = float(np.median(d[..., column][a]))
            if (indices is not None and column in (2, 3)) or (
                alternate and column == 2
            ):
                counter = d[..., column]
                delta = np.mean(counter, axis=(1, 2), where=b) - np.mean(
                    counter, axis=(1, 2), where=a
                )
                if indices is not None:
                    metrics[name.removesuffix("_a") + "_delta"] = float(
                        np.median(delta)
                    )
                if alternate and column == 2 and len(votes) > 1:
                    metrics["branch_delta_sd"] = float(np.std(delta, ddof=1))
        for label, events in (
            ("full", d),
            ("suffix", tails[accepted] if staged else None),
        ):
            if events is None:
                continue
            metrics[label + "_a_cycles"] = float(np.median(events[..., 0][a]))
            metrics[label + "_b_cycles"] = float(np.median(events[..., 0][b]))
            ins = events[..., 1].astype(float)
            deltas = np.mean(ins, axis=(1, 2), where=b) - np.mean(
                ins, axis=(1, 2), where=a
            )
            metrics[
                "suffix_instruction_delta" if label == "suffix" else "instruction_delta"
            ] = float(np.median(deltas))
    summaries = {
        name: summarize_votes(records, accepted, values, case)
        for name, values in channels.items()
    }

    if indices is not None and not staged:
        if len(votes):
            metrics["whole_branch_r"] = miss_correlation(d, s, votes, "branch")
            metrics["whole_cache_r"] = miss_correlation(d, s, votes, "memory")
        summaries["walsh"] = signed_summary(online, votes, indices, case)
        if stability:
            adjusted = (
                stability_votes(d, s, work, mode.split("_")[-1]) if len(votes) else None
            )
            if len(votes) > 1:
                metrics["stability_sd_pct"] = float(np.std(adjusted, ddof=1))
            diagnostic = signed_summary(online, adjusted, indices, case)
            if "low_pct" in online:
                # The paired gap tests the median difference in log ratios.
                # If it excludes zero, require support from unadjusted cycles.
                gap = 100 * np.expm1(np.log1p(adjusted / 100) - np.log1p(votes / 100))
                low, _, high = median_interval(gap, FAMILY)
                metrics.update(stability_gap_low_pct=low, stability_gap_high_pct=high)
                if not low <= 0 <= high and not corroborates_direction(
                    online, diagnostic, case
                ):
                    diagnostic = signed_summary(online, None, indices, case)
            summaries["stability"] = diagnostic
        # Strict alternation never puts opposite labels eight windows apart.
        if not mode.endswith("alternate"):
            blend = steady_votes(d, s, votes, work) if len(votes) else None
            summaries["steady"] = signed_summary(online, blend, indices, case)
        elif odd_lags:
            adjusted = odd_votes(d, s, votes, work) if len(votes) else None
            if adjusted is None:
                summaries["odd_sign"] = dict(
                    attempts=online["attempts"],
                    pairs=online["pairs"],
                    elapsed_s=online["elapsed_s"],
                    status="INCONCLUSIVE",
                )
            else:
                summaries["odd_sign"] = summarize_votes(
                    records, accepted, adjusted, case
                )
            summaries["odd_walsh"] = signed_summary(online, adjusted, indices, case)
        if bursts and case in (10000, 10001):
            # Preserve the existing channels even if a local interval is unsupported.
            local = burst_votes(d, s, work, mode.split("_")[-1]) if len(votes) else {}
            for name in [*(f"offset_{i}" for i in PHASES), "balanced"]:
                summaries[name] = signed_summary(online, local.get(name), indices, case)
    return metrics, summaries


def decision(control, trial, reverse=False):
    """Only a strict interval in the intended direction can clear a centered A/A."""
    if not centered(control) or trial["low_pct"] is None:
        return "INCONCLUSIVE"
    endpoint = -trial["high_pct"] if reverse else trial["low_pct"]
    if endpoint > 0:
        return "DETECTED"
    return "INCONCLUSIVE"


def analyze(
    folder,
    work,
    n,
    *,
    retry_switches=False,
    placement=False,
    steady=False,
    alternate=False,
    odd_lags=False,
    bursts=False,
    stability=False,
):
    raw = (folder / f"session-{n}.jsonl").read_bytes()
    stored = json.loads((folder / f"session-{n}.json").read_text())
    retry = retry_switches and work == "memory"
    data = read_session(
        raw,
        PROFILE[work],
        n,
        ARMS + ALTERNATE_ARMS if alternate else ARMS,
        retry_switches=retry,
        sweep=STEP_SWEEP if steady else (),
    )
    if set(stored) != {f"{m}/{c}" for m, c in data}:
        raise ValueError("unknown condition")
    placement_metrics = {}
    if placement:
        record = json.loads((folder / f"placement-{n}.json").read_text())
        placement_metrics = placement_summary(record, max(map(len, data.values())))
    indices = (
        critical_indices({r["pairs"] for r in stored.values()}) if steady else None
    )
    controls = {}
    for (mode, case), records in data.items():
        arm = mode.split("_")[-1]
        label = mode.split("_")[0] if "_" in mode else STEP_LABELS[case]
        metrics, channels = replay(
            work,
            mode,
            case,
            records,
            stored[f"{mode}/{case}"],
            retry_switches=retry,
            indices=indices,
            alternate=alternate,
            odd_lags=odd_lags,
            bursts=bursts,
            stability=stability,
        )
        if retry_switches:
            # Leave the Intel schedule unchanged and its retry counts at zero.
            if not retry:
                metrics.update(
                    first_valid=channels["whole"]["pairs"],
                    retried_groups=0,
                    recovered_groups=0,
                    recovered_processes=0,
                )
            metrics["ring_switches"] = sum(r[6] for r in records)
        for name, result in channels.items():
            row = dict(
                work=work,
                session=n,
                arm=arm,
                treatment=label,
                channel=name,
                low_pct=None,
                median_pct=None,
                high_pct=None,
                width_pp=None,
            )
            row.update(result)
            if label == "aa":
                controls[arm, name] = row
                if centered(row):
                    row["status"] = "CENTERED"
            else:
                row["status"] = decision(
                    controls[arm, name], row, label in ("reverse", "minus1")
                )
                if not centered(controls[arm, "whole"]):
                    row["status"] = "INCONCLUSIVE"
            if steady:
                row.update(uniform_plus=None, uniform_minus=None)
                if (
                    arm in ("crossover", "alternate")
                    and label == "aa"
                    and name
                    in (
                        "whole",
                        "walsh",
                        "steady",
                        "odd_sign",
                        "odd_walsh",
                        "balanced",
                        "stability",
                    )
                ):
                    for column, change in (
                        ("uniform_plus", 0.01),
                        ("uniform_minus", -0.01),
                    ):
                        row[column] = (
                            uniform_replay(row, change)
                            if centered(controls[arm, "whole"])
                            else "INCONCLUSIVE"
                        )
            yield dict(**row, **metrics, **placement_metrics)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--retry-switches", action="store_true", help="require both memory switch masks"
    )
    parser.add_argument(
        "--placement", action="store_true", help="verify per-round CPU selection"
    )
    parser.add_argument(
        "--steady",
        action="store_true",
        help="require the intact step sweep and report whole-loop diagnostics",
    )
    parser.add_argument(
        "--alternate",
        action="store_true",
        help="require the strict alternation arms and report between-process spread",
    )
    parser.add_argument(
        "--odd-lags",
        action="store_true",
        help="compare lags 3, 5 and 7 under strict alternation",
    )
    parser.add_argument(
        "--bursts",
        action="store_true",
        help="report each group offset modulo eight and their equal log-weight estimate",
    )
    parser.add_argument(
        "--stability",
        action="store_true",
        help="add the calibrated whole-loop diagnostic alongside the offset checks",
    )
    args = parser.parse_args()
    if args.stability and not args.bursts:
        parser.error("--stability requires --bursts")
    if args.bursts and not args.odd_lags:
        parser.error("--bursts requires --odd-lags")
    if args.odd_lags and not (args.alternate and args.steady):
        parser.error("--odd-lags requires --alternate and --steady")
    if not __debug__:
        raise RuntimeError("enable assertions for the crossover audit")
    rows = []
    for work, host in PROFILE.items():
        folder = args.root / host
        verify(folder, work, placement=args.placement)
        for n in SESSIONS:
            rows.extend(
                analyze(
                    folder,
                    work,
                    n,
                    retry_switches=args.retry_switches,
                    placement=args.placement,
                    steady=args.steady,
                    alternate=args.alternate,
                    odd_lags=args.odd_lags,
                    bursts=args.bursts,
                    stability=args.stability,
                )
            )
    save(args.output, rows)


if __name__ == "__main__":
    main()
