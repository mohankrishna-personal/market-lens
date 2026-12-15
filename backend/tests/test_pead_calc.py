"""PEAD maths checked by hand: Day 0 placement, SUE, surprise measures, abnormal returns, AAR/CAR."""
from __future__ import annotations

import math
from datetime import date, datetime

import pytest

from marketlens.calc import pead as P

# Thu 8 Oct, Fri 9, (weekend), Mon 12, Tue 13, Wed 14 is a holiday, Thu 15 Oct 2026.
CAL = [date(2026, 10, 8), date(2026, 10, 9), date(2026, 10, 12), date(2026, 10, 13), date(2026, 10, 15)]


@pytest.mark.parametrize("ts, cls, d0", [
    (datetime(2026, 10, 8, 8, 59), "pre_market", date(2026, 10, 8)),
    (datetime(2026, 10, 8, 9, 0), "during_market", date(2026, 10, 8)),        # pre-open has begun: in market
    (datetime(2026, 10, 8, 15, 29, 59), "during_market", date(2026, 10, 8)),
    (datetime(2026, 10, 8, 15, 30), "post_market", date(2026, 10, 9)),         # at the close: next session
    (datetime(2026, 10, 8, 15, 40, 12), "post_market", date(2026, 10, 9)),     # TCS-style 15:40 release
    (datetime(2026, 10, 9, 18, 40), "post_market", date(2026, 10, 12)),        # Friday evening -> Monday
    (datetime(2026, 10, 10, 13, 56), "weekend_holiday", date(2026, 10, 12)),   # Saturday (HDFC Bank style)
    (datetime(2026, 10, 11, 23, 59), "weekend_holiday", date(2026, 10, 12)),
    (datetime(2026, 10, 13, 20, 0), "post_market", date(2026, 10, 15)),        # skips the Wednesday holiday
    (datetime(2026, 10, 14, 11, 0), "weekend_holiday", date(2026, 10, 15)),    # filed on the holiday itself
])
def test_day0_placement(ts, cls, d0):
    got, timing, reason = P.day0(ts, CAL)
    assert (timing, got, reason) == (cls, d0, None)


def test_day0_outside_calendar_and_entry_rules():
    assert P.day0(datetime(2026, 10, 15, 16, 0), CAL)[0] is None            # next session not in the data yet
    assert "not happened yet" in P.day0(datetime(2026, 10, 15, 16, 0), CAL)[2]
    assert P.day0(datetime(2026, 10, 16, 10, 0), CAL)[2].startswith("filed after the last session")
    assert P.day0(datetime(2026, 10, 1, 10, 0), CAL)[2].startswith("filed before the first session")
    # A result filed after the close is never tradable at that day's close.
    d0, timing, _ = P.day0(datetime(2026, 10, 8, 18, 0), CAL)
    assert d0 != date(2026, 10, 8)
    assert P.entry_session("post_market", "open") == (0, "open")
    assert P.entry_session("pre_market", "open") == (0, "open")
    assert P.entry_session("during_market", "open") == (1, "open")             # its Day 0 open came before the news
    assert P.entry_session("during_market", "close") == (0, "close")
    assert P.knowledge_cutoff(date(2026, 10, 9), "post_market") == datetime(2026, 10, 9, 9, 0)
    assert P.knowledge_cutoff(date(2026, 10, 8), "during_market") == datetime(2026, 10, 8, 15, 30)


Q0 = P.quarter_index(date(2022, 3, 31))


def eps_map(values):
    return {Q0 + i: v for i, v in enumerate(values)}


def test_sue_by_hand():
    # EPS for 13 quarters. YoY differences for the 8 quarters before the last:
    #   k4..k7: 11-10=1, 12-11=1, 14-12=2, 13-13=0;  k8..k11: 13-11=2, 12-12=0, 16-14=2, 15-13=2
    #   mean 1.25; squared deviations sum 5.5; sample variance 5.5/7 = 0.785714; sd 0.886405
    # This quarter: 18 - 13 = 5  ->  SUE = 5 / 0.886405 = 5.64076
    r = P.sue(eps_map([10, 11, 12, 13, 11, 12, 14, 13, 13, 12, 16, 15, 18]), Q0 + 12)
    assert r.change == 5 and r.n == 8
    assert r.sigma == pytest.approx(math.sqrt(5.5 / 7))
    assert r.value == pytest.approx(5.64076, abs=1e-5)
    assert r.flags == [] and r.reason is None


def test_sue_negative_base_and_short_history():
    # EPS k0..k3 = -2, -1, 0, 1 ; k4..k7 = -1, 0, 0, 2 ; k8 = 1.5
    # differences k4..k7: 1, 1, 0, 1 (only four exist) -> mean 0.75, variance 0.75/3 = 0.25, sd 0.5
    # this quarter: 1.5 - (-1) = 2.5 -> SUE 5.0, flagged: negative base, sign change, short history
    r = P.sue(eps_map([-2, -1, 0, 1, -1, 0, 0, 2, 1.5]), Q0 + 8)
    assert r.value == pytest.approx(5.0)
    assert r.n == 4
    assert set(r.flags) == {"negative_base", "sign_change", "short_history"}


