"""Technicals page: one stock's support and resistance levels, gaps, moving-average crossovers and
breakouts; a scan of the latest NSE session; and my own saved indicators.

Everything is calculated from the split/bonus-adjusted daily bars already stored (view
`price_bars_adj`) with the maths in `calc/technicals.py`. A session that is a corporate-action
price break (decision 53: an adjusted move of 25% or more next to a corporate action or an ISIN
change) is never reported as a gap or a breakout; it is listed as a data break instead.
"""
from __future__ import annotations

import time
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from ..calc import technicals as T
from ..calc.core import metric, num
from ..db import duck, sqlite
from . import pead as pead_service
from .company import primary_exchange

FRESHNESS = "end-of-day"

LOOKBACKS: dict[str, int | None] = {"1y": 252, "2y": 504, "5y": 1260, "all": None}
DEFAULT_LOOKBACK = "2y"
PIVOT_WINDOW = 5                 # sessions either side of a swing high or low
LEVEL_TOLERANCE_ATR = 0.5        # swing points within this many ATRs (as % of price) form one level
LEVEL_MIN_TOUCHES = 2
LEVELS_EACH_SIDE = 6             # nearest levels above and below the latest close that are returned
GAP_MIN_PCT = 1.0                # smallest gap (open vs previous close) that is listed
VOLUME_WINDOW = 20
HALT_DAYS = 7                    # a longer pause since the previous traded session is called out
BREAKOUT_WINDOWS = (20, 55, 252)
HOLD_SESSIONS = (5, 10)
SCAN_VOLUME_MULTIPLE = 1.5       # "on volume" in the market scan
SCAN_CROSS_SESSIONS = 5
SCAN_LIQUID_CR = 1.0             # average daily traded value over 21 sessions, Rs crore
RSI_OVERBOUGHT, RSI_OVERSOLD = 70.0, 30.0
SCAN_SERIES = ("EQ", "BE", "BZ")

CROSS_PAIRS: list[dict[str, Any]] = [
    {"key": "50_200", "fast": 50, "slow": 200, "name": "50-day and 200-day averages",
     "up": "Golden cross: the 50-day average moved above the 200-day", "down": "Death cross: the 50-day average moved below the 200-day"},
    {"key": "20_50", "fast": 20, "slow": 50, "name": "20-day and 50-day averages",
     "up": "The 20-day average moved above the 50-day", "down": "The 20-day average moved below the 50-day"},
    {"key": "price_200", "fast": None, "slow": 200, "name": "Price and 200-day average",
     "up": "The close moved above the 200-day average", "down": "The close moved below the 200-day average"},
]


def _iso(d) -> str | None:
    if d is None or (isinstance(d, float) and np.isnan(d)):
        return None
    if isinstance(d, pd.Timestamp):
        return d.strftime("%Y-%m-%d")
    return d.isoformat() if isinstance(d, date) else str(d)[:10]


def _series(values, digits: int = 4) -> list:
    """NaN/Infinity -> None, numpy scalars -> rounded Python floats (JSON-safe)."""
    out: list = []
    for v in values:
        f = num(v)
        out.append(None if f is None else round(f, digits))
    return out


def _r(v, digits: int = 4) -> float | None:
    f = num(v)
    return None if f is None else round(f, digits)


