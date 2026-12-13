"""Bring the company-grid store up to date, then rebuild the page's data files.

    python3 -m enduring.update                     refresh prices and every company already built
                                                   (the book's five on a first run)
    python3 -m enduring.update TITAN HDFCBANK      add or refresh these companies
    python3 -m enduring.update --universe nifty50  every Nifty 50 company (also: nifty500)
    python3 -m enduring.update --build-only        rebuild the JSON from the store, no network

The first run downloads about 570 weekly price files (11 years; a few minutes). A new
company then takes 20-60 seconds: one XBRL file per quarterly result since 2015.
Afterwards only new weeks and new filings are fetched.
"""
import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from . import build, config, sources, store

COMPANY_TTL_DAYS = 3   # look for new filings this often during a routine run


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def _parallel(items, fn, workers):
    """Run fn over items concurrently. Yields (item, result, error)."""
    def one(item):
        try:
            return item, fn(item), None
        except Exception as e:  # each failure is logged and retried on the next run
            return item, None, e
    with ThreadPoolExecutor(max_workers=workers) as pool:
        yield from pool.map(one, items)


# --- market-wide data ---------------------------------------------------------

def update_equities(state, today):
    if state["equities_at"] and (today - date.fromisoformat(state["equities_at"])).days < config.EQUITY_LIST_TTL_DAYS:
        return
    try:
        rows = sources.equity_list()
    except Exception as e:
        log("  ! equity list: %s" % e)
        return
    store.write_equities(rows)
    try:
        store.write_symbol_changes(sources.symbol_changes())
    except Exception as e:
        log("  ! symbol changes: %s" % e)
    state["equities_at"] = today.isoformat()
    log("equities: %d listed on NSE" % len(rows))


def update_nifty500(state, today):
    if state["nifty500_at"] and (today - date.fromisoformat(state["nifty500_at"])).days < config.CONSTITUENT_TTL_DAYS:
        return
    for slug in ("nifty500", "nifty50"):
        try:
            members = sources.constituents(slug)
        except Exception as e:
            log("  ! %s list: %s" % (slug, e))
            return
        if members:
            state[slug] = members
    state["nifty500_at"] = today.isoformat()
    log("index lists: %d Nifty 500 members" % len(state["nifty500"]))


def _fridays(start, today):
    day = start + timedelta(days=(4 - start.weekday()) % 7)
    while day <= today + timedelta(days=6):
        yield day
        day += timedelta(days=7)


def update_prices(state, today):
    """One close per week for every NSE equity, plus the benchmark on the same day."""
    start = date(today.year - config.PRICE_LOOKBACK_YEARS, today.month, min(today.day, 28))
    have = store.price_dates()
    weeks_with = {}
    for iso in have:
        y, w, _ = date.fromisoformat(iso).isocalendar()
        weeks_with[(y, w)] = max(weeks_with.get((y, w), ""), iso)
    skip = set(state["no_file_weeks"])
    todo = []
    for fri in _fridays(start, today):
        last = min(fri, today)
        stored = weeks_with.get(fri.isocalendar()[:2])
        if fri.isoformat() in skip:
            continue
        if stored and (stored >= last.isoformat() or fri < today - timedelta(days=6)):
            continue  # a complete week is stored; the current week is re-read until Friday's file lands
        todo.append((fri, stored))
    if not todo:
        return 0

    def fetch(item):
        fri, stored = item
        day = min(fri, today)
        while day.weekday() <= 4 and (stored is None or day.isoformat() > stored) and day >= fri - timedelta(days=4):
            rows = sources.weekly_closes(day)
            if rows:
                return day, rows, sources.benchmark_close(day)
            day -= timedelta(days=1)
        return None, None, None

    log("prices: fetching %d week(s)" % len(todo))
    added = 0
    for i in range(0, len(todo), 30):  # store in batches so an interrupted backfill resumes
        rows, bench = [], {}
        for (fri, stored), res, err in _parallel(todo[i:i + 30], fetch, workers=6):
            if err:
                log("  ! week of %s: %s" % (fri, err))
                continue
            day, day_rows, close = res
            if day_rows:
                rows.extend(day_rows)
                added += 1
                if close:
                    bench[day.isoformat()] = close
            elif not stored and fri < today - timedelta(days=config.HOLIDAY_GRACE_DAYS):
                state["no_file_weeks"].append(fri.isoformat())
        store.add_prices(rows)
        store.add_benchmark(bench)
        log("  %d / %d weeks" % (min(i + 30, len(todo)), len(todo)))
    return added


