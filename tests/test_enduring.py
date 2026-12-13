"""Company grid: calendar maths, filing parsers, trailing figures, scoring. Offline."""
import unittest

from enduring import build, metrics as m, sources


def xbrl(facts, start="2023-04-01", end="2024-03-31", nature="Consolidated"):
    """A minimal results XBRL document: {element: {context: value}}."""
    body = ['<xbrli:xbrl xmlns:in-bse-fin="x">',
            '<in-bse-fin:DateOfStartOfReportingPeriod contextRef="FourD">%s</in-bse-fin:DateOfStartOfReportingPeriod>' % start,
            '<in-bse-fin:DateOfEndOfReportingPeriod contextRef="OneD">%s</in-bse-fin:DateOfEndOfReportingPeriod>' % end,
            '<in-bse-fin:NatureOfReportStandaloneConsolidated contextRef="OneD">%s</in-bse-fin:NatureOfReportStandaloneConsolidated>' % nature]
    for name, by_ctx in facts.items():
        for ctx, v in by_ctx.items():
            body.append('<in-bse-fin:%s contextRef="%s" unitRef="INR" decimals="-5">%s</in-bse-fin:%s>' % (name, ctx, v, name))
    body.append("</xbrli:xbrl>")
    return "\n".join(body).encode()


class Calendar(unittest.TestCase):
    def test_quarters_and_fiscal_years(self):
        self.assertEqual(m.qshift("2024-03-31", 1), "2024-06-30")
        self.assertEqual(m.qshift("2024-03-31", -4), "2023-03-31")
        self.assertEqual(m.qshift("2024-12-31", 1), "2025-03-31")
        self.assertEqual(m.quarter_end(m.d("2024-11-15")).isoformat(), "2024-12-31")
        self.assertEqual(m.fy_of(m.d("2024-03-31")), 2024)
        self.assertEqual(m.fy_of(m.d("2024-04-01")), 2025)

    def test_weekly_keeps_last_close_of_each_week(self):
        pts = [("2026-11-24", 1.0), ("2026-11-27", 2.0), ("2026-12-01", 3.0)]
        self.assertEqual(build._weekly(pts), [("2026-11-27", 2.0), ("2026-12-01", 3.0)])


class Chart(unittest.TestCase):
    def test_daily_restated_and_topped_up_with_newer_weekly_close(self):
        from datetime import date
        daily = [("2025-06-12", 9000.0), ("2025-06-13", 9100.0), ("2025-06-16", 920.0)]
        weekly = [("2025-06-13", 910.0), ("2025-06-20", 930.0)]
        out = build.chart_data(daily, weekly, [("2025-06-16", 10.0)], date(2025, 6, 21))
        self.assertEqual(out["daily"]["c"], [900.0, 910.0, 920.0, 930.0])
        self.assertEqual(out["daily"]["t"][0], (date(2025, 6, 12) - build.CHART_EPOCH).days)
        self.assertEqual(out["weekly"]["c"], [910.0, 930.0])


class Renames(unittest.TestCase):
    def test_prices_follow_a_symbol_across_renames(self):
        from enduring import store
        changes = [{"old": "LTI", "new": "LTIM", "date": "2022-12-05"},
                   {"old": "LTIM", "new": "LTM", "date": "2026-02-27"}]
        self.assertEqual(store.aliases("LTM", changes), [("LTIM", "2026-02-27"), ("LTI", "2022-12-05")])
        prices = {"LTI": [("2022-11-25", 1.0), ("2022-12-09", 9.0)], "LTIM": [("2022-12-09", 2.0)],
                  "LTM": [("2026-03-06", 3.0)]}
        self.assertEqual(build.history("LTM", prices, changes),
                         [("2022-11-25", 1.0), ("2022-12-09", 2.0), ("2026-03-06", 3.0)])


class Actions(unittest.TestCase):
    def test_bonus_and_split_in_one_subject_multiply(self):
        f = sources.action_factor("Bonus 1:1/Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share")
        self.assertEqual(f, 10.0)
        self.assertEqual(sources.action_factor("Bonus 4:1; Face Value Split (Sub-Division) - From Rs 2/- Per Share To Re 1/- Per Share"), 10.0)
        self.assertIsNone(sources.action_factor("Dividend - Rs 5 Per Share"))

    def test_prices_before_ex_date_are_restated(self):
        adj = m.adjust_prices([("2025-06-13", 9000.0), ("2025-06-20", 920.0)], [("2025-06-16", 10.0)])
        self.assertEqual(adj, [("2025-06-13", 900.0), ("2025-06-20", 920.0)])


