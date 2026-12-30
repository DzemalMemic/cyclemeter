"""Reconstruct the process votes and check all session budgets and decisions."""

import base64
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import tarfile

import numpy as np

from run import mirrored_labels, retry_count
from variation import metrics
from estimate import mask, evaluate
from experiment import BUDGET, CASES, SEED, summarize
from reproduce import verdict, report

ROOT = Path("results")
FORMAT = np.dtype(
    [("labels", "<u2"), ("probe", "u1"), ("rejected", "u1"), ("events", "<u4", (16, 4))]
)


# Serializes an ordered list of dict records to a CSV under results, taking the header from the
# first row's keys so callers can persist audit tables.
def write(name, rows):
    with (ROOT / name).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# Expect 384 boundary checks on AMD and 96 on Intel. The count depends only on the host. All modes
# on that host share the same count.
def expected_checks(host, mode):
    return 384 if host == "amd" else 96


# Decode the attempt, reconstruct the probe assignment and check switch records. Return the event
# array, signed labels, expected assignment and count of lost windows.
def unpack(raw, mode, seed, host):
    arr = np.frombuffer(base64.b64decode(raw, validate=True), dtype=FORMAT)
    assert arr.shape == (48,)
    labels = ((arr["labels"][:, None] >> np.arange(16)) & 1).astype(bool)
    toggles = np.arange(16) % 2 == 1
    if mode != "alternate":
        toggles ^= np.arange(16) >= 8
    assert np.array_equal(labels, labels[:, :1] ^ toggles)
    if mode in ("crossover", "history", "alternate"):
        blocks = labels.reshape(2, 24, 16)
        assert (blocks[:, :12] == blocks[:, :1]).all()
        assert (blocks[:, 12:] != blocks[:, :1]).all()
    if mode == "mirrored":
        assert np.array_equal(arr["labels"], mirrored_labels(seed))
    if mode == "phase":
        sweeps = labels.reshape(6, 8, 16)
        assert (sweeps[[0, 3, 5]] == sweeps[0]).all()
        assert (sweeps[[1, 2, 4]] != sweeps[0]).all()
    expected = np.zeros(48, dtype=np.uint8)
    if mode in ("probe", "control"):
        draws = np.random.RandomState(seed ^ 0x51A5B171).randint(
            0, 2**32, size=24, dtype=np.uint32
        )
        expected[2 * np.arange(24) + (draws & 1)] = 1
    if mode == "probe":
        assert np.array_equal(expected, arr["probe"])
    else:
        # Non-probe modes store no probe bits. Control uses the reconstructed draw for placebo analysis.
        assert not arr["probe"].any()
    rejected = arr["rejected"]
    assert (rejected < 16).all()
    if host == "intel":
        assert np.isin(rejected, [0, 15]).all()
    lost = np.repeat(((rejected[:, None] >> np.arange(4)) & 1) != 0, 4, axis=1)
    d = arr["events"].astype(float)
    assert not d[lost].any()
    assert not d[d[:, :, 0] == 0].any()
    return d, np.where(labels, 1.0, -1.0), expected, int(lost.sum())


