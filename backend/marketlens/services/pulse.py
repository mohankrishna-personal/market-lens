"""Market Pulse: breadth, delivery, flows, surveillance, deals, IPOs, calendars and the Market Mood gauge.

`build()` recomputes the derived tables (market_daily, mood_readings, mood_daily) from stored prices,
index closes and derivatives data. The payload functions below read them for the widgets. Every
widget says where its numbers come from and, when its source has not answered, says that instead of
showing anything made up.
"""
from __future__ import annotations

import json
import logging
import math
import time
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .. import config
from ..calc import mood as M
from ..db import duck, sqlite
from ..ingest import market as market_ingest

log = logging.getLogger("marketlens.pulse")


def _f(v) -> float | None:
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _iso(v):
    return v.isoformat() if isinstance(v, date | datetime) else v


def _ist(ts) -> str | None:
    return ts.isoformat() + "+05:30" if isinstance(ts, datetime) else None


def _clean(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        c = {}
        for k, v in r.items():
            if isinstance(v, float):
                c[k] = _f(v)
            elif hasattr(v, "is_finite") or type(v).__name__ == "Decimal":
                c[k] = _f(v)
            else:
                c[k] = _iso(v)
        out.append(c)
    return out


def _table_exists(name: str) -> bool:
    return bool(duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]))


# ----------------------------------------------------------------------------- derived tables

MARKET_DAILY_SQL = """
CREATE OR REPLACE TABLE market_daily AS
WITH n500 AS (SELECT DISTINCT isin FROM index_members WHERE index_name = 'Nifty 500'),
eq AS (
    SELECT p.isin, p.date, p.high, p.low, p.close, p.volume, p.deliv_qty, p.turnover, p.series,
           (n.isin IS NOT NULL) AS in500
    FROM price_bars_adj p
    JOIN securities s ON s.isin = p.isin AND s.instrument = 'equity'
    LEFT JOIN n500 n ON n.isin = p.isin
    WHERE p.exchange = 'NSE' AND p.series IN ('EQ', 'BE', 'BZ')
),
w AS (
    SELECT *,
        lag(close) OVER (PARTITION BY isin ORDER BY date) AS prev_close,
        lag(date) OVER (PARTITION BY isin ORDER BY date) AS prev_date,
        max(high) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 251 PRECEDING AND 1 PRECEDING) AS hi_prev,
        min(low) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 251 PRECEDING AND 1 PRECEDING) AS lo_prev,
        count(*) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 251 PRECEDING AND 1 PRECEDING) AS n_prev,
        avg(close) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma50,
        count(*) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS n50,
        avg(close) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma200,
        count(*) OVER (PARTITION BY isin ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS n200
    FROM eq
)
SELECT date,
    count(*) FILTER (WHERE prev_close IS NOT NULL AND date - prev_date <= 7 AND close > prev_close) AS advances,
    count(*) FILTER (WHERE prev_close IS NOT NULL AND date - prev_date <= 7 AND close < prev_close) AS declines,
    count(*) FILTER (WHERE prev_close IS NOT NULL AND date - prev_date <= 7 AND close = prev_close) AS unchanged,
    count(*) FILTER (WHERE n_prev >= 240 AND high > hi_prev) AS highs_52w,
    count(*) FILTER (WHERE n_prev >= 240 AND low < lo_prev) AS lows_52w,
    count(*) FILTER (WHERE n_prev >= 240) AS with_52w,
    100.0 * count(*) FILTER (WHERE in500 AND n50 = 50 AND close > sma50)
          / NULLIF(count(*) FILTER (WHERE in500 AND n50 = 50), 0) AS above_50dma_pct,
    count(*) FILTER (WHERE in500 AND n50 = 50) AS n500_50,
    100.0 * count(*) FILTER (WHERE in500 AND n200 = 200 AND close > sma200)
          / NULLIF(count(*) FILTER (WHERE in500 AND n200 = 200), 0) AS above_200dma_pct,
    count(*) FILTER (WHERE in500 AND n200 = 200) AS n500_200,
    100.0 * sum(deliv_qty * close) FILTER (WHERE series = 'EQ' AND deliv_qty IS NOT NULL AND volume > 0)
          / NULLIF(sum(volume * close) FILTER (WHERE series = 'EQ' AND deliv_qty IS NOT NULL AND volume > 0), 0) AS delivery_pct,
    count(*) FILTER (WHERE series = 'EQ' AND deliv_qty IS NOT NULL) AS delivery_stocks,
    sum(turnover) FILTER (WHERE series = 'EQ') / 1e7 AS traded_value_cr,
    count(*) AS stocks
FROM w GROUP BY date ORDER BY date
"""


def build_market_daily() -> int:
    duck.cursor().execute(MARKET_DAILY_SQL)
    return duck.scalar("SELECT count(*) FROM market_daily") or 0


def _sessions() -> pd.DatetimeIndex:
    rows = duck.rows("SELECT date FROM index_bars WHERE index_name = 'Nifty 50' AND source <> 'yahoo' ORDER BY date")
    return pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in rows])


