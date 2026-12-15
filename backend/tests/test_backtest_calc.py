"""Backtest engine checked by hand: Indian costs, fills, splits, delistings, stops, slots, rebalancing, statistics."""
from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from marketlens.calc import backtest as B

FREE = B.CostModel(brokerage_pct=0, brokerage_cap=0, stt_pct=0, stamp_pct=0, exchange_pct=0, sebi_per_crore=0, gst_pct=0,
                   dp_per_sell=0, slippage_bps=0)


def test_delivery_charges_by_hand():
    c = B.CostModel()
    buy = B.trade_charges(100000.0, "buy", c)
    # brokerage min(0.03% = 30, cap 20) = 20; STT 0.1% = 100; stamp 0.015% = 15; NSE 0.00297% = 2.97;
    # SEBI Rs 10/crore = 0.10; GST 18% x (20 + 2.97 + 0.10) = 4.1526 -> 4.15. Total 142.22
    assert buy == {"brokerage": 20.0, "stt": 100.0, "stamp": 15.0, "exchange": 2.97, "sebi": 0.10, "gst": 4.15, "dp": 0.0,
                   "total": 142.22}
    sell = B.trade_charges(100000.0, "sell", c)
    # no stamp duty; DP charge 15.34 per sell -> 20 + 100 + 2.97 + 0.10 + 4.15 + 15.34 = 142.56
    assert sell["stamp"] == 0.0 and sell["dp"] == 15.34 and sell["total"] == 142.56
    small = B.trade_charges(10000.0, "buy", c)
    # brokerage 0.03% = 3 (under the cap); STT 10; stamp 1.50; NSE 0.297 -> 0.30; SEBI 0.01; GST 18% x 3.307 = 0.595 -> 0.60
    assert small["brokerage"] == 3.0 and small["exchange"] == 0.30 and small["gst"] == 0.60 and small["total"] == 15.41
    # Round trip on Rs 1 lakh: (142.22 + 142.56) / 1,00,000 = 0.28478% plus 2 x 10 bps slippage = 0.48478%
    assert B.round_trip_cost_pct(100000.0, c) == pytest.approx(0.48478)
    assert B.trade_charges(0, "buy", c)["total"] == 0.0


def test_cost_model_from_settings_ignores_bad_values():
    c = B.CostModel.from_dict({"stt_pct": "0.2", "gst_pct": -5, "slippage_bps": float("nan"), "unknown": 1})
    assert c.stt_pct == 0.2 and c.gst_pct == 18.0 and c.slippage_bps == 10.0


def days(n: int) -> list[date]:
    out, d = [], date(2025, 1, 6)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bar(px: float, raw: float | None = None, o: float | None = None) -> B.Bar:
    o = px if o is None else o
    raw = px if raw is None else raw
    return B.Bar(open=o, high=max(o, px), low=min(o, px), close=px, raw_close=raw, raw_open=raw * o / px)


def sig(isin: str, at: int, hold: int, rank: float = 0.0, fld: str = "open", rebalance: bool = False) -> B.Signal:
    return B.Signal(id=f"{isin}:{at}", isin=isin, symbol=isin, entry_index=at, entry_field=fld, hold_sessions=hold,
                    rank=rank, adv=1e12, rebalance=rebalance)


def test_entry_exit_cash_and_no_lookahead():
    cal = days(6)
    bars = {"A": {i: bar(100.0 + 10 * i) for i in range(6)}}
    cfg = B.Config(capital=100000.0, max_positions=5, position_pct=50, max_alloc_pct=50, adv_cap_pct=None)
    r = B.simulate(cal, bars, [sig("A", 2, 2)], cfg, FREE)
    eq = [e["equity"] for e in r["equity"]]
    assert eq[0] == eq[1] == 100000.0                                      # nothing held before the signal session
    t = r["trades"][0]
    # Enters at the day-2 open (120): 50% of 1,00,000 = 50,000 -> 416 whole shares. Exits at the day-4 close (140).
    assert t["entry_date"] == cal[2].isoformat() and t["qty"] == 416 and t["exit_date"] == cal[4].isoformat()
    assert t["gross_return_pct"] == pytest.approx(140 / 120 * 100 - 100)
    assert t["net_pnl"] == pytest.approx(416 * 20)
    assert eq[-1] == pytest.approx(100000 + 416 * 20)