# Replays one session's JSONL, grouping attempts by mode and case while re-checking seeds, backend
# markers and expected call counts until each group reaches the time budget.
def read_session(data, host, n, arms=None, *, retry_switches=False, sweep=()):
    if arms is None:
        arms = ["control", "fixed", "positive_control", "positive_fixed", "probe"]
    rows = {
        (m, c): []
        for m in arms
        for c in CASES
        if (not m.startswith(("positive_", "periodic_", "reverse_")) or c == 10001)
        and (m != "probe" or c == 10000)
    }
    rows.update({("crossover", steps): [] for steps in sweep})
    elapsed = dict.fromkeys(rows, 0.0)
    rng = random.Random(SEED + 54800 + n)
    stream = iter(data.splitlines())
    while min(elapsed.values()) < BUDGET:
        keys = [k for k in rows if elapsed[k] < BUDGET]
        rng.shuffle(keys)
        seeds = {c: rng.randrange(1, 2**32) for c in (*CASES, *sweep)}
        schedules = {}
        for key in keys:
            m, c, seed, t, v, marker, raw = json.loads(next(stream))
            assert key == (m, c) and seed == seeds[c] and 0 < t < 10
            assert marker[0] == ("AnonHugePages 2048" if host == "amd" else "")
            assert v is None or math.isfinite(v)
            mode = m.removeprefix("positive_").removeprefix("periodic_")
            if mode in ("stage", "reverse_stage"):
                # The first frame is the original crossover packet. The suffix
                # shares its order and switch masks, without a second header.
                packet = base64.b64decode(raw, validate=True)
                size = 48 * FORMAT.itemsize
                raw = base64.b64encode(packet[:size])
                suffix = np.frombuffer(packet[size:], dtype="<u4").reshape(48, 16, 4)
                mode = "crossover"
            else:
                suffix = None
            assert len(marker) == 5 + int(retry_switches) and marker[2] == "ring"
            expected = expected_checks(host, mode)
            if retry_switches:
                assert host == "amd" and mode in ("crossover", "alternate")
                masks = base64.b64decode(raw, validate=True)[3 :: FORMAT.itemsize]
                expected += 8 * retry_count(marker[5], masks, marker[4])
            assert marker[1] == expected
            assert (
                marker[3]
                == {
                    "control": 0,
                    "fixed": 768,
                    "probe": 24,
                    "late": 0,
                    "buffered": 0,
                    "direct": 0,
                    "crossover": 0,
                    "alternate": 0,
                    "history": 768,
                    "mirrored": 0,
                    "phase": 0,
                    "paired": 384,
                }[mode]
            )
            d, s, assignment, lost = unpack(raw, mode, seed, host)
            span = 16 if host == "intel" else 4
            assert isinstance(marker[4], int) and 0 <= lost // span <= marker[4] < 4096
            # Undo the different second half only for the shared-seed check.
            # Keep the actual measured signs for all estimates and masks.
            comparison = s
            if mode == "alternate":
                comparison = s.copy()
                comparison[:, 8:] *= -1
            # Phase shares only the first anchor. Buffered shares both.
            if "crossover" in arms and mode != "mirrored":
                anchors = comparison[:1] if "phase" in arms else comparison[::24]
                assert np.array_equal(
                    schedules.setdefault((c, "anchors"), anchors), anchors
                )
            key_schedule = (c, mode in ("crossover", "history", "alternate"))
            assert np.array_equal(
                schedules.setdefault(key_schedule, comparison), comparison
            )
            record = (t, v, d, s, assignment, lost, marker[4])
            if suffix is not None:
                assert not suffix[d[..., 0] == 0].any()
                assert np.array_equal(d[..., 0] > 0, suffix[..., 0] > 0)
                record += (suffix,)
            if retry_switches:
                record += (marker[5],)
            rows[key].append(record)
            elapsed[key] += t
    assert next(stream, None) is None
    return rows


# Returns the lag-1 Pearson autocorrelation of a vote series when at least three attempts exist and
# neither shifted slice is constant, otherwise None.
def lag_one(series):
    if len(series) < 3 or not np.ptp(series[1:]) or not np.ptp(series[:-1]):
        return None
    return float(np.corrcoef(series[1:], series[:-1])[0, 1])


# Inject 0.01% into all B cycle counts or 0.08% into one phase out of eight. Check the uniform
# response and report the median relative change.
def inject(host, d, s, v, phase):
    # On a whole group out of eight, shift all its B windows by 0.08%.
    # All phases are retained. This is a response check, not another session.
    data = d.copy()
    if phase is None:
        factor = (s > 0) * 0.0001
    else:
        factor = (s > 0) * ((np.arange(48) % 8 == phase)[None, :, None]) * 0.0008
    data[:, :, :, 0] *= 1 + factor
    changed = evaluate(data, s, host)
    response = 100 * (changed - v) / (100 + v)
    if phase is None:
        np.testing.assert_allclose(response, 0.01, atol=1e-9, rtol=0)
    return float(np.median(response))