class Parsers(unittest.TestCase):
    def test_xbrl_amounts_contexts_and_placeholders(self):
        body = xbrl({
            "RevenueFromOperations": {"OneD": "124940000000", "FourD": "510840000000"},
            "ProfitOrLossAttributableToOwnersOfParent": {"OneD": "0", "FourD": "0"},  # placeholder
            "ProfitLossForPeriod": {"OneD": "7710000000", "FourD": "34960000000"},
            "ProfitBeforeTax": {"OneD": "9910000000", "FourD": "46220000000"},
            "FinanceCosts": {"OneD": "2010000000", "FourD": "6190000000"},
            "Equity": {"OneI": "94000000000"},
            "EquityAttributableToOwnersOfParent": {"OneI": "93930000000"},
            "BorrowingsNoncurrent": {"OneI": "33020000000"},
            "BorrowingsCurrent": {"OneI": "45360000000"},
            "ReserveExcludingRevaluationReserves": {"FourD": "93040000000"},
            "PaidUpValueOfEquityShareCapital": {"OneD": "887800000", "FourD": "887800000"},
            "FaceValueOfEquityShareCapital": {"OneD": "1"},
        })
        out = sources.parse_xbrl(body)
        self.assertAlmostEqual(out["q_revenue"], 12494.0)
        self.assertAlmostEqual(out["y_revenue"], 51084.0)
        self.assertAlmostEqual(out["q_pat"], 771.0)          # zero placeholder skipped
        self.assertAlmostEqual(out["equity"], 9400.0)
        self.assertAlmostEqual(out["equity_owners"], 9393.0)
        self.assertAlmostEqual(out["borrowings"], 7838.0)
        self.assertAlmostEqual(out["reserves"], 9304.0)
        self.assertEqual(out["ytd_months"], 12)
        self.assertEqual(out["basis"], "C")
        self.assertAlmostEqual(out["q_eps"], 771.0 / 88.78)   # no EPS filed: profit / shares
        self.assertEqual(out["fin"], 0)

    def test_standalone_prefers_profit_for_period(self):
        body = xbrl({"RevenueFromOperations": {"OneD": "1"},
                     "ProfitOrLossAttributableToOwnersOfParent": {"OneD": "-50000000"},
                     "ProfitLossForPeriod": {"OneD": "2400000000"}}, nature="Standalone")
        out = sources.parse_xbrl(body)
        self.assertAlmostEqual(out["q_pat"], 240.0)
        self.assertEqual(out["basis"], "S")

    def test_bank_uses_total_income(self):
        body = xbrl({"Income": {"OneD": "1243913500000"}, "InterestEarned": {"OneD": "794336100000"},
                     "ProfitLossForThePeriod": {"OneD": "176223800000"}})
        out = sources.parse_xbrl(body)
        self.assertAlmostEqual(out["q_revenue"], 124391.35)
        self.assertEqual(out["fin"], 1)

    def test_old_format_is_in_lakh(self):
        out = sources.parse_old({"resultsData2": {
            "re_net_sale": "246073", "re_net_profit": "44915", "re_con_pro_loss": "0",
            "re_pro_loss_bef_tax": "68970", "re_pdup": "10998", "re_face_val": "2", "re_basic_eps": "0"}})
        self.assertAlmostEqual(out["revenue"], 2460.73)
        self.assertAlmostEqual(out["pat"], 449.15)
        self.assertAlmostEqual(out["eps"], 449.15 / (109.98 / 2))

    def test_url_date(self):
        self.assertEqual(sources._url_day("x/INTEGRATED_FILING_INDAS_1674093_27052026053820_WEB.xml").isoformat(), "2026-05-27")


def filing(q, basis="C", filed=None, **vals):
    row = {"period_end": q, "basis": basis, "filed": filed or q, "src": "xbrl", "url": q + basis}
    row.update(vals)
    return row


