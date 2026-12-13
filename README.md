# India market map

A single page that answers "where is the Indian market moving?": valuations,
momentum, breadth, FII/DII flows, sector rotation and sector performance, with
filters to drill from the whole market down to a sector and its stocks.

## Run it

    python3 -m pipeline.update            # fetch what is missing, rebuild the data file
    python3 -m http.server 8765 -d site   # then open http://localhost:8765

No dependencies: the pipeline is Python standard library (3.9+), the page is
plain HTML, CSS and JavaScript with no build step.

## Where the data comes from

| What | Source |
|---|---|
| Index closes, P/E, P/B, dividend yield, turnover | NSE daily index file (`ind_close_all_DDMMYYYY.csv`) |
| Stock prices, traded value, delivery % | NSE daily bhavcopy (`sec_bhavdata_full_DDMMYYYY.csv`) |
| Index members, industry, size bucket | NSE constituent lists |
| Splits and bonuses | NSE corporate actions |
| FII and DII net buying | NSE (latest day) and Moneycontrol (last ~30 sessions) |

## Caching

- **The store is the cache.** `data/store/` holds everything already downloaded as
  CSV partitions (`indices/YYYY.csv`, `stocks/YYYY-MM.csv`). A day that is stored is
  never fetched again, so a daily run downloads two small files. The first run
  backfills from 2020 for indices and about 20 months for stocks.
- **Holidays are remembered** in `state.json`, but only once a missing file is more
  than three days old, so a file that is merely late still gets picked up.
- **Constituent lists** are refetched weekly; a failed fetch keeps the old list.
- **Flows accumulate.** The sources only expose about 30 sessions, so each run
  merges them into `flows.csv` and the history grows from the day you start.
- **The page** loads one file, `site/data/dashboard.json` (about 1 MB, ~250 KB
  gzipped), with `cache: 'no-cache'`: the browser revalidates on each visit and
  gets a 304 unless the daily update has landed.

## Daily update

`.github/workflows/update.yml` runs the pipeline on weekday evenings (India time),
commits the new store rows and data file, and publishes `site/` to GitHub Pages.
NSE sometimes refuses requests from cloud IP ranges outside India; if the scheduled
run fails for that reason, run it from a machine in India instead:

    30 19 * * 1-5  cd /path/to/macro-investing && python3 -m pipeline.update

## Things to know

- Stock returns are adjusted for splits and bonuses, not for dividends or
  demergers. The update log lists any one-day fall over 35% with no split or bonus
  on record, which is how a demerger shows up.
- Earnings are not published for indices, so they are backed out as price / P/E
  (trailing twelve months). NSE changed its P/E from standalone to consolidated
  earnings on 31 Mar 2021, so earnings growth is only shown from April 2022.
- Breadth counts use today's Nifty 500 members throughout.
- Sector-level institutional flows are not published daily. The page uses each
  sector's share of market turnover as the closest daily proxy.
- Rotation coordinates are a plain relative-strength calculation
  (`pipeline/metrics.py: rotation`), not the proprietary RRG formula.

## Company grid (`site/company/`)

A second page that explains one company: a GitHub-contribution-style grid with one
row per test from *The Art of Enduring* (Saurabh Mukherjea and Salil Desai, Penguin,
2026) and one column per week, month or fiscal year over the last ten years. Teal
cells clear the hurdle, orange cells miss it, and deeper colour means further from
the hurdle. Every NSE-listed equity is searchable.

    python3 -m enduring.update                  # first run: ~11 years of weekly prices + the book's five
    python3 -m enduring.update TITAN HDFCBANK   # add companies (20-60 s each)
    python3 -m enduring.update --universe nifty50   # or nifty500, book
    python3 -m enduring.serve                   # http://localhost:8765/company/

`enduring.serve` serves both apps and builds any company the first time you open it.
A plain static server (or GitHub Pages) shows only the companies already built.

Above the grid is a share-price chart in the style of Google Finance: range tabs, a
line coloured by direction over the range, and a crosshair that rewrites the quote as
you move along it (arrow keys too).

