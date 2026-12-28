# Data-source register

All URLs live in `backend/marketlens/endpoints.toml`. Last verified: **16 December 2026** (Phase 4, 5 and 6 sources).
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
| Fundamentals (fallback), sector/industry, short profile | Yahoo Finance through `yfinance` | `yahoo.*` | about 5 years annual, 5–6 quarters | delayed | Unofficial aggregator. Basis not stated (treated as consolidated). No filing dates. USD reporters are quarantined, and so are yearly figures that contradict the company's own quarters (decision 105). |
| Fundamentals from my files | CSV / Excel import | n/a | whatever the file holds | imported | Includes the "Data Sheet" of a workbook exported from my own Screener.in account. |

## In use (Phase 2)

| Data | Source | `endpoints.toml` key | History | Label in the app | Notes |
|---|---|---|---|---|---|
| Quarterly and annual results: P&L, balance sheet, cash flow, standalone and consolidated; segments; expense schedules; bank and NBFC formats | NSE results listings + XBRL files on the archive host | `nse.filings.results`, `nse.filings.integrated`, `nse.filings.xbrl_file` | XBRL from about FY2019; results from March 2025 come through the "integrated filing" listing | end-of-day, reported | Parsed by our own reader. Cash flow for full years only; balance sheets at year-end and half-year. Insurance-format results are not mapped yet (those companies keep the fallback). |
| Filing timestamps | The same listings (exchange broadcast time, IST) | as above | with each filing | reported | Stored as `filed_at` on every fact: point-in-time screens and Phase 3 rely on it. |
| Annual P&L before XBRL | NSE results viewer | `nse.filings.results_detail` | about FY2011 to FY2018 | end-of-day, reported | Rs lakh, unit verified against EPS per filing. General, banking (decision 92), FY2018 Ind-AS and NBFC layouts. Banks: capital adequacy, and NPAs for FY2018. No balance sheet or cash flow. |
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

## In use (Phase 4)

| Data | Source | `endpoints.toml` key | History | Label in the app | Notes |
|---|---|---|---|---|---|
| Participant-wise open interest (Client, DII, FII, Pro): index and stock futures and options | NSE archives `fao_participant_oi_DDMMYYYY.csv` | `nse.market.participant_oi` | years back; the app loads two years on first launch | end-of-day | A file whose participants do not add up to its TOTAL (beyond rounding) or whose date differs is quarantined. Feeds the FII futures reading of the mood gauge. |
| Index option and futures open interest (put-call ratio) | NSE F&O bhavcopy, UDiFF from 8 Jul 2024, legacy before | `nse.market.fo_udiff`, `fo_legacy` | as above | end-of-day | Only open interest per index is kept; the file is not stored. |
| FII/FPI and DII cash-market buying and selling | NSE report (NSE + BSE + MSEI; and NSE alone) | `nse.market.fii_dii_all`, `fii_dii_nse` | latest day only: history builds up from 15 Dec 2026 | end-of-day, provisional | Revisions are logged. |
| ASM (long and short term) and GSM lists | NSE surveillance reports | `nse.market.asm`, `gsm` | today's lists; stays tracked from 15 Dec 2026 | end-of-day | Feeds the ASM/GSM red flag and alerts. |
| Bulk, block and short-selling deals | NSE large-deals snapshot | `nse.market.large_deals` | latest day only: builds up from 14-15 Dec 2026 | end-of-day | Client names as disclosed. |
| Insider trades (SEBI PIT) | NSE disclosures, per company | `nse.market.insider_company` | two years per company fetched | end-of-day | Fetched on Refresh and for watchlist companies each evening. |
| Takeover disclosures (SAST Regulation 29) | NSE disclosures | `nse.market.sast` | last seven days each evening, accumulating | end-of-day | |
| IPOs: open, upcoming, recently closed | NSE public issues | `nse.market.ipo_current`, `ipo_upcoming`, `ipo_past` | current, plus closed in the last 120 days | end-of-day | The past-issues list (about 0.5 MB) is fetched at most every three days. |
| Trading holidays | NSE holiday master | `nse.market.holidays` | current year | end-of-day | Also used so that holidays do not count as missed trading days. |
| Corporate actions ahead (ex-dates for the next 60 days) | NSE corporate-actions listing | `nse.market.corporate_actions_upcoming` | forward calendar | end-of-day | Shown on the calendar only; price adjustment still comes from the daily bundle (decision 59). |
| Index of Industrial Production (general index, growth) | MoSPI official API | `mospi.iip_monthly` | base 2022-23, April 2023 onwards | official statistics | Fetched at most weekly. |
| Breadth, delivery %, 52-week highs and lows, Market Mood | Calculated from the NSE files above and the bhavcopy | — | 2016 onwards (delivery from 2020) | end-of-day | See the formula catalogue, section Market Pulse. |
| Macro, commodity and production series I import | CSV / Excel | — | whatever the file holds | imported | Re-imports log changed values. |