# Forms log-difference contrasts between paired probe slots on the matched group positions,
# summarizes before, target, after and target-over-after shifts across accepted processes.
def probe_contrasts(host, n, d, assignment, valid, accepted, times):
    # Pair only complete, matched quartets. Analyze the same group positions on each side.
    usable = valid[:, ::2, 6] & valid[:, 1::2, 6]
    sign = np.where(assignment[:, ::2], 1.0, -1.0)
    assert (assignment[:, ::2] + assignment[:, 1::2] == 1).all()
    logged = np.log(np.maximum(1, d[:, :, 5:8, 0]))
    diff = (logged[:, ::2] - logged[:, 1::2]) * sign[:, :, None]
    available = usable.sum(axis=1)
    mean = np.where(usable[:, :, None], diff, 0).sum(axis=1) / np.maximum(
        1, available[:, None]
    )
    estimates = []
    for name, values in [
        ("before", mean[:, 0]),
        ("target", mean[:, 1]),
        ("after", mean[:, 2]),
        ("target_over_after", mean[:, 1] - mean[:, 2]),
    ]:
        scores = np.full(len(times), np.nan)
        scores[accepted] = np.where(available > 0, 100 * np.expm1(values), np.nan)
        votes = [
            (float(t), float(x) if np.isfinite(x) else None)
            for t, x in zip(times, scores)
        ]
        summary = summarize(votes, 10001)
        estimates.append(
            dict(
                host=host,
                session=n,
                contrast=name,
                matched_groups=int(available.sum()),
                low_pct=summary.get("low_pct"),
                median_pct=summary.get("median_pct"),
                high_pct=summary.get("high_pct"),
                processes=summary["pairs"],
            )
        )
    return estimates


# Reconstructs one mode-and-case group from its attempts, re-derives summary fields, diagnostics,
# injected-response and probe contrasts, and compares them to the stored summary.
def inspect(host, n, mode, c, rows, stored):
    t, v, d, s, assignment, lost, switches = map(np.asarray, zip(*rows))
    all_valid = mask(d)
    accepted = (all_valid.sum(axis=2) >= 12).sum(axis=1) >= 44
    assert np.array_equal(accepted, [x is not None for x in v])
    votes = [(time, score) for time, score, *_ in rows]
    original = summarize(votes, c)
    assert set(original) == set(stored)
    for k, value in original.items():
        if isinstance(value, float):
            assert math.isclose(value, stored[k], rel_tol=1e-12, abs_tol=1e-11)
        else:
            assert value == stored[k]
    info = dict(host=host, session=n, mode=mode, case=c)
    out = dict(
        **info,
        calls=expected_checks(
            host, mode.removeprefix("positive_").removeprefix("periodic_")
        ),
        discarded_by_switch=int(lost.sum()),
        ring_switches=int(switches.sum()),
        max_switches=int(switches.max()),
        replay=None,
        negative=None,
        low_pct=None,
        median_pct=None,
        high_pct=None,
        width_pp=None,
    )
    out.update(verdict(votes, c))
    d, s, v = d[accepted], s[accepted], v[accepted].astype(float)
    # The capture can be complete even when every estimate was rejected.
    # Preserve the verified verdict without inventing hardware diagnostics.
    if not len(v):
        return out, [], []
    y = evaluate(d, s, host)
    np.testing.assert_allclose(y, v, atol=1e-9, rtol=0)
    valid = mask(d)
    out.update(metrics(d, valid))
    a = d[valid & (s < 0)].mean(axis=0)
    b = d[valid & (s > 0)].mean(axis=0)
    out.update(
        sd_pp=np.std(v, ddof=1) if len(v) > 1 else None,
        lag_1=lag_one(v),
        valid_windows=int(valid.sum()),
        max_error=float(abs(y - v).max()),
    )
    for key, delta in zip(
        ("cycles", "instructions", "branch_misses", "cache_misses"), b - a
    ):
        out["delta_" + key] = delta
    # Within each complete quartet, compare the first and second window,
    # then the third and fourth. Keep both orders as diagnostics only.
    signed = np.log(np.maximum(d[:, :, :, 0], 1))
    changes = (signed[:, :, 1::2] - signed[:, :, ::2]) * s[:, :, 1::2]
    for name, first in [("a_first", -1), ("b_first", 1)]:
        use = valid[:, :, ::2] & (s[:, :, ::2] == first)
        diffs = np.where(use, changes, np.nan).reshape(len(d), -1)
        out[name] = 100 * np.expm1(np.median(np.nanmedian(diffs, axis=1)))
    # Time-order diagnostics on unmodified A/A calls only. Pair 0 is slots 0 and 1.
    # Keep complete pairs regardless of orientation, without changing any votes.
    if c == 10000:
        pair_cost = np.where(
            valid[:, :, ::2], signed[:, :, 1::2] - signed[:, :, ::2], np.nan
        )
        for i in range(8):
            per_process = np.nanmedian(pair_cost[:, :, i], axis=1)
            out[f"pair_{i}"] = 100 * np.expm1(np.nanmedian(per_process))
    else:
        out.update({f"pair_{i}": None for i in range(8)})
    stress = []
    probes = []
    if mode in ("probe", "control") and c == 10000:
        probes = probe_contrasts(host, n, d, assignment[accepted], valid, accepted, t)
        for row in probes:
            row["arm"] = mode
            for indicator, label in [(1, "treated"), (0, "untreated")]:
                eligible = all_valid[:, :, 6] & accepted[:, None]
                row[label + "_lost_pct"] = 100 * (
                    1 - eligible[assignment == indicator].mean()
                )
    if c == 10000 and mode != "probe":
        for phase in [None, *range(8)]:
            stress.append(
                dict(
                    **info,
                    phase="uniform" if phase is None else phase,
                    response_pct=inject(host, d, s, v, phase),
                )
            )
    return out, stress, probes


