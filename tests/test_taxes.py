"""Tax map: the tidy CSVs in data/tax/ hold together, and the page arithmetic is right. Offline.

These read the committed CSVs, so they also catch a bad re-extraction before it reaches the page.
"""
import csv
import unittest
from collections import defaultdict

from taxes import build, config
from taxes.extract import _split_sector


def rows(name):
    with open(config.DATA / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def f(v):
    return float(v) if v not in (None, "") else None


class Collections(unittest.TestCase):
    def test_heads_add_up_and_refunds_bridge_gross_to_net(self):
        for r in rows("collections_ytd.csv"):
            what = "%s %s" % (r["as_of"], r["side"])
            for kind in ("gross", "refund", "net"):
                parts = [f(r["%s_%s" % (c, kind)]) for c in ("ct", "nct", "stt", "ot")]
                total = f(r["total_" + kind])
                if total is None or None in parts:
                    continue
                self.assertLessEqual(abs(sum(parts) - total), 3, "%s %s" % (what, kind))
            for c in ("ct", "nct", "stt", "ot", "total"):
                g, rf, n = (f(r["%s_%s" % (c, k)]) for k in ("gross", "refund", "net"))
                if None not in (g, rf, n):
                    self.assertLessEqual(abs(g - rf - n), 3, "%s %s" % (what, c))

    def test_annual_parts_add_up(self):
        for r in rows("collections_annual.csv"):
            parts = sum(f(r[k]) or 0 for k in ("corporate", "non_corporate", "other"))
            self.assertLessEqual(abs(parts - f(r["total"])), 3, r["fy"])

    def test_annual_years_run_without_gaps(self):
        fys = [int(r["fy"][:4]) for r in rows("collections_annual.csv")]
        self.assertEqual(fys, list(range(fys[0], fys[0] + len(fys))))

    def test_budget_direct_taxes_is_corporation_tax_plus_taxes_on_income(self):
        by = defaultdict(dict)
        for r in rows("budget.csv"):
            by[(r["fy"], r["kind"])][r["item"]] = f(r["crore"])
        checked = 0
        for key, items in by.items():
            if "direct_taxes" in items:
                self.assertAlmostEqual(items["direct_taxes"], items["corporation_tax"] + items["taxes_on_income"], 1, key)
                checked += 1
        self.assertGreater(checked, 0)


class Companies(unittest.TestCase):
    def test_rate_is_tax_over_profit(self):
        for r in rows("companies_sectors.csv"):
            pbt, tax = f(r["pbt"]), f(r["tax"])
            if pbt:
                self.assertAlmostEqual(f(r["etr_pct"]), tax / pbt * 100, delta=0.01, msg="%s row %s" % (r["fy"], r["sno"]))

    def test_industry_rows_sum_to_the_headline_profit(self):
        pbt = defaultdict(float)
        for r in rows("companies_sectors.csv"):
            pbt[r["fy"]] += f(r["pbt"])
        summary = {r["fy"]: f(r["profit_pbt"]) for r in rows("companies_summary.csv")}
        for fy, total in pbt.items():
            # FY 2021-22's statement prints no total row; its rows miss the text's figure by 0.13%
            self.assertLess(abs(total / summary[fy] - 1), 0.002, fy)

    def test_size_bands_cover_all_profits(self):
        share = defaultdict(float)
        for r in rows("companies_by_size.csv"):
            if r["band"] != "all":  # loss and nil bands print no profit share in some editions
                share[r["fy"]] += f(r["share_pbt"]) or 0
        for fy, s in share.items():
            self.assertAlmostEqual(s, 100, delta=0.2, msg=fy)

    def test_sector_split_reads_interleaved_columns(self):
        self.assertEqual(_split_sector("Agriculture, Animal Agricultural and animal Husbandry and Forestry husbandry services"),
                         ("Agriculture & allied", "Agricultural and animal husbandry services"))


class Sources(unittest.TestCase):
    def test_every_row_names_a_listed_file(self):
        ids = {r["id"] for r in rows("sources.csv")}
        for name in ("collections_ytd.csv", "collections_annual.csv", "budget.csv", "companies_sectors.csv",
                     "companies_by_size.csv", "companies_summary.csv", "direct_indirect.csv", "gdp.csv",
                     "states.csv", "returns.csv", "itr_ranges.csv"):
            used = {r["source"] for r in rows(name)}
            self.assertFalse(used - ids, "%s cites %s" % (name, sorted(used - ids)))


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annual = rows("collections_annual.csv")
        cls.ytd = build.year_so_far(rows("collections_ytd.csv"), rows("budget.csv"), annual)
        cls.filers = build.filers(rows("itr_ranges.csv"), rows("returns.csv"))
        cls.companies = build.companies(rows("companies_summary.csv"), rows("companies_by_size.csv"),
                                        rows("companies_sectors.csv"))

    def test_pace_and_needed_growth(self):
        for l in self.ytd["lines"]:
            implied = l["last_year"] * l["ytd"] / l["ytd_prior"]
            self.assertLess(abs(l["implied"] - implied), 1, l["key"])
            rest = (l["budget"] - l["ytd"]) / (l["last_year"] - l["ytd_prior"]) * 100 - 100
            self.assertAlmostEqual(l["needed_growth"], rest, delta=0.06, msg=l["key"])
            self.assertAlmostEqual(l["growth"], (l["ytd"] / l["ytd_prior"] - 1) * 100, delta=0.06, msg=l["key"])

    def test_total_is_corporate_plus_personal(self):
        # the collections total also carries "other direct taxes" (wealth tax arrears and the like): a few crore
        by = {l["key"]: l for l in self.ytd["lines"]}
        for k in ("ytd", "ytd_prior", "budget"):
            rest = by["total"][k] - by["corporate"][k] - by["personal"][k]
            self.assertLess(abs(rest), 0.001 * by["total"][k], k)

    def test_filer_groups_add_up_to_the_year(self):
        for status, years in self.filers["by"].items():
            for ay, d in years.items():
                what = "%s %s" % (status, ay)
                self.assertEqual(sum(g["returns"] for g in d["groups"]), d["returns"], what)
                self.assertEqual(sum(g["returns"] for g in d["tax_groups"]), d["returns"], what)
                self.assertLessEqual(abs(sum(g["income"] for g in d["groups"]) - d["income"]), 1, what)
                self.assertLessEqual(abs(sum(g["tax"] for g in d["tax_groups"]) - d["tax"]), 1, what)
                self.assertLessEqual(d["over_1cr"], d["over_50l"], what)

    def test_sector_shares_add_to_100(self):
        for fy in self.companies["years"]:
            s = sum(r["years"][fy]["share"] for r in self.companies["sectors"] if fy in r["years"])
            self.assertAlmostEqual(s, 100, delta=0.1, msg=fy)


if __name__ == "__main__":
    unittest.main()
