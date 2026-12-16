-- Market Lens app data (SQLite): everything that is mine rather than the market's.
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,              -- JSON
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlists (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    color      TEXT,
    position   INTEGER NOT NULL DEFAULT 0,
    columns    TEXT,                       -- JSON list of column keys
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist_items (
    watchlist_id INTEGER NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
    isin         TEXT NOT NULL,
    position     INTEGER NOT NULL DEFAULT 0,
    tag_color    TEXT,
    note         TEXT,
    added_at     TEXT NOT NULL,
    PRIMARY KEY (watchlist_id, isin)
);

CREATE TABLE IF NOT EXISTS saved_screens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    query       TEXT NOT NULL,
    columns     TEXT,                      -- JSON list of column keys
    sort_key    TEXT,
    sort_desc   INTEGER NOT NULL DEFAULT 1,
    description TEXT,
    version     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS saved_screen_versions (
    screen_id INTEGER NOT NULL REFERENCES saved_screens(id) ON DELETE CASCADE,
    version   INTEGER NOT NULL,
    query     TEXT NOT NULL,
    columns   TEXT,
    saved_at  TEXT NOT NULL,
    PRIMARY KEY (screen_id, version)
);

CREATE TABLE IF NOT EXISTS custom_ratios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    expression  TEXT NOT NULL,
    description TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS brands (
    brand TEXT NOT NULL,
    isin  TEXT NOT NULL,
    PRIMARY KEY (brand, isin)
);

CREATE TABLE IF NOT EXISTS import_mappings (
    signature  TEXT PRIMARY KEY,           -- hash of the label set of a file layout
    mapping    TEXT NOT NULL,              -- JSON: source label -> canonical line item
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    isin       TEXT NOT NULL,
    body       TEXT NOT NULL,
    review_on  TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- A valuation I saved from the Valuation Lab: the inputs, the result and the price on that day.
CREATE TABLE IF NOT EXISTS valuation_snapshots (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    isin       TEXT NOT NULL,
    method     TEXT NOT NULL,
    name       TEXT,
    inputs     TEXT NOT NULL,              -- JSON
    result     TEXT NOT NULL,              -- JSON
    price      REAL,
    data_as_of TEXT,
    created_at TEXT NOT NULL
);

-- My own KPI rows on a company's Segments tab (typed in or imported). Always labelled as mine.
CREATE TABLE IF NOT EXISTS custom_kpis (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    isin       TEXT NOT NULL,
    name       TEXT NOT NULL,
    unit       TEXT,
    period_end TEXT NOT NULL,              -- ISO date
    value      REAL,
    note       TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (isin, name, period_end)
);

-- Backtest strategies I save (Phase 3). Every edit is a new version, and every run stores the exact
-- specification, the data date and the engine version, so a result can be reproduced.
CREATE TABLE IF NOT EXISTS strategies (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    kind       TEXT NOT NULL,              -- pead | momentum
    version    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS strategy_versions (
    strategy_id INTEGER NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    spec        TEXT NOT NULL,             -- JSON
    spec_hash   TEXT NOT NULL,
    saved_at    TEXT NOT NULL,
    PRIMARY KEY (strategy_id, version)
);

CREATE TABLE IF NOT EXISTS backtest_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_id    INTEGER REFERENCES strategies(id) ON DELETE SET NULL,
    version        INTEGER,
    name           TEXT,
    kind           TEXT NOT NULL,
    spec           TEXT NOT NULL,          -- JSON, exactly what ran
    spec_hash      TEXT NOT NULL,
    engine_version INTEGER NOT NULL,
    data_as_of     TEXT,
    events_built_at TEXT,
    summary        TEXT,                   -- JSON: headline statistics
    result         TEXT NOT NULL,          -- JSON: the full report
    ran_at         TEXT NOT NULL
);

-- Market Pulse workspaces (Phase 4): named layouts of widgets.
CREATE TABLE IF NOT EXISTS workspaces (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    layout     TEXT NOT NULL,              -- JSON list of {widget, size, config}
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Alerts (Phase 4). A rule watches a stock, a watchlist, a saved screen or the market; it fires when its
-- condition becomes true (or a new item appears), never again while it stays true.
CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL,         -- a rule key from services/alerts.RULES
    scope           TEXT NOT NULL,         -- stock | watchlist | screen | market
    target          TEXT,                  -- ISIN, watchlist id or saved-screen id
    params          TEXT NOT NULL,         -- JSON
    enabled         INTEGER NOT NULL DEFAULT 1,
    notify          INTEGER NOT NULL DEFAULT 1,
    note            TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    last_checked_at TEXT,
    last_data_date  TEXT,
    last_error      TEXT
);

CREATE TABLE IF NOT EXISTS alert_state (
    alert_id   INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    subject    TEXT NOT NULL,              -- an ISIN, or a key such as "matches"
    active     INTEGER NOT NULL,
    value      TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (alert_id, subject)
);

CREATE TABLE IF NOT EXISTS alert_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id    INTEGER REFERENCES alerts(id) ON DELETE SET NULL,
    alert_name  TEXT,
    kind        TEXT,
    isin        TEXT,
    symbol      TEXT,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    evidence    TEXT,                      -- JSON: the values that triggered it, their period and source
    link        TEXT,                      -- an in-app path
    data_date   TEXT,
    fired_at    TEXT NOT NULL,
    read_at     TEXT,
    notify      INTEGER NOT NULL DEFAULT 1,
    notified_at TEXT,
    dedup_key   TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS alert_events_fired ON alert_events (fired_at);

-- ============================================================================ Phase 5: portfolios and journal
-- My portfolios. Amounts are kept as exact decimal text (quantities, prices, charges), never floats.
CREATE TABLE IF NOT EXISTS portfolios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    benchmark   TEXT NOT NULL DEFAULT 'Nifty 50',
    auto_actions INTEGER NOT NULL DEFAULT 1,  -- apply splits, bonuses and dividends from the exchange's records
    position    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- One trade or event. kind: buy | sell | opening (a holding brought in without its trades) | bonus | split | dividend.
CREATE TABLE IF NOT EXISTS portfolio_txns (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    isin         TEXT NOT NULL,             -- current ISIN (a superseded one is mapped on entry)
    asset        TEXT NOT NULL DEFAULT 'equity',   -- equity | equity_fund | other_fund
    kind         TEXT NOT NULL,
    trade_date   TEXT NOT NULL,             -- ISO date
    trade_time   TEXT,
    quantity     TEXT NOT NULL,             -- decimal text; for a split, new shares per old share
    price        TEXT,                      -- per share (NULL: cost not known); for a dividend, the amount received
    charges      TEXT NOT NULL DEFAULT '0', -- every charge on the trade, STT included
    stt          TEXT NOT NULL DEFAULT '0', -- securities transaction tax inside `charges`
    exchange     TEXT,
    broker       TEXT,
    symbol_raw   TEXT,                      -- as written in the imported file
    source       TEXT NOT NULL,             -- manual | import:zerodha | import:groww | import:upstox | import:file | import:contract_note | import:cas
    source_ref   TEXT,                      -- trade or order number from the file
    import_id    INTEGER REFERENCES portfolio_imports(id) ON DELETE SET NULL,
    dedup_key    TEXT NOT NULL,
    note         TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE (portfolio_id, dedup_key)
);
CREATE INDEX IF NOT EXISTS portfolio_txns_pf ON portfolio_txns (portfolio_id, isin, trade_date);

-- Every edit or deletion of a transaction keeps the earlier version here.
CREATE TABLE IF NOT EXISTS portfolio_txn_revisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    txn_id     INTEGER NOT NULL,
    action     TEXT NOT NULL,               -- edit | delete
    old_value  TEXT NOT NULL,               -- JSON
    new_value  TEXT,                        -- JSON
    changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portfolio_imports (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id   INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
    kind           TEXT NOT NULL,           -- zerodha | groww | upstox | file | contract_note | cas
    filename       TEXT,
    file_sha256    TEXT,
    rows_total     INTEGER NOT NULL DEFAULT 0,
    rows_added     INTEGER NOT NULL DEFAULT 0,
    rows_duplicate INTEGER NOT NULL DEFAULT 0,
    rows_rejected  INTEGER NOT NULL DEFAULT 0,
    mapping        TEXT,                    -- JSON: the column mapping used
    note           TEXT,
    created_at     TEXT NOT NULL
);

-- Rows of an imported file that were not taken in, with the reason (quarantine for my own files).
CREATE TABLE IF NOT EXISTS portfolio_import_rejects (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    import_id INTEGER NOT NULL REFERENCES portfolio_imports(id) ON DELETE CASCADE,
    row_no    INTEGER,
    raw       TEXT NOT NULL,                -- JSON of the original row
    reason    TEXT NOT NULL,
    resolved  INTEGER NOT NULL DEFAULT 0
);

-- Trade journal: one planned, open or closed trade with its reasoning and review.
CREATE TABLE IF NOT EXISTS journal_entries (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    isin         TEXT,
    symbol       TEXT,
    portfolio_id INTEGER REFERENCES portfolios(id) ON DELETE SET NULL,
    direction    TEXT NOT NULL DEFAULT 'long',    -- long | short
    status       TEXT NOT NULL DEFAULT 'open',    -- planned | open | closed
    setup        TEXT,
    thesis       TEXT,
    entry_date   TEXT,
    entry_price  TEXT,
    quantity     TEXT,
    stop         TEXT,
    target       TEXT,
    exit_date    TEXT,
    exit_price   TEXT,
    exit_reason  TEXT,
    fees         TEXT,
    review       TEXT,
    grade        TEXT,                            -- my own A-F grade of how I followed the plan
    tags         TEXT,                            -- JSON list
    screenshot   TEXT,                            -- file name under documents/journal/
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

-- Master Tracker: my best ideas in one dense table.
CREATE TABLE IF NOT EXISTS master_tracker (
    isin       TEXT PRIMARY KEY,
    position   INTEGER NOT NULL DEFAULT 0,
    conviction INTEGER,                     -- 1 to 5, mine
    note       TEXT,
    added_at   TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Excel templates: my own formatted workbooks. An export fills the data sheet of one of them and leaves
-- everything else in the workbook as it is. The files live in documents/templates/.
CREATE TABLE IF NOT EXISTS excel_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    filename   TEXT NOT NULL,                -- the name of the file I uploaded
    stored     TEXT NOT NULL UNIQUE,         -- file name under documents/templates/ (never the uploaded name)
    sheet      TEXT NOT NULL,                -- the data sheet that gets filled
    overrides  TEXT NOT NULL DEFAULT '{}',   -- JSON: my corrections {"rows": {row: line item | null}, "kinds": {header row: A | Q}}
    is_default INTEGER NOT NULL DEFAULT 0,
    size       INTEGER NOT NULL,
    sha256     TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- AI assistant (Phase 6): my questions and the checked answers, kept on this Mac so I can read them again.
CREATE TABLE IF NOT EXISTS ai_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind       TEXT NOT NULL,               -- ask | swot
    question   TEXT,
    isin       TEXT,
    payload    TEXT NOT NULL                -- JSON: statements, sources, what was withheld
);
