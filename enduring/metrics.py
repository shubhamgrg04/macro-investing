"""Pure calculations: filings -> quarterly figures -> scored grid cells. No I/O.

Conventions
  - A quarter is named by its last day ("2024-03-31").
  - Fiscal years run April to March and are named by the year they end in (FY2024).
  - Amounts are Rs crore, rates are percent.
  - Each figure is computed within one reporting basis (consolidated "C" or
    standalone "S"), so a growth rate never compares one basis with the other.
    Where both exist the consolidated figure is used.
"""
import math
from bisect import bisect_right
from datetime import date, timedelta

from . import config

KEYS = ("revenue", "pat", "pbt", "fin", "dep", "oi", "eps")
Q_MONTH_END = {3: 31, 6: 30, 9: 30, 12: 31}


# --- calendar ---------------------------------------------------------------

def d(iso):
    return date.fromisoformat(iso)


def quarter_end(day):
    """Last day of the calendar quarter containing `day`."""
    m = ((day.month - 1) // 3 + 1) * 3
    return date(day.year, m, Q_MONTH_END[m])


def qshift(q, n):
    """The quarter n quarters after (or before, n < 0) quarter-end `q` (ISO strings)."""
    day = d(q)
    idx = day.year * 4 + (day.month - 1) // 3 + n
    y, k = divmod(idx, 4)
    m = (k + 1) * 3
    return date(y, m, Q_MONTH_END[m]).isoformat()


def fy_of(day):
    """Fiscal year (April-March) containing `day`, named by its ending year."""
    return day.year + 1 if day.month >= 4 else day.year


def fy_bounds(fy):
    return date(fy - 1, 4, 1), date(fy, 3, 31)


def month_end(year, month):
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return nxt - timedelta(days=1)


# --- corporate actions ------------------------------------------------------

def factor_after(actions, iso):
    """Product of split/bonus factors with an ex-date after `iso` (to restate older figures)."""
    f = 1.0
    for ex, factor in actions:
        if ex > iso:
            f *= factor
    return f


def adjust_prices(points, actions):
    """[(date, close)] -> closes restated to today's share count."""
    return [(day, close / factor_after(actions, day)) for day, close in points]


# --- filings -> quarters ----------------------------------------------------

def merge_filings(rows, actions):
    """{basis: {quarter: record}}. Later filings fill or override earlier ones field by field.

    EPS is restated for splits and bonuses whose ex-date fell after the filing.
    `filed` keeps the first filing date: when the market first knew the quarter.
    """
    out = {"C": {}, "S": {}}
    for row in sorted(rows, key=lambda r: (r["filed"], r["url"])):
        f = factor_after(actions, row["filed"])
        row = _drop_copied_ytd(_check_ytd(dict(row)))
        for k in ("q_eps", "y_eps"):
            if row.get(k) is not None:
                row[k] = row[k] / f
        recs = out.setdefault(row["basis"], {})
        rec = recs.setdefault(row["period_end"], {"q": row["period_end"], "filed": row["filed"],
                                                   "basis": row["basis"], "ytd_months": None})
        has_ytd = any(row.get("y_" + k) is not None for k in KEYS + ("cfo",))
        for k, v in row.items():
            if k in ("period_end", "basis", "filed", "ytd_months") or v is None:
                continue
            rec[k] = v
        if row.get("ytd_months") and (has_ytd or rec["ytd_months"] is None):
            rec["ytd_months"] = int(row["ytd_months"])
    for recs in out.values():
        _drop_scale_errors(recs)
        _derive_quarters(recs)
        _fix_eps_scale(recs)
        _fill_gaps(recs)
    _fix_eps_cross(out["C"], out["S"])
    return out


FY_MONTHS = {6: 3, 9: 6, 12: 9, 3: 12}   # April-March year: months to date at each quarter end


def _check_ytd(row):
    """A filer's fiscal-year start date is sometimes wrong (a 9-month total marked as 12).
    When it disagrees with the April-March convention, keep whichever the ratio of the
    year-to-date revenue to the quarter's supports."""
    ytd, conv = row.get("ytd_months"), FY_MONTHS.get(int(row["period_end"][5:7]))
    q, y = row.get("q_revenue"), row.get("y_revenue")
    if ytd and conv and ytd != conv and q and y and q > 0 and y > 0:
        implied = 3.0 * y / q
        if abs(math.log(implied / conv)) < abs(math.log(implied / ytd)):
            row["ytd_months"] = conv
    return row


def _drop_copied_ytd(row):
    """Some filers repeat the quarter's figures in the year-to-date column. A 6-, 9- or
    12-month total equal to one quarter's is not a year to date: drop those columns."""
    ytd = row.get("ytd_months")
    if ytd and ytd > 3:
        copied = [k for k in KEYS if row.get("q_" + k) not in (None, 0) and row.get("y_" + k) is not None
                  and abs(row["y_" + k] - row["q_" + k]) <= 1e-6 * abs(row["q_" + k])]
        if "revenue" in copied or "pat" in copied:   # the whole column is a copy
            for kk in KEYS + ("cfo",):
                row["y_" + kk] = None
            row["ytd_months"] = None
        for k in copied:                              # or just some figures in it
            row["y_" + k] = None
    return row


def _qindex(q):
    day = d(q)
    return day.year * 4 + (day.month - 1) // 3


def _drop_scale_errors(recs):
    """A filing whose revenue is 20 times smaller or larger than its neighbours' was filed
    in the wrong unit (it happens): discard its amounts rather than guess the unit."""
    for q in sorted(recs):
        v = recs[q].get("q_revenue")
        if not v or v <= 0:
            continue
        near = [recs.get(qshift(q, k), {}).get("q_revenue") for k in (-4, -1, 1, 4)]
        near = [x for x in near if x and x > 0]
        if len(near) < 2:
            continue
        mid = median(near)
        if v * 20 < mid or v > mid * 20:
            rec = recs[q]
            for k in list(rec):
                if (k.startswith(("q_", "y_")) and k not in ("q_eps", "y_eps")) or k in (
                        "equity", "equity_owners", "borrowings", "reserves", "paid_up"):
                    rec[k] = None
            rec["ytd_months"], rec["suspect"] = None, True


def _fix_eps_scale(recs):
    """An EPS ten times or more away from the neighbouring quarters' while profit is in line
    with theirs was filed in the wrong unit (seen in pre-2017 results: 100x). Recompute it
    from profit and the neighbours' share count."""
    for q, r in recs.items():
        e, p = r.get("Q_eps"), r.get("Q_pat")
        if not e or not p:
            continue
        near = [recs.get(qshift(q, k), {}) for k in (-4, -2, -1, 1, 2, 4)]
        near = [(n["Q_eps"], n["Q_pat"]) for n in near if n.get("Q_eps") and n.get("Q_pat") and n["Q_eps"] * n["Q_pat"] > 0]
        if len(near) < 3:   # with three or more, one bad neighbour cannot move the median
            continue
        eps_ratio = abs(e) / median(abs(x) for x, _ in near)
        pat_ratio = abs(p) / median(abs(y) for _, y in near)
        if (eps_ratio > 10 or eps_ratio < 0.1) and 1 / 3 < pat_ratio < 3:
            r["Q_eps"] = p / median(y / x for x, y in near)
            if r.get("q_eps") is not None:
                r["q_eps"] = r["Q_eps"]
            r["eps_fixed"] = True


def _shares_near(recs, q):
    """Median share count implied (profit / EPS) by the quarters around q, or None."""
    vals = []
    for k in (-4, -2, -1, 1, 2, 4):
        n = recs.get(qshift(q, k), {})
        e, p = n.get("Q_eps"), n.get("Q_pat")
        if e and p and abs(e) >= 0.5 and e * p > 0:
            vals.append(p / e)
    return median(vals) if len(vals) >= 3 else None


def _fix_eps_cross(cons, solo):
    """A consolidated EPS out of line with the standalone one for the same quarter, while the
    two profits agree, and out of line with its own neighbouring quarters' share count, is a
    filer error (seen: consolidated EPS filed at twice the standalone). Restate it as the
    standalone EPS scaled by the ratio of the profits."""
    for q, c in cons.items():
        s = solo.get(q)
        if not s:
            continue
        own = _shares_near(cons, q)
        for ek, pk in (("Q_eps", "Q_pat"), ("y_eps", "y_pat")):
            ce, se, cp, sp = c.get(ek), s.get(ek), c.get(pk), s.get(pk)
            if None in (ce, se, cp, sp) or sp == 0 or ce == 0 or abs(se) < 0.5:
                continue
            profits = cp / sp
            consolidated_off = own is not None and not 0.6 <= (cp / ce) / own <= 1 / 0.6
            if consolidated_off and 0.75 <= profits <= 1.33 and not 0.6 <= (ce / se) / profits <= 1 / 0.6:
                c[ek] = se * profits
                if ek == "Q_eps" and c.get("q_eps") is not None:
                    c["q_eps"] = c[ek]
                c["eps_fixed"] = True


def _derive_quarters(recs):
    """Fill each quarter's own figures (Q_*), from the quarter column or from year-to-date
    differences when a filing gave only cumulative figures."""
    for q in sorted(recs):
        rec = recs[q]
        ytd = rec.get("ytd_months")
        prev = recs.get(qshift(q, -1), {})
        for k in KEYS:
            v = rec.get("q_" + k)
            if v is None and rec.get("y_" + k) is not None and ytd:
                if ytd == 3:
                    v = rec["y_" + k]
                elif k != "eps" and prev.get("ytd_months") == ytd - 3 and prev.get("y_" + k) is not None:
                    v = rec["y_" + k] - prev["y_" + k]
            rec["Q_" + k] = v


def _fill_gaps(recs):
    """Rebuild a quarter that was never filed (or never listed by NSE) from the next
    quarter's year-to-date figures: Q = YTD(next) - Q(next) - earlier quarters of the year."""
    if not recs:
        return
    q, last = min(recs), max(recs)
    while q < last:
        q = qshift(q, 1)
        nxt = recs.get(qshift(q, 1))
        have = q in recs and any(recs[q].get("Q_" + k) is not None for k in KEYS)
        if have or not nxt or not nxt.get("ytd_months") or nxt["ytd_months"] < 6:
            continue
        before = [recs.get(qshift(q, -k)) for k in range(1, nxt["ytd_months"] // 3 - 1)]
        if any(b is None for b in before):
            continue
        rec = dict(recs.get(q) or {"q": q, "filed": nxt["filed"], "basis": nxt["basis"],
                                   "ytd_months": None, "url": nxt.get("url", "")})
        rec["derived"] = True
        rec["filed"] = max(rec["filed"], nxt["filed"])
        for k in KEYS:
            parts = [nxt.get("y_" + k), nxt.get("Q_" + k)] + [b.get("Q_" + k) for b in before]
            rec["Q_" + k] = None if any(v is None for v in parts) else parts[0] - sum(parts[1:])
        if any(rec["Q_" + k] is not None for k in KEYS):
            recs[q] = rec


def ttm(recs, q, k):
    """Trailing-12-month total of figure k at quarter q, or None."""
    rec = recs.get(q)
    if rec is None:
        return None
    vals = [recs.get(qshift(q, -i), {}).get("Q_" + k) for i in range(4)]
    quarters = sum(vals) if all(v is not None for v in vals) else None
    if rec.get("ytd_months") == 12 and rec.get("y_" + k) is not None:
        fy = rec["y_" + k]
        # trust the audited full year, unless its profit has the opposite sign to its own
        # profit before tax by a wide margin (a sign error seen in real filings)
        pbt = rec.get("y_pbt")
        if (k == "pat" and quarters is not None and pbt is not None and fy * pbt < 0
                and abs(fy) > 0.5 * abs(pbt)):
            return quarters
        return fy
    if quarters is not None:
        return quarters
    ytd = rec.get("ytd_months")
    if ytd in (3, 6, 9) and rec.get("y_" + k) is not None:
        fy = recs.get(qshift(q, -ytd // 3), {})
        ago = recs.get(qshift(q, -4), {})
        if (fy.get("ytd_months") == 12 and fy.get("y_" + k) is not None
                and ago.get("ytd_months") == ytd and ago.get("y_" + k) is not None):
            return rec["y_" + k] + fy["y_" + k] - ago["y_" + k]
    return None


def known_on(recs, q):
    """The date a trailing figure at q was public: the latest first-filing date among the
    four quarters it is built from."""
    dates = [recs[qq]["filed"] for qq in (qshift(q, -i) for i in range(4)) if qq in recs and recs[qq].get("filed")]
    return max(dates) if dates else None


def balance(recs, q, field):
    """A balance-sheet figure at q, or at the previous quarter (balance sheets are half-yearly)."""
    for qq in (q, qshift(q, -1)):
        v = recs.get(qq, {}).get(field)
        if v is not None:
            return v
    return None


def net_worth(recs, q):
    """Shareholders' equity at q: from a filed balance sheet, else from the paid-up capital
    and reserves stated in the latest annual result within the past year."""
    v = balance(recs, q, "equity_owners")
    if v is not None:
        return v
    for k in range(4):
        rec = recs.get(qshift(q, -k), {})
        if rec.get("ytd_months") == 12 and rec.get("reserves") and rec.get("paid_up"):
            return rec["reserves"] + rec["paid_up"]
    return None


def growth(now, before):
    if now is None or before is None or before <= 0:
        return None
    return (now / before - 1) * 100


def _average(now, ago):
    if now is not None and now > 0:
        return (now + ago) / 2 if ago and ago > 0 else now
    return ago if ago and ago > 0 else None


def return_on_capital(recs, q, fin):
    """(percent, "ROCE" | "RoE") or (None, None).

    ROCE = trailing profit before interest and tax / average (equity + borrowings), for
    non-financial companies whose filings include a balance sheet (from late 2022).
    Otherwise RoE = trailing profit / average shareholders' equity, which is also how
    the authors' earlier screens judged every company, and the standard for lenders.
    """
    if not fin:
        pbt = ttm(recs, q, "pbt")
        files_debt = any(r.get("borrowings") is not None for r in recs.values())

        def capital(qq):
            eq = balance(recs, qq, "equity")
            if eq is None:
                return None
            debt = balance(recs, qq, "borrowings")
            if debt is None and files_debt:
                return None   # a balance sheet without its borrowings line: capital unknown
            return eq + (debt or 0.0)
        now, ago = capital(q), capital(qshift(q, -4))
        if pbt is not None and now is not None:
            if now <= 0 or (ago is not None and ago <= 0):
                return None, "nm"
            return (pbt + (ttm(recs, q, "fin") or 0.0)) / _average(now, ago) * 100, "ROCE"
    profit = ttm(recs, q, "pat")
    now, ago = net_worth(recs, q), net_worth(recs, qshift(q, -4))
    if profit is not None and ((now is not None and now <= 0) or (ago is not None and ago <= 0)):
        return None, "nm"   # negative net worth: a return on it means nothing
    base = _average(now, ago)
    if profit is None or base is None:
        return None, None
    return profit / base * 100, "RoE"


def cash_conversion(rec):
    """Operating cash flow / EBITDA for a full fiscal year, from its year-end filing."""
    if rec.get("ytd_months") != 12 or rec.get("y_cfo") is None or rec.get("y_pbt") is None:
        return None
    ebitda = rec["y_pbt"] + (rec.get("y_fin") or 0) + (rec.get("y_dep") or 0) - (rec.get("y_oi") or 0)
    if ebitda <= 0:
        return None
    return rec["y_cfo"] / ebitda * 100


def quarter_metrics(recs, fin):
    """{quarter: {...}} for one basis."""
    out = {}
    for q in sorted(recs):
        ago = qshift(q, -4)
        rev, eps, pat = ttm(recs, q, "revenue"), ttm(recs, q, "eps"), ttm(recs, q, "pat")
        eps_g = growth(eps, ttm(recs, ago, "eps"))
        eps_from = "eps"
        roc, roc_kind = return_on_capital(recs, q, fin)
        if eps is None:  # no per-share figure filed: fall back to profit growth
            eps_g, eps_from = growth(pat, ttm(recs, ago, "pat")), "pat"
        cur = eps if eps_from == "eps" else pat
        rev_prev = ttm(recs, ago, "revenue")
        eps_prev = ttm(recs, ago, "eps") if eps_from == "eps" else ttm(recs, ago, "pat")
        out[q] = {
            "rev_ttm": rev, "pat_ttm": pat, "eps_ttm": eps, "rev_prev": rev_prev, "eps_prev": eps_prev,
            "rev_g": growth(rev, rev_prev),
            "eps_g": eps_g, "eps_from": eps_from,
            "roc": roc, "roc_kind": roc_kind,
            "eps_nm": cur is not None and eps_prev is not None and eps_prev <= 0,
            "cash": None if fin else cash_conversion(recs[q]),
            "filed": recs[q]["filed"], "known": known_on(recs, q), "url": recs[q].get("url", ""),
        }
    return out


METRICS = ("rev_ttm", "pat_ttm", "eps_ttm", "rev_g", "eps_g", "roc", "cash")
GROWTH_BASE = {"rev_g": ("rev_ttm", "rev_prev"), "eps_g": ("eps_prev",)}


def combine(by_basis):
    """Per quarter, each metric from the consolidated figures when present, else standalone."""
    cons, solo = by_basis.get("C", {}), by_basis.get("S", {})
    out = {}
    for q in sorted(set(cons) | set(solo)):
        c, s = cons.get(q, {}), solo.get(q, {})
        rec = {"q": q, "basis": {}}
        for m in METRICS:
            # a consolidated growth rate that is undefined (base year a loss) stays undefined:
            # swapping in the standalone rate would answer a different question
            has_base = m in GROWTH_BASE and all(c.get(b) is not None for b in GROWTH_BASE[m])
            if c.get(m) is not None or has_base:
                rec[m], rec["basis"][m] = c[m], "C"
            elif s.get(m) is not None:
                rec[m], rec["basis"][m] = s[m], "S"
            else:
                rec[m] = None
        src = c if c else s
        rec["filed"], rec["url"] = src.get("filed"), src.get("url", "")
        rec["eps_from"] = (c if rec["basis"].get("eps_g") == "C" else s).get("eps_from", "eps")
        rec["roc_kind"] = (c if rec["basis"].get("roc") == "C" or c.get("roc_kind") == "nm" else s).get("roc_kind")
        rec["eps_nm"] = bool((c if rec["basis"].get("eps_g") == "C" else s).get("eps_nm"))
        out[q] = rec
    return out


# --- GDP ----------------------------------------------------------------------

def gdp_for_ttm(q, gdp):
    """India's nominal GDP growth over the 12 months to quarter q, blending fiscal years
    by how many of those months fall in each. Returns (growth, note)."""
    day = d(q)
    fy = fy_of(day)
    if day.month not in FY_MONTHS:
        return None, ""
    w = FY_MONTHS[day.month] / 12.0
    g1, g0, note = gdp.get(fy), gdp.get(fy - 1), ""
    if g1 is None and g0 is not None:
        g1, note = g0, "FY%d GDP not yet published; FY%d used" % (fy, fy - 1)
    if g1 is None:
        return None, ""
    if w == 1.0:
        return g1, note
    if g0 is None:
        return None, ""
    return w * g1 + (1 - w) * g0, note


# --- prices -------------------------------------------------------------------

def price_series(points, bench):
    """Weekly records with drawdown and 12-month return against the benchmark."""
    dates = [p[0] for p in points]
    out, peak = [], None
    for i, (day, close) in enumerate(points):
        peak = close if peak is None else max(peak, close)
        rec = {"d": day, "close": close, "dd": (close / peak - 1) * 100, "rel": None, "ret": None}
        target = (d(day) - timedelta(days=364)).isoformat()
        j = bisect_right(dates, target) - 1
        if j >= 0 and (d(target) - d(dates[j])).days <= 21:
            ret = (close / points[j][1] - 1) * 100
            rec["ret"] = ret
            b_now, b_then = bench.get(day), bench.get(dates[j])
            if b_now and b_then:
                rec["rel"] = ret - (b_now / b_then - 1) * 100
        out.append(rec)
    return out


def eps_timeline(by_basis_metrics):
    """[(filed, quarter, basis, eps_ttm)] sorted by filing date: what the market knew when."""
    events = []
    for basis, qm in by_basis_metrics.items():
        for q, m in qm.items():
            when = m.get("known") or m.get("filed")
            if m.get("eps_ttm") is not None and when:
                events.append((when, q, basis, m["eps_ttm"]))
    events.sort()
    return events


def pe_series(weeks, events):
    """P/E at each weekly point using the latest trailing EPS filed by then (consolidated
    preferred for the same quarter). Loss-making periods get None and `loss`: True."""
    best, i = None, 0
    for w in weeks:
        while i < len(events) and events[i][0] <= w["d"]:
            filed, q, basis, eps = events[i]
            if best is None or q > best[0] or (q == best[0] and basis == "C"):
                best = (q, basis, eps)
            i += 1
        w["pe"], w["loss"] = None, False
        if best is not None:
            if best[2] > 0:
                w["pe"] = w["close"] / best[2]
            else:
                w["loss"] = True
    return weeks


def median(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    n = len(vals)
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2


# --- scoring ------------------------------------------------------------------

def clamp(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, x))


def level(score):
    """Score in [-1, 1] -> colour step: 1..4 desired, -1..-4 undesired, 0 neutral."""
    if score is None:
        return None
    if score >= 0:
        return 1 + min(3, int(score * 4))
    return -(1 + min(3, int(-score * 4)))


def score(row, value, extra=None):
    """How far a value sits past (or short of) the row's hurdle, in [-1, 1]."""
    if row == "dd":
        depth, roc = -value, extra
        if depth < config.DRAWDOWN_TRIGGER:
            return 0.0  # no crisis: neutral
        mag = clamp((depth - config.DRAWDOWN_TRIGGER) / 40.0, 0, 1)  # 20% -> weakest, 50%+ -> strongest
        if roc is None:
            return 0.0
        return mag if roc >= config.HURDLE_ROC else -mag
    if value is None:
        return None
    if row == "roc":
        return clamp((value - config.HURDLE_ROC) / 15.0)
    if row == "rev":
        return clamp((value - config.HURDLE_REVENUE) / 12.0)
    if row == "eps":
        return clamp((value - config.HURDLE_EPS) / 12.0)
    if row == "gdp":
        return clamp(value / 10.0)
    if row == "rel":
        return clamp(value / 30.0)
    if row == "cash":
        return clamp((value - config.CASH_CONVERSION) / 30.0)
    if row == "val":
        ratio = value  # P/E divided by its own median
        return clamp(-math.log2(ratio)) if ratio > 0 else -1.0
    raise ValueError(row)


def cell_level(row, value, extra=None):
    """Colour step for one cell: like level(), but a crisis-test cell with no deep fall
    (or no return-on-capital reading to judge it by) is neutral, not 'just clears'."""
    if row == "dd" and value is not None:
        if -value < config.DRAWDOWN_TRIGGER or extra is None:
            return 0
    return level(score(row, value, extra))


def cagr(first, last, years):
    if first is None or last is None or first <= 0 or last <= 0 or years <= 0:
        return None
    return ((last / first) ** (1.0 / years) - 1) * 100
