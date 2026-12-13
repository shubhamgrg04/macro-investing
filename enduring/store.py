"""The company grid's local store: plain CSV that doubles as the download cache.

  prices/YYYY.csv       date,key,close        weekly close of every NSE equity (as traded)
  benchmark.csv         date,close            Nifty 500 on the same days
  actions.csv           date,key,factor,subject   splits and bonuses since the window began
  equities.csv          symbol,name,series,isin,listed   NSE's list of listed equities
  filings/SYMBOL.csv    one row per result filing: the figures parsed out of it
  state.json            weeks with no file, list refresh dates, Nifty 500 members

A week, a split or a filing that is stored is never fetched again.
"""
import csv
import json
from collections import defaultdict

from . import config

FILING_FIELDS = [
    "period_end", "basis", "filed", "src", "fin", "ytd_months",
    "q_revenue", "q_pat", "q_pbt", "q_fin", "q_dep", "q_oi", "q_eps",
    "y_revenue", "y_pat", "y_pbt", "y_fin", "y_dep", "y_oi", "y_eps", "y_cfo",
    "equity", "equity_owners", "borrowings", "reserves", "paid_up", "face", "url",
]
TEXT_FIELDS = {"period_end", "basis", "filed", "src", "url"}


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return str(v)


def _num(v):
    return float(v) if v not in ("", None) else None


def _write(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(fields)
        for r in rows:
            w.writerow([_fmt(r.get(k)) for k in fields])
    tmp.replace(path)


# --- prices -----------------------------------------------------------------

def add_prices(rows):
    by_year = defaultdict(list)
    for r in rows:
        by_year[r["date"][:4]].append(r)
    for year, new in by_year.items():
        path = config.STORE / "prices" / (year + ".csv")
        merged = {}
        if path.exists():
            with path.open(newline="") as f:
                for r in csv.DictReader(f):
                    merged[(r["date"], r["key"])] = r
        for r in new:
            merged[(r["date"], r["key"])] = r
        _write(path, ["date", "key", "close"], [merged[k] for k in sorted(merged)])


def price_dates():
    out = set()
    folder = config.STORE / "prices"
    for path in folder.glob("*.csv") if folder.exists() else []:
        with path.open() as f:
            next(f, None)
            for line in f:
                out.add(line[:10])
    return out


def read_prices(keys=None):
    """{symbol: [(date, close), ...]} in date order, optionally for some symbols only."""
    out = defaultdict(list)
    folder = config.STORE / "prices"
    for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
        with path.open(newline="") as f:
            reader = csv.reader(f)
            next(reader, None)
            for d, k, c in reader:
                if keys is None or k in keys:
                    out[k].append((d, float(c)))
    for k in out:
        out[k].sort()
    return out


def read_benchmark():
    path = config.STORE / "benchmark.csv"
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {r["date"]: float(r["close"]) for r in csv.DictReader(f)}


def add_benchmark(values):
    merged = read_benchmark()
    merged.update(values)
    _write(config.STORE / "benchmark.csv", ["date", "close"],
           [{"date": d, "close": merged[d]} for d in sorted(merged)])


# --- splits and bonuses -------------------------------------------------------

PRICE_ONLY = "Price adjustment"   # subject prefix of inferred demerger-style adjustments


def read_actions(shares_only=False):
    """{symbol: [(ex-date, factor), ...]}. shares_only leaves out price-only adjustments,
    which restate prices but not the share count (so not EPS)."""
    path = config.STORE / "actions.csv"
    out = defaultdict(list)
    if path.exists():
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                if shares_only and r["subject"].startswith(PRICE_ONLY):
                    continue
                out[r["key"]].append((r["date"], float(r["factor"])))
    for k in out:
        out[k].sort()
    return out


def add_actions(rows):
    path = config.STORE / "actions.csv"
    merged = {}
    if path.exists():
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                merged[(r["date"], r["key"])] = r
    for r in rows:
        merged[(r["date"], r["key"])] = {"date": r["date"], "key": r["key"],
                                         "factor": float(r["factor"]), "subject": r["subject"].strip()}
    _write(path, ["date", "key", "factor", "subject"], [merged[k] for k in sorted(merged)])


# --- reference lists ----------------------------------------------------------

def read_equities():
    path = config.STORE / "equities.csv"
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_equities(rows):
    _write(config.STORE / "equities.csv", ["symbol", "name", "series", "isin", "listed"],
           sorted(rows, key=lambda r: r["symbol"]))


def read_symbol_changes():
    path = config.STORE / "symbol_changes.csv"
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_symbol_changes(rows):
    _write(config.STORE / "symbol_changes.csv", ["old", "new", "date"],
           sorted(rows, key=lambda r: (r["date"], r["old"])))


def aliases(symbol, changes):
    """Earlier symbols of a company, newest first: [(old symbol, last day it traded under it)]."""
    by_new = {}
    for r in changes:
        by_new.setdefault(r["new"], []).append(r)
    out, todo, seen = [], [symbol], {symbol}
    while todo:
        for r in by_new.get(todo.pop(), []):
            if r["old"] not in seen:
                seen.add(r["old"])
                out.append((r["old"], r["date"]))
                todo.append(r["old"])
    return out


# --- filings --------------------------------------------------------------------

def _filing_path(symbol):
    return config.STORE / "filings" / (symbol + ".csv")


def read_filings(symbol):
    path = _filing_path(symbol)
    if not path.exists():
        return []
    rows = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            row = {}
            for k in FILING_FIELDS:
                v = r.get(k, "")
                row[k] = v if k in TEXT_FIELDS else _num(v)
            rows.append(row)
    return rows


def write_filings(symbol, rows):
    rows = sorted(rows, key=lambda r: (r["period_end"], r["basis"], r["filed"], r["url"]))
    _write(_filing_path(symbol), FILING_FIELDS, rows)


# --- state ----------------------------------------------------------------------

def load_state():
    path = config.STORE / "state.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    state.setdefault("no_file_weeks", [])     # weeks with no bhavcopy on any weekday
    state.setdefault("actions_from", "")
    state.setdefault("actions_through", "")
    state.setdefault("equities_at", "")
    state.setdefault("nifty500", [])          # [{symbol, name, industry}]
    state.setdefault("nifty500_at", "")
    state.setdefault("companies", {})         # symbol -> date its filings were last checked
    return state


def save_state(state):
    config.STORE.mkdir(parents=True, exist_ok=True)
    state["no_file_weeks"] = sorted(set(state["no_file_weeks"]))
    (config.STORE / "state.json").write_text(json.dumps(state, indent=1, sort_keys=True))