| Range | Data |
|---|---|
| 1D | NSE's intraday chart for the latest session, relayed by `enduring.serve` (`/company/live/SYMBOL.json`, cached 60 s, refreshed every minute while 1D is open). A static host has no 1D tab. |
| 1M, 6M, YTD, 1Y | Daily closes from the market map's store (`data/store/stocks`) |
| 5Y, Max | The company grid's weekly closes (from 2015) |

All of it is restated for splits and bonuses. NSE serves intraday prices for one
session only, so there is no 5D view.

`site/company/data/` is generated from `data/enduring/` and `data/store/`, and it changes
every day, so it is not committed. The scheduled job rebuilds it before publishing.

| Row | Desired | Source of the hurdle |
|---|---|---|
| Return on capital | 15% or more | The book's core filter, every single year |
| Revenue growth | 12% or more | The authors' screen |
| Grew faster than India | above nominal GDP growth | "Grown faster than India itself, year after year" |
| EPS growth | 12% or more | The book's third test |
| Crisis test | a 20%+ fall with return on capital still 15%+ | The book's subtitle: crisis into opportunity |
| Beat the Nifty 500 | ahead over 12 months | Whether the market rewarded it |
| Cash conversion *(supporting)* | operating cash flow / EBITDA 70%+ | A clean-accounts check, not in the book's screen |
| Valuation vs own history *(supporting)* | P/E at or below its 10-year median | Context, not in the book's screen |

Where the numbers come from, all from NSE:

| What | Source |
|---|---|
| Quarterly results, Mar 2017 to Dec 2024 | XBRL files from NSE's financial results feed |
| Quarterly results before Mar 2017 | The same feed's tabulated data (values in Rs lakh) |
| Quarterly results from 2025 | XBRL from SEBI's Integrated Filing (Financials) feed |
| Weekly prices | Bhavcopy at the last trading day of each week (old zip format to Jul 2024, `sec_bhavdata_full` after) |
| Splits and bonuses | NSE corporate actions |
| Company names, listing dates | NSE's `EQUITY_L.csv` |
| India's nominal GDP growth | `enduring/india_gdp.csv`: RBI Handbook (to FY2023), MOSPI 2022-23-base series (FY2024 on); update it when MOSPI revises |

Screener.in has tidier ten-year tables, but its terms allow personal viewing only and
forbid copying or public display, and its robots.txt disallows the chart API, so it
is not used.

Caching works like the market map: `data/enduring/` is the store. A stored week, split
or filing is never fetched again. Weekly prices for every NSE equity take about
27 MB of CSV, and each company's parsed filings take about 30 KB. A routine run fetches the new week
and looks for new filings for each built company every three days.

Things to know:

- **Return on capital is ROCE where it can be.** Balance sheets appear in the XBRL
  only from late 2022. Before that, annual results state net worth (paid-up capital
  plus reserves) but not borrowings, so the row falls back to RoE, which is what the
  authors' earlier Coffee Can screen used and is stricter for debt-free companies.
  Banks, NBFCs and other financial companies use RoE throughout. Each cell's tooltip
  says which measure it used.
- **Fundamentals change once a quarter.** Weekly and monthly cells show trailing
  12-month figures for the quarter that contains them; the price rows change weekly.
- **Gaps are real.** Some filings omit reserves, and NSE's list occasionally skips a
  quarter or links the wrong year's file. The parser trusts each XBRL's own period,
  recovers a mislinked quarter from NSE's tabulated copy, and rebuilds a missing
  quarter from the next quarter's year-to-date figures. Anything still missing is
  drawn hatched, and the scorecard names the years without data.
- **Filer errors are caught, not trusted.** Real filings contain year-to-date columns
  that repeat the quarter, amounts in the wrong unit (Trent, March 2022: 100x small),
  pre-2017 EPS 100x too large (Asian Paints, Eicher), a consolidated EPS at twice the
  standalone (Maruti, March 2024) and a full-year profit with the wrong sign (IndiGo).
  `metrics.merge_filings` drops or recomputes each of these; `tests/test_enduring.py`
  has a case for every one.
