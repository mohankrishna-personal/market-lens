# Market Lens

A local-first research app for Indian listed companies (NSE and BSE), running on this Mac.
Research and analytics only: it never places orders, and nothing personal leaves the machine.

*For education and research only. Not investment advice.*

## What works today (version 1.0, Phases 1 to 6)

| Area | State | Data behind it |
|---|---|---|
| Mac app (double-click, own icon, menu-bar item, quits cleanly) | working | — |
| Prices, volume, **delivery %**, market cap, index values | working | Official NSE and BSE end-of-day files |
| Split and bonus adjusted charts, indicators, measure tool, P/E and P/B bands on the chart | working | NSE corporate-action files; bands need statements loaded |
| Security master by ISIN (NSE symbol, BSE code, ISIN changes linked) | working | NSE/BSE files |
| Dashboard: indices, breadth, sector indices, movers | working | NSE files |
| Financial statements, standalone and consolidated, with filing times | working | **NSE results filings (XBRL)** for companies loaded; else your imports; else Yahoo Finance fallback |
| Segments, expense schedules, bank and NBFC layouts (NPA, CET1) | working | NSE results filings |
| Shareholding by quarter, promoter pledge, named holders | working | NSE shareholding and pledge filings |
| Scorecard (six pillars), composite score, Piotroski, Altman Z, Beneish M | working | Calculated from the above; needs statements loaded for the company and its peers |
| Red flags with evidence, forensics score | working | Statements, ownership, announcements, ratings. Surveillance lists, related-party and contingent items are listed as "not checked" |
| Valuation Lab: DCF (FCFF/FCFE), reverse DCF, sensitivity, scenarios, bands, comparables, Graham, DDM, residual income | working | Your assumptions on top of filed figures. Banks get no cash-flow DCF |
| Sector pages: heatmap, rotation, medians, ranked companies | working | NSE industry lists (about 750 companies) |
| **Sector stages** (Sectors → Stages): a chart for each of NSE's sectors or about 64 narrower industries, with its stage (basing, advancing, topping, declining), return against the Nifty 500, equal or market-cap weight, and its companies | working | NSE prices adjusted for splits and bonuses; industry names from Yahoo Finance. Built from today's companies, so past returns look better than they were |
| Compare up to four companies side by side | working | The same figures as the screener |
| Filings and announcements with links and times; News & Filings timeline | working | NSE announcements; headlines from RSS |
| Screener: query language, presets, saved screens, custom ratios, Excel/CSV export | working | Whole market for price fields; companies with statements for fundamental, ownership and score fields |
| Watchlists | working | — |
| Import statements from CSV/Excel (including your own Screener.in exports) | working | Your files |
| Data Management: sources, jobs, data-quality checks, quarantine | working | — |
| Light / dark / system themes, accents, colour-blind-safe colours, ⌘K search | working | — |
| **PEAD Research**: result events with exact public time (announcement or filing), timing class and Day 0 | working | NSE results filings and announcements for the companies loaded (about 100 today) |
| SUE (point in time, split/bonus adjusted, S and C), sales/EBITDA/PAT surprise vs own season, quality checks | working | Quarterly XBRL figures: SUE from about 2021-22 (it needs 12 earlier quarters) |
| Price reaction (gap, Day 0 return, volume, delivery spike, close in range, 52-week high, relative strength) | working | NSE bhavcopy; delivery from 2020 |
| Event study: AAR/CAR vs Nifty 500, sector index or market model, 95% bands, windows with t-statistics, SUE deciles | working | As above |
| Scanner with built-in screens, the community preset, stages and PEAD Score (weights editable); results calendar | working | As above; calendar from NSE board-meeting notices |
| **Backtests**: earnings-drift and momentum strategies, Indian costs, in/out-of-sample, saved versions and runs | working | NSE prices including stocks that later stopped trading; PEAD events above |
| **Market Pulse**: workspaces of 17 widgets with saved, named layouts (drag to reorder, four sizes), focus on a watchlist | working | — |
| **Market Mood gauge** (0-100) with its seven readings, sub-scores, history; says which readings are left out and why | working | NSE index closes, bhavcopies, participant-wise open interest and F&O bhavcopy (two years loaded on first launch) |
| FII/DII cash flows; participant-wise index and stock futures and options positioning | working | NSE reports. Cash flows: NSE publishes only the latest day, so their history starts 15 Dec 2026 |
| Breadth history (advances/declines, % above 50/200-day, 52-week highs and lows), market delivery %, market-cap distribution | working | NSE bhavcopies, 2016 onwards (delivery from 2020) |
| ASM/GSM lists with additions and removals; the ASM/GSM red flag now runs | working | NSE surveillance reports, tracked from 15 Dec 2026 |
| Bulk, block and short deals; insider (PIT) and takeover (SAST) disclosures, market-wide and on each company page | working | NSE. Deals build up daily; insider trades per company (watchlists each evening, any company on Refresh) |
| IPO calendar; event calendar (results, ex-dates, IPO dates, holidays); key announcements | working | NSE public issues, board meetings, corporate actions, holiday calendar, announcements |
| Trackers: Brent, USD/INR, gold, silver, IIP with linked stocks and correlations; import any macro, commodity or production series | working | Yahoo (Brent, USD/INR, delayed), NSE (GOLDBEES, SILVERBEES), MoSPI (IIP), your files |
| **Alerts**: 24 rule types (price, technicals, fundamentals, ownership, events, saved screens, market), inbox, Mac notifications, menu-bar mood and alerts | working | End-of-day data, checked after the evening update |
| **Portfolios**: several portfolios, trades by hand, holdings and tax lots (first in, first out), average cost, realised and unrealised P&L, dividends, XIRR, time-weighted CAGR, each holding's contribution, the same money in Nifty 50 / Nifty 500 | working | Your trades; NSE closes; splits, bonuses and dividends from NSE's corporate-action records; mutual funds at AMFI's NAV |
| Imports: Zerodha, Groww and Upstox tradebooks, contract notes (PDF, CSV, Excel), CAS statements (CAMS, KFintech, NSDL, CDSL), any CSV/Excel with column mapping; re-importing adds nothing twice; refused rows kept with the reason; undo | working | Your files, read on this Mac (tested on sample files in each layout, not yet on your own: see below) |
| Diagnostics: sector, size (large/mid/small), **style box**, portfolio P/E vs Nifty 50 and Nifty 500, concentration, correlation, overlap with your other portfolios and the indices, red-flag and ASM/GSM exposure, **diversification score (1-100)** | working | The screener snapshot; companies without statements show as unclassified |
| **Capital gains** by financial year: short and long term, set-off, the ₹1.25 lakh exemption, grandfathering at the 31-Jan-2018 price, intraday kept apart, estimated tax; lots turning long-term in the next 60 days; rates in Settings for you to confirm | working | Your trades; NSE highs of 31 Jan 2018; AMFI NAVs of that day for funds |
| Excel export of holdings, trades and gains (with a privacy warning first) | working | — |
| **Journal**: setup, thesis, entry, stop, target, exit and reason, chart screenshot, review and grade; win rate, average R, profit factor, best and worst setups | working | Your entries |
| **Master Tracker** (on the Watchlists page): your best ideas with earnings acceleration, RS rank, FII + DII change, scores, PEAD stage and score, conviction and notes | working | The snapshot, quarterly results, PEAD Research |
| **Backup and restore** of all your data to one file (Settings); a restore first saves a safety copy | working | — |
| **Documents**: drag in annual reports, presentations and concall transcripts (PDF), or fetch a company's from the exchange; the text is read on this Mac; correct the company, type or period | working | Your PDFs; NSE announcement attachments and NSE's annual-report list |
| **Full-text search** across every document, with the page and the matched words | working | DuckDB full-text search on this Mac |
| **AI assistant** (local, Ollama with qwen3:8b): questions about a company or your documents, SWOT drafts, earlier answers; every statement cites a source and a check in code withholds any statement with a figure that is not in its source | working | The company's reported figures, scores and flags in the app, and your documents. Nothing leaves the Mac |
| **Concall summaries**: operating metrics, guidance, main points and risks, each with its page and quotation; this quarter's reported results from the filings; last quarter's guidance next to them; a tone score (word count), also shown on each PEAD event | working | The transcript in your library; filed results |
| **Concall guidance** (Concall Guidance in the left menu, or G then C): a grid of companies with their sales, margin and profit guidance by quarter, marked raised, lowered, maintained or new; the sentence on hover, every statement and its page on click; portfolio, watchlist and shortlist, filters, sorting, a dashboard and a How to use guide. A company's own page adds capex, debt, plants and dates | working | Transcripts filed with NSE; read by the AI on this Mac (about 2-3 minutes a call), which can misfile or miss some |
| **Plain-English screening** in the Screener: the AI writes the query, you check it and press Run | working | The screener's own fields |
| **Technicals page**: support and resistance, opening gaps and their fill, moving-average crossovers, breakouts and whether they held, a market scan (gaps, 52-week breakouts, crosses, RSI extremes), your own indicators on a chart | working | NSE bhavcopy, adjusted for splits and bonuses |
| **Four-point checklist** (Technicals → Checklist): above the 200-day average, higher volume, hot industry, relative strength above zero, for every NSE ordinary share (stocks that trade only on BSE are not included) | working | NSE prices and volume; the industry check covers only the roughly 750 companies with an industry on file |
| **Share** any chart, company snapshot, screen, PEAD table, valuation or portfolio summary as PNG or PDF (macOS share sheet); one-page company report | working | What is on screen, with its source and date |
| **Excel template sync**: your own workbook with a data sheet, refilled with any company's figures from the Export menu (formulas, charts and macros kept; missing figures left blank) | working | The company's figures in the app |
| Company **Documents** tab and **Notes** tab (dated notes with review dates) | working | Your notes; the exchange's filings |
| **Screen as of a past date** (Screener → As of): prices of that day, only figures filed by then, with each field's coverage | working | The same data, point in time |
| Banks' annual results back to about FY2011 (and FY2018 for 42 more companies), from the exchange's results viewer | working | NSE results filings |
| **Phone access**: open Market Lens in your phone's browser over your home Wi-Fi (scan a code in Settings; off by default), with a phone layout | working | The Mac (it must be on, awake and running Market Lens) |

