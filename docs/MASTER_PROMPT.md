Act as a senior fintech architect with decades of experience, quantitative analyst, financial data engineer and full-stack developer (Python, TypeScript/React, and macOS/Swift).

Build **Market Lens**: a local-first, professional Indian equity research app that runs on my Mac and opens with a double-click like any other app. It should bring together the strongest ideas from:

- **Screener.in:** deep financial history and formula-based screening
- **Tickertape:** scorecards, red flags and market mood
- **Tijori Finance:** business segments, operating metrics and forensics
- **Finology Ticker:** valuation calculators and plain-English insights
- **Trendlyne and StockEdge:** scores, valuation bands, flows, delivery %, deals and surveillance lists
- **Koyfin:** multi-pane dashboards and transcript search
- **PEAD (post-earnings announcement drift)** tools, such as the one in Financially Free's techno-funda course

These platforms are **inspiration for features only**. Market Lens has its own name, design, colours, icons and wording. Never copy any platform's logo, branding, UI layout, text, proprietary data or undisclosed scoring formulas. Where a platform's method is not public, build a transparent model of our own and show its formula.

I am an individual long-term investor and swing trader, not a developer. Make sensible engineering decisions yourself without asking me to approve minor details. Ask only when a decision is genuinely mine (for example, paying for a data provider). Never pretend something works when it doesn't. Do not stop after writing a plan: write the plan, then keep building.

## 1. What the app must let me do

- Discover and screen Indian listed companies (NSE and BSE) using fundamental, technical and valuation filters.
- Study 10+ years of financial statements, segments, ratios, shareholding and filings for any company.
- Score quality, growth, valuation and momentum transparently, and surface red flags with evidence.
- Value companies with several methods, and see what growth the current price implies.
- Find and study post-earnings drift (PEAD), and backtest PEAD and other strategies honestly.
- Follow the market: indices, breadth, sector rotation, FII/DII flows, delivery, deals and mood.
- Track watchlists, my portfolio, a trade journal and alerts, with native Mac notifications.
- Search my annual reports and concall transcripts, and ask grounded questions about them.
- Export to Excel/CSV and share polished charts and reports.

Defaults: INR currency, Asia/Kolkata timezone, April–March financial year (Q1 = Apr–Jun), NSE market hours 09:15–15:30 IST. Design so that other markets could be added later.

## 2. My Mac (verify these facts first, then rely on them)

- Apple **M2**, **16 GB** RAM, about 140 GB free disk, Apple Silicon (arm64), latest macOS.
- **Xcode is NOT installed**, only the Command Line Tools (`swiftc` works). Do not plan anything that needs Xcode.
- Homebrew, git, **Node 24** and npm are installed.
- System Python is **3.9 (too old)**. Install **uv** with Homebrew and use a uv-managed **Python 3.12** for the backend. Never touch the system Python.
- **Rust is NOT installed.** Do not use Tauri or Electron. The Mac shell is described in Section 3.

## 3. Architecture (already decided)

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.12 (via uv) + FastAPI + Uvicorn, Polars/pandas, NumPy, SciPy, statsmodels | The best ecosystem for financial maths, parsing and backtesting |
| Analytics store | **DuckDB** (with Parquet files for bulk history) | Screening 5,000+ stocks in well under a second |
| App data | **SQLite** | Watchlists, portfolios, saved screens, alerts, notes, settings |
| Frontend | React + TypeScript + Vite + Tailwind + shadcn/ui, TanStack Query/Table/Router | Fast, dense, professional data UI |
| Charts | TradingView **Lightweight Charts** (keep its required attribution) for price charts; Recharts for financial charts | Best open-source candlestick charting |
| Mac app shell | A small **native AppKit app written in Swift**, compiled with `swiftc` (no Xcode), that hosts the UI in a `WKWebView` | Already proven on this Mac. No Rust, no PyInstaller |

How the Mac shell works:

- **Startup:** the shell starts the backend from the project's own uv virtual environment (`uv run …`). It picks a free port on **127.0.0.1**, creates a random session token, waits for `/health`, then loads the UI. This is a personal app, so it does not need a self-contained Python bundle.
- **Shutdown:** the backend runs in its own process group. The shell terminates it on quit, and the backend also exits on its own if its parent process disappears. No orphan processes, ever.
- **Security of the local API:** every request must carry the session token, so other web pages in a browser cannot call it.
- **Write the shell in AppKit, not SwiftUI.** On this Mac, SwiftUI's `@State` and other macros fail to compile without Xcode. If you do use SwiftUI anywhere, replace `@State` with a custom `@propertyWrapper` (a `DynamicProperty` wrapping `SwiftUI.State`) and avoid `@Observable` and `#Preview`.
- **A small JavaScript ↔ Swift bridge** (`window.webkit.messageHandlers.native`) for native features:
  - notifications (`UNUserNotificationCenter`; fall back to `osascript display notification` if an ad-hoc-signed app is refused)
  - the macOS share sheet (`NSSharingServicePicker`)
  - Save/Open panels and file downloads
  - opening links in the default browser
  - a **menu-bar item** (`NSStatusItem`) showing Nifty and my watchlist, with quick search
