"""Technical indicators. Every function accepts a pandas Series (one stock) or a DataFrame
(dates x stocks) and returns the same shape, so the chart and the market-wide screener
snapshot run exactly the same code. Inputs are split/bonus-adjusted prices."""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252
RETURN_WINDOWS = {"1w": 5, "1m": 21, "3m": 63, "6m": 126, "9m": 189, "1y": 252}


def sma(close, n: int):
    return close.rolling(n, min_periods=n).mean()


def ema(close, n: int):
    """Standard EMA (k = 2 / (n + 1)), seeded with the first value; first n-1 points hidden."""
    out = close.ewm(span=n, adjust=False, min_periods=n).mean()
    return out


def wilder(series, n: int):
    """Wilder's smoothing (an EMA with alpha = 1/n), as used by RSI, ATR and ADX."""
    return series.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def rsi(close, n: int = 14):
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = wilder(gain, n)
    avg_loss = wilder(loss, n)
    rs = avg_gain / avg_loss
    out = 100 - 100 / (1 + rs)
    # No losses but some gains: RSI is 100 by definition (the division above gives inf). No gains and no
    # losses (the price did not move): 0 / 0, so RSI is undefined and stays missing rather than 100.
    out = out.where(~((avg_loss == 0) & (avg_gain > 0)), 100.0)
    return out.where(avg_gain.notna())


def macd(close, fast: int = 12, slow: int = 26, signal: int = 9):
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def bollinger(close, n: int = 20, k: float = 2.0):
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return mid, mid + k * sd, mid - k * sd


def true_range(high, low, close):
    prev = close.shift(1)
    a = (high - low).abs()
    b = (high - prev).abs()
    c = (low - prev).abs()
    if isinstance(a, pd.DataFrame):
        return np.maximum(np.maximum(a, b.fillna(0)), c.fillna(0)).where(a.notna())
    return pd.concat([a, b, c], axis=1).max(axis=1).where(a.notna())


def atr(high, low, close, n: int = 14):
    return wilder(true_range(high, low, close), n)


def adx(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14):
    """Returns (adx, plus_di, minus_di) for one stock."""
    up = high.diff()
    down = -low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    tr_s = wilder(true_range(high, low, close), n)
    plus_di = 100 * wilder(plus_dm, n) / tr_s
    minus_di = 100 * wilder(minus_dm, n) / tr_s
    total = plus_di + minus_di
    dx = (100 * (plus_di - minus_di).abs() / total).where(total != 0, 0.0)
    return wilder(dx, n), plus_di, minus_di


def supertrend(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 10, mult: float = 3.0):
    """Returns (line, direction) for one stock; direction is +1 in an uptrend, -1 in a downtrend."""
    a = atr(high, low, close, n).to_numpy()
    hl2 = ((high + low) / 2).to_numpy()
    c = close.to_numpy()
    upper = hl2 + mult * a
    lower = hl2 - mult * a
    size = len(c)
    line = np.full(size, np.nan)
    direction = np.zeros(size)
    f_upper = np.full(size, np.nan)
    f_lower = np.full(size, np.nan)
    started = False
    for i in range(size):
        if np.isnan(a[i]):
            continue
        if not started:
            f_upper[i], f_lower[i] = upper[i], lower[i]
            direction[i] = 1 if c[i] >= hl2[i] else -1
            started = True
        else:
            f_upper[i] = upper[i] if (upper[i] < f_upper[i - 1] or c[i - 1] > f_upper[i - 1]) else f_upper[i - 1]
            f_lower[i] = lower[i] if (lower[i] > f_lower[i - 1] or c[i - 1] < f_lower[i - 1]) else f_lower[i - 1]
            if direction[i - 1] == -1 and c[i] > f_upper[i]:
                direction[i] = 1
            elif direction[i - 1] == 1 and c[i] < f_lower[i]:
                direction[i] = -1
            else:
                direction[i] = direction[i - 1]
        line[i] = f_lower[i] if direction[i] == 1 else f_upper[i]
    return pd.Series(line, index=close.index), pd.Series(direction, index=close.index).where(~np.isnan(line))


