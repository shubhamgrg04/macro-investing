"""Turn the store into the one JSON file the page loads."""
import json
from collections import defaultdict
from datetime import datetime, timezone

from . import config, metrics, store

RETURN_KEYS = ["1D", "1W", "1M", "3M", "6M", "1Y", "3Y", "5Y", "YTD"]
STOCK_RETURN_KEYS = ["1D", "1W", "1M", "3M", "6M", "1Y"]
BREADTH_DAYS = 250
FLOW_DAYS = 250


def _r(v, nd=2):
    return None if v is None else round(v, nd)


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _load_indices():
    wanted = {config.norm(i[1]): i[0] for i in config.INDICES}
    wanted[config.norm(config.VIX_NAME)] = "vix"
    series = defaultdict(dict)  # id -> date -> row
    for row in store.read("indices"):
        ident = wanted.get(config.norm(row["key"]))
        if ident:
            series[ident][row["date"]] = row
    return series


def _index_entry(spec, rows, dates, weekly_idx, bench_close, bench_turnover):
    ident, _, short, group, _, _ = spec
    own_dates = [d for d in dates if d in rows]
    closes = [rows[d]["close"] for d in own_dates]
    entry = {"id": ident, "name": spec[1], "short": short, "group": group,
             "close": [_r(rows[d]["close"]) if d in rows else None for d in dates]}
    if len(closes) < 2 or own_dates[-1] != dates[-1]:
        return None  # index discontinued or not in the latest file

    entry["last"] = _r(closes[-1])
    entry["ret"] = {k: _r(v) for k, v in metrics.returns(own_dates, closes).items()}
    entry["trend"] = {k: (_r(v) if k != "state" else v) for k, v in metrics.trend(closes).items()}
    entry["rsi"] = _r(metrics.rsi(closes[-250:]), 1)
    entry["offHigh"] = _r(metrics.off_high(closes))

    entry["val"] = {}
    for key in ("pe", "pb", "dy"):
        raw = [rows[d][key] for d in own_dates]
        stats = metrics.valuation(raw)
        if stats:
            entry["val"][key] = {k: _r(v, 1 if k == "pct" else 2) for k, v in stats.items()}
        entry[key] = [_r(rows[dates[i]][key]) if dates[i] in rows else None for i in weekly_idx]

    # Earnings: what the index earns, and how much of the price move it explains.
    # price change = earnings change x change in P/E, so the three always reconcile.
    eps = metrics.implied_eps(closes, [rows[d]["pe"] for d in own_dates])
    entry["earn"] = {}
    for label, days, years in (("1Y", 365, 1), ("3Y", 365 * 3, 3), ("5Y", 365 * 5, 5)):
        px, e = metrics.ratio_over(own_dates, closes, days), metrics.ratio_over(own_dates, eps, days, not_before=config.EARNINGS_COMPARABLE_FROM)
        if px and e:
            ann = lambda r: (r ** (1.0 / years) - 1) * 100  # per year
            entry["earn"][label] = {"eps": _r(ann(e), 1), "pe": _r(ann(px / e), 1), "px": _r(ann(px), 1)}
    pos = {d: i for i, d in enumerate(own_dates)}
    entry["eps"], entry["epsg"] = [], []
    for i in weekly_idx:
        j = pos.get(dates[i])
        ok = j is not None and eps[j] and dates[i] >= config.EARNINGS_COMPARABLE_FROM
        entry["eps"].append(_r(eps[j], 3) if ok else None)
        g = metrics.ratio_over(own_dates, eps, 365, at=j, not_before=config.EARNINGS_COMPARABLE_FROM) if j is not None else None
        entry["epsg"].append(_r((g - 1) * 100, 1) if g else None)

    if ident != config.BENCHMARK:
        bench = [bench_close[d] for d in own_dates]
        entry["rot"] = metrics.rotation(closes, bench)

    # Share of the benchmark's traded value: a rising share means money is moving in.
    shares = [rows[d]["turnover"] / bench_turnover[d] * 100 for d in own_dates[-60:]
              if rows[d]["turnover"] and bench_turnover.get(d)]
    if len(shares) >= 40:
        s5, s60 = _mean(shares[-5:]), _mean(shares)
        entry["share"] = {"now": _r(s5), "base": _r(s60), "shift": _r((s5 / s60 - 1) * 100, 1)}
    return entry


