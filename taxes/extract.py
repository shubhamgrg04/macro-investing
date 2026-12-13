"""Turn the government's published files into the tidy CSVs in data/tax/.

    python3 -m taxes.extract              fetch any missing originals, then re-extract every table
    python3 -m taxes.extract --no-fetch   use only the files already in data/tax/raw

This is the one step that needs a third-party package: the originals are PDFs, and
reading their tables needs pdfplumber (pip install pdfplumber). It only has to run when
a new edition comes out. Building the page (python3 -m taxes.build) reads the CSVs and
needs nothing beyond the standard library.

Every extracted table is checked against its own published totals (components against
the total column, gross less refunds against net, rows against the "Total" row) and the
run stops if one does not reconcile.
"""
import argparse
import csv
import hashlib
import html
import re
import sys
import urllib.request
import zipfile
from datetime import date
from xml.etree import ElementTree

from . import config

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


class Mismatch(Exception):
    """A table that does not add up to its own published total."""


# --- fetching -----------------------------------------------------------------------

def _download(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def _looks_right(body, kind):
    if kind in ("pdf", "release_pdf"):
        return body[:5] == b"%PDF-"
    if kind == "xlsx":
        return body[:2] == b"PK"
    return b"<" in body[:2000]


def fetch(only_missing=True):
    config.RAW.mkdir(parents=True, exist_ok=True)
    for sid, src in config.SOURCES.items():
        path = config.RAW / src["file"]
        if only_missing and path.exists():
            continue
        for url in [src["url"], src.get("fallback")]:
            if not url:
                continue
            try:
                body = _download(url)
            except Exception as e:  # the department's site refuses scripts; try the archive
                log("  ! %s: %s" % (sid, e))
                continue
            if _looks_right(body, src["kind"]):
                path.write_bytes(body)
                log("  fetched %s (%d KB)" % (src["file"], len(body) // 1024))
                break
        else:
            log("  ! could not fetch %s" % sid)


def write_sources():
    rows = []
    for sid, src in config.SOURCES.items():
        path = config.RAW / src["file"]
        body = path.read_bytes() if path.exists() else b""
        rows.append({"id": sid, "file": src["file"], "title": src["title"], "url": src["url"],
                     "copy": src.get("fallback") or "", "reproduced": "yes" if src.get("reproduced") else "",
                     "sha256": hashlib.sha256(body).hexdigest() if body else "", "bytes": len(body)})
    _write("sources.csv", rows)


# --- small helpers ------------------------------------------------------------------

def num(s):
    """'4,73, 179' / '1,21,3 33.03' / '-' / '0.49%*' -> float or None."""
    if s is None:
        return None
    s = str(s).replace("−", "-").replace("₹", "")
    s = re.sub(r"[\s,*#@%]", "", s)
    if s in ("", "-", "--", "n.a", "na", "NA"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _write(name, rows):
    path = config.DATA / name
    if not rows:
        raise Mismatch("%s: nothing extracted" % name)
    fields = list(rows[0].keys())
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: _fmt(r.get(k)) for k in fields})
    log("  wrote %s (%d rows)" % (name, len(rows)))


def _fmt(v):
    if isinstance(v, float):
        return ("%.2f" % v).rstrip("0").rstrip(".") if v != int(v) else str(int(v))
    return "" if v is None else v


# Errors in the published tables themselves, kept as printed and named here so that any
# other mismatch still stops the run.
KNOWN = {
    "time series 1.3 2015-16": "direct + indirect is 14,53,830 crore; the printed total is 14,54,180",
    # Receipt Budget 2022-23, FY 2019-20 industries: the printed rate is not tax / profit
    "2022-23 appendix row 14 rate": "pharmaceuticals: 13,492.73 / 69,524.51 is 19.41%; printed 21.41%",
    "2022-23 appendix row 15 rate": "motor vehicles: 8,478.18 / 32,754.08 is 25.88%; printed 26.82%",
    "2022-23 appendix row 19 rate": "tobacco: 7,084.95 / 21,355.79 is 33.18%; printed 23.70%",
    "2022-23 appendix row 39 rate": "construction n.e.c.: 7,194.1 / 30,755.7 is 23.39%; printed 22.27%",
    "2022-23 appendix row 82 rate": "culture n.e.c.: 792.16 / 3,127.54 is 25.33%; printed 28.71%",
    "2022-23 appendix tax": "the industry rows sum to 4,02,106.90 crore; the printed total is 4,01,778.77",
    "2024-25 profits: appendix vs text": "no total row; the 81 industry rows sum to 28,55,622.65 crore, "
                                         "the text says 28,59,437.10",
}


def _close(a, b, tol, what):
    if a is None or b is None or abs(a - b) > tol:
        if what in KNOWN:
            log("  note: %s (%s)" % (what, KNOWN[what]))
            return
        raise Mismatch("%s: %s vs %s" % (what, a, b))


def _pdf(name):
    import pdfplumber  # only this step needs it
    return pdfplumber.open(str(config.RAW / name))


def text_lines(pdf, pages=None):
    out = []
    for i, page in enumerate(pdf.pages):
        if pages and (i + 1) not in pages:
            continue
        try:
            text = page.extract_text() or ""
        except Exception:  # an unreadable font on an unrelated page
            continue
        out.extend((i + 1, line.strip()) for line in text.split("\n") if line.strip())
    return out


def char_lines(page, gap=2.2):
    """Lines of tokens built from character positions, so that stray spaces inside a
    number ('4 ,81,872') are ignored and real column gaps split tokens."""
    chars = sorted((c for c in page.chars if c["text"].strip()), key=lambda c: (c["top"], c["x0"]))
    lines, cur = [], []
    for c in chars:
        if cur and abs(c["top"] - cur[0]["top"]) > 3.5:
            lines.append(cur)
            cur = []
        cur.append(c)
    if cur:
        lines.append(cur)
    out = []
    for cs in lines:
        cs.sort(key=lambda c: c["x0"])
        toks, tok, last = [], "", None
        for c in cs:
            if last is not None and c["x0"] - last > gap:
                toks.append(tok)
                tok = ""
            tok += c["text"]
            last = c["x1"]
        toks.append(tok)
        out.append(toks)
    return out


def fy_of(day):
    y = day.year if day.month >= 4 else day.year - 1
    return "%d-%02d" % (y, (y + 1) % 100)


# --- collections through the year ---------------------------------------------------

COLS = ["ct", "nct", "stt", "ot", "total"]


def _release_rows(as_of, gross, refund, net, adv, source):
    """Two rows per table: the year in progress and the same date a year earlier."""
    day = date.fromisoformat(as_of)
    prior_day = day.replace(year=day.year - 1)
    rows = []
    for k, (d, label) in enumerate([(prior_day, "prior"), (day, "current")]):
        r = {"as_of": d.isoformat(), "fy": fy_of(d), "table_date": as_of, "side": label}
        for name, vals in (("gross", gross), ("refund", refund), ("net", net)):
            part = vals[k * 5:(k + 1) * 5] if vals and len(vals) >= 10 else (vals if vals and k == 1 else None)
            for c, col in enumerate(COLS):
                r["%s_%s" % (col, name)] = part[c] if part else None
        for c, col in enumerate(["adv_ct", "adv_nct", "adv_total"]):
            r[col] = adv[k * 3 + c] if adv else None
        r["source"] = source
        rows.append(r)
    return rows


def _check_release(rows, as_of):
    for r in rows:
        for name in ("gross", "refund", "net"):
            parts = [r["%s_%s" % (c, name)] for c in COLS[:4]]
            if all(p is not None for p in parts) and r["total_" + name] is not None:
                _close(sum(parts), r["total_" + name], 6, "%s %s %s components" % (as_of, r["side"], name))
        for c in COLS:
            g, f, n = r[c + "_gross"], r[c + "_refund"], r[c + "_net"]
            if None not in (g, f, n):
                _close(g - f, n, 6, "%s %s %s gross-refund" % (as_of, r["side"], c))
        if r["adv_total"] is not None:
            _close(r["adv_ct"] + r["adv_nct"], r["adv_total"], 6, "%s advance tax" % as_of)


def release_pdf(sid, src):
    page = _pdf(src["file"]).pages[0]
    found = {}
    for toks in char_lines(page):
        label = "".join(t for t in toks if not re.search(r"\d", t) or t == "-").lower()
        nums = [t for t in toks if re.fullmatch(r"-?[\d,]+(\.\d+)?|-", t)]
        vals = [0.0 if t == "-" else num(t) for t in nums]
        for key, start in (("gross", "grosscollection"), ("refund", "refunds"), ("net", "netcollection"),
                           ("adv", "advancetax")):
            # "Advance Tax Collections for F.Y. ..." is a heading; the row itself has numbers
            if label.startswith(start) and key not in found and len(vals) >= 3:
                found[key] = vals
    for key in ("gross", "refund", "net"):
        if len(found.get(key) or []) < 10:
            raise Mismatch("%s: %s row has %s" % (sid, key, found.get(key)))
    adv = found.get("adv")
    rows = _release_rows(src["as_of"], found["gross"][:10], found["refund"][:10], found["net"][:10],
                         adv[:6] if adv and len(adv) >= 6 else None, sid)
    _check_release(rows, src["as_of"])
    return rows


def _html_tables(path):
    t = path.read_text(encoding="utf-8", errors="replace")
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S)
    tables = []
    for tab in re.findall(r"<table.*?</table>", t, re.S):
        rows = []
        for tr in re.findall(r"<tr.*?</tr>", tab, re.S):
            cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                     for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
            rows.append(cells)
        tables.append(rows)
    return tables


def release_html(sid, src):
    found = {}
    sep = {}   # TaxClue splits the table: totals for both years, components for this year only
    for tab in _html_tables(config.RAW / src["file"]):
        for cells in tab:
            if not cells:
                continue
            head = cells[0].lower().replace(" ", "")
            vals = [num(c) if c.strip() not in ("-",) else 0.0 for c in cells[1:]]
            vals = [v for v in vals if v is not None]
            for key, start in (("gross", "grosscollec"), ("refund", "refunds"), ("net", "netcollec"),
                               ("adv", "advancetax")):
                if head.startswith(start):
                    if key == "adv" and len(vals) >= 6:
                        found[key] = vals[:6]
                    elif len(vals) >= 10 and key not in found:
                        found[key] = vals[:10]
                    elif len(vals) in (3, 4):
                        sep.setdefault(key, []).append(vals)
            if head in ("corporatetax", "non-corporatetax") and len(vals) >= 2:
                sep.setdefault("adv_" + head, vals)
    if not found and sep:
        # totals table: [prior, current, growth]; components table: [ct, nct, stt, ot] this year
        tot = {k: v[0] for k, v in sep.items() if k in ("gross", "refund", "net")}
        comp = {k: v[1] for k, v in sep.items() if k in ("gross", "refund", "net") and len(v) > 1}
        for key in ("gross", "refund", "net"):
            prior_total, cur_total = tot[key][0], tot[key][1]
            c = comp[key]
            found[key] = [None, None, None, None, prior_total] + c[:4] + [cur_total]
        a_ct, a_nct = sep.get("adv_corporatetax"), sep.get("adv_non-corporatetax")
        if a_ct and a_nct:
            found["adv"] = [a_ct[0], a_nct[0], a_ct[0] + a_nct[0], a_ct[1], a_nct[1], a_ct[1] + a_nct[1]]
    for key in ("gross", "refund", "net"):
        if len(found.get(key) or []) < 10:
            raise Mismatch("%s: %s row has %s" % (sid, key, found.get(key)))
    rows = _release_rows(src["as_of"], found["gross"], found["refund"], found["net"], found.get("adv"), sid)
    _check_release(rows, src["as_of"])
    return rows


def releases():
    rows = []
    for sid, src in config.SOURCES.items():
        if src["kind"] == "release_pdf":
            rows += release_pdf(sid, src)
        elif src["kind"] == "release_html":
            rows += release_html(sid, src)
    # A date can appear twice: as a table's own date and as the "a year earlier" column of the
    # next year's table, which carries the department's later, revised figure. Keep both; the
    # build step prefers the revised one.
    rows.sort(key=lambda r: (r["as_of"], r["side"]))
    _write("collections_ytd.csv", rows)


# --- the department's time series ---------------------------------------------------

FY_RE = re.compile(r"^(\d{4}-\d{2})\b")


def _clean(line):
    """Undo the PDF's stray spaces inside numbers: '4,73, 179' -> '4,73,179'."""
    return re.sub(r",\s+(?=\d)", ",", line)


def _numbers(s):
    return [num(t) for t in re.findall(r"-?[\d,]*\d(?:\.\d+)?%?|(?<!\S)-(?!\S)", s)]


def _section(lines, start, end):
    """Lines between a heading containing `start` and the next containing `end`."""
    on, out = False, []
    for pno, line in lines:
        if start in line:
            on = True
            continue
        if on and end and end in line:
            break
        if on:
            out.append((pno, line))
    return out


def timeseries():
    src = "itd_timeseries"
    pdf = _pdf(config.SOURCES[src]["file"])
    lines = [l for l in text_lines(pdf) if l[0] > 1]   # page 1 is the contents

    # 1.1 collections by kind of taxpayer
    out = []
    for pno, line in _section(lines, "1.1 Direct Tax Collection", "1.2 State"):
        line = _clean(line)
        m = FY_RE.match(line)
        if not m:
            continue
        vals = [v for v in _numbers(line[m.end():]) if v is not None]
        if len(vals) != 4:
            raise Mismatch("time series 1.1 %s: %s" % (m.group(1), vals))
        ct, nct, ot, total = vals
        _close(ct + nct + ot, total, 3, "time series 1.1 %s" % m.group(1))
        out.append({"fy": m.group(1), "corporate": ct, "non_corporate": nct, "other": ot, "total": total,
                    "status": "provisional" if "#" in line else "actual", "source": src, "page": pno})
    collections = out

    # 1.3 direct and indirect taxes, 1.4 the ratio to GDP
    shares, gdp = [], []
    for pno, line in _section(lines, "1.3 Contribution", "1.4 Direct-Tax"):
        m = FY_RE.match(_clean(line))
        if m:
            d, i, t, pct = [v for v in _numbers(_clean(line)[m.end():]) if v is not None]
            _close(d + i, t, 3, "time series 1.3 %s" % m.group(1))
            shares.append({"fy": m.group(1), "direct": d, "indirect": i, "total": t, "source": src, "page": pno})
    for pno, line in _section(lines, "1.4 Direct-Tax GDP", "1.5 Pre-Assessment"):
        m = FY_RE.match(_clean(line))
        if m:
            vals = _numbers(_clean(line)[m.end():].replace("--**", " "))
            vals = [v for v in vals if v is not None]
            tax, g = vals[0], vals[1]
            _close(tax / g * 100, vals[2], 0.02, "time series 1.4 ratio %s" % m.group(1))
            gdp.append({"fy": m.group(1), "direct_tax": tax, "gdp": g, "ratio_pct": vals[2],
                        "gdp_growth_pct": vals[3], "tax_growth_pct": vals[4],
                        "buoyancy": vals[5] if len(vals) > 5 else None, "source": src, "page": pno})
    _write("direct_indirect.csv", shares)
    _write("gdp.csv", gdp)

    states(pdf, src)
    returns(pdf, src)
    return collections


STATE_NAMES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Jharkhand", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jammu Kashmir", "Karnataka", "Kerala", "Madhya Pradesh", "Chhattisgarh",
    "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Delhi", "Odisha", "Punjab", "Rajasthan",
    "Sikkim", "Tamil Nadu", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Telangana",
    "State Sub-total", "Andaman Nicobar", "Chandigarh", "Daman and Diu", "Dadar N. Haveli", "Puducherry",
    "Ladakh", "Lakshadweep", "UT Sub-total", "C.T.D.S.", "Foreign", "Unapportioned", "Grand Total",
]
STATE_YEARS = ["2018-19", "2019-20", "2020-21", "2021-22", "2022-23", "2023-24", "2024-25"]


