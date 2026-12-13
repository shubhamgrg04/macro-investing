"""The government files the tax page is built from, and where they live.

Every number on the page traces to one of the files below. Each entry gives the
official address and, where the official site refuses scripted downloads (the
Income Tax Department's site sits behind a bot wall), the Internet Archive's copy
of the same file. A handful of the latest collection tables were never archived;
for those the entry names the official file and a site that reproduces the table
in full, and the page labels the figures as such.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "tax"
RAW = DATA / "raw"            # downloaded originals (not committed: re-fetch with taxes.extract)
OUT = ROOT / "site" / "tax" / "data" / "tax.json"

ITD = "https://incometaxindia.gov.in"
ITD_NEW = "https://www.incometaxindia.gov.in/documents/d/guest/"
ITD_DATA = ITD + "/Documents/Direct%20Tax%20Data/"
ITD_NEWS = ITD + "/Lists/Latest%20News/Attachments/"
BUDGET = "https://www.indiabudget.gov.in/"
WAYBACK = "https://web.archive.org/web/{ts}id_/{url}"

# Budget estimates for the year in progress, from the Receipt Budget 2026-27 (tr.xlsx).
CURRENT_FY = "2026-27"


def _arch(ts, url):
    return WAYBACK.format(ts=ts, url=url)


# id: file under RAW, what it is, official URL, fallback URL (archive or reproduction)
SOURCES = {
    # --- Income Tax Department: annual statistics --------------------------------
    "itd_timeseries": dict(
        file="timeseries_2024-25.pdf", kind="pdf",
        title="Income Tax Department, Time Series Data, FY 2000-01 to 2024-25 (released Nov 2025)",
        url="https://www.incometaxindia.gov.in/documents/20117/6715095/Final-time-series-data.pdf/"
            "99b3f1e8-592e-c841-ee96-b4c3d7c31c25",
        fallback=_arch("20260415044906", "https://www.incometaxindia.gov.in/documents/20117/6715095/"
                       "Final-time-series-data.pdf/99b3f1e8-592e-c841-ee96-b4c3d7c31c25")),
}

ITR_FILES = {
    # assessment year: file name on the department's site
    "2014-15": "Income-Tax-Statistics-IT-Return-AY-2014-15-V1-1.pdf",
    "2016-17": "Income-tax-statistics-i-t-return-ay-2016-17-v1.pdf",
    "2017-18": "Income-tax-statistics-i-t-return-ay-2017-18-v1.pdf",
    "2019-20": "Income-tax-statistics-i-t-return-AY_2019-20.pdf",
    "2020-21": "Income-tax-statistics-i-t-return-AY_2020-21.pdf",
    "2021-22": "Income-tax-statistics-i-t-return-AY_2021-22.pdf",
    "2022-23": "Approved-version-Income-Tax-Return-Statistics-for-the-AY-2022-23-14062024.pdf",
    "2023-24": "Approved-version-Income-Tax-Return-Statistics-for-the-AY-2023-24.pdf",
}
for _ay, _name in ITR_FILES.items():
    SOURCES["itd_itr_" + _ay] = dict(
        file="itr_AY%s.pdf" % _ay, kind="pdf",
        title="Income Tax Department, Income Tax Return Statistics, Assessment Year %s" % _ay,
        url=ITD_DATA + _name, fallback=_arch("2025", ITD_DATA + _name))

# --- Income Tax Department: collection tables through the year ----------------------
# as-on date: path. Each table also gives the same date a year earlier.
RELEASES = {
    "2024-07-11": ITD_DATA + "Direct-Tax-Collections-for-F.Y.-2024-25-as-on-11.07.2024.pdf",
    "2024-08-11": ITD_NEWS + "676/Direct-Tax-Collections-for-FY-2024-25-as-on-11-08-2024-12-08-2024.pdf",
    "2024-09-17": ITD_DATA + "Net-Direct-Tax-collection-provisional-as-on-17.09.2024-for-the-Financial-Year-2024-25.pdf",
    "2024-10-10": ITD_DATA + "Net-Direct-Tax-collection-provisional-as-on-10.10.2024-for-the-Financial-Year-2024-25.pdf",
    "2024-12-17": ITD_NEWS + "689/Direct-Tax-Collections-for-F-Y-2024-25-as-on-17-12-2024.pdf",
    "2025-01-12": ITD_NEWS + "694/Direct-Tax-Collections-for-FY-2024-25-as-on-12.01.2025.pdf",
    "2025-02-10": ITD_NEWS + "696/DT-for-FY-2024-25-as-on-10-02-2025.pdf",
    "2025-03-16": ITD_NEWS + "702/Direct_tax_collections_as_on_16.03.2025.pdf",
    "2025-03-31": ITD_NEWS + "709/Direct-Tax-Collections-for-FY-2024-25-as-on-31.03.2025.pdf",
    "2025-06-19": ITD_NEWS + "723/Direct-Tax-Collections-for-FY-2025-26-as-on-19-06-2025.pdf",
    "2025-07-10": ITD_NEWS + "724/Direct-Tax-Collections-for-FY-2025-26-as-on-10-07-2025.pdf",
    "2025-08-11": ITD_NEWS + "726/Direct-Tax-Collections-as-on-11-08-2025.pdf",
    "2025-09-17": ITD_NEWS + "729/Direct-Tax-Collections-for-F.Y.-2025-26-as-on-17.09.2025.pdf",
    "2025-10-12": ITD_NEWS + "731/Direct-Tax-Collections-for-F.Y.-2025-26-as-on-12-10-2025.pdf",
    "2025-11-10": ITD_NEW + "direct-tax-collections-for-f-y-2025-26-as-on-10-11-2025-pdf",
    "2025-12-17": ITD_NEWS + "742/Direct-Tax-Collections-for-F.Y.-2025-26-as-on-17-12-2025.pdf",
    "2026-01-11": ITD_NEWS + "744/Direct-Tax-Collections-for-F.Y.%202025-26-as-on-11.01.2026.pdf",
    "2026-02-10": ITD_NEW + "direct-tax-collection-upto-10-02-2026-pdf",
    "2026-03-17": ITD_NEW + "direct-tax-collections-for-fy2025-26-as-on-17-03-2026-pdf",
    "2026-03-31": ITD_NEW + "direct-tax-collections-for-fy2025-26-as-on-31-03-2026-pdf",
    "2026-08-10": ITD_NEW + "direct-tax-collections-for-fy-2026-27-as-on-10-8-2026",
    "2026-10-14": ITD_NEW + "direct_tax_data_14_10_2026-pdf",
}
for _d, _u in RELEASES.items():
    SOURCES["itd_dtc_" + _d] = dict(
        file="dtc_%s.pdf" % _d, kind="release_pdf", as_of=_d,
        title="Income Tax Department, Direct Tax Collections as on %s" % _d,
        url=_u, fallback=_arch("2026", _u))

# Tables the department published but the Internet Archive never captured: the figures
# are read from a page that reproduces the department's table in full. The 14 Oct 2026
# table, which exists in both forms, matches its reproduction to the paisa.
REPRODUCED = {
    "2026-06-17": (ITD_NEW + "press-release-17-06-2026-pdf",
                   "https://taxguru.in/income-tax/advance-tax-collections-grow-15-30-percent-due-higher-corporate-tax-payments.html",
                   "tg_2026-06-17.html"),
    "2026-07-13": (ITD_NEW + "direct-tax-collections-for-fy-2026-27-as-on-13-07-2026-1-pdf",
                   "https://taxguru.in/income-tax/net-direct-tax-collections-rise-16-40-percent-as-on-13-july-2026.html",
                   "tg_2026-07-13.html"),
    "2026-09-17": (ITD_NEW + "direct-tax-collections-for-fy-17-09-2026-pdf",
                   "https://taxclue.in/news/net-direct-tax-collections-at-rs-12-12-411-crore-as-on-17-september-2026-up-12-96-refunds",
                   "tc_2026-09-17.html"),
    "2026-11-10": (ITD_NEW + "collection-data-as-on-10-11-2026-pdf",
                   "https://taxguru.in/income-tax/fy-2026-27-net-direct-tax-collections-rise-11-76-percent-10-november-2026.html",
                   "tg_2026-11-10.html"),
}
for _d, (_u, _copy, _f) in REPRODUCED.items():
    SOURCES["itd_dtc_" + _d] = dict(
        file=_f, kind="release_html", as_of=_d, reproduced=True,
        title="Income Tax Department, Direct Tax Collections as on %s (table as reproduced by %s)"
              % (_d, "TaxClue" if "taxclue" in _copy else "TaxGuru"),
        url=_u, fallback=_copy)

# --- Union Budget: Receipt Budget, Annex 7 (Statement of Revenue Impact of Tax Incentives)
# Each edition analyses the company returns for one income year. The FY 2020-21 edition
# (Budget 2023-24) was published as scanned images and is not machine-readable.
ANNEX7 = {
    # budget year: (income year analysed, path)
    "2018-19": ("2016-17", "budget2018-2019/ub2018-19/rec/annex7.pdf"),
    "2019-20": ("2017-18", "budget2019-20/doc/rec/annex7.pdf"),
    "2021-22": ("2018-19", "budget2021-22/doc/rec/annex7.pdf"),
    "2022-23": ("2019-20", "budget2022-23/doc/rec/annex7.pdf"),
    "2024-25": ("2021-22", "budget2024-25/doc/rec/annex7.pdf"),
    "2025-26": ("2022-23", "budget2025-26/doc/rec/annex7.pdf"),
    "2026-27": ("2023-24", "doc/rec/annex7.pdf"),
}
for _b, (_fy, _p) in ANNEX7.items():
    SOURCES["rb_annex7_" + _b] = dict(
        file="rb_annex7_%s.pdf" % _b, kind="pdf", income_year=_fy,
        title="Receipt Budget %s, Annex 7: Statement of Revenue Impact of Tax Incentives (companies, FY %s)"
              % (_b, _fy),
        url=BUDGET + _p, fallback=None)
# The 2025-26 Annex 7 file stops part-way through its industry table; the full Receipt
# Budget carries the whole table.
SOURCES["rb_allrec_2025-26"] = dict(
    file="rb_allrec_2025-26.pdf", kind="pdf", income_year="2022-23",
    title="Receipt Budget 2025-26 (full document), Annex 7 industry appendix",
    url=BUDGET + "budget2025-26/doc/rec/allrec.pdf", fallback=None)
SOURCES["rb_tr_2026-27"] = dict(
    file="rb_tr_2026-27.xlsx", kind="xlsx",
    title="Receipt Budget 2026-27, Tax Revenue (actuals 2024-25, BE and RE 2025-26, BE 2026-27)",
    url=BUDGET + "doc/rec/tr.xlsx", fallback=None)
SOURCES["dor_direct_taxes"] = dict(
    file="dor_direct_taxes.html", kind="html",
    title="Department of Revenue, Details of Revenue Collection (Direct Taxes) from 1995-96",
    url="https://dor.gov.in/details-revenue-collection-direct-taxes-1995-96-onwards", fallback=None)
