"""Post-earnings-announcement drift (PEAD): the pure maths, with no database access.

Everything here is deterministic and unit-tested with hand-checked numbers
(tests/test_pead_calc.py). The service layer (services/pead.py) feeds it real filings and prices.

Conventions
- Times are IST wall clock (decision 33). A trading calendar is a sorted list of session dates.
- Day 0 is the first session in which the result could be traded (see `day0`). Relative day k is
  the k-th session after Day 0 on the market calendar (negative = before).
- Returns are simple returns on split- and bonus-adjusted prices.
- Nothing returns NaN or Infinity: a value that cannot be computed is None with a reason.
"""
from __future__ import annotations

import bisect
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time

from .core import div, growth_pct, num

# NSE: the pre-open order session starts at 09:00 and continuous trading runs 09:15-15:30.
# A filing at or after 09:00 may reach the pre-open auction that sets the day's open, so the
# open of that day is NOT treated as a price that already knew the result (strict).
PRE_OPEN = time(9, 0)
MARKET_CLOSE = time(15, 30)

TIMING_CLASSES = ("pre_market", "during_market", "post_market", "weekend_holiday")
TIMING_LABELS = {
    "pre_market": "Pre-market", "during_market": "During market", "post_market": "Post-market",
    "weekend_holiday": "Weekend / holiday",
}


# --------------------------------------------------------------------------- Day 0

def timing_class(ts: datetime, sessions: Sequence[date]) -> str | None:
    """Classify a filing time against the session calendar.

    pre_market: a session day, before 09:00 · during_market: a session day, 09:00 to 15:29:59 ·
    post_market: a session day, at or after 15:30 · weekend_holiday: any time on a non-session day.
    None when the date is outside the calendar we hold (cannot tell a holiday from missing data).
    """
    if not sessions:
        return None
    d = ts.date()
    if d < sessions[0] or d > sessions[-1]:
        return None
    i = bisect.bisect_left(sessions, d)
    if i >= len(sessions) or sessions[i] != d:
        return "weekend_holiday"
    t = ts.time()
    if t < PRE_OPEN:
        return "pre_market"
    if t < MARKET_CLOSE:
        return "during_market"
    return "post_market"


def day0(ts: datetime, sessions: Sequence[date]) -> tuple[date | None, str | None, str | None]:
    """(Day 0, timing class, reason when Day 0 is unknown).

    Day 0 is the first session in which the news could be traded: the same session for a
    pre-market or in-market filing; the NEXT session for a post-market, weekend or holiday filing.
    A result filed after the close is never treated as tradable at that day's close.
    """
    cls = timing_class(ts, sessions)
    if cls is None:
        if sessions and ts.date() > sessions[-1]:
            return None, None, "filed after the last session loaded: Day 0 has not happened yet"
        return None, None, "filed before the first session in the price history"
    d = ts.date()
    if cls in ("pre_market", "during_market"):
        return d, cls, None
    i = bisect.bisect_right(sessions, d)
    if i >= len(sessions):
        return None, cls, "Day 0 is the next session, which has not happened yet"
    return sessions[i], cls, None


def entry_session(timing: str, mode: str) -> tuple[int, str]:
    """(relative day, price field) at which a trade on this result can first be made.

    mode "open": the Day 0 open, except for an in-market filing, whose Day 0 open came BEFORE the
    news: that moves to the Day +1 open. mode "close": the Day 0 close (for an in-market filing the
    exchange's post-close session trades at the closing price, after the news).
    """
    if mode == "open":
        return (1, "open") if timing == "during_market" else (0, "open")
    if mode == "close":
        return 0, "close"
    raise ValueError(f"unknown entry mode {mode!r}")


def knowledge_cutoff(d0: date, timing: str) -> datetime:
    """The latest moment information may be dated and still be used for a Day 0 decision."""
    if timing == "during_market":
        return datetime.combine(d0, MARKET_CLOSE)
    return datetime.combine(d0, PRE_OPEN)


# --------------------------------------------------------------------------- quarters

def quarter_index(d: date) -> int:
    """A running quarter number (calendar quarters; Indian fiscal quarters end on the same dates)."""
    return d.year * 4 + (d.month - 1) // 3


# --------------------------------------------------------------------------- SUE

SUE_WINDOW = 8          # year-on-year differences used for the standard deviation
SUE_MIN_HISTORY = 4     # at least this many of them
SUE_EXTREME = 10.0


