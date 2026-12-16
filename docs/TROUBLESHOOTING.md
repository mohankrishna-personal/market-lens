# Troubleshooting

Logs are in `~/Library/Application Support/Market Lens/logs/` (`backend.log`, `shell.log`).

| What you see | Likely cause | What to do |
|---|---|---|
| macOS says the app "cannot be opened because the developer cannot be verified" | The app is signed ad hoc (no paid Apple developer certificate). | Right-click the app → Open → Open, once. Or System Settings → Privacy & Security → Open Anyway. |
| The window shows "Starting Market Lens…" and then an error | The backend did not start. | Read the last lines of `backend.log`. Common causes below. Then press Retry. |
| …`uv` not found | Homebrew's `uv` is missing. | Run `./scripts/setup.sh`. |
| …"Could not set lock on file … marketlens.duckdb" | Two copies are using the database (the app and `./scripts/dev.sh`, or a `marketlens.cli load`). | Quit one of them. Only `marketlens.cli fetch` may run alongside the app. |
| …the project folder was moved or renamed | The app remembers where the project is. | Run `./scripts/build-macos.sh --install` again from the new location. |
| "This window is not connected" in a browser | The page was opened without the session token. | Use the full link printed by `./scripts/dev.sh` (it ends in `#token=…`). |
| The top bar chip is amber: data is behind | The Mac was off, or the exchange published late. | It catches up by itself at launch and after 19:00 IST. To do it now: Data Management → End-of-day update → Run. |
| A job stops with "refused access (403)" | The exchange host is refusing automated downloads for now. | Wait and run it again later. Do not try to get around it. |
| "Yahoo kept refusing requests" | Yahoo rate limit. | Run the fundamentals job again later; it continues where it stopped. |
| A company shows "—" for every ratio | No statements are loaded for it. | Data Management → Import statements (for example its Screener.in export), or run the fundamentals job with a wider list. |
| Numbers for one company look wrong | A source error or an unusual filing. | Hover the number to see its inputs and source. Data Management → Data quality lists implausible ratios. Importing your own file overrides the Yahoo fallback. |
| A chart shows a sudden 50–90% drop | A split or bonus was not recorded or not parsed. | Data Management → Data quality → "Splits or bonuses whose ratio could not be read" / "Price falls … with no corporate action". |
| Notifications appear from "Script Editor" | macOS refuses notification permission to ad-hoc-signed apps, so the fallback is used. | Expected. They still arrive. |
| The app is slow to open after a forced quit | DuckDB is replaying its write-ahead log. | Normal; it takes a few seconds once. |
| I want to start the database again | | Quit the app. Delete `~/Library/Application Support/Market Lens/duckdb/marketlens.duckdb`. Open the app, then Data Management → Load downloaded files (10 years). Watchlists and screens are in `sqlite/` and are not affected. |
| After a code change the app looks the same | The installed app uses the interface bundled at build time. | `./scripts/build-macos.sh --install`. |

## Filings, scores and valuation (Phase 2)

| What you see | Why | What to do |
|---|---|---|
| A company page shows "Yahoo Finance" as its source, or no statements | Its NSE filings have not been loaded yet | Press **Refresh** on the page (one to two minutes the first time), or run **Load results, shareholding and pledge from NSE filings** in Data Management |
| Refresh says NSE refused or did not answer | The exchange site is busy or blocking automated requests for a while | Try again later. Nothing is worked around; what was loaded before stays |
| A year or quarter is missing although the company filed it | The filing was held back: see **Data Management → Quarantine** for the reason (for example a profit that contradicts its own EPS) | Nothing to fix: the app will not guess. Import the figure from your own file if you need it |
| Scores are "—" | Fewer than half of a pillar's inputs exist for the company, or its peers have no statements loaded | Load filings for the index it belongs to; scores rebuild with the next snapshot |
| Altman Z, Beneish M or the DCF is missing for a bank | Deliberate: these do not apply to lenders | Use P/B against ROE or residual income in the Valuation Lab |
| The DCF says the model gives no positive value | With history-based inputs, capital expenditure leaves no free cash flow | Edit capex %, margin or growth in the Lab: they are your assumptions |
| A red flag says "could not be checked" | The data it needs is not loaded (or arrives in a later phase) | Refresh the company for ownership and announcements; surveillance lists come in Phase 4 |
| No headlines for a company | The news search found nothing for its exact name, or the feed did not answer | Open Filings & news again later; exchange announcements do not depend on it |

## PEAD research and backtests (Phase 3)