def update_actions(state, today):
    """Splits and bonuses: backfill the whole window once, then re-read a rolling fortnight."""
    start = date(today.year - config.PRICE_LOOKBACK_YEARS, 1, 1)
    if state["actions_from"] and state["actions_from"] <= start.isoformat() and state["actions_through"]:
        start = date.fromisoformat(state["actions_through"]) - timedelta(days=14)
    else:
        state["actions_from"] = start.isoformat()
    rows, d = [], start
    try:
        while d <= today:
            end = min(d + timedelta(days=89), today + timedelta(days=7))
            rows.extend(sources.corporate_actions(d, end))
            d = end + timedelta(days=1)
    except Exception as e:
        log("  ! corporate actions: %s" % e)
        return
    store.add_actions(rows)
    state["actions_through"] = today.isoformat()
    log("actions: %d split/bonus record(s) since %s" % (len(rows), start))


# --- one company ----------------------------------------------------------------

class Sessions:
    def __init__(self):
        self.results = sources.Session(config.URL_RESULTS_PAGE)
        self.integrated = sources.Session(config.URL_INTEGRATED_PAGE)


def update_company(symbol, state, today, sessions):
    """Fetch any result filings not yet stored. Returns the number of new filings."""
    existing = store.read_filings(symbol)
    seen = {r["url"] for r in existing}
    listed = sources.results_list(symbol, sessions.results) + sources.integrated_list(symbol, sessions.integrated)
    todo, urls = [], set()
    for e in listed:
        if e["url"] not in seen and e["url"] not in urls:
            urls.add(e["url"])
            todo.append(e)
    if not listed and not existing:
        raise build.NoData("NSE lists no financial results for %s" % symbol)
    new, failed = [], 0
    for e, row, err in _parallel(todo, lambda e: sources.filing(e, sessions.results), workers=4):
        if err:
            failed += 1
            log("  ! %s %s %s: %s" % (symbol, e["period_end"], e["basis"], err))
        else:
            new.extend(row)
    if new:
        store.write_filings(symbol, existing + new)
    try:
        infer_price_breaks(symbol, state)
    except Exception as e:
        log("  ! %s price-break check: %s" % (symbol, e))
    state["companies"][symbol] = today.isoformat()
    log("%s: %d filing(s) listed, %d new%s" % (symbol, len(listed), len(new),
                                                ", %d failed" % failed if failed else ""))
    return len(new)


SPLIT_FACTORS = (1.25, 4 / 3, 1.5, 2, 2.5, 3, 4, 5, 6, 10, 20, 50)


def _snap(ratio):
    """A one-day price ratio near a common split/bonus factor, or None."""
    for f in SPLIT_FACTORS:
        if abs(ratio / f - 1) <= 0.03:
            return float(f)
    return None