def _series(rows: list[dict], col: str = "v") -> pd.Series:
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series([_f(r[col]) for r in rows], index=pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in rows]), dtype=float)


def _index_close(name: str) -> pd.Series:
    return _series(duck.rows("SELECT date, close AS v FROM index_bars WHERE index_name = ? AND close > 0 AND source <> 'yahoo' ORDER BY date",
                             [name]))


def reading_series() -> dict[str, pd.Series]:
    """Raw daily values of the seven readings, each on the dates it exists."""
    out: dict[str, pd.Series] = {}
    fii = duck.rows("SELECT date, fut_idx_long, fut_idx_short FROM participant_oi WHERE participant = 'FII' ORDER BY date")
    out["fii_futures_long"] = pd.Series([M.futures_long_pct(r["fut_idx_long"], r["fut_idx_short"]) for r in fii],
                                        index=pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in fii]), dtype=float)
    out["vix"] = _index_close("India VIX")
    nifty = _index_close("Nifty 50")
    out["ema_spread"] = M.ema_spread(nifty) if len(nifty) >= 90 else pd.Series(dtype=float)
    if _table_exists("market_daily"):
        out["breadth_50dma"] = _series(duck.rows("SELECT date, above_50dma_pct AS v FROM market_daily WHERE n500_50 >= 250 ORDER BY date"))
        out["net_highs"] = _series(duck.rows("SELECT date, highs_52w - lows_52w AS v FROM market_daily WHERE with_52w >= 500 ORDER BY date"))
    else:
        out["breadth_50dma"] = out["net_highs"] = pd.Series(dtype=float)
    gold = _series(duck.rows("SELECT date, arg_max(close, isin) AS v FROM price_bars WHERE exchange = 'NSE' AND symbol = 'GOLDBEES' "
                             "GROUP BY date ORDER BY date"))
    out["nifty_vs_gold"] = M.relative_return(nifty, gold, 20) if len(gold) > 20 and len(nifty) > 20 else pd.Series(dtype=float)
    opt = duck.rows("SELECT date, put_oi, call_oi FROM option_oi_daily WHERE underlying = 'NIFTY' ORDER BY date")
    out["pcr"] = pd.Series([M.put_call_ratio(_f(r["put_oi"]), _f(r["call_oi"])) for r in opt],
                           index=pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in opt]), dtype=float)
    return out


def build_mood() -> dict:
    sessions = _sessions()
    raw = reading_series()
    frames = []
    for r in M.READINGS:
        s = raw.get(r.key, pd.Series(dtype=float))
        s = s[s.index.isin(sessions)] if len(sessions) else s
        s = s.replace([np.inf, -np.inf], np.nan)
        scored = M.rolling_scores(s, M.WINDOW, invert=(r.higher_means == "fear"))
        if scored.empty:
            continue
        scored["reading"] = r.key
        scored["date"] = [d.date() for d in scored.index]
        frames.append(scored)
    cur = duck.cursor()
    cur.execute("DELETE FROM mood_readings")
    cur.execute("DELETE FROM mood_daily")
    if not frames:
        return {"readings": 0, "days": 0}
    allr = pd.concat(frames, ignore_index=True)
    allr = allr[["date", "reading", "raw", "score", "window_n"]]
    allr["score"] = allr["score"].astype(float).where(allr["score"].notna(), None)
    cur.register("stg_mood", allr)
    cur.execute("INSERT INTO mood_readings SELECT CAST(date AS DATE), reading, raw, score, window_n FROM stg_mood")
    cur.unregister("stg_mood")
    wide = allr.pivot_table(index="date", columns="reading", values="score", aggfunc="last")
    rows = []
    for d, rec in wide.iterrows():
        subs = {k: _f(rec.get(k)) for k in M.READING_KEYS}
        if not any(v is not None for v in subs.values()):
            continue
        score, used, missing = M.combine(subs)
        rows.append((d, score, M.zone(score), len(used), ",".join(missing)))
    cur.executemany("INSERT INTO mood_daily VALUES (?, ?, ?, ?, ?)", rows)
    return {"readings": int(len(allr)), "days": len(rows), "scored_days": sum(1 for r in rows if r[1] is not None)}


def build(state=None) -> dict:
    t0 = time.time()
    if state:
        state.progress = "market breadth and delivery"
    stats: dict = {"market_daily_rows": build_market_daily()}
    if state:
        state.progress = "Market Mood gauge"
    stats.update(build_mood())
    cur = duck.cursor()
    cur.execute("INSERT OR REPLACE INTO pulse_meta VALUES ('built_at', ?)", [json.dumps(datetime.now(config.IST).replace(microsecond=0).isoformat())])
    cur.execute("INSERT OR REPLACE INTO pulse_meta VALUES ('version', ?)", [json.dumps(M.VERSION)])
    stats["seconds"] = round(time.time() - t0, 1)
    return stats


def built_at() -> str | None:
    v = duck.scalar("SELECT value FROM pulse_meta WHERE key = 'built_at'")
    return json.loads(v) if v else None


# ----------------------------------------------------------------------------- feed status

