"""Strict alternation and mirrored crossover must remain distinguishable."""

import base64
import json
import random
import struct
from subprocess import CompletedProcess
import unittest
from unittest import mock

import numpy as np

from audit import FORMAT, read_session, unpack
from experiment import CASES, SEED, summarize
from run import observe
from stage_audit import replay
from walsh import critical_indices

VALID_ALTERNATE_LABELS = ([0xAAAA] * 12 + [0x5555] * 12) * 2
LEGACY_CROSSOVER_LABELS = ([0x55AA] * 12 + [0xAA55] * 12) * 2


def completed(labels):
    body = b"".join(struct.pack("<H258x", label) for label in labels)
    return CompletedProcess([], 0, body + b"96 ring 0 0 unavailable", b"")


class AlternateObserveTests(unittest.TestCase):
    @mock.patch("run.subprocess.run")
    def test_valid_periodic_alternate_forwards_native_command(self, run):
        run.return_value = completed(VALID_ALTERNATE_LABELS)
        observe("periodic_alternate", "branch", 10001, 42)
        self.assertEqual(
            run.call_args.args[0],
            ["./native", "alternate", "branch", "10000", "42", "periodic"],
        )

    @mock.patch("run.subprocess.run")
    def test_rejects_mirrored_malformed_and_missing_reversal(self, run):
        for labels, reason in [
            (LEGACY_CROSSOVER_LABELS, "bad label sequence"),
            ([0x1234] + VALID_ALTERNATE_LABELS[1:], "bad label sequence"),
            ([0xAAAA] * 24 + [0x5555] * 24, "bad crossover order"),
        ]:
            with self.subTest(reason=reason):
                run.return_value = completed(labels)
                with self.assertRaisesRegex(ValueError, reason):
                    observe("alternate", "branch", 10000, 42)


class AlternateAuditTests(unittest.TestCase):
    def test_preserve_signed_shift_when_branch_misses_also_rise(self):
        labels = np.tile([-1, 1] * 8, (28, 48, 1))
        labels[:, 12:24] *= -1
        labels[:, 36:] *= -1
        changes = np.linspace(0.009, 0.011, 28)
        events = np.ones((28, 48, 16, 4))
        events[..., 0] = 100000 * (1 + (labels > 0) * changes[:, None, None] / 100)
        events[..., 2] = 3000 + (labels > 0) * np.arange(28)[:, None, None]
        records = list(zip(np.ones(28), changes, events, labels))
        online = summarize([(r[0], r[1]) for r in records], 10001)
        metrics, channels = replay(
            "branch",
            "alternate",
            10001,
            records,
            online,
            indices=critical_indices({28}),
            alternate=True,
        )
        self.assertEqual(channels["whole"], online)
        self.assertEqual(channels["whole"]["status"], "DETECTED")
        self.assertEqual(set(channels), {"whole", "total", "slow", "walsh"})
        for name in channels:
            self.assertAlmostEqual(channels[name]["median_pct"], 0.01, places=8)
        self.assertAlmostEqual(
            metrics["branch_delta_sd"], np.std(np.arange(28), ddof=1)
        )
        self.assertAlmostEqual(metrics["whole_sd_pct"], np.std(changes, ddof=1))

    def test_amd_masks_preserve_the_alternating_window_labels(self):
        packet = np.zeros(48, dtype=FORMAT)
        packet["labels"] = VALID_ALTERNATE_LABELS
        packet["events"] = 10
        packet["rejected"][0] = 1
        packet["events"][0, :4] = 0
        raw = base64.b64encode(packet.tobytes())
        _, signs, _, lost = unpack(raw, "alternate", 7, "amd")
        self.assertEqual(lost, 4)
        np.testing.assert_array_equal(signs[0], [-1, 1] * 8)
        np.testing.assert_array_equal(signs[12], -signs[0])
        with self.assertRaises(AssertionError):
            unpack(raw, "crossover", 7, "amd")

    @mock.patch("audit.BUDGET", 1)
    def test_shared_seed_checks_the_orientation_without_rewriting_signs(self):
        arms = {
            "crossover": LEGACY_CROSSOVER_LABELS,
            "alternate": VALID_ALTERNATE_LABELS,
        }
        rng = random.Random(SEED + 54800 + 1)
        order = [(arm, case) for arm in arms for case in CASES]
        rng.shuffle(order)
        seeds = {case: rng.randrange(1, 2**32) for case in CASES}

        def records():
            lines = []
            for arm, case in order:
                packet = np.zeros(48, dtype=FORMAT)
                packet["labels"] = arms[arm]
                encoded = base64.b64encode(packet.tobytes()).decode()
                lines.append(
                    json.dumps(
                        [
                            arm,
                            case,
                            seeds[case],
                            1,
                            None,
                            ["", 96, "ring", 0, 0],
                            encoded,
                        ]
                    )
                )
            return "\n".join(lines).encode()

        data = read_session(records(), "intel", 1, arms)
        np.testing.assert_array_equal(data["alternate", 10000][0][3][0], [-1, 1] * 8)
        arms["alternate"] = [label ^ 0xFFFF for label in VALID_ALTERNATE_LABELS]
        with self.assertRaises(AssertionError):
            read_session(records(), "intel", 1, arms)