def test_sue_refuses_rather_than_guesses():
    short = P.sue(eps_map([1, 1, 1, 1, 2, 2, 2, 2]), Q0 + 7)               # only 3 earlier differences
    assert short.value is None and "at least 4" in short.reason
    flat = P.sue(eps_map([1, 2, 3, 4, 2, 3, 4, 5, 3, 4, 5, 6, 9]), Q0 + 12)  # every earlier difference is exactly 1
    assert flat.value is None and "did not vary" in flat.reason
    missing = P.sue(eps_map([1, 2, 3, 4, 2, 3, 4, 5, None]), Q0 + 8)
    assert missing.value is None and "this quarter" in missing.reason
    no_base = P.sue({Q0 + 4: 3.0}, Q0 + 4)
    assert no_base.value is None and "last year" in no_base.reason
    near_zero = P.sue(eps_map([1, 2, 1, 2, 0.02, 2.5, 1.5, 1.0, 0.9]), Q0 + 8)
    assert "near_zero_base" in near_zero.flags


def test_eps_split_and_bonus_adjustment():
    factors = [(date(2024, 6, 14), 0.5)]                                     # 1:1 bonus, ex 14 Jun 2024
    assert P.adjust_eps(20.0, date(2024, 4, 30), date(2024, 10, 15), factors) == 10.0   # filed before the bonus
    assert P.adjust_eps(12.0, date(2024, 7, 30), date(2024, 10, 15), factors) == 12.0   # already on the new base
    assert P.adjust_eps(20.0, date(2024, 4, 30), date(2024, 6, 1), factors) == 20.0     # bonus not yet known then
    assert P.adjust_eps(None, date(2024, 4, 30), date(2024, 10, 15), factors) is None


def test_growth_surprise_against_own_season():
    q = Q0 + 8
    # sales by quarter: year 1: 100 120 110 130 ; year 2: 110 132 121 143 ; this quarter (Q1 of year 3): 132
    s = eps_map([100, 120, 110, 130, 110, 132, 121, 143, 132])
    g = P.growth_surprise(s, q)
    assert g["yoy"] == pytest.approx(20.0)                                 # 132 / 110 - 1
    assert g["qoq"] == pytest.approx(-7.692308, abs=1e-5)                  # 132 / 143 - 1
    assert g["yoy_prev"] == pytest.approx(10.0)                            # 143 / 130 - 1
    assert g["yoy_accel"] == pytest.approx(10.0)
    # Same quarter in year 2: 110 / 130 - 1 = -15.3846 (year 1 has no prior quarter) -> norm -15.3846
    assert g["qoq_season_norm"] == pytest.approx(-15.384615, abs=1e-5) and g["qoq_season_n"] == 1
    assert g["qoq_vs_season"] == pytest.approx(7.692308, abs=1e-5)        # a seasonal dip that was milder than usual
    neg = P.growth_surprise({Q0: -10.0, Q0 + 4: 5.0}, Q0 + 4)
    assert neg["yoy"] is None and neg["yoy_reason"] == "turned positive from a loss"


def test_margin_and_exceptionals():
    # EBITDA 25 on sales 100 now vs 18 on 90 a year ago: 25% - 20% = 500 bps
    assert P.margin_bps(25, 100, 18, 90) == pytest.approx(500.0)
    assert P.margin_bps(25, 0, 18, 90) is None
    # PAT 100 with an exceptional gain of 20, PBT 140, tax 40: rate 28.57%; 100 - 20 x 0.714286 = 85.7143
    assert P.pat_excluding_exceptionals(100, 20, 140, 40) == pytest.approx(85.714286, abs=1e-5)
    assert P.pat_excluding_exceptionals(100, -30, -10, 0) == pytest.approx(122.5)   # loss: 25% assumed
    assert P.pat_excluding_exceptionals(100, None, 140, 40) == 100


def test_span_returns_gap_and_delisting():
    stock = [100.0, 110.0, None, 121.0, None, None]
    bench = [1000.0, 1010.0, 1020.0, 1030.0, 1040.0, 1050.0]
    out = P.span_returns(stock, bench)
    assert out[0] == (None, None)                                           # no earlier bar
    assert out[1] == pytest.approx((0.10, 0.01))
    assert out[2] == (0.0, 0.0)                                             # suspended for a day
    assert out[3][0] == pytest.approx(0.10) and out[3][1] == pytest.approx(1030 / 1010 - 1)   # spans the gap
    assert out[4] == (None, None) and out[5] == (None, None)                # stopped trading: no returns


def test_market_model_by_hand():
    rm = [0.01, -0.02, 0.03, 0.00, 0.02, -0.01]
    rs = [0.001 + 1.5 * x for x in rm]                                      # exactly alpha 0.001, beta 1.5
    mm = P.market_model(list(zip(rs, rm, strict=True)), min_obs=5)
    assert mm is not None
    assert mm.beta == pytest.approx(1.5) and mm.alpha == pytest.approx(0.001) and mm.resid_sd == pytest.approx(0, abs=1e-12)
    assert P.abnormal(0.05, 0.02, mm) == pytest.approx(0.05 - (0.001 + 0.03))
    assert P.abnormal(0.05, 0.02) == pytest.approx(0.03)
    assert P.market_model(list(zip(rs, rm, strict=True))) is None          # fewer than 100 sessions