# Check log markers and the SHA256 digest of each session file inside the host archive. Reconstruct
# groups and write the aggregate probe, session and stress tables.
def main():
    records, stress, probes = [], [], []
    for host in ["intel", "amd"]:
        root = ROOT / host
        assert (root / "series.status").read_text().strip() == "0"
        lines = (root / "series.log").read_text().splitlines()
        assert (
            "Both adaptive paths executed" in lines
            and any(
                line.startswith("Verified switches: sleeping 32/32,") for line in lines
            )
            and lines[-1] == "Completed"
            and sum(line.startswith("Finished ") for line in lines) == 6
        )
        hashes = {
            p: digest
            for digest, p in [
                s.split() for s in (root / "raw.sha256").read_text().splitlines()
            ]
        }
        with tarfile.open(root / "raw.tar.gz", "r|gz") as archive:
            for n, member in enumerate(archive, 1):
                assert member.isfile() and member.name == f"session-{n}.jsonl"
                data = archive.extractfile(member).read()
                assert hashlib.sha256(data).hexdigest() == hashes[member.name]
                groups = read_session(data, host, n)
                stored = json.loads((root / f"session-{n}.json").read_text())
                assert set(stored) == {f"{m}/{c}" for m, c in groups}
                for (m, c), rows in groups.items():
                    record, checks, contrasts = inspect(
                        host, n, m, c, rows, stored[f"{m}/{c}"]
                    )
                    records.append(record)
                    stress.extend(checks)
                    probes.extend(contrasts)
                print(host, n, "verified", sum(map(len, groups.values())), flush=True)
            assert n == len(hashes) == 6
    assert len(records) == 84 and len(stress) == 216 and len(probes) == 96
    write("probes.csv", probes)
    write("sessions.csv", records)
    write("stress.csv", stress)
    print(
        "Total attempts",
        sum(r["attempts"] for r in records),
        "max error",
        max(r["max_error"] for r in records),
    )
    report([r for r in records if r["mode"] != "probe"])


if __name__ == "__main__":
    main()