- **Missing splits are inferred.** NSE's corporate-action list misses some (JSW Steel's
  1:10 split in January 2017). A one-day fall of a third or more, in a week the market
  did not crash, is treated as a corporate action: a standard split/bonus ratio restates
  prices and EPS, anything else (Tata Motors' demerger, October 2025) restates prices only.
  These rows are marked "inferred" in `data/enduring/actions.csv`.
- **Renamed symbols are followed** through NSE's symbol-change list, so ETERNAL's
  history starts at Zomato's listing and LTM's at LTI's.
- Consolidated figures are used where filed, standalone otherwise, and no growth rate
  compares one basis with the other. A growth rate off a loss-making year, or a return on
  negative net worth, is shown as "not meaningful" (neutral grey), not as a number.
- **Coverage gaps:** insurers (HDFC Life, SBI Life) have results only from SEBI's 2025
  integrated filings, and NSE's feed holds no pre-2023 results for Nestlé India. Some
  companies leave reserves blank in some years (Maruti FY2017-22), which hides return on
  capital for those years.
- Only NSE-listed companies are covered; BSE-only listings are not.

## Tax map (`site/tax/`)

A third page that reads India's direct taxes for a macro or sector investor: how this
year's collections are running against the Union Budget, what advance tax says about
profits before results are filed, thirty years of corporation and income tax against
GDP, which industries and which sizes of company earn India's profits and what rate
they pay, what the country's income tax filers earn and owe, and which states the
tax is collected in. Every number comes from a file the Government of India publishes,
and the page lists each file with a link.

    pip install pdfplumber                 # only the extraction step needs it
    python3 -m taxes.extract               # fetch any missing originals, re-extract every table
    python3 -m taxes.extract --no-fetch    # re-extract from data/tax/raw only
    python3 -m taxes.build                 # data/tax/*.csv -> site/tax/data/tax.json (standard library)
    python3 -m http.server 8765 -d site    # http://localhost:8765/tax/

| What | Source |
|---|---|
| Collections so far this year, refunds, advance tax | Income Tax Department, direct tax collection releases (Jul 2024 to Nov 2026) |
| Collections FY 2000-01 to 2024-25, tax to GDP, buoyancy, by state, taxpayers and filers | Income Tax Department, Time Series Data (Nov 2025) |
| Collections FY 1995-96 to 1999-2000 | Department of Revenue, details of direct tax collection |
| Returns by income and by size of tax bill, sources of income | Income Tax Department, Income Tax Return Statistics, AY 2014-15 to 2023-24 |
| Company profits and tax by industry and by size of profit | Receipt Budget, statement of revenue impact of tax incentives (Annex 7), editions 2018-19 to 2026-27 |
| Budget estimates | Receipt Budget 2026-27, tax revenue table |

`taxes.extract` checks every table against its own printed totals (heads against the
total, gross less refunds against net, rows against the "Total" row) and stops if one
does not reconcile. Where a published table contradicts itself, the figure that agrees
with the rest of the table is used and the difference is listed in `KNOWN` in
`taxes/extract.py` and on the page.

Things to know:

- incometaxindia.gov.in blocks automated downloads, so the originals are fetched from the
  Internet Archive's copies of the same URLs. Four 2026-27 releases (17 Jun, 13 Jul,
  17 Sep, 10 Nov 2026) are not archived and are read from the tables reproduced by
  TaxGuru and TaxClue; `data/tax/sources.csv` marks them `reproduced` and the page
  stars them.
- "Income tax" on the page is non-corporate tax plus securities transaction tax, which is
  how the Union Budget's "Taxes on Income" line is defined.
- The return statistics group tax payable by the size of the tax bill, not by income, so
  tax cannot be split by income band.
- Missing editions: the FY 2020-21 company statement (published as scanned images),
  AY 2015-16 and AY 2018-19 return statistics, and the 10 Nov 2024 release.
- `data/tax/raw/` (the originals, about 45 MB) is not committed; `data/tax/sources.csv`
  holds each file's URL and SHA-256. The CSVs and `site/tax/data/tax.json` are committed,
  and change only when a new release is extracted.

## Tests

    python3 -m unittest discover -s tests