def _load_bars(isin: str, exchange: str, adjusted: bool = True, positive_only: bool = True) -> pd.DataFrame:
    table = "price_bars_adj" if adjusted else "price_bars"
    factor = "adj_factor" if adjusted else "1.0 AS adj_factor"
    df = duck.cursor().execute(
        f"SELECT date, open, high, low, close, volume, {factor} FROM {table} WHERE isin = ? AND exchange = ? "
        f"{'AND close > 0 ' if positive_only else ''}ORDER BY date", [isin, exchange]).df()
    for col in ("open", "high", "low", "close", "volume", "adj_factor"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


# ============================================================================ data breaks

def _break_note(move_pct: float, kind: str, actions: str | None) -> str:
    why = ("an adjustment recorded that day does not match the traded prices" if kind == "factor"
           else "the prices are not adjusted for this corporate action")
    return f"The adjusted price moved {move_pct:+.0f}% in one session ({why}): {actions or 'corporate action'}."


def data_breaks(isin: str, exchange: str, df: pd.DataFrame) -> list[dict]:
    """Sessions that are corporate-action price breaks, by decision 53's rule. NSE bars use the PEAD
    engine's own detector; a BSE-only stock gets the same rule applied to its BSE bars."""
    if exchange == "NSE":
        found = pead_service.price_breaks([isin]).get(isin, [])
        return [{"date": b["date"], "move_pct": (b["adj_ret"] or 0) * 100, "kind": b["kind"], "actions": b["actions"],
                 "note": _break_note((b["adj_ret"] or 0) * 100, b["kind"], b["actions"])} for b in found]
    events = duck.rows(
        """SELECT ex_date AS d, purpose_raw AS what FROM corporate_actions
           WHERE isin = ? AND action_type <> 'dividend' AND upper(purpose_raw) NOT LIKE '%GENERAL MEETING%'
           UNION ALL SELECT changed_on, 'ISIN changed from ' || old_isin FROM isin_aliases WHERE isin = ?""", [isin, isin])
    if not events or len(df) < 2:
        return []
    ret = df["close"].pct_change(fill_method=None)
    out = []
    for i in np.flatnonzero((ret.abs() >= pead_service.BREAK_MOVE).to_numpy()):
        d = df["date"].iloc[i]
        near = sorted({e["what"] for e in events if e["d"] is not None and abs((d - e["d"]).days) <= 3})
        if near:
            move = float(ret.iloc[i]) * 100
            out.append({"date": d, "move_pct": move, "kind": "unadjusted", "actions": "; ".join(near),
                        "note": _break_note(move, "unadjusted", "; ".join(near))})
    return out


# ============================================================================ one stock

def _security(isin: str) -> dict:
    return duck.one("SELECT isin, name, nse_symbol, bse_code, bse_symbol, instrument, status FROM securities WHERE isin = ?", [isin]) or {}


def analysis(isin: str, lookback: str = DEFAULT_LOOKBACK, min_gap: float = GAP_MIN_PCT) -> dict:
    """Everything the per-stock view shows. Indicators use the whole loaded history; the event tables
    cover the last `lookback` sessions."""
    lookback = lookback if lookback in LOOKBACKS else DEFAULT_LOOKBACK
    sec = _security(isin)
    base = {"isin": isin, "name": sec.get("name"), "symbol": sec.get("nse_symbol") or sec.get("bse_symbol") or sec.get("bse_code") or isin,
            "freshness": FRESHNESS, "lookback": lookback, "lookbacks": list(LOOKBACKS)}
    exchange = primary_exchange(isin)
    if exchange is None:
        return {**base, "available": False, "reason": "No price bars are loaded for this security."}
    df = _load_bars(isin, exchange)
    n = len(df)
    if n == 0:
        return {**base, "available": False, "reason": f"No {exchange} price bars are loaded for this security."}
    dates = list(df["date"])
    o, h, lo, c, v = df["open"], df["high"], df["low"], df["close"], df["volume"]
    as_of = dates[-1]
    last = float(c.iloc[-1])
    source = f"{exchange} bhavcopy archives (end-of-day), adjusted for splits and bonuses"
    status = "adjusted" if bool((df["adj_factor"] != 1).any()) else "reported"
    span = LOOKBACKS[lookback]
    w0 = 0 if span is None else max(0, n - span)

    def env(formula_id: str, value, unit: str, inputs: dict | None = None, reason: str | None = None, period: str | None = None) -> dict:
        return metric(formula_id, value, unit, inputs or {}, reason, period=period or as_of.isoformat(), source=source,
                      status=status, calculated_on=date.today().isoformat()).to_dict()

    breaks = data_breaks(isin, exchange, df)
    index_of = {d: i for i, d in enumerate(dates)}
    break_idx = sorted(index_of[b["date"]] for b in breaks if b["date"] in index_of)
    break_set = set(break_idx)

    def spans(i: int, window: int) -> bool:
        """True when a data break lies in the `window` sessions that end at session i."""
        return any(i - window < b <= i for b in break_idx)

    def break_after(i: int, until: int | None = None) -> int | None:
        """The first data break after session i (up to session `until`), or None."""
        return next((b for b in break_idx if b > i and (until is None or b <= until)), None)

    def since(i: int) -> float | None:
        """Return from the close of session i to the latest close; None across a data break."""
        if i >= n - 1 or c.iloc[i] <= 0 or break_after(i) is not None:
            return None
        return (last / float(c.iloc[i]) - 1) * 100

    def since_reason(i: int) -> str | None:
        b = break_after(i)
        if i >= n - 1:
            return "This is the latest session."
        return None if b is None else f"A data break on {dates[b]:%d %b %Y} lies between this day and the latest session."

    vol_mult = T.volume_multiple(v, VOLUME_WINDOW)
    atr_series = T.atr(h, lo, c)
    atr_pct_series = T.atr_pct(h, lo, c)
    atr_last, atr_pct_last = num(atr_series.iloc[-1]), num(atr_pct_series.iloc[-1])
    short = f"only {n} session{'s are' if n != 1 else ' is'} loaded"

    # ---- current state
    smas = {k: T.sma(c, k) for k in (20, 50, 100, 200)}
    averages = []
    for k, s in smas.items():
        value = num(s.iloc[-1])
        why = None if value is not None else f"needs {k} sessions; {short}"
        averages.append({
            "n": k, "sma": env("sma", value, "INR", {"sessions": k}, why),
            "distance": env("dist_ma", None if value is None else (last / value - 1) * 100, "pct", {"close": last, f"sma_{k}": value}, why),
            "above": None if value is None else bool(last > value),
            "spans_break": value is not None and spans(n - 1, k)})
    known = [a for a in averages if a["above"] is not None]
    above = sum(1 for a in known if a["above"])
    trend = ("not enough history for any of the four averages" if not known
             else f"above all {len(known)} averages" if above == len(known)
             else f"below all {len(known)} averages" if above == 0
             else f"above {above} of {len(known)} averages")
    rsi_last = num(T.rsi(c).iloc[-1])
    macd_line, macd_signal, macd_hist = (num(x.iloc[-1]) for x in T.macd(c))
    macd_state = None
    if macd_line is not None and macd_signal is not None:
        macd_state = (f"MACD is {'above' if macd_line > macd_signal else 'below' if macd_line < macd_signal else 'at'} its signal line "
                      f"and {'above' if macd_line > 0 else 'below' if macd_line < 0 else 'at'} zero")
    year = min(n, T.TRADING_DAYS)
    last_break = break_idx[-1] if break_idx else None
    since_break = None if last_break is None else n - 1 - last_break
    if last_break is not None and since_break is not None and since_break < year - 1:
        year = since_break + 1                      # prices before a data break are not comparable with today's
        year_period = f"the {year} sessions since the data break on {dates[last_break].isoformat()}, to {as_of.isoformat()}"
    elif year == T.TRADING_DAYS:
        year_period = f"last {year} sessions to {as_of.isoformat()}"
    else:
        year_period = f"all {year} sessions loaded, to {as_of.isoformat()} (less than a year)"
    hi52, lo52 = float(h.tail(year).max()), float(lo.tail(year).min())
    affected = []
    if since_break is not None:
        affected = [f"the {k}-day average" for k in (20, 50, 100, 200) if since_break < k - 1 and smas[k].notna().iloc[-1]]
        if since_break < 14:
            affected += ["RSI", "ATR"]
        if since_break < 34:
            affected.append("MACD")
    warnings = []
    if affected and last_break is not None:
        warnings.append(f"A data break on {dates[last_break]:%d %b %Y} lies inside the look-back of: {', '.join(affected)}. "
                        "Those readings mix prices from before and after it.")
    summary = {
        "price": {"v": _r(last), "unit": "INR", "period": as_of.isoformat(), "source": source, "status": status, "reason": None},
        "change_pct": env("return_period", None if n < 2 else (last / float(c.iloc[-2]) - 1) * 100, "pct",
                          {"close": last, "previous_close": num(c.iloc[-2]) if n > 1 else None},
                          None if n > 1 else "the previous session is not loaded"),
        "averages": averages, "trend": trend, "above_count": above, "known_count": len(known), "warnings": warnings,
        "range_sessions": year,
        "rsi": env("rsi", rsi_last, "score", {}, f"needs 15 sessions; {short}" if n < 15 else
                   "the price did not move over the averaging window (no gains and no losses), so RSI is undefined"),
        "rsi_state": (None if rsi_last is None else "70 or more: often called overbought" if rsi_last >= RSI_OVERBOUGHT
                      else "30 or less: often called oversold" if rsi_last <= RSI_OVERSOLD else "between 30 and 70"),
        "macd": env("macd", macd_line, "INR", {}, f"needs 26 sessions; {short}"),
        "macd_signal": env("macd", macd_signal, "INR", {}, f"needs 34 sessions; {short}"),
        "macd_hist": env("macd", macd_hist, "INR", {"macd": macd_line, "signal": macd_signal}, f"needs 34 sessions; {short}"),
        "macd_state": macd_state,
        "atr": env("atr", atr_last, "INR", {}, f"needs 15 sessions; {short}"),
        "atr_pct": env("atr_pct", atr_pct_last, "pct", {"atr": atr_last, "close": last}, f"needs 15 sessions; {short}"),
        "high_52w": env("dist_52w_high", hi52, "INR", {}, period=year_period),
        "low_52w": env("dist_52w_low", lo52, "INR", {}, period=year_period),
        "from_52w_high": env("dist_52w_high", (last / hi52 - 1) * 100 if hi52 > 0 else None, "pct", {"close": last, "high_52w": hi52}, period=year_period),
        "from_52w_low": env("dist_52w_low", (last / lo52 - 1) * 100 if lo52 > 0 else None, "pct", {"close": last, "low_52w": lo52}, period=year_period),
    }

    # ---- support and resistance (swing points after the latest data break inside the window)
    level_start = max([w0] + [b for b in break_idx if b >= w0])
    tolerance = None if atr_pct_last is None else LEVEL_TOLERANCE_ATR * atr_pct_last
    levels: dict = {
        "rows": [], "found": 0, "pivot_window": PIVOT_WINDOW, "min_touches": LEVEL_MIN_TOUCHES, "swing_points": 0,
        "tolerance": env("tech_level_tolerance", tolerance, "pct", {"atr_pct": atr_pct_last, "multiple": LEVEL_TOLERANCE_ATR},
                         f"needs 15 sessions for the ATR; {short}"),
        "from": _iso(dates[level_start]), "to": as_of.isoformat(), "reason": None,
        "starts_after_break": _iso(dates[level_start]) if level_start > w0 else None,
    }
    if tolerance is None:
        levels["reason"] = f"Levels need the 14-session ATR to set their tolerance; {short}."
    else:
        pivots = T.swing_points(h.iloc[level_start:], lo.iloc[level_start:], PIVOT_WINDOW)
        levels["swing_points"] = len(pivots)
        found = T.cluster_levels(pivots, tolerance, LEVEL_MIN_TOUCHES)
        levels["found"] = len(found)
        above_close = sorted((x for x in found if x["price"] > last), key=lambda x: x["price"])[:LEVELS_EACH_SIDE]
        below_close = sorted((x for x in found if x["price"] <= last), key=lambda x: -x["price"])[:LEVELS_EACH_SIDE]
        for x in sorted(above_close + below_close, key=lambda x: -x["price"]):
            distance = (x["price"] / last - 1) * 100
            levels["rows"].append({
                "price": _r(x["price"], 2), "kind": "resistance" if x["price"] > last else "support",
                "touches": x["touches"], "swing_highs": x["highs"], "swing_lows": x["lows"],
                "low": _r(x["low"], 2), "high": _r(x["high"], 2),
                "first_touch": _iso(dates[level_start + x["first_i"]]), "last_touch": _iso(dates[level_start + x["last_i"]]),
                "touch_dates": [_iso(dates[level_start + i]) for i in x["touch_i"]],
                "distance_pct": _r(distance), "within_tolerance": bool(abs(distance) <= tolerance)})
        if not found:
            levels["reason"] = ("No price was turned at twice in this period: fewer than two swing points lie within the tolerance of each other."
                                if pivots else "No swing highs or lows in this period (too few sessions, or the price did not move).")

    # ---- gaps
    gap_rows, open_gaps = [], 0
    for g in T.find_gaps(o, h, lo, c, min_gap):
        i = g["i"]
        if i < w0 or i in break_set:
            continue
        idle = (dates[i] - dates[i - 1]).days
        cut = break_after(i)
        unknown = cut is not None and (g["filled_i"] is None or g["filled_i"] >= cut)
        is_open = g["filled_i"] is None and not unknown
        open_gaps += is_open
        gap_rows.append({
            "date": _iso(dates[i]), "direction": g["direction"], "open": _r(g["open"], 2), "prev_close": _r(g["prev_close"], 2),
            "edge": _r(g["edge"], 2), "gap_pct": _r(g["gap_pct"]), "beyond_pct": _r(g["beyond_pct"]),
            "volume": num(v.iloc[i]), "volume_multiple": _r(vol_mult.iloc[i], 2),
            "filled": None if unknown else not is_open,
            "filled_on": None if unknown or is_open else _iso(dates[g["filled_i"]]),
            "sessions_to_fill": None if unknown else g["sessions_to_fill"],
            "fill_reason": None if cut is None or not unknown else
            f"A data break on {dates[cut]:%d %b %Y} came before this gap was filled; prices after it are not comparable.",
            "open_from": None if not is_open or not g["remaining"] else _r(g["remaining"][0], 2),
            "open_to": None if not is_open or not g["remaining"] else _r(g["remaining"][1], 2),
            "days_since_prev": idle, "after_halt": idle > HALT_DAYS})
    gap_rows.reverse()

    # ---- moving-average crossovers
    cross_rows = []
    for pair in CROSS_PAIRS:
        fast = c if pair["fast"] is None else smas[pair["fast"]]
        slow = smas[pair["slow"]]
        for x in T.crossovers(fast, slow):
            i = x["i"]
            if i < w0:
                continue
            cross_rows.append({
                "date": _iso(dates[i]), "pair": pair["key"], "direction": x["direction"], "label": pair[x["direction"]],
                "fast": _r(fast.iloc[i], 2), "slow": _r(slow.iloc[i], 2), "close": _r(c.iloc[i], 2),
                "return_since_pct": _r(since(i)), "return_reason": since_reason(i), "sessions_ago": n - 1 - i,
                "spans_break": spans(i, pair["slow"])})
    cross_rows.sort(key=lambda r: (r["date"], r["pair"]), reverse=True)

    # ---- breakouts and breakdowns
    breakout_rows = []
    for window in BREAKOUT_WINDOWS:
        for x in T.breakouts(h, lo, c, window):
            i = x["i"]
            if i < w0 or i in break_set:
                continue
            row = {"date": _iso(dates[i]), "n": window, "direction": x["direction"], "level": _r(x["level"], 2), "close": _r(c.iloc[i], 2),
                   "by_pct": _r((float(c.iloc[i]) / x["level"] - 1) * 100), "volume_multiple": _r(vol_mult.iloc[i], 2),
                   "return_since_pct": _r(since(i)), "return_reason": since_reason(i), "sessions_ago": n - 1 - i,
                   "spans_break": spans(i - 1, window)}
            for k in HOLD_SESSIONS:
                broken = break_after(i, i + k) is not None
                row[f"held_{k}"] = None if broken else T.held_after(c, i, x["level"], x["direction"], k)
            breakout_rows.append(row)
    breakout_rows.sort(key=lambda r: (r["date"], r["n"]), reverse=True)

    return {
        **base, "available": True, "exchange": exchange, "as_of": as_of.isoformat(), "source": source, "status": status,
        "sessions": n, "first": _iso(dates[0]), "window_from": _iso(dates[w0]), "window_sessions": n - w0,
        "summary": summary, "levels": levels,
        "gaps": {"rows": gap_rows, "open": int(open_gaps), "min_gap_pct": min_gap, "halt_days": HALT_DAYS, "volume_window": VOLUME_WINDOW},
        "crossovers": {"rows": cross_rows, "pairs": [{"key": p["key"], "name": p["name"]} for p in CROSS_PAIRS]},
        "breakouts": {"rows": breakout_rows, "windows": list(BREAKOUT_WINDOWS), "hold_sessions": list(HOLD_SESSIONS)},
        "data_breaks": [{"date": _iso(b["date"]), "move_pct": _r(b["move_pct"], 1), "actions": b["actions"], "note": b["note"],
                         "in_window": index_of.get(b["date"], -1) >= w0} for b in breaks],
        "notes": [
            "Calculated by Market Lens from end-of-day prices adjusted for splits and bonuses. Dividends, rights issues and "
            "demergers do not adjust the series.",
            "These tables describe what the price has done. They are not a forecast and not advice.",
        ],
    }


# ============================================================================ market scan

SCAN_SQL = """
WITH uni AS (
    SELECT p.isin FROM price_bars p JOIN securities s ON s.isin = p.isin AND s.instrument = 'equity'
    WHERE p.exchange = 'NSE' AND p.date = CAST($day AS DATE) AND p.series IN ('EQ', 'BE', 'BZ') {watch}
), eq AS (
    SELECT p.isin, p.date, p.open, p.high, p.low, p.close, p.volume, p.turnover, p.series
    FROM price_bars_adj p JOIN uni USING (isin)
    WHERE p.exchange = 'NSE' AND p.date >= CAST($day AS DATE) - INTERVAL 440 DAY AND p.date <= CAST($day AS DATE) AND p.close > 0
), w AS (
    SELECT *,
        lag(close) OVER s AS prev_close, lag(high) OVER s AS prev_high, lag(low) OVER s AS prev_low, lag(date) OVER s AS prev_date,
        avg(volume) OVER (s ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS vol20,
        count(volume) OVER (s ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS nvol,
        avg(turnover) OVER (s ROWS BETWEEN 20 PRECEDING AND CURRENT ROW) AS tv21,
        max(high) OVER (s ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) AS hi252,
        min(low) OVER (s ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) AS lo252,
        count(*) OVER (s ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) AS n252,
        avg(close) OVER (s ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma50,
        avg(close) OVER (s ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma200,
        count(*) OVER (s ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS n200,
        row_number() OVER s AS idx,
        row_number() OVER (PARTITION BY isin ORDER BY date DESC) AS rn
    FROM eq WINDOW s AS (PARTITION BY isin ORDER BY date)
), x AS (
    SELECT *, lag(sma50) OVER s AS p50, lag(sma200) OVER s AS p200, lag(n200) OVER s AS pn200,
           lag(n252 = 252 AND close > hi252) OVER s AS prev_up, lag(n252 = 252 AND close < lo252) OVER s AS prev_down
    FROM w WINDOW s AS (PARTITION BY isin ORDER BY date)
), ev AS (
    SELECT isin, ex_date AS d, purpose_raw AS what FROM corporate_actions
    WHERE action_type <> 'dividend' AND upper(purpose_raw) NOT LIKE '%GENERAL MEETING%'
    UNION ALL
    SELECT isin, changed_on, 'ISIN changed from ' || old_isin FROM isin_aliases
), brk AS (
    SELECT x.isin, x.idx, x.date, any_value(x.close / x.prev_close - 1) AS move, string_agg(DISTINCT ev.what, '; ') AS actions
    FROM x JOIN ev ON ev.isin = x.isin AND x.date BETWEEN ev.d - INTERVAL 3 DAY AND ev.d + INTERVAL 3 DAY
    WHERE x.prev_close IS NOT NULL AND abs(x.close / x.prev_close - 1) >= $break_move
    GROUP BY ALL
), last_break AS (
    SELECT isin, max(idx) AS break_idx, arg_max(date, idx) AS break_date, arg_max(move, idx) AS break_move,
           arg_max(actions, idx) AS break_actions
    FROM brk GROUP BY isin
)
SELECT x.isin, s.nse_symbol AS symbol, s.name, x.date, x.rn, x.idx, x.series, x.open, x.high, x.low, x.close, x.volume,
       x.prev_close, x.prev_high, x.prev_low, x.prev_date, x.vol20, x.nvol, x.tv21, x.hi252, x.lo252, x.n252,
       x.sma50, x.sma200, x.n200, x.p50, x.p200, x.pn200, x.prev_up, x.prev_down,
       b.break_idx, b.break_date, b.break_move, b.break_actions
FROM x JOIN securities s ON s.isin = x.isin LEFT JOIN last_break b ON b.isin = x.isin
WHERE x.rn <= $keep
ORDER BY x.isin, x.rn
"""


def _table_exists(name: str) -> bool:
    return bool(duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]))