@dataclass
class SueResult:
    value: float | None
    eps: float | None = None
    eps_year_ago: float | None = None
    change: float | None = None
    sigma: float | None = None
    n: int = 0
    history: list[tuple[int, float]] = field(default_factory=list)   # (quarter index, YoY difference)
    flags: list[str] = field(default_factory=list)
    reason: str | None = None


SUE_FLAG_TEXT = {
    "negative_base": "EPS a year ago was negative",
    "sign_change": "EPS changed sign from a year ago (loss to profit or profit to loss)",
    "near_zero_base": "EPS a year ago was close to zero",
    "short_history": "fewer than 8 earlier year-on-year changes were available",
    "extreme": f"|SUE| above {SUE_EXTREME:g}: the earlier changes were unusually steady, so treat the size with care",
}


def sue(eps_by_quarter: dict[int, float | None], q: int, window: int = SUE_WINDOW,
        min_history: int = SUE_MIN_HISTORY) -> SueResult:
    """Standardised unexpected earnings for quarter index `q`.

    SUE = (EPS_q - EPS_q-4) / sd(EPS_k - EPS_k-4 for the `window` quarters k = q-1 ... q-window),
    sample standard deviation, needing at least `min_history` of those differences. EPS must
    already be on one share base (split/bonus adjusted). Differences are well defined for
    negative EPS too, so loss-making companies get a SUE; negative, sign-changing and near-zero
    bases are flagged rather than hidden.
    """
    eps = num(eps_by_quarter.get(q))
    ya = num(eps_by_quarter.get(q - 4))
    res = SueResult(value=None, eps=eps, eps_year_ago=ya)
    if eps is None:
        res.reason = "EPS for this quarter is not available"
        return res
    if ya is None:
        res.reason = "EPS for the same quarter last year is not available"
        return res
    res.change = eps - ya
    for k in range(q - 1, q - window - 1, -1):
        a, b = num(eps_by_quarter.get(k)), num(eps_by_quarter.get(k - 4))
        if a is not None and b is not None:
            res.history.append((k, a - b))
    res.n = len(res.history)
    if res.n < min_history:
        res.reason = f"needs at least {min_history} earlier year-on-year EPS changes; {res.n} available"
        return res
    sigma = statistics.stdev(d for _, d in res.history)
    res.sigma = sigma
    if sigma <= 0 or not math.isfinite(sigma):
        res.reason = "earlier EPS changes did not vary, so surprise cannot be scaled"
        return res
    value = res.change / sigma
    res.value = value
    window_eps = [abs(v) for k in range(q - window, q) if (v := num(eps_by_quarter.get(k))) is not None]
    scale = statistics.fmean(window_eps) if window_eps else 0.0
    if ya < 0:
        res.flags.append("negative_base")
    if (ya < 0 <= eps) or (eps < 0 <= ya) or (ya == 0 and eps != 0):
        res.flags.append("sign_change")
    if abs(ya) < max(0.10, 0.05 * scale):
        res.flags.append("near_zero_base")
    if res.n < window:
        res.flags.append("short_history")
    if abs(value) > SUE_EXTREME:
        res.flags.append("extreme")
    return res


def adjust_eps(eps: float | None, filed: date, at: date, factors: Sequence[tuple[date, float]]) -> float | None:
    """Put an EPS reported on `filed` onto the share base in force on `at`.

    Indian accounting (Ind AS 33) restates EPS for a split or bonus that happens before the
    results are approved, so actions with ex-date on or before `filed` are already in the figure.
    Each later split/bonus up to and including `at` multiplies EPS by its price factor
    (for example 0.5 for a 1:1 bonus). Actions after `at` are not known at `at` and are ignored.
    """
    v = num(eps)
    if v is None:
        return None
    for ex, f in factors:
        if filed < ex <= at and f and f > 0:
            v *= f
    return v


# --------------------------------------------------------------------------- operating surprise

def margin_bps(num_now, den_now, num_prev, den_prev) -> float | None:
    """Change in a margin, in basis points (1 percentage point = 100 bps)."""
    a = div(num_now, den_now) if (num(den_now) or 0) > 0 else None
    b = div(num_prev, den_prev) if (num(den_prev) or 0) > 0 else None
    if a is None or b is None:
        return None
    return (a - b) * 10000.0


