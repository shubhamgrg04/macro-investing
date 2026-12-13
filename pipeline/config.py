"""What the dashboard tracks, and where the files live."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "data" / "store"
OUT = ROOT / "site" / "data" / "dashboard.json"

INDEX_HISTORY_START = "2020-01-01"   # ~6y of index closes + valuations
STOCK_HISTORY_DAYS = 600             # calendar days of stock prices (needs > 1y for 52w / 200DMA)
STOCK_RETENTION_DAYS = 800           # older stock partitions are pruned
CONSTITUENT_TTL_DAYS = 7             # index membership changes rarely; refetch weekly
HOLIDAY_GRACE_DAYS = 3               # a 404 newer than this may just be "not published yet"

BENCHMARK = "n500"
# NSE moved its index P/E from standalone to consolidated earnings on 31 Mar 2021.
# Earnings backed out of the P/E are not comparable across that date.
EARNINGS_COMPARABLE_FROM = "2021-04-01"

ARCHIVE = "https://nsearchives.nseindia.com"
URL_INDEX_CLOSE = ARCHIVE + "/content/indices/ind_close_all_{d:%d%m%Y}.csv"
URL_BHAV = ARCHIVE + "/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"
URL_CONSTITUENTS = ARCHIVE + "/content/indices/ind_{slug}list.csv"
URL_NSE_HOME = "https://www.nseindia.com/reports/fii-dii"
URL_NSE_FLOWS = "https://www.nseindia.com/api/fiidiiTradeReact"
URL_NSE_ACTIONS_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-actions"
URL_NSE_ACTIONS = ("https://www.nseindia.com/api/corporates-corporateActions"
                   "?index=equities&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}")
URL_MC_FLOWS = "https://www.moneycontrol.com/markets/fii-dii-data/"

# id, NSE index name, display name, group, constituent list slug (or None),
# Nifty 500 "Industry" fallback used when NSE publishes no constituent file.
INDICES = [
    ("n50", "Nifty 50", "Nifty 50", "size", "nifty50", None),
    ("nn50", "Nifty Next 50", "Next 50", "size", "niftynext50", None),
    ("mid150", "Nifty Midcap 150", "Midcap 150", "size", "niftymidcap150", None),
    ("sml250", "Nifty Smallcap 250", "Smallcap 250", "size", "niftysmallcap250", None),
    ("mic250", "Nifty Microcap 250", "Microcap 250", "size", None, None),
    ("n500", "Nifty 500", "Nifty 500", "size", "nifty500", None),

    ("bank", "Nifty Bank", "Banks", "sector", "niftybank", None),
    ("pvtbank", "Nifty Private Bank", "Private banks", "sector", "nifty_privatebank", None),
    ("psubank", "Nifty PSU Bank", "PSU banks", "sector", "niftypsubank", None),
    ("fin", "Nifty Financial Services", "Financials", "sector", "niftyfinance", None),
    ("it", "Nifty IT", "IT", "sector", "niftyit", None),
    ("auto", "Nifty Auto", "Auto", "sector", "niftyauto", None),
    ("fmcg", "Nifty FMCG", "FMCG", "sector", "niftyfmcg", None),
    ("pharma", "Nifty Pharma", "Pharma", "sector", "niftypharma", None),
    ("health", "Nifty Healthcare Index", "Healthcare", "sector", "niftyhealthcare", None),
    ("metal", "Nifty Metal", "Metals", "sector", "niftymetal", None),
    ("realty", "Nifty Realty", "Realty", "sector", "niftyrealty", None),
    ("media", "Nifty Media", "Media", "sector", "niftymedia", None),
    ("oilgas", "Nifty Oil & Gas", "Oil & gas", "sector", "niftyoilgas", None),
    ("energy", "Nifty Energy", "Energy", "sector", "niftyenergy", None),
    ("durables", "Nifty Consumer Durables", "Consumer durables", "sector", "niftyconsumerdurables", None),
    ("chem", "Nifty Chemicals", "Chemicals", "sector", None, "Chemicals"),
    ("capgoods", "Nifty Capital Goods", "Capital goods", "sector", None, "Capital Goods"),
    ("power", "Nifty Power", "Power", "sector", None, "Power"),
    ("telecom", "Nifty Telecommunications", "Telecom", "sector", None, "Telecommunication"),

    ("infra", "Nifty Infrastructure", "Infrastructure", "theme", "niftyinfra", None),
    ("commod", "Nifty Commodities", "Commodities", "theme", "niftycommodities", None),
    ("consum", "Nifty India Consumption", "Consumption", "theme", "niftyconsumption", None),
    ("pse", "Nifty PSE", "Public sector", "theme", "niftypse", None),
    ("mnc", "Nifty MNC", "MNCs", "theme", "niftymnc", None),
    ("defence", "Nifty India Defence", "Defence", "theme", None, None),
    ("capmkt", "Nifty Capital Markets", "Capital markets", "theme", None, None),
    ("mfg", "Nifty India Manufacturing", "Manufacturing", "theme", None, None),
    ("digital", "Nifty India Digital", "Digital", "theme", None, None),

    ("momentum", "Nifty200 Momentum 30", "Momentum", "style", None, None),
    ("alpha", "Nifty Alpha 50", "High alpha", "style", None, None),
    ("lowvol", "Nifty100 Low Volatility 30", "Low volatility", "style", None, None),
    ("quality", "NIFTY100 Quality 30", "Quality", "style", None, None),
    ("value", "NIFTY500 Value 50", "Value", "style", None, None),
    ("highbeta", "Nifty High Beta 50", "High beta", "style", None, None),
    ("equalwt", "NIFTY50 Equal Weight", "Equal weight", "style", None, None),
    ("dividend", "Nifty Dividend Opportunities 50", "Dividend", "style", None, None),
]

VIX_NAME = "India VIX"

# Stock size buckets, from index membership (first match wins).
CAP_BUCKETS = [("Large", "nifty100"), ("Mid", "niftymidcap150"), ("Small", "niftysmallcap250")]


def norm(name):
    """NSE changes the casing of index names over the years; compare on this."""
    return " ".join(name.lower().split())