def _f(row: dict, key: str) -> float | None:
    return num(row.get(key))


def scan(watchlist_isins: set[str] | None = None, min_gap: float = GAP_MIN_PCT, min_volume: float = SCAN_VOLUME_MULTIPLE,
         liquid_only: bool = True) -> dict:
    """The latest NSE session across ordinary shares (EQ, BE, BZ series): opening gaps, first closes beyond
    the 52-week range on volume, 50/200-day crosses in the last five sessions and RSI extremes."""
    started = time.perf_counter()
    params_out = {"min_gap_pct": min_gap, "min_volume_multiple": min_volume, "liquid_only": liquid_only,
                  "liquid_cr": SCAN_LIQUID_CR, "cross_sessions": SCAN_CROSS_SESSIONS, "rsi_overbought": RSI_OVERBOUGHT,
                  "rsi_oversold": RSI_OVERSOLD, "volume_window": VOLUME_WINDOW, "halt_days": HALT_DAYS}
    empty: dict[str, Any] = {"as_of": None, "freshness": FRESHNESS, "source": "NSE bhavcopy archives (end-of-day)", "params": params_out,
             "universe": {"count": 0, "liquid": 0, "rule": ""}, "gaps": {"rows": []}, "breakouts": {"rows": []},
             "crosses": {"rows": []}, "rsi": {"overbought": [], "oversold": [], "as_of": None, "reason": None},
             "data_breaks": [], "reason": None}
    day = duck.scalar("SELECT max(date) FROM price_bars WHERE exchange = 'NSE'")
    if day is None:
        return {**empty, "reason": "No NSE price bars are loaded yet. Run the daily update in Data Management."}
    if watchlist_isins is not None and not watchlist_isins:
        return {**empty, "as_of": day.isoformat(), "reason": "This watchlist is empty."}
    args: dict = {"day": day, "break_move": pead_service.BREAK_MOVE, "keep": SCAN_CROSS_SESSIONS}
    watch = ""
    if watchlist_isins is not None:
        watch = "AND p.isin IN (SELECT unnest($isins))"
        args["isins"] = sorted(watchlist_isins)
    cur = duck.cursor()
    cur.execute(SCAN_SQL.format(watch=watch), args)
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    today = [r for r in rows if r["rn"] == 1]

    snap: dict[str, dict] = {}
    snap_day = None
    if _table_exists("screener_snapshot"):
        snap_day = duck.scalar("SELECT max(last_trade_date) FROM screener_snapshot WHERE exchange = 'NSE'")
        snap = {r["isin"]: r for r in duck.rows(
            "SELECT isin, market_cap, rsi, sector, last_trade_date, change_pct FROM screener_snapshot WHERE exchange = 'NSE'")}
    if isinstance(snap_day, pd.Timestamp):
        snap_day = snap_day.date()

    def liquid(r: dict) -> bool:
        tv = _f(r, "tv21")
        return tv is not None and tv / 1e7 >= SCAN_LIQUID_CR

    def base(r: dict) -> dict:
        prev = _f(r, "prev_close")
        tv = _f(r, "tv21")
        s = snap.get(r["isin"], {})
        return {"isin": r["isin"], "symbol": r["symbol"] or r["isin"], "name": r["name"], "series": r["series"],
                "close": _r(r["close"], 2), "change_pct": None if not prev else _r((r["close"] / prev - 1) * 100),
                "market_cap": _r(s.get("market_cap"), 2), "sector": s.get("sector"),
                "traded_value_cr": None if tv is None else _r(tv / 1e7, 2)}

    def vmult(r: dict) -> float | None:
        avg = _f(r, "vol20")
        return None if r["nvol"] != VOLUME_WINDOW or not avg or r["volume"] is None else float(r["volume"]) / avg

    def break_today(r: dict) -> bool:
        return r["break_idx"] is not None and r["break_idx"] == r["idx"]

    pool = [r for r in today if liquid(r)] if liquid_only else today

    gaps, breakouts_out, left_out = [], [], []
    for r in pool:
        prev_high, prev_low, prev_close = _f(r, "prev_high"), _f(r, "prev_low"), _f(r, "prev_close")
        if break_today(r):
            left_out.append({**base(r), "date": day.isoformat(), "move_pct": _r((r["break_move"] or 0) * 100, 1),
                             "actions": r["break_actions"],
                             "note": _break_note((r["break_move"] or 0) * 100, "unadjusted", r["break_actions"])})
            continue
        if prev_close and prev_high is not None and prev_low is not None and r["open"] is not None:
            direction = "up" if r["open"] > prev_high else "down" if r["open"] < prev_low else None
            gap_pct = (r["open"] / prev_close - 1) * 100
            if direction and abs(gap_pct) >= min_gap:
                edge = prev_high if direction == "up" else prev_low
                idle = (r["date"] - r["prev_date"]).days
                gaps.append({**base(r), "direction": direction, "open": _r(r["open"], 2), "prev_close": _r(prev_close, 2),
                             "edge": _r(edge, 2), "gap_pct": _r(gap_pct), "beyond_pct": _r((r["open"] / edge - 1) * 100),
                             "volume": r["volume"], "volume_multiple": _r(vmult(r), 2),
                             "filled": bool(r["low"] <= edge) if direction == "up" else bool(r["high"] >= edge),
                             "days_since_prev": idle, "after_halt": idle > HALT_DAYS})
        if r["n252"] == T.TRADING_DAYS:
            direction = ("up" if r["close"] > r["hi252"] and not r["prev_up"]
                         else "down" if r["close"] < r["lo252"] and not r["prev_down"] else None)
            vm = vmult(r)
            if direction and vm is not None and vm >= min_volume:
                level = r["hi252"] if direction == "up" else r["lo252"]
                breakouts_out.append({**base(r), "direction": direction, "level": _r(level, 2), "by_pct": _r((r["close"] / level - 1) * 100),
                                      "volume": r["volume"], "volume_multiple": _r(vm, 2),
                                      "spans_break": r["break_idx"] is not None and r["break_idx"] >= r["idx"] - T.TRADING_DAYS})
    gaps.sort(key=lambda g: -abs(g["gap_pct"]))
    breakouts_out.sort(key=lambda b: -(b["volume_multiple"] or 0))

    latest = {r["isin"]: r for r in pool}
    crosses = []
    eps = T.CROSS_EPS
    for r in rows:
        t0 = latest.get(r["isin"])
        if t0 is None or r["pn200"] != 200 or r["n200"] != 200:
            continue
        s50, s200, p50, p200 = r["sma50"], r["sma200"], r["p50"], r["p200"]
        up_now, up_before = s50 - s200 > eps * s200, p50 - p200 > eps * p200
        down_now, down_before = s50 - s200 < -eps * s200, p50 - p200 < -eps * p200
        kind = "golden" if up_now and not up_before else "death" if down_now and not down_before else None
        if kind is None:
            continue
        ago = r["rn"] - 1
        crosses.append({**base(t0), "kind": kind, "date": r["date"].isoformat(), "sessions_ago": ago,
                        "sma50": _r(s50, 2), "sma200": _r(s200, 2), "close_then": _r(r["close"], 2),
                        "return_since_pct": (None if ago == 0 or (r["break_idx"] is not None and r["break_idx"] > r["idx"])
                                             else _r((t0["close"] / r["close"] - 1) * 100)),
                        "spans_break": r["break_idx"] is not None and r["idx"] - 200 < r["break_idx"] <= r["idx"]})
    crosses.sort(key=lambda x: (x["sessions_ago"], x["symbol"]))

    rsi: dict = {"overbought": [], "oversold": [], "as_of": _iso(snap_day), "reason": None, "left_out": 0,
                 "source": "the screener's table (14-session RSI on adjusted closes), rebuilt after each data load",
                 "left_out_rule": "A stock with a data break (an unadjusted corporate-action move) in its last 14 sessions is "
                                  "left out: its RSI mixes prices from before and after the break."}
    if not snap:
        rsi["reason"] = "The screener's table has not been built yet; it is built after the first data load."
    elif snap_day != day:
        rsi["reason"] = (f"The screener's table is from {snap_day:%d %b %Y}, older than the latest session; "
                         "it is rebuilt after each data load (Data Management).")
    else:
        for r in pool:
            s = snap.get(r["isin"])
            if s is None or _iso(s["last_trade_date"]) != day.isoformat():
                continue
            value = num(s["rsi"])
            if value is None:
                continue
            near_break = r["break_idx"] is not None and r["break_idx"] > r["idx"] - 14
            if near_break:
                if value >= RSI_OVERBOUGHT or value <= RSI_OVERSOLD:
                    rsi["left_out"] += 1
                continue
            if value >= RSI_OVERBOUGHT:
                rsi["overbought"].append({**base(r), "rsi": _r(value, 2), "spans_break": False})
            elif value <= RSI_OVERSOLD:
                rsi["oversold"].append({**base(r), "rsi": _r(value, 2), "spans_break": False})
        rsi["overbought"].sort(key=lambda x: -x["rsi"])
        rsi["oversold"].sort(key=lambda x: x["rsi"])

    rule = ("Ordinary shares traded on NSE in the latest session (EQ, BE and BZ series; SME, ETF, REIT and InvIT listings are left out)"
            + (", limited to this watchlist" if watchlist_isins is not None else "") + ".")
    return {
        "as_of": day.isoformat(), "freshness": FRESHNESS, "source": "NSE bhavcopy archives (end-of-day), adjusted for splits and bonuses",
        "params": params_out, "reason": None,
        "universe": {"count": len(today), "liquid": sum(1 for r in today if liquid(r)), "scanned": len(pool), "rule": rule,
                     "liquid_rule": f"average traded value of at least Rs {SCAN_LIQUID_CR:g} crore a day over the last 21 sessions"},
        "gaps": {"rows": gaps, "up": sum(1 for g in gaps if g["direction"] == "up"), "down": sum(1 for g in gaps if g["direction"] == "down")},
        "breakouts": {"rows": breakouts_out}, "crosses": {"rows": crosses}, "rsi": rsi, "data_breaks": left_out,
        "took_ms": round((time.perf_counter() - started) * 1000),
    }


