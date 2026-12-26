# Market Lens blueprint

The working reference for how the app is put together. The product spec is `docs/MASTER_PROMPT.md`;
the rules are `CLAUDE.md`; reasons for choices are in `docs/DECISIONS.md`.

## 1. Folder structure

```
app/  (also reachable as ~/Downloads/Mohan/Investment/Market Lens, a symlink)
├── CLAUDE.md                 project rules (Section 4 of the master prompt, verbatim)
├── README.md                 setup and daily use
├── docs/                     MASTER_PROMPT, BLUEPRINT, DECISIONS, FORMULAS (generated),
│                             DATA_SOURCES, TROUBLESHOOTING
├── backend/
│   ├── pyproject.toml, uv.lock
│   ├── marketlens/
│   │   ├── serve.py          process entry point (port, token, parent watchdog)
│   │   ├── app.py            FastAPI app factory, token guard, static UI
│   │   ├── config.py         paths, settings, market calendar constants
│   │   ├── endpoints.toml    EVERY external URL lives here
│   │   ├── db/               duck.py, sqlite.py, schema_duck.sql, schema_sqlite.sql
│   │   ├── providers/        base.py (adapter interfaces), http.py (polite client),
│   │   │                     nse.py, bse.py, yahoo.py, nse_filings.py (filings feeds),
│   │   │                     xbrl.py (our XBRL reader: results + shareholding), rss.py (news),
│   │   │                     nse_market.py (Phase 4 market reports + MoSPI IIP)
│   │   ├── ingest/           fetch.py (download stage), daily.py (load one day, security master,
│   │   │                     ISIN changes, adjustment factors), store.py (upserts, revision
│   │   │                     log, quarantine), fundamentals_import.py, yahoo_fundamentals.py,
│   │   │                     filings.py (results, shareholding, pledge, announcements),
│   │   │                     jobs.py (runner, schedule, catch-up), quality.py,
│   │   │                     market.py (Market Pulse feeds, derivatives history, revision log),
│   │   │                     portfolio_import.py (tradebooks, contract notes, CAS)
│   │   ├── calc/             the ONE calculation library: core.py (safe maths, Metric),
│   │   │                     periods.py (FY, TTM), ratios.py, technicals.py, adjust.py,
│   │   │                     models.py (Piotroski, Altman, Beneish), scores.py (scorecard),
│   │   │                     flags.py (red flags, forensics), valuation.py (DCF and others),
│   │   │                     pead.py (Day 0, SUE, surprise, AR/CAR, stage, PEAD Score),
│   │   │                     backtest.py (Indian costs, portfolio engine, statistics),
│   │   │                     mood.py (Market Mood gauge maths), portfolio.py (XIRR, TWR, FIFO tax lots,
│   │   │                     Indian capital gains, diagnostics, journal statistics),
│   │   │                     catalogue.py (formulas + line items + statement layouts)
│   │   ├── screener/         lang.py (parser + SQL compiler), fields.py, engine.py, presets.py
│   │   ├── services/         snapshot.py (screener table), fundamentals.py, company.py,
│   │   │                     search.py, export.py, refresh.py, segments.py, ownership.py,
│   │   │                     scores.py, valuation.py, sectors.py, timeline.py, overview.py,
│   │   │                     pead.py (event database, scanner, study, calendar, price breaks),
│   │   │                     backtests.py (signals, runs, saved strategies),
│   │   │                     pulse.py (breadth, delivery, mood, widget payloads), alerts.py (rule engine,
│   │   │                     notification queue), trackers.py (macro/commodity/production series),
│   │   │                     portfolio.py, mf_nav.py (AMFI NAVs), journal.py, master_tracker.py, backup.py
│   │   └── api/routes.py, api/routes_pulse.py (Phase 4: pulse, workspaces, trackers, alerts),
│   │       api/routes_portfolio.py (Phase 5: portfolios, imports, tax, journal, Master Tracker, backup)
│   └── tests/
├── frontend/                 React + TS + Vite + Tailwind + shadcn/ui + TanStack
│   └── src/ (pages/, components/, components/ui/, lib/api.ts, lib/types.ts, lib/format.ts,
│            lib/native.ts, lib/settings.tsx, lib/nav.ts, router.tsx, index.css = design tokens)
├── macos-shell/              AppKit shell (Swift, compiled with swiftc)
├── scripts/                  setup.sh, dev.sh, build-macos.sh, gen-formulas.sh
└── fixtures/                 real sample files for ingestion tests; fixtures/demo is the
                              labelled demonstration dataset (never mixed with real data)
```