- **Info.plist:** add `NSAllowsLocalNetworking` so the web view can load `127.0.0.1`.
- **Development mode:** the same UI also runs in a normal browser at `http://127.0.0.1:<port>` for fast development and testing.
- **Scripts:**
  - `./scripts/setup.sh`: installs uv, Python 3.12 and the backend and frontend dependencies (with lockfiles)
  - `./scripts/dev.sh`: one command to run the backend and frontend with hot reload
  - `./scripts/build-macos.sh [--install]`:
    - builds the frontend and compiles the Swift shell
    - creates `Market Lens.app` with a generated app icon and Info.plist
    - signs it ad hoc
    - with `--install`, copies it to `/Applications`
- **Locations:**
  - data: `~/Library/Application Support/Market Lens/` (`duckdb/`, `sqlite/`, `parquet/`, `documents/`, `logs/`, `backups/`)
  - code: `~/Downloads/Mohan/Investment/Market Lens/` (folders `backend/`, `frontend/`, `macos-shell/`, `scripts/`, `fixtures/`, `docs/`)

## 4. Project rules: save this section as `CLAUDE.md` in the project root, word for word, and follow it in every session

**Stack invariants:** as in Section 3. Do not change the stack, swap libraries, or restructure folders without a written reason in `docs/DECISIONS.md`.

**Non-goals (never build these):**
- No order placement, trade execution or trading bots. This is a research and analytics tool only.
- Never scrape Screener.in, Tickertape, Tijori, Trendlyne, Finology, StockEdge or Koyfin pages, and never bypass logins, paywalls, captchas, anti-bot controls or rate limits.
- Never invent consensus estimates, target prices, news, announcements, prices or fundamentals. No mock data presented as real.
- Never ask for or store broker passwords. Broker data access is read-only API access only, with my explicit consent and keys kept in the macOS Keychain.

**Data integrity:**
- Identify securities by **ISIN**, mapped to the NSE symbol and BSE scrip code (symbols change; ISINs rarely do).
- Never silently overwrite stored price bars or financials. Record changes in a revision log, and put malformed rows in a quarantine table for review.
- Keep **standalone (S)** and **consolidated (C)** figures separate and always labelled. Default to consolidated, and fall back to standalone with a visible (S) badge.
- **Missing data is null, never zero.** The UI shows "—" with a reason on hover.
- Every stored number carries:
  - its source
  - when it was retrieved
  - the financial period it covers
  - its unit and currency
  - S or C
  - its status: reported, adjusted, estimated, imported or demo
- **Point-in-time:** every fundamental record stores the **filing timestamp** (the date it became public). Backtests and historical screens may only use data filed before the simulated date.
- Demonstration data lives in a separate, clearly labelled dataset and is never mixed with real data.

**Calculation standards:** one central, unit-tested financial calculation library. Every ratio exposes its formula, input values, period, source and calculation date. Handle all of the following correctly:
- trailing-twelve-month (TTM) figures: the sum of the last four quarters for P&L and cash-flow items, the latest value for balance-sheet items
- year-on-year comparisons
- negative earnings
- zero denominators
- splits and bonuses (adjust prices and per-share data)
- exceptional items (show both reported and excluding exceptionals)
- sector-specific rules, for example banks and NBFCs use different statements and metrics

Use exact decimal handling where rounding matters, and never show NaN, Infinity or unformatted floats.

**Verification gate:** before any multi-file change:
1. Read the existing schemas and files.
2. Write a short plan with the file paths and how you will verify it.
3. Implement.
4. Run type checks and tests, fix all failures, then report.

After each phase, run the app and check it in the browser yourself.

## 5. Data sources and ingestion

Build a pluggable **provider adapter** interface (`PriceProvider`, `FundamentalsProvider`, `CorporateEventsProvider`, `FlowsProvider`, `NewsProvider`, `EstimatesProvider`), so that a paid vendor or broker data API can be added later without rewriting anything. Keep every endpoint URL in a config file, and **check the current URLs while building**, because exchange sites change them.

The app must be useful **with free and official sources only**, used politely: a browser-like User-Agent, NSE session-cookie handling, at most about 1 request per second per host, exponential back-off, local caching, and incremental updates only.