# ============================================================================ my own indicators

SETTING_KEY = "technical_indicators"
MAX_INDICATORS = 24
NAME_MAX = 40

_LENGTH = {"key": "length", "label": "Sessions", "kind": "int", "min": 2, "max": 500}
_MULT = {"key": "mult", "label": "Multiplier", "kind": "float", "min": 0.1, "max": 10.0}
INDICATOR_TYPES: dict[str, dict] = {
    "sma": {"label": "Simple moving average (SMA)", "pane": "price", "formula_id": "sma", "params": [{**_LENGTH, "default": 50}]},
    "ema": {"label": "Exponential moving average (EMA)", "pane": "price", "formula_id": "ema", "params": [{**_LENGTH, "default": 21}]},
    "bollinger": {"label": "Bollinger Bands", "pane": "price", "formula_id": "bollinger",
                  "params": [{**_LENGTH, "default": 20}, {**_MULT, "label": "Standard deviations", "default": 2.0}]},
    "supertrend": {"label": "Supertrend", "pane": "price", "formula_id": "supertrend",
                   "params": [{**_LENGTH, "label": "ATR sessions", "default": 10}, {**_MULT, "label": "ATR multiplier", "default": 3.0}]},
    "vwap": {"label": "Rolling VWAP", "pane": "price", "formula_id": "vwap", "params": [{**_LENGTH, "default": 20}]},
    "rsi": {"label": "RSI", "pane": "own", "formula_id": "rsi", "params": [{**_LENGTH, "default": 14}]},
    "atr": {"label": "ATR", "pane": "own", "formula_id": "atr", "params": [{**_LENGTH, "default": 14}]},
    "adx": {"label": "ADX", "pane": "own", "formula_id": "adx", "params": [{**_LENGTH, "default": 14}]},
}


