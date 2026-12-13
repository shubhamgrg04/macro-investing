"""Fetchers for NSE's public filings and price files. Standard library only.

Financial results come from the exchange's own feeds, as filed by each company:
  - quarterly results, Mar 2017 to Dec 2024: XBRL files from the results feed
  - quarterly results before Mar 2017: the same feed's tabular data (no XBRL then)
  - from 2025: XBRL from SEBI's "Integrated Filing (Financials)" feed
Prices are NSE's daily bhavcopy, sampled at the last trading day of each week.
"""
import csv
import io
import json
import re
import urllib.parse
import zipfile
from datetime import date, datetime

from pipeline import sources as market

from . import config

get = market.get
FetchError = market.FetchError
CRORE = 1e7


class Session:
    """A cookie-carrying opener that has visited an NSE page, as its APIs require."""

    def __init__(self, page):
        self.page = page
        self.opener = market._opener()
        self.warm = False

    def json(self, url):
        if not self.warm:
            get(self.page, opener=self.opener, headers={"Accept": "text/html"})
            self.warm = True
        body = get(url, opener=self.opener, headers={"Referer": self.page, "Accept": "application/json"})
        if not body:
            return None
        try:
            return json.loads(body)
        except ValueError:
            # NSE answers an expired session with an HTML page: re-warm once and retry
            get(self.page, opener=self.opener, headers={"Accept": "text/html"})
            body = get(url, opener=self.opener, headers={"Referer": self.page})
            return json.loads(body) if body else None


def _day(s):
    """'31-Dec-2024', '30-SEP-2026' or '04-Feb-2025 22:54[:12]' -> date."""
    s = (s or "").strip()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.title() if "-" in s[:6] else s, fmt).date()
        except ValueError:
            continue
    return None


def _url_day(url):
    """The ddmmyyyy stamp NSE puts in filing file names, as a date."""
    m = re.search(r"_(\d{2})(\d{2})(20\d{2})\d{6}_", url or "")
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except ValueError:
        return None


def _months(start, end):
    return (end.year - start.year) * 12 + end.month - start.month + 1


# --- filing lists -----------------------------------------------------------

def results_list(symbol, session):
    """Quarterly results filed through the classic feed (up to about Dec 2024)."""
    rows = session.json(config.URL_RESULTS_LIST.format(sym=urllib.parse.quote(symbol))) or []
    out = []
    for r in rows:
        end, start = _day(r.get("toDate")), _day(r.get("fromDate"))
        if not end or end.isoformat() < config.FILINGS_FROM:
            continue
        xbrl = r.get("xbrl") or ""
        has_xbrl = xbrl.endswith(".xml")
        data_url = config.URL_RESULTS_DATA.format(qs=urllib.parse.urlencode({
            "index": "equities", "params": r.get("params", ""), "seq_id": r.get("seqNumber", ""),
            "industry": r.get("industry", ""), "frOldNewFlag": r.get("oldNewFlag", ""),
            "ind": r.get("reInd", ""), "format": r.get("format", "")}))
        out.append({
            "period_end": end.isoformat(),
            "months": _months(start, end) if start else 3,
            "basis": "C" if (r.get("consolidated") or "").startswith("Consolidated") else "S",
            "filed": (_day(r.get("filingDate")) or _day(r.get("broadCastDate")) or end).isoformat(),
            "src": "xbrl" if has_xbrl else "old",
            "url": xbrl if has_xbrl else data_url,
            "data_url": data_url,
            "cumulative": (r.get("cumulative") or "").lower().startswith("cumulative"),
            "bank": r.get("bank") or "",
        })
    return out


def integrated_list(symbol, session):
    """Results filed as SEBI Integrated Filing (Financials), from 2025."""
    out, page = [], 1
    while True:
        data = session.json(config.URL_INTEGRATED.format(sym=urllib.parse.quote(symbol), page=page)) or {}
        rows = data.get("data") or []
        for r in rows:
            end = _day(r.get("qe_Date"))
            xbrl = r.get("xbrl") or ""
            if not end or not xbrl.endswith(".xml"):
                continue
            out.append({
                "period_end": end.isoformat(), "months": 3,
                "basis": "C" if (r.get("consolidated") or "").startswith("Consolidated") else "S",
                "filed": (_day(r.get("broadcast_Date")) or _day(r.get("creation_Date"))
                          or _day(r.get("revised_Date")) or _url_day(xbrl) or end).isoformat(),
                "src": "xbrl", "url": xbrl, "data_url": None, "cumulative": False, "bank": "",
            })
        total = data.get("totalCount") or 0
        if not rows or page * 50 >= total or page >= 10:
            return out
        page += 1


# --- one filing -> numbers --------------------------------------------------

