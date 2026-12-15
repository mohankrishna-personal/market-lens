"""Market Mood gauge (0-100): pure maths, no database.

The gauge is the equal-weighted average of seven sub-scores. Each sub-score is the percentile rank
of a reading's latest value among its own last 250 sessions (the value itself included), so every
reading is judged against its own recent history and unlike units become comparable. A reading
where a higher value means more fear (India VIX) is inverted. A missing reading is left out and the
others are re-weighted; the gauge needs at least four of the seven.

Zones: 0-25 Extreme Fear, 25-50 Fear, 50-75 Greed, 75-100 Extreme Greed (a boundary belongs to
the zone above it).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

WINDOW = 250           # sessions in the percentile window
MIN_READINGS = 4       # of 7, for a gauge value
VERSION = 1


@dataclass(frozen=True)
class Reading:
    key: str
    name: str
    higher_means: str          # "greed" | "fear"
    unit: str                  # pct | x | count | index
    formula_id: str
    source: str
    why: str                   # one plain sentence: why it says something about mood


READINGS: list[Reading] = [
    Reading("fii_futures_long", "FII net long % in index futures", "greed", "pct", "mood_fii_futures_long",
            "NSE participant-wise open interest",
            "Foreign institutions holding more long than short index futures are positioned for a rise."),
    Reading("vix", "India VIX (inverted)", "fear", "index", "mood_vix", "NSE index close file",
            "Expected volatility rises when traders pay up for protection."),
    Reading("ema_spread", "Nifty 30-day vs 90-day EMA spread", "greed", "pct", "mood_ema_spread", "NSE index close file",
            "A short-term average far above the longer one means momentum is strong."),
    Reading("breadth_50dma", "% of Nifty 500 stocks above their 50-day average", "greed", "pct", "mood_breadth_50dma",
            "NSE bhavcopy (today's Nifty 500 list)", "Broad participation in a rise shows confidence beyond a few large stocks."),
    Reading("net_highs", "52-week highs minus 52-week lows", "greed", "count", "mood_net_highs", "NSE bhavcopy",
            "More stocks at new highs than new lows means buyers are in control across the market."),
    Reading("nifty_vs_gold", "Nifty vs GOLDBEES, 20-session relative return", "greed", "pct", "mood_nifty_vs_gold",
            "NSE index close file and bhavcopy (GOLDBEES)", "Money moving from gold, the safe haven, into equities shows appetite for risk."),
    Reading("pcr", "Nifty put-call ratio (open interest)", "greed", "x", "mood_pcr", "NSE F&O bhavcopy",
            "In India's writer-led options market, more put open interest than call open interest reflects put writing "
            "by traders who expect the index to hold up."),
]
READING_KEYS = [r.key for r in READINGS]
BY_KEY = {r.key: r for r in READINGS}

ZONES = [(0.0, "Extreme Fear"), (25.0, "Fear"), (50.0, "Greed"), (75.0, "Extreme Greed")]


def zone(score: float | None) -> str | None:
    if score is None or not math.isfinite(score):
        return None
    label = ZONES[0][1]
    for lower, name in ZONES:
        if score >= lower:
            label = name
    return label


def percentile_rank(window: np.ndarray, value: float) -> float:
    """Share of the window at or below the value, counting ties as half: 0-100. The value is in the window."""
    n = len(window)
    if n == 0:
        return float("nan")
    below = float(np.sum(window < value))
    equal = float(np.sum(window == value))
    return (below + 0.5 * equal) / n * 100.0


def rolling_scores(values: pd.Series, window: int = WINDOW, invert: bool = False) -> pd.DataFrame:
    """For each dated value: its percentile rank among the last `window` observations (itself included).

    `values` is indexed by session date in ascending order; NaN marks a session without the reading
    (it is skipped, not counted). Returns columns raw, score, window_n; score is NaN until a full
    window of observations exists.
    """
    s = values.dropna()
    arr = s.to_numpy(dtype=float)
    scores = np.full(len(arr), np.nan)
    counts = np.zeros(len(arr), dtype=int)
    for i in range(len(arr)):
        lo = max(0, i - window + 1)
        counts[i] = i - lo + 1
        if counts[i] >= window:
            p = percentile_rank(arr[lo:i + 1], arr[i])
            scores[i] = 100.0 - p if invert else p
    return pd.DataFrame({"raw": arr, "score": scores, "window_n": counts}, index=s.index)


def combine(sub_scores: dict[str, float | None]) -> tuple[float | None, list[str], list[str]]:
    """Equal-weighted mean of the available sub-scores. Returns (score, used, missing)."""
    used = [k for k in READING_KEYS if sub_scores.get(k) is not None and math.isfinite(sub_scores[k])]  # type: ignore[arg-type]
    missing = [k for k in READING_KEYS if k not in used]
    if len(used) < MIN_READINGS:
        return None, used, missing
    return sum(sub_scores[k] for k in used) / len(used), used, missing       # type: ignore[misc]


# ----------------------------------------------------------------------------- the readings themselves

def ema(close: pd.Series, span: int) -> pd.Series:
    """Exponential moving average with smoothing 2 / (span + 1), seeded with the first close."""
    return close.ewm(span=span, adjust=False).mean()


def ema_spread(close: pd.Series, short: int = 30, long: int = 90) -> pd.Series:
    """(EMA short / EMA long - 1) x 100, defined once `long` closes exist."""
    spread = (ema(close, short) / ema(close, long) - 1.0) * 100.0
    spread.iloc[: long - 1] = np.nan
    return spread


def futures_long_pct(long: float | None, short: float | None) -> float | None:
    if long is None or short is None or long < 0 or short < 0 or long + short <= 0:
        return None
    return long / (long + short) * 100.0


def put_call_ratio(put_oi: float | None, call_oi: float | None) -> float | None:
    if put_oi is None or call_oi is None or call_oi <= 0 or put_oi < 0:
        return None
    return put_oi / call_oi


def chained_return(daily_returns: pd.Series, sessions: int) -> pd.Series:
    """Compounded return over the last `sessions` daily returns, in %. NaN if any of them is missing."""
    log = np.log1p(daily_returns)
    total = log.rolling(sessions, min_periods=sessions).sum()
    return np.expm1(total) * 100.0


def daily_returns(close: pd.Series, break_threshold: float = 0.25) -> pd.Series:
    """Simple daily returns. A move of `break_threshold` or more is treated as a data break (an unadjusted
    unit split, say) and left out as NaN rather than read as a real move."""
    r = close / close.shift(1) - 1.0
    r[r.abs() >= break_threshold] = np.nan
    return r


def relative_return(a_close: pd.Series, b_close: pd.Series, sessions: int = 20) -> pd.Series:
    """A's compounded return minus B's over the same `sessions` sessions, in percentage points.
    Both series are aligned on common dates first."""
    df = pd.concat({"a": a_close, "b": b_close}, axis=1).dropna()
    ra = chained_return(daily_returns(df["a"]), sessions)
    rb = chained_return(daily_returns(df["b"]), sessions)
    return ra - rb