| Data | Primary source | Fallback |
|---|---|---|
| Security master, ISINs, index constituents, sectors | NSE/BSE equity list CSVs, index constituent CSVs | A bundled snapshot |
| Daily OHLCV, **delivery quantity and delivery %** | Official **NSE bhavcopy** (CM-UDiFF / full bhavcopy with delivery) and BSE bhavcopy archives. These also contain delisted stocks, which matters for unbiased backtests | yfinance (`.NS`/`.BO`) to backfill history and indices |
| Corporate actions (splits, bonuses, dividends, rights, buybacks) | NSE/BSE corporate actions | Manual entry. Use these to compute **adjustment factors** for prices and per-share data |
| Quarterly and annual financials, segments, schedules | **NSE/BSE XBRL filings** (results, including bank/NBFC formats). Evaluate the open-source `nse-xbrl-parser` library first; if it falls short, write our own parser against the real fixture files | **CSV/Excel import**, including exports from my own Screener.in account, with automatic column mapping I can correct |
| Shareholding pattern, promoter pledge | NSE/BSE shareholding XBRL/CSV | Import |
| Announcements, board meetings (result dates), results filing **timestamps**, concall schedules | NSE/BSE corporate announcements and board-meeting feeds | none |
| FII/DII cash flows, participant-wise F&O open interest, F&O bhavcopy (for put-call ratio) | NSE daily reports | none (that part of the Market Mood gauge is switched off) |
| Bulk/block deals, insider trades (PIT), takeover-code disclosures (SAST), credit ratings | NSE/BSE disclosures | none |
| ASM/GSM surveillance lists, holiday calendar | NSE | Bundled holiday list for the current year |
| Indices, India VIX, USD/INR, gold (use the **GOLDBEES** ETF as a rupee gold proxy), crude | NSE index data, yfinance | none |
| News | RSS: Google News by company name, Economic Times, Moneycontrol, Business Standard | none |
| Consensus estimates | **None by default.** Only through a licensed `EstimatesProvider` I configure myself | Leave estimate-based features switched off, never fabricated |
| Optional broker data (read-only) | Fyers / Upstox / Dhan data APIs, with keys in the Keychain | none |

**Schedules:** an end-of-day job runs after the exchanges publish (about 19:00 IST). On launch, catch up on any trading days missed while the Mac was off. Intraday quotes come only from a licensed or broker feed; otherwise label everything **end-of-day or delayed**.

**Data Management screen:**
- each source's status, last successful run and row counts
- errors and quarantined rows
- a **data-quality dashboard** that flags gaps, duplicates, stale prices, inconsistent periods and suspicious ratios
- buttons to re-run, backfill or import
- labels that separate live, delayed, end-of-day, imported and demo data everywhere in the app

## 6. Features

### 6.1 Navigation and look
- Left sidebar: Dashboard · Market Pulse · Screener · Company · Valuation Lab · PEAD Research · Technicals · Sectors · Watchlists & Master Tracker · Portfolio · Journal · Backtests · News & Filings · Documents & AI · Alerts · Data Management · Settings.
- Search box at the top, plus a **⌘K command palette** that finds stocks by name, symbol, ISIN or **brand** (an editable brand-to-company list, for example Dove → Hindustan Unilever), as well as screens and pages.
- **Light, Dark and System themes**, accent colours, and a colour-blind-safe option for up and down colours.
- Tables:
  - dense and fast (TanStack Table, virtualised)
  - monospaced, right-aligned numbers and sticky headers
  - **Indian number formatting** (₹, lakh and crore, 1,23,45,678), with a toggle for millions and billions
- **Every number has a tooltip** with a one-sentence plain-English meaning and its formula.
- Keyboard shortcuts everywhere. Multiple tabs. Compare up to 4 stocks side by side.
- Loading skeletons, empty states and friendly error messages on every screen.
- Performance targets: the company page opens from cache in under 300 ms, and scrolling is smooth at 60 fps.
- A small persistent disclaimer: *"For education and research only. Not investment advice."*

### 6.2 Dashboard and Market Pulse
- **Indices:** Nifty 50/100/200/500, Sensex, Bank Nifty, Midcap and Smallcap indices, and sector indices, each with a sparkline and a range picker.
- **Sector heatmap:** for 1 day, 1 week, 1 month, 3 months and 1 year.
- **Movers:** top gainers and losers, volume and **delivery** shockers, 52-week highs and lows, and market-cap distribution.
- **Breadth:** advance/decline ratio, and the % of stocks above their 50- and 200-day averages.
- **Flows:** FII/DII cash, and participant-wise index futures and options open interest.
- **Monitors:** the ASM/GSM list, upcoming results, IPO and corporate-action calendars, and today's key announcements.
- **Market Mood gauge (0–100):** from Extreme Fear (0–25) and Fear (25–50) to Greed (50–75) and Extreme Greed (75–100). It is the equal-weighted average of rolling 250-session percentile ranks of these seven readings:
  1. FII net long % in index futures
  2. India VIX (inverted)
  3. Nifty 30-day vs 90-day exponential moving average (EMA) spread
  4. % of the top 500 stocks above their 50-day average
  5. 52-week highs minus 52-week lows
  6. Nifty vs GOLDBEES 20-session relative return
  7. Nifty put-call ratio

  Show each reading's raw value, its 0–100 sub-score and a history chart. If a reading's data is missing, leave it out, re-weight the rest, and say so on the gauge.
