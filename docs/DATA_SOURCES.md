# Data-source register

All URLs live in `backend/marketlens/endpoints.toml`. Last verified: **15 December 2026**.
Use is polite: a browser-like User-Agent, about one request a second per host, exponential
back-off, a local raw cache, incremental updates only. A 403 is respected.

## In use (Phase 1)

| Data | Source | `endpoints.toml` key | History | Label in the app | Notes |
|---|---|---|---|---|---|
| Daily OHLCV with ISIN | NSE CM-UDiFF bhavcopy | `nse.bhav_udiff` | 8 Jul 2024 onwards | end-of-day | Includes names that later delisted. |
| Daily OHLCV with ISIN (older) | NSE legacy bhavcopy | `nse.bhav_legacy` | to 5 Jul 2024 (files exist back to the 1990s; ISIN from about 2011) | end-of-day | |
| Delivery quantity and % | NSE full bhavcopy | `nse.bhav_full` | 2020 onwards | end-of-day | No ISIN in the file; joined to the bhavcopy by symbol and series for the same day. "-" means not published: stored as null. |
| Market cap, shares outstanding, face value | NSE daily bundle, `mcap*.csv` | `nse.pr_bundle` | recent years (older bundles do not carry it) | end-of-day | A face-value change with no listed split/consolidation becomes a derived action (status `estimated`) when the closes confirm it (decision 59). |
| Corporate actions | NSE daily bundle, `bc*.csv` | `nse.pr_bundle` | 2016 and earlier onwards | end-of-day | Purpose text is parsed (`calc/adjust.py`); unparsed splits/bonuses show on the data-quality panel. NSE repeats and sometimes re-dates actions, lists bonus debentures/preference shares and omits some splits: each split/bonus is checked against the closes before it adjusts prices (decision 59). |
| Board meeting notices | NSE daily bundle, `bm*.txt` | `nse.pr_bundle` | as above | end-of-day | Stored now; used for the results calendar in Phase 3. |
| Index closes, P/E, P/B, dividend yield, India VIX | NSE index close file | `nse.index_close` | 2014 and earlier onwards | end-of-day | Old names (CNX Nifty…) are mapped to current ones. |
| Security list | NSE `EQUITY_L.csv` | `nse.equity_list` | current | end-of-day | |
| Index constituents and industry | NSE index list CSVs | `nse.index_lists.*` | current | end-of-day | 19 lists; Nifty Total Market gives industry for 750 companies. |
| BSE prices, scrip codes | BSE CM-UDiFF bhavcopy | `bse.bhav_udiff` | Jul 2024 onwards | end-of-day | BSE-only companies and the ISIN ↔ scrip-code map. No delivery data. |
| Fundamentals (fallback), sector/industry, short profile | Yahoo Finance through `yfinance` | `yahoo.*` | about 5 years annual, 5–6 quarters | delayed | Unofficial aggregator. Basis not stated (treated as consolidated). No filing dates. USD reporters are quarantined. |
| Fundamentals from my files | CSV / Excel import | n/a | whatever the file holds | imported | Includes the "Data Sheet" of a workbook exported from my own Screener.in account. |

## In use (Phase 2)

| Data | Source | `endpoints.toml` key | History | Label in the app | Notes |
|---|---|---|---|---|---|
| Quarterly and annual results: P&L, balance sheet, cash flow, standalone and consolidated; segments; expense schedules; bank and NBFC formats | NSE results listings + XBRL files on the archive host | `nse.filings.results`, `nse.filings.integrated`, `nse.filings.xbrl_file` | XBRL from about FY2019; results from March 2025 come through the "integrated filing" listing | end-of-day, reported | Parsed by our own reader. Cash flow for full years only; balance sheets at year-end and half-year. Insurance-format results are not mapped yet (those companies keep the fallback). |
| Filing timestamps | The same listings (exchange broadcast time, IST) | as above | with each filing | reported | Stored as `filed_at` on every fact: point-in-time screens and Phase 3 rely on it. |
| Annual P&L before XBRL | NSE results viewer | `nse.filings.results_detail` | about FY2011 to FY2018 | end-of-day, reported | Rs lakh, unit verified against EPS per filing. No balance sheet or cash flow. |
| Shareholding pattern | NSE shareholding listing + XBRL | `nse.filings.shareholding` | promoter and public % for 12 years; full categories for the quarters downloaded | end-of-day, reported | Categories: promoters, foreign and domestic institutions, mutual funds, insurers, individuals, others; named holders above 1%. |
| Promoter pledge | NSE pledge disclosure; the pattern file as a cross-check | `nse.filings.pledge` | latest quarter per fetch (history builds up) | end-of-day, reported | Promoter encumbrance is kept apart from shares pledged in the depository by other holders. |
| Announcements | NSE corporate announcements | `nse.filings.announcements`, `announcements_range` | two years per company on Refresh; market-wide day by day | end-of-day | Subject, the exchange's text, broadcast time and a link to the original. Nothing is summarised. |
| Credit-rating disclosures | NSE | `nse.filings.credit_ratings` | about three years | end-of-day | Matched to companies by symbol or exact name. |
| News headlines | Google News RSS by company name; Economic Times and Business Standard market feeds | `news.*` | recent | delayed | Headline, publisher, time, link only. |

## In use (Phase 3)

No new source: the PEAD engine and backtests are built from what Phases 1 and 2 already load.

| Data | From | Notes |
|---|---|---|
| Result event times | NSE results-filing listings (`result_filings.filed_at`) and NSE announcements ("Outcome of Board Meeting" carrying the results) | Earliest of the two; the source is shown per event. |
| Surprise figures | Stored quarterly and annual facts, point in time (`filed_at`) | XBRL from about FY2019, so SUE starts around 2021-22. |
| Price reaction, abnormal returns, backtest prices | NSE bhavcopy (adjusted on read), Nifty 500 and NSE sector index closes | Includes securities that later stopped trading. |
| Results calendar | NSE board-meeting notices (daily bundle) | Already stored since Phase 1. |
| Consensus estimates | none | The consensus-surprise column stays hidden; nothing is estimated. |

## Tried and not used

| Source | Result on 15 Dec 2026 | What we do instead |
|---|---|---|
| `nseindia.com/api/quote-equity` (four-level industry) | 403 to automated requests | Industry from index lists; finer industry from Yahoo. |
| `api.bseindia.com/.../ListofScripData` | 403 to automated requests | Scrip codes from the BSE bhavcopy. |
| `api.bseindia.com/.../AnnSubCategoryGetData` (BSE announcements and results) | 403 to automated requests | NSE filings; BSE-only companies keep the fallback or my imports. |
| `moneycontrol.com/rss` | 403 to automated requests | The other three news feeds. |
| `nse-xbrl-parser` (PyPI) | Assessed from its documentation; not run | Our own parser (decision 26). |

## Planned

| Phase | Data | Intended source |
|---|---|---|
| 4 | Insider (PIT) and takeover (SAST) disclosures, bulk and block deals | NSE filings feeds |
| 4 | FII/DII cash, participant-wise F&O OI, F&O bhavcopy, ASM/GSM, deals, holidays | NSE daily reports |
| any | Consensus estimates | None by default. Only a licensed `EstimatesProvider` that I configure; otherwise the features stay off. |
| any | Intraday or live quotes | Only a licensed or broker feed (read-only, keys in the Keychain). |