def states(pdf, src):
    """Table 1.2, read by cell position. The table moves Jammu & Kashmir from the states to
    the union territories after FY 2018-19, prints Daman & Diu and Dadra & Nagar Haveli
    sometimes as two rows and sometimes as one merged cell (they are one territory here),
    and shows taxes from addresses abroad or left blank separately from FY 2023-24."""
    merged = "Dadra & Nagar Haveli and Daman & Diu"
    rename = {"Andaman Nicobar": "Andaman & Nicobar", "Jammu Kashmir": "Jammu & Kashmir",
              "Daman and Diu": merged, "Dadar N. Haveli": merged}
    out = {}
    pages = [p for p in pdf.pages if "States/UT" in (p.extract_text() or "")]
    for page in pages:
        words = page.extract_words(x_tolerance=1.5, y_tolerance=2)
        labels = []
        groups = []
        for w in sorted((w for w in words if w["x0"] < 170 and not re.match(r"^[\d,.-]+$", w["text"])),
                        key=lambda w: w["top"]):
            if groups and w["top"] - groups[-1][0]["top"] < 4:
                groups[-1].append(w)
            else:
                groups.append([w])
        for ws in groups:
            top = ws[0]["top"]
            name = " ".join(x["text"] for x in sorted(ws, key=lambda x: x["x0"]))
            name = next((n for n in STATE_NAMES if name.startswith(n)), None)
            if name:
                labels.append((top, rename.get(name, name)))
        # value columns: the year headings, centred over their cells
        heads = sorted((w for w in words if re.match(r"^\d{4}-\d{2}", w["text"]) and w["top"] < labels[0][0]),
                       key=lambda w: w["x0"])
        centres = [(h["x0"] + h["x1"]) / 2 - 8 for h in heads]   # 'FY ' sits left of each year
        if len(centres) != 7:
            raise Mismatch("states page %d: %d year headings" % (page.page_number, len(centres)))
        for w in words:
            if w["x0"] < 140 or not re.match(r"^-?[\d,]+(\.\d+)?@?$|^-$", w["text"]):
                continue
            col = min(range(7), key=lambda k: abs(centres[k] - (w["x0"] + w["x1"]) / 2))
            top, label = min(labels, key=lambda l: abs(l[0] - w["top"]))
            v = 0.0 if w["text"] == "-" else num(w["text"])
            key = (label, STATE_YEARS[col])
            out[key] = out.get(key, 0.0) + v
            out.setdefault(("_page", label), page.page_number)
    rows = [{"state": k[0], "fy": k[1], "collection": round(v, 2), "source": src,
             "page": out[("_page", k[0])]} for k, v in out.items() if k[0] != "_page"]

    by = {}
    for r in rows:
        by.setdefault(r["fy"], {})[r["state"]] = r["collection"]
    ut = {"Andaman & Nicobar", "Chandigarh", merged, "Puducherry", "Ladakh", "Lakshadweep"}
    summary = {"State Sub-total", "UT Sub-total", "C.T.D.S.", "Foreign", "Unapportioned", "Grand Total"}
    for y in STATE_YEARS:
        b = by[y]
        jk = b.get("Jammu & Kashmir", 0)
        st = sum(v for k, v in b.items() if k not in ut and k not in summary and k != "Jammu & Kashmir")
        st += jk if y == "2018-19" else 0
        _close(st, b["State Sub-total"], 5, "states sub-total %s" % y)
        u = sum(v for k, v in b.items() if k in ut) + (jk if y != "2018-19" else 0)
        _close(u, b["UT Sub-total"], 5, "UT sub-total %s" % y)
        whole = b["State Sub-total"] + b["UT Sub-total"] + b["C.T.D.S."] + b.get("Foreign", 0) + b.get("Unapportioned", 0)
        _close(whole, b["Grand Total"], 5, "states grand total %s" % y)
    rows.sort(key=lambda r: (r["state"], r["fy"]))
    _write("states.csv", rows)