def test_aar_car_by_hand():
    e1 = {0: 0.02, 1: 0.01, 2: -0.01}
    e2 = {0: 0.04, 1: -0.02, 2: 0.03}
    e3 = {0: -0.03, 1: 0.00, 2: None}                                       # stopped trading on day 2
    rows = P.aar_car([e1, e2, e3], [0, 1, 2])
    d0, d1, d2 = rows
    # Day 0: AAR = (0.02 + 0.04 - 0.03) / 3 = 0.01; CARs 0.02, 0.04, -0.03; sd = sqrt(0.0026 / 2) = 0.0360555
    assert d0["aar"] == pytest.approx(0.01) and d0["car"] == pytest.approx(0.01) and d0["n"] == 3
    assert d0["se"] == pytest.approx(math.sqrt(0.0013) / math.sqrt(3))
    assert d0["lo"] == pytest.approx(0.01 - 1.959964 * 0.0208167, abs=1e-6)
    # Day 1: AAR = (0.01 - 0.02 + 0) / 3 = -0.003333; CARs 0.03, 0.02, -0.03 -> mean 0.006667
    #        squared deviations 0.00054444 + 0.00017778 + 0.00134444 = 0.00206667; variance 0.00103333
    assert d1["aar"] == pytest.approx(-0.0033333, abs=1e-7) and d1["car"] == pytest.approx(0.0066667, abs=1e-7)
    assert d1["se"] == pytest.approx(math.sqrt(0.00103333) / math.sqrt(3), abs=1e-6)
    # Day 2: event 3 has left. AAR = (-0.01 + 0.03) / 2 = 0.01; CARs 0.02, 0.05 -> 0.035; sd 0.0212132; se 0.015
    assert d2["n"] == 2 and d2["aar"] == pytest.approx(0.01) and d2["car"] == pytest.approx(0.035)
    assert d2["se"] == pytest.approx(0.015)
    assert d2["t"] == pytest.approx(0.035 / 0.015)


def test_window_car_snapshots_and_deciles():
    ar = {0: 0.01, 1: 0.02, 2: 0.03, 3: None}
    assert P.window_car(ar, 0, 2) == pytest.approx(0.06)
    assert P.window_car(ar, 2, 3) is None                                   # missing day inside the window
    assert P.window_car(ar, 2, 5) is None
    dec = P.deciles(list(range(1, 21)))
    assert dec[:2] == [1, 1] and dec[-2:] == [10, 10] and dec[10] == 6
    assert P.deciles([None, 3.0]) == [None, 1]
    m = P.mean_with_t([0.02, 0.04, None, 0.00])
    assert m["n"] == 3 and m["mean"] == pytest.approx(0.02) and m["t"] == pytest.approx(0.02 / (0.02 / math.sqrt(3)))
    assert m["positive_pct"] == pytest.approx(200 / 3)


def test_stage_rules():
    assert P.stage(0, 1, 0.03, 2.0) == "day0"
    assert P.stage(1, -1, None, None) == "day0"
    assert P.stage(10, 1, 0.04, 5.0) == "drift"
    assert P.stage(10, 1, 0.04, 22.0) == "extended"
    assert P.stage(10, -1, -0.05, -20.0) == "extended"
    assert P.stage(10, 1, -0.02, 1.0) == "base"                             # moved against the surprise
    assert P.stage(75, 1, 0.10, 3.0) == "base"                              # drift window over
    assert P.stage(None, 1, None, None) == "base"


def test_percentiles_and_pead_score():
    assert P.percentile_ranks([10, 20, 20, 40, None]) == [0.0, 50.0, 50.0, 100.0, None]
    assert P.percentile_ranks([5]) == [50.0]
    w = {"surprise": 50, "revenue": 50, "quality": 0, "margin": 0, "reaction": 0, "liquidity": 0, "strength": 0, "history": 0}
    score, _ = P.pead_score({"surprise": 80.0, "revenue": 40.0}, w)
    assert score == pytest.approx(60.0)
    score, detail = P.pead_score({"surprise": 80.0, "revenue": None}, {**w, "surprise": 60, "revenue": 40})
    assert score == pytest.approx(80.0) and detail["missing"] == ["revenue"]   # 60 of 100 weight present: re-weighted
    score, detail = P.pead_score({"surprise": 80.0, "revenue": None}, {**w, "surprise": 40, "revenue": 60})
    assert score is None and "less than half" in detail["reason"]
    assert P.quality_score(5.0, 1.2) == pytest.approx(100.0)
    assert P.quality_score(30.0, 0.5) == pytest.approx((50.0 + 50.0) / 2)
    assert P.quality_score(None, None) is None
