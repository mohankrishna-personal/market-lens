"""Stage of each sector and industry, with the index line behind it.

Sectors are NSE's industry classification; industries are the narrower Yahoo Finance classification of the same
companies (labelled as such). Prices are the split- and bonus-adjusted NSE closes the app already stores.
"""
from __future__ import annotations

import threading

import numpy as np
import pandas as pd

from ..calc import stages as S
from ..db import duck
from . import pead as pead_service
from .sectors import _have_snapshot

LEVELS = {"sector": "nse_industry", "industry": "sub_industry"}
WEIGHTS = ("equal", "cap")
# key -> (calendar offset, weekly points)
PERIODS: dict[str, tuple[pd.DateOffset, bool]] = {
    "1m": (pd.DateOffset(months=1), False), "3m": (pd.DateOffset(months=3), False), "6m": (pd.DateOffset(months=6), False),
    "1y": (pd.DateOffset(years=1), False), "3y": (pd.DateOffset(years=3), True), "5y": (pd.DateOffset(years=5), True),
}
HISTORY_YEARS = 8            # five years on the chart, plus room for the average and an earlier clear stage
BENCHMARK = "Nifty 500"
_lock = threading.Lock()
_cache: dict = {}


def _members() -> pd.DataFrame:
    return duck.cursor().execute(
        "SELECT n.isin, n.symbol, n.name, n.nse_industry, s.sub_industry, n.market_cap, n.price FROM screener_snapshot n JOIN securities s USING (isin) "
        "WHERE n.nse_industry IS NOT NULL AND n.instrument IN ('equity', 'sme')").df()


def _base() -> dict | None:
    """Members, returns, values and the benchmark. Rebuilt when the prices or the snapshot change."""
    key = duck.one("SELECT (SELECT max(date) FROM price_bars WHERE exchange = 'NSE') AS d, (SELECT max(retrieved_at) FROM price_bars) AS r, "
                   "(SELECT count(*) || ':' || coalesce(sum(cum_factor), 0) FROM adjustment_factors) AS a, (SELECT any_value(as_of) FROM snapshot_meta) AS s, "
                   "(SELECT count(*) FROM screener_snapshot WHERE nse_industry IS NOT NULL) AS n")
    token = (str(duck.connect()), tuple((key or {}).values()))
    with _lock:
        if _cache.get("token") == token:
            return _cache["base"]
        m = _members()
        isins = m["isin"].tolist()
        bars = duck.cursor().execute(
            "SELECT isin, date, close FROM price_bars_adj WHERE exchange = 'NSE' AND close > 0 AND isin IN (SELECT unnest(?)) "
            f"AND date >= (SELECT max(date) FROM price_bars WHERE exchange = 'NSE') - INTERVAL {HISTORY_YEARS} YEAR", [isins]).df()
        base = None
        if not bars.empty:
            closes = bars.pivot(index="date", columns="isin", values="close").sort_index()
            closes.index = pd.DatetimeIndex(closes.index)
            breaks = {i: [b["date"] for b in found] for i, found in pead_service.price_breaks(isins).items()}
            ok = m[(m["price"] > 0) & (m["market_cap"] > 0)].set_index("isin")
            shares = (ok["market_cap"] / ok["price"]).reindex(closes.columns)
            values = closes.ffill(limit=S.MAX_GAP_SESSIONS).shift(1) * shares
            b = duck.rows("SELECT date, close FROM index_bars WHERE index_name = ? AND close > 0 ORDER BY date", [BENCHMARK])
            bench = pd.Series([r["close"] for r in b], index=pd.DatetimeIndex([r["date"] for r in b]), dtype=float)
            base = {"members": m, "returns": S.member_returns(closes, breaks), "values": values, "bench": bench, "results": {}}
        _cache.update(token=token, base=base)
        return base


def _change(s: pd.Series, start: pd.Timestamp) -> float | None:
    """Percent change from the last value on or before `start`; None when the series begins later."""
    s = s.dropna()
    before = s[s.index <= start]
    return float((s.iloc[-1] / before.iloc[-1] - 1) * 100) if len(before) and len(s) else None