FEEDS = {
    "fii_dii": "FII/DII cash (NSE daily report)",
    "derivatives": "Participant-wise open interest and F&O bhavcopy (NSE archives)",
    "surveillance": "ASM and GSM lists (NSE)",
    "deals": "Bulk, block and short deals (NSE)",
    "ipos": "IPO listings (NSE)",
    "holidays": "Trading holidays (NSE)",
    "corporate_actions": "Upcoming corporate actions (NSE)",
    "sast": "Takeover disclosures, SAST (NSE)",
    "insider": "Insider trades, PIT (NSE, per company)",
    "iip": "Industrial production (MoSPI)",
}


def feeds() -> dict:
    st = market_ingest.feed_status()
    out = []
    for key, label in FEEDS.items():
        s = st.get(key) or {}
        out.append({"key": key, "label": label, "ok": s.get("ok"), "last_ok_at": s.get("last_ok_at"), "last_error_at": s.get("last_error_at"),
                    "error": s.get("error") if s.get("ok") is False else None,
                    "state": "never" if not s else ("ok" if s.get("ok") else "failing")})
    return {"feeds": out, "built_at": built_at()}


def _feed_note(key: str) -> str | None:
    """Why a widget has nothing to show: never fetched, or its source did not answer."""
    s = market_ingest.feed_status().get(key)
    if not s:
        return "Not fetched yet. It arrives with the evening update; Refresh in Market Pulse fetches it now."
    if s.get("ok") is False:
        when = (s.get("last_error_at") or "")[:16].replace("T", " ")
        last_ok = (s.get("last_ok_at") or "")[:10]
        return f"Switched off: the source did not answer at {when} IST ({s.get('error')})." + (f" Last good data: {last_ok}." if last_ok else "")
    return None


# ----------------------------------------------------------------------------- Market Mood

READING_MISSING = {
    "fii_futures_long": ("derivatives", "Participant-wise open interest has not been downloaded. Run 'Market Pulse history' in Data Management."),
    "pcr": ("derivatives", "Nifty option open interest has not been downloaded. Run 'Market Pulse history' in Data Management."),
    "vix": (None, "India VIX closes are not loaded (they come with the NSE index close file)."),
    "ema_spread": (None, "Nifty 50 closes are not loaded."),
    "breadth_50dma": (None, "Needs 50 sessions of prices for the Nifty 500 stocks."),
    "net_highs": (None, "Needs a year of prices for at least 500 stocks."),
    "nifty_vs_gold": (None, "GOLDBEES prices are not loaded."),
}


def mood(days: int = 250) -> dict:
    days = max(20, min(days, 2500))
    latest = duck.one("SELECT * FROM mood_daily WHERE score IS NOT NULL ORDER BY date DESC LIMIT 1")
    last_session = duck.scalar("SELECT max(date) FROM index_bars WHERE index_name = 'Nifty 50' AND source <> 'yahoo'")
    if not latest:
        reasons = [{"key": r.key, "name": r.name, "reason": READING_MISSING[r.key][1]} for r in M.READINGS]
        return {"as_of": None, "score": None, "zone": None, "readings": [], "history": [], "built_at": built_at(),
                "note": "The gauge needs at least four of its seven readings with 250 sessions of history each. "
                        "Run 'Market Pulse history' in Data Management (about half an hour while the Mac is awake) and the evening update.",
                "missing": reasons, "zones": [{"from": lo, "label": z} for lo, z in M.ZONES], "window": M.WINDOW}
    as_of = latest["date"]
    since = duck.scalar("SELECT min(date) FROM (SELECT date FROM mood_daily WHERE date <= ? ORDER BY date DESC LIMIT ?)", [as_of, days])
    rr = duck.rows("SELECT date, reading, raw, score, window_n FROM mood_readings WHERE date >= ? ORDER BY date", [since])
    by: dict[str, list[dict]] = {}
    for row in rr:
        by.setdefault(row["reading"], []).append(row)
    readings = []
    missing_today = set((latest["missing"] or "").split(",")) - {""}
    for r in M.READINGS:
        hist = by.get(r.key, [])
        last = duck.one("SELECT date, raw, score, window_n FROM mood_readings WHERE reading = ? AND date <= ? ORDER BY date DESC LIMIT 1",
                        [r.key, as_of])
        state, reason = "ok", None
        if last is None:
            feed, reason = READING_MISSING[r.key]
            note = _feed_note(feed) if feed else None
            state, reason = "missing", note or reason
        elif last["date"] < as_of:
            state, reason = "stale", f"Latest value is from {last['date'].strftime('%d %b %Y')}; left out of today's gauge."
        elif last["score"] is None:
            state, reason = "warming", f"Has {last['window_n']} of the {M.WINDOW} sessions needed for a fair comparison; left out until then."
        readings.append({
            "key": r.key, "name": r.name, "unit": r.unit, "higher_means": r.higher_means, "why": r.why, "source": r.source,
            "formula_id": r.formula_id, "date": _iso(last["date"]) if last else None, "raw": _f(last["raw"]) if last else None,
            "score": _f(last["score"]) if last and state == "ok" else None, "state": state, "reason": reason,
            "used": r.key not in missing_today and state == "ok",
            "history": [{"date": _iso(h["date"]), "raw": _f(h["raw"]), "score": _f(h["score"])} for h in hist],
        })
    hist = duck.rows("SELECT date, score, zone, readings FROM mood_daily WHERE date >= ? AND date <= ? ORDER BY date", [since, as_of])
    used = [r for r in readings if r["used"]]
    left_out = [str(r["name"]) for r in readings if not r["used"]]
    note = None
    if left_out:
        note = (f"{len(left_out)} of 7 readings left out today ({', '.join(left_out)}); "
                f"the other {len(used)} are weighted equally.")
    behind = last_session is not None and as_of < last_session
    return {
        "as_of": _iso(as_of), "score": _f(latest["score"]), "zone": latest["zone"], "used": len(used), "of": 7,
        "readings": readings, "history": [{"date": _iso(h["date"]), "score": _f(h["score"]), "readings": h["readings"]} for h in hist],
        "note": note, "behind": bool(behind), "latest_session": _iso(last_session),
        "zones": [{"from": lo, "label": z} for lo, z in M.ZONES], "window": M.WINDOW, "built_at": built_at(),
        "method": "Each reading is ranked against its own last 250 sessions (0 = lowest, 100 = highest; India VIX is inverted). "
                  "The gauge is the plain average of the readings available that day; at least four are needed.",
    }


