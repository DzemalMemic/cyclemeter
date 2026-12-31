"""Regression checks for the 18-second capture reader."""

from pathlib import Path
import tempfile
import unittest

from summarize import verify


class SummaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "case.txt"
        self.lines = [f"{i} 1 100 101 300 300 60 65" for i in range(1, 37)]

    def read(self, lines):
        self.path.write_text("\n".join(lines))
        return verify(("branch", 1), self.path, {})

    def test_one_rejected_quartet_and_one_expensive_block_are_both_visible(self):
        self.lines[8] = "9 1 100 201 300 300 60 65"
        row, blocks = self.read([*self.lines, "done 37 1 18.002"])
        self.assertEqual(row["rejected"], 1)
        self.assertEqual(blocks[8]["cycles_b"], 201)
        self.assertAlmostEqual(row["cycles_change_pct"], 100 * 136 / 3600)

    def test_missing_short_or_unaccounted_windows_cannot_pass(self):
        for closing in ("done 36 0 17.9", "done 37 0 18", "done 36 0 nan"):
            with self.assertRaises(ValueError):
                self.read([*self.lines, closing])
        with self.assertRaises(ValueError):
            self.read([*self.lines[:-1], "done 35 0 18.1"])

    def test_thin_tail_preserves_time_but_does_not_support_decision(self):
        self.path.write_text("overhead 819300 819300 18 110 190 444 100 305\n")
        row, _ = verify(("full", 0), self.path, {})
        self.assertEqual(row["tail_status"], "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