def growth_surprise(series: dict[int, float | None], q: int) -> dict:
    """YoY and QoQ growth for quarter q, measured against the company's own seasonal history.

    yoy_accel: this quarter's YoY growth minus the previous quarter's YoY growth (points).
    qoq_vs_season: this quarter's QoQ growth minus the median QoQ growth of the same fiscal
    quarter in up to three earlier years (points), so a seasonal jump is not mistaken for a surprise.
    """
    out: dict = {}
    now, ya, pq = series.get(q), series.get(q - 4), series.get(q - 1)
    out["yoy"], out["yoy_reason"] = growth_pct(now, ya)
    out["qoq"], out["qoq_reason"] = growth_pct(now, pq)
    prev_yoy, _ = growth_pct(series.get(q - 1), series.get(q - 5))
    out["yoy_prev"] = prev_yoy
    out["yoy_accel"] = (out["yoy"] - prev_yoy) if out["yoy"] is not None and prev_yoy is not None else None
    seasonal = []
    for y in (1, 2, 3):
        g, _ = growth_pct(series.get(q - 4 * y), series.get(q - 4 * y - 1))
        if g is not None:
            seasonal.append(g)
    out["qoq_season_norm"] = statistics.median(seasonal) if seasonal else None
    out["qoq_season_n"] = len(seasonal)
    out["qoq_vs_season"] = (out["qoq"] - out["qoq_season_norm"]
                            if out["qoq"] is not None and out["qoq_season_norm"] is not None else None)
    return out


def pat_excluding_exceptionals(pat, exceptional, pbt, tax) -> float | None:
    """Net profit with exceptional items taken out after tax.

    Exceptional items are stored with the sign they had in profit before tax (a gain is positive).
    Tax on them is approximated at the period's effective rate (tax / PBT, kept within 0-50%,
    25% when it cannot be measured).
    """
    p, e = num(pat), num(exceptional)
    if p is None:
        return None
    if e is None or e == 0:
        return p
    rate = div(tax, pbt)
    if rate is None or (num(pbt) or 0) <= 0:
        rate = 0.25
    rate = min(max(rate, 0.0), 0.5)
    return p - e * (1 - rate)


# --------------------------------------------------------------------------- returns

def span_returns(stock: Sequence[float | None], bench: Sequence[float | None]) -> list[tuple[float | None, float | None]]:
    """Per-session (stock return, benchmark return over the same span) on aligned calendars.

    `stock` and `bench` are closes on the same session list (None where there was no bar).
    On a session where the stock traded, its return runs from its previous traded close, and the
    benchmark's return is measured over that same span. A session the stock missed (suspension)
    gets (0, 0) if the stock trades again later, so a gap is neither lost nor double counted.
    Sessions before the first bar and after the last bar are (None, None).
    """
    n = len(stock)
    traded = [i for i, c in enumerate(stock) if num(c) is not None and (c or 0) > 0]
    out: list[tuple[float | None, float | None]] = [(None, None)] * n
    if not traded:
        return out
    first, last = traded[0], traded[-1]
    prev = first
    for i in range(first + 1, last + 1):
        c = num(stock[i])
        if c is None or c <= 0:
            out[i] = (0.0, 0.0)
            continue
        rs = c / float(stock[prev]) - 1.0  # type: ignore[arg-type]
        b0, b1 = num(bench[prev]), num(bench[i])
        rb = (b1 / b0 - 1.0) if b0 and b1 is not None else None
        out[i] = (rs, rb)
        prev = i
    return out


@dataclass
class MarketModel:
    alpha: float
    beta: float
    n: int
    resid_sd: float


MM_MIN_OBS = 100


def market_model(pairs: Sequence[tuple[float | None, float | None]], min_obs: int = MM_MIN_OBS) -> MarketModel | None:
    """OLS of stock return on market return: r_s = alpha + beta * r_m + e (sessions with both)."""
    xs, ys = [], []
    for rs, rm in pairs:
        if rs is not None and rm is not None:
            xs.append(rm)
            ys.append(rs)
    n = len(xs)
    if n < min_obs:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    beta = sxy / sxx
    alpha = my - beta * mx
    resid = [y - alpha - beta * x for x, y in zip(xs, ys, strict=True)]
    resid_sd = math.sqrt(sum(e * e for e in resid) / (n - 2)) if n > 2 else 0.0
    return MarketModel(alpha=alpha, beta=beta, n=n, resid_sd=resid_sd)