- **Customisable multi-pane workspaces (in the style of Koyfin):** drag-and-drop widget grids with saved, named layouts.

### 6.3 Company page (the core screen)

**Header:**
- price, change and an "as of" time
- market cap, enterprise value and the 52-week range bar
- sector and sub-industry, NSE/BSE codes and an S/C badge
- red-flag pills and scorecard chips
- buttons for Watchlist, Portfolio, Alert, Compare, Share, Notes and Export

**Tabs:**
1. **Overview:** a plain-English description of the business, products, segments and competitors; key ratios; **automatic pros and cons** generated from transparent rules, each citing its numbers and period.
2. **Chart:**
   - candlestick, line and area charts, with daily, weekly and monthly timeframes (intraday only with a licensed feed), a log scale, and a volume pane plus a **delivery %** pane
   - indicators: moving averages (SMA/EMA 20/50/100/200), RSI, MACD, Bollinger Bands, ATR, ADX, Supertrend and VWAP
   - overlays: Nifty or the sector index (normalised), and P/E and P/B valuation bands
   - markers for results, dividends, splits and bonuses
   - **hover to see "return from here"**, and **drag between two dates to measure the return and CAGR**
   - drawing tools for trendlines and horizontal levels
3. **Financials:**
   - quarterly, annual and TTM views, consolidated or standalone, for **10–15 years** where available
   - the P&L, balance sheet and cash flow, with **expandable schedules** (for example, expenses broken into raw material, employee, power and other costs)
   - YoY and QoQ growth columns, 3-, 5- and 10-year CAGRs, and a **common-size** toggle (P&L as % of revenue, balance sheet as % of total assets)
   - click any row to chart it
   - **bank/NBFC layouts:** net interest income, net interest margin, gross and net NPA, CASA ratio, capital adequacy, credit cost, return on assets
4. **Ratios and quality:**
   - return ratios: ROE, ROCE, ROIC, ROA
   - margins
   - efficiency: turnover, debtor/inventory/creditor days, cash conversion cycle
   - leverage: debt/equity, net debt/EBITDA, interest coverage
   - cash conversion: operating cash flow (CFO) / PAT, and free cash flow
   - earnings consistency
   - a **10-year, 5-stage DuPont analysis** of ROE (tax burden, interest burden, EBIT margin, asset turnover, leverage)
5. **Segments and operating metrics (in the style of Tijori):**
   - revenue and EBIT by product and geography over up to 10 years, with mix % and growth %
   - operating KPIs where filings provide them (volumes, realisations, store count, capacity use, order book)
   - **my own custom KPI rows**, which I can type in or import
6. **Peers:** up to 8 companies from the same sub-industry, with columns I choose, an industry median row and rank highlighting. Never compare unrelated businesses on the same thresholds.
7. **Shareholding and ownership:**
   - promoter, FII, DII, mutual fund and public holdings over 12+ quarters, with pledge % and its trend
   - dilution and buybacks
   - notable/"superstar" investors and their quarter-on-quarter changes
   - insider (PIT), SAST, bulk and block deals
8. **Valuation:** a summary of the Valuation Lab (6.5): historical P/E and P/B bands with buy/sell zones (mean ±1 and ±2 standard deviations), and a link to the full Lab.
9. **Scorecard and red flags:** see 6.4.
10. **Filings, news and documents:**
    - announcements, results, board outcomes, actions, ratings, auditor events and concall dates, each **linked to its original source** with its timestamp
    - RSS news
    - my uploaded annual reports, presentations and transcripts
11. **My notes:** an investment thesis with dates, "review on…" reminders, and an "add to journal" option.

Export any company's 10–15-year financials to `.xlsx`. **Excel template sync:** I can upload my own formatted workbook, and later exports fill in my layout with its formulas kept.

### 6.4 Scores, red flags and forensics (transparent, adjustable)
- **Scorecard:** six pillars, each scored 0–10 against sub-industry peers, with traffic-light colours:
  - **Performance:** 1-year return, 5-year CAGR, revenue and PAT 3-year CAGR
  - **Growth:** quarterly YoY acceleration, 3-year trajectory
  - **Profitability:** ROE, net margin, cash-flow margin
  - **Valuation:** P/E, P/B, P/CFO, EV/EBITDA vs the company's own 5-year median and the sector median
  - **Financial health:** leverage, interest coverage, Altman Z-score (not for financials)
  - **Entry point:** valuation zone plus trend (price vs 50/200-day averages, RSI)

  Expand any pillar to see its inputs, peer percentiles and weights. **I can change the weights.**