def _factors(rows, actions):
    """Per-day split/bonus multipliers, kept only where the price agrees.

    A record is used when applying it turns the day's move into something ordinary;
    that guards against a mis-parsed ratio or an ex-date that slipped.
    """
    out = []
    for r in rows:
        f = actions.get(r["date"], 1.0)
        if f != 1.0 and not 0.6 <= r["close"] * f / r["prev"] <= 1.6:
            f = 1.0
        out.append(f)
    return out


def _stock_metrics(rows, actions):
    """rows: one stock's stored rows, oldest first."""
    dates = [r["date"] for r in rows]
    adj = metrics.adjusted_closes([r["close"] for r in rows], _factors(rows, actions))
    rets = metrics.returns(dates, adj)
    tr = metrics.trend(adj)
    turn = [r["turnover"] for r in rows]  # Rs lakh
    t5, t20, t60 = _mean(turn[-5:]), _mean(turn[-20:]), _mean(turn[-60:])
    out = {
        "c": _r(rows[-1]["close"]),
        "r": [_r(rets.get(k), 1) for k in STOCK_RETURN_KEYS],
        "off": _r(metrics.off_high(adj), 1) if len(adj) >= 200 else None,
        "t": tr["state"], "d50": _r(tr["d50"], 1), "d200": _r(tr["d200"], 1),
        "rsi": _r(metrics.rsi(adj[-250:]), 0),
        "to": _r(t20 / 100, 1) if t20 else None,  # Rs crore a day, 20-day average
        "dv": _r(_mean([r["deliv"] for r in rows[-5:]]), 0),
        "dvb": _r(_mean([r["deliv"] for r in rows[-60:]]), 0),
        "surge": _r(t5 / t60, 2) if t5 and t60 and len(turn) >= 60 else None,
    }
    return out, dates, adj


def _breadth_flags(dates, adj, rows):
    """Per day: above 50DMA, above 200DMA, advanced, new 52-week high, new low."""
    m50, m200 = metrics.sma(adj, 50), metrics.sma(adj, 200)
    for i in range(max(0, len(adj) - BREADTH_DAYS), len(adj)):
        hi = lo = None
        if i >= 251:
            window = adj[i - 251:i + 1]
            hi, lo = adj[i] >= max(window), adj[i] <= min(window)
        yield (dates[i],
               None if m50[i] is None else adj[i] > m50[i],
               None if m200[i] is None else adj[i] > m200[i],
               i > 0 and adj[i] > adj[i - 1], i > 0 and adj[i] < adj[i - 1], hi, lo)


def _stocks(state):
    lists = state["constituents"]
    universe = {m["symbol"]: m for m in lists.get("nifty500", [])}
    cap = {}
    for label, slug in config.CAP_BUCKETS:
        for m in lists.get(slug, []):
            cap.setdefault(m["symbol"], label)

    by_symbol = defaultdict(list)
    for row in store.read("stocks", keys=set(universe)):
        by_symbol[row["key"]].append(row)  # partitions are read in date order
    if not by_symbol:
        return [], None, None, {}, []
    actions = store.read_actions()
    unexplained = []
    latest = max(rows[-1]["date"] for rows in by_symbol.values())
    all_dates = sorted({r["date"] for rows in by_symbol.values() for r in rows})
    recent = set(all_dates[-5:])

    stocks, flags_latest = [], {}
    tally = defaultdict(lambda: [0] * 10)  # date -> a50,n50,a200,n200,adv,dec,nh,nl,n52,n
    for sym in sorted(by_symbol):
        rows = by_symbol[sym]
        if rows[-1]["date"] not in recent or len(rows) < 2:
            continue  # suspended or delisted
        m, dates, adj = _stock_metrics(rows, actions.get(sym, {}))
        for i in range(1, len(adj)):
            if adj[i] / adj[i - 1] < 0.65:
                unexplained.append((sym, dates[i], (adj[i] / adj[i - 1] - 1) * 100))
        info = universe[sym]
        m.update({"s": sym, "n": info["name"], "ind": info["industry"], "cap": cap.get(sym, "")})
        stocks.append(m)
        for d, a50, a200, adv, dec, hi, lo in _breadth_flags(dates, adj, rows):
            t = tally[d]
            if a50 is not None:
                t[0] += a50; t[1] += 1
            if a200 is not None:
                t[2] += a200; t[3] += 1
            t[4] += adv; t[5] += dec; t[9] += 1
            if hi is not None:
                t[6] += hi; t[7] += lo; t[8] += 1
            if d == rows[-1]["date"]:
                flags_latest[sym] = (a50, a200, adv, dec)

    days = [d for d in all_dates[-BREADTH_DAYS:] if tally[d][9] >= 0.8 * len(stocks)]
    pct = lambda num, den, need: _r(100.0 * num / den, 1) if den >= need else None
    need = 0.8 * len(stocks)
    breadth = {
        "dates": days,
        "a50": [pct(tally[d][0], tally[d][1], need) for d in days],
        "a200": [pct(tally[d][2], tally[d][3], need) for d in days],
        "adv": [tally[d][4] for d in days], "dec": [tally[d][5] for d in days],
        "nh": [tally[d][6] if tally[d][8] >= need else None for d in days],
        "nl": [tally[d][7] if tally[d][8] >= need else None for d in days],
    }
    return stocks, breadth, latest, flags_latest, unexplained