| What you see | Why | What to do |
|---|---|---|
| PEAD pages are empty | The events have not been built yet | PEAD Research → **Rebuild events** (about a minute), or wait for the evening update |
| A company's latest result is missing | Its filings are not loaded, or it was loaded after the last rebuild | Refresh the company page, then **Rebuild events** |
| SUE is "—" | Fewer than 4 earlier year-on-year EPS changes, the figure came from a later revised filing, or a split/bonus is not recorded with a factor. The tooltip says which | Load older quarters (Refresh on the company page loads all of them) |
| Gap is "—" for some results | They were filed during market hours: that day's open came before the news | Expected. Use the Day 0 return or abnormal return instead |
| "Price break" in an event or a backtest | A corporate action is not reliably adjusted in the price history (a demerger, a rights issue, a relisting after a long suspension, or an older split NSE never listed); that day is left out | Expected. Hover the action on the company page to see whether it adjusts prices and why; see Data gaps in the report |
| The backtest refuses "Day 0 volume" with entry at the open | Volume is only known at the close: using it would look ahead | Enter at the Day 0 close, or drop that condition |
| "Too few trades" or "incomplete quarters" warnings | Most loaded companies have about three years of quarterly filings | Load more companies' filings (Data Management) and rebuild the events |
| Momentum backtest takes about 10 seconds | It ranks every NSE stock on every rebalance date | Normal |

## Market Pulse and alerts (Phase 4)

| What you see | Why | What to do |
|---|---|---|
| Right after an update, "The backend did not become ready within 90 seconds" | The rebuilt app is new to macOS, which may be asking for permission to read the project in your Downloads folder, or the previous copy was still closing | If macOS asks, click Allow. Then press **Retry** (it starts in a few seconds) |
| The mood gauge says readings are "building history" | The derivatives readings need 250 sessions; the two-year download runs by itself on first launch: about half an hour while the Mac is awake, longer if it sleeps (on 16 Dec 2026 it ran overnight and took about seven hours) | Wait, or run **Market Pulse history** in Data Management (it continues where it stopped). Progress shows there |
| A widget says "Switched off: the source did not answer" | NSE refused or did not answer that report on the last try | Nothing to fix; it tries again each evening, or press **Refresh data**. The other widgets are unaffected |
| FII/DII flows or deals show only a few days | NSE publishes these for the latest day only; history builds up from 15 Dec 2026 | Expected |
| No insider trades for a company | Insider trades are fetched per company | Press **Refresh** on its page; watchlist companies are fetched each evening |
| An alert never fires | Results-based rules start from the next result; event rules count only items published after the rule was created; a rule fires once per condition | Check the rule's "checked" time and any error on the Alerts → Rules list; **Check now** runs them |
| No Mac notification, but the alert is in the inbox | Notifications are off in Settings or for that rule, macOS has not been allowed to show them, or it fired over three days ago | **Test notification** on the Alerts page; check System Settings → Notifications |
| A tracker import skips rows | Rows without a date or a number are skipped (never stored as zero) | Check the date column and value column chosen in the import dialog |

## Useful commands

```bash
./scripts/test.sh
```

```bash
cd backend && uv run python -m marketlens.cli fetch --years 10
```

```bash
tail -50 "$HOME/Library/Application Support/Market Lens/logs/backend.log"
```

Fetch today's Market Pulse reports and two years of derivatives history from the command line (quit the app first):

```bash
cd backend && uv run python -m marketlens.cli pulse --history-years 2
```

Rebuild the PEAD events from the command line (quit the app first; it shares the database):

```bash
cd backend && uv run python -m marketlens.cli pead
```

## Portfolio imports (Phase 5)

- **"The password did not open this CAS."** A CAS is usually locked with your PAN in capitals (CAMS/KFintech) or as the
  email says (NSDL/CDSL). The password is used once and never stored.
- **"This CAS could not be read"** for a file you saved from a browser or printed to PDF: the reader accepts only the
  original PDF emailed by CAMS, KFintech, NSDL or CDSL. Request the statement again and import the original.
- **"No trade lines in the common contract-note layout were found."** The note may be a scanned image or use a layout of
  its own. Import the broker's tradebook (CSV/Excel) instead, and type the charges from the note on each trade if you want them.
- **A row was refused as "Security not recognised".** Open the Imports tab to see the row. Check that the company is in the
  security master (⌘K finds it), then add the trade by hand. Futures and options rows are refused on purpose.
