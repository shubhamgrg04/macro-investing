"""Bring the store up to date, then rebuild the dashboard data file.

    python3 -m pipeline.update              daily run: fetch what is missing, rebuild
    python3 -m pipeline.update --build-only rebuild from the store, no network

The first run backfills several years of index data and about 20 months of stock
prices (a few minutes). Later runs download only the days that are not stored yet.
"""
import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from . import build, config, sources, store

IST = timezone(timedelta(hours=5, minutes=30))


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def _fetch_days(days, fetch, workers=6):
    """Fetch many days concurrently. Returns ({day: rows or None}, [failed days])."""
    got, failed = {}, []

    def one(day):
        try:
            return day, fetch(day), None
        except Exception as e:
            return day, None, e

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (day, rows, err) in enumerate(pool.map(one, days), 1):
            if err:
                failed.append(day)
                log("  ! %s: %s" % (day, err))
            else:
                got[day] = rows
            if i % 100 == 0:
                log("  %d / %d" % (i, len(days)))
    return got, failed


def update_indices(state, today):
    have = store.dates("indices")
    closed = set(state["closed"])
    start = date.fromisoformat(config.INDEX_HISTORY_START)
    todo = []
    d = start
    while d <= today:
        iso = d.isoformat()
        # Weekends only matter for the rare special session, so probe recent ones only.
        if iso not in have and iso not in closed and (d.weekday() < 5 or (today - d).days <= 14):
            todo.append(d)
        d += timedelta(days=1)
    if not todo:
        return 0
    log("indices: checking %d day(s)" % len(todo))
    got, failed = _fetch_days(todo, sources.index_close)
    rows, added = [], 0
    for day, day_rows in got.items():
        if day_rows:
            rows.extend(day_rows)
            added += 1
        elif (today - day).days > config.HOLIDAY_GRACE_DAYS:
            state["closed"].append(day.isoformat())  # settled: not a trading day
    store.add("indices", rows)
    log("indices: stored %d new day(s)%s" % (added, ", %d failed" % len(failed) if failed else ""))
    return added


def update_stocks(state, today):
    since = (today - timedelta(days=config.STOCK_HISTORY_DAYS)).isoformat()
    trading = sorted(d for d in store.dates("indices") if d >= since)
    have, skip = store.dates("stocks"), set(state["no_bhav"])
    todo = [date.fromisoformat(d) for d in trading if d not in have and d not in skip]
    if not todo:
        return 0
    log("stocks: fetching %d day(s)" % len(todo))
    added = 0
    for i in range(0, len(todo), 40):  # write in batches so an interrupted backfill resumes
        got, failed = _fetch_days(todo[i:i + 40], sources.bhavcopy, workers=5)
        rows = []
        for day, day_rows in got.items():
            if day_rows:
                rows.extend(day_rows)
                added += 1
            elif (today - day).days > config.HOLIDAY_GRACE_DAYS:
                state["no_bhav"].append(day.isoformat())
        store.add("stocks", rows)
        log("  stored %d / %d" % (min(i + 40, len(todo)), len(todo)))
    store.prune("stocks", (today - timedelta(days=config.STOCK_RETENTION_DAYS)).isoformat())
    return added


def update_constituents(state, today):
    last = state.get("constituents_at") or "1970-01-01"
    if (today - date.fromisoformat(last)).days < config.CONSTITUENT_TTL_DAYS:
        return
    slugs = sorted(set([i[4] for i in config.INDICES if i[4]] + [b[1] for b in config.CAP_BUCKETS]))
    log("constituents: refreshing %d list(s)" % len(slugs))
    ok = 0
    for slug in slugs:
        try:
            members = sources.constituents(slug)
        except Exception as e:
            log("  ! %s: %s" % (slug, e))
            continue
        if members:
            state["constituents"][slug] = members  # keep the old list if a fetch fails
            ok += 1
    if ok == len(slugs):
        state["constituents_at"] = today.isoformat()


def update_actions(state, today):
    """Splits and bonuses: backfill once, then re-read a rolling fortnight."""
    stock_days = sorted(store.dates("stocks"))
    if not stock_days:
        return
    first = date.fromisoformat(stock_days[0])
    through = state.get("actions_through")
    start = max(first, date.fromisoformat(through) - timedelta(days=14)) if through else first
    rows, d = [], start
    try:
        while d <= today:
            end = min(d + timedelta(days=89), today + timedelta(days=7))
            rows.extend(sources.corporate_actions(d, end))
            d = end + timedelta(days=1)
    except Exception as e:
        log("  ! corporate actions failed: %s" % e)
        return
    store.add_actions(rows)
    state["actions_through"] = today.isoformat()
    log("actions: %d split/bonus record(s) since %s" % (len(rows), start))


def update_flows():
    rows = []
    for name, fetch in (("moneycontrol", sources.flows_moneycontrol), ("nse", sources.flows_nse)):
        try:
            got = fetch()
            rows.extend(got)  # NSE comes last, so it wins for the latest day
            log("flows: %d day(s) from %s" % (len(got), name))
        except Exception as e:
            log("  ! flows from %s failed: %s" % (name, e))
    if rows:
        store.add_flows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-only", action="store_true", help="rebuild from the store without fetching")
    args = ap.parse_args(argv)

    if not args.build_only:
        today = datetime.now(IST).date()
        state = store.load_state()
        try:
            update_indices(state, today)
            update_stocks(state, today)
            update_constituents(state, today)
            update_actions(state, today)
            update_flows()
        finally:
            store.save_state(state)

    summary = build.build()
    for sym, day, move in summary["unexplained"]:
        log("  ? %s moved %+.0f%% on %s with no split or bonus on record" % (sym, move, day))
    log("built %s: indices to %s, stocks to %s, flows to %s (%d KB)" % (
        config.OUT.relative_to(config.ROOT), summary["asOf"], summary["stocksAsOf"],
        summary["flowsAsOf"], summary["bytes"] // 1024))


if __name__ == "__main__":
    main()
