"""Ratio engine against a hand-worked company (all figures in Rs crore)."""
import pytest

from marketlens.calc import ratios
from marketlens.calc.ratios import Ctx, compute, resolve

PL = {"revenue": 1000.0, "total_expenses": 800.0, "other_income": 20.0, "depreciation": 40.0, "interest": 30.0,
      "pbt": 150.0, "tax": 37.5, "pat": 112.5}
BS = {"equity_capital": 100.0, "reserves": 400.0, "borrowings": 200.0, "cash": 50.0, "total_assets": 900.0,
      "receivables": 100.0, "inventory": 150.0, "payables": 80.0, "current_assets": 400.0, "current_liabilities": 200.0}
BS_PREV = {"equity_capital": 100.0, "reserves": 300.0, "borrowings": 250.0, "total_assets": 800.0}
CF = {"cfo": 130.0, "capex": 60.0}


def ctx(**over) -> Ctx:
    base = dict(pl=PL, cf=CF, bs=BS, bs_prev=BS_PREV, price=90.0, shares=1e8, market_cap=900.0,
                pl_period="FY to Mar 2026", basis="C", source="test", dividend_amount=45.0)
    base.update(over)
    return Ctx(**base)


def test_derived_line_items():
    assert resolve(PL, "operating_profit") == 200.0        # 1000 - 800
    assert resolve(PL, "ebitda") == 220.0                  # operating profit + other income
    assert resolve(PL, "ebit") == 180.0                    # PBT + interest
    assert resolve(BS, "equity") == 500.0                  # capital + reserves
    assert resolve(BS, "capital_employed") == 700.0        # equity + borrowings
    assert resolve(BS, "invested_capital") == 650.0        # capital employed - cash
    assert resolve(BS, "net_debt") == 150.0
    assert resolve(CF, "fcf") == 70.0
    assert resolve({}, "equity") is None                   # missing stays missing


def test_hand_checked_ratios():
    m = {k: v.value for k, v in compute(ctx()).items()}
    assert m["pe"] == pytest.approx(8.0)                   # 900 / 112.5
    assert m["pb"] == pytest.approx(1.8)                   # 900 / 500
    assert m["enterprise_value"] == pytest.approx(1050.0)  # 900 + 200 - 50
    assert m["ev_ebitda"] == pytest.approx(1050 / 220)
    assert m["roe"] == pytest.approx(25.0)                 # 112.5 / avg(500, 400)
    assert m["roce"] == pytest.approx(180 / 675 * 100)     # EBIT / avg(700, 650)
    assert m["roic"] == pytest.approx(135 / 650 * 100)     # 180 x (1 - 25%) / avg(650, 650)
    assert m["roa"] == pytest.approx(112.5 / 850 * 100)
    assert m["opm"] == pytest.approx(20.0)
    assert m["npm"] == pytest.approx(11.25)
    assert m["debt_to_equity"] == pytest.approx(0.4)
    assert m["interest_coverage"] == pytest.approx(6.0)
    assert m["net_debt_to_ebitda"] == pytest.approx(150 / 220)
    assert m["current_ratio"] == pytest.approx(2.0)
    assert m["quick_ratio"] == pytest.approx(1.25)
    assert m["debtor_days"] == pytest.approx(36.5)
    assert m["inventory_days"] == pytest.approx(54.75)
    assert m["payable_days"] == pytest.approx(29.2)
    assert m["cash_conversion_cycle"] == pytest.approx(62.05)
    assert m["fcf"] == pytest.approx(70.0)
    assert m["cfo_to_pat"] == pytest.approx(130 / 112.5)
    assert m["eps"] == pytest.approx(11.25)                # 112.5 cr / 10 cr shares
    assert m["bvps"] == pytest.approx(50.0)
    assert m["dps"] == pytest.approx(4.5)
    assert m["dividend_yield"] == pytest.approx(5.0)
    assert m["dividend_payout"] == pytest.approx(40.0)
    assert m["asset_turnover"] == pytest.approx(1000 / 850)
    assert m["tax_rate"] == pytest.approx(25.0)


def test_dupont_five_stages_multiply_back_to_roe():
    m = compute(ctx())
    assert m["dupont_tax_burden"].value == pytest.approx(0.75)
    assert m["dupont_interest_burden"].value == pytest.approx(150 / 180)
    assert m["dupont_ebit_margin"].value == pytest.approx(0.18)
    assert m["dupont_asset_turnover"].value == pytest.approx(1000 / 850)
    assert m["dupont_leverage"].value == pytest.approx(850 / 450)
    assert m["dupont_roe"].value == pytest.approx(m["roe"].value)      # both 25%


