"""Group indices and stage analysis (basing, advancing, topping, declining).

A group (a sector or an industry) is turned into one index from its members' adjusted daily returns, and the
index is read against its own 150-session (30-week) average. The rules describe where the price has been; they
are not a forecast.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MA_SESSIONS = 150            # 30 weeks of 5 sessions
SLOPE_SESSIONS = 20          # the average now against the average four weeks ago
SLOPE_FLAT_PCT = 1.0         # a change within +/- 1% over those four weeks counts as flat
MIN_MEMBERS = 3
MAX_GAP_SESSIONS = 5         # a stock that did not trade keeps its last close for at most this many sessions

STAGES: dict[int, dict[str, str]] = {
    1: {"name": "Basing", "rule": "After a decline: no longer both below the average and with the average falling, but not yet advancing."},
    2: {"name": "Advancing", "rule": "Index above its 150-session average, and the average is rising."},
    3: {"name": "Topping", "rule": "After an advance: no longer both above the average and with the average rising, but not yet declining."},
    4: {"name": "Declining", "rule": "Index below its 150-session average, and the average is falling."},
}


def member_returns(closes: pd.DataFrame, breaks: dict[str, list] | None = None) -> pd.DataFrame:
    """Daily returns (fractions), one column per member. Days listed in `breaks` (recording problems and
    unadjusted corporate actions, not trading) are left out as NaN."""
    filled = closes.where(closes > 0).ffill(limit=MAX_GAP_SESSIONS)
    out = filled / filled.shift(1) - 1.0
    for member, days in (breaks or {}).items():
        if member in out.columns:
            out.loc[out.index.isin(pd.DatetimeIndex(days)), member] = np.nan
    return out


def group_index(returns: pd.DataFrame, weights: pd.DataFrame | None = None, min_members: int = MIN_MEMBERS) -> pd.Series:
    """Index level (first level 100) from members' daily returns. Equal weight, rebalanced daily, unless `weights`
    (each member's value at the previous close) is given. A day with fewer than `min_members` returns has no
    index return: the index starts after the last such day, so it never bridges a hole."""
    have = returns.notna()
    if weights is not None:
        have &= weights.notna() & (weights > 0)
        w = weights.where(have)
        daily = (returns.where(have) * w).sum(axis=1) / w.sum(axis=1).replace(0, np.nan)
    else:
        daily = returns.mean(axis=1)
    enough = have.sum(axis=1) >= min_members
    bad = np.flatnonzero(~enough.to_numpy())
    start = int(bad[-1]) + 1 if len(bad) else 0
    daily = daily.iloc[start:]
    if daily.empty:
        return pd.Series(dtype=float)
    level = (1.0 + daily).cumprod() * 100.0
    if start > 0:                                       # the close before the first return is the base
        level = pd.concat([pd.Series([100.0], index=[returns.index[start - 1]]), level])
    return level


def group_return(returns_pct, market_caps) -> float | None:
    """Percent change in the total value of a group held from the start of the period to today.

    Each member's starting value is worked back from today's (value / (1 + return)). Averaging the returns by
    today's value instead would count the biggest risers at their risen size and overstate the group."""
    r, end = np.asarray(returns_pct, dtype=float) / 100.0, np.asarray(market_caps, dtype=float)
    ok = np.isfinite(r) & np.isfinite(end) & (end > 0) & (r > -1.0)
    if not ok.any():
        return None
    start = end[ok] / (1.0 + r[ok])
    return float((end[ok].sum() / start.sum() - 1.0) * 100.0)


def moving_average(level: pd.Series) -> pd.Series:
    return level.rolling(MA_SESSIONS, min_periods=MA_SESSIONS).mean()


def week_ends(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The last session of each calendar week (for the current week, the latest session so far)."""
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby(index.to_period("W-SUN")).last())


def classify(level: float, average: float, slope_pct: float, previous: int | None) -> int | None:
    """Stage at one week end, given the stage before it. None until a first clear advance or decline."""
    if not all(np.isfinite(x) for x in (level, average, slope_pct)):
        return previous
    if level > average and slope_pct > SLOPE_FLAT_PCT:
        return 2
    if level < average and slope_pct < -SLOPE_FLAT_PCT:
        return 4
    if previous in (2, 3):
        return 3
    if previous in (4, 1):
        return 1
    return None


def weekly_stages(level: pd.Series) -> pd.DataFrame:
    """Week-end table: level, average, slope_pct, stage."""
    cols = ["level", "average", "slope_pct", "stage"]
    if level.empty:
        return pd.DataFrame(columns=cols)
    ma = moving_average(level)
    slope = (ma / ma.shift(SLOPE_SESSIONS) - 1.0) * 100.0
    ends = week_ends(pd.DatetimeIndex(level.index))
    out = pd.DataFrame({"level": level, "average": ma, "slope_pct": slope}).loc[ends]
    stage: int | None = None
    found: list[int | None] = []
    for lv, av, sl in zip(out["level"], out["average"], out["slope_pct"], strict=True):
        stage = classify(float(lv), float(av), float(sl), stage)
        found.append(stage)
    out["stage"] = pd.Series(found, index=out.index, dtype=object)
    return out


def current_stage(level: pd.Series) -> dict:
    """Latest stage, how many weeks it has lasted (this week included) and the figures behind it."""
    t = weekly_stages(level)
    empty = {"stage": None, "weeks": None, "since": None, "at_least": False, "average": None, "slope_pct": None, "distance_pct": None}
    if t.empty or not np.isfinite(float(t["average"].iloc[-1])) or not np.isfinite(float(t["slope_pct"].iloc[-1])):
        return {**empty, "reason": f"Needs {MA_SESSIONS + SLOPE_SESSIONS} sessions of prices for at least {MIN_MEMBERS} companies"}
    last = t.iloc[-1]
    figures = {"average": float(last["average"]), "slope_pct": float(last["slope_pct"]),
               "distance_pct": (float(last["level"]) / float(last["average"]) - 1.0) * 100.0}
    now = last["stage"]
    if now is None:
        return {**empty, **figures, "reason": "No clear advance or decline yet in the prices loaded, so it cannot be told whether this is a base or a top"}
    stages = list(t["stage"])
    n = 0
    while n < len(stages) and stages[-1 - n] == now:
        n += 1
    # The run reaches the first week that could be read at all: it may have begun earlier.
    first_readable = int(np.flatnonzero(np.isfinite(t["slope_pct"].to_numpy(dtype=float)))[0])
    return {"stage": int(now), "weeks": n, "since": t.index[-n].date().isoformat(), "at_least": len(stages) - n <= first_readable,
            **figures, "reason": None}
