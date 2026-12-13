"""Turn the store into the files the page reads.

  site/company/data/companies.json   every NSE equity (for search) + row definitions
  site/company/data/c/SYMBOL.json    one company's grid: week, month and year columns
"""
import csv
import json
from collections import defaultdict
from datetime import date, timedelta

from pipeline import store as market_store

from . import config, metrics as m, store

CHART_EPOCH = date(2015, 1, 1)   # chart dates are sent as days since this day
DAILY_DAYS = 400                 # daily closes kept for the 1M-1Y chart ranges


class NoData(Exception):
    pass


def load_gdp():
    out = {}
    with (config.ROOT / "enduring" / "india_gdp.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            out[int(r["fy"])] = float(r["nominal_growth"])
    return out


def history(symbol, by_symbol, changes):
    """A company's series across renames: rows filed under an earlier symbol up to the day
    it changed, then the current symbol's. Works for prices and for splits/bonuses."""
    out = list(by_symbol.get(symbol, []))
    for old, until in store.aliases(symbol, changes):
        out.extend(r for r in by_symbol.get(old, []) if r[0] < until)
    return sorted(set(out))


class Context:
    """Market-wide inputs shared by every company build."""

    def __init__(self, today, symbols=None, state=None):
        self.today = today
        self.state = state or store.load_state()
        self.changes = store.read_symbol_changes()
        wanted = None
        if symbols:
            wanted = set(symbols)
            for sym in symbols:
                wanted.update(old for old, _ in store.aliases(sym, self.changes))
        self.prices = store.read_prices(wanted)
        self.daily = read_daily(wanted, today)
        self.bench = store.read_benchmark()
        self.actions = store.read_actions()
        self.share_actions = store.read_actions(shares_only=True)
        self.gdp = load_gdp()
        self.equities = {r["symbol"]: r for r in store.read_equities()}
        self.industry = {r["symbol"]: r.get("industry", "") for r in self.state.get("nifty500", [])}


def read_daily(keys, today):
    """Daily closes from the market map's store (about 20 months of every NSE equity):
    {symbol: [(date, close)]}. Empty when that store has not been built."""
    since = (today - timedelta(days=DAILY_DAYS)).isoformat()
    out = defaultdict(list)
    try:
        for r in market_store.read("stocks", since=since, keys=keys):
            if r["close"]:
                out[r["key"]].append((r["date"], r["close"]))
    except FileNotFoundError:
        pass
    for k in out:
        out[k].sort()
    return out


def chart_series(points):
    """[(date, close)] -> {"t": days since CHART_EPOCH, "c": closes}, compact for the page."""
    return {"t": [(m.d(day) - CHART_EPOCH).days for day, _ in points],
            "c": [round(close, 2) for _, close in points]}


def chart_data(daily_raw, weekly_adj, actions, today):
    """Daily closes for the short ranges (topped up with any newer weekly close, since the
    two stores update separately) and weekly closes for 5Y and Max, all restated for splits."""
    since = (today - timedelta(days=DAILY_DAYS)).isoformat()
    daily = [p for p in m.adjust_prices(daily_raw, actions) if p[0] >= since]
    if daily:
        daily += [p for p in weekly_adj if p[0] > daily[-1][0]]
    return {"epoch": CHART_EPOCH.isoformat(), "daily": chart_series(daily), "weekly": chart_series(weekly_adj)}


def _weekly(points):
    """Keep the last close of each ISO week (the store can hold two for the current week)."""
    by_week = {}
    for day, close in points:
        y, w, _ = m.d(day).isocalendar()
        if (y, w) not in by_week or by_week[(y, w)][0] < day:
            by_week[(y, w)] = (day, close)
    return sorted(by_week.values())


def _r(v, nd=1):
    return None if v is None else round(v, nd)


def is_financial(filings, industry):
    if industry == "Financial Services":
        return True
    recent = sorted(filings, key=lambda r: r["period_end"])[-12:]
    return any(r.get("fin") == 1 for r in recent)


def build_company(symbol, ctx):
    filings = store.read_filings(symbol)
    if not filings:
        raise NoData("no results filings stored for %s" % symbol)
    raw_points = history(symbol, ctx.prices, ctx.changes)
    if not raw_points:
        raise NoData("no prices stored for %s" % symbol)
    asof = _weekly(raw_points)[-1][0]
    actions = [a for a in history(symbol, ctx.actions, ctx.changes) if a[0] <= asof]
    # price-only adjustments (demergers and the like) restate prices, not earnings per share
    share_actions = [a for a in history(symbol, ctx.share_actions, ctx.changes) if a[0] <= asof]
    industry = ctx.industry.get(symbol, "")
    fin = is_financial(filings, industry)

    merged = m.merge_filings(filings, share_actions)
    by_basis = {b: m.quarter_metrics(recs, fin) for b, recs in merged.items() if recs}
    quarters = m.combine(by_basis)
    for q, rec in quarters.items():
        g, note = m.gdp_for_ttm(q, ctx.gdp)
        rec["gdp_g"], rec["gdp_note"] = g, note
        rec["gdp"] = None if (g is None or rec["rev_g"] is None) else rec["rev_g"] - g

    weekly_adj = m.adjust_prices(_weekly(raw_points), actions)
    weeks = m.price_series(weekly_adj, ctx.bench)
    m.pe_series(weeks, m.eps_timeline(by_basis))

    start = date(ctx.today.year - config.YEARS, ctx.today.month, min(ctx.today.day, 28))
    start_iso = start.isoformat()
    window = [w for w in weeks if w["d"] >= start_iso]
    if not window:
        raise NoData("no prices for %s in the last %d years" % (symbol, config.YEARS))
    pe_med = m.median(w["pe"] for w in window)

    # Quarters shown on the page: the window plus a year before it (growth context).
    q_from = m.qshift(m.quarter_end(start).isoformat(), -4)
    qlist = [q for q in sorted(quarters) if q >= q_from]
    qindex = {q: i for i, q in enumerate(qlist)}

    def roc_near(q):
        """Return on capital at q, or the latest reported in the two quarters before it."""
        for k in range(3):
            rec = quarters.get(m.qshift(q, -k))
            if rec and rec.get("roc") is not None:
                return rec["roc"]
        return None

    def fy_cash(fy):
        lo, hi = m.fy_bounds(fy)
        vals = [quarters[q]["cash"] for q in qlist
                if lo.isoformat() <= q <= hi.isoformat() and quarters[q].get("cash") is not None]
        return vals[-1] if vals else None

    def cells(periods):
        rows = {r["id"]: {"v": [], "s": []} for r in config.ROWS}
        for rid in ("roc", "rev", "gdp", "eps"):
            rows[rid]["q"] = []
        rows["dd"]["r"] = []
        for p in periods:
            q, pts = p["q"], p["pts"]
            rec = quarters.get(q) if q else None
            for rid, key in (("roc", "roc"), ("rev", "rev_g"), ("gdp", "gdp"), ("eps", "eps_g")):
                v = rec.get(key) if rec else None
                lvl = m.level(m.score(rid, v))
                if v is None and rec and ((rid == "roc" and rec.get("roc_kind") == "nm") or (rid == "eps" and rec.get("eps_nm"))):
                    lvl = 0  # not meaningful (negative base): neutral, explained in the tooltip
                rows[rid]["v"].append(_r(v))
                rows[rid]["s"].append(lvl)
                rows[rid]["q"].append(qindex.get(q, -1) if q else -1)
            cash = None if fin else fy_cash(p["fy"])
            rows["cash"]["v"].append(_r(cash, 0))
            rows["cash"]["s"].append(m.level(m.score("cash", cash)))
            if pts:
                deep = min(pts, key=lambda w: w["dd"])
                roc = roc_near(m.quarter_end(m.d(deep["d"])).isoformat())
                rows["dd"]["v"].append(_r(deep["dd"]))
                rows["dd"]["s"].append(m.cell_level("dd", deep["dd"], roc))
                rows["dd"]["r"].append(_r(roc))
                last = pts[-1]
                rows["rel"]["v"].append(_r(last["rel"]))
                rows["rel"]["s"].append(m.level(m.score("rel", last["rel"])))
                if last["loss"]:
                    rows["val"]["v"].append(0)          # 0 = loss-making, no P/E
                    rows["val"]["s"].append(-4)
                elif last["pe"] is not None and pe_med:
                    rows["val"]["v"].append(_r(last["pe"]))
                    rows["val"]["s"].append(m.level(m.score("val", last["pe"] / pe_med)))
                else:
                    rows["val"]["v"].append(None)
                    rows["val"]["s"].append(None)
            else:
                for rid in ("dd", "rel", "val"):
                    rows[rid]["v"].append(None)
                    rows[rid]["s"].append(None)
                rows["dd"]["r"].append(None)
        return rows

    # --- periods ---
    week_periods = [{"key": w["d"], "q": m.quarter_end(m.d(w["d"])).isoformat(),
                     "fy": m.fy_of(m.d(w["d"])), "pts": [w]} for w in window]

    month_periods = []
    y, mo = start.year, start.month
    while (y, mo) <= (ctx.today.year, ctx.today.month):
        key = "%04d-%02d" % (y, mo)
        pts = [w for w in window if w["d"][:7] == key]
        end = min(m.month_end(y, mo), ctx.today)
        month_periods.append({"key": key, "q": m.quarter_end(end).isoformat(),
                              "fy": m.fy_of(end), "pts": pts})
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)

    year_periods = []
    for fy in range(m.fy_of(start), m.fy_of(ctx.today) + 1):
        lo, hi = m.fy_bounds(fy)
        pts = [w for w in weeks if lo.isoformat() <= w["d"] <= hi.isoformat()]
        q = "%d-03-31" % fy
        partial = q not in quarters or quarters[q].get("roc") is None and quarters[q].get("rev_g") is None
        if partial and hi > ctx.today:   # the year in progress: its latest reported quarter
            inside = [qq for qq in qlist if lo.isoformat() <= qq <= hi.isoformat()]
            q = inside[-1] if inside else None
        year_periods.append({"key": "FY%d" % fy, "q": q, "fy": fy, "pts": pts,
                             "partial": hi > ctx.today})

    views = {}
    for name, periods in (("week", week_periods), ("month", month_periods), ("year", year_periods)):
        views[name] = {"p": [p["key"] for p in periods], "rows": cells(periods)}
    views["year"]["partial"] = [p["partial"] for p in year_periods]

    out_quarters = []
    for q in qlist:
        rec = quarters[q]
        out_quarters.append({
            "q": q, "filed": rec["filed"], "url": rec["url"], "basis": rec["basis"],
            "roc": _r(rec["roc"]), "rev_g": _r(rec["rev_g"]), "eps_g": _r(rec["eps_g"]),
            "gdp": _r(rec["gdp"]), "gdp_g": _r(rec["gdp_g"]), "gdp_note": rec["gdp_note"],
            "cash": _r(rec["cash"], 0), "rev_ttm": _r(rec["rev_ttm"], 0),
            "pat_ttm": _r(rec["pat_ttm"], 0), "eps_ttm": _r(rec["eps_ttm"], 2),
            "eps_from": rec["eps_from"], "roc_kind": rec["roc_kind"], "eps_nm": rec["eps_nm"],
        })

    eq = ctx.equities.get(symbol, {})
    last = window[-1]
    return {
        "symbol": symbol, "name": eq.get("name") or symbol, "industry": industry,
        "isin": eq.get("isin", ""), "listed": eq.get("listed", ""), "financial": fin,
        "asof": asof, "price": _r(last["close"], 2), "built": ctx.today.isoformat(),
        "pe": _r(last["pe"]), "pe_median": _r(pe_med), "drawdown": _r(last["dd"]),
        "summary": summarize(quarters, by_basis, window, ctx, start, fin),
        "quarters": out_quarters, "views": views,
        "chart": chart_data(history(symbol, ctx.daily, ctx.changes), weekly_adj, actions, ctx.today),
    }