**Still needs a data source or a later phase** (the app says so on each page; nothing is faked):

- Official statements for every company: run **Load results, shareholding and pledge from NSE filings** in
  Data Management (a few hours for the Nifty 500, resumable), or press **Refresh** on any company.
  Until then a company shows the Yahoo fallback or nothing.
- Balance sheets and cash flows before about FY2019: not published as XBRL. Import a file for deeper history
  (annual sales and profit go back to about FY2011 from the exchange).
- BSE-only companies and insurers: no official statements yet (BSE refuses automated access; the insurance
  format is not mapped). They use the fallback or your imports.
- CASA and total capital adequacy for banks, operating KPIs (volumes, stores), related-party and contingent
  items: not in results filings. Type your own KPI rows on the Segments tab.
- FII/DII cash history before 15 Dec 2026 and bulk/block deals before 14 Dec 2026: NSE publishes only the
  latest day to automated requests (its historical deals listing refuses them), so this history builds up
  each evening from now on.
- Market-wide insider trades: NSE's market-wide listing returns nothing, so insider trades are fetched for your
  watchlist companies (30 an evening) and for any company when you press Refresh.
- CPI inflation, the repo rate, the 10-year G-sec yield, GST collections, vehicle registrations, auto sales,
  cement or power data: no official source the app can reach automatically. Import them on Sectors → Trackers.
