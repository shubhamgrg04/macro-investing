"""Build site/tax/data/tax.json from the tidy CSVs in data/tax/.

    python3 -m taxes.build

Standard library only. Every figure on the page is either a number from a government
table (carried with the id of the file it came from) or arithmetic on such numbers that
is done here, in one place, so it can be checked.
"""
import csv
import json
import re
from collections import defaultdict
from datetime import date, datetime, timezone

from . import config


def rows(name):
    with open(str(config.DATA / name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def f(v):
    return float(v) if v not in (None, "") else None


def r1(v, d=1):
    return None if v is None else round(v, d)


def growth(a, b):
    return None if a is None or not b else (a / b - 1) * 100


def fy_start(fy):
    return date(int(fy[:4]), 4, 1)


# --- the year so far ------------------------------------------------------------------

def _personal(r):
    """Taxes on income other than companies, with securities transaction tax: the
    budget's "Taxes on Income" line and the time series' "non-corporate" both include it."""
    return None if r["nct_net"] == "" else f(r["nct_net"]) + (f(r["stt_net"]) or 0)


def year_so_far(ytd, budget, annual):
    fys = sorted({r["fy"] for r in ytd})
    fy = fys[-1]
    prev = fys[-2]
    own = [r for r in ytd if r["fy"] == fy and r["side"] == "current"]
    table = max(r["table_date"] for r in own)
    cur = next(r for r in own if r["table_date"] == table)
    pri = next(r for r in ytd if r["table_date"] == table and r["side"] == "prior")
    last = next(a for a in annual if a["fy"] == prev)

    def be(item, kind="be", year=fy):
        return next(f(b["crore"]) for b in budget if b["item"] == item and b["fy"] == year and b["kind"] == kind)

    lines = []
    for key, name, now, then, full, target in (
            ("corporate", "Corporation tax", f(cur["ct_net"]), f(pri["ct_net"]), f(last["corporate"]),
             be("corporation_tax")),
            ("personal", "Income tax and STT", _personal(cur), _personal(pri), f(last["non_corporate"]),
             be("taxes_on_income")),
            ("total", "All direct taxes", f(cur["total_net"]), f(pri["total_net"]), f(last["total"]),
             be("direct_taxes"))):
        g = growth(now, then)
        implied = full * now / then           # last year's total, grown at this year's pace so far
        need = growth(target - now, full - then)  # growth the rest of the year needs to meet the budget
        lines.append({"key": key, "name": name, "ytd": r1(now, 0), "ytd_prior": r1(then, 0), "growth": r1(g),
                      "last_year": r1(full, 0), "budget": target, "share_of_budget": r1(now / target * 100),
                      "prior_share": r1(then / full * 100), "implied": r1(implied, 0),
                      "implied_vs_budget": r1(growth(implied, target)), "needed_growth": r1(need),
                      "budget_growth": r1(growth(target, full))})

    heads = {}
    for key, col in (("ct", "ct"), ("nct", "nct"), ("stt", "stt"), ("total", "total")):
        heads[key] = {m: {"now": f(cur["%s_%s" % (col, m)]), "then": f(pri["%s_%s" % (col, m)]),
                          "growth": r1(growth(f(cur["%s_%s" % (col, m)]), f(pri["%s_%s" % (col, m)])))}
                      for m in ("gross", "refund", "net")}

    # cumulative net collections through each year: each year's own tables, plus the
    # following year's restatement where the year's own table is missing
    paths = []
    for y in fys[-3:]:
        pts = {}
        for r in sorted(ytd, key=lambda r: r["side"] != "current"):
            if r["fy"] != y or r["total_net"] == "":
                continue
            d = date.fromisoformat(r["as_of"])
            if any(abs((d - date.fromisoformat(k)).days) <= 5 for k in pts):
                continue
            pts[r["as_of"]] = r
        paths.append({"fy": y, "points": [
            {"date": k, "day": (date.fromisoformat(k) - fy_start(y)).days,
             "total": f(r["total_net"]), "corporate": f(r["ct_net"]), "personal": _personal(r), "source": r["source"]}
            for k, r in sorted(pts.items())]})

    # growth on a year earlier at each release, from the same table so both sides are on one basis
    by_date = defaultdict(dict)
    for r in ytd:
        by_date[r["table_date"]][r["side"]] = r
    track = []
    for t, sides in sorted(by_date.items()):
        c, p = sides.get("current"), sides.get("prior")
        if not c or not p:
            continue
        # one reproduced table gives last year's total but not its parts: use that year's own table
        twin = next((r for r in ytd if r["fy"] == p["fy"] and r["side"] == "current" and r["ct_net"] != ""
                     and abs((date.fromisoformat(r["as_of"]) - date.fromisoformat(p["as_of"])).days) <= 3), None)
        pp = p if p["ct_net"] != "" else twin
        track.append({"date": t, "fy": c["fy"],
                      "corporate": r1(growth(f(c["ct_net"]), f(pp["ct_net"]) if pp else None)),
                      "personal": r1(growth(_personal(c), _personal(pp) if pp else None)),
                      "total": r1(growth(f(c["total_net"]), f(p["total_net"]))),
                      "refunds": r1(growth(f(c["total_refund"]), f(p["total_refund"]))),
                      "source": c["source"]})

    budget_years = {}
    for b in budget:
        budget_years.setdefault(b["item"], {})["%s %s" % (b["kind"], b["fy"])] = f(b["crore"])

    return {"fy": fy, "prev": prev, "asOf": cur["as_of"], "source": cur["source"],
            "prior_source": pri["source"], "lines": lines, "heads": heads, "paths": paths,
            "track": track, "budget": budget_years, "budget_source": budget[0]["source"]}


def advance_tax(ytd):
    """Advance tax is paid on the current year's expected income in four instalments
    (15, 45, 75 and 100 per cent by 15 June, September, December and March)."""
    out = []
    tables = sorted({r["table_date"] for r in ytd if r["adv_total"]})
    for t in tables:
        c = next((r for r in ytd if r["table_date"] == t and r["side"] == "current" and r["adv_total"]), None)
        p = next((r for r in ytd if r["table_date"] == t and r["side"] == "prior" and r["adv_total"]), None)
        if not c:
            continue
        month = int(c["as_of"][5:7])
        out.append({"date": c["as_of"], "fy": c["fy"],
                    "instalment": {6: "June", 9: "September", 12: "December", 3: "March"}[month],
                    "corporate": f(c["adv_ct"]), "personal": f(c["adv_nct"]), "total": f(c["adv_total"]),
                    "corporate_prior": f(p["adv_ct"]) if p else None, "personal_prior": f(p["adv_nct"]) if p else None,
                    "corporate_growth": r1(growth(f(c["adv_ct"]), f(p["adv_ct"]))) if p else None,
                    "personal_growth": r1(growth(f(c["adv_nct"]), f(p["adv_nct"]))) if p else None,
                    "total_growth": r1(growth(f(c["adv_total"]), f(p["adv_total"]))) if p else None,
                    "source": c["source"]})
    return out


# --- the long run -------------------------------------------------------------------

def long_run(annual, gdp, mix):
    series = [{"fy": a["fy"], "corporate": f(a["corporate"]), "personal": f(a["non_corporate"]),
               "other": f(a["other"]), "total": f(a["total"]), "status": a["status"], "source": a["source"]}
              for a in annual]
    ratio = [{"fy": g["fy"], "ratio": f(g["ratio_pct"]), "buoyancy": f(g["buoyancy"]),
              "gdp_growth": f(g["gdp_growth_pct"]), "tax_growth": f(g["tax_growth_pct"]), "source": g["source"]}
             for g in gdp]
    share = [{"fy": m["fy"], "direct": f(m["direct"]), "indirect": f(m["indirect"]),
              "direct_share": r1(f(m["direct"]) / f(m["total"]) * 100), "source": m["source"]} for m in mix]
    return {"series": series, "gdp": ratio, "direct_share": share}


# --- companies ------------------------------------------------------------------------

def _norm(s):
    return re.sub(r"[^a-z]+", " ", s.lower()).strip()


def companies(summary, by_size, sectors):
    years = sorted({r["fy"] for r in sectors})
    agg = defaultdict(lambda: defaultdict(lambda: {"pbt": 0.0, "tax": 0.0, "companies": 0}))
    for r in sectors:
        a = agg[r["sector"]][r["fy"]]
        a["pbt"] += f(r["pbt"])
        a["tax"] += f(r["tax"])
        a["companies"] += int(f(r["companies"]))
    totals = {y: sum(agg[s][y]["pbt"] for s in agg if y in agg[s]) for y in years}
    sector_rows = []
    for s, by in agg.items():
        sector_rows.append({"sector": s, "years": {y: {"pbt": r1(v["pbt"], 0), "tax": r1(v["tax"], 0),
                                                         "companies": v["companies"],
                                                         "share": r1(v["pbt"] / totals[y] * 100, 2),
                                                         "etr": r1(v["tax"] / v["pbt"] * 100) if v["pbt"] else None}
                                                     for y, v in by.items()}})
    sector_rows.sort(key=lambda s: -s["years"].get(years[-1], {"pbt": 0})["pbt"])

    # the industry lines under each sector; a line's growth is shown only where the
    # previous edition used the same wording
    lines = []
    prev_index = {}
    for y in years:
        here = {}
        for r in sectors:
            if r["fy"] != y:
                continue
            key = (r["sector"], _norm(r["subsector"]))
            catch_all = key[1] in ("", "all", "others", "all others") or key[1].startswith("others ")
            before = None if catch_all else prev_index.get(key)
            lines.append({"fy": y, "sector": r["sector"], "line": r["subsector"] or r["sector"],
                          "companies": int(f(r["companies"])), "pbt": f(r["pbt"]), "tax": f(r["tax"]),
                          "etr": f(r["etr_pct"]), "prev_fy": before[0] if before else None,
                          "prev_pbt": before[1] if before else None, "source": r["source"], "page": int(r["page"])})
            here[key] = (y, here.get(key, (y, 0))[1] + f(r["pbt"]))
        prev_index = here

    size = defaultdict(list)
    for r in by_size:
        size[r["fy"]].append({k: (f(r[k]) if k not in ("fy", "band", "source") else r[k])
                              for k in ("band", "companies", "share_pbt", "share_tax", "ti_to_pbt", "etr", "source")})
    summ = [{"fy": r["fy"], "profit_companies": f(r["profit_companies"]), "profit_pbt": f(r["profit_pbt"]),
             "loss_companies": f(r["loss_companies"]), "losses": f(r["losses"]), "nil_companies": f(r["nil_companies"]),
             "companies": f(r["companies"]), "tax": f(r["tax"]), "etr": f(r["etr_profit_cos_pct"]),
             "source": r["source"]} for r in summary]
    return {"years": years, "size_years": sorted(size), "summary": summ, "sectors": sector_rows,
            "lines": lines, "size": dict(size)}


# --- people who file ------------------------------------------------------------------

GROUPS = [  # (label, low end in rupees, high end)
    ("Nil or loss", None, 0), ("Up to ₹2.5 lakh", 0, 250000), ("₹2.5–5 lakh", 250000, 500000),
    ("₹5–10 lakh", 500000, 1000000), ("₹10–25 lakh", 1000000, 2500000), ("₹25–50 lakh", 2500000, 5000000),
    ("₹50 lakh–1 crore", 5000000, 10000000), ("₹1–5 crore", 10000000, 50000000), ("Over ₹5 crore", 50000000, None),
]
# The returns statistics group the tax table by the size of the tax bill, not by income,
# so tax can only be split by its own size.
TAX_GROUPS = [
    ("No tax to pay", None, 0), ("Up to ₹1.5 lakh", 0, 150000), ("₹1.5–5 lakh", 150000, 500000),
    ("₹5–10 lakh", 500000, 1000000), ("₹10–50 lakh", 1000000, 5000000), ("₹50 lakh–1 crore", 5000000, 10000000),
    ("Over ₹1 crore", 10000000, None),
]
MIX = [("salary", "Salary"), ("business", "Business and profession"), ("capital_gains", "Capital gains"),
       ("other_sources", "Interest and other sources"), ("house_property", "House property")]


def _group(lo, groups=GROUPS):
    if lo is None or lo == "":
        return 0
    lo = float(lo)
    for i, (_, a, b) in enumerate(groups):
        if a is not None and a <= lo and (b is None or lo < b):
            return i
    raise ValueError(lo)


def filers(itr, returns):
    ays = sorted({r["ay"] for r in itr})
    out = {"ays": ays, "groups": [g[0] for g in GROUPS], "tax_groups": [g[0] for g in TAX_GROUPS],
           "mix_heads": MIX, "by": {}}
    for status in ("individual", "all"):
        per = {}
        for ay in ays:
            rs = [r for r in itr if r["ay"] == ay and r["status"] == status]
            groups = [{"returns": 0.0, "income": 0.0} for _ in GROUPS]
            taxes = [{"returns": 0.0, "tax": 0.0} for _ in TAX_GROUPS]
            for r in rs:
                nil = r["band"] in ("neg", "zero")
                if r["head"] == "gti":
                    g = groups[0 if nil else _group(r["lo"])]
                    g["returns"] += f(r["returns"])
                    g["income"] += f(r["amount_cr"])
                elif r["head"] == "tax_payable":
                    g = taxes[0 if nil else _group(r["lo"], TAX_GROUPS)]
                    g["returns"] += f(r["returns"])
                    g["tax"] += f(r["amount_cr"])
            heads = defaultdict(float)
            for r in rs:
                h = "capital_gains" if r["head"] in ("ltcg", "stcg") else r["head"]
                if h in dict(MIX):
                    heads[h] += f(r["amount_cr"])
            gti = [r for r in rs if r["head"] == "gti"]

            def above(rupees, field):
                return sum(f(r[field]) for r in gti if r["lo"] not in ("", None) and float(r["lo"]) >= rupees)

            per[ay] = {"groups": [{k: r1(v, 0) for k, v in g.items()} for g in groups],
                       "tax_groups": [{k: r1(v, 0) for k, v in g.items()} for g in taxes],
                       "mix": {k: r1(heads[k], 0) for k, _ in MIX},
                       "returns": r1(sum(f(r["returns"]) for r in gti), 0),
                       "income": r1(sum(f(r["amount_cr"]) for r in gti), 0),
                       "tax": r1(sum(f(r["amount_cr"]) for r in rs if r["head"] == "tax_payable"), 0),
                       "over_50l": r1(above(5000000, "returns"), 0), "over_1cr": r1(above(10000000, "returns"), 0),
                       "over_50l_income": r1(above(5000000, "amount_cr"), 0),
                       "over_1cr_income": r1(above(10000000, "amount_cr"), 0),
                       "source": rs[0]["source"]}
        out["by"][status] = per

    people = defaultdict(dict)
    for r in returns:
        if r["category"] in ("Individual", "Total", "Company"):
            people["%s|%s" % (r["measure"], r["category"])][r["year"]] = f(r["value"])
    out["people"] = people
    return out


# --- states ---------------------------------------------------------------------------

NOT_A_STATE = {"State Sub-total", "UT Sub-total", "Grand Total", "C.T.D.S.", "Foreign", "Unapportioned"}


def states(rows_):
    years = sorted({r["fy"] for r in rows_})
    vals = defaultdict(dict)
    for r in rows_:
        vals[r["state"]][r["fy"]] = f(r["collection"])
    total = vals["Grand Total"]
    # Collections assessed in Hyderabad were booked to Andhra Pradesh until FY 2022-23 and
    # to Telangana after: the two are shown together so that growth means something.
    merged = {}
    for name, by in vals.items():
        if name in NOT_A_STATE:
            continue
        key = "Andhra Pradesh and Telangana" if name in ("Andhra Pradesh", "Telangana") else name
        m = merged.setdefault(key, {})
        for y, v in by.items():
            m[y] = (m.get(y) or 0) + (v or 0)
    other = {y: total[y] - sum(m.get(y) or 0 for m in merged.values()) for y in years}
    out = [{"state": k, "values": {y: r1(v, 0) for y, v in by.items()}} for k, by in merged.items()]
    out.sort(key=lambda s: -(s["values"].get(years[-1]) or 0))
    return {"years": years, "rows": out, "source": rows_[0]["source"], "total": {y: r1(v, 0) for y, v in total.items()},
            "central": {y: r1(v, 0) for y, v in other.items()},
            "split": {y: {"Andhra Pradesh": vals["Andhra Pradesh"].get(y), "Telangana": vals["Telangana"].get(y)}
                      for y in years}}


# --- sources --------------------------------------------------------------------------

def sources():
    out = {}
    for r in rows("sources.csv"):
        if not r["sha256"]:      # listed in config but not downloaded (yet)
            continue
        out[r["id"]] = {"title": r["title"], "url": r["url"], "copy": r["copy"] or None,
                        "reproduced": r["reproduced"] == "yes"}
    return out


def known():
    """The errors in the published tables that extraction found and allowed for."""
    from .extract import KNOWN    # standard library only at import time
    out = []
    for key, note in KNOWN.items():
        m = re.match(r"(\d{4}-\d{2}) ", key)
        if key.startswith("time series"):
            where = "Income Tax Department time series, table %s, FY %s" % tuple(key.split()[2:4])
        elif m:
            fy = config.ANNEX7[m.group(1)][0]
            where = "Receipt Budget %s, company statement for FY %s" % (m.group(1), fy)
        else:
            where = key
        out.append({"where": where, "note": note})
    return out


def build():
    ytd, budget, annual = rows("collections_ytd.csv"), rows("budget.csv"), rows("collections_annual.csv")
    data = {
        "meta": {"generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        "ytd": year_so_far(ytd, budget, annual),
        "advance": advance_tax(ytd),
        "long": long_run(annual, rows("gdp.csv"), rows("direct_indirect.csv")),
        "companies": companies(rows("companies_summary.csv"), rows("companies_by_size.csv"),
                               rows("companies_sectors.csv")),
        "filers": filers(rows("itr_ranges.csv"), rows("returns.csv")),
        "states": states(rows("states.csv")),
        "sources": sources(),
        "known": known(),
    }
    data["meta"].update({"collectionsAsOf": data["ytd"]["asOf"], "companiesFy": data["companies"]["years"][-1],
                         "filersAy": data["filers"]["ays"][-1], "statesFy": data["states"]["years"][-1]})
    config.OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    config.OUT.write_text(text, encoding="utf-8")
    return data, len(text)


if __name__ == "__main__":
    d, n = build()
    print("wrote %s (%d KB)" % (config.OUT, n // 1024))