# Candidate XBRL elements for each figure, in order of preference. Element names are
# the same in the classic (in-bse-fin) and integrated (in-capmkt) taxonomies.
FLOW = {
    "revenue": ["RevenueFromOperations"],
    "pat": ["ProfitOrLossAttributableToOwnersOfParent",
            "ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates",
            "ProfitLossForPeriod", "ProfitLossForThePeriod",
            "ProfitLossAfterTaxAndExtraordinaryItems", "ProfitLossAfterTaxBeforeExtraordinaryItems"],
    "pbt": ["ProfitBeforeTax", "ProfitLossFromOrdinaryActivitiesBeforeTax", "ProfitLossBeforeTax"],
    "fin": ["FinanceCosts"],
    "dep": ["DepreciationDepletionAndAmortisationExpense"],
    "oi": ["OtherIncome"],
    "eps": ["BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
            "BasicEarningsLossPerShareFromContinuingOperations",
            "BasicEarningsPerShareAfterExtraordinaryItems",
            "BasicEarningsPerShareBeforeExtraordinaryItems"],
}
STANDALONE_PAT = ["ProfitLossForPeriod", "ProfitLossForThePeriod",
                  "ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates",
                  "ProfitOrLossAttributableToOwnersOfParent"]
BANK_REVENUE = ["Income"]   # banks file total income, not "revenue from operations"
INSURER_REVENUE = ["NetPremiumIncome", "GrossPremiumIncome", "Income"]
FIN_MARKERS = ("InterestEarned", "Advances", "Loans", "DebtSecurities", "Deposits")
FY_MONTHS = {6: 3, 9: 6, 12: 9, 3: 12}   # April-March year: months to date at each quarter end
FACT = re.compile(r"<([\w.-]+):(\w+)\b([^>]*)>([^<]*)</\1:\2>")
CONTEXT_REF = re.compile(r'contextRef="([^"]+)"')


def _facts(text):
    """{(element, context): text} for the plain (non-dimensional) contexts."""
    out = {}
    for m in FACT.finditer(text):
        ctx = CONTEXT_REF.search(m.group(3))
        if ctx and ctx.group(1) in ("OneD", "FourD", "OneI"):
            out.setdefault((m.group(2), ctx.group(1)), m.group(4).strip())
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _pick(values):
    """First non-zero figure: filings carry unused elements as zero placeholders."""
    vals = [v for v in values if v is not None]
    return next((v for v in vals if v != 0), vals[0] if vals else None)


def _eps_fallback(out, prefix):
    """EPS from profit and share count when a filing gives no per-share figure."""
    pat, paid, face = out.get(prefix + "pat"), out.get("paid_up"), out.get("face")
    if out.get(prefix + "eps") is None and pat is not None and paid and face:
        out[prefix + "eps"] = pat / (paid / face)


def parse_xbrl(body, url=""):
    """Numbers from one results XBRL file. Amounts in Rs crore, EPS in rupees.

    OneD is the quarter, FourD the year to date, OneI the balance-sheet date.
    """
    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
    f = _facts(text)

    def first(names, ctx, scale=True):
        v = _pick(_num(f.get((n, ctx))) for n in names)
        return None if v is None else (v / CRORE if scale else v)

    names = {n for n, _ in f}
    fin = any(m in names for m in FIN_MARKERS) or any(k in url for k in ("BANKING", "NBFC", "INSURANCE"))
    standalone = (f.get(("NatureOfReportStandaloneConsolidated", "OneD")) or "").lower().startswith("standalone")
    out = {"fin": 1 if fin else 0}
    for key, cands in FLOW.items():
        if key == "revenue" and "RevenueFromOperations" not in names:
            cands = INSURER_REVENUE if "NetPremiumIncome" in names else BANK_REVENUE
        if key == "pat" and standalone:
            cands = STANDALONE_PAT
        scale = key != "eps"
        out["q_" + key] = first(cands, "OneD", scale)
        out["y_" + key] = first(cands, "FourD", scale)
    out["y_cfo"] = first(["CashFlowsFromUsedInOperatingActivities"], "FourD")

    def total(*parts):
        vals = [first([p], "OneI") for p in parts]
        return sum(v for v in vals if v is not None) if any(v is not None for v in vals) else None

    owners = first(["EquityAttributableToOwnersOfParent"], "OneI")
    whole = first(["Equity"], "OneI")
    built = total("EquityShareCapital", "OtherEquity") if "OtherEquity" in names else None
    bank = total("Capital", "ReservesAndSurplus") if "ReservesAndSurplus" in names else None
    insurer = first(["ShareholdersFunds"], "OneI")
    out["equity"] = next((v for v in (whole, owners, built, bank, insurer) if v), None)
    out["equity_owners"] = next((v for v in (owners, whole, built, bank, insurer) if v), None)
    out["borrowings"] = total("BorrowingsNoncurrent", "BorrowingsCurrent", "Borrowings",
                              "DebtSecurities", "SubordinatedLiabilities") if out["equity"] else None
    # Annual results state reserves and paid-up capital even when no balance sheet is filed.
    reserves = first(["ReserveExcludingRevaluationReserves"], "FourD")
    out["reserves"] = reserves or None
    out["paid_up"] = first(["PaidUpValueOfEquityShareCapital", "PaidUpEquityShareCapital"], "FourD") or first(
        ["PaidUpValueOfEquityShareCapital", "PaidUpEquityShareCapital"], "OneD")
    out["face"] = first(["FaceValueOfEquityShareCapital"], "OneD", scale=False)
    for prefix in ("q_", "y_"):
        if out[prefix + "eps"] == 0 and out[prefix + "pat"]:
            out[prefix + "eps"] = None   # a zero placeholder beside a real profit
    _eps_fallback(out, "q_")
    _eps_fallback(out, "y_")

    start = _day(f.get(("DateOfStartOfReportingPeriod", "FourD")))
    end = _day(f.get(("DateOfEndOfReportingPeriod", "OneD"))) or _day(f.get(("DateOfEndOfReportingPeriod", "FourD")))
    out["ytd_months"] = _months(start, end) if start and end and start < end else None
    out["period_end"] = end.isoformat() if end else None
    nature = (f.get(("NatureOfReportStandaloneConsolidated", "OneD")) or "").lower()
    out["basis"] = "C" if nature.startswith("consolidated") else "S" if nature.startswith("standalone") else None
    return out