- **Composite score (0–100):** durability, valuation and momentum, derived from the pillars and relative strength, with its full breakdown shown.
- **Standard models:** Piotroski F-score, Altman Z-score and Beneish M-score, each with its components.
- **Red flags.** Each one shows *why*, the supporting numbers and the period concerned:
  - promoter pledge level or increase
  - ASM/GSM listing
  - low or falling interest coverage, rising debt
  - profit growth without cash-flow support (CFO/PAT divergence)
  - falling ROCE or margins
  - receivables or inventory growing faster than sales
  - frequent equity dilution
  - auditor resignation, change or qualification
  - large related-party transactions
  - big exceptional items
  - contingent liabilities
  - credit rating downgrades
- **Forensics score:** a 0–100 checklist built from the items above, with a 5-year trend.

### 6.5 Valuation Lab
- **Methods:**
  - DCF: free cash flow to the firm (FCFF) and to equity (FCFE), multi-stage
  - reverse DCF ("what growth is priced in?")
  - comparable companies
  - historical P/E, P/B and EV/EBITDA bands
  - PEG
  - EPS-multiple and book-value-per-share (BVPS) models
  - dividend discount model (where appropriate)
  - Graham number
- **DCF inputs:** revenue growth by stage, EBITDA margin, tax, capex, working capital, WACC, terminal growth and forecast period. Pre-fill them from history, and let me edit everything with instant recalculation.
- **Outputs:** bear, base and bull cases; intrinsic value per share vs current price; margin of safety; a **5×5 sensitivity table** (WACC × terminal growth); comparison with historical ranges and peers; saved valuation snapshots with dates.
- **Banks, NBFCs and insurers:** no DCF on free cash flow. Use P/B vs ROE, residual income, the dividend discount model and P/ABV instead.
- Always show the assumptions and data date. Present fair value as an **estimate, never a target price**.

### 6.6 PEAD Research Engine (a major feature: do it properly)

**Aim:** find companies whose earnings surprise is followed by continued abnormal price movement, and test whether this actually works in India. **Do not claim PEAD is profitable in India until our own tests on real data show it.**

**Event database.** Each quarterly result is one event, recording:
- the company and ISIN, the quarter and the period end
- the **exact filing timestamp** from the exchange announcement, and its timing class: pre-market, during market, post-market, or weekend/holiday
- the source link
- reported revenue, EBITDA, PAT and EPS (S and C), and the year-ago and previous-quarter comparables
- the last close before the announcement and the first tradable price after it

**Day 0:** the first session in which the news could be traded. For a post-market or weekend filing, that is the next session. **Never** treat a result filed after the close as tradable at that day's close. Entry can be set to the Day 0 open or close.

**Surprise measures (computed separately and shown side by side):**
- **SUE** (standardised unexpected earnings):
  - the formula is (EPS this quarter − EPS same quarter last year) ÷ the standard deviation of those year-on-year differences over the previous 8 quarters
  - it needs at least 4 quarters of history
  - handle negative and near-zero bases sensibly, and flag them
- **Revenue and operating surprise:** YoY and QoQ growth of revenue, EBITDA and PAT, plus the margin change in basis points, compared against the company's own seasonal history.
- **Consensus surprise:** only if a licensed estimates provider is configured. Otherwise the column is hidden, never fabricated.
- **Quality checks:** is the PAT surprise excluding exceptional items, and is it backed by operating cash flow?

**Price reaction:**
- the gap % at the Day 0 open, and the Day 0 return
- Day 0 volume vs its 20-day average, and the delivery % spike
- where the close sits within the day's range (closing near the high)
- distance from the 52-week high
- relative strength before results

**Event study:**
- abnormal returns that are both benchmark-adjusted (vs Nifty 500 and the sector index) and from a **market model** (beta estimated over Day −250 to Day −30)
- average abnormal return (AAR) and **cumulative abnormal return (CAR)** curves with confidence bands
- comparison of positive vs negative surprise deciles
- configurable windows: Day 0, +1, +2→+5, +2→+20, +2→+60 and +2→+120 trading days, plus snapshot columns at T+5/10/20/40/60

**Scanner and Workbench:**
- **Default preset** (a common community starting point, labelled as such and editable): PAT growth > 20% AND latest-quarter sales growth > 20% AND ROCE > 20% AND market cap between ₹500 and ₹15,000 crore, plus margin expansion.
- **Built-in screens:**
  - Fresh positive surprises (last 10 sessions)
  - Gap-up on high volume that held
  - Consecutive beats (3+ quarters)
  - Negative-surprise drifters (avoid list)