def infer_price_breaks(symbol, state):
    """Find splits, bonuses and demergers that NSE's corporate-action list misses.

    NSE's circuit limits make a one-day fall of a third or more practically impossible
    in ordinary trading, so such a fall, in a week the market did not crash, is an
    unrecorded corporate action. A ratio near a standard split/bonus factor restates
    prices and EPS; anything else (a demerger) restates prices only.
    Returns the number of adjustments added.
    """
    changes = store.read_symbol_changes()
    names = {symbol} | {old for old, _ in store.aliases(symbol, changes)}
    pts = build._weekly(build.history(symbol, store.read_prices(names), changes))
    bench = store.read_benchmark()
    known = [ex for ex, _ in build.history(symbol, store.read_actions(), changes)]
    checked = set(state.setdefault("break_checks", {}).get(symbol, []))
    added = []
    for (d0, c0), (d1, c1) in zip(pts, pts[1:]):
        if d1 in checked or c1 <= 0 or c0 / c1 < 1.5:
            continue
        b0, b1 = bench.get(d0), bench.get(d1)
        if b0 and b1 and b1 / b0 < 0.9:
            continue  # the whole market fell that week
        lo, hi = date.fromisoformat(d0), date.fromisoformat(d1)
        if any(lo - timedelta(days=7) <= date.fromisoformat(ex) <= hi + timedelta(days=7) for ex in known):
            continue
        prev, day = c0, lo + timedelta(days=1)
        while day <= hi:
            if day.weekday() < 5:
                rows = sources.weekly_closes(day) or []
                close = next((r["close"] for r in rows if r["key"] in names), None)
                if close:
                    ratio = prev / close
                    if ratio >= 1.5:
                        key = next(r["key"] for r in rows if r["key"] in names)
                        snapped = _snap(ratio)
                        subject = ("Split or bonus inferred from a one-day price change of 1:%.4g "
                                   "(not on NSE's corporate-action list)" % (snapped or ratio)) if snapped else (
                                  store.PRICE_ONLY + ": one-day fall of %.0f%% with no recorded corporate "
                                  "action (likely a demerger); prices restated, EPS not" % ((1 - 1 / ratio) * 100))
                        added.append({"date": day.isoformat(), "key": key, "factor": snapped or round(ratio, 4),
                                      "subject": subject})
                        break
                    prev = close
            day += timedelta(days=1)
        checked.add(d1)
    state["break_checks"][symbol] = sorted(checked)
    if added:
        store.add_actions(added)
        for a in added:
            log("  %s: %s on %s" % (symbol, a["subject"].split(" (")[0].split(":")[0], a["date"]))
    return len(added)


def refresh_market(state, today):
    update_equities(state, today)
    update_nifty500(state, today)
    update_actions(state, today)
    update_prices(state, today)
    store.save_state(state)


def build_all(symbols, today, state):
    ctx = build.Context(today, state=state)
    built = 0
    for sym in symbols:
        try:
            build.write_company(sym, ctx)
            built += 1
        except build.NoData as e:
            log("  ! %s" % e)
    total, have = build.write_index(ctx)
    log("built %d company grid(s); %d companies searchable, %d with grids" % (built, total, have))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbols", nargs="*", help="NSE symbols to add or refresh")
    ap.add_argument("--universe", choices=["book", "nifty50", "nifty500"], help="add a whole index")
    ap.add_argument("--build-only", action="store_true", help="rebuild from the store without fetching")
    args = ap.parse_args(argv)

    today = build.today_ist()
    state = store.load_state()
    if not args.build_only:
        refresh_market(state, today)

    explicit = [s.strip().upper() for s in args.symbols]
    if args.universe == "book":
        explicit += config.BOOK_FIVE
    elif args.universe in ("nifty50", "nifty500"):
        explicit += [r["symbol"] for r in state.get(args.universe, [])]
    known = {r["symbol"] for r in store.read_equities()}
    for s in explicit:
        if known and s not in known:
            log("  ! %s is not an NSE-listed equity symbol" % s)
    explicit = [s for s in dict.fromkeys(explicit) if not known or s in known]
    routine = sorted(state["companies"]) or ([] if explicit else list(config.BOOK_FIVE))
    symbols = list(dict.fromkeys(explicit + routine))

    if not args.build_only:
        sessions = Sessions()
        for sym in symbols:
            last = state["companies"].get(sym)
            due = sym in explicit or not last or (today - date.fromisoformat(last)).days >= COMPANY_TTL_DAYS
            if not due:
                continue
            try:
                update_company(sym, state, today, sessions)
            except Exception as e:
                log("  ! %s: %s" % (sym, e))
            store.save_state(state)
    build_all([s for s in symbols if (config.STORE / "filings" / (s + ".csv")).exists()], today, state)
    store.save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