RETURN_ROWS = ["INDIVIDUAL", "HUF", "FIRM", "COMPANY", "AOP(TRUST)", "OTHER", "LOCAL", "AJP", "OTHERS", "TOTAL"]
RETURN_LABEL = {"OTHER": "Other AOP/BOI", "LOCAL": "Local authority", "AOP(TRUST)": "Trust (AOP)",
                "AJP": "Artificial juridical person", "OTHERS": "Others"}


def returns(pdf, src):
    """Tables 1.7 (returns filed), 1.8 (persons filing) and 1.9 (taxpayers, including those
    who only had tax deducted at source). Read by position: 1.8 prints each row on two
    staggered lines."""
    out = []
    for measure, title in (("returns_filed", "1.7 Number of Income-Tax Returns"),
                           ("return_filers", "1.8 Number of Persons Filing"),
                           ("taxpayers", "1.9 Number of Taxpayers")):
        page = next(p for p in pdf.pages[1:] if title in (p.extract_text() or ""))
        pno = page.page_number
        words = page.extract_words(x_tolerance=1.5, y_tolerance=2)
        years = [w for w in words if re.fullmatch(r"\d{4}-", w["text"]) or re.fullmatch(r"\d{4}-\d{2}", w["text"])]
        heads = sorted({(round(w["x0"]), w["text"]) for w in years})
        anchors = []
        for name in RETURN_ROWS:
            w = next((w for w in words if w["text"] == name and w["x0"] < 120), None)
            if w is None:
                raise Mismatch("%s: no %s row" % (measure, name))
            anchors.append((name, w))
        anchors.sort(key=lambda a: a[1]["top"])
        rows = {}
        for i, (name, w) in enumerate(anchors):
            lo = (anchors[i - 1][1]["top"] + w["top"]) / 2 if i else w["top"] - 12
            hi = (anchors[i + 1][1]["top"] + w["top"]) / 2 if i + 1 < len(anchors) else w["top"] + 14
            vals = [x for x in words if lo <= x["top"] < hi and x["x0"] > w["x1"] + 2
                    and re.fullmatch(r"[\d,]+", x["text"])]
            vals.sort(key=lambda x: x["x0"])
            rows[name] = [num(x["text"]) for x in vals]
        n = len(rows["TOTAL"])
        if n != 12 or any(len(v) != n for v in rows.values()):
            raise Mismatch("%s: ragged rows %s" % (measure, {k: len(v) for k, v in rows.items()}))
        for j in range(n):
            _close(sum(rows[k][j] for k in RETURN_ROWS[:-1]), rows["TOTAL"][j], 2, "%s column %d" % (measure, j))
        first = 2013   # FY 2013-14 onwards (AY 2013-14 onwards for taxpayers)
        for name in RETURN_ROWS:
            for j, v in enumerate(rows[name]):
                y = first + j
                out.append({"measure": measure, "year": "%d-%02d" % (y, (y + 1) % 100),
                            "year_kind": "AY" if measure == "taxpayers" else "FY",
                            "category": RETURN_LABEL.get(name, name.title()), "value": v,
                            "source": src, "page": pno})
    _write("returns.csv", out)


