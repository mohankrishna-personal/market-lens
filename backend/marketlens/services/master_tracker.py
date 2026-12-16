"""Master Tracker: my best ideas in one dense table.

Each row combines earnings acceleration (year-on-year growth of the last three quarters), relative strength,
institutional accumulation (change in FII + DII holding), the scorecard, the latest PEAD stage and score,
and my own conviction and note. Every figure is read from data the app already holds; a missing one is None
with the reason.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date

from ..calc.core import num
from ..db import duck, sqlite

log = logging.getLogger("marketlens.master_tracker")

SNAP_COLS = ["symbol", "name", "price", "change_pct", "market_cap", "pe", "rs_rank", "return_3m", "return_1y", "from_52w_high",
             "composite_score", "score_growth", "score_profitability", "score_valuation", "score_health", "red_flags",
             "fii_holding", "fii_change", "dii_holding", "dii_change", "promoter_change", "delivery_1m",
             "sales_growth_qtr_yoy", "profit_growth_qtr_yoy", "basis"]


def _growth(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or prev <= 0:
        return None
    return (cur / prev - 1) * 100


def quarterly_acceleration(isins: list[str]) -> dict[str, dict]:
    """Year-on-year growth of sales and profit for each of the last three quarters (consolidated, else standalone)."""
    if not isins:
        return {}
    rows = duck.rows(
        """SELECT isin, basis, period_end, line_item, value FROM fundamentals_best
           WHERE period_type = 'Q' AND line_item IN ('revenue', 'interest_earned', 'pat') AND isin IN (SELECT unnest(?))
           AND period_end >= current_date - INTERVAL 1100 DAY""", [isins])
    data: dict[str, dict[str, dict[str, dict[date, float | None]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    for r in rows:
        data[r["isin"]][r["basis"]][r["line_item"]][r["period_end"]] = float(r["value"]) if r["value"] is not None else None
    out: dict[str, dict] = {}
    for isin, by_basis in data.items():
        basis = "C" if "C" in by_basis and by_basis["C"].get("pat") else "S"
        items = by_basis.get(basis, {})
        sales = items.get("revenue") or items.get("interest_earned") or {}
        pat = items.get("pat") or {}
        quarters = sorted(set(sales) | set(pat), reverse=True)[:3]

        def yoy(series: dict[date, float | None], q: date) -> float | None:
            prev = next((v for d, v in series.items() if abs((d - date(q.year - 1, q.month, min(q.day, 28))).days) <= 5), None)
            return _growth(series.get(q), prev)

        sales_g = [yoy(sales, q) for q in quarters]
        pat_g = [yoy(pat, q) for q in quarters]

        def accel(g: list[float | None]) -> float | None:
            return g[0] - g[1] if len(g) >= 2 and g[0] is not None and g[1] is not None else None

        def rising(g: list[float | None]) -> bool | None:
            if len(g) < 3 or any(x is None for x in g):
                return None
            return bool(g[0] > g[1] > g[2] and g[0] > 0)  # type: ignore[operator]

        out[isin] = {"basis": basis, "quarters": [q.isoformat() for q in quarters], "sales_yoy": sales_g, "profit_yoy": pat_g,
                     "sales_accel": accel(sales_g), "profit_accel": accel(pat_g),
                     "accelerating": rising(pat_g) if rising(pat_g) is not None else rising(sales_g)}
    return out


def _pead(isins: set[str]) -> dict[str, dict]:
    try:
        from . import pead

        res = pead.scanner("recent", 130)
    except Exception:
        log.exception("PEAD scanner unavailable for the tracker")
        return {}
    return {r["isin"]: {"stage": r.get("stage"), "pead_score": r.get("pead_score"), "sue": r.get("sue"),
                        "sessions_since": r.get("sessions_since"), "event_id": r.get("event_id"), "day0": r.get("day0")}
            for r in res.get("rows", []) if r["isin"] in isins}


def table() -> dict:
    items = sqlite.query("SELECT * FROM master_tracker ORDER BY position, added_at")
    isins = [i["isin"] for i in items]
    from . import snapshot

    snapshot.ensure()
    have = {r["column_name"] for r in duck.rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'screener_snapshot'")}
    cols = [c for c in SNAP_COLS if c in have]
    snap = {}
    if isins:
        sel = ", ".join(f'"{c}"' for c in cols)
        snap = {r["isin"]: r for r in duck.rows(f"SELECT isin, {sel} FROM screener_snapshot WHERE isin IN (SELECT unnest(?))", [isins])}
    acc = quarterly_acceleration(isins)
    pead = _pead(set(isins))
    held: dict[str, list[str]] = defaultdict(list)
    for r in sqlite.query("SELECT DISTINCT t.isin, p.name FROM portfolio_txns t JOIN portfolios p ON p.id = t.portfolio_id "
                          "WHERE t.isin IN (SELECT value FROM json_each(?))", (json.dumps(isins),)):
        held[r["isin"]].append(r["name"])
    rows = []
    for it in items:
        s = snap.get(it["isin"])
        if s is None:
            sec = duck.one("SELECT nse_symbol, bse_code, name FROM securities WHERE isin = ?", [it["isin"]]) or {}
            s = {"symbol": sec.get("nse_symbol") or sec.get("bse_code") or it["isin"], "name": sec.get("name"), "not_in_snapshot": True}
        fii, dii = num(s.get("fii_change")), num(s.get("dii_change"))
        inst = fii + dii if fii is not None and dii is not None else None
        rows.append({
            **s, "isin": it["isin"], "conviction": it["conviction"], "note": it["note"],
            "added_at": it["added_at"], "position": it["position"],
            "institutional_change": inst,
            "acceleration": acc.get(it["isin"]),
            "pead": pead.get(it["isin"]),
            "held_in": held.get(it["isin"], []),
        })
    meta = duck.one("SELECT as_of FROM snapshot_meta") if duck.scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = 'snapshot_meta'") else None
    return {"rows": rows, "as_of": meta["as_of"] if meta else None,
            "notes": {
                "acceleration": "Year-on-year growth of quarterly sales and net profit for the latest three quarters (consolidated, "
                                "else standalone; banks use interest earned). Acceleration = latest growth minus the quarter before, "
                                "in percentage points. 'Accelerating' = each quarter's growth above the one before and positive.",
                "institutional": "Change in FII plus DII holding over the latest quarter's shareholding pattern, percentage points.",
                "pead": "Latest result within 130 sessions, from PEAD Research (stage and PEAD Score).",
            }}


def add(isin: str, note: str | None = None, conviction: int | None = None) -> None:
    now = sqlite.utcnow()
    pos = sqlite.query("SELECT COALESCE(max(position), -1) + 1 AS p FROM master_tracker")[0]["p"]
    sqlite.execute("INSERT OR IGNORE INTO master_tracker (isin, position, conviction, note, added_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                   (isin, pos, conviction, note, now, now))


def update(isin: str, body: dict) -> None:
    if "note" in body:
        sqlite.execute("UPDATE master_tracker SET note = ?, updated_at = ? WHERE isin = ?", ((body["note"] or "")[:2000] or None, sqlite.utcnow(), isin))
    if "conviction" in body:
        c = body["conviction"]
        if c is not None and (not isinstance(c, int) or not 1 <= c <= 5):
            raise ValueError("Conviction is 1 to 5.")
        sqlite.execute("UPDATE master_tracker SET conviction = ?, updated_at = ? WHERE isin = ?", (c, sqlite.utcnow(), isin))


def remove(isin: str) -> None:
    sqlite.execute("DELETE FROM master_tracker WHERE isin = ?", (isin,))


def reorder(isins: list[str]) -> None:
    for pos, isin in enumerate(isins):
        sqlite.execute("UPDATE master_tracker SET position = ? WHERE isin = ?", (pos, isin))


def add_watchlist(wid: int) -> int:
    rows = sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ? ORDER BY position", (wid,))
    before = sqlite.query("SELECT count(*) AS n FROM master_tracker")[0]["n"]
    for r in rows:
        add(r["isin"])
    return sqlite.query("SELECT count(*) AS n FROM master_tracker")[0]["n"] - before
