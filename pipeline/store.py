"""The local store: plain CSV partitions that double as the download cache.

A trading day that is already in the store is never downloaded again, so a daily
run fetches one or two small files. Partitions are append-mostly text, which keeps
git diffs small when the store is committed by the scheduled job.

  indices/YYYY.csv     date,key,close,pe,pb,dy,turnover       (every NSE index)
  stocks/YYYY-MM.csv   date,key,close,prev,turnover,deliv     (every NSE equity)
  flows.csv            date,fii,dii,fii_fut
  actions.csv          date,key,factor,subject                (splits and bonuses)
  state.json           non-trading days, constituent lists and when they were fetched
"""
import csv
import json
from collections import defaultdict

from . import config

FIELDS = {
    "indices": ["date", "key", "close", "pe", "pb", "dy", "turnover"],
    "stocks": ["date", "key", "close", "prev", "turnover", "deliv"],
}
PART_LEN = {"indices": 4, "stocks": 7}  # prefix of the ISO date that names the partition


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return str(v)


def _parse(v):
    return float(v) if v != "" else None


def _read_part(path, fields):
    rows = {}
    if path.exists():
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                row = {"date": r["date"], "key": r["key"]}
                for k in fields[2:]:
                    row[k] = _parse(r.get(k, ""))
                rows[(r["date"], r["key"])] = row
    return rows


def add(kind, rows):
    """Merge rows into their partitions (upsert on date + key)."""
    fields = FIELDS[kind]
    by_part = defaultdict(list)
    for r in rows:
        by_part[r["date"][:PART_LEN[kind]]].append(r)
    folder = config.STORE / kind
    folder.mkdir(parents=True, exist_ok=True)
    for part, new in by_part.items():
        path = folder / (part + ".csv")
        merged = _read_part(path, fields)
        for r in new:
            merged[(r["date"], r["key"])] = r
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(fields)
            for key in sorted(merged):
                w.writerow([_fmt(merged[key].get(k)) for k in fields])
        tmp.replace(path)


def read(kind, since=None, keys=None):
    """Yield stored rows, optionally from a date onward and for a set of keys."""
    fields = FIELDS[kind]
    folder = config.STORE / kind
    if not folder.exists():
        return
    for path in sorted(folder.glob("*.csv")):
        if since and path.stem < since[:PART_LEN[kind]]:
            continue
        with path.open(newline="") as f:
            reader = csv.reader(f)
            next(reader, None)
            for r in reader:
                if (since and r[0] < since) or (keys is not None and r[1] not in keys):
                    continue
                row = {"date": r[0], "key": r[1]}
                for i, k in enumerate(fields[2:], start=2):
                    row[k] = _parse(r[i]) if i < len(r) else None
                yield row


def dates(kind):
    """Trading days present in the store."""
    out = set()
    folder = config.STORE / kind
    if folder.exists():
        for path in folder.glob("*.csv"):
            with path.open() as f:
                next(f, None)
                for line in f:
                    out.add(line[:10])
    return out


def prune(kind, before):
    """Drop partitions that end before a date."""
    folder = config.STORE / kind
    if folder.exists():
        for path in folder.glob("*.csv"):
            if path.stem < before[:PART_LEN[kind]]:
                path.unlink()


def read_flows():
    path = config.STORE / "flows.csv"
    out = {}
    if path.exists():
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                out[r["date"]] = {"date": r["date"], "fii": _parse(r["fii"]),
                                  "dii": _parse(r["dii"]), "fii_fut": _parse(r.get("fii_fut", ""))}
    return out


def add_flows(rows):
    """Upsert flow rows; a new row never erases a field an older row had."""
    merged = read_flows()
    for r in rows:
        old = merged.get(r["date"], {})
        merged[r["date"]] = {
            "date": r["date"], "fii": r.get("fii"), "dii": r.get("dii"),
            "fii_fut": r.get("fii_fut") if r.get("fii_fut") is not None else old.get("fii_fut"),
        }
    config.STORE.mkdir(parents=True, exist_ok=True)
    path = config.STORE / "flows.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["date", "fii", "dii", "fii_fut"])
        for d in sorted(merged):
            m = merged[d]
            w.writerow([d, _fmt(m["fii"]), _fmt(m["dii"]), _fmt(m["fii_fut"])])
    return merged


def read_actions():
    """{symbol: {ex-date: factor}} for every stored split and bonus."""
    path = config.STORE / "actions.csv"
    out = defaultdict(dict)
    if path.exists():
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                out[r["key"]][r["date"]] = float(r["factor"])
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
                                         "factor": _fmt(float(r["factor"])), "subject": r["subject"]}
    config.STORE.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, ["date", "key", "factor", "subject"], lineterminator="\n")
        w.writeheader()
        for key in sorted(merged):
            w.writerow(merged[key])


def load_state():
    path = config.STORE / "state.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    state.setdefault("closed", [])          # days NSE published no index file
    state.setdefault("no_bhav", [])         # trading days with no stock file
    state.setdefault("constituents", {})    # slug -> member list
    state.setdefault("constituents_at", "")
    state.setdefault("actions_through", "")  # splits and bonuses are stored up to here
    return state


def save_state(state):
    config.STORE.mkdir(parents=True, exist_ok=True)
    state["closed"] = sorted(set(state["closed"]))
    state["no_bhav"] = sorted(set(state["no_bhav"]))
    (config.STORE / "state.json").write_text(json.dumps(state, indent=1, sort_keys=True))