- The AI assistant needs Ollama and a model on this Mac (`brew install ollama`, then Settings → AI assistant → Download;
  about 5 GB). It answers in 40-80 seconds, writes a screener query in about 15, and takes about 15-30 minutes to summarise a 30-page concall (in the background). No cloud model is offered.
- Related-party transactions and contingent liabilities are not filed as structured data, so those two red-flag checks
  still say "not checked"; search the annual report on the Documents page.
- Concall speakers are told apart only when the transcript labels them as "Name:"; otherwise the tone score covers the
  whole call and says so.
- Screening as of a past date uses only figures with an exchange filing time, so it covers the companies whose NSE
  filings are loaded (about 100), and older dates have fewer fields (balance sheets with a filing time start in late 2022 or 2023 for
  almost all companies, so ROCE and debt/equity are rarely available before then). Each screen shows how many companies had a value. Backtests from screener
  conditions are still not offered.
- HDFC Bank's FY2019 consolidated XBRL filing omits other operating expenses, so that year's consolidated profit is
  overstated as filed (standalone is right). Some banks' consolidated March 2019 quarters were filed as zeros.
- Portfolio imports were tested on sample files built in each broker's published layout, not on your own files: the
  import preview shows every row (and any refused row with the reason) before anything is saved. Contract-note PDFs
  must be in SEBI's common layout and have selectable text; CAS PDFs must be the originals emailed by CAMS, KFintech,
  NSDL or CDSL (a re-printed PDF is refused by the reader).