def test_split_during_holding_creates_no_phantom_return():
    cal = days(5)
    # Adjusted price is flat at 50; the raw price was 100 before a 1:2 split effective on day 2.
    bars = {"S": {i: bar(50.0, raw=100.0 if i < 2 else 50.0) for i in range(5)}}
    cfg = B.Config(capital=100000.0, position_pct=10, max_alloc_pct=10, adv_cap_pct=None)
    r = B.simulate(cal, bars, [sig("S", 0, 4)], cfg, FREE)
    t = r["trades"][0]
    assert t["qty"] == 100                                                 # 10,000 / raw 100: whole shares at the raw price
    assert t["net_pnl"] == pytest.approx(0.0) and t["gross_return_pct"] == pytest.approx(0.0)
    assert r["equity"][-1]["equity"] == pytest.approx(100000.0)


def test_stock_that_stops_trading_is_closed_at_its_last_price():
    cal = days(8)
    bars = {"D": {0: bar(100.0), 1: bar(90.0), 2: bar(80.0)}}            # last bar on day 2, then delisted
    cfg = B.Config(capital=100000.0, position_pct=10, max_alloc_pct=10, adv_cap_pct=None)
    r = B.simulate(cal, bars, [sig("D", 0, 6)], cfg, FREE, last_index={"D": 2})
    t = r["trades"][0]
    assert t["exit_reason"] == "stopped_trading" and t["exit_date"] == cal[3].isoformat()
    assert t["exit_price"] == pytest.approx(80.0) and t["gross_return_pct"] == pytest.approx(-20.0)
    assert t["flags"]


def test_stop_loss_fills_at_next_open():
    cal = days(6)
    bars = {"A": {0: bar(100.0), 1: bar(95.0), 2: bar(89.0), 3: bar(85.0, o=86.0), 4: bar(120.0), 5: bar(120.0)}}
    cfg = B.Config(capital=100000.0, position_pct=10, max_alloc_pct=10, adv_cap_pct=None, stop_loss_pct=10)
    r = B.simulate(cal, bars, [sig("A", 0, 5)], cfg, FREE)
    t = r["trades"][0]
    # Day 2 closes at 89, below 90 (10% under the 100 entry): sold at the day-3 open of 86, not at 89 or 90.
    assert t["exit_reason"] == "stop_loss" and t["exit_date"] == cal[3].isoformat() and t["exit_price"] == pytest.approx(86.0)


def test_slots_rank_and_repeat_signal():
    cal = days(6)
    bars = {k: {i: bar(100.0) for i in range(6)} for k in "ABC"}
    cfg = B.Config(capital=100000.0, max_positions=1, position_pct=10, max_alloc_pct=10, adv_cap_pct=None)
    r = B.simulate(cal, bars, [sig("A", 0, 3, rank=1), sig("B", 0, 3, rank=5), sig("B", 2, 3, rank=5)], cfg, FREE)
    assert [t["isin"] for t in r["trades"]] == ["B"]                       # the higher-ranked signal took the slot
    assert r["trades"][0]["exit_date"] == cal[5].isoformat()               # the repeat extended the holding to day 5
    assert r["skipped"] == {"all position slots were full": 1, "already held: holding extended": 1}


def test_rebalance_sells_what_was_not_reselected():
    cal = days(6)
    bars = {k: {i: bar(100.0 + i) for i in range(6)} for k in "ABC"}
    cfg = B.Config(capital=100000.0, max_positions=2, position_pct=40, max_alloc_pct=40, adv_cap_pct=None)
    signals = [sig("A", 0, 3, 2, rebalance=True), sig("B", 0, 3, 1, rebalance=True),
               sig("A", 3, 3, 2, rebalance=True), sig("C", 3, 3, 1, rebalance=True)]
    r = B.simulate(cal, bars, signals, cfg, FREE)
    by = {t["isin"]: t for t in r["trades"]}
    assert by["B"]["exit_reason"] == "rebalance" and by["B"]["exit_date"] == cal[3].isoformat()
    assert by["C"]["entry_date"] == cal[3].isoformat()                     # bought in the slot B freed that morning
    assert by["A"]["entry_date"] == cal[0].isoformat()                     # kept, not sold and bought back


