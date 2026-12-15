"""Search: stocks by name, symbol, ISIN or brand; plus pages and screens. Feeds the ⌘K palette."""
from __future__ import annotations

import re
import threading

from ..db import duck, sqlite
from ..screener import presets

PAGES = [
    ("Dashboard", "/"), ("Market Pulse", "/pulse"), ("Screener", "/screener"), ("Valuation Lab", "/valuation"),
    ("PEAD Research", "/pead"), ("Technicals", "/technicals"), ("Sectors", "/sectors"), ("Compare companies", "/compare"),
    ("Watchlists & Master Tracker", "/watchlists"), ("Portfolio", "/portfolio"), ("Journal", "/journal"),
    ("Backtests", "/backtests"), ("News & Filings", "/news"), ("Documents & AI", "/documents"),
    ("Alerts", "/alerts"), ("Data Management", "/data"), ("Settings", "/settings"), ("Formula catalogue", "/formulas"),
]

_lock = threading.Lock()
_cache: dict = {"stamp": None, "rows": []}


def _index() -> list[dict]:
    stamp = duck.scalar("SELECT max(retrieved_at) FROM securities"), duck.scalar("SELECT count(*) FROM securities")
    with _lock:
        if _cache["stamp"] == stamp and _cache["rows"]:
            return _cache["rows"]
    has_snapshot = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    mcap_join = ("LEFT JOIN (SELECT isin, market_cap, price FROM screener_snapshot) m USING (isin)" if has_snapshot else
                 "LEFT JOIN (SELECT NULL::VARCHAR isin, NULL::DOUBLE market_cap, NULL::DOUBLE price) m USING (isin)")
    rows = duck.rows(
        f"SELECT s.isin, s.nse_symbol, s.bse_code, s.bse_symbol, s.name, s.status, s.instrument, "
        f"COALESCE(s.sub_industry, s.industry) AS industry, m.market_cap, m.price FROM securities s {mcap_join}")
    for r in rows:
        r["_name"] = (r["name"] or "").lower()
        r["_sym"] = (r["nse_symbol"] or r["bse_symbol"] or "").lower()
        r["_bsym"] = (r["bse_symbol"] or "").lower()
        r["_words"] = re.findall(r"[a-z0-9]+", r["_name"])
    with _lock:
        _cache.update(stamp=stamp, rows=rows)
    return rows


def invalidate() -> None:
    with _lock:
        _cache["stamp"] = None


def securities(q: str, limit: int = 12) -> list[dict]:
    needle = q.strip().lower()
    if not needle:
        return []
    brand_isins = {r["isin"]: r["brand"] for r in sqlite.query(
        "SELECT brand, isin FROM brands WHERE lower(brand) LIKE ? LIMIT 20", (needle + "%",))}
    alias = duck.scalar("SELECT isin FROM isin_aliases WHERE lower(old_isin) = ?", [needle])
    scored: list[tuple[float, dict]] = []
    for r in _index():
        score = 0.0
        if r["_sym"] == needle or r["_bsym"] == needle:
            score = 100
        elif r["isin"].lower() == needle or r["isin"] == alias or (r["bse_code"] or "") == needle:
            score = 95
        elif r["isin"] in brand_isins:
            score = 85
        elif r["_sym"].startswith(needle):
            score = 80 - min(len(r["_sym"]) - len(needle), 15)
        elif r["_name"].startswith(needle):
            score = 70
        elif any(w.startswith(needle) for w in r["_words"]):
            score = 55
        elif len(needle) >= 3 and needle in r["_name"]:
            score = 40
        elif len(needle) >= 4 and r["isin"].lower().startswith(needle):
            score = 35
        elif " " in needle and all(any(w.startswith(part) for w in r["_words"]) for part in needle.split()):
            score = 50
        if score:
            if r["status"] != "active":
                score -= 20
            cap = r["market_cap"] or 0
            scored.append((score + min(cap, 2_000_000) / 2_000_000 * 9, r))
    scored.sort(key=lambda x: -x[0])
    return [{
        "isin": r["isin"], "symbol": r["nse_symbol"] or r["bse_symbol"] or r["bse_code"], "name": r["name"],
        "exchange": "NSE" if r["nse_symbol"] else "BSE", "bse_code": r["bse_code"], "industry": r["industry"],
        "market_cap": r["market_cap"], "price": r["price"], "status": r["status"], "instrument": r["instrument"],
        "brand": brand_isins.get(r["isin"]),
    } for _, r in scored[:limit]]


def everything(q: str) -> dict:
    needle = q.strip().lower()
    pages = [{"title": t, "path": p} for t, p in PAGES if needle and needle in t.lower()][:6]
    screens = [{"id": s["id"], "name": s["name"], "kind": "saved"} for s in sqlite.query(
        "SELECT id, name FROM saved_screens WHERE lower(name) LIKE ? ORDER BY name LIMIT 6", (f"%{needle}%",))] if needle else []
    screens += [{"id": p["id"], "name": p["name"], "kind": "preset", "category": p["category"]}
                for p in presets.all_presets() if needle and needle in p["name"].lower()][:6]
    return {"securities": securities(q), "pages": pages, "screens": screens}
