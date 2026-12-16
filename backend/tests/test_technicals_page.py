"""The Technicals page: the event maths on small hand-checked series, then the service and its routes over
a small synthetic market built inside an empty test database.

The prices here are invented test inputs that exist only in this temporary database; they check the rules
(swing points and levels, gaps and their fills, crossovers, breakouts, data breaks, trading halts, zero
volume, too little history, flat prices), not any real company.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from marketlens.calc import technicals as T

# ============================================================================ the maths, by hand


def test_swing_points_by_hand():
    #        0  1  2   3  4  5  6  7   8  9 10
    high = [5, 6, 9, 7, 6, 5, 6, 8, 8, 6, 5]
    low = [4, 5, 8, 6, 5, 2, 5, 7, 7, 5, 4]
    pivots = T.swing_points(high, low, window=2)
    # Session 2 is the peak of 0..4; session 5 is the trough of 3..7; of the two equal highs at 7 and 8 the first wins.
    assert pivots == [{"i": 2, "kind": "high", "price": 9.0}, {"i": 5, "kind": "low", "price": 2.0},
                      {"i": 7, "kind": "high", "price": 8.0}]
    # The first and last `window` sessions can never qualify, however extreme.
    assert T.swing_points([9, 1, 1, 1, 9], [8, 0, 0, 0, 8], window=2) == []


def test_swing_points_edge_cases():
    assert T.swing_points([10.0] * 30, [9.0] * 30, window=5) == []            # flat prices: no turning points
    assert T.swing_points([1, 2, 3], [0, 1, 2], window=5) == []               # too little history
    high = [5, 6, 9, np.nan, 6, 5, 6, 8, 7, 6, 5]                             # a missing value blocks its neighbours only
    low = [4, 5, 8, np.nan, 5, 2, 5, 7, 6, 5, 4]
    assert [p["i"] for p in T.swing_points(high, low, window=2)] == [7]


def test_cluster_levels_by_hand():
    pivots = [{"i": 3, "kind": "high", "price": 100.0}, {"i": 9, "kind": "low", "price": 100.4},
              {"i": 12, "kind": "high", "price": 101.0}, {"i": 20, "kind": "low", "price": 90.0}]
    levels = T.cluster_levels(pivots, tolerance_pct=0.5, min_touches=2)
    # 100.4 is within 0.5% of 100 (limit 100.5) and joins it: average 100.2. 101 is above 100.2 x 1.005 = 100.701,
    # so it starts its own level, which like 90 has a single touch and is dropped.
    assert len(levels) == 1
    lv = levels[0]
    assert lv["price"] == pytest.approx(100.2) and lv["touches"] == 2 and (lv["highs"], lv["lows"]) == (1, 1)
    assert (lv["first_i"], lv["last_i"], lv["touch_i"]) == (3, 9, [3, 9]) and (lv["low"], lv["high"]) == (100.0, 100.4)
    singles = T.cluster_levels(pivots, tolerance_pct=0.5, min_touches=1)
    assert [round(x["price"], 2) for x in singles] == [90.0, 100.2, 101.0]     # lowest first
    assert T.cluster_levels([], 0.5) == [] and T.cluster_levels(pivots, float("nan")) == []


def test_gaps_by_hand():
    #         0    1    2    3    4    5    6
    open_ = [100, 100, 104, 105, 104, 97, 98]
    high = [101, 102, 106, 106, 105, 98, 99]
    low = [99, 99, 103, 104, 101, 96, 97]
    close = [100, 101, 105, 105, 102, 97, 98]
    gaps = T.find_gaps(open_, high, low, close)
    assert [(g["i"], g["direction"]) for g in gaps] == [(2, "up"), (5, "down")]
    up, down = gaps
    # Session 2 opens at 104 above session 1's high of 102: +2.97% on the close of 101, +1.96% beyond the high.
    assert up["edge"] == 102 and up["gap_pct"] == pytest.approx((104 / 101 - 1) * 100) and up["beyond_pct"] == pytest.approx((104 / 102 - 1) * 100)
    # Lows since: 103, 104, 101. Session 4 trades down to 101, through the edge at 102: filled two sessions later.
    assert up["filled_i"] == 4 and up["sessions_to_fill"] == 2 and up["remaining"] is None
    # Session 5 opens at 97 below session 4's low of 101. Highs since are 98 and 99: never back to 101, so 99..101 is still open.
    assert down["edge"] == 101 and down["filled_i"] is None and down["remaining"] == (99.0, 101.0)
    assert down["gap_pct"] == pytest.approx((97 / 102 - 1) * 100)
    # A size filter on the gap against the previous close keeps only the larger one.
    assert [g["i"] for g in T.find_gaps(open_, high, low, close, min_pct=4.0)] == [5]


def test_gaps_edge_cases():
    flat = [50.0] * 12
    assert T.find_gaps(flat, flat, flat, flat) == []                           # flat prices
    assert T.find_gaps([10], [11], [9], [10]) == []                            # one session
    # A gap that trades back through the edge on its own day is filled at once (0 sessions).
    same_day = T.find_gaps([100, 104], [101, 105], [99, 100.5], [100, 104])
    assert same_day[0]["filled_i"] == 1 and same_day[0]["sessions_to_fill"] == 0
    # A missing previous close or open never produces a gap or an error.
    assert T.find_gaps([100, np.nan, 110], [101, np.nan, 111], [99, np.nan, 109], [100, np.nan, 110]) == []


def test_volume_multiple_by_hand():
    v = pd.Series([100.0] * 20 + [300.0, 0.0, 50.0])
    m = T.volume_multiple(v, 20)
    assert m.iloc[:20].isna().all()                                            # fewer than 20 earlier sessions
    assert m.iloc[20] == pytest.approx(3.0)                                    # 300 against an average of 100
    assert m.iloc[21] == 0.0                                                   # a zero-volume day is 0x, not missing
    assert m.iloc[22] == pytest.approx(50 / ((18 * 100 + 300 + 0) / 20))       # the average includes the zero day
    assert T.volume_multiple(pd.Series([0.0] * 25), 20).isna().all()           # no volume to compare with: empty, never infinite


def test_crossovers_by_hand():
    slow = [2.0] * 8
    fast = [np.nan, 1, 1, 3, 3, 2, 1, 1]
    # 1 -> 3 crosses above at session 3; 3 -> 2 only touches (equal is not below); 2 -> 1 goes below at session 6.
    assert T.crossovers(fast, slow) == [{"i": 3, "direction": "up"}, {"i": 6, "direction": "down"}]
    assert T.crossovers([5.0] * 10, [5.0] * 10) == []                          # flat and equal
    assert T.crossovers([1.0], [2.0]) == [] and T.crossovers([], []) == []
    # Rounding noise around equality is not a cross.
    noisy = [10.05 + (1e-13 if i % 2 else -1e-13) for i in range(10)]
    assert T.crossovers(noisy, [10.05] * 10) == []
    # A value is needed on both sides of the session: nothing is reported across a hole.
    assert T.crossovers([1, np.nan, 3, 3], [2, 2, 2, 2]) == []


def test_breakouts_and_holding_by_hand():
    #        0   1   2   3   4   5   6   7   8   9
    high = [10, 11, 10, 11, 13, 14, 12, 11, 9, 8]
    low = [9, 10, 9, 10, 11, 12, 10, 9, 7, 6]
    close = [10, 10, 10, 11, 12.5, 13, 11, 10, 8, 7]
    found = T.breakouts(high, low, close, n=3)
    # Session 4 closes at 12.5 above the highest high of sessions 1..3 (11): a breakout. Session 5 also closes above
    # its previous three highs (13) but continues the run, so it is not listed again.
    # Session 8 closes at 8 below the lowest low of sessions 5..7 (9): a breakdown; session 9 continues it.
    assert found == [{"i": 4, "direction": "up", "level": 11.0}, {"i": 8, "direction": "down", "level": 9.0}]
    assert T.held_after(close, 4, 11.0, "up", 1) is True                       # 13 is still above 11
    assert T.held_after(close, 4, 11.0, "up", 2) is False                      # 11 is not above 11
    assert T.held_after(close, 4, 11.0, "up", 6) is None                       # that session has not happened
    assert T.held_after(close, 8, 9.0, "down", 1) is True
    assert T.breakouts(high[:3], low[:3], close[:3], n=3) == []                # needs n earlier sessions
    assert T.breakouts([5.0] * 30, [5.0] * 30, [5.0] * 30, n=20) == []         # flat prices never break out


def test_atr_pct_by_hand():
    close = pd.Series([100.0] * 20)
    value = T.atr_pct(close + 1, close - 1, close)                             # every true range is 2 on a price of 100
    assert value.iloc[:13].isna().all() and value.iloc[-1] == pytest.approx(2.0)


# ============================================================================ a synthetic market

WAVE, DEMR, BRK, GAPU, GOLD, DEMT, SME1, THIN, FALL, TINY, FLAT, NONE = (
    "INE000W01011", "INE000D01011", "INE000B01011", "INE000G01011", "INE000C01011", "INE000T01011",
    "INE000S01011", "INE000H01011", "INE000F01011", "INE000Y01011", "INE000L01011", "INE000N01011")
SYMBOL = {WAVE: "WAVE", DEMR: "DEMR", BRK: "BRK", GAPU: "GAPU", GOLD: "GOLD", DEMT: "DEMT", SME1: "SME1", THIN: "THIN",
          FALL: "FALL", TINY: "TINY", FLAT: "FLAT", NONE: "NONE"}
GAP_DAY, ZERO_VOL_DAY, HALT = 70, 65, range(120, 128)       # WAVE: a planted gap-up, a day without volume, eight missing sessions
DEMERGER_DAY, DEMR_GAP = 200, 150                           # DEMR: an unadjusted demerger; a gap before it that never fills


def gold_path(n: int) -> list[float]:
    return [100 - 0.1 * t if t < 230 else 77 + 0.3 * (t - 230) for t in range(n)]


def golden_cross_index(p: list[float]) -> int:
    def sma(i: int, n: int) -> float:
        return sum(p[i - n + 1:i + 1]) / n

    return next(i for i in range(200, len(p)) if sma(i, 50) > sma(i, 200) and sma(i - 1, 50) <= sma(i - 1, 200))


CROSS = golden_cross_index(gold_path(500))                   # 280 by hand: the 50-session average overtakes the 200
SESSIONS = CROSS + 3                                         # so the cross is two sessions before the latest one


def calendar() -> list[date]:
    out, d = [], date(2025, 1, 1)
    while len(out) < SESSIONS:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def make_bars(isin: str, closes: list[float], *, series: str = "EQ", volume: float = 200_000, skip=(), opens: dict | None = None,
              volumes: dict | None = None, count: int | None = None) -> list[dict]:
    """open = previous close unless given; high and low are one rupee outside the open-close range."""
    cal = calendar()
    rows, prev = [], None
    for t, close in enumerate(closes[:count] if count else closes):
        if t in skip:
            continue
        o = (opens or {}).get(t, prev if prev is not None else close)
        vol = (volumes or {}).get(t, volume)
        rows.append({"isin": isin, "exchange": "NSE", "date": cal[t], "symbol": SYMBOL[isin], "series": series, "open": o,
                     "high": max(o, close) + 1, "low": min(o, close) - 1, "close": close, "last": close, "prev_close": prev,
                     "volume": int(vol), "turnover": close * vol, "trades": 100, "deliv_qty": int(vol // 2), "deliv_pct": 50.0,
                     "source": "test", "retrieved_at": datetime(2026, 3, 1), "status": "reported"})
        prev = close
    return rows


def wave(amplitude: float = 5.0, drift: float = 0.0) -> list[float]:
    return [100 + drift * t + amplitude * math.sin(t / 8) for t in range(SESSIONS)]


def _insert(cur, table: str, rows: list[dict]) -> None:
    df = pd.DataFrame(rows)
    cur.register("tmp_df", df)
    cur.execute(f"INSERT INTO {table} BY NAME SELECT * FROM tmp_df")
    cur.unregister("tmp_df")


def wave_bars() -> list[dict]:
    p = wave()
    closes = [p[t] + 6 if GAP_DAY <= t <= GAP_DAY + 2 else p[t] for t in range(SESSIONS)]
    plain = make_bars(WAVE, closes)
    high = {t: plain[t]["high"] for t in range(SESSIONS)}
    low = {t: plain[t]["low"] for t in range(SESSIONS)}
    opens = {GAP_DAY: high[GAP_DAY - 1] + 2, HALT.stop: low[HALT.start - 1] - 2}
    return make_bars(WAVE, closes, skip=HALT, opens=opens, volumes={ZERO_VOL_DAY: 0, GAP_DAY: 600_000})


def demr_bars() -> list[dict]:
    p = wave()
    closes = []
    for t in range(SESSIONS):
        c = p[t] + (10 if DEMR_GAP <= t < DEMERGER_DAY else 0)
        closes.append(c * 0.6 if t >= DEMERGER_DAY else c)
    plain = make_bars(DEMR, closes)
    return make_bars(DEMR, closes, opens={DEMR_GAP: plain[DEMR_GAP - 1]["high"] + 3, DEMERGER_DAY: closes[DEMERGER_DAY]})


@pytest.fixture()
def market(fresh_db):
    from marketlens.db import duck

    cur = duck.cursor()
    cal = calendar()
    last = SESSIONS - 1
    names = ", ".join(f"('{isin}', '{sym}', '{sym.title()} Test Ltd', 'active', '{'sme' if isin == SME1 else 'equity'}')"
                      for isin, sym in SYMBOL.items())
    cur.execute(f"INSERT INTO securities (isin, nse_symbol, name, status, instrument) VALUES {names}")
    calm = wave(1.0, drift=0.01)          # a slow rise keeps the 50-session average clear of the 200: no chance crosses
    bars = wave_bars() + demr_bars()
    bars += make_bars(BRK, calm[:last] + [110.0], volumes={last: 1_000_000})                 # first close above a year's range, 5x volume
    gap_open = max(calm[last - 1], calm[last - 2]) + 1 + 3                                    # 3 above the previous high
    bars += make_bars(GAPU, calm[:last] + [gap_open + 1], opens={last: gap_open}, volumes={last: 600_000})
    bars += make_bars(GOLD, gold_path(SESSIONS))
    bars += make_bars(DEMT, calm[:last] + [calm[last] * 0.6], opens={last: calm[last] * 0.6}, volumes={last: 900_000})
    bars += make_bars(SME1, calm[:last] + [gap_open + 1], opens={last: gap_open}, series="SM")
    bars += make_bars(THIN, calm[:last] + [gap_open + 1], opens={last: gap_open}, volume=100, volumes={last: 300})
    bars += make_bars(FALL, [200 - 0.3 * t for t in range(SESSIONS)])
    tiny = make_bars(TINY, calm, count=SESSIONS)[-10:]                                        # listed ten sessions ago
    tiny[0]["prev_close"] = None
    bars += tiny
    bars += make_bars(FLAT, [50.0] * SESSIONS)
    _insert(cur, "price_bars", bars)
    actions = [{"isin": isin, "ex_date": cal[day], "purpose_raw": "DEMERGER", "symbol": SYMBOL[isin], "exchange": "NSE", "series": "EQ",
                "action_type": "demerger", "source": "test", "retrieved_at": datetime(2026, 3, 1), "status": "reported"}
               for isin, day in ((DEMR, DEMERGER_DAY), (DEMT, last))]
    _insert(cur, "corporate_actions", actions)
    return {"cal": cal, "last": last, "bars": {isin: [b for b in bars if b["isin"] == isin] for isin in SYMBOL}}


def _no_bad_numbers(obj) -> None:
    """Nothing the page receives may be NaN or infinite: missing is null."""
    if isinstance(obj, float):
        assert math.isfinite(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _no_bad_numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            _no_bad_numbers(v)


# ============================================================================ one stock

def test_analysis_gap_fill_zero_volume_and_halt(market):
    from marketlens.services import technicals as S

    cal, bars = market["cal"], {b["date"]: b for b in market["bars"][WAVE]}
    a = S.analysis(WAVE, "all")
    _no_bad_numbers(a)
    assert a["available"] and a["exchange"] == "NSE" and a["as_of"] == cal[-1].isoformat() and a["freshness"] == "end-of-day"
    assert a["sessions"] == SESSIONS - len(HALT) and a["status"] == "reported" and a["data_breaks"] == []
    gaps = {g["date"]: g for g in a["gaps"]["rows"]}
    assert set(gaps) == {cal[GAP_DAY].isoformat(), cal[HALT.stop].isoformat()}             # the two planted gaps and nothing else

    up = gaps[cal[GAP_DAY].isoformat()]
    before, day = bars[cal[GAP_DAY - 1]], bars[cal[GAP_DAY]]
    assert up["direction"] == "up" and up["edge"] == pytest.approx(before["high"], abs=0.01)
    assert up["gap_pct"] == pytest.approx((day["open"] / before["close"] - 1) * 100, abs=1e-3)
    assert up["beyond_pct"] == pytest.approx((day["open"] / before["high"] - 1) * 100, abs=1e-3)
    # The next two sessions stay above the old high; the third trades back through it.
    assert up["filled"] is True and up["filled_on"] == cal[GAP_DAY + 3].isoformat() and up["sessions_to_fill"] == 3
    # 20 earlier sessions of 2,00,000 shares with one zero-volume day among them: 6,00,000 / 1,90,000.
    assert up["volume_multiple"] == pytest.approx(600_000 / 190_000, abs=0.01)
    assert up["after_halt"] is False and up["days_since_prev"] <= 3

    down = gaps[cal[HALT.stop].isoformat()]
    idle = (cal[HALT.stop] - cal[HALT.start - 1]).days
    assert down["direction"] == "down" and down["after_halt"] is True and down["days_since_prev"] == idle and idle > 7
    later = [b for d, b in bars.items() if d >= cal[HALT.stop]]
    fill = next((b["date"] for b in later if b["high"] >= bars[cal[HALT.start - 1]]["low"]), None)     # brute force
    assert down["filled_on"] == (fill.isoformat() if fill else None) and down["filled"] is (fill is not None)
    assert a["gaps"]["open"] == sum(1 for g in gaps.values() if g["filled"] is False)

    # A larger minimum size leaves both out; nothing else changes.
    assert S.analysis(WAVE, "all", min_gap=10)["gaps"]["rows"] == []


def test_analysis_levels_are_made_of_swing_points(market):
    from marketlens.services import technicals as S

    a = S.analysis(WAVE, "all")
    bars = market["bars"][WAVE]
    dates = [b["date"].isoformat() for b in bars]
    highs, lows = [b["high"] for b in bars], [b["low"] for b in bars]
    close = bars[-1]["close"]
    levels = a["levels"]
    assert levels["reason"] is None and levels["rows"] and levels["tolerance"]["v"] == pytest.approx(0.5 * a["summary"]["atr_pct"]["v"])
    assert levels["tolerance"]["formula_id" if "formula_id" in levels["tolerance"] else "id"] == "tech_level_tolerance"
    prices = [r["price"] for r in levels["rows"]]
    assert prices == sorted(prices, reverse=True)
    for r in levels["rows"]:
        assert r["kind"] == ("resistance" if r["price"] > close else "support")
        assert r["distance_pct"] == pytest.approx((r["price"] / close - 1) * 100, abs=0.01)
        assert r["touches"] == len(r["touch_dates"]) >= 2 and r["touches"] == r["swing_highs"] + r["swing_lows"]
        assert r["first_touch"] == r["touch_dates"][0] and r["last_touch"] == r["touch_dates"][-1]
        for d in r["touch_dates"]:                                             # each touch really is a turning point
            i = dates.index(d)
            assert 5 <= i < len(bars) - 5
            swing_high = highs[i] > max(highs[i - 5:i]) and highs[i] >= max(highs[i + 1:i + 6])
            swing_low = lows[i] < min(lows[i - 5:i]) and lows[i] <= min(lows[i + 1:i + 6])
            assert swing_high or swing_low


def test_analysis_crossovers_breakouts_and_summary(market):
    from marketlens.services import technicals as S

    cal, last = market["cal"], market["last"]
    a = S.analysis(GOLD, "all")
    _no_bad_numbers(a)
    golden = [r for r in a["crossovers"]["rows"] if r["pair"] == "50_200"]
    p = gold_path(SESSIONS)
    assert [(r["date"], r["direction"], r["sessions_ago"]) for r in golden] == [(cal[CROSS].isoformat(), "up", 2)]
    assert golden[0]["return_since_pct"] == pytest.approx((p[last] / p[CROSS] - 1) * 100, abs=1e-3)
    assert golden[0]["fast"] == pytest.approx(sum(p[CROSS - 49:CROSS + 1]) / 50, abs=0.01)
    assert golden[0]["spans_break"] is False and "Golden cross" in golden[0]["label"]
    s = a["summary"]
    assert s["trend"] == "above all 4 averages" and s["above_count"] == 4 and s["warnings"] == []
    gain = loss = 0.0                                          # Wilder's averages by hand: seeded with the first change
    for t in range(1, SESSIONS):
        change = p[t] - p[t - 1]
        up, down = max(change, 0.0), max(-change, 0.0)
        gain, loss = (up, down) if t == 1 else (gain + (up - gain) / 14, loss + (down - loss) / 14)
    assert s["rsi"]["v"] == pytest.approx(100 - 100 / (1 + gain / loss)) and s["rsi"]["v"] > 99
    assert "overbought" in s["rsi_state"]                      # more than 50 rising sessions in a row
    assert s["averages"][3]["n"] == 200 and s["averages"][3]["sma"]["v"] == pytest.approx(sum(p[-200:]) / 200)
    assert s["averages"][3]["distance"]["v"] == pytest.approx((p[last] / (sum(p[-200:]) / 200) - 1) * 100)
    year = market["bars"][GOLD][-252:]
    assert s["high_52w"]["v"] == pytest.approx(max(b["high"] for b in year)) and "252 sessions" in s["high_52w"]["period"]
    assert s["from_52w_low"]["v"] == pytest.approx((p[last] / min(b["low"] for b in year) - 1) * 100)
    assert s["atr_pct"]["v"] == pytest.approx(s["atr"]["v"] / p[last] * 100)

    b = S.analysis(BRK, "all")
    hit = [r for r in b["breakouts"]["rows"] if r["date"] == cal[last].isoformat()]
    assert sorted(r["n"] for r in hit) == [20, 55, 252] and all(r["direction"] == "up" for r in hit)
    year = next(r for r in hit if r["n"] == 252)
    prior_high = max(x["high"] for x in market["bars"][BRK][-253:-1])
    assert year["level"] == pytest.approx(prior_high, abs=0.01) and year["by_pct"] == pytest.approx((110 / prior_high - 1) * 100, abs=1e-3)
    assert year["volume_multiple"] == pytest.approx(5.0) and year["held_5"] is None and year["held_10"] is None
    assert year["return_since_pct"] is None and year["return_reason"] == "This is the latest session."


def test_analysis_data_break_is_not_a_gap_or_a_breakout(market):
    from marketlens.services import technicals as S

    cal = market["cal"]
    bars = market["bars"][DEMR]
    day = cal[DEMERGER_DAY].isoformat()
    a = S.analysis(DEMR, "all")
    _no_bad_numbers(a)
    assert [b["date"] for b in a["data_breaks"]] == [day]
    move = (bars[DEMERGER_DAY]["close"] / bars[DEMERGER_DAY - 1]["close"] - 1) * 100       # 40% off, and the +10 shift ends
    assert move < -40 and a["data_breaks"][0]["move_pct"] == pytest.approx(move, abs=0.06) and "DEMERGER" in a["data_breaks"][0]["note"]
    # The day opens 40% lower, far below the previous low and the year's range: neither a gap nor a breakdown is reported.
    assert all(g["date"] != day for g in a["gaps"]["rows"]) and all(b["date"] != day for b in a["breakouts"]["rows"])
    # The gap before it was never traded through in comparable prices: its fill is unknown, not "filled on the break day".
    early = next(g for g in a["gaps"]["rows"] if g["date"] == cal[DEMR_GAP].isoformat())
    assert early["filled"] is None and early["filled_on"] is None and "data break" in early["fill_reason"] and a["gaps"]["open"] == 0
    # Nothing is measured across the break.
    before = [r for r in a["crossovers"]["rows"] + a["breakouts"]["rows"] if r["date"] < day]
    assert before and all(r["return_since_pct"] is None and "data break" in r["return_reason"] for r in before)
    after = [r for r in a["crossovers"]["rows"] if r["date"] > day and r["sessions_ago"] > 0]
    assert all(r["return_since_pct"] is not None for r in after)
    # Averages whose window reaches back over the break are marked; levels and the 52-week range start at the break.
    marks = {x["n"]: x["spans_break"] for x in a["summary"]["averages"]}
    assert marks == {20: False, 50: False, 100: True, 200: True}
    assert a["summary"]["warnings"] and "100-day average" in a["summary"]["warnings"][0]
    assert a["levels"]["from"] == day and a["levels"]["starts_after_break"] == day
    assert all(d >= day for r in a["levels"]["rows"] for d in r["touch_dates"])
    assert a["summary"]["high_52w"]["v"] == pytest.approx(max(b["high"] for b in bars[DEMERGER_DAY:]))
    assert "since the data break" in a["summary"]["high_52w"]["period"]
    spanning = [r for r in a["crossovers"]["rows"] if r["pair"] == "50_200" and day <= r["date"]]
    assert all(r["spans_break"] for r in spanning)


def test_analysis_with_too_little_history_flat_prices_and_no_bars(market):
    from marketlens.services import technicals as S

    tiny = S.analysis(TINY)
    _no_bad_numbers(tiny)
    assert tiny["available"] and tiny["sessions"] == 10
    s = tiny["summary"]
    assert s["rsi"]["v"] is None and "needs 15 sessions; only 10 sessions are loaded" in s["rsi"]["reason"]
    assert all(x["sma"]["v"] is None and x["above"] is None and "only 10 sessions" in x["sma"]["reason"] for x in s["averages"])
    assert s["trend"] == "not enough history for any of the four averages" and s["macd_state"] is None
    assert s["high_52w"]["v"] is not None and "less than a year" in s["high_52w"]["period"]
    assert tiny["levels"]["rows"] == [] and "ATR" in tiny["levels"]["reason"] and tiny["levels"]["tolerance"]["v"] is None
    assert tiny["gaps"]["rows"] == [] and tiny["crossovers"]["rows"] == [] and tiny["breakouts"]["rows"] == []

    flat = S.analysis(FLAT, "all")
    _no_bad_numbers(flat)
    assert flat["levels"]["rows"] == [] and "did not move" in flat["levels"]["reason"]
    assert flat["gaps"]["rows"] == [] and flat["crossovers"]["rows"] == [] and flat["breakouts"]["rows"] == []
    assert flat["summary"]["averages"][3]["distance"]["v"] == 0 and flat["summary"]["averages"][3]["above"] is False

    none = S.analysis(NONE)
    assert none["available"] is False and "No price bars" in none["reason"]


# ============================================================================ market scan

def test_scan_finds_the_planted_events_and_matches_each_stock_page(market):
    from marketlens.services import snapshot
    from marketlens.services import technicals as S

    cal, last = market["cal"], market["last"]
    before = S.scan()
    assert before["rsi"]["overbought"] == [] and "not been built" in before["rsi"]["reason"]   # no screener table yet: said, not guessed
    snapshot.rebuild()
    sc = S.scan()
    _no_bad_numbers(sc)
    assert sc["as_of"] == cal[last].isoformat() and sc["freshness"] == "end-of-day" and sc["reason"] is None
    # SME1 (SME series) is not in the universe; THIN trades too little for the default view.
    assert sc["universe"]["count"] == 10 and sc["universe"]["scanned"] == 9

    assert [g["symbol"] for g in sc["gaps"]["rows"]] == ["GAPU"]
    gap = sc["gaps"]["rows"][0]
    prev = market["bars"][GAPU][-2]
    assert gap["direction"] == "up" and gap["edge"] == pytest.approx(prev["high"], abs=0.01) and gap["filled"] is False
    assert gap["gap_pct"] == pytest.approx((market["bars"][GAPU][-1]["open"] / prev["close"] - 1) * 100, abs=1e-3)
    assert gap["volume_multiple"] == pytest.approx(3.0) and gap["traded_value_cr"] > 1

    assert {b["symbol"] for b in sc["breakouts"]["rows"]} == {"BRK", "GAPU"}                 # FALL's low is not the first of its run
    brk = next(b for b in sc["breakouts"]["rows"] if b["symbol"] == "BRK")
    assert brk["direction"] == "up" and brk["volume_multiple"] == pytest.approx(5.0) and brk["spans_break"] is False
    assert sc["breakouts"]["rows"][0]["symbol"] == "BRK"                                      # largest volume multiple first

    # Crosses of the last five sessions, against a brute-force pass over every stock's closes.
    expected = set()
    for isin in (WAVE, DEMR, BRK, GAPU, GOLD, DEMT, FALL, FLAT):
        closes = [b["close"] for b in market["bars"][isin]]
        for i in range(len(closes) - 5, len(closes)):
            now = sum(closes[i - 49:i + 1]) / 50 - sum(closes[i - 199:i + 1]) / 200
            was = sum(closes[i - 50:i]) / 50 - sum(closes[i - 200:i]) / 200
            if (now > 1e-9 >= was) or (now < -1e-9 <= was):
                expected.add((SYMBOL[isin], "golden" if now > 0 else "death", market["bars"][isin][i]["date"].isoformat()))
    assert {(c["symbol"], c["kind"], c["date"]) for c in sc["crosses"]["rows"]} == expected
    assert ("GOLD", "golden", cal[CROSS].isoformat()) in expected
    gold = next(c for c in sc["crosses"]["rows"] if c["symbol"] == "GOLD")
    p = gold_path(SESSIONS)
    assert gold["sessions_ago"] == 2 and gold["return_since_pct"] == pytest.approx((p[last] / p[CROSS] - 1) * 100, abs=1e-3)

    # The demerger day is neither a gap-down nor a 52-week low: it is listed as left out, with the reason.
    assert [d["symbol"] for d in sc["data_breaks"]] == ["DEMT"] and "DEMERGER" in sc["data_breaks"][0]["note"]
    assert sc["data_breaks"][0]["move_pct"] == pytest.approx(-40.0, abs=1.5)

    assert sc["rsi"]["reason"] is None and sc["rsi"]["as_of"] == sc["as_of"]
    # FLAT never moved: no RSI (not 100). DEMT's last session is a data break: left out, not "oversold".
    # WAVE and DEMR end in a long slide of their sine path, so they are genuinely oversold; FALL (straight down) is lowest.
    overbought = {r["symbol"] for r in sc["rsi"]["overbought"]}
    assert "GOLD" in overbought and "FLAT" not in overbought and "DEMT" not in overbought
    assert {r["symbol"] for r in sc["rsi"]["oversold"]} == {"FALL", "WAVE", "DEMR"} and sc["rsi"]["oversold"][0]["symbol"] == "FALL"
    assert sc["rsi"]["left_out"] == 1 and all(r["spans_break"] is False for r in sc["rsi"]["oversold"])
    assert sc["rsi"]["oversold"][0]["rsi"] == pytest.approx(S.analysis(FALL)["summary"]["rsi"]["v"], abs=0.01)

    # Every scan row is on that stock's own page with the same numbers.
    page = S.analysis(GAPU, "1y")
    mine = next(g for g in page["gaps"]["rows"] if g["date"] == sc["as_of"])
    assert (mine["gap_pct"], mine["edge"], mine["volume_multiple"], mine["filled"]) == (gap["gap_pct"], gap["edge"], gap["volume_multiple"], gap["filled"])
    page = S.analysis(BRK, "1y")
    mine = next(b for b in page["breakouts"]["rows"] if b["date"] == sc["as_of"] and b["n"] == 252)
    assert (mine["level"], mine["by_pct"], mine["volume_multiple"]) == (brk["level"], brk["by_pct"], brk["volume_multiple"])
    page = S.analysis(GOLD, "1y")
    mine = next(c for c in page["crossovers"]["rows"] if c["pair"] == "50_200")
    cross = gold
    assert (mine["date"], mine["fast"], mine["slow"], mine["return_since_pct"]) == (cross["date"], cross["sma50"], cross["sma200"], cross["return_since_pct"])


def test_scan_options_thin_stocks_thresholds_and_watchlists(market):
    from marketlens.db import sqlite
    from marketlens.services import technicals as S

    everything = S.scan(liquid_only=False)
    assert everything["universe"]["scanned"] == 10
    thin = next(g for g in everything["gaps"]["rows"] if g["symbol"] == "THIN")
    assert thin["volume_multiple"] == pytest.approx(3.0) and thin["traded_value_cr"] < 1
    assert "SME1" not in {g["symbol"] for g in everything["gaps"]["rows"]}
    assert S.scan(min_gap=10)["gaps"]["rows"] == []
    assert {b["symbol"] for b in S.scan(min_volume=4)["breakouts"]["rows"]} == {"BRK"}

    wl = sqlite.execute("INSERT INTO watchlists(name, position, created_at) VALUES ('Tech test', 0, ?)", (sqlite.utcnow(),))
    assert S.scan(S.watchlist_isins(wl))["reason"] == "This watchlist is empty."
    for isin in (GAPU, GOLD):
        sqlite.execute("INSERT INTO watchlist_items(watchlist_id, isin, position, added_at) VALUES (?, ?, 0, ?)", (wl, isin, sqlite.utcnow()))
    mine = S.scan(S.watchlist_isins(wl))
    assert mine["universe"]["count"] == 2 and [g["symbol"] for g in mine["gaps"]["rows"]] == ["GAPU"]
    assert [c["symbol"] for c in mine["crosses"]["rows"]] == ["GOLD"] and "watchlist" in mine["universe"]["rule"]


def test_scan_with_no_prices_says_so(fresh_db):
    from marketlens.services import technicals as S

    sc = S.scan()
    assert sc["as_of"] is None and "No NSE price bars" in sc["reason"] and sc["gaps"]["rows"] == []


# ============================================================================ my own indicators and the routes

H = {"X-ML-Token": "t"}


@pytest.fixture()
def client(market):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as c:
        yield c


def test_custom_indicators_are_saved_validated_drawn_and_deleted(client, market):
    start = client.get("/api/technicals/indicators", headers=H).json()
    assert start["indicators"] == [] and {t["type"] for t in start["types"]} == {"sma", "ema", "rsi", "bollinger", "atr", "adx", "supertrend", "vwap"}

    made = client.post("/api/technicals/indicators", headers=H, json={"name": "  My 30 EMA ", "type": "ema", "params": {"length": 30}})
    assert made.status_code == 200
    ema = made.json()
    assert ema["name"] == "My 30 EMA" and ema["params"] == {"length": 30} and ema["pane"] == "price" and ema["formula_id"] == "ema"
    assert ema["label"] == "Exponential moving average (EMA) (30)"
    bands = client.post("/api/technicals/indicators", headers=H, json={"name": "Wide bands", "type": "bollinger", "params": {"length": 10, "mult": 2.5}}).json()
    rsi = client.post("/api/technicals/indicators", headers=H, json={"name": "Fast RSI", "type": "rsi", "params": {}}).json()
    assert rsi["params"] == {"length": 14} and rsi["pane"] == "own"                           # defaults fill what is left out
    assert [i["id"] for i in client.get("/api/technicals/indicators", headers=H).json()["indicators"]] == [ema["id"], bands["id"], rsi["id"]]

    for body, message in (
            ({"name": "my 30 ema", "type": "sma", "params": {"length": 5}}, "already have an indicator"),
            ({"name": "", "type": "sma", "params": {}}, "Give the indicator a name"),
            ({"name": "x", "type": "ichimoku", "params": {}}, "indicator types offered"),
            ({"name": "x", "type": "sma", "params": {"length": 1}}, "between 2 and 500"),
            ({"name": "x", "type": "sma", "params": {"length": 10.5}}, "whole number"),
            ({"name": "x", "type": "supertrend", "params": {"length": 10, "mult": 99}}, "between 0.1 and 10")):
        bad = client.post("/api/technicals/indicators", headers=H, json=body)
        assert bad.status_code == 400 and message in bad.json()["detail"], body

    series = client.get(f"/api/company/WAVE/technicals/indicators?tf=D&ids={ema['id']},{bands['id']},{rsi['id']}", headers=H)
    payload = json.loads(series.content, parse_constant=lambda c: pytest.fail(f"non-finite number {c} in the response"))
    closes = pd.Series([b["close"] for b in market["bars"][WAVE]])
    assert payload["t"] == [b["date"].isoformat() for b in market["bars"][WAVE]] and payload["meta"]["freshness"] == "end-of-day"
    by_id = {s["id"]: s for s in payload["series"]}
    line = by_id[ema["id"]]["lines"][0]
    want = T.ema(closes, 30)
    assert line["label"] == "EMA 30" and line["values"][:29] == [None] * 29
    assert line["values"][-1] == pytest.approx(float(want.iloc[-1]), abs=1e-3) and line["values"][100] == pytest.approx(float(want.iloc[100]), abs=1e-3)
    upper = next(x for x in by_id[bands["id"]]["lines"] if x["key"] == "upper")
    mid, up, _ = T.bollinger(closes, 10, 2.5)
    assert upper["values"][-1] == pytest.approx(float(up.iloc[-1]), abs=1e-3) and [x["key"] for x in by_id[bands["id"]]["lines"]] == ["upper", "mid", "lower"]
    assert by_id[rsi["id"]]["guides"] == [30.0, 70.0] and by_id[rsi["id"]]["pane"] == "own" and by_id[rsi["id"]]["reason"] is None
    # Weekly bars: one value per week, and a stock with too little history says why its line is empty.
    weekly = client.get(f"/api/company/WAVE/technicals/indicators?tf=W&ids={ema['id']}", headers=H).json()
    assert len(weekly["t"]) < len(payload["t"]) / 4 and len(weekly["series"][0]["lines"][0]["values"]) == len(weekly["t"])
    short = client.get(f"/api/company/TINY/technicals/indicators?ids={ema['id']}", headers=H).json()
    assert short["series"][0]["reason"] == "Not enough history: 10 sessions are loaded."
    assert client.get("/api/company/WAVE/technicals/indicators?tf=H", headers=H).status_code == 400

    changed = client.put(f"/api/technicals/indicators/{ema['id']}", headers=H, json={"name": "My 30 EMA", "type": "ema", "params": {"length": 40}}).json()
    assert changed["params"] == {"length": 40} and changed["id"] == ema["id"]
    assert client.put("/api/technicals/indicators/999", headers=H, json={"name": "z", "type": "sma", "params": {}}).status_code == 404
    assert client.delete(f"/api/technicals/indicators/{bands['id']}", headers=H).json() == {"deleted": bands["id"]}
    assert client.delete(f"/api/technicals/indicators/{bands['id']}", headers=H).status_code == 404
    left = client.get("/api/technicals/indicators", headers=H).json()["indicators"]
    assert [i["name"] for i in left] == ["My 30 EMA", "Fast RSI"]
    again = client.post("/api/technicals/indicators", headers=H, json={"name": "Wide bands", "type": "sma", "params": {"length": 20}}).json()
    assert again["id"] > rsi["id"]                                                            # an id is never reused


def test_routes_answer_with_clean_json(client, market):
    def get(path: str):
        r = client.get(path, headers=H)
        body = json.loads(r.content, parse_constant=lambda c: pytest.fail(f"non-finite number {c} in {path}")) if r.content else None
        return r.status_code, body

    code, page = get("/api/company/WAVE/technicals?lookback=1y")
    assert code == 200 and page["available"] and page["lookback"] == "1y" and page["window_sessions"] == 252
    assert page["summary"]["rsi"]["id"] == "rsi" and page["summary"]["rsi"]["unit"] == "score" and page["summary"]["rsi"]["source"]
    assert get(f"/api/company/{DEMR}/technicals")[1]["data_breaks"][0]["date"] == market["cal"][DEMERGER_DAY].isoformat()
    assert get("/api/company/WAVE/technicals?lookback=3w")[0] == 400
    assert get("/api/company/NOPE/technicals")[0] == 404
    assert get("/api/company/NONE/technicals")[1]["available"] is False
    code, sc = get("/api/technicals/scan")
    assert code == 200 and [g["symbol"] for g in sc["gaps"]["rows"]] == ["GAPU"] and sc["rsi"]["reason"] is None
    assert get("/api/technicals/scan?liquid=false")[1]["universe"]["scanned"] == 10
    assert get("/api/technicals/scan?watchlist=999")[0] == 404
    assert client.get("/api/technicals/scan").status_code == 401                              # the token guard covers the new routes

    from marketlens.calc.catalogue import FORMULAS

    for fid in ("tech_swing", "tech_level", "tech_level_tolerance", "tech_level_distance", "tech_gap", "tech_gap_fill", "tech_ma_cross",
                "tech_return_since", "tech_breakout", "tech_breakout_held", "tech_data_break", "atr_pct", "dist_ma", "dist_52w_low"):
        assert fid in FORMULAS and FORMULAS[fid].category == "technical"