class IndicatorError(ValueError):
    """A custom indicator that cannot be saved; the message is shown to the user as it is."""


def _stored() -> dict:
    data = sqlite.get_setting(SETTING_KEY)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"next_id": 1, "items": []}
    return data


def describe(item: dict) -> str:
    spec = INDICATOR_TYPES[item["type"]]
    values = ", ".join(f"{item['params'][p['key']]:g}" for p in spec["params"])
    return f"{spec['label']} ({values})"


def _public(item: dict) -> dict:
    spec = INDICATOR_TYPES[item["type"]]
    return {**item, "label": describe(item), "pane": spec["pane"], "formula_id": spec["formula_id"]}


def list_indicators() -> dict:
    items = [_public(i) for i in _stored()["items"] if i.get("type") in INDICATOR_TYPES]
    return {"indicators": items, "max": MAX_INDICATORS,
            "types": [{"type": key, **spec} for key, spec in INDICATOR_TYPES.items()]}


def _validated(name: str, kind: str, params: dict | None, items: list[dict], ignore_id: int | None = None) -> dict:
    name = " ".join((name or "").split())
    if not name:
        raise IndicatorError("Give the indicator a name.")
    if len(name) > NAME_MAX:
        raise IndicatorError(f"Keep the name to {NAME_MAX} characters or fewer.")
    if kind not in INDICATOR_TYPES:
        raise IndicatorError("Choose one of the indicator types offered.")
    if any(i["name"].lower() == name.lower() and i["id"] != ignore_id for i in items):
        raise IndicatorError(f"You already have an indicator called “{name}”. Choose another name.")
    clean: dict = {}
    for p in INDICATOR_TYPES[kind]["params"]:
        raw = (params or {}).get(p["key"], p["default"])
        value = num(raw) if not isinstance(raw, bool) else None
        if value is None:
            raise IndicatorError(f"{p['label']} must be a number.")
        if p["kind"] == "int":
            if value != int(value):
                raise IndicatorError(f"{p['label']} must be a whole number.")
            value = int(value)
        if not p["min"] <= value <= p["max"]:
            raise IndicatorError(f"{p['label']} must be between {p['min']:g} and {p['max']:g}.")
        clean[p["key"]] = value
    return {"name": name, "type": kind, "params": clean}