def summarize(quarters, by_basis, window, ctx, start, fin):
    """The book's scorecard over the complete fiscal years in the window."""
    fys = list(range(m.fy_of(start), m.fy_of(ctx.today)))  # the year columns, less the current one
    fy_q = ["%d-03-31" % fy for fy in fys]

    def yearly(key):
        return [(fy, quarters.get(q, {}).get(key)) for fy, q in zip(fys, fy_q)]

    roc = [(fy, v) for fy, v in yearly("roc") if v is not None]
    gdp = [(fy, v) for fy, v in yearly("gdp") if v is not None]

    def span_cagr(key):
        """CAGR of a trailing figure between the first and last fiscal year end that share a basis."""
        best = None
        for basis in ("C", "S"):
            qm = by_basis.get(basis, {})
            have = [(fy, qm[q][key]) for fy, q in zip(fys, fy_q) if q in qm and qm[q].get(key) is not None]
            if len(have) >= 2:
                (f0, v0), (f1, v1) = have[0], have[-1]
                cand = (f1 - f0, m.cagr(v0, v1, f1 - f0), f0, f1, basis)
                if best is None or cand[0] > best[0]:
                    best = cand
        if not best or best[1] is None:
            return None
        return {"value": _r(best[1]), "from": "FY%d" % best[2], "to": "FY%d" % best[3], "basis": best[4]}

    def every_year(have, test):
        hit = sum(test(v) for _, v in have)
        missing = [fy for fy in fys if fy not in {f for f, _ in have}]
        text = "%d of %d years" % (hit, len(have))
        if missing:
            text += "; no data for " + ", ".join("FY%d" % fy for fy in missing)
        return text if have else "no data"

    rev = span_cagr("rev_ttm")
    eps = span_cagr("eps_ttm")
    years = (m.d(window[-1]["d"]) - m.d(window[0]["d"])).days / 365.25
    b0, b1 = ctx.bench.get(window[0]["d"]), ctx.bench.get(window[-1]["d"])
    deepest = min(window, key=lambda w: w["dd"])
    checks = [
        {"id": "roc", "label": "Return on capital %d%% or more, every year" % config.HURDLE_ROC,
         "pass": bool(roc) and all(v >= config.HURDLE_ROC for _, v in roc),
         "complete": len(roc) == len(fys),
         "detail": every_year(roc, lambda v: v >= config.HURDLE_ROC)},
        {"id": "rev", "label": "Revenue growth %d%% or more a year" % config.HURDLE_REVENUE,
         "pass": bool(rev) and rev["value"] >= config.HURDLE_REVENUE,
         "detail": "%.1f%% a year, %s to %s" % (rev["value"], rev["from"], rev["to"]) if rev else "no data"},
        {"id": "gdp", "label": "Grew faster than India, year after year",
         "pass": bool(gdp) and all(v > 0 for _, v in gdp),
         "complete": len(gdp) == len(fys),
         "detail": every_year(gdp, lambda v: v > 0)},
        {"id": "eps", "label": "EPS growth %d%% or more a year" % config.HURDLE_EPS,
         "pass": bool(eps) and eps["value"] >= config.HURDLE_EPS,
         "detail": "%.1f%% a year, %s to %s" % (eps["value"], eps["from"], eps["to"]) if eps else "no data"},
    ]
    return {
        "fys": ["FY%d" % fy for fy in fys],
        "checks": checks,
        "price_cagr": _r(m.cagr(window[0]["close"], window[-1]["close"], years)),
        "bench_cagr": _r(m.cagr(b0, b1, years)) if b0 and b1 else None,
        "years": _r(years),
        "max_drawdown": _r(deepest["dd"]), "max_drawdown_on": deepest["d"],
        "roc_label": "RoE" if fin else "ROCE",
    }