## In use (Phase 5)

| Data | Source | `endpoints.toml` key | History | Label in the app | Notes |
|---|---|---|---|---|---|
| Mutual-fund NAVs (latest) | AMFI `NAVAll.txt` | `amfi.nav_latest` | latest day | end-of-day, reported | Only for funds held in a portfolio; at most every six hours and in the evening update. Verified 16 Dec 2026 (1.5 MB, NAVs of 15 Dec 2026). |
| Mutual-fund NAVs of 31 Jan 2018 | AMFI NAV history report | `amfi.nav_on_date` | one day | reported | For grandfathering equity funds bought before 1 Feb 2018; fetched once into the raw cache. |
| My trades and holdings | My own files: Zerodha, Groww and Upstox tradebooks, contract notes (PDF/CSV/XLSX), CAS PDFs (CAMS, KFintech, NSDL, CDSL), any CSV/XLSX | n/a | whatever the file holds | imported | Read on this Mac; CAS through the open-source `casparser`. Nothing is uploaded. No broker login or API is used. |
| Splits, bonuses, dividends for portfolios | NSE corporate actions (Phase 1 source) | `nse.pr_bundle` | as loaded | estimated (dividends) | Dividends implied by the records are labelled estimates (gross, before TDS). |
| Benchmark | NSE index closes (Phase 1 source) | `nse.index_close` | 2016 onwards as loaded | end-of-day | Price indices: their dividends are not included (no total-return series loaded). |

Not used: broker APIs (none configured; read-only access with keys in the Keychain remains possible later, never passwords).

## In use (Phase 6)

| Data | Source | `endpoints.toml` key | History | Label in the app | Notes |
|---|---|---|---|---|---|
| Concall transcripts and investor presentations | PDF attachments of the company's NSE announcements (categories concall / presentation), already loaded with the announcements | `nse.filings.announcements` (links on the archive host) | the announcements loaded (two years on Refresh) | reported | Fetched only when I choose them on the Documents page or tab, up to 6 at a time, one request a second. Verified 16 Dec 2026 on RELIANCE (Q1 and Q2 FY27 transcripts, Q2 FY27 presentation). A short covering letter is labelled as such. |
| Annual reports | NSE annual-report listing (PDF, or a ZIP holding it for older years) | `nse.filings.annual_reports` | as listed by NSE | reported | Listed per company; fetched only when chosen. NSE-listed companies only. |
| My own documents | PDFs I drop in | n/a | n/a | imported | Read on this Mac with PDFium; never uploaded. Scans without text are kept but not searchable. |
| Local AI model | Ollama's model library (`qwen3:8b` by default) | n/a (Ollama's own registry) | n/a | n/a | Downloaded only when I press the button in Settings; afterwards it runs offline on this Mac. Nothing of mine is sent. No cloud model is used. |
| Concall tone, technicals, summaries | Calculated by Market Lens | n/a | n/a | calculated | Formulas in the catalogue (`concall_tone`, `tech_*`); summary items carry the page and quotation they rest on. |

## Tried and not used

| Source | Result on 15 Dec 2026 | What we do instead |
|---|---|---|
| `nseindia.com/api/quote-equity` (four-level industry) | 403 to automated requests | Industry from index lists; finer industry from Yahoo. |
| `api.bseindia.com/.../ListofScripData` | 403 to automated requests | Scrip codes from the BSE bhavcopy. |
| `api.bseindia.com/.../AnnSubCategoryGetData` (BSE announcements and results) | 403 to automated requests | NSE filings; BSE-only companies keep the fallback or my imports. |
| `moneycontrol.com/rss` | 403 to automated requests | The other three news feeds. |
| `nse-xbrl-parser` (PyPI) | Assessed from its documentation; not run | Our own parser (decision 26). |
| `nseindia.com/api/historical/bulk-deals`, `historical/block-deals` | 503 to automated requests (16 Dec 2026) | The daily large-deals snapshot, stored each evening. |
| `nseindia.com/api/corporates-pit` without a symbol (market-wide insider trades) | Returns no rows (16 Dec 2026) | The same listing per company. |
| MoSPI API, CPI (base 2024) | Not offered; the 2012-base series ends in December 2025 | CPI is import-only. |

## Planned

| Phase | Data | Intended source |
|---|---|---|
| any | Consensus estimates | None by default. Only a licensed `EstimatesProvider` that I configure; otherwise the features stay off. |
| any | Intraday or live quotes | Only a licensed or broker feed (read-only, keys in the Keychain). |
