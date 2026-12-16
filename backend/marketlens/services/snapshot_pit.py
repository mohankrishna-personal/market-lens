"""Screens as of a past date ("point in time").

A past date gets its own screener table, built by the same builder as today's (`snapshot.build_frame`)
with `as_of`: prices up to that session on that day's share basis, only fundamentals whose exchange
filing time is on or before it, the shareholding pattern and pledge published by then, and red-flag
events published by then. A field nothing could be computed for on that date is listed as unavailable,
never filled from today's data. Tables are kept for the last few dates asked for and rebuilt when the
data changes (the daily snapshot's build time is the stamp).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date

import pandas as pd

from ..db import duck
from ..screener.fields import FIELDS
from . import snapshot

log = logging.getLogger("marketlens.snapshot_pit")

PIT_VERSION = 1          # bump when the point-in-time rules change: every kept table is rebuilt
PREFIX = "snap_pit_"
MAX_TABLES = 6
_lock = threading.Lock()

NOTES = [
    "Only figures whose exchange filing time is on or before this date are used. Companies whose figures have no "
    "filing time (the Yahoo fallback, files you imported) have no fundamentals on past dates.",
    "Prices and technical fields use sessions up to this date, on that day's share basis (splits and bonuses after it "
    "are not applied).",
    "Ownership and pledge: the latest pattern published by this date (30 days after the quarter when the filing time "
    "is not recorded). Red flags use the events published by this date.",
    "The universe is every security that traded in the 30 days before this date, including ones that later stopped "
    "trading. Sector and industry are today's classification. The surveillance-list check is not run for past dates.",
]


class PitError(ValueError):
    """A date that cannot be screened; the message is shown as it is."""


def _meta() -> None:
    duck.cursor().execute(
        "CREATE TABLE IF NOT EXISTS snapshot_pit_meta (tbl VARCHAR PRIMARY KEY, as_of DATE, built_at TIMESTAMP, rows BIGINT, "
        "seconds DOUBLE, version INTEGER, data_stamp TIMESTAMP, unavailable VARCHAR)")


def _exists(table: str) -> bool:
    return bool(duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [table]))


def live_as_of() -> date | None:
    return duck.scalar("SELECT as_of FROM snapshot_meta") if _exists("snapshot_meta") else None


def session_on_or_before(day: date) -> date | None:
    """The last trading session on or before `day` (from the NSE bhavcopies loaded)."""
    return duck.scalar("SELECT max(date) FROM price_bars WHERE exchange = 'NSE' AND date <= ?", [day])


def _unavailable(frame: pd.DataFrame) -> list[dict]:
    """Fields with a value for some company today but for no company on this date."""
    live = {}
    if _exists("screener_snapshot"):
        numeric = [k for k, f in FIELDS.items() if f.kind == "number" and f.available]
        counts = duck.one("SELECT " + ", ".join(f'count("{k}") AS "{k}"' for k in numeric) + " FROM screener_snapshot") or {}
        live = {k: v for k, v in counts.items() if v}
    out = []
    for key in live:
        if key not in frame.columns or frame[key].notna().sum() == 0:
            out.append({"key": key, "name": FIELDS[key].name})
    return out


def _prune(keep: str) -> None:
    rows = duck.rows("SELECT tbl FROM snapshot_pit_meta ORDER BY built_at DESC")
    for r in rows[MAX_TABLES:]:
        if r["tbl"] == keep:
            continue
        duck.cursor().execute(f'DROP TABLE IF EXISTS "{r["tbl"]}"')
        duck.cursor().execute("DELETE FROM snapshot_pit_meta WHERE tbl = ?", [r["tbl"]])


def ensure(day: date) -> dict | None:
    """The screener table for `day`. None when `day` is on or after today's snapshot (use the live table)."""
    live = live_as_of()
    if live is not None and day >= live:
        return None
    session = session_on_or_before(day)
    if session is None:
        first = duck.scalar("SELECT min(date) FROM price_bars WHERE exchange = 'NSE'")
        raise PitError(f"No NSE prices are loaded for that date. Prices start on {first:%d %b %Y}." if first else
                       "No NSE prices are loaded yet.")
    table = f"{PREFIX}{session:%Y%m%d}"
    stamp = duck.scalar("SELECT built_at FROM snapshot_meta") if _exists("snapshot_meta") else None
    with _lock:
        _meta()
        meta = duck.one("SELECT * FROM snapshot_pit_meta WHERE tbl = ?", [table])
        fresh = (meta is not None and meta["version"] == PIT_VERSION and meta["data_stamp"] == stamp and _exists(table))
        if not fresh:
            started = time.time()
            frame, latest = snapshot.build_frame(as_of=session)
            if frame.empty or latest is None:
                raise PitError(f"Nothing traded in the 30 days before {session:%d %b %Y}, so there is nothing to screen.")
            rows = snapshot.write_table(frame, table)
            missing = _unavailable(frame)
            seconds = round(time.time() - started, 1)
            duck.cursor().execute("INSERT OR REPLACE INTO snapshot_pit_meta VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                  [table, latest, duck.now(), rows, seconds, PIT_VERSION, stamp,
                                   ",".join(m["key"] for m in missing)])
            _prune(table)
            log.info("point-in-time screener table %s: %d rows in %.1fs", table, rows, seconds)
            meta = duck.one("SELECT * FROM snapshot_pit_meta WHERE tbl = ?", [table])
        if meta is None:
            raise PitError("The table for that date could not be built.")
    keys = [k for k in (meta["unavailable"] or "").split(",") if k in FIELDS]
    return {"table": table, "requested": day.isoformat(), "as_of": meta["as_of"].isoformat(), "rows": meta["rows"],
            "built_at": meta["built_at"].isoformat() + "Z", "seconds": meta["seconds"],
            "unavailable": [{"key": k, "name": FIELDS[k].name} for k in keys], "notes": NOTES}
