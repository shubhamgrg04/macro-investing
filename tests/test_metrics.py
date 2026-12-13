import unittest

from pipeline import metrics
from pipeline.sources import _action_factor


class Returns(unittest.TestCase):
    def test_calendar_lookback(self):
        dates = ["2026-01-30", "2026-02-27", "2026-03-02", "2026-03-27", "2026-03-30"]
        values = [100.0, 110.0, 111.0, 120.0, 121.0]
        r = metrics.returns(dates, values)
        self.assertAlmostEqual(r["1D"], (121 / 120 - 1) * 100)
        # one month before 30 Mar is 28 Feb, a Saturday: use the close of 27 Feb
        self.assertAlmostEqual(r["1M"], (121 / 110 - 1) * 100)
        self.assertIsNone(r["YTD"])  # no close on or before 31 Dec in this history

    def test_period_longer_than_history_is_none(self):
        r = metrics.returns(["2026-03-27", "2026-03-30"], [1.0, 2.0])
        self.assertIsNone(r["1Y"])
        self.assertIsNone(r["1M"])


class Adjustment(unittest.TestCase):
    def test_split_restates_earlier_prices(self):
        # 1:1 bonus on the third day: the raw price halves, the adjusted series does not
        adj = metrics.adjusted_closes([100.0, 102.0, 52.0, 53.0], [1, 1, 2.0, 1])
        self.assertEqual(adj, [50.0, 51.0, 52.0, 53.0])

    def test_factor_parsing(self):
        self.assertEqual(_action_factor("Bonus 1:1"), 2.0)
        self.assertEqual(_action_factor("Bonus 1:2"), 1.5)
        self.assertEqual(_action_factor("Bonus 2:1"), 3.0)
        self.assertEqual(_action_factor(
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share"), 5.0)
        self.assertEqual(_action_factor(
            "Face Value Split (Sub-Division) - From Rs 5/- Per Share To Re 1/- Per Share"), 5.0)
        self.assertIsNone(_action_factor("Dividend - Rs 65 Per Sh"))
        self.assertIsNone(_action_factor("Scheme Of Arrangement - Bonus Ncrps 4:1"))


class Valuation(unittest.TestCase):
    def test_percentile_of_latest(self):
        v = metrics.valuation([float(x) for x in range(1, 101)])
        self.assertEqual(v["cur"], 100.0)
        self.assertEqual(v["pct"], 100.0)
        self.assertAlmostEqual(v["med"], 50.5)

    def test_ignores_missing_and_negative(self):
        v = metrics.valuation([None, -5.0, 10.0, 20.0, 15.0])
        self.assertEqual(v["n"], 3)
        self.assertAlmostEqual(v["pct"], 200 / 3)
        self.assertIsNone(metrics.valuation([10.0, None]))


class Trend(unittest.TestCase):
    def test_states(self):
        self.assertEqual(metrics.trend([float(i) for i in range(1, 301)])["state"], "up")
        self.assertEqual(metrics.trend([float(i) for i in range(300, 0, -1)])["state"], "down")
        self.assertIsNone(metrics.trend([1.0] * 50)["state"])

    def test_rotation_of_benchmark_against_itself_is_neutral(self):
        s = [100.0 + i for i in range(200)]
        self.assertEqual(metrics.rotation(s, s)[-1], [100.0, 100.0])
        self.assertIsNone(metrics.rotation(s[:50], s[:50]))

    def test_rsi_bounds(self):
        self.assertEqual(metrics.rsi([float(i) for i in range(40)]), 100.0)
        self.assertLess(metrics.rsi([float(i) for i in range(40, 0, -1)]), 1.0)


if __name__ == "__main__":
    unittest.main()


class Earnings(unittest.TestCase):
    def test_price_change_splits_into_earnings_and_rerating(self):
        dates = ["2025-03-30", "2026-03-30"]
        closes, pes = [100.0, 132.0], [20.0, 22.0]
        eps = metrics.implied_eps(closes, pes)
        self.assertEqual(eps, [5.0, 6.0])
        px, e = metrics.ratio_over(dates, closes, 365), metrics.ratio_over(dates, eps, 365)
        self.assertAlmostEqual(e, 1.2)
        self.assertAlmostEqual(px / e, 1.1)  # the P/E went from 20 to 22

    def test_missing_or_negative_pe_gives_no_earnings(self):
        self.assertEqual(metrics.implied_eps([10.0, 10.0, 10.0], [None, -4.0, 5.0]), [None, None, 2.0])
        self.assertIsNone(metrics.ratio_over(["2025-03-30", "2026-03-30"], [None, 2.0], 365))
        self.assertIsNone(metrics.ratio_over(["2026-03-27", "2026-03-30"], [1.0, 2.0], 365))