def rolling_vwap(high, low, close, volume, n: int = 20):
    typical = (high + low + close) / 3
    pv = (typical * volume).rolling(n, min_periods=n).sum()
    v = volume.rolling(n, min_periods=n).sum()
    return (pv / v).where(v > 0)


def period_return(close, sessions: int):
    """Percent change over `sessions` trading days."""
    return (close / close.shift(sessions) - 1) * 100


def volatility(close, n: int = TRADING_DAYS):
    """Annualised standard deviation of daily log returns, in percent."""
    r = np.log(close / close.shift(1))
    return r.rolling(n, min_periods=max(20, n // 2)).std(ddof=1) * np.sqrt(TRADING_DAYS) * 100


def beta(stock_close, market_close: pd.Series, n: int = TRADING_DAYS):
    """Latest beta of each stock against the market over the last n sessions (a Series or float)."""
    sr = stock_close.pct_change(fill_method=None).tail(n)
    mr = market_close.pct_change(fill_method=None).reindex(sr.index)
    if isinstance(sr, pd.Series):
        both = pd.concat([sr, mr], axis=1).dropna()
        if len(both) < 60 or both.iloc[:, 1].var() == 0:
            return None
        return float(both.iloc[:, 0].cov(both.iloc[:, 1]) / both.iloc[:, 1].var())
    out = {}
    for col in sr.columns:
        both = pd.concat([sr[col], mr], axis=1).dropna()
        if len(both) < 60:
            out[col] = np.nan
            continue
        var = both.iloc[:, 1].var()
        out[col] = both.iloc[:, 0].cov(both.iloc[:, 1]) / var if var else np.nan
    return pd.Series(out)


def rs_score(close: pd.DataFrame) -> pd.Series:
    """Weighted return used for the relative-strength rank (latest row, one value per stock)."""
    last = close.iloc[-1]

    def ret(sessions: int) -> pd.Series:
        if len(close) <= sessions:
            return pd.Series(np.nan, index=close.columns)
        return last / close.iloc[-1 - sessions] - 1

    return 0.4 * ret(63) + 0.2 * ret(126) + 0.2 * ret(189) + 0.2 * ret(252)


def percentile_rank_1_99(scores: pd.Series) -> pd.Series:
    """Rank 1 (weakest) to 99 (strongest) across everything that has a score."""
    valid = scores.dropna()
    if valid.empty:
        return pd.Series(np.nan, index=scores.index)
    ranks = valid.rank(pct=True, method="average")
    scaled = (ranks * 99).round().clip(lower=1, upper=99)
    return scaled.reindex(scores.index)


def drawdown(close):
    return (close / close.cummax() - 1) * 100


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Daily bars -> weekly ('W') or monthly ('M'). Index must be a DatetimeIndex.
    Each bar is stamped with the last trading day it contains."""
    freq = {"W": "W-FRI", "M": "ME"}[rule]
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    for col in ("deliv_qty", "turnover"):
        if col in df.columns:
            agg[col] = "sum"
    stamp = pd.Series(df.index, index=df.index).resample(freq).last()
    out = df.resample(freq).agg(agg)
    out.index = stamp.reindex(out.index).to_numpy()
    out = out[out["close"].notna()]
    if "deliv_qty" in out.columns:
        out["deliv_pct"] = (out["deliv_qty"] / out["volume"] * 100).where(out["volume"] > 0)
    return out


def beta_matrix(close: pd.DataFrame, market_close: pd.Series, n: int = TRADING_DAYS, min_obs: int = 60) -> pd.Series:
    """Beta of every column against the market in one vectorised pass (same maths as `beta`)."""
    r = close.pct_change(fill_method=None).tail(n).to_numpy(dtype="float64")
    m = market_close.pct_change(fill_method=None).tail(n).to_numpy(dtype="float64")
    mask = ~np.isnan(r) & ~np.isnan(m)[:, None]
    count = mask.sum(axis=0).astype("float64")
    rz = np.where(mask, r, 0.0)
    mz = np.where(mask, m[:, None], 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_r = rz.sum(axis=0) / count
        mean_m = mz.sum(axis=0) / count
        cov = ((rz - mean_r * mask) * (mz - mean_m * mask)).sum(axis=0) / (count - 1)
        var = ((mz - mean_m * mask) ** 2).sum(axis=0) / (count - 1)
        out = cov / var
    out[(count < min_obs) | ~np.isfinite(out)] = np.nan
    return pd.Series(out, index=close.columns)


# ----------------------------------------------------------------------------- Technicals page
# Event detection for one stock. Inputs are sequences in session order (split/bonus-adjusted);
# results name sessions by position ("i") so the caller can attach dates. Nothing here reads storage.

CROSS_EPS = 1e-9         # two averages closer than this (relative) count as equal, not as a cross


def _arr(values) -> np.ndarray:
    return np.asarray(values, dtype="float64")


def atr_pct(high, low, close, n: int = 14):
    """ATR as a percentage of the close: the typical daily range in percent."""
    return (atr(high, low, close, n) / close * 100).where(close > 0)


def volume_multiple(volume, n: int = 20):
    """Volume divided by the average volume of the previous n sessions (the session itself excluded).
    Empty until n earlier sessions exist, and when that average is zero."""
    base = volume.shift(1).rolling(n, min_periods=n).mean()
    return (volume / base).where(base > 0)


def swing_points(high, low, window: int = 5) -> list[dict]:
    """Swing highs and lows. A swing high is a session whose high is above every high of the `window`
    sessions before it and not below any high of the `window` sessions after it (the first of equal
    highs wins); a swing low mirrors that with lows. The first and last `window` sessions cannot
    qualify, so a swing point is only known `window` sessions later. Flat prices have none."""
    h, lo = pd.Series(_arr(high)), pd.Series(_arr(low))
    if window < 1 or len(h) < 2 * window + 1:
        return []

    def before(s: pd.Series, how: str) -> pd.Series:
        return getattr(s.shift(1).rolling(window, min_periods=window), how)()

    def after(s: pd.Series, how: str) -> pd.Series:
        return getattr(s[::-1].shift(1).rolling(window, min_periods=window), how)()[::-1]

    is_high = (h > before(h, "max")) & (h >= after(h, "max"))
    is_low = (lo < before(lo, "min")) & (lo <= after(lo, "min"))
    out = [{"i": int(i), "kind": "high", "price": float(h.iloc[i])} for i in np.flatnonzero(is_high.to_numpy())]
    out += [{"i": int(i), "kind": "low", "price": float(lo.iloc[i])} for i in np.flatnonzero(is_low.to_numpy())]
    return sorted(out, key=lambda p: (p["i"], p["kind"]))


def cluster_levels(pivots: list[dict], tolerance_pct: float, min_touches: int = 2) -> list[dict]:
    """Group swing points into price levels. Walking up the prices, a swing point joins the current
    level while it is within `tolerance_pct` percent of that level's average so far; otherwise it starts
    a new one. A level's price is the average of its swing points; levels with fewer than
    `min_touches` are dropped. Returned from the lowest price to the highest."""
    if not pivots or not (tolerance_pct >= 0):
        return []
    groups: list[list[dict]] = []
    mean = 0.0
    for p in sorted(pivots, key=lambda x: x["price"]):
        if groups and p["price"] <= mean * (1 + tolerance_pct / 100):
            groups[-1].append(p)
            mean += (p["price"] - mean) / len(groups[-1])
        else:
            groups.append([p])
            mean = p["price"]
    levels = []
    for g in groups:
        if len(g) < min_touches:
            continue
        prices = [p["price"] for p in g]
        touches = sorted(p["i"] for p in g)
        levels.append({"price": sum(prices) / len(prices), "low": min(prices), "high": max(prices), "touches": len(g),
                       "highs": sum(1 for p in g if p["kind"] == "high"), "lows": sum(1 for p in g if p["kind"] == "low"),
                       "first_i": touches[0], "last_i": touches[-1], "touch_i": touches})
    return levels


def find_gaps(open_, high, low, close, min_pct: float = 0.0) -> list[dict]:
    """Opening gaps. A gap-up is an open above the previous session's high, a gap-down an open below
    its low. `gap_pct` is the open against the previous close, `beyond_pct` the open against that high
    or low (the edge). A gap is filled at the first session, the gap day included, that trades back to
    the edge; until then `remaining` is the part of the gap no trade has touched (edge, nearest price since).
    Gaps smaller than `min_pct` percent of the previous close are left out."""
    o, h, lo, c = _arr(open_), _arr(high), _arr(low), _arr(close)
    out: list[dict] = []
    for t in range(1, len(o)):
        if not (np.isfinite(o[t]) and np.isfinite(c[t - 1]) and c[t - 1] > 0):
            continue
        if np.isfinite(h[t - 1]) and o[t] > h[t - 1]:
            direction, edge = "up", h[t - 1]
            hit = np.flatnonzero(lo[t:] <= edge)
        elif np.isfinite(lo[t - 1]) and o[t] < lo[t - 1]:
            direction, edge = "down", lo[t - 1]
            hit = np.flatnonzero(h[t:] >= edge)
        else:
            continue
        gap_pct = (o[t] / c[t - 1] - 1) * 100
        if abs(gap_pct) < min_pct or edge <= 0:
            continue
        filled_i = int(t + hit[0]) if len(hit) else None
        remaining = None
        if filled_i is None:
            since = lo[t:] if direction == "up" else h[t:]
            since = since[np.isfinite(since)]
            if len(since):
                nearest = float(since.min() if direction == "up" else since.max())
                remaining = (float(edge), nearest) if direction == "up" else (nearest, float(edge))
        out.append({"i": t, "direction": direction, "edge": float(edge), "prev_close": float(c[t - 1]), "open": float(o[t]),
                    "gap_pct": float(gap_pct), "beyond_pct": float((o[t] / edge - 1) * 100),
                    "filled_i": filled_i, "sessions_to_fill": None if filled_i is None else filled_i - t,
                    "remaining": remaining})
    return out


def crossovers(fast, slow) -> list[dict]:
    """Sessions where `fast` moves from at-or-below `slow` to above it ("up"), or from at-or-above to
    below it ("down"). Both series must have a value on the session and on the one before. Values
    within one part in a billion of each other count as equal, so rounding noise is never a cross."""
    f, s = _arr(fast), _arr(slow)
    if len(f) < 2:
        return []
    with np.errstate(invalid="ignore"):
        gap = f - s
        eps = CROSS_EPS * np.abs(s)
        above, below = gap > eps, gap < -eps
        known = np.isfinite(gap)
    out = []
    for t in np.flatnonzero(known[1:] & known[:-1]) + 1:
        if above[t] and not above[t - 1]:
            out.append({"i": int(t), "direction": "up"})
        elif below[t] and not below[t - 1]:
            out.append({"i": int(t), "direction": "down"})
    return out


def breakouts(high, low, close, n: int) -> list[dict]:
    """Closes above the highest high of the previous `n` sessions ("up") or below their lowest low
    ("down"). Only the first session of a run is reported: the session before it did not close beyond
    its own previous-`n` extreme. Needs `n` earlier sessions. `level` is the extreme that was crossed."""
    h, lo, c = pd.Series(_arr(high)), pd.Series(_arr(low)), pd.Series(_arr(close))
    if len(c) <= n:
        return []
    prior_high = h.shift(1).rolling(n, min_periods=n).max()
    prior_low = lo.shift(1).rolling(n, min_periods=n).min()
    up = (c > prior_high).to_numpy()
    down = (c < prior_low).to_numpy()
    out = []
    for t in np.flatnonzero(up | down):
        if up[t] and not up[t - 1]:
            out.append({"i": int(t), "direction": "up", "level": float(prior_high.iloc[t])})
        elif down[t] and not down[t - 1]:
            out.append({"i": int(t), "direction": "down", "level": float(prior_low.iloc[t])})
    return out


def held_after(close, i: int, level: float, direction: str, sessions: int) -> bool | None:
    """Did a breakout hold: is the close `sessions` sessions after session `i` still beyond `level`?
    None when that session has not happened yet or has no close."""
    c = _arr(close)
    j = i + sessions
    if j >= len(c) or not np.isfinite(c[j]):
        return None
    return bool(c[j] > level) if direction == "up" else bool(c[j] < level)