def test_price_break_closes_at_previous_close():
    cal = days(6)
    # Day 3's adjusted close doubles because a bogus factor was recorded (bonus debentures read as a share bonus).
    bars = {"A": {0: bar(100.0), 1: bar(101.0), 2: bar(102.0), 3: bar(204.0), 4: bar(205.0), 5: bar(206.0)}}
    cfg = B.Config(capital=100000.0, position_pct=10, max_alloc_pct=10, adv_cap_pct=None)
    r = B.simulate(cal, bars, [sig("A", 0, 5), sig("A", 3, 2)], cfg, FREE, breaks={"A": {3}})
    t = r["trades"][0]
    assert t["exit_reason"] == "price_break" and t["exit_date"] == cal[2].isoformat() and t["exit_price"] == pytest.approx(102.0)
    assert t["gross_return_pct"] == pytest.approx(2.0)                     # not +104%
    assert len(r["trades"]) == 1 and r["skipped"] == {"price series broken by a corporate action on the entry session": 1}


def test_costs_flow_into_net_returns():
    cal = days(4)
    bars = {"A": {i: bar(1000.0) for i in range(4)}}
    cfg = B.Config(capital=10_00_000.0, position_pct=10, max_alloc_pct=10, adv_cap_pct=None)
    c = B.CostModel()
    t = B.simulate(cal, bars, [sig("A", 0, 2)], cfg, c)["trades"][0]
    assert t["gross_return_pct"] == pytest.approx(0.0)
    assert t["net_pnl"] < 0 and t["costs"] == pytest.approx(t["charges"] + t["slippage"])
    assert t["net_return_pct"] == pytest.approx(-B.round_trip_cost_pct(t["value_in"], c), abs=0.01)


def test_performance_statistics_by_hand():
    d = [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3), date(2025, 1, 1)]
    v = [100.0, 110.0, 99.0, 121.0]
    p = B.performance(d, v, rf_pct=0.0)
    assert p["total_return_pct"] == pytest.approx(21.0)
    assert p["cagr_pct"] == pytest.approx((1.21 ** (365.25 / 366) - 1) * 100)
    assert p["max_drawdown_pct"] == pytest.approx(-10.0)                  # 110 -> 99
    assert p["max_drawdown_peak"] == "2024-01-02" and p["max_drawdown_trough"] == "2024-01-03"
    # returns 0.10, -0.10, 0.222222: mean 0.074074, sample sd 0.162410 -> Sharpe 0.074074 / 0.162410 x sqrt(252)
    r = [0.10, -0.10, 121 / 99 - 1]
    mean = sum(r) / 3
    sd = math.sqrt(sum((x - mean) ** 2 for x in r) / 2)
    assert p["sharpe"] == pytest.approx(mean / sd * math.sqrt(252))
    # downside deviation = sqrt((0 + 0.01 + 0) / 3) = 0.057735
    assert p["sortino"] == pytest.approx(mean / math.sqrt(0.01 / 3) * math.sqrt(252))
    assert B.drawdown_series(v) == pytest.approx([0.0, 0.0, -10.0, 0.0])
    assert B.performance([d[0]], [100.0])["total_return_pct"] is None


def test_trade_stats_and_turnover():
    trades = [{"net_return_pct": 10.0, "sessions_held": 10, "value_in": 50000.0},
              {"net_return_pct": -5.0, "sessions_held": 20, "value_in": 50000.0},
              {"net_return_pct": 1.0, "sessions_held": 30, "value_in": 100000.0}]
    s = B.trade_stats(trades)
    assert s["trades"] == 3 and s["win_rate_pct"] == pytest.approx(200 / 3) and s["avg_return_pct"] == pytest.approx(2.0)
    assert s["median_return_pct"] == 1.0 and s["avg_sessions_held"] == 20.0
    assert B.turnover(trades, [100000.0, 100000.0], 2.0) == pytest.approx(1.0)   # 2,00,000 bought / 1,00,000 / 2 years
