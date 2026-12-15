"""SQLite access for app data (watchlists, saved screens, settings...)."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import config

_SCHEMA = Path(__file__).with_name("schema_sqlite.sql")
_local = threading.local()
_init_lock = threading.Lock()
_initialised: set[str] = set()

# A small starter list; fully editable in Settings. Brand -> NSE symbol.
DEFAULT_BRANDS = {
    "Dove": "HINDUNILVR", "Surf Excel": "HINDUNILVR", "Lux": "HINDUNILVR", "Maggi": "NESTLEIND",
    "Nescafe": "NESTLEIND", "Jio": "RELIANCE", "Amul": None, "Fevicol": "PIDILITIND",
    "Asian Paints": "ASIANPAINT", "Tanishq": "TITAN", "Fastrack": "TITAN", "Zomato": "ETERNAL",
    "Blinkit": "ETERNAL", "Nykaa": "NYKAA", "Paytm": "PAYTM", "Dmart": "DMART", "Parle": None,
    "Royal Enfield": "EICHERMOT", "Activa": None, "Pulsar": "BAJAJ-AUTO", "Thums Up": None,
    "Lifebuoy": "HINDUNILVR", "Colgate": "COLPAL", "Dettol": None, "Havells": "HAVELLS",
    "Lloyd": "HAVELLS", "Britannia": "BRITANNIA", "Good Day": "BRITANNIA", "Parachute": "MARICO",
    "Saffola": "MARICO", "Dabur": "DABUR", "Real": "DABUR", "Aashirvaad": "ITC", "Classic": "ITC",
    "Sunfeast": "ITC", "Westside": "TRENT", "Zudio": "TRENT", "Tata Salt": "TATACONSUM",
    "Tetley": "TATACONSUM", "Starbucks India": "TATACONSUM", "Jockey": "PAGEIND", "KFC India": "DEVYANI",
    "Dominos India": "JUBLFOOD", "Burger King India": "RBA", "PolicyBazaar": "POLICYBZR",
    "Naukri": "NAUKRI", "MakeMyTrip": None, "Swiggy": "SWIGGY", "Lenskart": "LENSKART",
}


def utcnow() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def conn() -> sqlite3.Connection:
    path = str(config.sqlite_path())
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != path:
        config.ensure_dirs()
        c = sqlite3.connect(path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        _local.conn = c
        _local.path = path
    with _init_lock:
        if path not in _initialised:
            c.executescript(_SCHEMA.read_text())
            c.commit()
            _initialised.add(path)
    return c


def reset_for_tests() -> None:
    _initialised.clear()
    if getattr(_local, "conn", None) is not None:
        _local.conn.close()
        _local.conn = None


def query(sql: str, params: tuple | list = ()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, params).fetchall()]


def execute(sql: str, params: tuple | list = ()) -> int:
    c = conn()
    cur = c.execute(sql, params)
    c.commit()
    return cur.lastrowid or 0


def get_setting(key: str, default: Any = None) -> Any:
    row = conn().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_setting(key: str, value: Any) -> None:
    execute(
        "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value), utcnow()),
    )


def all_settings() -> dict[str, Any]:
    return {r["key"]: json.loads(r["value"]) for r in query("SELECT key, value FROM settings")}