- **Stage tags:** Base / Day-0 trigger / Active drift / Extended.
- **PEAD Score (0–100):** a transparent weighted mix of:
  - surprise strength
  - revenue acceleration
  - earnings quality and cash-flow confirmation
  - margin improvement
  - price and volume reaction
  - liquidity
  - relative and sector strength
  - the stock's own historical post-results behaviour

  Show each component separately. **I can change the weights.**
- **Results calendar:** upcoming board meetings and result dates, filterable to my watchlists or portfolio.

**Backtest:** uses the general engine in 6.10.
- **Rules:** point-in-time data only, delisted stocks included where the bhavcopy has them, corporate-action adjusted, separate **in-sample and out-of-sample** periods, and periods with incomplete data clearly marked.
- **Report:**
  - number of events, win rate, and average/median return per trade
  - CAR curves, total and annualised return, CAGR
  - maximum drawdown, Sharpe and Sortino ratios
  - average holding period and turnover
  - results after **Indian transaction costs** (brokerage, STT, stamp duty, exchange and SEBI fees, GST and DP charges, all configurable) and slippage
- **Optional, kept separate from the numeric model:** a concall-transcript tone score (from 6.11 documents), with its method shown.

### 6.7 Screener (highest priority after data)

**Query language:** for example `Market Cap > 500 AND (ROCE > 20 OR ROE > 18) AND Sales growth 3Years > 15 AND Debt to equity < 0.5`
- Operators: `> < = >= <= AND OR ()` and arithmetic `+ − * /`.
- Look-backs: `Sales growth 3Years`, `OPM 5Year`, `Profit after tax last year`, `Sales latest quarter`, `preceding quarter`.
- Quarterly, annual and TTM fields, S or C, and **my own custom ratios** saved as reusable expressions.
- Autocomplete for every field, and clear error messages.
- **Compile to parameterised DuckDB SQL. Never run text from the screen directly** (that is unsafe).

**Visual builder:** an alternative to typing, with nested AND/OR groups and sliders.

**Fields** (every metric the app computes), including:
- size: market cap, EV, revenue
- growth, margins, EBITDA, PAT, EPS
- return ratios: ROE, ROCE, ROIC, ROA
- leverage: debt/equity, net debt/EBITDA, interest coverage
- liquidity: current ratio, quick ratio
- efficiency: turnover, debtor, inventory and creditor days, cash conversion cycle
- cash flow: CFO, free cash flow, CFO/PAT
- dividends: yield, payout
- valuation: P/E, P/B, PEG, EV/EBITDA, EV/Sales, P/FCF
- ownership: promoter %, pledge %
- scores: all scores and models
- technicals:
  - DMA 50/100/200 status, RSI and MACD state
  - **relative strength rank (1–99)**, beta vs Nifty 50, volatility
  - 1-week to 1-year returns, distance from the 52-week high
  - traded value (1-month and 1-year average), **delivery % (1-week and 1-month)**

**Results:**
- choose and group columns, sort and rank, and pin stocks
- open any stock's company page or chart with one click
- export to CSV or Excel
- runs in under 1 second over the whole market

**Saved screens:** duplicate, edit and version screens; **run them every evening** and notify me of new matches; screen **as of a past date** (using point-in-time data).

**Preset screens:**
- *Growth:* consistent or accelerating sales and profit, improving margins/ROCE/ROE/cash flow, high growth with low debt, growing faster than the industry
- *Value:* P/E below its own history or the industry, low PEG, low EV/EBITDA, low P/B with healthy ROE, dividend yield, undervalued with improving fundamentals, below intrinsic value
- *Quality:* high ROCE, ROE or ROIC, steady free cash flow, low leverage, strong CFO/PAT, low pledge, stable margins, Coffee Can, Magic Formula, Piotroski 8+
- *Momentum:* above the 50/100/200-day averages, golden cross, relative strength leaders, RSI ranges, MACD cross, volume or price breakouts, 52-week-high breakouts, outperforming Nifty 50/500 or the industry
- *Risk:* every red flag in 6.4, as screens
- *PEAD:* the presets in 6.6

**Ask in plain English:** a natural-language box that turns my words into the query language. It always **shows the query before running it**, using the AI from 6.11.

### 6.8 Technicals
- Full charting as in 6.3, plus support/resistance detection, gap analysis, moving-average crossovers and breakout detection.
- Technical screens and custom indicators.
- One click from any screener result to its chart.

### 6.9 Sectors, macro and production trackers
- **Sector pages:** valuation, sales and profit growth, ROCE/ROE, leverage, market cap, index performance, rotation (relative performance), and the companies in the sector ranked side by side.
- **Raw-material and commodity tracker:** importable monthly or daily CSV series, linked to the stocks they affect (for example crude oil → paints and oil marketing companies).
- **Production and demand tracker:** importable monthly series such as Vahan vehicle registrations, auto sales and cement or power data, linked to the relevant stocks.
- **Macro tracker:** repo rate, CPI, IIP, GST collections and 10-year G-sec yield, all importable.

