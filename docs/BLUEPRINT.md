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
│   │   │                     xbrl.py (our XBRL reader: results + shareholding), rss.py (news)
│   │   ├── ingest/           fetch.py (download stage), daily.py (load one day, security master,
│   │   │                     ISIN changes, adjustment factors), store.py (upserts, revision
│   │   │                     log, quarantine), fundamentals_import.py, yahoo_fundamentals.py,
│   │   │                     filings.py (results, shareholding, pledge, announcements),
│   │   │                     jobs.py (runner, schedule, catch-up), quality.py
│   │   ├── calc/             the ONE calculation library: core.py (safe maths, Metric),
│   │   │                     periods.py (FY, TTM), ratios.py, technicals.py, adjust.py,
│   │   │                     models.py (Piotroski, Altman, Beneish), scores.py (scorecard),
│   │   │                     flags.py (red flags, forensics), valuation.py (DCF and others),
│   │   │                     catalogue.py (formulas + line items + statement layouts)
│   │   ├── screener/         lang.py (parser + SQL compiler), fields.py, engine.py, presets.py
│   │   ├── services/         snapshot.py (screener table), fundamentals.py, company.py,
│   │   │                     search.py, export.py, refresh.py, segments.py, ownership.py,
│   │   │                     scores.py, valuation.py, sectors.py, timeline.py, overview.py
│   │   └── api/routes.py     every route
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

Events: `{type:"navigate", path}` (menu-bar click) · `{type:"command-palette"}` (menu-bar search).

**Menu-bar item:** the shell polls `GET /api/native/menubar` (with the token) every 60 s:
`{title, as_of, freshness, watchlist, colorblind, items:[{isin, symbol, name, price, change_pct}]}`. It never fetches prices itself.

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
| `corporate_actions` | parsed splits, bonuses, dividends, rights… | `isin, ex_date, purpose_raw` |
| `adjustment_factors` | cumulative backward price factors | `isin, ex_date` |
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
| `demo.*` | demonstration dataset in its own schema, never joined with real data | |

Every fact row carries `source`, `retrieved_at`, period, `unit`, `basis` (C/S) and
`status` (reported / adjusted / estimated / imported / demo). Fundamentals also carry
`filed_at` (+ `filed_at_basis`: `exchange` or `estimated_lag`) for point-in-time use.
Exchange times (`filed_at`, `broadcast_at`) are IST wall clock; `retrieved_at` is UTC.

Prices are stored **unadjusted**; adjusted series are computed on read from `adjustment_factors`
(so a corrected corporate action never rewrites price history).

**SQLite** (`sqlite/app.sqlite`), my own data. Schema: `backend/marketlens/db/schema_sqlite.sql`.
`settings`, `watchlists`, `watchlist_items`, `saved_screens`, `saved_screen_versions`,
`custom_ratios`, `brands`, `import_mappings`, `notes`, `valuation_snapshots`, `custom_kpis`
(later phases add portfolios, journal, alerts). Score weights live in `settings` (`score_weights`).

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
| 3–6 | as in the master prompt; sidebar entries for later phases say so plainly rather than showing mock screens |