# --- income tax return statistics ---------------------------------------------------

ITR_TITLE = re.compile(r"^(\d)\.(\d{1,2})\s*(All Taxpayers|Individual)\s*[–\-]\s*(?:Range of\s+)?(.+?)\s*\(AY\s*(\d{4}-\d{2})\)\s*$")
HEADS = [("gross total income", "gti"), ("salary", "salary"), ("house property", "house_property"),
         ("business", "business"), ("long", "ltcg"), ("short", "stcg"), ("other sources", "other_sources"),
         ("interest", "interest"), ("loss set", "loss_setoff"), ("returned income", "returned_income"),
         ("tax payable", "tax_payable")]
BAND = re.compile(r"^(<\s*0|=\s*0|>\s*[\d,]+\s*and\s*<=?\s*[\d,]+|>\s*[\d,]+)(?=\s|$)(.*)$")


BANDS = [("neg", None, 0), ("zero", 0, 0)] + [
    ("%d-%s" % (lo, "" if hi is None else hi), lo, hi) for lo, hi in zip(
        [0, 150000, 200000, 250000, 350000, 400000, 450000, 500000, 550000, 950000, 1000000, 1500000,
         2000000, 2500000, 5000000, 10000000, 50000000, 100000000, 250000000, 500000000, 1000000000, 5000000000],
        [150000, 200000, 250000, 350000, 400000, 450000, 500000, 550000, 950000, 1000000, 1500000, 2000000,
         2500000, 5000000, 10000000, 50000000, 100000000, 250000000, 500000000, 1000000000, 5000000000, None])]