def create_indicator(name: str, kind: str, params: dict | None) -> dict:
    data = _stored()
    if len(data["items"]) >= MAX_INDICATORS:
        raise IndicatorError(f"You can keep up to {MAX_INDICATORS} indicators. Delete one first.")
    item = {"id": int(data["next_id"]), **_validated(name, kind, params, data["items"]), "created_at": sqlite.utcnow()}
    sqlite.set_setting(SETTING_KEY, {"next_id": item["id"] + 1, "items": [*data["items"], item]})
    return _public(item)


def update_indicator(indicator_id: int, name: str, kind: str, params: dict | None) -> dict | None:
    data = _stored()
    current = next((i for i in data["items"] if i["id"] == indicator_id), None)
    if current is None:
        return None
    item = {**current, **_validated(name, kind, params, data["items"], ignore_id=indicator_id), "updated_at": sqlite.utcnow()}
    sqlite.set_setting(SETTING_KEY, {**data, "items": [item if i["id"] == indicator_id else i for i in data["items"]]})
    return _public(item)


def delete_indicator(indicator_id: int) -> bool:
    data = _stored()
    keep = [i for i in data["items"] if i["id"] != indicator_id]
    if len(keep) == len(data["items"]):
        return False
    sqlite.set_setting(SETTING_KEY, {**data, "items": keep})
    return True