- **Fund values look old.** Press **NAVs** on the portfolio (AMFI publishes after about 21:00 IST); the evening update also refreshes them.
- **A holding's quantity is wrong after a split or bonus.** Check the "Splits and bonuses applied" list on the Holdings tab. If the
  exchange's records miss an action, add a *Split* or *Bonus shares* transaction; a split or bonus you record replaces the
  record's within ten days of it.

## Backup and restore

- A restore first saves your current data as `backups/before-restore_….mlbackup.zip` in the app's data folder, so it can be undone
  by restoring that file.
- Exchange data (prices, filings) is not in the backup; on a new Mac the app downloads it again.
- The document library is not in the backup either (decision 91): exchange documents can be fetched again from each company's
  Documents tab, and your own PDFs stay in `documents/library/` in the data folder.

## Documents and the AI assistant (Phase 6)

- **"The local AI engine (Ollama) is not installed."** Run `brew install ollama` once in Terminal, then press *Check again*
  in Settings → AI assistant. Market Lens starts Ollama itself when you use the assistant and stops it when you quit.
- **"The model … has not been downloaded yet."** Settings → AI assistant → choose a model → *Download*. `qwen3:8b` is about
  5 GB and fits this Mac; nothing of yours is sent, only the model comes in.
- **An answer or summary is slow.** The model runs on this Mac at about 15 words a second. A question takes 40-80 seconds
  (longer for the first one after a pause, while the model loads); a 30-page concall summary about 15-30 minutes. Both run in the
  background: you can leave the page. Only one AI request runs at a time.
- **"N statements were withheld."** The model wrote a figure that is in none of the sources it was shown, so the check in
  code hid that statement. This is the rule working, not an error. Click *Which figures* to see them.
- **"Not in your sources."** The documents and figures the app found do not answer the question. Add the transcript or
  annual report (company page → Documents → fetch, or drop the PDF on Documents & AI), then ask again.
- **A PDF says "No text".** It is a scan without selectable text. It is kept, but it cannot be searched or summarised; the
  app does not guess text from images.
- **A document is filed under the wrong company, type or period.** Open it and press *Correct filing*; the library shows what
  it recognised automatically and why.
- **A summary says the model's reply for some pages could not be read.** The app already re-read those pages in smaller parts;
  a page named there still failed. Press *Summarise again*, or read that page yourself.
- **Ollama keeps running after the app quits.** If you started `ollama serve` yourself (or the Ollama app), Market Lens uses
  that copy and leaves it running; it stops only the copy it started. Quit the Ollama app from its menu-bar icon.
- **The app stays on "Starting Market Lens…" (or says "backend did not become ready") after an update.** The project lives
  in your Downloads folder, and after each rebuild macOS may ask again whether Market Lens may access files there. Look for
  that prompt (it can hide behind other windows) and click **Allow**, then press **Retry** or quit and reopen the app. The
  app also restarts the data engine once by itself after 40 seconds (`logs/shell.log` says so). A rebuild is the only time
  this happens; ordinary launches take a few seconds.

## Phone access

- **The phone shows "can't connect" or an empty page.** Check, in order: the phone is on the same Wi-Fi as the Mac; the Mac is
  awake and Market Lens is open; phone access is on (Settings → Phone access shows the addresses). Then macOS's firewall:
  System Settings → Network → Firewall → Options → find `python3.12` → **Allow incoming connections**. A firewall that blocks
  it accepts the connection and closes it empty.
- **The phone says it is not paired.** The key was reset on the Mac ("Forget all phones"), or the phone's browser lost it
  (private browsing forgets it when closed). Scan the code again.
- **"Too many wrong keys from this device."** Twenty wrong keys in ten minutes lock that device out for ten minutes.
- **The address changed.** Home routers sometimes give the Mac a new address; scan the code again, or use the `.local` name.
- **Away from home.** Install Tailscale on the Mac and the phone and sign in to both; its address (100.x.y.z) then appears in
  the card. Do not forward the port on your router: the connection is not encrypted.

## Excel templates and sharing (Phase 6)

- **"No row … could be matched"** when adding a template: label the rows on your data sheet (for example *Sales*,
  *Net profit*, *Borrowings*) under a row of period dates, or point each row at a line item in the preview.
- **A filled template shows blanks.** Those figures are not loaded for the company (a blank is never written as 0). Check
  the company's Financials tab; the template's "Market Lens info" sheet says where every figure came from.
- **Share does nothing in a browser.** Only the Mac app has the share sheet; in a browser the PNG or PDF is downloaded instead.
