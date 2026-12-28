"""Load fallback fundamentals + classification from Yahoo Finance (cached per company)."""
from __future__ import annotations

import json
import logging
import time

import pandas as pd

from ..db import duck
from ..providers import yahoo
from . import annual_check, daily, store

log = logging.getLogger("marketlens.yahoo")


def universe_symbols(universe: str, limit: int | None = None) -> list[dict]:
    """Companies to load, largest first."""
    if universe == "all":
        sql = ("SELECT s.isin, s.nse_symbol AS symbol, s.financial_kind FROM securities s "
               "LEFT JOIN (SELECT isin, arg_max(market_cap, date) mc FROM mcap_daily GROUP BY isin) m USING (isin) "
               "WHERE s.nse_symbol IS NOT NULL AND s.status = 'active' AND s.instrument IN ('equity', 'sme') "
               "ORDER BY m.mc DESC NULLS LAST")
        params: list = []
    else:
        sql = ("SELECT s.isin, s.nse_symbol AS symbol, s.financial_kind FROM index_members i JOIN securities s USING (isin) "
               "LEFT JOIN (SELECT isin, arg_max(market_cap, date) mc FROM mcap_daily GROUP BY isin) m USING (isin) "
               "WHERE i.index_name = ? AND s.nse_symbol IS NOT NULL ORDER BY m.mc DESC NULLS LAST")
        params = [universe]
    rows = duck.rows(sql, params)
    return rows[:limit] if limit else rows


def load_cached(isin: str, symbol: str, financial_kind: str | None) -> dict:
    """Parse one cached Yahoo file into the fundamentals table. No network."""
    path = yahoo.cache_file(symbol)
    if not path.exists():
        return {"status": "not cached"}
    raw = json.loads(path.read_text())
    facts, profile, reject = yahoo.parse_raw(raw, isin, is_lender=financial_kind in ("bank", "nbfc"))
    cur = duck.cursor()
    if profile.get("sector") or profile.get("industry"):
        cur.execute(
            "UPDATE securities SET sector = ?, sub_industry = ?, summary = COALESCE(?, summary), website = COALESCE(?, website), "
            "classification_source = CASE WHEN industry IS NOT NULL THEN 'NSE index list + Yahoo Finance' ELSE 'Yahoo Finance' END "
            "WHERE isin = ?",
            [profile.get("sector"), profile.get("industry"), profile.get("summary"), profile.get("website"), isin])
    if reject:
        store.quarantine_rows("fundamentals", "yahoo", path.name,
                              pd.DataFrame([{"symbol": symbol, "isin": isin, "reason": reject}]), ["symbol"])
        store.mark_file("yahoo_fundamentals", isin, "error", 0, reject)
        return {"status": "rejected", "reason": reject}
    # Yearly figures that contradict the company's own quarters are quarantined, not stored.
    facts, held = annual_check.screen(isin, "yahoo", facts)
    res = store.upsert_facts(facts)
    store.mark_file("yahoo_fundamentals", isin, "loaded", len(facts), held)
    return {"status": "loaded", **res.as_dict(), "held_back": held}


def run(universe: str = "Nifty 500", limit: int | None = None, max_age_days: int = 30, state=None,
        network: bool = True) -> dict:
    companies = universe_symbols(universe, limit)
    stats: dict = {"companies": len(companies), "loaded": 0, "fetched": 0, "no_data": 0, "new": 0, "changed": 0,
             "quarantined": 0, "errors": 0}
    if state:
        state.total = len(companies)
    strikes = 0
    for i, c in enumerate(companies):
        if state:
            if state.cancel.is_set():
                break
            state.done = i
            state.progress = c["symbol"]
        try:
            if network:
                path, fetched = yahoo.fetch_to_cache(c["symbol"], max_age_days)
                stats["fetched"] += int(fetched and path is not None)
                if fetched:
                    time.sleep(1.0)
                if path is None:
                    stats["no_data"] += 1
                    continue
            res = load_cached(c["isin"], c["symbol"], c["financial_kind"])
            strikes = 0
        except Exception as exc:
            stats["errors"] += 1
            strikes += 1
            log.warning("yahoo %s: %s", c["symbol"], exc)
            if not network:
                continue
            if strikes >= 5:
                stats["blocked"] = "Yahoo kept refusing requests; stopped early. Run again later to continue."
                break
            time.sleep(20 * strikes)
            continue
        if res["status"] == "loaded":
            stats["loaded"] += 1
            stats["new"] += res["new"]
            stats["changed"] += res["changed"]
            stats["quarantined"] += int(bool(res["held_back"]))
        elif res["status"] == "rejected":
            stats["quarantined"] += 1
    daily.classify_financials()
    return stats
