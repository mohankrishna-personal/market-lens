# Market Lens

A local-first research app for Indian listed companies (NSE and BSE), running on this Mac.
Research and analytics only: it never places orders, and nothing personal leaves the machine.

*For education and research only. Not investment advice.*

## What works today (Phases 1 to 4)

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
- Technicals page (support/resistance, gaps, custom indicators): Phase 6. Crossovers, breakouts and RSI levels
  are available now as alerts and screener presets.
- Portfolio and journal: Phase 5 (the calendars filter by watchlist until then). Documents, the AI assistant and
  the concall tone score: Phase 6.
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

Each later phase is a fresh session in this folder using the matching prompt from Part B of
`../Final-Master-Prompt.md`.
