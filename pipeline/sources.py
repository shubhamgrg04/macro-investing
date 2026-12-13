"""Fetchers for the public data the dashboard is built from. Standard library only."""
import csv
import http.cookiejar
import io
import json
import re
import time
import urllib.error
import urllib.request

from . import config

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")


class FetchError(Exception):
    pass


def _opener():
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


_shared = _opener()


def get(url, opener=None, headers=None, retries=3, timeout=40):
    """Return the body, or None on 404. Raises FetchError once retries run out."""
    opener = opener or _shared
    req_headers = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
    req_headers.update(headers or {})
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last = e
        except Exception as e:  # timeouts, resets, DNS
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise FetchError("%s: %s" % (url, last))


def _num(s):
    s = (s or "").strip().replace(",", "")
    if s in ("", "-", "NA", "nan"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def index_close(day):
    """All NSE indices for one day: close, P/E, P/B, dividend yield, turnover.

    Returns None when NSE has no file for the day (holiday, or not published yet).
    """
    body = get(config.URL_INDEX_CLOSE.format(d=day))
    if body is None:
        return None
    rows = []
    for r in csv.DictReader(io.StringIO(body.decode("utf-8", "replace"))):
        r = {(k or "").strip(): v for k, v in r.items()}
        close = _num(r.get("Closing Index Value"))
        if close is None:
            continue
        rows.append({
            "date": day.isoformat(), "key": r["Index Name"].strip(), "close": close,
            "pe": _num(r.get("P/E")), "pb": _num(r.get("P/B")), "dy": _num(r.get("Div Yield")),
            "turnover": _num(r.get("Turnover (Rs. Cr.)")),
        })
    if not rows:
        raise FetchError("index close file for %s has no rows" % day)
    return rows


def bhavcopy(day):
    """Every NSE equity for one day: close, previous close, turnover, delivery %."""
    body = get(config.URL_BHAV.format(d=day), timeout=90)
    if body is None:
        return None
    best = {}
    reader = csv.reader(io.StringIO(body.decode("utf-8", "replace")))
    head = [h.strip() for h in next(reader)]
    col = {h: i for i, h in enumerate(head)}
    rank = {"EQ": 0, "BE": 1, "BZ": 2}
    for r in reader:
        if len(r) < len(head):
            continue
        series = r[col["SERIES"]].strip()
        if series not in rank:
            continue
        sym = r[col["SYMBOL"]].strip()
        close, prev = _num(r[col["CLOSE_PRICE"]]), _num(r[col["PREV_CLOSE"]])
        if not close or not prev:
            continue
        if sym in best and rank[best[sym][0]] <= rank[series]:
            continue
        best[sym] = (series, {
            "date": day.isoformat(), "key": sym, "close": close, "prev": prev,
            "turnover": _num(r[col["TURNOVER_LACS"]]), "deliv": _num(r[col["DELIV_PER"]]),
        })
    if not best:
        raise FetchError("bhavcopy for %s has no equity rows" % day)
    return [v[1] for v in best.values()]


def constituents(slug):
    """Members of an index: [{symbol, name, industry}], or None if NSE has no list."""
    body = get(config.URL_CONSTITUENTS.format(slug=slug))
    if body is None:
        return None
    out = []
    for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig", "replace"))):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if r.get("Symbol"):
            out.append({"symbol": r["Symbol"], "name": r.get("Company Name", ""),
                        "industry": r.get("Industry", "")})
    return out or None


def flows_nse():
    """Latest day's FII and DII net buying in the cash market (Rs crore), from NSE."""
    opener = _opener()
    get(config.URL_NSE_HOME, opener=opener, headers={"Accept": "text/html"})
    body = get(config.URL_NSE_FLOWS, opener=opener, headers={"Referer": config.URL_NSE_HOME})
    if not body:
        return []
    by_date = {}
    for r in json.loads(body):
        d = time.strftime("%Y-%m-%d", time.strptime(r["date"], "%d-%b-%Y"))
        row = by_date.setdefault(d, {"date": d})
        net = _num(r.get("netValue"))
        if r["category"].upper().startswith("FII"):
            row["fii"] = net
        elif r["category"].upper().startswith("DII"):
            row["dii"] = net
    return [r for r in by_date.values() if "fii" in r and "dii" in r]


def flows_moneycontrol():
    """About 30 trading days of FII/DII cash flows plus FII index-futures flows."""
    body = get(config.URL_MC_FLOWS, headers={"Accept": "text/html"})
    if not body:
        return []
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                  body.decode("utf-8", "replace"), re.S)
    if not m:
        raise FetchError("moneycontrol page layout changed: no embedded data")
    data = json.loads(m.group(1))["props"]["pageProps"]["FiiDiiData"]["fiiDiiData"]
    out = []
    for r in data:
        fii, dii = _num(r.get("fiiCM")), _num(r.get("diiCM"))
        if fii is None or dii is None or not re.match(r"\d{4}-\d\d-\d\d$", r.get("date", "")):
            continue
        out.append({"date": r["date"], "fii": fii, "dii": dii,
                    "fii_fut": _num(r.get("fiiIdxFut"))})
    return out


def _action_factor(subject):
    """Share-count multiplier implied by a split or bonus, or None for anything else."""
    text = subject.lower()
    if "ncrps" in text or "debenture" in text or "preference" in text:
        return None  # bonus paid in another instrument: the share count is unchanged
    m = re.search(r"bonus\s+(\d+)\s*:\s*(\d+)", text)
    if m and int(m.group(2)):
        return (int(m.group(1)) + int(m.group(2))) / int(m.group(2))
    if "split" in text or "sub-division" in text:
        m = re.search(r"from\s+r[es]\.?\s*([\d.]+).*?to\s+r[es]\.?\s*([\d.]+)", text)
        if m and float(m.group(2).rstrip(".") or 0):
            return float(m.group(1).rstrip(".")) / float(m.group(2).rstrip("."))
    return None


def corporate_actions(start, end):
    """Splits and bonuses with an ex-date in [start, end]: [{date, key, factor, subject}].

    The bhavcopy is not restated for these, so prices before the ex-date have to be
    divided by the factor to be comparable with prices after it.
    """
    opener = _opener()
    get(config.URL_NSE_ACTIONS_PAGE, opener=opener, headers={"Accept": "text/html"})
    body = get(config.URL_NSE_ACTIONS.format(a=start, b=end), opener=opener,
               headers={"Referer": config.URL_NSE_ACTIONS_PAGE})
    out = {}
    for r in json.loads(body or "[]"):
        factor = _action_factor(r.get("subject", ""))
        if not factor or factor == 1 or r.get("series") not in ("EQ", "BE", "BZ"):
            continue
        day = time.strftime("%Y-%m-%d", time.strptime(r["exDate"], "%d-%b-%Y"))
        key = (day, r["symbol"])
        if key in out:  # a split and a bonus on the same day compound
            out[key]["factor"] *= factor
            out[key]["subject"] += "; " + r["subject"]
        else:
            out[key] = {"date": day, "key": r["symbol"], "factor": factor, "subject": r["subject"]}
    return list(out.values())
