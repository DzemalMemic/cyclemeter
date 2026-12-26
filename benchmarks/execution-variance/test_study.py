import unittest
from experiment import decode, summarize
from residual import estimate


class ProcessTests(unittest.TestCase):
    def test_real_order_scale_and_coverage(self):
        order = "ABBABAABBAABABBA"
        counts = " ".join("10000" if k == "A" else "10001" for k in order)
        line = f"{order} {counts} 0.01"
        missing = f"{order} " + "0 " * 16 + "unavailable"
        for n in (48, 192):
            limit = n - n // 10
            raw = "\n".join([line] * limit + [missing] * (n - limit))
            self.assertAlmostEqual(decode("adjacent", raw, n == 192), 0.01)
            self.assertAlmostEqual(estimate(raw), 0.01)
            self.assertIsNone(
                decode("adjacent", raw.replace(line, missing, 1), n == 192)
            )

    def test_ties_and_insufficient_coverage(self):
        self.assertEqual(summarize([(1, 0.0)] * 25, 10001)["status"], "INCONCLUSIVE")
        self.assertEqual(
            summarize([(1, 0.01)] * 25 + [(1, None)] * 3, 10001)["status"],
            "INCONCLUSIVE",
        )