def abnormal(rs: float | None, rb: float | None, mm: MarketModel | None = None) -> float | None:
    """Benchmark-adjusted (mm None) or market-model abnormal return for one session."""
    if rs is None or rb is None:
        return None
    if mm is None:
        return rs - rb
    return rs - (mm.alpha + mm.beta * rb)


def window_car(ar: dict[int, float | None], start: int, end: int) -> float | None:
    """Sum of abnormal returns over relative days start..end inclusive; None if any is missing
    (for example the stock stopped trading inside the window)."""
    total = 0.0
    for k in range(start, end + 1):
        v = ar.get(k)
        if v is None:
            return None
        total += v
    return total


WINDOWS: list[tuple[str, int, int]] = [
    ("d0", 0, 0), ("d1", 1, 1), ("d2_5", 2, 5), ("d2_20", 2, 20), ("d2_60", 2, 60), ("d2_120", 2, 120),
]
WINDOW_LABELS = {"d0": "Day 0", "d1": "Day +1", "d2_5": "+2 to +5", "d2_20": "+2 to +20", "d2_60": "+2 to +60",
                 "d2_120": "+2 to +120"}
SNAPSHOTS = [5, 10, 20, 40, 60]     # CAR from Day 0 to T


Z95 = 1.959963984540054


def aar_car(ar_by_event: Sequence[dict[int, float | None]], days: Sequence[int]) -> list[dict]:
    """Average abnormal return and cumulative abnormal return curve with a 95% band.

    For each day t in `days` (consecutive relative days):
      AAR(t)  = mean over events of AR_i(t) (events with a value that day)
      CAR_i(t)= AR_i(days[0]) + ... + AR_i(t); an event leaves the sample from its first missing day
      CAR(t)  = mean of CAR_i(t) over the events still in the sample
      band    = CAR(t) +/- 1.96 x sd(CAR_i(t)) / sqrt(n_t)   (cross-sectional standard error)
    """
    cum: list[float | None] = [0.0] * len(ar_by_event)
    out = []
    for t in days:
        ars = []
        for i, ev in enumerate(ar_by_event):
            v = ev.get(t)
            if v is not None:
                ars.append(v)
            c = cum[i]
            cum[i] = None if (c is None or v is None) else c + v
        cars = [c for c in cum if c is not None]
        n = len(cars)
        row: dict = {"day": t, "n": n, "n_ar": len(ars),
                     "aar": statistics.fmean(ars) if ars else None,
                     "car": statistics.fmean(cars) if cars else None,
                     "se": None, "lo": None, "hi": None, "t": None}
        if n >= 2:
            se = statistics.stdev(cars) / math.sqrt(n)
            row["se"] = se
            row["lo"] = row["car"] - Z95 * se
            row["hi"] = row["car"] + Z95 * se
            row["t"] = (row["car"] / se) if se > 0 else None
        out.append(row)
    return out


def mean_with_t(values: Sequence[float | None]) -> dict:
    """Mean, cross-sectional t-statistic and count of the values that exist."""
    xs = [x for v in values if (x := num(v)) is not None]
    n = len(xs)
    if not n:
        return {"mean": None, "median": None, "t": None, "n": 0, "positive_pct": None}
    mean = statistics.fmean(xs)
    t = None
    if n >= 2:
        sd = statistics.stdev(xs)
        t = mean / (sd / math.sqrt(n)) if sd > 0 else None
    return {"mean": mean, "median": statistics.median(xs), "t": t, "n": n,
            "positive_pct": 100.0 * sum(1 for x in xs if x > 0) / n}