User data: `~/Library/Application Support/Market Lens/`
`duckdb/` · `sqlite/` · `parquet/` · `documents/` · `logs/` · `backups/` · `cache/raw/` (downloaded exchange files).

## 2. Process model and the shell ↔ backend contract

```
Market Lens.app (AppKit, Swift)
  ├─ picks a port on 127.0.0.1 (prefers 47819 so the web origin and its local storage survive
  │  restarts; otherwise a random free port), makes a random 32-byte hex session token
  ├─ spawns the backend in its OWN process group:
  │     uv run --project <root>/backend --frozen python -m marketlens.serve
  │     env: ML_PORT, ML_TOKEN, ML_PARENT_PID (the shell's pid),
  │          ML_STATIC_DIR (<bundle>/Contents/Resources/ui), ML_MODE=app
  ├─ polls GET /health (no token needed) until {"status":"ok"} (timeout 90 s)
  ├─ injects at document start:  window.__MARKET_LENS__ = {token, native:true, version}
  ├─ loads http://127.0.0.1:<port>/
  └─ on quit: SIGTERM to the process group, wait 3 s, SIGKILL the group
Backend watchdog: exits by itself within ~2 s if ML_PARENT_PID is no longer alive.
```

- Project root is read from the bundle's Info.plist key `MLProjectRoot` (written by `build-macos.sh`).
- `uv` is looked up at `/opt/homebrew/bin/uv`, `/usr/local/bin/uv`, `~/.local/bin/uv`.
- Backend output goes to `logs/backend.log`; the shell writes `logs/shell.log`.

**Local API security**
- Binds to 127.0.0.1 only. Every `/api/*` request must send header `X-ML-Token: <token>`.
- `/health` and the static UI files (HTML/JS/CSS, no data) are the only token-free routes.
- The `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` (blocks DNS-rebinding). No CORS headers are sent.
- Browser dev mode: `scripts/dev.sh` prints `http://127.0.0.1:5173/#token=…`; the UI reads the token from the URL fragment (never sent to a server), keeps it in `sessionStorage`, and clears the fragment.

**JavaScript ↔ Swift bridge** (`frontend/src/lib/native.ts` ↔ `macos-shell/`)

JS → Swift: `window.webkit.messageHandlers.native.postMessage({id, action, payload})`
Swift → JS reply: `window.__mlNativeReply(id, {ok, result?, error?})`
Swift → JS event: `window.__mlNativeEvent({type, ...})`

| action | payload | result |
|---|---|---|
| `notify` | `{title, body, subtitle?}` | `{delivered, via: "usernotifications" \| "osascript"}` |
| `share` | `{filename?, base64?, mime?, text?, url?}` | `{}` |
| `saveFile` | `{filename, base64}` | `{saved, path?}` (shows a Save panel) |
| `openFile` | `{extensions: [..]}` | `{cancelled}` or `{name, base64}` |
| `openExternal` | `{url}` | `{}` (http/https only, opens default browser) |
| `refreshMenuBar` | `{}` | `{}` (shell re-polls the menu-bar endpoint now) |
| `print` | `{}` | `{}` (native print panel for the current page) |

`saveFile` also accepts `{filename, text}`; `notify` may return `{delivered:false, via:"none", reason}`.
The bridge answers only the main frame of the app's own origin. Native menu shortcuts
(⌘Q ⌘H ⌘M ⌘W ⌘R ⌘P ⌘, ⌘0 ⌘+ ⌘− ⌃⌘F and the Edit keys) never reach the web UI; ⌘, sends `navigate` to `/settings`.

Events: `{type:"navigate", path}` (menu-bar click or a clicked notification) · `{type:"command-palette"}` (menu-bar search).

**Menu-bar item:** the shell polls `GET /api/native/menubar` (with the token) every 60 s:
`{title, as_of, freshness, watchlist, colorblind, items:[{isin, symbol, name, price, change_pct}], mood:{date, score, zone, readings},
alerts:{unread, recent:[{id, title, path}]}, notifications:[{ids, title, body, subtitle, path}]}`. It never fetches prices itself.
It shows each queued notification once (`UNUserNotificationCenter`, else `osascript`) and then calls
`POST /api/native/notifications/ack {ids, via}`, also when macOS refused it, so nothing repeats (decision 68).

