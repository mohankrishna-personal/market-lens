"""Portfolio maths against hand-checked examples.

Sources of the expected values:
* XIRR: Microsoft's documented XIRR example (answer 0.373362535), plus cases worked out by hand below.
* Grandfathering: the four illustrations in CBDT's FAQ on long-term capital gains under section 112A (Feb 2018).
* Everything else: worked out by hand in the comments next to each assertion.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal as D

import pytest

from marketlens.calc import portfolio as P


def T(id, kind, d, qty, price=None, charges="0", stt="0", isin="INE000A01011", ratio=None, asset="equity"):
    return P.Trade(id, isin, kind, date.fromisoformat(d), D(str(qty)), None if price is None else D(str(price)),
                   D(charges), D(stt), None if ratio is None else D(str(ratio)), asset)


# ============================================================================ XIRR, CAGR, TWR

def test_xirr_microsoft_documented_example():
    flows = [(date(2008, 1, 1), -10000), (date(2008, 3, 1), 2750), (date(2008, 10, 30), 4250),
             (date(2009, 2, 15), 3250), (date(2009, 4, 1), 2750)]
    assert P.xirr(flows) == pytest.approx(0.373362535, abs=1e-8)


def test_xirr_one_year_ten_percent():
    # 365 days apart: 110000 / 100000 - 1 = 10% exactly.
    assert P.xirr([(date(2023, 1, 1), -100000), (date(2024, 1, 1), 110000)]) == pytest.approx(0.10, abs=1e-10)


def test_xirr_two_instalments_closed_form():
    # 50,000 on 1 Apr 2022 and 1 Apr 2023, worth 1,21,000 on 31 Mar 2024 (exactly 365 and 730 days).
    # 50000 x^2 + 50000 x = 121000  ->  x = (-1 + sqrt(1 + 4 x 2.42)) / 2.
    x = (-1 + math.sqrt(1 + 4 * 2.42)) / 2
    flows = [(date(2022, 4, 1), D("-50000")), (date(2023, 4, 1), D("-50000")), (date(2024, 3, 31), D("121000"))]
    assert P.xirr(flows) == pytest.approx(x - 1, abs=1e-9)
    assert P.xirr(flows) == pytest.approx(0.134013465, abs=1e-8)


def test_xirr_loss_and_degenerate_cases():
    assert P.xirr([(date(2023, 1, 1), -100000), (date(2024, 1, 1), 50000)]) == pytest.approx(-0.5, abs=1e-10)
    assert P.xirr([(date(2023, 1, 1), -100), (date(2024, 1, 1), -50)]) is None          # no money ever came back
    assert P.xirr([(date(2023, 1, 1), -100), (date(2023, 1, 1), 120)]) is None          # all on one day
    assert P.xirr([(date(2023, 1, 1), -100)]) is None
    assert P.xirr([]) is None
    # A total loss: the rate tends to -100%; the answer stays finite (never NaN or Infinity).
    r = P.xirr([(date(2023, 1, 1), -100000), (date(2024, 1, 1), 1)])
    assert r is not None and math.isfinite(r) and r < -0.99


def test_cagr():
    assert P.cagr(100, 121, 730) == pytest.approx(0.10, abs=1e-12)
    assert P.cagr(100, 121, 200) is None            # under a year is not annualised
    assert P.cagr(0, 121, 730) is None
    assert P.cagr(100, -5, 730) is None


def test_time_weighted_return_ignores_money_added():
    # Day 1: 1,000 in. Day 2: worth 1,100 (+10%). Day 3: 1,100 more added and the whole is worth 2,310:
    # (2310 - 1100) / 1100 - 1 = +10%. Chained: 1.1 x 1.1 - 1 = 21%, whatever the amounts added.
    s = [(date(2024, 1, 1), 1000.0, 1000.0, 0.0), (date(2024, 1, 2), 1100.0, 0.0, 0.0), (date(2024, 1, 3), 2310.0, 1100.0, 0.0)]
    out = P.time_weighted(s)
    assert out["total"] == pytest.approx(0.21, abs=1e-12)
    assert out["annualised"] is None                 # three days: not annualised


# ============================================================================ tax lots

def test_fifo_with_charges_and_stt_kept_out_of_tax_cost():
    trades = [
        T(1, "buy", "2023-01-10", 100, 100, charges="20", stt="10"),
        T(2, "buy", "2023-06-01", 50, 120, charges="10", stt="6"),
        T(3, "sell", "2024-02-01", 120, 150, charges="30", stt="18"),
    ]
    led = P.build_ledger(trades)
    m1, m2 = led.matches
    # First lot: 100 shares, cost 10,000 + 20 = 10,020 (10,010 for tax, without the 10 of STT); held > 12 months.
    assert (m1.qty, m1.term, m1.buy_date) == (D(100), "long", date(2023, 1, 10))
    assert P.money(m1.sale_value) == D("15000.00")
    assert P.money(m1.proceeds) == D("14975.00")          # 15,000 - 30 x 100/120
    assert P.money(m1.proceeds_tax) == D("14990.00")      # STT (18 x 100/120 = 15) is not deductible
    assert P.money(m1.cost) == D("10020.00") and P.money(m1.cost_tax) == D("10010.00")
    assert P.money(m1.gain) == D("4955.00") and P.money(m1.gain_tax) == D("4980.00")
    # Second lot: 20 of 50 shares at (6,000 + 10) / 50 = 120.20 (120.08 for tax); held under 12 months.
    assert (m2.qty, m2.term) == (D(20), "short")
    assert P.money(m2.proceeds) == D("2995.00") and P.money(m2.proceeds_tax) == D("2998.00")
    assert P.money(m2.cost) == D("2404.00") and P.money(m2.cost_tax) == D("2401.60")
    assert P.money(m2.gain) == D("591.00") and P.money(m2.gain_tax) == D("596.40")
    (left,) = led.lots
    assert left.qty == D(30) and left.unit_cost == D("120.2") and left.acquired == date(2023, 6, 1)


def test_long_term_needs_more_than_twelve_months():
    assert not P.is_long_term(date(2023, 3, 15), date(2024, 3, 15))     # exactly twelve months: short term
    assert P.is_long_term(date(2023, 3, 15), date(2024, 3, 16))
    assert not P.is_long_term(date(2024, 2, 29), date(2025, 2, 28))     # leap day: a year later is 28 Feb
    assert P.is_long_term(date(2024, 2, 29), date(2025, 3, 1))


def test_intraday_is_matched_before_delivery_lots():
    trades = [
        T(1, "buy", "2024-01-02", 100, 400),
        T(2, "buy", "2024-06-03", 50, 500, charges="5"),
        T(3, "sell", "2024-06-03", 80, 510, charges="8"),
    ]
    led = P.build_ledger(trades)
    intraday = [m for m in led.matches if m.term == "intraday"]
    delivery = [m for m in led.matches if m.term != "intraday"]
    # 50 shares bought and sold that day: 50 x 510 - 8 x 50/80 - (50 x 500 + 5) = 25,500 - 5 - 25,005 = 490.
    assert len(intraday) == 1 and intraday[0].qty == D(50)
    assert P.money(intraday[0].gain) == D("490.00")
    # The other 30 sold come from the January lot (FIFO): 30 x 510 - 3 - 30 x 400 = 3,297, short term.
    (m,) = delivery
    assert m.qty == D(30) and m.buy_date == date(2024, 1, 2) and m.term == "short"
    assert P.money(m.gain) == D("3297.00")
    assert sum(lot.qty for lot in led.lots) == D(70)


@pytest.mark.parametrize("cost, fmv, sale, expected_cost, expected_gain", [
    ("100", "200", "250", "200", "50"),     # CBDT FAQ illustration 1: cost stepped up to the 31 Jan 2018 value
    ("100", "200", "150", "150", "0"),      # illustration 2: sale below FMV -> cost = sale value, no gain
    ("100", "50", "150", "100", "50"),      # illustration 3: FMV below cost -> actual cost
    ("100", "200", "50", "100", "-50"),     # illustration 4: a loss stays a loss on the actual cost
])
def test_grandfathering_cbdt_illustrations(cost, fmv, sale, expected_cost, expected_gain):
    isin = "INE111A01011"
    trades = [T(1, "buy", "2017-01-01", 1, cost, isin=isin), T(2, "sell", "2018-04-01", 1, sale, isin=isin)]
    led = P.build_ledger(trades, fmv_2018={isin: D(fmv)})
    (m,) = led.matches
    assert m.term == "long"
    assert m.cost_for_tax == D(expected_cost)
    assert m.gain_tax == D(expected_gain)


def test_no_grandfathering_after_31_jan_2018_or_when_short_term():
    isin = "INE111A01011"
    led = P.build_ledger([T(1, "buy", "2018-02-01", 1, 100, isin=isin), T(2, "sell", "2019-06-01", 1, 250, isin=isin)],
                         fmv_2018={isin: D(200)})
    assert led.matches[0].cost_for_tax == D(100) and not led.matches[0].grandfathered
    led = P.build_ledger([T(1, "buy", "2017-10-01", 1, 100, isin=isin), T(2, "sell", "2018-06-01", 1, 250, isin=isin)],
                         fmv_2018={isin: D(200)})
    assert led.matches[0].term == "short" and led.matches[0].cost_for_tax == D(100)


def test_bonus_creates_nil_cost_lot_from_allotment_date():
    isin = "INE002A01018"
    trades = [T(1, "buy", "2023-01-02", 100, 1000, isin=isin), T(2, "sell", "2024-12-02", 150, 600, isin=isin)]
    bonus = P.Action(isin, "bonus", date(2024, 10, 28), date(2024, 10, 28), D(1), "BONUS 1:1")
    led = P.build_ledger(trades, [bonus])
    first, second = led.matches
    # The original 100 (long term): 60,000 - 1,00,000 = a long-term loss of 40,000.
    assert (first.qty, first.term, P.money(first.gain)) == (D(100), "long", D("-40000.00"))
    # 50 of the 100 bonus shares (nil cost, acquired 28 Oct 2024): a short-term gain of 30,000.
    assert (second.qty, second.term, second.lot_origin, P.money(second.gain)) == (D(50), "short", "bonus", D("30000.00"))
    assert sum(lot.qty for lot in led.lots) == D(50)
    assert led.events[0]["held_before"] == D(100) and led.events[0]["held_after"] == D(200)


def test_bonus_on_the_ex_date_is_not_earned_by_that_days_purchase():
    isin = "INE002A01018"
    bonus = P.Action(isin, "bonus", date(2024, 10, 28), date(2024, 10, 28), D(1))
    led = P.build_ledger([T(1, "buy", "2024-10-25", 10, 2700, isin=isin), T(2, "buy", "2024-10-28", 10, 1350, isin=isin)], [bonus])
    assert sum(lot.qty for lot in led.lots) == D(30)     # 10 + 10 bonus + 10 bought on the ex-date


def test_split_keeps_date_and_divides_cost_and_fmv():
    isin = "INE040A01034"
    split = P.Action(isin, "split", date(2019, 9, 19), date(2019, 9, 19), D(2), "FV 2 to 1")
    led = P.build_ledger([T(1, "buy", "2019-01-10", 10, 2000, isin=isin), T(2, "sell", "2020-01-15", 20, 1200, isin=isin)], [split])
    (m,) = led.matches
    assert (m.qty, m.term, m.buy_date) == (D(20), "long", date(2019, 1, 10))
    assert P.money(m.cost) == D("20000.00") and P.money(m.gain) == D("4000.00")
    # Bought in 2017 at 1,500 with a 31 Jan 2018 high of 1,800, then split 1:2 -> 750 cost, 900 FMV a share.
    led = P.build_ledger([T(1, "buy", "2017-06-01", 10, 1500, isin=isin), T(2, "sell", "2020-01-15", 20, 1000, isin=isin)], [split],
                         fmv_2018={isin: D(1800)})
    (m,) = led.matches
    assert m.fmv == D(18000) and m.cost_for_tax == D(18000) and m.gain_tax == D(2000)   # max(15000, min(18000, 20000))


def test_selling_more_than_recorded_is_flagged_not_guessed():
    led = P.build_ledger([T(1, "buy", "2024-01-02", 10, 100), T(2, "sell", "2024-03-01", 15, 120)])
    assert [m.term for m in led.matches] == ["short", "unmatched"]
    assert led.matches[1].qty == D(5) and led.matches[1].gain is None
    assert led.warnings and led.warnings[0]["kind"] == "unmatched_sell"


def test_opening_balance_without_price_has_unknown_gain():
    led = P.build_ledger([T(1, "opening", "2024-01-31", 10, None), T(2, "sell", "2024-06-03", 4, 150)])
    (m,) = led.matches
    assert m.cost is None and m.gain is None and m.gain_tax is None and "not recorded" in (m.note or "")


def test_estimated_dividends_use_shares_held_before_the_ex_date():
    trades = [T(1, "buy", "2024-05-02", 100, 500), T(2, "buy", "2024-08-01", 50, 510)]
    out = P.estimated_dividends(trades, [], [(date(2024, 8, 1), D("10"))])
    assert out == [{"date": date(2024, 8, 1), "qty": D(100), "per_share": D(10), "amount": D("1000.00")}]


# ============================================================================ tax summary

def M(sell, term, gain, rate_date=None):
    g = D(str(gain))
    proceeds = D(1000000) + g
    m = P.Match("X", 1, date.fromisoformat(sell), date(2020, 1, 1), D(1), proceeds, proceeds, proceeds,
                D(1000000), D(1000000), term=term)
    m.cost_for_tax = D(1000000)
    return m


def test_fy_tax_across_the_july_2024_rate_change():
    rules = P.DEFAULT_TAX_RULES
    ms = [M("2024-06-10", "long", 100000), M("2024-09-10", "long", 150000), M("2024-05-01", "short", 50000),
          M("2024-10-01", "short", 40000), M("2025-01-15", "short", -30000), M("2025-02-01", "long", -20000)]
    out = P.fy_tax(ms, rules)
    # Short-term loss 30,000 absorbs the 20% gains first (40,000 -> 10,000). Long-term loss 20,000 absorbs the
    # 12.5% gains (150,000 -> 130,000); the 1.25 lakh exemption (limit at 31 Mar 2025) then leaves 5,000 at 12.5%.
    assert out["exemption_used"] == D("125000.00")
    lines = {(x["kind"], x["rate"]): x["taxable"] for x in out["tax_lines"]}
    assert lines == {("Short-term", 15.0): D("50000.00"), ("Short-term", 20.0): D("10000.00"),
                     ("Long-term", 10.0): D("100000.00"), ("Long-term", 12.5): D("5000.00")}
    # 7,500 + 2,000 + 10,000 + 625 = 20,125; with 4% cess 20,930.
    assert out["tax_before_cess"] == D("20125.00") and out["tax_estimate"] == D("20930.00")


def test_short_term_loss_sets_off_long_term_gain_but_not_the_reverse():
    rules = P.DEFAULT_TAX_RULES
    out = P.fy_tax([M("2025-06-02", "short", -50000), M("2025-07-01", "long", 200000)], rules)
    # 2,00,000 - 50,000 - 1,25,000 exemption = 25,000 at 12.5% = 3,125; + 4% cess = 3,250.
    assert out["taxable_long_term"] == D("25000.00") and out["tax_estimate"] == D("3250.00")
    out = P.fy_tax([M("2025-06-02", "short", 100000), M("2025-07-01", "long", -40000)], rules)
    assert out["taxable_short_term"] == D("100000.00") and out["tax_before_cess"] == D("20000.00")
    assert out["loss_carried_forward_long"] == D("40000.00")


def test_long_term_gains_before_april_2018_were_exempt():
    out = P.fy_tax([M("2017-12-01", "long", 50000)], P.DEFAULT_TAX_RULES)
    assert out["tax_before_cess"] == D("0.00")


def test_fy_labels():
    assert P.fy_of(date(2024, 6, 15)) == "FY2024-25"
    assert P.fy_of(date(2025, 3, 31)) == "FY2024-25"
    assert P.fy_of(date(2025, 4, 1)) == "FY2025-26"
    assert P.fy_bounds("FY2024-25") == (date(2024, 4, 1), date(2025, 3, 31))


# ============================================================================ diagnostics and journal

def test_concentration_overlap_and_diversification():
    w = {"a": 0.25, "b": 0.25, "c": 0.25, "d": 0.25}
    assert P.hhi(w) == pytest.approx(0.25) and P.effective_number(w) == pytest.approx(4.0)
    assert P.overlap({"a": 0.6, "b": 0.4}, {"a": 0.3, "c": 0.7}) == pytest.approx(0.3)
    out = P.diversification_score(w, {"a": "IT", "b": "IT", "c": "Banks", "d": "Banks"},
                                  {"a": "Large", "b": "Mid", "c": "Large", "d": "Mid"}, 0.3)
    # stocks 4/20 = 0.2; sectors 2/8 = 0.25; correlation 1 - 0.3/0.6 = 0.5; size 2/2.5 = 0.8
    # 0.35 x 0.2 + 0.30 x 0.25 + 0.20 x 0.5 + 0.15 x 0.8 = 0.365 -> 37 (half up)
    assert out["score"] == 37
    no_corr = P.diversification_score(w, {}, {}, None)       # only the stock count is known: 0.2 -> 20
    assert no_corr["score"] == 20 and set(no_corr["left_out"]) == {"sectors", "correlation", "size"}
    assert P.diversification_score({}, {}, {}, None)["score"] is None


def test_portfolio_pe_counts_losses():
    assert P.portfolio_pe([(100.0, 10.0, 200.0), (100.0, 20.0, 400.0)])["pe"] == pytest.approx(20.0)
    assert P.portfolio_pe([(100.0, 10.0, 200.0), (100.0, -5.0, 100.0)])["pe"] is None
    out = P.portfolio_pe([(100.0, 10.0, 200.0), (100.0, None, None)])
    assert out["pe"] == pytest.approx(20.0) and out["coverage"] == pytest.approx(0.5)


def test_percentile_ranks_and_size_buckets():
    assert P.percentile_ranks([1.0, 2.0, None, 3.0]) == [pytest.approx(100 / 6), 50.0, None, pytest.approx(500 / 6)]
    assert [P.size_bucket(r) for r in (1, 100, 101, 250, 251, None)] == ["Large", "Large", "Mid", "Mid", "Small", None]


def test_r_multiples_and_journal_stats():
    assert P.r_multiple("long", D(100), D(95), D(110)) == D(2)
    assert P.r_multiple("short", D(200), D(210), D(190)) == D(1)
    assert P.r_multiple("long", D(50), D(48), D(47)) == D("-1.5")
    assert P.r_multiple("long", D(100), D(100), D(110)) is None      # no risk defined
    assert P.r_multiple("long", D(100), D(105), D(110)) is None      # stop above a long entry
    trades = [{"setup": "Breakout", "pnl": D(1000), "r": D(2)}, {"setup": "PEAD", "pnl": D(500), "r": D(1)},
              {"setup": "Breakout", "pnl": D(-300), "r": D("-1.5")}]
    s = P.journal_stats(trades)
    assert s["win_rate"] == pytest.approx(2 / 3) and s["avg_r"] == pytest.approx(0.5)
    assert s["profit_factor"] == pytest.approx(1500 / 300) and s["total_pnl"] == D("1200.00")
    assert s["best_setup"] == "PEAD" and s["worst_setup"] == "Breakout"


def test_decimal_parsing():
    assert P.dec("1,23,456.78") == D("123456.78")
    assert P.dec("(250.50)") == D("-250.50")
    assert P.dec("₹ 12.5") == D("12.5")
    assert P.dec(float("nan")) is None and P.dec("—") is None and P.dec("") is None
    assert P.dec(0.1) == D("0.1")