def _members(spec, state, universe_by_industry, universe):
    slug, industry = spec[4], spec[5]
    if slug and slug in state["constituents"]:
        return [m["symbol"] for m in state["constituents"][slug] if m["symbol"] in universe]
    if industry:
        return universe_by_industry.get(industry, [])
    return []


def build():
    series = _load_indices()
    bench_rows = series.get(config.BENCHMARK)
    if not bench_rows:
        raise SystemExit("The store has no index data yet. Run: python3 -m pipeline.update")
    dates = sorted(bench_rows)
    weekly_idx = list(range(len(dates) - 1, -1, -5))[::-1]
    bench_close = {d: r["close"] for d, r in bench_rows.items()}
    bench_turnover = {d: r["turnover"] for d, r in bench_rows.items()}

    state = store.load_state()
    stocks, breadth, stocks_as_of, flags, unexplained = _stocks(state)
    universe = {s["s"] for s in stocks}
    by_industry = defaultdict(list)
    for s in stocks:
        by_industry[s["ind"]].append(s["s"])

    indices = []
    for spec in config.INDICES:
        rows = series.get(spec[0])
        entry = rows and _index_entry(spec, rows, dates, weekly_idx, bench_close, bench_turnover)
        if not entry:
            continue
        members = _members(spec, state, by_industry, universe)
        entry["members"] = members
        seen = [flags[m] for m in members if m in flags]
        if len(seen) >= 5:
            a50 = [f[0] for f in seen if f[0] is not None]
            a200 = [f[1] for f in seen if f[1] is not None]
            entry["breadth"] = {
                "n": len(seen),
                "a50": _r(100.0 * sum(a50) / len(a50), 0) if a50 else None,
                "a200": _r(100.0 * sum(a200) / len(a200), 0) if a200 else None,
                "adv": sum(f[2] for f in seen), "dec": sum(f[3] for f in seen),
            }
        indices.append(entry)

    vix_rows = series.get("vix", {})
    vix_dates = [d for d in dates if d in vix_rows]
    vix = None
    if vix_dates:
        vals = [vix_rows[d]["close"] for d in vix_dates]
        vix = {"last": _r(vals[-1]), "pct": _r(metrics.percentile_rank(vals[-1250:], vals[-1]), 0),
               "chg": _r(vals[-1] - vals[-2]) if len(vals) > 1 else None}

    flow_rows = [r for _, r in sorted(store.read_flows().items())][-FLOW_DAYS:]
    flows = {"dates": [r["date"] for r in flow_rows], "fii": [_r(r["fii"], 0) for r in flow_rows],
             "dii": [_r(r["dii"], 0) for r in flow_rows],
             "fiiFut": [_r(r["fii_fut"], 0) for r in flow_rows]}

    out = {
        "meta": {
            "asOf": dates[-1], "stocksAsOf": stocks_as_of,
            "flowsAsOf": flows["dates"][-1] if flows["dates"] else None,
            "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "benchmark": config.BENCHMARK, "returnKeys": RETURN_KEYS,
            "stockReturnKeys": STOCK_RETURN_KEYS,
        },
        "dates": dates, "weekly": [dates[i] for i in weekly_idx],
        "indices": indices, "vix": vix, "breadth": breadth, "flows": flows, "stocks": stocks,
    }
    config.OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(out, separators=(",", ":"), allow_nan=False)
    tmp = config.OUT.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(config.OUT)
    return {"asOf": dates[-1], "stocksAsOf": stocks_as_of, "flowsAsOf": out["meta"]["flowsAsOf"],
            "bytes": len(text), "unexplained": unexplained}