### 6.10 Backtesting engine (general)
- Strategies built from fundamental, technical, valuation and earnings-event conditions, with entry and exit rules, holding periods, position sizing, maximum allocation, stop-losses, rebalancing, costs and slippage.
- Benchmarks: Nifty 50, Nifty 500 and sector indices.
- Equity curve, drawdown chart, the full set of statistics, and a trade list.
- **No look-ahead bias, survivorship bias, data leakage or overfitting.** Use walk-forward or out-of-sample splits.
- **Strategy versions and parameters are saved**, so every result can be reproduced exactly.

### 6.11 News, filings, documents and AI research assistant
- **Timeline:** a personalised, chronological feed for my watchlists, covering filings, results, deals, ratings, auditor events and concall dates. Every item links to its source; no made-up summaries.
- **Documents:** drag in or auto-file annual reports, investor presentations and concall transcripts (PDF). Extract the text locally and give it **full-text search across all documents** (DuckDB full-text search).
- **AI assistant (optional, local-first):**
  - **Engine:** on-device by default, using **Ollama** (or MLX) with a model that runs well on an M2 with 16 GB, such as a 7–8B model at 4-bit. An optional cloud model can be used only if I add an API key, which is stored in the Keychain.
  - **What it can do:**
    - answer from app data and my documents, for example "companies with improving ROCE and positive free cash flow", "compare X and Y over 10 years" or "what changed in management commentary?"
    - write structured **concall summaries**: an operating metrics table, and guidance vs the previous quarter's actual results
    - draft SWOTs
    - turn plain English into screener queries
  - **Rules:**
    - cite the source (table, filing or page) for every factual claim
    - keep facts separate from assumptions
    - **never invent numbers, prices, estimates or announcements**
    - if the data is missing, say so

### 6.12 Watchlists, Master Tracker and alerts
- **Watchlists:** multiple lists with columns I choose, colour tags, notes and drag-to-reorder.
- **Master Tracker:** one high-density table of my best ideas, combining earnings acceleration, relative strength rank, institutional accumulation, scores, PEAD stage and my notes.
- **Alerts:**
  - *Price and technicals:* price levels, % moves, crossing a moving average, RSI thresholds, volume or delivery spikes, new 52-week highs
  - *Fundamentals:* sales or profit growth above or below a threshold, ROCE change, debt increase
  - *Ownership:* promoter holding falls, pledge rises
  - *Events:* new announcements, results filed, strong earnings surprises, PEAD trigger, bulk or insider deals
  - *Screens:* a saved screen gets a new match
- **Delivery:** shown in the app and as **native Mac notifications**, plus the menu-bar item from Section 3.

### 6.13 Portfolio and journal
- **Multiple portfolios.** Add trades by hand or **import** a Zerodha, Groww or Upstox tradebook, a contract note, a CAS statement, or any CSV/XLSX (with column mapping).
- **Returns:** holdings and tax lots; average cost; realised and unrealised P&L; **XIRR** and CAGR; dividends; each stock's contribution to return; comparison against Nifty 50 and Nifty 500.
- **Diagnostics:**
  - sector, market-cap and **style-box** (large/mid/small × value/blend/growth) exposure
  - portfolio P/E vs the benchmark P/E
  - concentration and overlap
  - red-flag exposure
  - a **diversification score (1–100)**
- **Indian capital-gains view:** short-term vs long-term gains, the annual long-term exemption, and grandfathering at the 31-Jan-2018 price for older holdings. Rates live in Settings; default to the latest Budget rules and tell me to confirm them.
- **Trade journal:** setup, thesis, entry, stop, target, exit and reason, a screenshot, and a review. Statistics for win rate, average R-multiple, and best and worst setups.

### 6.14 Share and export
- Share any chart, company snapshot, screen result, PEAD table or valuation as a polished **PNG or PDF** through the macOS share sheet.
- Export any table to CSV or Excel.
- A one-page, print-ready **company report**.
- Clear warnings before exporting personal portfolio data.

### 6.15 Settings and backup
- Theme, number format, data sources and schedules, and the stock universe.
- Weights for every score (scorecard, composite and PEAD), plus cost and tax rates.
- Notification preferences, AI model choice, and cache control.
- **One-click backup and restore** of all my data (watchlists, portfolios, notes, screens, journal and settings) to a single file.

## 7. Security and privacy
- Everything stays on my Mac by default. Nothing personal is uploaded.
- The backend listens on **127.0.0.1 only**, and every request needs the session token.
- Secrets live in the **macOS Keychain**, never in code or git. Provide `.env.example` for anything that isn't secret.
- Broker access is read-only, and no orders are ever placed.