def test_every_metric_explains_itself():
    m = compute(ctx())["roe"].to_dict()
    assert m["inputs"] == {"net_profit": 112.5, "avg_shareholders_funds": 450.0}
    assert m["period"] == "FY to Mar 2026" and m["basis"] == "C" and m["source"] == "test"
    assert m["calculated_on"]


def test_negative_earnings():
    loss = {**PL, "pbt": -40.0, "tax": 0.0, "pat": -40.0}
    m = compute(ctx(pl=loss))
    assert m["pe"].value is None and "negative" in m["pe"].reason
    assert m["cfo_to_pat"].value is None
    assert m["dividend_payout"].value is None
    assert m["roe"].value == pytest.approx(-40 / 450 * 100)             # a negative return is still a number
    assert m["eps"].value == pytest.approx(-4.0)
    assert m["tax_rate"].value is None


def test_zero_earnings_and_zero_denominators():
    m = compute(ctx(pl={**PL, "pat": 0.0}))
    assert m["pe"].value is None
    m = compute(ctx(pl={**PL, "interest": 0.0}))
    assert m["interest_coverage"].value is None and "debt-free" in m["interest_coverage"].reason
    m = compute(ctx(pl={**PL, "revenue": 0.0}))
    assert m["opm"].value is None and m["debtor_days"].value is None
    m = compute(ctx(bs={**BS, "equity_capital": -700.0}, bs_prev={}))   # negative net worth
    assert m["pb"].value is None and m["debt_to_equity"].value is None and m["roe"].value is None


def test_missing_data_is_none_never_zero():
    m = compute(Ctx(pl={"revenue": 100.0}, market_cap=None))
    for key in ("pe", "roe", "roce", "debt_to_equity", "fcf", "eps", "enterprise_value"):
        assert m[key].value is None, key
        assert m[key].reason
    assert all(v.value is None or v.value == v.value for v in m.values())   # no NaN anywhere


def test_exceptional_items_show_reported_and_excluding():
    pl = {**PL, "exceptional_items": 40.0, "pbt": 190.0, "tax": 47.5, "pat": 142.5}
    m = compute(ctx(pl=pl))
    assert m["pat_ex_exceptional"].value == pytest.approx(142.5 - 40 * 0.75)   # 112.5: one-off removed after tax
    assert m["pat_ex_exceptional"].status == "adjusted"
    assert resolve(pl, "ebit") == pytest.approx(180.0)                          # EBIT is before exceptional items


def test_unusual_tax_rate_falls_back_to_assumed_rate_and_is_flagged():
    rate, estimated = ratios.effective_tax_rate({"pbt": -10.0, "tax": 0.0})
    assert rate == 0.25 and estimated
    rate, estimated = ratios.effective_tax_rate({"pbt": 100.0, "tax": 25.0})
    assert rate == 0.25 and not estimated
    assert compute(ctx(pl={**PL, "tax": 90.0}))["roic"].status == "estimated"


def test_banks_use_bank_metrics_and_skip_fcf_and_roce():
    pl = {"interest_earned": 1000.0, "interest_expended": 600.0, "other_income": 100.0, "operating_expenses": 200.0,
          "provisions": 50.0, "pbt": 250.0, "tax": 62.5, "pat": 187.5}
    bs = {"equity": 1500.0, "total_assets": 12000.0, "borrowings": 2000.0, "advances": 8000.0, "nnpa": 100.0, "gnpa_pct": 2.1}
    prev = {"equity": 1300.0, "total_assets": 10000.0, "advances": 7000.0}
    m = compute(Ctx(pl=pl, cf={"cfo": -300.0, "capex": 10.0}, bs=bs, bs_prev=prev, price=100.0, shares=2e8,
                    market_cap=2000.0, financial_kind="bank"))
    assert m["nim"].value == pytest.approx(400 / 11000 * 100)           # NII / average assets
    assert m["cost_to_income"].value == pytest.approx(200 / 500 * 100)
    assert m["credit_cost"].value == pytest.approx(50 / 7500 * 100)
    assert m["p_abv"].value == pytest.approx(2000 / 1400)
    assert m["roa"].value == pytest.approx(187.5 / 11000 * 100)
    assert m["gnpa_pct"].value == 2.1
    assert m["nnpa_pct"].value is None                                  # not reported -> None with a reason
    for key in ("roce", "fcf", "p_fcf", "debt_to_equity", "ev_ebitda", "enterprise_value", "opm", "cfo_to_pat"):
        assert m[key].value is None and m[key].reason, key              # no free-cash-flow maths for lenders


def test_non_bank_has_no_bank_metrics():
    assert "nim" not in compute(ctx())
