"""Market series that the exchange files do not carry (Sensex, USD/INR, Brent crude),
from Yahoo Finance through yfinance. Stored in `index_bars` with source 'yahoo' and shown
with a 'delayed' label. Official NSE index values are never replaced by these."""
from __future__ import annotations

import logging
import time

import pandas as pd

from .. import config
from ..db import duck

log = logging.getLogger("marketlens.yahoo")

# Display name -> Yahoo ticker. Series that NSE publishes officially are left to the NSE loader.
SERIES = {"Sensex": "^BSESN", "USD/INR": "INR=X", "Brent crude (USD)": "BZ=F"}


def fetch_series(ticker: str, period: str = "10y") -> pd.DataFrame:
    import yfinance as yf

    hist = yf.Ticker(ticker).history(period=period, auto_adjust=False)
    if hist is None or hist.empty:
        return pd.DataFrame()
    out = hist.reset_index()[["Date", "Open", "High", "Low", "Close", "Volume"]].copy()
    out.columns = ["date", "open", "high", "low", "close", "volume"]
    out["date"] = pd.to_datetime(out["date"]).dt.tz_localize(None).dt.normalize()
    out = out[out["close"].notna() & (out["close"] > 0)].drop_duplicates("date")
    return out


def run(state=None, period: str | None = None) -> dict:
    cur = duck.cursor()
    stats: dict = {"series": 0, "new": 0, "errors": 0}
    configured = config.endpoints().get("yahoo", {}).get("series", SERIES)
    for name, ticker in configured.items():
        if state:
            if state.cancel.is_set():
                break
            state.progress = name
        have = duck.scalar("SELECT count(*) FROM index_bars WHERE index_name = ? AND source = 'yahoo'", [name]) or 0
        try:
            frame = fetch_series(ticker, period or ("10y" if have < 200 else "1mo"))
        except Exception as exc:
            stats["errors"] += 1
            log.warning("yahoo series %s: %s", name, exc)
            continue
        time.sleep(1.0)
        if frame.empty:
            continue
        before = duck.scalar("SELECT count(*) FROM index_bars WHERE index_name = ?", [name]) or 0
        cur.register("stg_series", frame)
        cur.execute(
            "INSERT INTO index_bars (index_name, date, open, high, low, close, volume, source, retrieved_at, status) "
            "SELECT ?, CAST(date AS DATE), open, high, low, close, volume, 'yahoo', ?, 'reported' FROM stg_series "
            "ON CONFLICT DO NOTHING", [name, duck.now()])
        cur.unregister("stg_series")
        stats["new"] += (duck.scalar("SELECT count(*) FROM index_bars WHERE index_name = ?", [name]) or 0) - before
        stats["series"] += 1
    return stats
