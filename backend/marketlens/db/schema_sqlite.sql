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