## 3. Stores

**DuckDB** (`duckdb/marketlens.duckdb`), market and fundamental data. Schema: `backend/marketlens/db/schema_duck.sql`.

| table | purpose | key |
|---|---|---|
| `securities` | security master, identity by ISIN | `isin` |
| `symbol_history` | which symbol an ISIN traded under, and when | `isin, exchange, symbol` |
| `index_members` | index constituents + NSE industry | `index_name, isin` |
| `price_bars` | unadjusted daily OHLCV + delivery | `isin, exchange, date` |
| `price_bar_revisions` | every changed stored value | append-only |
| `index_bars` | daily index OHLC, P/E, P/B, yield | `index_name, date` |
| `mcap_daily` | shares outstanding + market cap per day | `isin, date` |
| `corporate_actions` | parsed splits, bonuses, dividends, rights…; `adj_ex_date`/`adj_note` say whether and from when it adjusts prices (decision 59) | `isin, ex_date, purpose_raw` |
| `corporate_action_revisions` | every change to a stored corporate action | append-only |
| `adjustment_factors` | cumulative backward price factors (rebuilt from `corporate_actions`, checked against the closes) | `isin, ex_date` |
| `isin_aliases` | superseded ISIN -> current ISIN (face-value changes) | `old_isin` |
| `board_meetings` | from the NSE daily bundle (announcements arrive in Phase 2) | |
| `fundamentals` | long-format facts with full provenance | `isin, basis, period_type, period_end, line_item, source` |
| `fundamental_revisions` | every changed stored fact (segments and schedules too) | append-only |
| `fundamental_details` | segments (revenue, result, assets, liabilities) and schedules, same provenance as facts | `isin, basis, period_type, period_end, dimension, member, source` |
| `result_filings` | every results filing listed by the exchange: period, broadcast time, XBRL file, parse status | `isin, basis, period_type, period_end, seq` |
| `shareholding`, `shareholding_revisions` | shareholding pattern by category and quarter; changes logged | `isin, period_end, category, source` |
| `named_holders` | promoter entities and public holders named in a pattern | `isin, period_end, holder_group, name` |
| `promoter_pledge` | promoter shares pledged or encumbered (and, apart, depository pledges by anyone) | `isin, as_of, source` |
| `announcements` | exchange announcements with broadcast time and link | `id` |
| `credit_ratings` | rating disclosures | `id` |
| `news_items` | headlines from RSS (title, publisher, time, link only) | `id` |
| `score_inputs` | scorecard inputs with peer percentiles, rebuilt with the snapshot | `isin, pillar, input` |
| `quarantine` | malformed rows held for review | `id` |
| `ingest_files`, `ingest_runs` | what was fetched/loaded, when, row counts | |
| `screener_snapshot` | one wide row per security, rebuilt after each load | `isin` |
| `pead_events` | one row per company and quarter: event time and its source, timing class, Day 0, SUE (S and C), operating surprise, price reaction, beta, window CARs, price breaks (derived, rebuilt) | `event_id` = `isin:period_end` |
| `pead_event_figures` | the reported comparables behind each event, by basis | `event_id, basis, line_item` |
| `pead_event_returns` | stock return and AR vs Nifty 500, sector index and market model, Day -20..+120 | `event_id, rel_day` |
| `pead_meta` | when the events were built, calculation version | `key` |
| `participant_oi` | participant-wise F&O open interest (contracts) | `date, participant` |
| `option_oi_daily` | index option and futures open interest per underlying | `date, underlying` |
| `fii_dii_cash` | FII/DII cash buy, sell, net (Rs crore, provisional) | `date, category, scope` |
| `surveillance`, `surveillance_meta` | ASM/GSM stays (first_seen .. last_seen) and each list's latest date | `list, symbol, first_seen` |
| `deals` | bulk, block and short deals as published | `id` |
| `insider_trades`, `sast_disclosures` | PIT and SAST disclosures with broadcast time and link | `id` |
| `ipo_issues`, `market_holidays`, `upcoming_actions` | IPO status, holiday calendar, forward corporate actions | |
| `market_revisions` | every changed stored market value (flows, OI, tracker points, holidays, surveillance stage) | append-only |
| `market_daily`, `mood_readings`, `mood_daily`, `pulse_meta` | derived: breadth, delivery, highs/lows; the seven readings with sub-scores; the gauge; build time and each feed's last success or error | rebuilt by `services/pulse.build` |
| `tracker_series`, `tracker_points` | tracker definitions and links; official and imported points | `id`; `series_id, date` |
| `mf_nav` | AMFI NAVs of funds held in a portfolio (latest, and 31 Jan 2018 for grandfathering) | `isin, date` |
| `documents` | Phase 6 document library: file (stored in `documents/library/`), company, type, period, pages, text status, filing evidence, exchange link | `id` (first 16 hex of the SHA-256) |
| `document_pages`, `document_chunks` | each page's text; passages (about 900 characters, with speaker and role in transcripts) indexed by DuckDB full-text search (`fts_main_document_chunks`) | `doc_id, page`; `chunk_id` |
| `document_summaries`, `document_meta` | concall summaries (checked items, dropped items, engine and model); the index's dirty flag | `doc_id, kind` |
| `demo.*` | demonstration dataset in its own schema, never joined with real data | |