VALUES_ONLY = re.compile(r"^(?:(?:-?[\d,]+(?:\.\d+)?|-)\s*){1,3}$")


def _table_rows(body):
    """Pair each income band of one range table with its numbers. Every table uses the same
    24 bands in the same order, so rows are matched to bands by position; the band label is
    only used to find the row (a few labels are garbled in the PDFs). Depending on the
    edition a row's numbers sit on the label's line, the line after it, or the line before."""
    labels, values = [], []
    for i, line in enumerate(body):
        if line.startswith("Total"):
            labels.append((i, "total", line[5:]))
        elif re.match(r"^[<>=]", line):
            m = BAND.match(line)
            rest = m.group(2) if m else line
            if m and rest.strip().startswith("and"):      # '>100,00,00,000 and 23 ...': label cut short
                rest = rest.strip()[3:]
            elif not m:                                     # overprinted label: keep the trailing numbers
                rest = " ".join(re.findall(r"(?:-?[\d,]*\d(?:\.\d+)?|(?<!\S)-(?!\S))", line)[-3:])
            labels.append((i, "band", rest))
        elif VALUES_ONLY.match(line):
            values.append(i)
    rows = []
    mode = None
    first = labels[0][0] if labels else None
    if labels and _numbers(labels[0][2]):
        mode = "inline"
    elif first is not None and first - 1 in values:
        mode = "before"
    else:
        mode = "after"
    for i, kind, rest in labels:
        if _numbers(rest) or (mode == "inline" and kind != "total"):
            vals = _numbers(rest)
        else:
            j = i - 1 if mode == "before" else i + 1
            if kind == "total" and mode == "inline":   # 'Total' alone, its numbers on the next line
                j = i + 1
            vals = _numbers(body[j]) if j in values else []
        vals = [0.0 if v is None else v for v in vals]
        rows.append((kind, vals))
    return rows


def itr(ay):
    sid = "itd_itr_" + ay
    lines = [l for l in text_lines(_pdf(config.SOURCES[sid]["file"])) if "...." not in l[1]]
    tables = {}
    starts = [(k, ITR_TITLE.match(line)) for k, (pno, line) in enumerate(lines)]
    starts = [(k, m) for k, m in starts if m]
    for n, (k, m) in enumerate(starts):
        if m.group(5) != ay:
            continue
        what = m.group(4).lower()
        head = next((h for key, h in HEADS if key in what), None)
        if head is None:
            raise Mismatch("%s: unknown table %r" % (ay, m.group(0)))
        status = "all" if m.group(3) == "All Taxpayers" else "individual"
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        body = [line for _, line in lines[k + 1:end]]
        body = body[:next((i for i, l in enumerate(body) if l.startswith("Notes")), len(body))]
        rows = _table_rows(body)
        bands = [v for kind, v in rows if kind == "band"]
        total = next((v for kind, v in rows if kind == "total"), None)
        if len(bands) != len(BANDS) or not total:
            raise Mismatch("%s %s %s: %d bands, total %s" % (ay, status, head, len(bands), total))
        recs = []
        for (band, lo, hi), vals in zip(BANDS, bands):
            if not vals:   # a blank row: nobody in this band (the totals check below confirms it)
                vals = [0.0, 0.0]
            recs.append({"band": band, "lo": lo, "hi": hi, "returns": vals[0],
                         "amount_cr": vals[1] if len(vals) > 1 else 0.0})
        n_tot, amt_tot = total[0], (total[1] if len(total) > 1 else 0.0)
        _close(sum(r["returns"] for r in recs), n_tot, max(100, n_tot * 2e-6), "%s %s %s returns" % (ay, status, head))
        _close(sum(r["amount_cr"] for r in recs), amt_tot, max(15, abs(amt_tot) * 1e-4),
               "%s %s %s amount" % (ay, status, head))
        tables[(status, head)] = (recs, lines[k][0])
    missing = {("individual", h) for _, h in HEADS} - set(tables)
    if missing - {("individual", "loss_setoff")}:
        raise Mismatch("%s: missing tables %s" % (ay, sorted(missing)))
    out = []
    for (status, head), (recs, pno) in sorted(tables.items()):
        for r in recs:
            out.append(dict(ay=ay, status=status, head=head, **r, source=sid, page=pno))
    return out


def itr_all():
    rows = []
    for ay in config.ITR_FILES:
        if (config.RAW / config.SOURCES["itd_itr_" + ay]["file"]).exists():
            got = itr(ay)
            log("  AY %s: %d tables" % (ay, len({(r["status"], r["head"]) for r in got})))
            rows += got
    _write("itr_ranges.csv", rows)


# --- companies: the Receipt Budget's statement of tax incentives ----------------------