def deciles(values: Sequence[float | None]) -> list[int | None]:
    """Decile (1 = lowest ... 10 = highest) of each value by rank within the given sample."""
    idx = [i for i, v in enumerate(values) if num(v) is not None]
    order = sorted(idx, key=lambda i: (float(values[i]), i))  # type: ignore[arg-type]
    n = len(order)
    out: list[int | None] = [None] * len(values)
    for rank, i in enumerate(order):
        out[i] = min(10, rank * 10 // n + 1) if n else None
    return out


# --------------------------------------------------------------------------- stage and score

STAGES = {
    "base": "Base: no recent result, or the drift has faded or reversed",
    "day0": "Day-0 trigger: the result has just been traded (Day 0 or Day +1)",
    "drift": "Active drift: 2-60 sessions after Day 0, price moving with the surprise and not stretched",
    "extended": "Extended: moving with the surprise but more than 15% from its 20-day average",
}
STAGE_DRIFT_MAX = 60
STAGE_EXTENDED_PCT = 15.0


def stage(sessions_since: int | None, surprise_sign: int, car_so_far: float | None,
          dist_from_sma20_pct: float | None) -> str:
    """Transparent stage tag for the latest result of a company (rules in STAGES)."""
    if sessions_since is None or sessions_since < 0:
        return "base"
    if sessions_since <= 1:
        return "day0"
    if sessions_since > STAGE_DRIFT_MAX or car_so_far is None or surprise_sign == 0:
        return "base"
    if (car_so_far > 0) != (surprise_sign > 0) or car_so_far == 0:
        return "base"
    if dist_from_sma20_pct is not None and surprise_sign * dist_from_sma20_pct > STAGE_EXTENDED_PCT:
        return "extended"
    return "drift"


PEAD_COMPONENTS: dict[str, str] = {
    "surprise": "Surprise strength: percentile of SUE",
    "revenue": "Revenue acceleration: percentile of the change in revenue YoY growth",
    "quality": "Earnings quality: exceptional items small, and operating cash flow backing profit",
    "margin": "Margin improvement: percentile of the YoY change in EBITDA margin",
    "reaction": "Price and volume reaction: average percentile of Day 0 abnormal return and volume ratio",
    "liquidity": "Liquidity: percentile of the 20-session average traded value",
    "strength": "Relative strength: percentile of the 60-session return versus the Nifty 500 before Day 0",
    "history": "Own history: percentile of the company's average +2 to +20 drift after earlier results",
}
DEFAULT_PEAD_WEIGHTS: dict[str, float] = {
    "surprise": 25, "revenue": 10, "quality": 10, "margin": 10, "reaction": 15, "liquidity": 10, "strength": 10,
    "history": 10,
}


def percentile_ranks(values: Sequence[float | None]) -> list[float | None]:
    """0-100 percentile of each value within the sample (ties share the average rank)."""
    idx = [i for i, v in enumerate(values) if num(v) is not None]
    n = len(idx)
    out: list[float | None] = [None] * len(values)
    if n == 0:
        return out
    if n == 1:
        out[idx[0]] = 50.0
        return out
    order = sorted(idx, key=lambda i: float(values[i]))  # type: ignore[arg-type]
    pos = 0
    while pos < n:
        end = pos
        while end + 1 < n and float(values[order[end + 1]]) == float(values[order[pos]]):  # type: ignore[arg-type]
            end += 1
        rank = (pos + end) / 2.0
        for j in range(pos, end + 1):
            out[order[j]] = 100.0 * rank / (n - 1)
        pos = end + 1
    return out


def quality_score(exceptional_share_pct: float | None, cfo_to_pat: float | None) -> float | None:
    """0-100: half for small exceptional items (full marks under 10% of PBT, none from 50%),
    half for cash backing (CFO / PAT of the latest year: full marks at 1 or more, none at 0)."""
    parts = []
    if exceptional_share_pct is not None:
        e = abs(exceptional_share_pct)
        parts.append(100.0 if e <= 10 else 0.0 if e >= 50 else 100.0 * (50 - e) / 40)
    if cfo_to_pat is not None:
        parts.append(max(0.0, min(1.0, cfo_to_pat)) * 100.0)
    return statistics.fmean(parts) if parts else None


def pead_score(components: dict[str, float | None], weights: dict[str, float]) -> tuple[float | None, dict]:
    """Weighted average of the 0-100 components that exist; missing ones are left out and the rest
    re-weighted. Needs components carrying at least half of the total weight."""
    total_w = sum(max(0.0, float(weights.get(k, 0))) for k in PEAD_COMPONENTS)
    used = {k: v for k, v in components.items() if v is not None and weights.get(k, 0) > 0}
    used_w = sum(float(weights[k]) for k in used)
    detail: dict = {"weights_total": total_w, "weights_used": used_w,
              "missing": [k for k in PEAD_COMPONENTS if components.get(k) is None and weights.get(k, 0) > 0]}
    if total_w <= 0 or used_w < total_w / 2:
        detail["reason"] = "components carrying less than half of the weight are available"
        return None, detail
    score = sum(float(v) * float(weights[k]) for k, v in used.items()) / used_w
    return score, detail