# Pre-2017 tabular results: field names in NSE's own data, values in Rs lakh.
OLD = {
    "revenue": ["re_net_sale"],
    "pat": ["re_pl_own_par", "re_con_pro_loss", "re_net_profit", "re_proloss_ord_act"],
    "pbt": ["re_pro_loss_bef_tax"],
    "fin": ["re_int_new"],
    "dep": ["re_depr_und_exp"],
    "oi": ["re_oth_inc_new", "re_oth_inc"],
    "eps": ["re_basic_eps_for_cont_dic_opr", "re_bsc_eps_bfr_exi", "re_basic_eps"],
}
OLD_BANK_REVENUE = ["re_tot_inc"]


def parse_old(data):
    """Numbers from one pre-XBRL result (the JSON behind NSE's results pop-up)."""
    res = (data or {}).get("resultsData2") or (data or {}).get("resultsData") or {}
    if isinstance(res, list):
        res = res[0] if res else {}
    bank = _num(res.get("re_int_earned")) is not None or (
        _num(res.get("re_tot_inc")) is not None and _num(res.get("re_net_sale")) is None)
    out = {"is_fin": 1 if bank else 0}
    for key, cands in OLD.items():
        if key == "revenue" and bank:
            cands = OLD_BANK_REVENUE
        val = _pick(_num(res.get(c)) for c in cands)
        out[key] = val if (val is None or key == "eps") else val / 100.0  # lakh -> crore
    paid, face = _num(res.get("re_pdup")), _num(res.get("re_face_val"))
    if out["pat"] is not None and paid and face:
        computed = out["pat"] / (paid / 100.0 / face)
        # no EPS filed, or one far from profit / shares (some old filings are off by 100x)
        if out["eps"] in (None, 0) or (computed and not 1 / 3 <= out["eps"] / computed <= 3):
            out["eps"] = computed
    return out


def _old_row(entry, data, row):
    vals = parse_old(data)
    if entry.get("bank") in ("B", "Y"):
        vals["is_fin"] = 1
    prefix = "q_" if entry["months"] == 3 else "y_"
    row["fin"] = vals.pop("is_fin")
    for k in ("paid_up", "face"):
        vals.pop(k, None)
    for k, v in vals.items():
        row[prefix + k] = v
    row["ytd_months"] = entry["months"]
    return row


def filing(entry, session):
    """Fetch and parse one listed filing. Returns stored rows (usually one)."""
    row = {k: entry[k] for k in ("period_end", "basis", "filed", "src", "url")}
    if entry["src"] != "xbrl":
        return [_old_row(entry, session.json(entry["url"]), row)]
    body = get(entry["url"], timeout=60)
    vals = parse_xbrl(body or b"", entry["url"])
    if entry.get("bank") in ("B", "F", "Y", "I"):
        vals["fin"] = 1
    # The file's own statement of its period and basis wins: NSE's list occasionally
    # links a later year's XBRL from an earlier quarter.
    end, basis = vals.pop("period_end", None), vals.pop("basis", None)
    mismatch = bool(end) and end != entry["period_end"]
    if end and end[5:7] in ("03", "06", "09", "12") and abs(int(end[:4]) - int(entry["period_end"][:4])) <= 2:
        row["period_end"] = end
    if basis:
        row["basis"] = basis
    if vals["ytd_months"] is None and any(vals.get("y_" + k) is not None for k in FLOW):
        vals["ytd_months"] = FY_MONTHS.get(int(row["period_end"][5:7]))
    row.update(vals)
    rows = [row]
    if mismatch and entry.get("data_url"):
        # recover the listed quarter from NSE's tabulated copy of the same filing
        listed = {k: entry[k] for k in ("period_end", "basis", "filed")}
        listed.update(src="old", url=entry["data_url"])
        rows.append(_old_row(entry, session.json(entry["data_url"]), listed))
    return rows