# Top-level industries, as each edition spells them. Sub-sector lists change from one
# edition to the next; these sectors do not, so year-on-year comparisons use them.
SECTORS = [
    ("agriculture", "Agriculture & allied", "agriculture animal husbandry|hubandry and|& forestry"),
    ("fish", "Fishing", "fish farming"),
    ("mining", "Mining & quarrying", "mining and|& quarrying"),
    ("manufacturing", "Manufacturing", "manufacturing"),
    ("electricity", "Power, gas & water", "electricity gas and|& water"),
    ("construction", "Construction", "construction"),
    ("real", "Real estate", "real estate and|& renting|rental services"),
    ("renting", "Machinery rental", "renting of machinery"),
    ("wholesale", "Trade (wholesale & retail)", "wholesale and|& retail trade"),
    ("hotels", "Hotels & restaurants", "hotels restaurants and|& hospitality services"),
    ("transport", "Transport & logistics", "transport and|& logistics services"),
    ("posts", "Telecom & posts", "posts|post and|& telecommunication services"),
    ("financial", "Financial services", "financial intermediation services"),
    ("computer", "IT services", "computer and|& related services"),
    ("research", "Research & development", "research and|& development"),
    ("professions", "Professional services", "professions"),
    ("education", "Education", "education services"),
    ("healthcare", "Healthcare", "healthcare services"),
    ("health", "Healthcare", "health care services"),
    ("social", "Social & community work", "social and|& community work"),
    ("culture", "Media & entertainment", "culture and|& sport"),
    ("other", "Other services", "other services"),
    ("sectors", "Not specified", "sectors not specified"),
    ("extra", "Extra-territorial bodies", "extra territorial organisations|organizations and|& bodies"),
]
APPX_HEADER = {"s.no", "s.", "sl.", "no.", "no", "sector", "sub-sector", "subsector", "industry", "companies",
               "number", "of", "gross", "tax", "payable", "effective", "rate", "pbt", "(>0)", "(positive),",
               "pbt>0", "gti", "pbt(positive),", "profit", "before", "total", "(in", "rs.", "crore)", "%)",
               "tax(in", "crore", "(in%)", "rs", "`", "tax(in", "%"}


def _tokens(text):
    return [t.strip(",-").lower().replace("&", "and") for t in text.split() if t.strip(",-")]


def _split_sector(text):
    """'Agriculture, Animal Agricultural and animal Husbandry and Forestry husbandry services'
    -> ('Agriculture & allied', 'Agricultural and animal husbandry services'). The sector
    and sub-sector columns wrap onto several lines and come out interleaved."""
    words = text.split()
    first = _tokens(words[0])[0] if words and _tokens(words[0]) else ""
    for key, name, phrase in SECTORS:
        if first.rstrip("s") != key.rstrip("s"):
            continue
        want = [p.replace("&", "and").split("|") for p in phrase.split()]
        toks = [_tokens(w)[0] if _tokens(w) else "" for w in words]
        used, j = set(), 0
        for alts in want:
            while j < len(toks) and toks[j] not in alts:
                j += 1
            if j < len(toks):
                used.add(j)
                j += 1
        sub = " ".join(w for i, w in enumerate(words) if i not in used).strip(" ,-")
        return name, sub[:1].upper() + sub[1:] if sub else ""
    raise Mismatch("unknown sector in %r" % text)


def _appendix(lines, edition, fy, sid, split=True):
    start = next(i for i, (_, l) in enumerate(lines)
                 if re.match(r"^appendix$", l.strip(), re.I) and i + 1 < len(lines)
                 and "effective tax rate" in lines[i + 1][1].lower())
    rows, cur, pend, total = [], None, None, None
    row_re = re.compile(r"^(\d{1,3})\.?\s+(.*?)\s+([\d,]+)\s+([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)\s+(-?[\d.]+)%?$")
    for pno, line in lines[start + 2:]:
        if "Statement of Revenue Impact" in line or "Customs" in line:
            break
        m = row_re.match(line)
        tot = re.match(r"^(?:\d{1,3}\s+)?(?:grand\s+)?total\s+([\d,]+)\s+([\d,.]+)\s+([\d,.]+)\s+([\d.]+)%?$", line, re.I)
        if tot:
            total = [num(x) for x in tot.groups()]
            break
        if m:
            cur = {"sno": int(m.group(1)), "text": m.group(2), "nums": [num(x) for x in m.groups()[2:]], "page": pno}
            rows.append(cur)
            pend = None
            continue
        # a long label wraps, and its numbers come on the next line
        lead = re.match(r"^(\d{1,3})\.?\s+([^\d].*)$", line)
        if lead and int(lead.group(1)) == (rows[-1]["sno"] + 1 if rows else 1):
            pend = {"sno": int(lead.group(1)), "text": lead.group(2), "page": pno}
            continue
        tail = re.match(r"^(.*?)\s*([\d,]+)\s+([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)\s+(-?[\d.]+)%?$", line)
        if pend and tail:
            cur = dict(pend, text=(pend["text"] + " " + tail.group(1)).strip(),
                       nums=[num(x) for x in tail.groups()[1:]])
            rows.append(cur)
            pend = None
            continue
        if pend:
            pend["text"] += " " + line
            continue
        words = line.split()
        if (not cur or "Receipt Budget" in line or line.startswith(("===", "(Financial", "Effective tax rate", "*"))
                or re.match(r"^(S\.?\s?No|Sl\.)", line) or re.fullmatch(r"\d+", line)
                or all(w.lower() in APPX_HEADER for w in words)):
            continue
        cur["text"] += " " + line
    out = []
    for r in rows:
        companies, a, b, etr = r["nums"]
        # editions differ in column order (tax then profit, or profit then tax): the
        # published effective rate says which is which
        tax, pbt = (a, b) if abs(a / b * 100 - etr) <= abs(b / a * 100 - etr) else (b, a)
        _close(tax / pbt * 100 if pbt else 0, etr, 0.6, "%s appendix row %d rate" % (edition, r["sno"]))
        sector, sub = _split_sector(r["text"]) if split else ("", r["text"])
        out.append({"fy": fy, "sno": r["sno"], "sector": sector, "subsector": sub, "companies": companies,
                    "pbt": pbt, "tax": tax,
                    "etr_pct": round(tax / pbt * 100, 2) if pbt else None, "source": sid, "page": r["page"]})
    if total is None:   # one edition prints no total row: the caller checks it against the text
        return out, None
    t_cos, t_a, t_b, t_etr = total
    t_tax, t_pbt = (t_a, t_b) if t_a < t_b else (t_b, t_a)
    _close(sum(r["companies"] for r in out), t_cos, 2, "%s appendix companies" % edition)
    _close(sum(r["pbt"] for r in out), t_pbt, max(5, t_pbt * 2e-4), "%s appendix profit" % edition)
    _close(sum(r["tax"] for r in out), t_tax, max(5, t_tax * 2e-4), "%s appendix tax" % edition)
    return out, {"companies": t_cos, "pbt": t_pbt, "tax": t_tax, "etr_pct": t_etr}


