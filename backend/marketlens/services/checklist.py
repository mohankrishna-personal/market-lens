"""The four-point checklist over every NSE ordinary share that traded in the latest session."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..calc import checklist as C
from ..calc.ratios import num
from ..db import duck
from . import pead as pead_service
from . import sector_stages
from .sectors import _have_snapshot
from .technicals import SCAN_LIQUID_CR, SCAN_SERIES

BENCHMARKS = ("Nifty 50", "Nifty 500")
CALENDAR_DAYS = 440                    # covers 252 sessions and the 200-session average
FILL = 5                               # a stock that skipped a session carries its last close, as in the screener
INDUSTRY_PERIOD = "3m"


def _groups() -> dict[str, dict]:
    """isin -> its group's stage and return against the Nifty 500: the narrower industry when it is large enough, else the sector."""
    out: dict[str, dict] = {}
    for level in ("sector", "industry"):               # the narrower one is read last and wins
        table = sector_stages.table(level, "equal", INDUSTRY_PERIOD)
        for g in table.get("groups", []):
            for m in g["members"]:
                out[m["isin"]] = {"level": level, "name": g["name"], "stage": g["stage"], "vs_benchmark": g["vs_benchmark"]}
    return out


def _mean(frame: pd.DataFrame, least: int) -> pd.Series:
    return frame.mean().where(frame.notna().sum() >= least)


def table(window: int = C.DEFAULT_RS_WINDOW, benchmark: str = "Nifty 50", min_volume: float = 1.0,
          watchlist_isins: set[str] | None = None) -> dict:
    if window not in C.RS_WINDOWS or benchmark not in BENCHMARKS:
        raise ValueError("Unknown window or index.")
    params = {"window": window, "benchmark": benchmark, "min_volume": min_volume, "liquid_cr": SCAN_LIQUID_CR}
    day = duck.scalar("SELECT max(date) FROM price_bars WHERE exchange = 'NSE'")
    if day is None:
        return {"available": False, "reason": "No NSE prices are loaded yet. Run the daily update in Data Management.", "params": params}
    if watchlist_isins is not None and not watchlist_isins:
        return {"available": False, "reason": "This watchlist is empty.", "params": params}
    who = duck.rows(
        "SELECT p.isin, s.nse_symbol AS symbol, s.name, p.close, p.series FROM price_bars p JOIN securities s USING (isin) "
        "WHERE p.exchange = 'NSE' AND p.date = ? AND s.instrument = 'equity' AND p.close > 0 AND p.series IN (SELECT unnest(?))",
        [day, list(SCAN_SERIES)])
    if watchlist_isins is not None:
        who = [w for w in who if w["isin"] in watchlist_isins]
    if not who:
        return {"available": False, "reason": "None of these stocks traded on NSE in the latest session.", "params": params}
    isins = [w["isin"] for w in who]
    bars = duck.cursor().execute(
        "SELECT isin, date, close, volume, turnover FROM price_bars_adj WHERE exchange = 'NSE' AND close > 0 AND isin IN (SELECT unnest(?)) "
        f"AND date >= CAST(? AS DATE) - INTERVAL {CALENDAR_DAYS} DAY AND date <= ?", [isins, day, day]).df()
    # The market's own sessions, so that "55 sessions ago" is the same day for every stock and for the index.
    sessions = pd.DatetimeIndex([r["date"] for r in duck.rows(
        f"SELECT DISTINCT date FROM price_bars WHERE exchange = 'NSE' AND date >= CAST(? AS DATE) - INTERVAL {CALENDAR_DAYS} DAY ORDER BY date", [day])])

    def wide(col: str) -> pd.DataFrame:
        return bars.pivot(index="date", columns="isin", values=col).reindex(sessions)

    close, vol = wide("close").ffill(limit=FILL), wide("volume")
    average = _mean(close.tail(C.AVERAGE_SESSIONS), C.AVERAGE_SESSIONS)
    recent = _mean(vol.tail(C.VOLUME_RECENT), C.VOLUME_RECENT - 2)
    base = _mean(vol.iloc[-(C.VOLUME_RECENT + C.VOLUME_BASE):-C.VOLUME_RECENT], C.VOLUME_BASE - 10)
    traded = wide("turnover").tail(21).mean() / 1e7
    index = pd.Series({pd.Timestamp(r["date"]): r["close"] for r in duck.rows(
        "SELECT date, close FROM index_bars WHERE index_name = ? AND close > 0", [benchmark])}, dtype=float).reindex(sessions)
    enough = len(sessions) > window
    then = close.iloc[-1 - window] if enough else pd.Series(np.nan, index=close.columns)
    index_now, index_then = num(index.iloc[-1]), num(index.iloc[-1 - window]) if enough else None

    def first_day(n: int) -> pd.Timestamp:
        return sessions[max(0, len(sessions) - n)]

    breaks = {i: max(pd.Timestamp(b["date"]) for b in found) for i, found in pead_service.price_breaks(isins).items()}
    groups = _groups() if _have_snapshot() else {}
    rows = []
    for w in who:
        i = w["isin"]
        broke = breaks.get(i)
        g = groups.get(i)
        checks = {
            "trend": C.trend(num(w["close"]), num(average.get(i))),
            "volume": C.volume(num(recent.get(i)), num(base.get(i)), min_volume),
            "strength": C.strength(num(w["close"]), num(then.get(i)), index_now, index_then, window),
            "industry": C.industry(g["stage"], g["vs_benchmark"]) if g else
            {"passed": None, "value": None, "reason": "Not in a classified industry (about 750 companies are)"},
        }
        for key, n in (("trend", C.AVERAGE_SESSIONS), ("strength", window)):
            # A break on the first session of the window has no earlier close inside it for the average, but it does for a return.
            if broke is not None and (broke > first_day(n) if key == "trend" else broke >= first_day(n)):
                checks[key] = {"passed": None, "value": None,
                               "reason": f"A demerger or similar event on {broke:%d %b %Y} makes earlier prices not comparable"}
        tv = num(traded.get(i))
        rows.append({"isin": i, "symbol": w["symbol"] or i, "name": w["name"], "close": w["close"], "traded_value_cr": tv,
                     "liquid": tv is not None and tv >= SCAN_LIQUID_CR, "group": g, **C.tally(checks), "checks": checks})
    rows.sort(key=lambda r: (-r["passed"], -(r["checks"]["strength"]["value"] if r["checks"]["strength"]["value"] is not None else -1e9)))
    return {
        "available": True, "as_of": day.isoformat(), "params": params, "rows": rows,
        "note": "The checks describe what prices and volume have done. Passing all four is not a forecast or a recommendation. A check that "
                "cannot be worked out shows a dash and is not counted as passed. Stocks that trade only on BSE are not included.",
        "source": f"NSE end-of-day prices and volume, adjusted for splits and bonuses; {benchmark} and Nifty 500 as published by NSE; "
                  "industry names from NSE and Yahoo Finance",
    }