def indicator_lines(df: pd.DataFrame, kind: str, params: dict) -> list[dict]:
    """The lines one indicator draws, computed by the calculation library on these bars."""
    close, high, low, volume = df["close"], df["high"], df["low"], df["volume"]
    n = int(params.get("length", 0))
    mult = float(params.get("mult", 0))
    if kind == "sma":
        return [{"key": "value", "label": f"SMA {n}", "values": _series(T.sma(close, n))}]
    if kind == "ema":
        return [{"key": "value", "label": f"EMA {n}", "values": _series(T.ema(close, n))}]
    if kind == "vwap":
        return [{"key": "value", "label": f"VWAP {n}", "values": _series(T.rolling_vwap(high, low, close, volume, n))}]
    if kind == "bollinger":
        mid, upper, lower = T.bollinger(close, n, mult)
        return [{"key": "upper", "label": "Upper band", "values": _series(upper)},
                {"key": "mid", "label": f"SMA {n}", "values": _series(mid), "style": "dotted"},
                {"key": "lower", "label": "Lower band", "values": _series(lower)}]
    if kind == "supertrend":
        line, direction = T.supertrend(high, low, close, n, mult)
        return [{"key": "up", "label": "Supertrend (uptrend)", "values": _series(line.where(direction == 1)), "tone": "up", "gaps": True},
                {"key": "down", "label": "Supertrend (downtrend)", "values": _series(line.where(direction == -1)), "tone": "down", "gaps": True}]
    if kind == "rsi":
        return [{"key": "value", "label": f"RSI {n}", "values": _series(T.rsi(close, n))}]
    if kind == "atr":
        return [{"key": "value", "label": f"ATR {n}", "values": _series(T.atr(high, low, close, n))}]
    if kind == "adx":
        value, plus_di, minus_di = T.adx(high, low, close, n)
        return [{"key": "value", "label": f"ADX {n}", "values": _series(value)},
                {"key": "plus_di", "label": "+DI", "values": _series(plus_di), "tone": "up", "style": "thin"},
                {"key": "minus_di", "label": "−DI", "values": _series(minus_di), "tone": "down", "style": "thin"}]
    raise IndicatorError("Unknown indicator type.")