PBT_BANDS = ["<0", "0", "0-1", "1-10", "10-50", "50-100", "100-500", ">500"]


def _profile(lines, edition, fy, sid):
    """Table 1: companies by size of profit."""
    start = next(i for i, (_, l) in enumerate(lines) if re.match(r"^Table\s*1\s*:", l))
    stop = next(i for i, (_, l) in enumerate(lines) if i > start and re.match(r"^Table\s*2\s*:|^Table 2 profiles", l))
    body = lines[start:stop]
    tok_re = re.compile(r"(?<![\w.])(?:n\.a|-|[\d,]+(?:\.\d+)?%?\*?)(?![\w])")
    allrow = next(l for _, l in body if l.lower().startswith("all companies"))
    width = len(tok_re.findall(allrow))
    rows = []
    for pno, line in body:
        if line.lower().startswith("all companies"):
            break
        toks = tok_re.findall(line)
        if len(toks) >= width and not line.startswith("("):
            rows.append((pno, toks[-width:]))
    if len(rows) != 8:
        raise Mismatch("%s Table 1: %d rows" % (edition, len(rows)))
    names = ["companies", "share_pbt", "share_ti", "share_tax", "ti_to_pbt"] + (
        ["tax_to_ti", "etr"] if width == 7 else ["etr"])
    out = []
    for band, (pno, toks) in zip(PBT_BANDS, rows + [(None, tok_re.findall(allrow))]):
        vals = {}
        for k, t in zip(names, toks):
            if k == "companies" and re.fullmatch(r"[\d,]+\.\d{3}", t):  # '4,46.358' is 4,46,358
                t = t.replace(".", ",")
            vals[k] = num(t)
        out.append({"fy": fy, "band": band, **{k: vals.get(k) for k in
                    ["companies", "share_pbt", "share_ti", "share_tax", "ti_to_pbt", "etr"]},
                    "source": sid, "page": pno})
    alls = tok_re.findall(allrow)
    out.append({"fy": fy, "band": "all", **{k: num(t) for k, t in zip(names, alls)}, "source": sid,
                "page": body[0][0]})
    out[-1] = {k: out[-1].get(k) for k in out[0]}
    _close(sum(r["companies"] for r in out[:-1]), out[-1]["companies"], 2, "%s Table 1 companies" % edition)
    for k in ("share_pbt", "share_tax"):
        _close(sum(r[k] or 0 for r in out[:-1]), 100, 0.15, "%s Table 1 %s" % (edition, k))
    return out


def _headline(lines, edition, fy, sid):
    """'5,65,024 companies (49.95 per cent) reported Rs. 39,18,122.23 crore as profits before
    taxes', and the same for losses and nil profit."""
    text = re.sub(r"\s+", " ", " ".join(l for _, l in lines[:200]))
    text = re.sub(r"(?<=\d),\s+(?=\d)", ",", text)

    def grab(pattern):
        m = re.search(pattern, text, re.I)
        return m.groups() if m else None
    profit = grab(r"([\d,]+)\s*companies\s*\(\s*([\d.]+)\s*per\s*cent\)\s*reported\s*(?:Rs\.?|`)?\s*([\d,.]+)\s*crores?\s*as\s*profits")
    loss = grab(r"([\d,]+)\s*companies\s*\(\s*([\d.]+)\s*per\s*cent\)\s*reported\s*(?:Rs\.?|`)?\s*([\d,.]+)\s*crores?\s*as\s*loss")
    nil = grab(r"([\d,]+)\s*companies\s*\(\s*([\d.]+)\s*per\s*cent\)\s*reported\s*nil")
    if not (profit and loss and nil):
        raise Mismatch("%s: headline counts not found (%s %s %s)" % (edition, profit, loss, nil))
    return {"fy": fy, "profit_companies": num(profit[0]), "profit_pbt": num(profit[2]),
            "loss_companies": num(loss[0]), "losses": num(loss[2]), "nil_companies": num(nil[0]),
            "source": sid}


def companies():
    sectors, profile, summary = [], [], []
    for edition, (fy, _) in config.ANNEX7.items():
        sid = "rb_annex7_" + edition
        lines = text_lines(_pdf(config.SOURCES[sid]["file"]))
        prof = _profile(lines, edition, fy, sid)
        profile += prof
        head = _headline(lines, edition, fy, sid)
        appx_sid = "rb_allrec_2025-26" if edition == "2025-26" else sid
        appx_lines = text_lines(_pdf(config.SOURCES[appx_sid]["file"]),
                                pages=range(37, 53) if edition == "2025-26" else None)
        rows, total = _appendix(appx_lines, edition, fy, appx_sid, split=edition != "2018-19")
        if total is None:
            pbt, tax = sum(r["pbt"] for r in rows), sum(r["tax"] for r in rows)
            total = {"companies": sum(r["companies"] for r in rows), "pbt": pbt, "tax": tax,
                     "etr_pct": round(tax / pbt * 100, 2)}
        if edition != "2018-19":   # FY 2016-17 used an older industry list
            sectors += rows
        _close(total["pbt"], head["profit_pbt"], max(2, total["pbt"] * 1e-4), "%s profits: appendix vs text" % edition)
        head.update({"companies": prof[-1]["companies"], "tax": total["tax"], "etr_profit_cos_pct": total["etr_pct"]})
        summary.append(head)
        log("  FY %s: %d industries, PBT %.0f crore" % (fy, len(rows), total["pbt"]))
    _write("companies_sectors.csv", sectors)
    _write("companies_by_size.csv", profile)
    _write("companies_summary.csv", summary)