def mood_brief() -> dict | None:
    r = duck.one("SELECT date, score, zone, readings FROM mood_daily WHERE score IS NOT NULL ORDER BY date DESC LIMIT 1") \
        if _table_exists("mood_daily") else None
    return {"date": _iso(r["date"]), "score": _f(r["score"]), "zone": r["zone"], "readings": r["readings"]} if r else None


# ----------------------------------------------------------------------------- flows

PARTICIPANT_LABELS = {"FII": "Foreign institutions", "DII": "Domestic institutions", "Pro": "Proprietary traders", "Client": "Clients"}


def flows(days: int = 60) -> dict:
    days = max(5, min(days, 750))
    cash = duck.rows("SELECT date, category, scope, buy_value, sell_value, net_value, retrieved_at FROM fii_dii_cash "
                     "WHERE scope = 'all_exchanges' ORDER BY date DESC LIMIT ?", [days * 2])
    by_day: dict = {}
    for r in cash:
        d = by_day.setdefault(r["date"], {"date": _iso(r["date"])})
        p = r["category"].lower()
        d[f"{p}_buy"], d[f"{p}_sell"], d[f"{p}_net"] = _f(r["buy_value"]), _f(r["sell_value"]), _f(r["net_value"])
    cash_rows = [by_day[k] for k in sorted(by_day)]
    nse_only = duck.rows("SELECT category, net_value FROM fii_dii_cash WHERE scope = 'nse' AND date = (SELECT max(date) FROM fii_dii_cash WHERE scope = 'nse')")
    first_cash = duck.scalar("SELECT min(date) FROM fii_dii_cash")
    last_p = duck.scalar("SELECT max(date) FROM participant_oi")
    participants = []
    if last_p:
        for r in duck.rows("SELECT * FROM participant_oi WHERE date = ? ORDER BY CASE participant WHEN 'FII' THEN 1 WHEN 'DII' THEN 2 "
                           "WHEN 'Pro' THEN 3 WHEN 'Client' THEN 4 ELSE 5 END", [last_p]):
            participants.append({
                "participant": r["participant"], "label": PARTICIPANT_LABELS.get(r["participant"], "All participants"),
                "fut_idx_long": r["fut_idx_long"], "fut_idx_short": r["fut_idx_short"], "fut_idx_net": r["fut_idx_long"] - r["fut_idx_short"],
                "fut_idx_long_pct": _f(M.futures_long_pct(r["fut_idx_long"], r["fut_idx_short"])),
                "opt_idx_call_net": r["opt_idx_call_long"] - r["opt_idx_call_short"],
                "opt_idx_put_net": r["opt_idx_put_long"] - r["opt_idx_put_short"],
                "fut_stk_net": r["fut_stk_long"] - r["fut_stk_short"],
                "total_long": r["total_long"], "total_short": r["total_short"],
            })
    hist = duck.rows("SELECT date, participant, fut_idx_long, fut_idx_short FROM participant_oi WHERE participant IN ('FII', 'DII', 'Pro', 'Client') "
                     "AND date >= (SELECT min(date) FROM (SELECT DISTINCT date FROM participant_oi ORDER BY date DESC LIMIT ?)) ORDER BY date", [days])
    ph: dict = {}
    for r in hist:
        d = ph.setdefault(r["date"], {"date": _iso(r["date"])})
        d[f"{r['participant'].lower()}_net"] = r["fut_idx_long"] - r["fut_idx_short"]
        if r["participant"] == "FII":
            d["fii_long_pct"] = _f(M.futures_long_pct(r["fut_idx_long"], r["fut_idx_short"]))
    return {
        "cash": {"rows": cash_rows[-days:], "unit": "Rs crore", "scope": "NSE, BSE and MSEI combined (provisional)",
                 "nse_only": {r["category"]: _f(r["net_value"]) for r in nse_only},
                 "source": "NSE, FII/FPI and DII trading activity", "first": _iso(first_cash),
                 "note": _feed_note("fii_dii") or (f"NSE publishes only the latest day, so this history builds up each evening "
                                                   f"from {first_cash.strftime('%d %b %Y')}." if first_cash else None)},
        "participants": {"as_of": _iso(last_p), "rows": participants, "history": [ph[k] for k in sorted(ph)], "unit": "contracts",
                         "source": "NSE participant-wise open interest (archives)",
                         "note": None if last_p else (_feed_note("derivatives") or "Not downloaded yet: run 'Market Pulse history' in Data Management.")},
    }


