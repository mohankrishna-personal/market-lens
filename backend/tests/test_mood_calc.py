"""Market Mood gauge maths, checked by hand."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from marketlens.calc import mood as M


def test_percentile_rank_counts_ties_as_half():
    # [1, 2, 3, 4] and the value 3: two below, one equal -> (2 + 0.5) / 4 = 62.5
    assert M.percentile_rank(np.array([1.0, 2, 3, 4]), 3.0) == pytest.approx(62.5)
    assert M.percentile_rank(np.array([5.0, 5, 5, 5]), 5.0) == pytest.approx(50.0)     # all equal: the middle
    assert M.percentile_rank(np.array([1.0, 2, 3, 4]), 4.0) == pytest.approx(87.5)     # the highest of four is not 100
    assert math.isnan(M.percentile_rank(np.array([]), 1.0))


def test_rolling_scores_need_a_full_window_and_skip_missing_days():
    idx = pd.date_range("2026-01-01", periods=7, freq="D")
    s = pd.Series([1.0, 2.0, np.nan, 3.0, 4.0, 5.0, 1.0], index=idx)
    out = M.rolling_scores(s, window=4)
    assert len(out) == 6                                   # the missing day is skipped, not counted
    assert out["score"].iloc[:3].isna().all()              # 1, 2, 3 observations: not enough yet
    assert list(out["window_n"]) == [1, 2, 3, 4, 4, 4]
    # window [1, 2, 3, 4], value 4 -> 87.5; [2, 3, 4, 5], 5 -> 87.5; [3, 4, 5, 1], 1 -> 12.5
    assert list(out["score"].iloc[3:]) == pytest.approx([87.5, 87.5, 12.5])
    inv = M.rolling_scores(s, window=4, invert=True)
    assert list(inv["score"].iloc[3:]) == pytest.approx([12.5, 12.5, 87.5])          # VIX: a low reading is greed


def test_combine_reweights_missing_readings_and_needs_four():
    all7 = dict.fromkeys(M.READING_KEYS, 50.0)
    all7["vix"] = 120.0 / 2                      # 60
    score, used, missing = M.combine(all7)
    assert score == pytest.approx((6 * 50 + 60) / 7) and len(used) == 7 and missing == []
    four = {"vix": 10.0, "ema_spread": 20.0, "breadth_50dma": 30.0, "net_highs": 40.0, "pcr": None}
    score, used, missing = M.combine(four)
    assert score == pytest.approx(25.0)          # equal weights over the four that exist
    assert set(missing) == {"fii_futures_long", "nifty_vs_gold", "pcr"}
    assert M.combine({"vix": 10.0, "ema_spread": 20.0, "pcr": 30.0})[0] is None       # three of seven: no gauge
    assert M.combine({"vix": float("nan"), "ema_spread": 20.0, "pcr": 30.0, "net_highs": 1.0})[0] is None


def test_zone_boundaries_belong_to_the_zone_above():
    assert M.zone(0) == "Extreme Fear" and M.zone(24.999) == "Extreme Fear"
    assert M.zone(25) == "Fear" and M.zone(49.9) == "Fear"
    assert M.zone(50) == "Greed" and M.zone(74.9) == "Greed"
    assert M.zone(75) == "Extreme Greed" and M.zone(100) == "Extreme Greed"
    assert M.zone(None) is None and M.zone(float("nan")) is None


def test_ema_and_spread():
    # span 3 -> alpha 0.5: [10, 20, 20] -> [10, 15, 17.5]
    assert list(M.ema(pd.Series([10.0, 20.0, 20.0]), 3)) == pytest.approx([10.0, 15.0, 17.5])
    flat = pd.Series([100.0] * 120)
    spread = M.ema_spread(flat)
    assert spread.iloc[:89].isna().all() and spread.iloc[89:].abs().max() == pytest.approx(0.0)
    rising = pd.Series(np.linspace(100, 200, 200))
    assert M.ema_spread(rising).iloc[-1] > 0                # the short average leads in an uptrend


def test_futures_long_pct_and_pcr():
    # NSE participant OI, 15 Dec 2026: FII index futures long 46,592, short 133,473
    assert M.futures_long_pct(46592, 133473) == pytest.approx(46592 / 180065 * 100)
    assert M.futures_long_pct(0, 0) is None and M.futures_long_pct(None, 5) is None and M.futures_long_pct(-1, 5) is None
    # F&O bhavcopy, 15 Dec 2026: NIFTY put OI 382,347,690, call OI 430,794,515
    assert M.put_call_ratio(382347690, 430794515) == pytest.approx(0.88754, abs=1e-5)
    assert M.put_call_ratio(10, 0) is None and M.put_call_ratio(None, 10) is None


def test_relative_return_and_breaks():
    idx = pd.date_range("2026-01-01", periods=4, freq="D")
    nifty = pd.Series([100.0, 110.0, 99.0, 108.9], index=idx)
    gold = pd.Series([50.0, 50.0, 50.0, 55.0], index=idx)
    rel = M.relative_return(nifty, gold, sessions=2)
    # Nifty over two sessions to day 3: 110 -> 108.9 = -1%; gold 50 -> 55 = +10%; relative -11 points
    assert rel.iloc[-1] == pytest.approx(-11.0)
    assert rel.iloc[0:2].isna().all()
    # A 1:100 unit split read as a 99% fall is a break: the windows that include it are left out.
    split = pd.Series([3350.0, 3360.0, 33.6, 33.7, 33.8], index=pd.date_range("2019-12-17", periods=5, freq="D"))
    r = M.daily_returns(split)
    assert math.isnan(r.iloc[2]) and r.iloc[3] == pytest.approx(0.1 / 33.6)
    assert math.isnan(M.chained_return(r, 2).iloc[3]) and not math.isnan(M.chained_return(r, 2).iloc[4])
    # Compounding: +10% then -10% is -1%
    assert M.chained_return(pd.Series([0.1, -0.1]), 2).iloc[-1] == pytest.approx(-1.0)


def test_reading_catalogue_is_complete():
    assert len(M.READINGS) == 7 and len(set(M.READING_KEYS)) == 7
    from marketlens.calc.catalogue import FORMULAS

    for r in M.READINGS:
        assert r.formula_id in FORMULAS, r.formula_id
        assert r.higher_means in ("greed", "fear")
    assert [r.key for r in M.READINGS if r.higher_means == "fear"] == ["vix"]