# --- the budget: what the government expects ------------------------------------------

BUDGET_LINES = {
    # label in the sheet: our name
    "Total-Corporation Tax": "corporation_tax",
    "Total-Taxes on Income": "taxes_on_income",
    "Security Transaction Tax": "stt",
    "Total-Goods and Services Tax (GST)": "gst",
    "Total-Customs": "customs",
    "Total-Union Excise Duties": "excise",
    "Less-States' Share": "states_share",
    "Total-Tax Revenue": "net_tax_revenue",
}


def _xlsx_rows(path):
    """Rows of the first sheet as lists of strings, standard library only."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(str(path)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si"):
                shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
        sheet = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
    for row in sheet.iter(ns + "row"):
        cells = {}
        for c in row.findall(ns + "c"):
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            v, inline = c.find(ns + "v"), c.find(ns + "is")
            if c.get("t") == "s" and v is not None:
                cells[col] = shared[int(v.text)]
            elif v is not None:
                cells[col] = v.text or ""
            elif inline is not None:
                cells[col] = "".join(t.text or "" for t in inline.iter(ns + "t"))
        yield cells


def budget():
    sid = "rb_tr_2026-27"
    rows = list(_xlsx_rows(config.RAW / config.SOURCES[sid]["file"]))
    head = next(r for r in rows if any("Actuals" in v for v in r.values()))
    cols = {}
    for col, label in head.items():
        m = re.match(r"(Actuals|Budget|Revised)\s*(\d{4})-(\d{4})", label.replace("\n", " ").strip())
        if m:
            kind = {"Actuals": "actual", "Budget": "be", "Revised": "re"}[m.group(1)]
            cols[col] = ("%s-%s" % (m.group(2), m.group(3)[2:]), kind)
    out, got = [], {}
    for r in rows:
        label = next((v.strip() for k, v in sorted(r.items()) if k in "BDE" and v.strip() in BUDGET_LINES), None)
        if not label:
            continue
        for col, (fy, kind) in cols.items():
            v = num(r.get(col))
            got[(BUDGET_LINES[label], fy, kind)] = v
            out.append({"item": BUDGET_LINES[label], "fy": fy, "kind": kind, "crore": v, "source": sid})
    for (item, fy, kind), v in list(got.items()):
        if item == "taxes_on_income":
            # the department's net direct taxes: corporation tax plus taxes on income (STT included)
            out.append({"item": "direct_taxes", "fy": fy, "kind": kind,
                        "crore": round(v + got[("corporation_tax", fy, kind)], 2), "source": sid})
    missing = set(BUDGET_LINES.values()) - {k[0] for k in got}
    if missing:
        raise Mismatch("budget sheet: no line for %s" % sorted(missing))
    _write("budget.csv", out)


# --- thirty years of collections ------------------------------------------------------

def _dor():
    sid = "dor_direct_taxes"
    raw = (config.RAW / config.SOURCES[sid]["file"]).read_text(encoding="utf-8", errors="replace")
    out = {}
    for row in _html_tables_text(raw):
        if len(row) == 5 and FY_RE.match(row[0]):
            ct, pit, ot, total = [num(x) for x in row[1:]]
            _close(ct + pit + ot, total, 3, "DoR %s" % row[0])
            out[row[0][:7]] = {"corporate": ct, "non_corporate": pit, "other": ot, "total": total}
    return out


def _html_tables_text(raw):
    raw = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", raw)
    for tr in re.findall(r"(?is)<tr.*?</tr>", raw):
        cells = re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)
        yield [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in cells]


def annual(series):
    """CBDT time series 1.1 (2000-01 on), the Department of Revenue table for the five years
    before it, and the latest year's provisional figure from the 31 March release."""
    dor = _dor()
    out = []
    for fy in sorted(dor):
        if fy < series[0]["fy"]:
            out.append(dict(fy=fy, **dor[fy], status="actual", source="dor_direct_taxes"))
    for r in series:
        if r["fy"] in dor:
            _close(dor[r["fy"]]["total"], r["total"], max(5, r["total"] * 1e-3), "DoR vs time series %s" % r["fy"])
        out.append({k: r[k] for k in ("fy", "corporate", "non_corporate", "other", "total", "status", "source")})
    # The time series counts securities transaction tax inside personal income tax; the
    # weekly releases show it on its own.
    ytd = list(csv.DictReader(open(str(config.DATA / "collections_ytd.csv"))))

    def year_end(fy):
        rows = [r for r in ytd if r["fy"] == fy and r["as_of"].endswith("-03-31")]
        if not rows:
            return None
        # prefer the later table's revised figure ("prior" side) to the year's own provisional one
        r = sorted(rows, key=lambda r: r["side"] != "prior")[0]
        return {"corporate": float(r["ct_net"]), "non_corporate": float(r["nct_net"]) + float(r["stt_net"] or 0),
                "other": float(r["ot_net"] or 0), "total": float(r["total_net"]), "source": r["source"]}

    last = out[-1]
    check = year_end(last["fy"])
    if check:
        _close(check["total"], last["total"], 5, "time series vs 31 March release %s" % last["fy"])
    nxt = "%d-%02d" % (int(last["fy"][:4]) + 1, (int(last["fy"][:4]) + 2) % 100)
    latest = year_end(nxt)
    if latest:
        out.append(dict(fy=nxt, status="provisional", **latest))
    _write("collections_annual.csv", out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-fetch", action="store_true", help="use only the files already downloaded")
    args = ap.parse_args(argv)
    if not args.no_fetch:
        fetch()
    write_sources()
    log("releases"); releases()
    log("time series"); series = timeseries()
    log("annual collections"); annual(series)
    log("budget"); budget()
    log("income-tax returns"); itr_all()
    log("company profits"); companies()


if __name__ == "__main__":
    import logging
    logging.disable(logging.WARNING)   # pdfminer complains about harmless font quirks
    main()