# --- prices -------------------------------------------------------------------

_RANK = {"EQ": 0, "BE": 1, "BZ": 2}


def _best_series(rows):
    best = {}
    for sym, series, close in rows:
        if series in _RANK and close and (sym not in best or _RANK[best[sym][0]] > _RANK[series]):
            best[sym] = (series, close)
    return best


def old_bhavcopy(day):
    """Closes for every NSE equity from the pre-July-2024 bhavcopy zip, or None."""
    mon = day.strftime("%b").upper()
    body = get(config.URL_OLD_BHAV.format(y=day.year, mon=mon, dd=day.strftime("%d")), timeout=60)
    if body is None:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            text = z.read(z.namelist()[0]).decode("utf-8", "replace")
    except zipfile.BadZipFile:
        return None  # NSE serves an HTML page for some missing days
    reader = csv.reader(io.StringIO(text))
    head = [h.strip() for h in next(reader)]
    col = {h: i for i, h in enumerate(head)}
    raw = []
    for r in reader:
        if len(r) > col["CLOSE"]:
            raw.append((r[col["SYMBOL"]].strip(), r[col["SERIES"]].strip(), _num(r[col["CLOSE"]])))
    best = _best_series(raw)
    return [{"date": day.isoformat(), "key": s, "close": v[1]} for s, v in best.items()] or None


def weekly_closes(day):
    """Every NSE equity's close on one day: the old file before July 2024, the new after."""
    if day.isoformat() <= config.OLD_BHAV_UNTIL:
        return old_bhavcopy(day)
    rows = market.bhavcopy(day)
    return [{"date": r["date"], "key": r["key"], "close": r["close"]} for r in rows] if rows else None


def benchmark_close(day):
    """The benchmark index close on one day, or None when NSE has no file."""
    rows = market.index_close(day)
    if rows is None:
        return None
    want = market_norm(config.BENCHMARK_INDEX)
    for r in rows:
        if market_norm(r["key"]) == want:
            return r["close"]
    return None


def market_norm(name):
    return " ".join(name.lower().split())


# --- reference lists ------------------------------------------------------------

def equity_list():
    """Every NSE-listed equity: [{symbol, name, series, listed, isin}]."""
    body = get(config.URL_EQUITY_LIST)
    if not body:
        raise FetchError("NSE equity list is empty")
    out = []
    for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig", "replace"))):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        listed = _day(r.get("DATE OF LISTING"))
        out.append({"symbol": r["SYMBOL"], "name": r.get("NAME OF COMPANY", ""),
                    "series": r.get("SERIES", ""), "isin": r.get("ISIN NUMBER", ""),
                    "listed": listed.isoformat() if listed else ""})
    return out


def symbol_changes():
    """NSE symbol renames: [{old, new, date}] (e.g. ZOMATO -> ETERNAL on 2025-04-09)."""
    body = get(config.URL_SYMBOL_CHANGES)
    if not body:
        raise FetchError("NSE symbol-change list is empty")
    out = []
    for r in csv.reader(io.StringIO(body.decode("utf-8-sig", "replace"))):
        if len(r) < 4 or r[1].strip().upper() == "OLD SYMBOL":
            continue
        day = _day(r[3])
        if day:
            out.append({"old": r[1].strip(), "new": r[2].strip(), "date": day.isoformat()})
    return out


constituents = market.constituents


def action_factor(subject):
    """Share-count multiplier for a corporate-action subject. NSE joins a bonus and a split
    on the same ex-date into one subject ("Bonus 1:1/Face Value Split ... Rs 10 To Rs 2"),
    so each part is parsed and the factors multiplied."""
    total, found = 1.0, False
    for part in re.split(r";|/(?=\s*(?:bonus|face|split|sub))", subject, flags=re.I):
        f = market._action_factor(part)
        if f:
            total *= f
            found = True
    return total if found else None


def corporate_actions(start, end):
    rows = market.corporate_actions(start, end)
    for r in rows:
        r["factor"] = action_factor(r["subject"]) or r["factor"]
    return rows


def last_trading_day_of_week(friday, fetch):
    """Walk back from Friday to Monday until a file exists. Returns (day, rows) or (None, None)."""
    for back in range(5):
        day = date.fromordinal(friday.toordinal() - back)
        rows = fetch(day)
        if rows:
            return day, rows
    return None, None