def write_company(symbol, ctx):
    data = build_company(symbol, ctx)
    config.COMPANY_OUT.mkdir(parents=True, exist_ok=True)
    path = config.COMPANY_OUT / (symbol + ".json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False))
    tmp.replace(path)
    return data


def write_index(ctx):
    """Every NSE equity for the search box, flagged with whether its grid is built."""
    built = {p.stem for p in config.COMPANY_OUT.glob("*.json")} if config.COMPANY_OUT.exists() else set()
    rows = []
    for sym, eq in sorted(ctx.equities.items()):
        if eq.get("series") not in ("EQ", "BE", "BZ", "SM", "ST"):
            continue
        rows.append([sym, eq.get("name", ""), 1 if sym in built else 0,
                     ctx.industry.get(sym, ""), 1 if sym in ctx.industry else 0])
    data = {
        "asof": ctx.today.isoformat(), "years": config.YEARS,
        "groups": [{"id": g, "label": label} for g, label in config.GROUPS],
        "rows": config.ROWS, "book_five": config.BOOK_FIVE,
        "companies": rows,
    }
    config.OUT.mkdir(parents=True, exist_ok=True)
    path = config.OUT / "companies.json"
    path.write_text(json.dumps(data, separators=(",", ":")))
    return len(rows), len(built)


def today_ist():
    from datetime import datetime, timezone
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