- A demat CAS (NSDL/CDSL) lists holdings but not what you paid: those come in with the cost unknown and gains show "—"
  until you enter the purchase price and date on the Transactions tab.
- Mutual funds are valued at AMFI's latest NAV; between NAV files the chart uses the last NAV known. Debt, gold and
  international funds are listed in the capital-gains view but not taxed by the app (their rules differ).
- Demergers and rights issues are flagged on the portfolio, not applied: record them yourself as the message says.
- Capital-gains figures are estimates at the rates in Settings (confirm them there): surcharge, your slab rate and
  losses brought forward from earlier years are not included. Not tax advice.
- The benchmark comparison uses price indices (NSE's total-return series is not loaded), so it understates the index
  by roughly its dividend yield, and says so.
- PEAD research covers only companies whose NSE filings are loaded (about 100, all still listed, so the
  event sample has survivorship bias; the momentum backtest does not). Load more filings to widen it.
- Demergers and rights issues do not adjust the price history (by design, decision 5), and about a
  dozen older splits or consolidations (before Feb 2024) are missing from NSE's corporate-action file
  with no face-value record to derive them from. PEAD and backtests detect these "price breaks" and
  leave them out; charts show them. Bonus debentures, repeated or mis-dated listings and splits NSE
  did not list are handled (decision 59): 172 breaks before, 128 after, none caused by a wrong factor.
- Backtests built from screener conditions at past dates (point-in-time screening): not yet.
- PEAD itself: on the data loaded today, the simple rules tried did **not** beat the Nifty 500 after costs.
  Nothing in the app claims PEAD is profitable in India.
- Consensus estimates: off unless you configure a licensed provider.
- Live or intraday prices: off unless you connect a licensed or broker feed. Everything is labelled end-of-day.

## Setup (once)

```bash
./scripts/setup.sh
```

```bash
./scripts/build-macos.sh --install
```

Then open **Market Lens** from Applications. The first time, macOS may ask you to confirm:
right-click the app, choose Open, then Open.

On first launch the app downloads the latest end-of-day files by itself. To extend history,
open **Data Management** and run **Backfill price history** (ten years takes about three hours at
a polite one request a second; you can stop and resume). To load official statements, shareholding
and pledge for many companies, run **Load results, shareholding and pledge from NSE filings**
(about 25 minutes for 50 companies; it resumes where it stopped). **Load fundamentals from Yahoo Finance**
remains as the fallback, and **Import statements** takes a file of your own.

## Daily use

- The app updates after 19:00 IST on trading days, and catches up at launch for any days the Mac was off.
  **Refresh** in the top bar fetches the latest NSE and BSE files at any time and says what it found.
  The same update fetches the latest exchange announcements and re-reads the filings of companies you have
  already loaded when they announce results.
- **⌘K** finds a company by name, symbol, ISIN or brand. **?** lists the keyboard shortcuts.
- **PEAD Research** shows each company's latest result; click a row for when it became public, Day 0, the
  surprise and its figures. The end-of-day update rebuilds the events; **Rebuild events** does it on demand.
- **Backtests**: set the rules, press **Run backtest**, read the warnings first, then compare in-sample with
  out-of-sample. Save a strategy to keep every version.
- On any company page, **Refresh** fetches that company's filings from NSE straight away (results, shareholding,
  pledge, announcements; one to two minutes the first time) and recalculates its ratios and scores. **Hide graph / Show graph** (or the H key) toggles the
  price graph shown above the tabs.
- Hover any number to see its meaning, formula, inputs, period and source. "—" means the figure is not
  available, and the tooltip says why.