def _member_changes(returns: pd.DataFrame, start: pd.Timestamp) -> dict[str, float | None]:
    """Each member's percent change over the period; None when it was not trading at either end."""
    seen = returns.notna()
    had = seen.loc[:start].iloc[-S.MAX_GAP_SESSIONS:].any() & seen.iloc[-S.MAX_GAP_SESSIONS:].any()
    total = np.expm1(np.log1p(returns.loc[returns.index > start]).sum()) * 100
    return {str(i): float(total[i]) if had[i] else None for i in returns.columns}


def table(level: str = "sector", weight: str = "equal", period: str = "1y") -> dict:
    if level not in LEVELS or weight not in WEIGHTS or period not in PERIODS:
        raise ValueError("Unknown level, weight or period.")
    if not _have_snapshot():
        return {"available": False, "reason": "The market snapshot has not been built yet."}
    base = _base()
    if base is None:
        return {"available": False, "reason": "No sector classification or price history is loaded yet. Run 'Refresh security master and index lists' from Data Management."}
    done = base["results"].get((level, weight, period))
    if done is not None:
        return done
    column = LEVELS[level]
    offset, weekly = PERIODS[period]
    returns, bench = base["returns"], base["bench"]
    end = returns.index[-1]
    start = end - offset
    bench = bench[bench.index <= end]
    bench_change = _change(bench, start) if len(bench) and bench.index[-1] == end else None
    groups, small = [], []
    for name, g in base["members"].groupby(column):
        cols = [i for i in g["isin"] if i in returns.columns]
        if len(cols) < S.MIN_MEMBERS:
            small.append({"name": name, "companies": int(len(g))})
            continue
        r = returns[cols]
        idx = S.group_index(r, base["values"][cols] if weight == "cap" else None)
        if idx.empty or idx.index[-1] != end:
            small.append({"name": name, "companies": int(len(g))})
            continue
        ma = S.moving_average(idx)
        shown = idx[idx.index >= (idx.index[idx.index <= start][-1] if (idx.index <= start).any() else idx.index[0])]
        days = shown.index
        if weekly:
            ends = S.week_ends(days)
            days = days[days.isin(ends) | (days == days[0])]
        b = bench.reindex(shown.index)
        b0, i0 = b.iloc[0], shown.iloc[0]
        have_b0 = bool(np.isfinite(b0))
        points = [[d.date().isoformat(), round(float(idx[d] / i0 * 100), 2),
                   round(float(ma[d] / i0 * 100), 2) if np.isfinite(ma[d]) else None,
                   round(float(b[d] / b0 * 100), 2) if have_b0 and np.isfinite(b[d]) else None] for d in days]
        change = _change(idx, start)
        moves = _member_changes(r, start)
        up, down = sum(1 for v in moves.values() if v is not None and v > 0), sum(1 for v in moves.values() if v is not None and v < 0)
        members = [{"isin": m["isin"], "symbol": m["symbol"], "name": m["name"], "return_pct": moves[m["isin"]]}
                   for m in g[g["isin"].isin(cols)].to_dict("records")]
        members.sort(key=lambda m: (m["return_pct"] is None, -(m["return_pct"] or 0)))
        groups.append({
            "name": name, "companies": len(cols), "return_pct": change,
            "vs_benchmark": change - bench_change if change is not None and bench_change is not None else None,
            "day_pct": float((idx.iloc[-1] / idx.iloc[-2] - 1) * 100) if len(idx) > 1 else None,
            "up": up, "down": down, "not_counted": len(cols) - up - down, **S.current_stage(idx), "points": points, "members": members,
        })
    groups.sort(key=lambda x: (x["return_pct"] is None, -(x["return_pct"] or 0)))
    whose = ("NSE's industry classification from its index lists" if level == "sector"
             else "Yahoo Finance's narrower industry names for the same companies (not an exchange classification)")
    out = {
        "available": True, "as_of": end.date().isoformat(), "level": level, "weight": weight, "period": period,
        "start": start.date().isoformat(), "benchmark": BENCHMARK, "benchmark_return": bench_change, "groups": groups, "too_small": small,
        "stages": {str(k): v for k, v in S.STAGES.items()},
        "note": f"Groups are {whose}. Each line is built from today's members, so companies that failed or left are missing and "
                "past returns look better than they were. Price returns, without dividends."
                + (" Market-cap weight uses today's share counts (free-float figures are not loaded)." if weight == "cap" else ""),
        "source": f"NSE end-of-day prices, adjusted for splits and bonuses; {BENCHMARK} as published by NSE",
    }
    base["results"][(level, weight, period)] = out
    return out
