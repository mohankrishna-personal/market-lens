"""Corporate-action parsing, split/bonus adjustment and technical indicators."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from marketlens.calc import technicals as T
from marketlens.calc.adjust import (
    adjust_per_share,
    adjust_share_count,
    bonus_factor,
    cumulative_factors,
    parse_purpose,
    split_factor,
)


@pytest.mark.parametrize("text,kind,factor", [
    ("FV SPLT FRM RS 5 TO RE 1", "split", 0.2),
    ("FVSPLT FRM RS 10 TO RS 2", "split", 0.2),
    ("FV SPLT FRM RS 10 TO 1", "split", 0.1),
    ("FACE VALUE SPLIT (SUB-DIVISION) - FROM RS 10/- PER SHARE TO RS 2/- PER SHARE", "split", 0.2),
    ("CNSLDATNRE1 TO RS10", "consolidation", 10.0),
    ("BONUS 1:1", "bonus", 0.5),
    ("BONUS 1:2", "bonus", 2 / 3),          # one new share for every two held
    ("BONUS 3:2", "bonus", 0.4),
    ("BONUS 5:1", "bonus", 1 / 6),
])
def test_split_and_bonus_factors(text, kind, factor):
    a = parse_purpose(text)
    assert a.action_type == kind
    assert a.factor == pytest.approx(factor)


@pytest.mark.parametrize("text,kind,amount", [
    ("FIN DIV RS 6+SPL DIV RS 4", "dividend", 10.0),
    ("DIV - RS 8 PER SH", "dividend", 8.0),
    ("INTDIV-RS1.25 PER SH", "dividend", 1.25),
    ("INTERIM DIVIDEND", "dividend", None),
    ("BUYBACK OF SHARES", "buyback", None),
    ("RIGHTS 1:5 @ PREMIUM RS 100/-", "rights", None),
    ("INTEREST PAYMENT", "other", None),
])
def test_actions_that_do_not_adjust_prices(text, kind, amount):
    a = parse_purpose(text)
    assert a.action_type == kind and a.factor is None and a.dividend_amount == amount


def test_factor_helpers():
    assert split_factor(10, 2) == 0.2
    assert split_factor(0, 2) is None
    assert bonus_factor(1, 1) == 0.5
    assert bonus_factor(0, 1) is None


def test_cumulative_factors_compound_backwards():
    out = cumulative_factors([(date(2024, 10, 28), 0.5), (date(2017, 9, 7), 0.5), (date(2020, 1, 1), None)])
    assert out == [(date(2017, 9, 7), 0.5, 0.25), (date(2024, 10, 28), 0.5, 0.5)]
    same_day = cumulative_factors([(date(2024, 1, 1), 0.5), (date(2024, 1, 1), 0.2)])
    assert same_day == [(date(2024, 1, 1), pytest.approx(0.1), pytest.approx(0.1))]


def test_per_share_figures_are_restated():
    assert adjust_per_share(100.0, 0.25) == 25.0          # EPS before two 1:1 bonuses
    assert adjust_share_count(1e6, 0.25) == 4e6
    assert adjust_per_share(None, 0.5) is None
    assert adjust_per_share(10.0, None) == 10.0


def test_adjusted_price_view(fresh_db):
    """A 1:1 bonus halves every earlier price and doubles earlier volume; later bars are untouched."""
    from marketlens.db import duck
    from marketlens.ingest import daily, store

    bars = pd.DataFrame([
        {"isin": "INE000A01011", "exchange": "NSE", "date": date(2026, 1, d), "symbol": "TEST", "series": "EQ",
         "open": p, "high": p, "low": p, "close": p, "last": p, "prev_close": p, "volume": 1000, "turnover": p * 1000,
         "trades": 10, "deliv_qty": 500, "deliv_pct": 50.0}
        for d, p in ((5, 200.0), (6, 210.0), (7, 105.0), (8, 110.0))])
    store.upsert_bars(bars, "test")
    duck.cursor().execute(
        "INSERT INTO corporate_actions (isin, ex_date, purpose_raw, action_type, factor) VALUES "
        "('INE000A01011', DATE '2026-01-07', 'BONUS 1:1', 'bonus', 0.5)")
    assert daily.rebuild_adjustment_factors() == 1
    rows = duck.rows("SELECT date, close, close_unadjusted, volume, adj_factor FROM price_bars_adj ORDER BY date")
    assert [r["close"] for r in rows] == [100.0, 105.0, 105.0, 110.0]
    assert [r["close_unadjusted"] for r in rows] == [200.0, 210.0, 105.0, 110.0]     # stored bars untouched
    assert [r["volume"] for r in rows] == [2000, 2000, 1000, 1000]
    assert duck.scalar("SELECT close FROM price_bars WHERE date = DATE '2026-01-05'") == 200.0


# ---------------------------------------------------------------- technicals

def test_sma_and_ema():
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    assert T.sma(s, 3).tolist()[2:] == [2.0, 3.0, 4.0]
    assert np.isnan(T.sma(s, 3).iloc[1])
    e = T.ema(s, 3)                                    # k = 0.5, seeded with the first value
    assert e.iloc[2] == pytest.approx(2.25) and e.iloc[4] == pytest.approx(4.0625)


def test_rsi_hand_checked_with_period_two():
    close = pd.Series([10.0, 11.0, 12.0, 11.0, 13.0])
    r = T.rsi(close, 2)
    assert np.isnan(r.iloc[1])
    assert r.iloc[2] == pytest.approx(100.0)           # no losses yet
    assert r.iloc[3] == pytest.approx(50.0)            # avg gain 0.5, avg loss 0.5
    assert r.iloc[4] == pytest.approx(100 - 100 / 6)   # avg gain 1.25, avg loss 0.25


def test_rsi_is_bounded_and_flat_series_has_no_nan_explosion():
    up = pd.Series(np.arange(1.0, 40.0))
    assert T.rsi(up).dropna().eq(100.0).all()
    assert T.rsi(pd.Series([50.0] * 40)).isna().all()             # no gains and no losses: undefined, never 100
    r = T.rsi(pd.Series(np.random.default_rng(1).normal(100, 2, 300)).abs())
    assert r.dropna().between(0, 100).all()


def test_macd_is_fast_minus_slow_ema():
    s = pd.Series(np.linspace(100, 160, 80))
    line, signal, hist = T.macd(s)
    assert line.iloc[-1] == pytest.approx(T.ema(s, 12).iloc[-1] - T.ema(s, 26).iloc[-1])
    assert hist.iloc[-1] == pytest.approx(line.iloc[-1] - signal.iloc[-1])


def test_bollinger_and_atr():
    s = pd.Series([10.0, 12.0, 14.0, 16.0])
    mid, upper, lower = T.bollinger(s, 4, 2)
    sd = np.std([10, 12, 14, 16])
    assert mid.iloc[-1] == 13.0 and upper.iloc[-1] == pytest.approx(13 + 2 * sd) and lower.iloc[-1] == pytest.approx(13 - 2 * sd)
    high, low, close = pd.Series([10.0, 12.0, 15.0]), pd.Series([8.0, 9.0, 11.0]), pd.Series([9.0, 11.0, 12.0])
    tr = T.true_range(high, low, close)
    assert tr.tolist() == [2.0, 3.0, 4.0]              # max(H-L, |H-prevC|, |L-prevC|)


def test_supertrend_direction_follows_trend():
    n = 60
    close = pd.Series(np.concatenate([np.linspace(100, 160, n), np.linspace(160, 90, n)]))
    line, direction = T.supertrend(close + 1, close - 1, close)
    assert direction.iloc[n - 1] == 1 and direction.iloc[-1] == -1
    assert line.iloc[n - 1] < close.iloc[n - 1] and line.iloc[-1] > close.iloc[-1]


def test_returns_volatility_and_beta():
    close = pd.Series([100.0, 110.0, 121.0])
    assert T.period_return(close, 2).iloc[-1] == pytest.approx(21.0)
    rng = np.random.default_rng(7)
    market = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))))
    double = pd.Series(100 * np.exp(np.cumsum(2 * np.log(market / market.shift(1)).fillna(0))))
    assert T.beta(market, market) == pytest.approx(1.0)
    frame = pd.DataFrame({"same": market, "twice": double})
    b = T.beta_matrix(frame, market)
    assert b["same"] == pytest.approx(1.0)
    assert 1.9 < b["twice"] < 2.1
    assert T.beta_matrix(frame.head(30), market.head(30)).isna().all()      # too little history -> no beta


def test_relative_strength_rank_is_1_to_99():
    scores = pd.Series({"a": 0.5, "b": -0.2, "c": 0.1, "d": np.nan})
    ranks = T.percentile_rank_1_99(scores)
    assert ranks["a"] == 99 and ranks["b"] >= 1 and ranks["a"] > ranks["c"] > ranks["b"]
    assert np.isnan(ranks["d"])


def test_weekly_resample_keeps_ohlc_semantics():
    idx = pd.to_datetime(["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"])
    df = pd.DataFrame({"open": [10, 11, 12, 13, 14, 15.0], "high": [11, 13, 12.5, 14, 16, 15.5],
                       "low": [9, 10.5, 11, 12, 13.5, 14.5], "close": [11, 12, 12.2, 13.5, 15, 15.2],
                       "volume": [100, 100, 100, 100, 100, 50.0], "deliv_qty": [50, 50, 50, 50, 50, 25.0]}, index=idx)
    w = T.resample_ohlcv(df, "W")
    assert len(w) == 2
    first = w.iloc[0]
    assert (first["open"], first["high"], first["low"], first["close"], first["volume"]) == (10, 16, 9, 15, 500)
    assert first["deliv_pct"] == pytest.approx(50.0)
    assert w.index[0] == pd.Timestamp("2026-12-11")       # stamped with the last trading day in the week