# ----------------------------------------------------------------------------- breadth and delivery

def breadth(days: int = 250) -> dict:
    if not _table_exists("market_daily"):
        return {"rows": [], "latest": None, "note": "Breadth history is built with the evening update (or Rebuild in Market Pulse)."}
    days = max(20, min(days, 2500))
    rows = duck.rows("SELECT * FROM (SELECT date, advances, declines, unchanged, highs_52w, lows_52w, with_52w, above_50dma_pct, n500_50, "
                     "above_200dma_pct, n500_200, stocks FROM market_daily ORDER BY date DESC LIMIT ?) ORDER BY date", [days])
    out = []
    for r in rows:
        ad = r["advances"] / r["declines"] if r["declines"] else None
        out.append({"date": _iso(r["date"]), "advances": r["advances"], "declines": r["declines"], "unchanged": r["unchanged"],
                    "ad_ratio": _f(ad), "highs": r["highs_52w"] if r["with_52w"] >= 500 else None,
                    "lows": r["lows_52w"] if r["with_52w"] >= 500 else None,
                    "net_highs": (r["highs_52w"] - r["lows_52w"]) if r["with_52w"] >= 500 else None,
                    "above_50": _f(r["above_50dma_pct"]) if r["n500_50"] >= 250 else None,
                    "above_200": _f(r["above_200dma_pct"]) if r["n500_200"] >= 250 else None})
    return {"rows": out, "latest": out[-1] if out else None, "built_at": built_at(),
            "universe": "NSE ordinary shares (EQ, BE, BZ series); the moving-average shares use today's Nifty 500 list.",
            "note": "Using today's Nifty 500 list for earlier dates leaves out companies that have since left the index "
                    "(a mild survivorship bias in the moving-average lines)."}


def delivery(days: int = 120) -> dict:
    if not _table_exists("market_daily"):
        return {"rows": [], "latest": None, "shockers": []}
    days = max(20, min(days, 2500))
    rows = duck.rows("SELECT * FROM (SELECT date, delivery_pct, delivery_stocks, traded_value_cr FROM market_daily "
                     "WHERE delivery_pct IS NOT NULL ORDER BY date DESC LIMIT ?) ORDER BY date", [days + 20])
    vals = [r["delivery_pct"] for r in rows]
    out = []
    for i, r in enumerate(rows):
        window = [v for v in vals[max(0, i - 19):i + 1] if v is not None]
        out.append({"date": _iso(r["date"]), "delivery_pct": _f(r["delivery_pct"]), "avg_20": _f(sum(window) / len(window)) if len(window) == 20 else None,
                    "traded_value_cr": _f(r["traded_value_cr"]), "stocks": r["delivery_stocks"]})
    shockers = []
    if _table_exists("screener_snapshot"):
        shockers = _clean(duck.rows(
            "SELECT isin, symbol, name, price, change_pct, delivery_pct, delivery_1m, volume_ratio, traded_value_1m FROM screener_snapshot "
            "WHERE instrument = 'equity' AND traded_value_1m >= 1 AND delivery_pct >= 50 AND delivery_1m IS NOT NULL "
            "AND last_trade_date = (SELECT max(last_trade_date) FROM screener_snapshot) "
            "ORDER BY delivery_pct - delivery_1m DESC LIMIT 12"))
    return {"rows": out[-days:], "latest": out[-1] if out else None, "shockers": shockers,
            "formula": "Delivered value / traded value of all EQ-series shares that day, both at the closing price "
                       "(a traded-value-weighted average of delivery %). BE/BZ series are left out: they must be delivered.",
            "source": "NSE full bhavcopy (delivery published from 2020)"}


def mcap_distribution() -> dict:
    if not _table_exists("screener_snapshot"):
        return {"buckets": []}
    rows = duck.rows(
        "WITH r AS (SELECT market_cap, change_pct, return_1m, row_number() OVER (ORDER BY market_cap DESC) AS rk FROM screener_snapshot "
        "WHERE instrument = 'equity' AND market_cap IS NOT NULL AND last_trade_date >= (SELECT max(last_trade_date) FROM screener_snapshot) - INTERVAL 7 DAY) "
        "SELECT CASE WHEN rk <= 100 THEN 'Large cap' WHEN rk <= 250 THEN 'Mid cap' ELSE 'Small cap' END AS bucket, "
        "min(rk) AS first_rank, count(*) AS companies, sum(market_cap) AS total_mcap, min(market_cap) AS smallest, "
        "median(change_pct) AS median_change, count(*) FILTER (WHERE change_pct > 0) AS advances, count(*) FILTER (WHERE change_pct < 0) AS declines, "
        "median(return_1m) AS median_1m FROM r GROUP BY 1 ORDER BY 2")
    total = sum(_f(r["total_mcap"]) or 0 for r in rows)
    for r in rows:
        r["share_pct"] = (_f(r["total_mcap"]) or 0) / total * 100 if total else None
    return {"buckets": _clean(rows), "rule": "SEBI's ranking by market value: the top 100 are large caps, 101-250 mid caps, the rest small caps.",
            "unit": "Rs crore"}