class Trailing(unittest.TestCase):
    def quarters(self, start_year, revenues, eps=None, **extra):
        """Quarterly filings from Jun of start_year: revenue (and EPS) per quarter."""
        rows, q = [], "%d-06-30" % start_year
        for i, rev in enumerate(revenues):
            vals = {"q_revenue": rev, "ytd_months": [3, 6, 9, 12][i % 4]}
            if eps:
                vals["q_eps"] = eps[i]
            vals.update(extra.get(q, {}))
            rows.append(filing(q, **vals))
            q = m.qshift(q, 1)
        return rows

    def test_ttm_sums_four_quarters_and_growth(self):
        recs = m.merge_filings(self.quarters(2022, [10, 10, 10, 10, 12, 12, 12, 12]), [])["C"]
        self.assertEqual(m.ttm(recs, "2023-03-31", "revenue"), 40)
        self.assertEqual(m.ttm(recs, "2024-03-31", "revenue"), 48)
        self.assertAlmostEqual(m.growth(48, 40), 20.0)

    def test_full_year_figure_wins_at_year_end(self):
        rows = self.quarters(2022, [10, 10, 10, 10], **{"2023-03-31": {"y_revenue": 41.5}})
        recs = m.merge_filings(rows, [])["C"]
        self.assertEqual(m.ttm(recs, "2023-03-31", "revenue"), 41.5)

    def test_quarter_derived_from_year_to_date(self):
        rows = [filing("2023-06-30", y_revenue=10, ytd_months=3),
                filing("2023-09-30", y_revenue=21, ytd_months=6)]
        recs = m.merge_filings(rows, [])["C"]
        self.assertEqual(recs["2023-09-30"]["Q_revenue"], 11)

    def test_unlisted_quarter_rebuilt_from_next_year_to_date(self):
        rows = [filing("2023-06-30", q_revenue=10.0, y_revenue=10.0, ytd_months=3),
                filing("2023-12-31", q_revenue=12.0, y_revenue=33.0, ytd_months=9)]
        recs = m.merge_filings(rows, [])["C"]
        self.assertTrue(recs["2023-09-30"]["derived"])
        self.assertEqual(recs["2023-09-30"]["Q_revenue"], 11.0)

    def test_consolidated_eps_out_of_line_with_standalone_is_restated(self):
        rows = [filing("2023-12-31", "C", q_pat=3206.8, q_eps=102.0), filing("2024-06-30", "C", q_pat=3759.7, q_eps=119.58),
                filing("2023-03-31", "C", q_pat=2671.3, q_eps=88.41),
                filing("2024-03-31", "C", q_pat=3952.3, q_eps=251.42, ytd_months=12),
                filing("2024-03-31", "S", q_pat=3877.8, q_eps=123.34, ytd_months=12)]
        c = m.merge_filings(rows, [])["C"]["2024-03-31"]
        self.assertAlmostEqual(c["Q_eps"], 123.34 * 3952.3 / 3877.8)

    def test_correct_consolidated_eps_is_left_alone_when_standalone_is_wrong(self):
        rows = [filing("2016-06-30", "C", q_pat=121.48, q_eps=1.36), filing("2016-12-31", "C", q_pat=232.51, q_eps=2.62),
                filing("2016-09-30", "C", q_pat=166.14, q_eps=1.87), filing("2016-09-30", "S", q_pat=180.0, q_eps=1.0)]
        self.assertEqual(m.merge_filings(rows, [])["C"]["2016-09-30"]["Q_eps"], 1.87)

    def test_eps_filed_100x_too_large_is_recomputed(self):
        rows = [filing(q, q_pat=300.0, q_eps=e) for q, e in
                (("2016-09-30", 3.1), ("2016-12-31", 3.0), ("2017-03-31", 310.0), ("2017-06-30", 3.2))]
        recs = m.merge_filings(rows, [])["C"]
        self.assertAlmostEqual(recs["2017-03-31"]["Q_eps"], 3.1, delta=0.05)   # neighbours' share count

    def test_copied_ytd_eps_is_dropped_but_revenue_kept(self):
        rows = [filing("2023-03-31", q_revenue=100.0, y_revenue=400.0, q_eps=14.12, y_eps=14.12, ytd_months=12)]
        r = m.merge_filings(rows, [])["C"]["2023-03-31"]
        self.assertIsNone(r.get("y_eps"))
        self.assertEqual(r["y_revenue"], 400.0)

    def test_eps_restated_for_splits_after_filing(self):
        rows = [filing("2025-03-31", filed="2025-04-30", q_eps=50.0),
                filing("2025-06-30", filed="2025-07-30", q_eps=5.5)]
        recs = m.merge_filings(rows, [("2025-06-16", 10.0)])["C"]
        self.assertAlmostEqual(recs["2025-03-31"]["q_eps"], 5.0)   # filed before the split
        self.assertAlmostEqual(recs["2025-06-30"]["q_eps"], 5.5)   # already on the new count

    def test_roce_with_balance_sheet_roe_without(self):
        rows = []
        for i, q in enumerate(["2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31"]):
            vals = {"q_pbt": 30.0, "q_fin": 5.0, "q_pat": 22.0, "ytd_months": 3 * (i + 1)}
            if q == "2024-03-31":
                vals.update(equity=400.0, equity_owners=400.0, borrowings=100.0)
            rows.append(filing(q, **vals))
        recs = m.merge_filings(rows, [])["C"]
        roc, kind = m.return_on_capital(recs, "2024-03-31", fin=False)
        self.assertEqual(kind, "ROCE")
        self.assertAlmostEqual(roc, 140.0 / 500.0 * 100)
        roe, kind = m.return_on_capital(recs, "2024-03-31", fin=True)
        self.assertEqual(kind, "RoE")
        self.assertAlmostEqual(roe, 88.0 / 400.0 * 100)

    def test_roe_from_annual_net_worth_when_no_balance_sheet(self):
        rows = [filing(q, q_pat=25.0, ytd_months=3 * (i + 1)) for i, q in
                enumerate(["2018-06-30", "2018-09-30", "2018-12-31"])]
        rows.append(filing("2019-03-31", q_pat=25.0, ytd_months=12, reserves=390.0, paid_up=10.0))
        rows.append(filing("2018-03-31", ytd_months=12, reserves=290.0, paid_up=10.0))
        recs = m.merge_filings(rows, [])["C"]
        roe, kind = m.return_on_capital(recs, "2019-03-31", fin=False)
        self.assertEqual(kind, "RoE")
        self.assertAlmostEqual(roe, 100.0 / 350.0 * 100)  # average of 300 and 400

    def test_consolidated_preferred_per_metric(self):
        by = {"C": {"2024-03-31": {"rev_g": None, "roc": 20.0, "filed": "x"}},
              "S": {"2024-03-31": {"rev_g": 15.0, "roc": 18.0, "filed": "y"}}}
        q = m.combine(by)["2024-03-31"]
        self.assertEqual((q["roc"], q["basis"]["roc"]), (20.0, "C"))
        self.assertEqual((q["rev_g"], q["basis"]["rev_g"]), (15.0, "S"))


