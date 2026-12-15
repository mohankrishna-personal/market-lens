"""Writing to DuckDB the careful way: idempotent upserts, a revision log, and quarantine.

Rules implemented here:
* loading the same file twice changes nothing;
* a stored non-null value is never silently overwritten: the old and new values are
  written to a *_revisions table first;
* a null is never written over a stored value;
* malformed rows are parked in `quarantine` with the reason, not dropped.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import pandas as pd

from ..db import duck

BAR_FIELDS = ["open", "high", "low", "close", "last", "prev_close", "volume", "turnover", "trades",
              "deliv_qty", "deliv_pct"]
_INT_FIELDS = {"volume", "trades", "deliv_qty"}


@dataclass
class UpsertResult:
    new: int = 0
    changed: int = 0
    filled: int = 0
    unchanged: int = 0
    quarantined: int = 0

    def __iadd__(self, other: UpsertResult) -> UpsertResult:
        self.new += other.new
        self.changed += other.changed
        self.filled += other.filled
        self.unchanged += other.unchanged
        self.quarantined += other.quarantined
        return self

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _clean(value):
    """JSON-safe scalar for the quarantine `raw` column."""
    if value is None or (isinstance(value, float) and value != value):
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    return value


def quarantine_rows(dataset: str, source: str, file: str, bad: pd.DataFrame, key_cols: list[str]) -> int:
    """Park rejected rows. Re-running the same file does not duplicate them."""
    if bad is None or bad.empty:
        return 0
    cur = duck.cursor()
    now = duck.now()
    payload = []
    for record in bad.to_dict("records"):
        reason = str(record.pop("reason", "rejected"))
        clean = {k: _clean(v) for k, v in record.items()}
        row_key = "|".join(str(clean.get(k)) for k in key_cols)
        payload.append((dataset, source, file, row_key, json.dumps(clean, default=str), reason, now))
    cur.executemany(
        "INSERT INTO quarantine (dataset, source, file, row_key, raw, reason, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        payload,
    )
    return len(payload)


def upsert_bars(bars: pd.DataFrame, source: str) -> UpsertResult:
    """Insert new bars; log and apply real changes; fill nulls; ignore identical rows."""
    result = UpsertResult()
    if bars is None or bars.empty:
        return result
    cur = duck.cursor()
    now = duck.now()
    stg = bars.copy()
    for col in BAR_FIELDS:
        stg[col] = pd.to_numeric(stg[col], errors="coerce").astype("float64")
    stg["date"] = pd.to_datetime(stg["date"])
    cur.register("stg_bars_raw", stg)
    select_fields = ", ".join(
        f"CAST(CASE WHEN isnan({c}) THEN NULL ELSE {c} END AS {'BIGINT' if c in _INT_FIELDS else 'DOUBLE'}) AS {c}"
        for c in BAR_FIELDS
    )
    cur.execute(
        f"CREATE OR REPLACE TEMP TABLE stg_bars AS SELECT CAST(isin AS VARCHAR) AS isin, "
        f"CAST(exchange AS VARCHAR) AS exchange, CAST(date AS DATE) AS date, "
        f"CAST(symbol AS VARCHAR) AS symbol, CAST(series AS VARCHAR) AS series, {select_fields} FROM stg_bars_raw"
    )
    cur.unregister("stg_bars_raw")
    total = cur.execute("SELECT count(*) FROM stg_bars").fetchall()[0][0]
    join = "FROM stg_bars s JOIN price_bars p ON p.isin = s.isin AND p.exchange = s.exchange AND p.date = s.date"
    differs = " OR ".join(f"(p.{c} IS NOT NULL AND s.{c} IS NOT NULL AND p.{c} <> s.{c})" for c in BAR_FIELDS)
    fills = " OR ".join(f"(p.{c} IS NULL AND s.{c} IS NOT NULL)" for c in BAR_FIELDS)

    existing = cur.execute(f"SELECT count(*) {join}").fetchall()[0][0]
    result.new = total - existing
    if existing:
        result.changed = cur.execute(f"SELECT count(*) {join} WHERE {differs}").fetchall()[0][0]
        result.filled = cur.execute(f"SELECT count(*) {join} WHERE NOT ({differs}) AND ({fills})").fetchall()[0][0]
        result.unchanged = existing - result.changed - result.filled
        if result.changed:
            for c in BAR_FIELDS:
                cur.execute(
                    f"INSERT INTO price_bar_revisions SELECT p.isin, p.exchange, p.date, '{c}', "
                    f"CAST(p.{c} AS DOUBLE), CAST(s.{c} AS DOUBLE), p.source, ?, ? {join} "
                    f"WHERE p.{c} IS NOT NULL AND s.{c} IS NOT NULL AND p.{c} <> s.{c}",
                    [source, now],
                )
        if result.changed or result.filled:
            sets = ", ".join(f"{c} = COALESCE(s.{c}, p.{c})" for c in BAR_FIELDS)
            cur.execute(
                f"UPDATE price_bars AS p SET {sets}, symbol = s.symbol, series = s.series, "
                f"source = ?, retrieved_at = ? FROM stg_bars s "
                f"WHERE p.isin = s.isin AND p.exchange = s.exchange AND p.date = s.date "
                f"AND (({differs}) OR ({fills}))",
                [source, now],
            )
    if result.new:
        cols = ", ".join(BAR_FIELDS)
        cur.execute(
            f"INSERT INTO price_bars (isin, exchange, date, symbol, series, {cols}, source, retrieved_at, status) "
            f"SELECT s.isin, s.exchange, s.date, s.symbol, s.series, {', '.join('s.' + c for c in BAR_FIELDS)}, "
            f"?, ?, 'reported' FROM stg_bars s WHERE NOT EXISTS (SELECT 1 FROM price_bars p "
            f"WHERE p.isin = s.isin AND p.exchange = s.exchange AND p.date = s.date)",
            [source, now],
        )
    cur.execute(
        "INSERT INTO symbol_history SELECT isin, exchange, symbol, min(date), max(date) FROM stg_bars "
        "GROUP BY ALL ON CONFLICT DO UPDATE SET first_date = least(first_date, excluded.first_date), "
        "last_date = greatest(last_date, excluded.last_date)"
    )
    cur.execute("DROP TABLE stg_bars")
    return result


FACT_KEY = ["isin", "basis", "period_type", "period_end", "line_item", "source"]


def upsert_facts(facts: pd.DataFrame) -> UpsertResult:
    """Fundamentals upsert with the same guarantees as bars (per source)."""
    result = UpsertResult()
    if facts is None or facts.empty:
        return result
    cur = duck.cursor()
    now = duck.now()
    stg = facts.copy()
    stg["period_end"] = pd.to_datetime(stg["period_end"])
    stg["value"] = pd.to_numeric(stg["value"], errors="coerce").astype("float64")
    stg = stg[stg["value"].notna()]
    stg = stg.drop_duplicates(FACT_KEY, keep="last")
    for col in ("source_ref", "filed_at", "filed_at_basis", "months", "fiscal_year", "fiscal_quarter"):
        if col not in stg.columns:
            stg[col] = None
    stg["filed_at"] = pd.to_datetime(stg["filed_at"])
    cur.register("stg_facts_raw", stg)
    cur.execute(
        "CREATE OR REPLACE TEMP TABLE stg_facts AS SELECT CAST(isin AS VARCHAR) isin, CAST(basis AS VARCHAR) basis, "
        "CAST(period_type AS VARCHAR) period_type, CAST(period_end AS DATE) period_end, "
        "CAST(line_item AS VARCHAR) line_item, CAST(source AS VARCHAR) source, "
        "CAST(round(value, 6) AS DECIMAL(28,6)) AS value, CAST(unit AS VARCHAR) unit, "
        "CAST(\"months\" AS INTEGER) AS \"months\", CAST(fiscal_year AS INTEGER) AS fiscal_year, "
        "CAST(fiscal_quarter AS INTEGER) fiscal_quarter, CAST(source_ref AS VARCHAR) source_ref, "
        "CAST(filed_at AS TIMESTAMP) filed_at, CAST(filed_at_basis AS VARCHAR) filed_at_basis, "
        "CAST(status AS VARCHAR) status FROM stg_facts_raw"
    )
    cur.unregister("stg_facts_raw")
    on = " AND ".join(f"f.{k} = s.{k}" for k in FACT_KEY)
    total = cur.execute("SELECT count(*) FROM stg_facts").fetchall()[0][0]
    existing = cur.execute(f"SELECT count(*) FROM stg_facts s JOIN fundamentals f ON {on}").fetchall()[0][0]
    result.new = total - existing
    result.changed = cur.execute(
        f"SELECT count(*) FROM stg_facts s JOIN fundamentals f ON {on} WHERE f.value <> s.value"
    ).fetchall()[0][0]
    result.unchanged = existing - result.changed
    if result.changed:
        cur.execute(
            f"INSERT INTO fundamental_revisions SELECT f.isin, f.basis, f.period_type, f.period_end, f.line_item, "
            f"f.source, f.value, s.value, f.source_ref, s.source_ref, ? FROM stg_facts s JOIN fundamentals f ON {on} "
            f"WHERE f.value <> s.value",
            [now],
        )
        cur.execute(
            f"UPDATE fundamentals AS f SET value = s.value, source_ref = s.source_ref, retrieved_at = ?, "
            f"status = s.status, filed_at = COALESCE(s.filed_at, f.filed_at), "
            f"filed_at_basis = COALESCE(s.filed_at_basis, f.filed_at_basis) "
            f"FROM stg_facts s WHERE {on} AND f.value <> s.value",
            [now],
        )
    if result.new:
        cur.execute(
            f"INSERT INTO fundamentals (isin, basis, period_type, period_end, line_item, source, value, unit, "
            f"currency, \"months\", fiscal_year, fiscal_quarter, source_ref, retrieved_at, filed_at, filed_at_basis, status) "
            f"SELECT s.isin, s.basis, s.period_type, s.period_end, s.line_item, s.source, s.value, s.unit, 'INR', "
            f"s.\"months\", s.fiscal_year, s.fiscal_quarter, s.source_ref, ?, s.filed_at, s.filed_at_basis, s.status "
            f"FROM stg_facts s WHERE NOT EXISTS (SELECT 1 FROM fundamentals f WHERE {on})",
            [now],
        )
    cur.execute("DROP TABLE stg_facts")
    return result


DETAIL_KEY = ["isin", "basis", "period_type", "period_end", "dimension", "member", "source"]


def upsert_details(details: pd.DataFrame) -> UpsertResult:
    """Segment and schedule lines: same guarantees as facts; changes go to fundamental_revisions
    (line_item is written as "<dimension>:<member>")."""
    result = UpsertResult()
    if details is None or details.empty:
        return result
    cur = duck.cursor()
    now = duck.now()
    stg = details.copy()
    stg["period_end"] = pd.to_datetime(stg["period_end"])
    stg["value"] = pd.to_numeric(stg["value"], errors="coerce").astype("float64")
    stg = stg[stg["value"].notna()].drop_duplicates(DETAIL_KEY, keep="last")
    for col in ("source_ref", "filed_at", "filed_at_basis", "months"):
        if col not in stg.columns:
            stg[col] = None
    stg["filed_at"] = pd.to_datetime(stg["filed_at"])
    cur.register("stg_details_raw", stg)
    cur.execute(
        "CREATE OR REPLACE TEMP TABLE stg_details AS SELECT CAST(isin AS VARCHAR) isin, CAST(basis AS VARCHAR) basis, "
        "CAST(period_type AS VARCHAR) period_type, CAST(period_end AS DATE) period_end, CAST(dimension AS VARCHAR) dimension, "
        "CAST(member AS VARCHAR) member, CAST(source AS VARCHAR) source, CAST(round(value, 6) AS DECIMAL(28,6)) AS value, "
        "CAST(unit AS VARCHAR) unit, CAST(\"months\" AS INTEGER) AS \"months\", CAST(source_ref AS VARCHAR) source_ref, "
        "CAST(filed_at AS TIMESTAMP) filed_at, CAST(filed_at_basis AS VARCHAR) filed_at_basis, CAST(status AS VARCHAR) status "
        "FROM stg_details_raw")
    cur.unregister("stg_details_raw")
    on = " AND ".join(f"f.{k} = s.{k}" for k in DETAIL_KEY)
    total = cur.execute("SELECT count(*) FROM stg_details").fetchall()[0][0]
    existing = cur.execute(f"SELECT count(*) FROM stg_details s JOIN fundamental_details f ON {on}").fetchall()[0][0]
    result.new = total - existing
    result.changed = cur.execute(
        f"SELECT count(*) FROM stg_details s JOIN fundamental_details f ON {on} WHERE f.value <> s.value").fetchall()[0][0]
    result.unchanged = existing - result.changed
    if result.changed:
        cur.execute(
            f"INSERT INTO fundamental_revisions SELECT f.isin, f.basis, f.period_type, f.period_end, "
            f"f.dimension || ':' || f.member, f.source, f.value, s.value, f.source_ref, s.source_ref, ? "
            f"FROM stg_details s JOIN fundamental_details f ON {on} WHERE f.value <> s.value", [now])
        cur.execute(
            f"UPDATE fundamental_details AS f SET value = s.value, source_ref = s.source_ref, retrieved_at = ?, "
            f"status = s.status, filed_at = COALESCE(s.filed_at, f.filed_at) FROM stg_details s WHERE {on} AND f.value <> s.value",
            [now])
    if result.new:
        cur.execute(
            f"INSERT INTO fundamental_details (isin, basis, period_type, period_end, dimension, member, source, value, unit, "
            f"currency, \"months\", source_ref, retrieved_at, filed_at, filed_at_basis, status) "
            f"SELECT s.isin, s.basis, s.period_type, s.period_end, s.dimension, s.member, s.source, s.value, s.unit, 'INR', "
            f"s.\"months\", s.source_ref, ?, s.filed_at, s.filed_at_basis, s.status FROM stg_details s "
            f"WHERE NOT EXISTS (SELECT 1 FROM fundamental_details f WHERE {on})", [now])
    cur.execute("DROP TABLE stg_details")
    return result


def upsert_shareholding(rows: list[dict]) -> UpsertResult:
    """Shareholding rows keyed by (isin, period_end, category, source). A changed percentage or
    share count is logged to shareholding_revisions before it replaces the stored one."""
    result = UpsertResult()
    cur = duck.cursor()
    now = duck.now()
    for r in rows:
        key = [r["isin"], r["period_end"], r["category"], r["source"]]
        old = cur.execute("SELECT holders, shares, pct FROM shareholding WHERE isin = ? AND period_end = ? AND category = ? "
                          "AND source = ?", key).fetchall()
        if not old:
            cur.execute(
                "INSERT INTO shareholding (isin, period_end, category, source, holders, shares, pct, source_ref, retrieved_at, "
                "filed_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
                [*key, r.get("holders"), r.get("shares"), r.get("pct"), r.get("source_ref"), now, r.get("filed_at")])
            result.new += 1
            continue
        changed = False
        for field, stored in zip(("holders", "shares", "pct"), old[0], strict=True):
            new = r.get(field)
            if new is None or stored is None:
                continue
            if abs(float(new) - float(stored)) > 1e-9 * max(1.0, abs(float(stored))):
                cur.execute("INSERT INTO shareholding_revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            [*key, field, float(stored), float(new), now])
                changed = True
        fills = any(r.get(f) is not None and stored is None for f, stored in zip(("holders", "shares", "pct"), old[0], strict=True))
        if changed or fills:
            cur.execute(
                "UPDATE shareholding SET holders = COALESCE(?, holders), shares = COALESCE(?, shares), pct = COALESCE(?, pct), "
                "source_ref = COALESCE(?, source_ref), filed_at = COALESCE(?, filed_at), retrieved_at = ? "
                "WHERE isin = ? AND period_end = ? AND category = ? AND source = ?",
                [r.get("holders"), r.get("shares"), r.get("pct"), r.get("source_ref"), r.get("filed_at"), now, *key])
            result.changed += int(changed)
            result.filled += int(fills and not changed)
        else:
            result.unchanged += 1
    return result


def quarantine_one(dataset: str, source: str, file: str, row_key: str, raw: dict, reason: str) -> None:
    """Park one rejected item (a whole filing, say) with its reason. Idempotent."""
    duck.cursor().execute(
        "INSERT INTO quarantine (dataset, source, file, row_key, raw, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT DO NOTHING", [dataset, source, file, row_key, json.dumps(raw, default=str), reason[:500], duck.now()])


def mark_file(source: str, key: str, status: str, rows: int = 0, message: str | None = None) -> None:
    now = duck.now()
    duck.cursor().execute(
        "INSERT INTO ingest_files (source, key, status, rows, message, fetched_at, loaded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET status = excluded.status, "
        "rows = excluded.rows, message = excluded.message, loaded_at = excluded.loaded_at",
        [source, key, status, rows, message, now, now],
    )


def file_status(source: str, key: str) -> str | None:
    return duck.scalar("SELECT status FROM ingest_files WHERE source = ? AND key = ?", [source, key])