## 8. Testing (run after every phase; fix failures before reporting)
- **Tools:** pytest for the backend, Vitest for the frontend, and a Playwright smoke test of the main flows. Also open the running app in the browser yourself and check it.
- **Financial formula tests** with hand-checked expected values, including:
  - positive, negative and zero earnings
  - missing data
  - turning quarterly figures into TTM
  - standalone vs consolidated
  - splits, bonuses and other corporate actions
  - **results filed after the close or at the weekend** (Day 0 placement)
  - delisted stocks
  - bank vs non-bank statements
  - XIRR, DCF, DuPont, the Market Mood gauge, SUE and CAR
- **Ingestion tests** against the real files in `fixtures/`: run each import twice and get the same result (idempotent), with revision logging and quarantine.
- **Query compiler tests:** operator precedence, look-backs, custom ratios, and attempts to inject SQL.

## 9. Build phases (each phase must leave a working app, never a mock-up)

| Phase | Scope |
|---|---|
| **0: Setup and blueprint** | Check the environment against Section 2; install uv and Python 3.12. Save this entire prompt as `docs/MASTER_PROMPT.md`. Write `CLAUDE.md` (Section 4), `docs/BLUEPRINT.md` (folder structure, DuckDB and SQLite schemas, API route map, shared TypeScript types, data-source register, formula catalogue) and `docs/DECISIONS.md`. Create the skeleton and scripts. **Then continue straight into Phase 1.** |
| **1: Working MVP** | Mac shell plus backend lifecycle, themes and ⌘K search. Security master, bhavcopy and yfinance price ingestion with corporate-action adjustment. CSV/XLSX import (including Screener exports). Company page: header, chart, financials, ratios and peers. Calculation library. Screener with the query language, presets and export. Watchlists. `build-macos.sh --install`. Must work with **real data**. |
| **2: Fundamentals depth** | XBRL ingestion (S and C, segments, schedules, banks), shareholding and pledge, scorecard, composite score, standard models, red flags and forensics, Valuation Lab, sector pages, announcements, timeline and news. |
| **3: PEAD and backtesting** | Event database with filing timestamps, surprise measures, event study (AAR/CAR), PEAD scanner, Workbench, score and calendar; the general backtesting engine with costs; the PEAD backtest report. |
| **4: Market Pulse and alerts** | Dashboard and workspaces, Market Mood gauge, FII/DII and F&O open interest, breadth, delivery, ASM/GSM, deals, IPO calendar, macro/commodity/production trackers, the alert engine, native notifications and the menu-bar item. |
| **5: Portfolio and journal** | Broker and CAS imports, XIRR, diagnostics, style box, diversification score, tax view, journal, Master Tracker, backup and restore. |
| **6: Documents, AI and polish** | PDF ingestion and full-text search, local AI assistant, concall summaries, plain-English screening, share images and PDFs, Excel template sync, performance tuning, final packaging. |

**At the end of every phase:**
- run the tests and fix failures
- build and install the app
- open it and click through what you built
- give me a short changelog, what to try, and **which features use real data vs which still need a data provider**

## 10. Deliverables and acceptance checklist

**Deliverables:**
- the source code and lockfiles
- `CLAUDE.md` and the `docs/` folder (blueprint, decisions, the **formula catalogue documenting every calculation**, data-source register, README with setup steps, troubleshooting guide)
- the scripts: `setup.sh`, `dev.sh` and `build-macos.sh`
- tests, and a clearly labelled demo dataset

**Acceptance checklist:**
- [ ] `Market Lens.app` is in /Applications with its own icon, opens with a double-click, and leaves no background processes after ⌘Q.
- [ ] RELIANCE, TCS, HDFCBANK and one small-cap show real end-of-day prices, adjusted charts, 10 years of financials, and an "as of" time.
- [ ] `ROCE > 20 AND Debt to equity < 0.5` returns results across the full universe in under 1 second; results export to Excel.
- [ ] Every number has a tooltip with its formula and source; missing data shows "—", never 0.
- [ ] Banks show bank metrics, and no free-cash-flow DCF is applied to them.
- [ ] The PEAD screen lists recent results with timing class, Day 0, SUE, gap %, volume and delivery reaction, CAR so far, stage and score. A result filed after market hours is assigned to the next session.
- [ ] The PEAD backtest reports costs, out-of-sample results and data-gap warnings.
- [ ] The Market Mood gauge shows all seven readings and their sub-scores (or says which are missing).
- [ ] Alerts fire as Mac notifications, and the menu-bar ticker updates.
- [ ] The Light/Dark theme switches instantly, and the data survives a restart. Backup and restore work.
- [ ] Nothing fake: no invented estimates, prices, news or targets anywhere.