class GdpAndPrices(unittest.TestCase):
    def test_gdp_blends_fiscal_years_by_quarter(self):
        gdp = {2024: 10.0, 2025: 8.0}
        self.assertEqual(m.gdp_for_ttm("2025-03-31", gdp), (8.0, ""))
        self.assertAlmostEqual(m.gdp_for_ttm("2024-09-30", gdp)[0], 9.0)
        g, note = m.gdp_for_ttm("2025-06-30", gdp)  # FY2026 not published yet
        self.assertAlmostEqual(g, 8.0)
        self.assertIn("FY2026", note)

    def test_drawdown_and_relative_return(self):
        pts = [("2024-01-05", 100.0), ("2024-06-07", 150.0), ("2025-01-03", 90.0)]
        bench = {"2024-01-05": 1000.0, "2025-01-03": 1100.0}
        w = m.price_series(pts, bench)
        self.assertAlmostEqual(w[2]["dd"], -40.0)
        self.assertAlmostEqual(w[2]["rel"], -10.0 - 10.0)

    def test_pe_uses_only_eps_filed_by_then(self):
        weeks = [{"d": "2024-05-03", "close": 100.0}, {"d": "2024-05-10", "close": 100.0}]
        events = [("2024-02-01", "2023-12-31", "C", 4.0), ("2024-05-08", "2024-03-31", "C", 5.0)]
        m.pe_series(weeks, events)
        self.assertEqual([w["pe"] for w in weeks], [25.0, 20.0])


class Scoring(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(m.level(m.score("roc", 15.0)), 1)       # exactly at the hurdle clears it
        self.assertEqual(m.level(m.score("roc", 30.0)), 4)
        self.assertEqual(m.level(m.score("roc", 14.0)), -1)
        self.assertEqual(m.level(m.score("rev", -20.0)), -4)
        self.assertIsNone(m.level(m.score("eps", None)))

    def test_crisis_cell_without_deep_fall_is_neutral(self):
        self.assertEqual(m.cell_level("dd", -9.6, 33.0), 0)
        self.assertEqual(m.cell_level("dd", -45.0, None), 0)
        self.assertEqual(m.cell_level("dd", -45.0, 22.0), 3)
        self.assertLess(m.cell_level("dd", -61.0, 9.0), 0)

    def test_crisis(self):
        self.assertEqual(m.score("dd", -10.0, 30.0), 0.0)        # no crisis: neutral
        self.assertGreater(m.score("dd", -45.0, 22.0), 0)        # deep fall, returns intact
        self.assertLess(m.score("dd", -45.0, 9.0), 0)            # deep fall, returns broken

    def test_valuation_is_relative_to_own_median(self):
        self.assertEqual(m.level(m.score("val", 0.5)), 4)        # half its usual P/E
        self.assertEqual(m.level(m.score("val", 2.0)), -4)


if __name__ == "__main__":
    unittest.main()
