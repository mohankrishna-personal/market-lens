"""DuckDB access. One process-wide connection; each thread works through its own cursor."""
from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from .. import config

_SCHEMA = Path(__file__).with_name("schema_duck.sql")
_lock = threading.Lock()
_conn: duckdb.DuckDBPyConnection | None = None
_local = threading.local()

# Higher wins when two sources report the same fact.
SOURCE_PRIORITY = {
    "nse_xbrl": 100,
    "bse_xbrl": 95,
    "nse_results": 90,            # the exchange's results viewer, for years that have no XBRL file
    "import:screener": 80,
    "import:file": 75,
    "yahoo": 50,
}

# Views are (re)created on every start so they always match the code.
VIEWS = """
-- One source per statement per period: the highest-priority source that reports any line of a
-- statement (P&L, balance sheet or cash flow) supplies that whole statement for the period. Lines
-- from two sources are never blended inside one statement (their definitions differ), but a period
-- can take its P&L from the exchange and its balance sheet from my import.
CREATE OR REPLACE VIEW fundamentals_best AS
WITH ranked AS (
    SELECT f.*, COALESCE(p.priority, 0) AS source_rank, COALESCE(s.statement, 'pl') AS statement_key
    FROM fundamentals f LEFT JOIN source_priority p USING (source) LEFT JOIN line_item_statement s USING (line_item)
    WHERE f.status <> 'demo'
), best AS (
    SELECT isin, basis, period_type, period_end, statement_key, max(source_rank) AS top_rank
    FROM ranked GROUP BY ALL
)
SELECT r.* EXCLUDE (source_rank, statement_key, rn) FROM (
    SELECT r.*, row_number() OVER (PARTITION BY r.isin, r.basis, r.period_type, r.period_end, r.line_item
                                   ORDER BY r.retrieved_at DESC) AS rn
    FROM ranked r JOIN best b
      ON r.isin = b.isin AND r.basis = b.basis AND r.period_type = b.period_type AND r.period_end = b.period_end
     AND r.statement_key = b.statement_key AND r.source_rank = b.top_rank
) r WHERE rn = 1;

-- Backward-adjusted bars: every bar before an ex-date is scaled by the cumulative factor
-- of all later splits/bonuses. Stored bars stay untouched.
CREATE OR REPLACE VIEW price_bars_adj AS
SELECT p.isin, p.exchange, p.date, p.symbol, p.series,
       p.open * COALESCE(a.cum_factor, 1) AS open,
       p.high * COALESCE(a.cum_factor, 1) AS high,
       p.low * COALESCE(a.cum_factor, 1) AS low,
       p.close * COALESCE(a.cum_factor, 1) AS close,
       p.prev_close * COALESCE(a.cum_factor, 1) AS prev_close,
       CAST(p.volume / COALESCE(a.cum_factor, 1) AS BIGINT) AS volume,
       p.turnover, p.trades,
       CAST(p.deliv_qty / COALESCE(a.cum_factor, 1) AS BIGINT) AS deliv_qty,
       p.deliv_pct,
       COALESCE(a.cum_factor, 1) AS adj_factor,
       p.close AS close_unadjusted, p.source, p.retrieved_at
FROM price_bars p
ASOF LEFT JOIN adjustment_factors a
  ON p.isin = a.isin AND p.date < a.ex_date;
"""


# Additive changes for databases created by an earlier build.
MIGRATIONS = [
    "ALTER TABLE securities ADD COLUMN IF NOT EXISTS sector VARCHAR",
    "ALTER TABLE securities ADD COLUMN IF NOT EXISTS summary VARCHAR",
    "ALTER TABLE securities ADD COLUMN IF NOT EXISTS website VARCHAR",
    "ALTER TABLE promoter_pledge ADD COLUMN IF NOT EXISTS demat_pledged_shares DOUBLE",
    "ALTER TABLE promoter_pledge ADD COLUMN IF NOT EXISTS demat_pledged_pct DOUBLE",
    "ALTER TABLE pead_events ADD COLUMN IF NOT EXISTS price_breaks VARCHAR",
    "ALTER TABLE corporate_actions ADD COLUMN IF NOT EXISTS adj_ex_date DATE",
    "ALTER TABLE corporate_actions ADD COLUMN IF NOT EXISTS adj_note VARCHAR",
    "ALTER TABLE mf_nav ADD COLUMN IF NOT EXISTS category VARCHAR",
]


def connect(path: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Open (once) and return the shared connection, creating the schema if needed."""
    global _conn
    with _lock:
        if _conn is None:
            config.ensure_dirs()
            target = str(path or config.duckdb_path())
            _conn = duckdb.connect(target)
            _conn.execute("SET TimeZone = 'Asia/Kolkata'")
            _conn.execute(_SCHEMA.read_text())
            for statement in MIGRATIONS:
                _conn.execute(statement)
            _conn.executemany(
                "INSERT OR REPLACE INTO source_priority VALUES (?, ?)", list(SOURCE_PRIORITY.items())
            )
            from ..calc.catalogue import LINE_ITEMS

            _conn.execute("CREATE TABLE IF NOT EXISTS line_item_statement (line_item VARCHAR PRIMARY KEY, statement VARCHAR)")
            _conn.executemany("INSERT OR REPLACE INTO line_item_statement VALUES (?, ?)",
                              [(key, spec[1]) for key, spec in LINE_ITEMS.items()])
            _conn.execute(VIEWS)
        return _conn


def cursor() -> duckdb.DuckDBPyConnection:
    """A cursor bound to the calling thread (DuckDB cursors are not thread-safe)."""
    cur = getattr(_local, "cur", None)
    owner = getattr(_local, "owner", None)
    conn = connect()
    if cur is None or owner is not conn:
        cur = conn.cursor()
        cur.execute("SET TimeZone = 'Asia/Kolkata'")
        _local.cur = cur
        _local.owner = conn
    return cur


def close() -> None:
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.execute("CHECKPOINT")
            except duckdb.Error:
                pass
            _conn.close()
            _conn = None


def now() -> datetime:
    """Naive UTC timestamp used for retrieved_at / revised_at columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def rows(sql: str, params: list | tuple | None = None) -> list[dict]:
    cur = cursor()
    cur.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def one(sql: str, params: list | tuple | None = None) -> dict | None:
    result = rows(sql, params)
    return result[0] if result else None


def scalar(sql: str, params: list | tuple | None = None):
    cur = cursor()
    cur.execute(sql, params or [])
    result = cur.fetchall()          # always drain: DuckDB refuses new work on a half-read result
    return result[0][0] if result else None