- The menu-bar item shows the Nifty 50, the Market Mood, your latest alerts and your first watchlist (change the
  list in Settings). Alerts also arrive as Mac notifications, even with the window closed.
- **Market Pulse** opens with the standard layout. Press **Edit layout** to drag, resize, add or remove widgets and
  save the result as a named workspace; choose a watchlist in **Focus** to filter deals, surveillance, insider
  trades, calendar and announcements to it. **Refresh data** fetches today's NSE reports now.
- **Portfolio**: name a portfolio, then **Add trade** or **Import** (tradebook, contract note, CAS or any CSV/Excel;
  check the preview, then Import). Holdings, Transactions, Performance, Diagnostics, Capital gains and Imports are tabs.
  Confirm the capital-gains rates once in **Settings → Capital-gains rates**.
- **Journal** → **New entry**: write the setup, thesis, entry, stop and target before the trade; close it with the exit,
  a screenshot and a review. Statistics build up from closed trades.
- **Settings → Backup and restore**: **Back up now** saves one file with everything that is yours. Keep it private.
- **Phone access**: Settings → Phone access → switch it on, then scan the code with the phone's camera (same Wi-Fi). The
  phone remembers the key; use the browser's Share → Add to Home Screen for an icon. The first time, allow incoming
  connections for "python3.12" in System Settings → Network → Firewall → Options. The Mac must be awake with Market Lens
  open. Away from home, install Tailscale on both. **Forget all phones** in the same card un-pairs every phone.
- **Documents & AI**: drop PDFs on the Library tab, or on a company page open **Documents**, tick the transcripts,
  presentations or annual reports you want and press **Fetch**. **Search** finds words across all of them. Open a
  transcript and press **Summarise with the local AI** (about 15-30 minutes for a 30-page call, in the background). The **AI assistant** tab
  answers questions with a numbered source on every statement: click a source to read it or open its page.
- **AI setup (once)**: `brew install ollama` in Terminal, then **Settings → AI assistant** → **Download** the model.
- **Screener → Ask in plain English**: describe the screen, press **Write the query**, check it, **Put it in the query box**, then **Run**.
- **Technicals**: pick a stock for its levels, gaps, crossovers and breakouts; **Market scan** lists today's gaps,
  52-week breakouts, crosses and RSI extremes; **My indicators** saves your own SMA, EMA, Bollinger, Supertrend, VWAP,
  RSI, ATR or ADX settings and draws them.
- **Share** (on charts, the company header, the Screener, PEAD, the Valuation Lab and the portfolio) makes a PNG or PDF card
  and opens the macOS share sheet. **Export → Fill <template>** on a company refills your own Excel workbook; add one
  in **Settings → Excel templates**.
- **Alerts** → **New alert** (or the Alert button on any company page). Each fires once when its condition becomes
  true or once per new item; results-based rules start from the next result. **Test notification** checks that
  macOS lets them through.

## Where things are

| What | Where |
|---|---|
| Your data | `~/Library/Application Support/Market Lens/` (`duckdb/`, `sqlite/`, `cache/`, `logs/`) |
| The code | this folder (`backend/`, `frontend/`, `macos-shell/`, `scripts/`, `fixtures/`, `docs/`) |
| Project rules | `CLAUDE.md` |
| The full specification | `docs/MASTER_PROMPT.md` |
| How it is built | `docs/BLUEPRINT.md`, `docs/DECISIONS.md` |
| Every formula | `docs/FORMULAS.md` (also in the app: Formula catalogue) |
| Every data source | `docs/DATA_SOURCES.md` |
| When something goes wrong | `docs/TROUBLESHOOTING.md` |

## For development

```bash
./scripts/dev.sh
```

Runs the backend and the interface with hot reload and prints a link to open in a browser.
Quit the installed app first: both use the same database.

```bash
./scripts/test.sh
```

Runs the backend lint, type check and tests, and the frontend type check and unit tests.
The browser smoke test is `cd frontend && npx playwright test` while `dev.sh` is running
(see `frontend/playwright.config.ts`).

After changing code, rebuild the app with `./scripts/build-macos.sh --install`.

## Continuing the build

All six phases are built (version 1.0.0). Further work is a fresh session in this folder; the prompts are in Part B of
`../Final-Master-Prompt.md`.
