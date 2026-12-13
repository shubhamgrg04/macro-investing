"""What the company grid measures, the hurdles it scores against, and where files live.

The hurdles come from "The Art of Enduring" (Mukherjea and Desai, 2026). The book's
quantitative screen, as its authors describe it:

  - return on capital above 15 per cent in every one of the years studied
    (ROCE for non-financial companies; lenders are judged on other metrics, and the
    authors' earlier books use RoE for them, so the grid uses RoE there)
  - grown faster than India itself, year after year (nominal GDP)
  - revenue growth of at least 12 per cent
  - EPS growth of at least 12 per cent
  - and the observation that great compounders suffer deep drawdowns about once a
    decade and come out stronger, which the book frames as crisis turned into
    opportunity

Rows marked "supporting" are not part of the book's screen. They are labelled as
such on the page.
"""
from pathlib import Path

from pipeline import config as market

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "data" / "enduring"
SITE = ROOT / "site" / "company"
OUT = SITE / "data"
COMPANY_OUT = OUT / "c"

YEARS = 10                      # columns cover this many years back from today
PRICE_LOOKBACK_YEARS = 11       # one extra year for 12-month returns and drawdown peaks
FILINGS_FROM = "2015-03-31"     # first quarter needed for growth at the start of the window
EQUITY_LIST_TTL_DAYS = 7
CONSTITUENT_TTL_DAYS = 7
HOLIDAY_GRACE_DAYS = 3

# The book's companies: the default set built on a first run.
BOOK_FIVE = ["BAJFINANCE", "TITAN", "LALPATHLAB", "DIVISLAB", "TATAELXSI"]
BENCHMARK_INDEX = "Nifty 500"

# Hurdles (percent).
HURDLE_ROC = 15.0
HURDLE_REVENUE = 12.0
HURDLE_EPS = 12.0
DRAWDOWN_TRIGGER = 20.0         # a fall from the peak this deep counts as a crisis
CASH_CONVERSION = 70.0          # operating cash flow / EBITDA

ARCHIVE = market.ARCHIVE
NSE = "https://www.nseindia.com"
URL_RESULTS_PAGE = NSE + "/companies-listing/corporate-filings-financial-results"
URL_RESULTS_LIST = NSE + "/api/corporates-financial-results?index=equities&symbol={sym}&period=Quarterly"
URL_RESULTS_DATA = NSE + "/api/corporates-financial-results-data?{qs}"
URL_INTEGRATED_PAGE = NSE + "/companies-listing/corporate-integrated-filing"
URL_INTEGRATED = (NSE + "/api/integrated-filing-results?symbol={sym}"
                  "&type=Integrated%20Filing-%20Financials&page={page}&size=50")
URL_OLD_BHAV = ARCHIVE + "/content/historical/EQUITIES/{y}/{mon}/cm{dd}{mon}{y}bhav.csv.zip"
URL_BHAV = market.URL_BHAV                     # sec_bhavdata_full, from 2020
URL_INDEX_CLOSE = market.URL_INDEX_CLOSE
URL_EQUITY_LIST = ARCHIVE + "/content/equities/EQUITY_L.csv"
URL_SYMBOL_CHANGES = ARCHIVE + "/content/equities/symbolchange.csv"
URL_INTRADAY = NSE + "/api/chart-databyindex-dynamic?index={ident}&type=symbol"   # latest session
OLD_BHAV_UNTIL = "2024-07-05"                  # NSE stopped the old bhavcopy after this week

# Rows of the grid, top to bottom. `applies` limits a row to financial ("fin") or
# non-financial ("nonfin") companies; others apply to all.
GROUPS = [
    ("book", "The book's screen"),
    ("crisis", "Through the crises"),
    ("support", "Supporting checks (not part of the book's screen)"),
]
ROWS = [
    {"id": "roc", "tag": "≥ 15%", "group": "book", "label": "Return on capital",
     "short": "RoC", "unit": "%", "hurdle": "15% or more",
     "how": "ROCE: trailing-12-month profit before interest and tax / average (equity + "
            "borrowings), from the balance sheets filed with results since late 2022. Before that "
            "NSE filings state net worth but not borrowings, so the row uses RoE (trailing-12-month "
            "profit / average shareholders' equity), the measure the authors' earlier Coffee Can "
            "screen used. Banks, NBFCs and other financial companies: RoE throughout.",
     "why": "The book's core filter: returns on capital above 15% in every single year."},
    {"id": "rev", "tag": "≥ 12%", "group": "book", "label": "Revenue growth",
     "short": "Revenue", "unit": "%", "hurdle": "12% or more",
     "how": "Trailing-12-month revenue from operations against the same 12 months a year "
            "earlier. Banks: total income.",
     "why": "The authors require revenue growth of at least 12%."},
    {"id": "gdp", "tag": "> GDP", "group": "book", "label": "Grew faster than India",
     "short": "vs GDP", "unit": "pts", "hurdle": "above nominal GDP growth",
     "how": "Revenue growth minus India's nominal GDP growth over the same 12 months "
            "(fiscal-year figures, blended by quarter).",
     "why": "Enduring companies have \"grown faster than India itself, year after year\"."},
    {"id": "eps", "tag": "≥ 12%", "group": "book", "label": "EPS growth",
     "short": "EPS", "unit": "%", "hurdle": "12% or more",
     "how": "Trailing-12-month earnings per share against a year earlier, restated for "
            "splits and bonuses.",
     "why": "The book's third test: EPS growth of at least 12%."},
    {"id": "dd", "tag": "fall ≥ 20%", "group": "crisis", "label": "Crisis test",
     "short": "Crisis", "unit": "%", "hurdle": "a deep fall with returns intact",
     "how": "Deepest fall from the previous price peak during the period. Falls of 20% or "
            "more are scored: green when return on capital was still at or above 15% "
            "(a crisis the business rode out), red when it was below. Shallower falls are "
            "neutral.",
     "why": "The book's subtitle: great companies turn crisis into opportunity. Its authors "
            "find 70-90% drawdowns about once a decade in compounders that came out stronger."},
    {"id": "rel", "tag": "12 months", "group": "crisis", "label": "Beat the Nifty 500",
     "short": "vs market", "unit": "pts", "hurdle": "ahead over 12 months",
     "how": "12-month price return minus the Nifty 500's, at the end of the period. "
            "Dividends are not included.",
     "why": "Whether the market rewarded the compounding. The book's five delivered "
            "roughly 100-fold over 20 years."},
    {"id": "cash", "tag": "≥ 70%", "group": "support", "label": "Cash conversion",
     "short": "Cash", "unit": "%", "hurdle": "70% or more", "applies": "nonfin",
     "how": "Operating cash flow / EBITDA for the fiscal year (EBITDA = profit before tax + "
            "finance costs + depreciation - other income). Not meaningful for lenders.",
     "why": "A check on the clean accounts the authors screen for: profits that turn into cash."},
    {"id": "val", "tag": "P/E", "group": "support", "label": "Valuation vs own history",
     "short": "P/E", "unit": "x", "hurdle": "at or below its 10-year median P/E",
     "how": "Price / trailing-12-month EPS as known on that date, against the company's own "
            "median over the ten years. Green is cheaper than usual, red dearer.",
     "why": "Context, not a test from the book: whether the quality was already in the price."},
]