# ----------------------------------------------------------------------------- surveillance, deals, IPOs

LIST_LABELS = {"ASM-LT": "Long-term ASM", "ASM-ST": "Short-term ASM", "GSM": "Graded surveillance (GSM)"}


def _watch(watchlist: int | None) -> set[str] | None:
    if watchlist is None:
        return None
    return {r["isin"] for r in sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ?", (watchlist,))}


def surveillance(watchlist: int | None = None) -> dict:
    meta = {r["list"]: r for r in duck.rows("SELECT * FROM surveillance_meta")}
    if not meta:
        return {"lists": [], "members": [], "note": _feed_note("surveillance") or "Not fetched yet."}
    first_ever = {r["list"]: r["d"] for r in duck.rows("SELECT list, min(first_seen) AS d FROM surveillance GROUP BY list")}
    wl = _watch(watchlist)
    members = duck.rows("SELECT s.list, s.symbol, s.isin, coalesce(sec.name, s.company) AS company, s.stage, s.code, s.description, "
                        "s.first_seen, s.last_seen FROM surveillance s JOIN surveillance_meta m ON m.list = s.list AND m.as_of = s.last_seen "
                        "LEFT JOIN securities sec ON sec.isin = s.isin ORDER BY s.list, s.symbol")
    removed = duck.rows("SELECT s.list, s.symbol, s.isin, s.company, s.stage, s.first_seen, s.last_seen FROM surveillance s "
                        "JOIN surveillance_meta m ON m.list = s.list WHERE s.last_seen < m.as_of AND s.last_seen >= m.as_of - INTERVAL 30 DAY "
                        "ORDER BY s.last_seen DESC")
    for r in members:
        r["new"] = r["first_seen"] == meta[r["list"]]["as_of"] and r["first_seen"] > first_ever.get(r["list"], r["first_seen"])
        r["since_tracking_began"] = r["first_seen"] == first_ever.get(r["list"])
    if wl is not None:
        members = [r for r in members if r["isin"] in wl]
        removed = [r for r in removed if r["isin"] in wl]
    lists = [{"list": k, "label": LIST_LABELS.get(k, k), "as_of": _iso(v["as_of"]), "members": v["members"],
              "added": sum(1 for r in members if r["list"] == k and r["new"])} for k, v in sorted(meta.items())]
    tracked_from = min(first_ever.values()) if first_ever else None
    return {"lists": lists, "members": _clean(members), "removed_30d": _clean(removed), "source": "NSE surveillance reports",
            "tracked_from": _iso(tracked_from),
            "note": _feed_note("surveillance") or (f"Additions and removals are tracked from {tracked_from.strftime('%d %b %Y')}, "
                                                   "when the app first read the lists." if tracked_from else None)}


def deals(days: int = 7, kind: str | None = None, watchlist: int | None = None, limit: int = 300) -> dict:
    last = duck.scalar("SELECT max(date) FROM deals")
    if last is None:
        return {"rows": [], "note": _feed_note("deals") or "Not fetched yet.", "summary": []}
    since = last - timedelta(days=max(0, min(days, 365)))
    where, params = ["d.date >= ?"], [since]
    if kind in ("bulk", "block", "short"):
        where.append("d.kind = ?")
        params.append(kind)
    rows = duck.rows(f"SELECT d.*, d.quantity * d.price / 1e7 AS value_cr, coalesce(s.name, d.security) AS company FROM deals d "
                     f"LEFT JOIN securities s ON s.isin = d.isin WHERE {' AND '.join(where)} ORDER BY d.date DESC, value_cr DESC NULLS LAST "
                     f"LIMIT {max(10, min(limit, 2000))}", params)
    wl = _watch(watchlist)
    if wl is not None:
        rows = [r for r in rows if r["isin"] in wl]
    first = duck.scalar("SELECT min(date) FROM deals")
    return {"rows": _clean(rows), "as_of": _iso(last), "since": _iso(since), "first": _iso(first), "unit": "Rs crore",
            "source": "NSE large deals (bulk, block, short selling)",
            "note": _feed_note("deals") or (f"NSE's historical deals listing refuses automated requests, so history builds up "
                                            f"each evening from {first.strftime('%d %b %Y')}." if first else None)}


def ipos() -> dict:
    today = datetime.now(config.IST).date()
    rows = duck.rows("SELECT * FROM ipo_issues WHERE stage IN ('open', 'upcoming') OR close_date >= ? ORDER BY "
                     "CASE stage WHEN 'open' THEN 1 WHEN 'upcoming' THEN 2 ELSE 3 END, open_date DESC", [today - timedelta(days=30)])
    if not rows and not duck.scalar("SELECT count(*) FROM ipo_issues"):
        return {"open": [], "upcoming": [], "closed": [], "note": _feed_note("ipos") or "Not fetched yet."}
    sym_isin = market_ingest.isin_by_symbol()
    for r in rows:
        r["isin"] = sym_isin.get(r["symbol"])
        r["listed"] = bool(r["isin"]) and r["stage"] == "closed"
    clean = _clean(rows)
    return {"open": [r for r in clean if r["stage"] == "open"], "upcoming": [r for r in clean if r["stage"] == "upcoming"],
            "closed": [r for r in clean if r["stage"] == "closed"], "source": "NSE public issues",
            "note": _feed_note("ipos"), "subscription_note": "Times subscribed is the exchange's running figure while bidding is open."}


def insider_recent(days: int = 30, watchlist: int | None = None, limit: int = 100) -> dict:
    since = datetime.now(config.IST).replace(tzinfo=None) - timedelta(days=days)
    rows = duck.rows("SELECT i.*, coalesce(s.name, i.company) AS company_name FROM insider_trades i LEFT JOIN securities s ON s.isin = i.isin "
                     "WHERE i.broadcast_at >= ? ORDER BY i.broadcast_at DESC LIMIT ?", [since, limit])
    wl = _watch(watchlist)
    if wl is not None:
        rows = [r for r in rows if r["isin"] in wl]
    sast = duck.rows("SELECT * FROM sast_disclosures WHERE broadcast_at >= ? ORDER BY broadcast_at DESC LIMIT ?", [since, limit])
    if wl is not None:
        sast = [r for r in sast if r["isin"] in wl]
    for r in rows + sast:
        r["at"] = _ist(r.pop("broadcast_at", None))
    return {"insider": _clean(rows), "sast": _clean(sast),
            "insider_note": "NSE lists insider trades only company by company: they are fetched for your watchlist companies each evening "
                            "and for any company when you press Refresh on its page.",
            "sast_note": _feed_note("sast")}


# ----------------------------------------------------------------------------- calendar and announcements

def calendar(days: int = 30, watchlist: int | None = None) -> dict:
    from . import pead as pead_service

    today = datetime.now(config.IST).date()
    end = today + timedelta(days=max(1, min(days, 120)))
    wl = _watch(watchlist)
    items: list[dict] = []
    for r in pead_service.calendar(days=days, watchlist_isins=wl)["rows"]:
        if r["meeting_date"] and r["meeting_date"] >= today.isoformat():
            items.append({"date": r["meeting_date"], "kind": "results", "title": f"Board meeting: results ({r['symbol']})",
                          "symbol": r["symbol"], "isin": r["isin"], "detail": (r.get("purpose") or "")[:200]})
    acts = duck.rows("SELECT symbol, isin, company, subject, ex_date FROM upcoming_actions WHERE ex_date BETWEEN ? AND ? "
                     "UNION SELECT c.symbol, c.isin, s.name, c.purpose_raw, c.ex_date FROM corporate_actions c LEFT JOIN securities s ON s.isin = c.isin "
                     "WHERE c.ex_date BETWEEN ? AND ? ORDER BY ex_date", [today, end, today, end])
    seen = set()
    for r in acts:
        k = (r["symbol"], r["ex_date"], (r["subject"] or "").lower()[:30])
        if k in seen or (wl is not None and r["isin"] not in wl):
            continue
        seen.add(k)
        items.append({"date": _iso(r["ex_date"]), "kind": "corporate_action", "title": f"Ex-date: {r['subject']}", "symbol": r["symbol"],
                      "isin": r["isin"], "detail": r["company"]})
    if wl is None:
        for r in duck.rows("SELECT * FROM ipo_issues WHERE open_date BETWEEN ? AND ? OR close_date BETWEEN ? AND ?", [today, end, today, end]):
            if r["open_date"] and r["open_date"] >= today:
                items.append({"date": _iso(r["open_date"]), "kind": "ipo", "title": f"IPO opens: {r['company']}", "symbol": r["symbol"],
                              "isin": None, "detail": f"{r['segment'] or ''} {r['price_band'] or ''}".strip()})
            if r["close_date"] and r["close_date"] >= today:
                items.append({"date": _iso(r["close_date"]), "kind": "ipo", "title": f"IPO closes: {r['company']}", "symbol": r["symbol"],
                              "isin": None, "detail": r["segment"]})
    for r in duck.rows("SELECT date, description FROM market_holidays WHERE segment = 'CM' AND date BETWEEN ? AND ? ORDER BY date", [today, end]):
        items.append({"date": _iso(r["date"]), "kind": "holiday", "title": f"Market holiday: {r['description']}", "symbol": None,
                      "isin": None, "detail": "NSE equities closed"})
    items.sort(key=lambda x: (x["date"], x["kind"]))
    return {"items": items, "from": today.isoformat(), "to": end.isoformat(),
            "sources": "NSE board-meeting notices, corporate-action listings, public issues and the holiday calendar",
            "note": "Dates as notified to the exchange; companies can change them."}


KEY_CATEGORIES = ("results", "board_meeting", "dividend", "rating", "auditor", "management", "capital", "orders", "corporate_action", "insider")


def announcements(limit: int = 40, watchlist: int | None = None) -> dict:
    last = duck.scalar("SELECT max(broadcast_at) FROM announcements")
    if last is None:
        return {"items": [], "note": "No announcements loaded. Run 'Fetch exchange announcements' in Data Management."}
    since = last - timedelta(hours=30)
    marks = ", ".join("?" for _ in KEY_CATEGORIES)
    rows = duck.rows(f"SELECT a.id, a.isin, a.symbol, coalesce(s.name, a.company) AS company, a.subject, a.category, a.broadcast_at, "
                     f"a.attachment_url FROM announcements a LEFT JOIN securities s ON s.isin = a.isin WHERE a.broadcast_at >= ? "
                     f"AND a.category IN ({marks}) ORDER BY a.broadcast_at DESC LIMIT ?", [since, *KEY_CATEGORIES, max(5, min(limit, 300))])
    wl = _watch(watchlist)
    if wl is not None:
        rows = [r for r in rows if r["isin"] in wl]
    from .timeline import CATEGORY_LABELS

    return {"items": [{"id": r["id"], "isin": r["isin"], "symbol": r["symbol"], "company": r["company"], "subject": r["subject"],
                       "category": r["category"], "category_label": CATEGORY_LABELS.get(r["category"], "Other"), "at": _ist(r["broadcast_at"]),
                       "link": r["attachment_url"]} for r in rows],
            "since": _ist(since), "source": "NSE corporate announcements", "note": None if rows else "No key announcements in the last day loaded."}


def holidays(year: int | None = None) -> dict:
    year = year or datetime.now(config.IST).year
    rows = duck.rows("SELECT date, description FROM market_holidays WHERE segment = 'CM' AND year(date) = ? ORDER BY date", [year])
    return {"year": year, "rows": _clean(rows), "source": "NSE trading holidays (capital market segment)", "note": _feed_note("holidays")}


def company_market_data(isin: str) -> dict:
    """Deals, insider trades, takeover disclosures and surveillance history for one company page."""
    deal_rows = duck.rows("SELECT date, kind, client, side, quantity, price, quantity * price / 1e7 AS value_cr, remarks FROM deals WHERE isin = ? "
                          "ORDER BY date DESC LIMIT 200", [isin])
    ins = duck.rows("SELECT person, category, security_type, trade_type, mode, quantity, value, before_pct, after_pct, from_date, to_date, "
                    "broadcast_at, link FROM insider_trades WHERE isin = ? ORDER BY broadcast_at DESC NULLS LAST LIMIT 200", [isin])
    sast = duck.rows("SELECT acquirer, regulation, deal_type, promoter, shares_after, pct_after, period, broadcast_at, link FROM sast_disclosures "
                     "WHERE isin = ? ORDER BY broadcast_at DESC LIMIT 100", [isin])
    surv = duck.rows("SELECT s.list, s.stage, s.code, s.description, s.first_seen, s.last_seen, (m.as_of = s.last_seen) AS current "
                     "FROM surveillance s JOIN surveillance_meta m ON m.list = s.list WHERE s.isin = ? ORDER BY s.first_seen DESC", [isin])
    for r in ins + sast:
        r["at"] = _ist(r.pop("broadcast_at", None))
    fetched = duck.scalar("SELECT loaded_at FROM ingest_files WHERE source = 'nse_pit' AND key = (SELECT nse_symbol FROM securities WHERE isin = ?)", [isin])
    first_deal = duck.scalar("SELECT min(date) FROM deals")
    tracked = duck.scalar("SELECT min(first_seen) FROM surveillance")
    return {
        "deals": _clean(deal_rows), "insider": _clean(ins), "sast": _clean(sast), "surveillance": _clean(surv),
        "on_list": any(r["current"] for r in surv), "lists_loaded": bool(duck.scalar("SELECT count(*) FROM surveillance_meta")),
        "insider_fetched_at": _iso(fetched),
        "notes": {
            "deals": f"Bulk, block and short deals stored since {first_deal.strftime('%d %b %Y')} (NSE publishes only the latest day)."
                     if first_deal else "Deals arrive with the evening update.",
            "insider": None if fetched else "Insider trades have not been fetched for this company yet: press Refresh.",
            "surveillance": f"Lists tracked since {tracked.strftime('%d %b %Y')}." if tracked else "Surveillance lists have not been fetched yet.",
        },
    }


def overview() -> dict:
    """One call for the summary strip: mood, flows, breadth, delivery, surveillance counts and feed health."""
    m = mood_brief()
    f = duck.rows("SELECT category, net_value, date FROM fii_dii_cash WHERE scope = 'all_exchanges' AND date = (SELECT max(date) FROM fii_dii_cash)")
    b = breadth(20).get("latest")
    d = delivery(20).get("latest")
    return {"mood": m, "fii_dii": {r["category"]: _f(r["net_value"]) for r in f}, "fii_dii_date": _iso(f[0]["date"]) if f else None,
            "breadth": b, "delivery": d, "feeds": feeds()}