GUIDES = {"rsi": [30.0, 70.0], "adx": [25.0]}


def indicator_series(isin: str, ids: list[int] | None = None, tf: str = "D", adjusted: bool = True) -> dict:
    """My saved indicators on one stock's bars, on the same bars the price chart draws (same exchange,
    timeframe and adjustment)."""
    wanted = [i for i in _stored()["items"] if i.get("type") in INDICATOR_TYPES and (ids is None or i["id"] in ids)]
    exchange = primary_exchange(isin)
    meta = {"isin": isin, "exchange": exchange, "tf": tf, "adjusted": adjusted, "freshness": FRESHNESS}
    if exchange is None:
        return {"t": [], "series": [], "meta": {**meta, "reason": "No price bars are loaded for this security."}}
    df = _load_bars(isin, exchange, adjusted, positive_only=False)
    if df.empty:
        return {"t": [], "series": [], "meta": {**meta, "reason": f"No {exchange} price bars are loaded for this security."}}
    df = df.set_index(pd.to_datetime(df["date"]))
    if tf in ("W", "M"):
        df = T.resample_ohlcv(df[["open", "high", "low", "close", "volume"]], tf)
    unit = {"D": "sessions", "W": "weeks", "M": "months"}.get(tf, "sessions")
    series = []
    for item in wanted:
        lines = indicator_lines(df, item["type"], item["params"])
        empty = all(v is None for line in lines for v in line["values"])
        series.append({**_public(item), "lines": lines, "guides": GUIDES.get(item["type"], []),
                       "reason": f"Not enough history: {len(df)} {unit} are loaded." if empty else None})
    return {"t": [d.strftime("%Y-%m-%d") for d in df.index], "series": series,
            "meta": {**meta, "bars": len(df), "source": f"{exchange} bhavcopy archives"}}


def watchlist_isins(watchlist: int | None) -> set[str] | None:
    if watchlist is None:
        return None
    return {r["isin"] for r in sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ?", (watchlist,))}
