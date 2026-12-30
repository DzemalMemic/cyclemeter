"""18 second randomized comparison. Each independent process has one vote."""

import base64
import json
import math
import random
import statistics
import subprocess
import sys
import struct
import time
from pathlib import Path

from experiment import BUDGET, CASES, SEED, summarize


# Validates the workload is branch or memory and returns the five mode labels the session loop will
# exercise for it.
def methods(work):
    if work not in ("branch", "memory"):
        raise ValueError(work)
    return ["control", "fixed", "positive_control", "positive_fixed", "probe"]


# The first libstdc++ order_for seeds giving the two complementary eight-group
# orientations. Check the emitted labels too, since std::shuffle is not portable.
MIRRORED_SEEDS = (21, 151)


def mirrored_labels(seed):
    """Balance the starting side in adjacent groups and at every offset modulo eight."""
    return [
        0xAA55
        if (seed & 1) ^ (i % 8 in (1, 2, 4, 7)) ^ (i // 8 in (1, 2, 4))
        else 0x55AA
        for i in range(48)
    ]


def retry_count(initial, final, switches):
    """Validate every first mask and account for both attempts against the ring."""
    if len(initial) != 48 or len(final) != 48:
        raise ValueError("missing switch masks")
    retries = lost = 0
    for before, after in zip(initial, final, strict=True):
        if type(before) is not int or not 0 <= before <= 15 or not 0 <= after <= 15:
            raise ValueError("invalid switch mask")
        lost += int(after).bit_count()
        if before.bit_count() >= 2:
            retries += 1
            lost += before.bit_count()
        elif before != after:
            raise ValueError("unexpected retry of a usable group")
    if lost > switches:
        raise ValueError("insufficient ring evidence")
    return retries


# Run one native attempt. Validate the exit status, marker, 48 label masks, ring backend, expected
# check and prelude counts, and switch total below 4096. Return a finite estimate or None for
# unavailable, the base64 records and the diagnostic fields.
def observe(mode, work, case, seed, *, launcher=(), retry_switches=False):
    control = mode.startswith(("positive_", "periodic_"))
    schedule = mode.removeprefix("positive_").removeprefix("periodic_")
    reverse = mode == "reverse_stage"
    if reverse:
        schedule = "stage"
    mirrored = schedule == "mirrored"
    native_mode = "phase" if mirrored else schedule
    if retry_switches:
        if work != "memory" or schedule not in ("stage", "crossover", "alternate"):
            raise ValueError("switch retry requires a memory crossover")
        native_mode = "retry-" + schedule
    p = subprocess.run(
        [
            *(launcher or ("./native",)),
            native_mode,
            work,
            str(10000 if control else case),
            str(MIRRORED_SEEDS[seed & 1] if mirrored else seed),
            mode.split("_", 1)[0] if control or reverse else "regular",
        ],
        capture_output=True,
        timeout=5,
    )
    marker = p.stderr.decode().strip()
    if p.returncode or marker != ("AnonHugePages 2048" if work == "memory" else ""):
        raise RuntimeError((mode, work, marker[:300]))
    size = 48 * 260
    if len(p.stdout) <= size:
        raise ValueError("missing samples")
    labels = [item[0] for item in struct.iter_unpack("<H258x", p.stdout[:size])]
    pattern = 0xAAAA if schedule == "alternate" else 0x55AA
    if any(x not in (pattern, pattern ^ 65535) for x in labels):
        raise ValueError("bad label sequence")
    if schedule in ("crossover", "history", "stage", "alternate"):
        for i, label in enumerate(labels):
            anchor = labels[i - i % 24]
            if label != (anchor if i % 24 < 12 else anchor ^ 65535):
                raise ValueError("bad crossover order")
    if mirrored and labels != mirrored_labels(seed):
        raise ValueError("bad mirrored order")
    if schedule == "phase":
        for i, label in enumerate(labels):
            flip = i // 8 in (1, 2, 4)
            if label != (labels[i % 8] ^ (65535 if flip else 0)):
                raise ValueError("bad phase order")
    if schedule == "stage":
        size += 48 * 256
    samples_end = size
    initial = []
    if retry_switches:
        initial = list(p.stdout[size : size + 48])
        size += 48
    calls, backend, preludes, total, value = p.stdout[size:].split()
    expected = 96 if work == "branch" else 384
    if backend != b"ring":
        raise ValueError("unexpected backend")
    if (
        int(preludes)
        != {
            "control": 0,
            "fixed": 768,
            "probe": 24,
            "late": 0,
            "buffered": 0,
            "direct": 0,
            "crossover": 0,
            "alternate": 0,
            "stage": 0,
            "history": 768,
            "mirrored": 0,
            "phase": 0,
            "paired": 384,
        }[schedule]
    ):
        raise ValueError("unexpected prelude count")
    if not total.isdigit() or int(total) >= 4096:
        raise ValueError("invalid switch total")
    if retry_switches:
        expected += 8 * retry_count(initial, p.stdout[3 : 48 * 260 : 260], int(total))
    if int(calls) != expected:
        raise ValueError("unexpected check count")
    v = None if value == b"unavailable" else float(value)
    if v is not None and not math.isfinite(v):
        raise ValueError("invalid estimate")
    raw = base64.b64encode(p.stdout[:samples_end]).decode()
    diagnostics = [marker, int(calls), backend.decode(), int(preludes), int(total)]
    if retry_switches:
        diagnostics.append(initial)
    return v, raw, diagnostics


# Shuffle active mode and case combinations and share seeds within a case. Charge each combination
# its own 18-second budget and retain attempts for replay.
def session(work, n, arms=None, *, observer=None, before_round=None, sweep=()):
    if observer is None:
        observer = observe
    rng = random.Random(SEED + 54800 + n)
    rows = {
        (m, c): []
        for m in (methods(work) if arms is None else arms)
        for c in CASES
        if (not m.startswith(("positive_", "periodic_", "reverse_")) or c == 10001)
        and (m != "probe" or c == 10000)
    }
    rows.update({("crossover", steps): [] for steps in sweep})
    elapsed = {k: 0.0 for k in rows}
    with open(f"session-{n}.jsonl", "x") as stream:
        while min(elapsed.values()) < BUDGET:
            order = [key for key, t in elapsed.items() if t < BUDGET]
            share = 0.0
            if before_round is not None:
                started = time.monotonic()
                before_round()
                share = (time.monotonic() - started) / len(order)
            rng.shuffle(order)
            seeds = {c: rng.randrange(1, 2**32) for c in (*CASES, *sweep)}
            for m, c in order:
                start = time.monotonic()
                v, raw, marker = observer(m, work, c, seeds[c])
                seconds = time.monotonic() - start + share
                elapsed[m, c] += seconds
                # Reverse the online summary only. Keep the signed B/A record for replay.
                vote = -v if m == "reverse_stage" and v is not None else v
                rows[m, c].append((seconds, vote))
                print(
                    json.dumps(
                        [m, c, seeds[c], seconds, v, marker, raw], allow_nan=False
                    ),
                    file=stream,
                )
    summary = {f"{m}/{c}": summarize(attempts, c) for (m, c), attempts in rows.items()}
    Path(f"session-{n}.json").write_text(json.dumps(summary, indent=2, allow_nan=False))
    print(
        "Finished",
        n,
        [m for m, r in summary.items() if r["status"] != "INCONCLUSIVE"],
        flush=True,
    )


# Smoke-tests the native binary on case 11000 under control and fixed modes, raising if fewer than
# three attempts return valid values or the median falls outside a plausible 3 to 35 percent band.
def pilot(work):
    for mode in ["control", "fixed"]:
        shifts = [observe(mode, work, 11000, SEED + i)[0] for i in range(6)]
        valid = [x for x in shifts if x is not None]
        if len(valid) < 3 or not 3 < statistics.median(valid) < 35:
            raise ValueError(mode)


if __name__ == "__main__":
    work = sys.argv[1]
    pilot(work)
    for n in range(1, 7):
        if n > 1:
            time.sleep(20)
        print(f"Session {n}/6 started", flush=True)
        session(work, n)