Every fact row carries `source`, `retrieved_at`, period, `unit`, `basis` (C/S) and
`status` (reported / adjusted / estimated / imported / demo). Fundamentals also carry
`filed_at` (+ `filed_at_basis`: `exchange` or `estimated_lag`) for point-in-time use.
Exchange times (`filed_at`, `broadcast_at`) are IST wall clock; `retrieved_at` is UTC.

Prices are stored **unadjusted**; adjusted series are computed on read from `adjustment_factors`
(so a corrected corporate action never rewrites price history).

**SQLite** (`sqlite/app.sqlite`), my own data. Schema: `backend/marketlens/db/schema_sqlite.sql`.
`settings`, `watchlists`, `watchlist_items`, `saved_screens`, `saved_screen_versions`,
`custom_ratios`, `brands`, `import_mappings`, `notes`, `valuation_snapshots`, `custom_kpis`,
`strategies`, `strategy_versions`, `backtest_runs`, `workspaces` (Market Pulse layouts), `alerts`, `alert_state`
(what each rule saw last), `alert_events` (inbox and notification queue); Phase 5: `portfolios`, `portfolio_txns`
(exact decimal text; `dedup_key` makes imports idempotent), `portfolio_txn_revisions`, `portfolio_imports`,
`portfolio_import_rejects` (refused rows with the reason), `journal_entries` (screenshots in `documents/journal/`),
`master_tracker`. Capital-gains rates live in `settings` (`tax_rules`). Score weights live in
`settings` (`score_weights`, `pead_weights`, `pead_preset`). Phase 6: `excel_templates` (workbooks in
`documents/templates/`), `ai_history` (the assistant's last 200 answers), `notes` (now used by the Notes tab);
my technical indicators and the AI model choice live in `settings` (`technical_indicators`, `ai_model`).

## 4. API route map (all JSON, all under the token guard except `/health`)

| route | what |
|---|---|
| `GET /health` | liveness for the shell |
| `GET /api/meta/status` | data "as of", freshness labels, counts |
| `GET /api/search?q=` | securities by name / symbol / ISIN / brand, plus pages and screens |
| `GET /api/company/{id}` | header: price, change, mcap, EV, 52w range, sector, badges |
| `GET /api/company/{id}/prices?tf=D\|W\|M&adjusted=1&ind=…` | bars + indicator series + event markers |
| `GET /api/company/{id}/financials?basis=C\|S&view=annual\|quarterly\|ttm` | statements with growth, CAGR, common-size |
| `GET /api/company/{id}/ratios` | ratios, each with formula, inputs, period, source |
| `GET /api/company/{id}/peers` | same-industry peers + median row |
| `GET /api/company/{id}/export.xlsx` | 10–15 year financials workbook |
| `GET /api/company/{id}/events` | corporate actions and board meetings |
| `POST /api/company/{id}/refresh` | fetch this one company's filings from NSE now (Yahoo as fallback) and recalculate |
| `GET /api/company/{id}/segments?basis=`; `PUT`, `DELETE /api/company/{id}/kpis` | segments, schedules, my own KPI rows |
| `GET /api/company/{id}/shareholding` | pattern by quarter, pledge, named holders |
| `GET /api/company/{id}/scorecard`, `GET /api/company/{id}/pros-cons` | pillars, composite, models, red flags, forensics; rule-based pros and cons |
| `GET /api/company/{id}/valuation`; `POST .../valuation/dcf`, `POST .../valuation/model` | bands, quick models, comparables, pre-filled inputs; DCF and other models with my inputs |
| `GET`, `POST /api/valuation/snapshots`; `DELETE /api/valuation/snapshots/{id}` | saved valuations |
| `GET /api/company/{id}/filings?category=`, `GET /api/company/{id}/news` | announcements, results filings, ratings with links; headlines |
| `GET /api/timeline?watchlist=&category=&days=`, `GET /api/news` | filings timeline; market headlines |
| `GET /api/sectors`, `GET /api/sectors/{name}` | sector overview and one sector |
| `GET /api/compare?ids=A,B,C,D` | up to four companies side by side, with one year of price rebased to 100 |
| `GET`, `PUT`, `DELETE /api/scores/weights` | scorecard weights (saving rescales the stored scores) |
| `GET /api/indices`, `GET /api/indices/{name}/bars` | index list with sparklines; history |
| `GET /api/market/movers` | breadth, gainers, losers, volume and delivery shockers, 52-week highs |
| `GET /api/screener/fields` | field catalogue for autocomplete and tooltips |
| `POST /api/screener/validate`, `POST /api/screener/run`, `POST /api/screener/export` | query language |
| `GET /api/screener/presets`; CRUD `/api/screens` (+ `/versions`, `/duplicate`); `POST/DELETE /api/custom-ratios` | saved work |
| CRUD `/api/watchlists`, `/api/watchlists/{id}/items`, `GET /api/watchlists/{id}/table` | watchlists |
| `POST /api/import/preview`, `POST /api/import/commit` | CSV/XLSX import with column mapping |
| `GET /api/data/overview`, `/runs`, `/quarantine`, `/quality`, `/revisions`; `GET /api/data/jobs`; `POST /api/data/jobs/{job}` (+ `/cancel`) | Data Management |
| `GET/PUT /api/settings`; CRUD `/api/brands` | preferences |
| `GET /api/native/menubar` | compact payload for the menu-bar item |
| `GET /api/formulas` | the formula catalogue (also rendered to `docs/FORMULAS.md`) |
| `GET /api/pead/status` | event counts, build time, sample notes |
| `GET /api/pead/scanner?screen=&sessions=&watchlist=` | latest result per company with stage, PEAD Score and its components; built-in screens and the preset |
| `GET /api/pead/events?id=&q=`, `GET /api/pead/events/{event_id}` | the event database; one event with figures (S and C), daily ARs and the company's history |
| `POST /api/pead/study` | AAR/CAR curves with bands, window CARs with t, sign or SUE-decile groups, coverage and warnings |
| `GET /api/pead/calendar?days=&watchlist=` | results board meetings ahead, with each company's last SUE |
| `GET`, `PUT`, `DELETE /api/pead/weights` | PEAD Score weights and the starting preset |
| `GET /api/backtests/defaults` | strategy templates, cost defaults with notes |
| CRUD `/api/backtests/strategies` (+ `/{id}/versions`) | saved strategies; every edit is a version |
| `POST /api/backtests/run`; `GET /api/backtests/runs`, `GET`, `DELETE /api/backtests/runs/{id}` | run a specification or a saved version; stored, reproducible reports |
| `GET /api/pulse/mood?days=` | the gauge, its seven readings (raw, sub-score, state, reason) and history |
| `GET /api/pulse/{flows,breadth,delivery,mcap,surveillance,deals,insider,ipos,calendar,announcements,holidays,feeds,overview}` | Market Pulse widgets (`watchlist=` filters the stock-level ones) |
| `POST /api/pulse/refresh` | run the Market Pulse update now |
| `GET /api/company/{id}/market` | a company's deals, insider and SAST disclosures, surveillance history |
| CRUD `/api/workspaces` | saved Market Pulse layouts |
| `GET /api/trackers`, `GET`, `PUT`, `DELETE /api/trackers/{id}`, `POST /api/trackers/import/preview`, `/import/commit`, `GET /api/trackers/industries` | trackers, linked stocks, imports |
| `GET /api/alerts/rules`; CRUD `/api/alerts`; `GET /api/alerts/events`; `POST /api/alerts/events/read`, `/api/alerts/check`, `/api/alerts/test-notification` | alert rules, inbox, check now |
| `POST /api/native/notifications/ack` | the Mac shell has shown these notifications |
| CRUD `/api/portfolios`; `GET /api/portfolios/{id}/summary`, `/performance`, `/tax`, `/diagnostics`, `/export.xlsx`; `POST .../refresh-navs` | portfolios: holdings, XIRR and TWR, benchmark with the same money, capital gains by FY, diagnostics |
| `GET`, `POST /api/portfolios/{id}/transactions`; `PATCH .../transactions/{tid}`; `POST .../transactions/delete` | trades (every edit and deletion revision-logged) |
| `POST /api/portfolio-import/preview` (file, optional `kind`, `password`), `/remap`, `/commit`; `GET /api/portfolios/{id}/imports` (+ `/{iid}/rejects`), `DELETE .../imports/{iid}` | imports with mapping, refused rows, undo |
| `GET`, `PUT`, `DELETE /api/portfolio/tax-rules` | capital-gains rates (effective-dated), confirm flag |
| CRUD `/api/journal` (+ `/{id}/screenshot`) | trade journal and statistics |
| `GET`, `POST /api/master-tracker`; `PATCH`, `DELETE /api/master-tracker/{isin}`; `PUT /api/master-tracker/order` | Master Tracker |
| `GET /api/backup`; `POST /api/backup/inspect`, `/api/backup/restore` (`confirm=replace`); `GET /api/backup/safety` | one-file backup and restore |
| `GET /api/documents`; `POST /api/documents/upload`; `GET`, `PATCH`, `DELETE /api/documents/{doc}`; `GET .../pages/{n}` (+ `/image`), `.../file`; `POST .../open` | Phase 6 document library: list, add a PDF, correct the filing, read a page, page image, the PDF, open in Preview |
| `GET /api/documents/search?q=&isin=&doc_type=` | full-text search (BM25), passages with document, page and highlights |
| `GET`, `POST /api/documents/{doc}/summary` | concall summary view (tone, reported results, last quarter's guidance) and the background job that writes it |
| `GET /api/guidance`, `GET`, `POST /api/guidance/{ident}` | companies read for guidance; one company's calls side by side, and the background job that fetches its transcripts and reads them |
| `GET /api/guidance/grid?list=`, `POST /api/guidance/queue`, `POST /api/guidance/queue/stop`, `PUT`, `DELETE /api/guidance/shortlist/{ident}` | the many-company grid for a list, reading a whole list in the background, and the shortlist |
| `GET /api/company/{id}/documents`; `POST .../documents/fetch` | the company's library documents and the exchange filings that can be fetched |
| `GET /api/ai/status`; `POST /api/ai/start`, `/api/ai/pull`; `PUT /api/ai/model` | the local engine (Ollama), model choice and download |
| `POST /api/ai/ask`, `/api/ai/swot`; `GET /api/ai/jobs/{job}`; `GET`, `DELETE /api/ai/history` (+ `/{id}`) | grounded answers and SWOT drafts as background jobs, and their history |
| `POST /api/ai/screen` | plain English to a screener query (compiled, shown, never run) |
| `GET /api/company/{id}/technicals?lookback=&min_gap=`; `GET .../technicals/indicators?ids=&tf=`; `GET /api/technicals/scan`; CRUD `/api/technicals/indicators` | Technicals page: levels, gaps, crossovers, breakouts; the market scan; my indicators |
| `GET`, `POST /api/templates` (+ `/preview`); `GET`, `PUT`, `DELETE /api/templates/{t}`; `POST .../default`; `GET .../file`; `GET /api/company/{id}/export-template/{t}.xlsx` | Excel templates: preview, corrections, default, original, the filled export |
| `GET`, `POST /api/company/{id}/notes`; `PUT`, `DELETE /api/notes/{n}`; `GET /api/notes/due` | my notes with review dates |
| `GET`, `PUT /api/phone`; `POST /api/phone/reset-key`; `GET /api/phone/qr.svg`, `/api/phone/link` | phone access (Mac only): on/off, keep-awake, pairing code and link, devices; the phone listener on port 47820 needs the pairing key (decision 94) |
| `POST /api/screener/run` and `/export` with `as_of` | a screen as of a past date: point-in-time table `snap_pit_YYYYMMDD` (cached, `snapshot_pit_meta`), coverage per field |

`{id}` accepts an ISIN, an NSE symbol or a BSE scrip code.

**Number envelope.** Any displayed metric is sent as
`{v: number|null, unit, period, basis, source, status, formula_id, reason?}`; `v` is `null`
(never 0, NaN or Infinity) when unavailable and `reason` says why. The UI renders "—" with that reason.

## 5. Shared TypeScript types

`frontend/src/lib/types.ts` mirrors the API payloads (`Metric`, `SecurityRef`, `CompanyHeader`,
`PriceSeries`, `Statement`, `RatioGroup`, `ScreenerField`, `ScreenResult`, `Watchlist`, `JobStatus`, …).
It is the single place the frontend learns payload shapes.

## 6. Data-source register

See `docs/DATA_SOURCES.md` (what each source provides, URL key in `endpoints.toml`, cadence,
freshness label, and verified-on date).

## 7. Formula catalogue

Every calculation is registered in `backend/marketlens/calc/catalogue.py` with id, name,
plain-English meaning, formula text, inputs and unit. `scripts/gen-formulas.sh` renders it to
`docs/FORMULAS.md`; the same catalogue feeds UI tooltips and the screener field list, so the
documentation cannot drift from the code.

## 8. Phase map (what exists when)

| Phase | State |
|---|---|
| 0 | this blueprint, rules, skeleton, scripts |
| 1 | shell, security master, prices + delivery + adjustments, indices, imports, company page (header, chart, financials, ratios, peers), calculation library, screener, watchlists |
| 2 | NSE results XBRL (S and C, segments, schedules, bank and NBFC formats), filing timestamps, shareholding and pledge, announcements, ratings, news headlines; scorecard, composite, Piotroski/Altman/Beneish, red flags and forensics; Valuation Lab; sector pages; filings timeline |
| 3 | PEAD event database (filing and announcement times, Day 0, point-in-time SUE and operating surprise, price reaction, AR vs Nifty 500 / sector / market model), scanner with built-in screens, preset, stages and PEAD Score, event study (AAR/CAR with bands, windows, deciles), results calendar; backtest engine with Indian costs, delistings, price-break guard and in/out-of-sample split; PEAD and momentum strategies, saved versions and runs |
| 4 | Market Pulse workspaces (17 widgets, saved layouts), Market Mood gauge (seven readings, history), FII/DII cash, participant-wise OI, breadth and delivery history, ASM/GSM with history and the red flag, bulk/block/short deals, insider and SAST disclosures, IPO and event calendar, trackers (market, MoSPI IIP, imports with stock links), alert engine (24 rules), Mac notifications and menu-bar mood and alerts |
| 5 | portfolios (manual trades; Zerodha, Groww, Upstox, contract-note, CAS and any CSV/XLSX imports with mapping), FIFO tax lots with splits, bonuses and dividends from exchange records, XIRR, time-weighted CAGR, contribution, benchmark with the same money, AMFI NAVs for funds, diagnostics (sector, size, style box, P/E vs Nifty, concentration, overlap, correlation, red flags, surveillance, diversification score), Indian capital-gains view (STCG/LTCG, set-off, exemption, grandfathering, effective-dated rates to confirm), Excel export with a privacy warning, trade journal with R-multiples and setup statistics, Master Tracker, one-file backup and restore |
| 6 | document library (PDF text on this Mac, DuckDB full-text search, exchange transcripts, presentations and annual reports), local AI assistant (Ollama) with code-checked citations, SWOT drafts and history, concall summaries with quote and figure checks, tone score and guidance against reported results, plain-English screening, Technicals page (levels, gaps, crossovers, breakouts, market scan, my indicators), PNG/PDF share cards on charts, company, screener, PEAD, valuation and portfolio, Excel template sync, company Documents and Notes tabs, lazy-loaded pages, version 1.0.0 (decisions 81-91); banks' pre-XBRL annual results and screens as of a past date (decisions 92-93) |
