"""Hand-checked tests for the standard models, the scorecard and the red-flag rules."""
from __future__ import annotations

from datetime import date

import pytest

from marketlens.calc import flags, models, scores

PREV2 = {"total_assets": 900.0}
PREV = {"pat": 80.0, "total_assets": 1000.0, "revenue": 1000.0, "borrowings": 300.0, "current_assets": 400.0,
        "current_liabilities": 250.0, "shares_outstanding": 100.0, "raw_material_cost": 600.0, "cfo": 70.0}
CUR = {"pat": 120.0, "total_assets": 1100.0, "revenue": 1300.0, "borrowings": 280.0, "current_assets": 500.0,
       "current_liabilities": 260.0, "shares_outstanding": 100.0, "raw_material_cost": 760.0, "cfo": 150.0}


def test_piotroski_all_nine_pass():
    # ROA 120/1000 = 12.0% vs 80/900 = 8.9%; leverage 25.5% vs 30%; current ratio 1.92 vs 1.60;
    # gross margin 41.5% vs 40%; turnover 1.30 vs 1.11; CFO 150 > profit 120; shares unchanged.
    r = models.piotroski(CUR, PREV, PREV2)
    assert r["score"] == 9 and r["evaluated"] == 9 and all(c["pass"] for c in r["components"])
    roa = next(c for c in r["components"] if c["id"] == "f_droa")
    assert roa["inputs"]["roa"] == pytest.approx(0.12) and roa["inputs"]["roa_prev"] == pytest.approx(80 / 900)


def test_piotroski_counts_failures_and_never_pads_missing_tests():
    weak = {**CUR, "cfo": 100.0, "shares_outstanding": 110.0, "borrowings": 400.0}
    r = models.piotroski(weak, PREV, PREV2)
    assert r["score"] == 6
    failed = {c["id"] for c in r["components"] if c["pass"] is False}
    assert failed == {"f_accrual", "f_eq", "f_dlever"}
    no_cash = {k: v for k, v in CUR.items() if k != "cfo"}
    r = models.piotroski(no_cash, PREV, PREV2)
    assert r["score"] is None and r["evaluated"] == 7 and r["passed"] == 7 and "2 of the 9" in r["reason"]
    assert models.piotroski(CUR, PREV, PREV2, financial=True)["reason"] == models.NOT_FOR_FINANCIALS


def test_negative_earnings_fail_the_profit_tests():
    loss = {**CUR, "pat": -50.0}
    r = models.piotroski(loss, PREV, PREV2)
    by = {c["id"]: c["pass"] for c in r["components"]}
    assert by["f_roa"] is False and by["f_droa"] is False and by["f_accrual"] is True


def test_altman_z_by_hand():
    d = {"total_assets": 1000.0, "current_assets": 400.0, "current_liabilities": 250.0, "reserves": 300.0, "equity_capital": 100.0,
         "pbt": 150.0, "interest": 30.0, "revenue": 1200.0}
    # A = 150/1000, B = 300/1000, C = (150+30)/1000, D = 2000/(1000-400), E = 1200/1000
    # Z = 1.2(0.15) + 1.4(0.30) + 3.3(0.18) + 0.6(3.3333) + 1.0(1.2) = 0.18 + 0.42 + 0.594 + 2.0 + 1.2
    r = models.altman_z(d, market_cap=2000.0)
    assert r["score"] == pytest.approx(4.394) and r["zone"] == "safe"
    assert models.altman_z(d, market_cap=120.0)["zone"] == "grey"            # 0.18+0.42+0.594+0.12+1.2 = 2.514
    weak = {**d, "pbt": -100.0, "revenue": 400.0}
    assert models.altman_z(weak, market_cap=120.0)["zone"] == "distress"
    missing = models.altman_z({k: v for k, v in d.items() if k != "current_assets"}, 2000.0)
    assert missing["score"] is None and "Working capital" in missing["reason"]
    assert models.altman_z(d, 2000.0, financial=True)["score"] is None


def test_beneish_m_by_hand():
    year = {"revenue": 1000.0, "total_assets": 1000.0, "receivables": 100.0, "raw_material_cost": 600.0, "current_assets": 400.0,
            "net_block": 300.0, "depreciation": 30.0, "employee_cost": 100.0, "other_expenses": 100.0, "equity_capital": 100.0,
            "reserves": 400.0, "pat": 80.0, "cfo": 80.0}
    # Two identical years: every index is 1 and accruals are 0, so
    # M = -4.84 + 0.920 + 0.528 + 0.404 + 0.892 + 0.115 - 0.172 + 0 - 0.327 = -2.48
    r = models.beneish_m(year, year)
    assert r["score"] == pytest.approx(-2.48) and r["flag"] is False
    # Receivables double with flat sales: DSRI = 2, adding 0.920 -> -1.56, above the -1.78 line.
    stretched = models.beneish_m({**year, "receivables": 200.0}, year)
    assert stretched["score"] == pytest.approx(-1.56) and stretched["flag"] is True
    # Profit not backed by cash: TATA = (80 - 30) / 1000 = 0.05 -> +0.234.
    assert models.beneish_m({**year, "cfo": 30.0}, year)["score"] == pytest.approx(-2.48 + 4.679 * 0.05)
    gap = models.beneish_m({k: v for k, v in year.items() if k != "receivables"}, year)
    assert gap["score"] is None and "DSRI" in gap["reason"]


def test_percentile_ranks_and_direction():
    ranks = scores.percentile_ranks({"a": 10, "b": 20, "c": 30, "d": None, "e": 20})
    assert ranks == {"a": 0.0, "b": 50.0, "c": 100.0, "d": None, "e": 50.0}      # ties share a rank; missing stays missing
    cheap_first = scores.percentile_ranks({"a": 10, "b": 20, "c": 30}, higher_is_better=False)
    assert cheap_first == {"a": 100.0, "b": 50.0, "c": 0.0}
    assert scores.percentile_ranks({"only": 5}) == {"only": 50.0}
    assert scores.percentile_ranks({"x": None}) == {"x": None}


def test_pillar_score_weights_and_missing_inputs():
    w = scores.default_weights()["pillars"]["performance"]
    full = scores.pillar_score("performance", {"return_1y": 80, "price_cagr_5y": 60, "sales_growth_3y": 40, "profit_growth_3y": 20}, w, False)
    assert full["score"] == pytest.approx(5.0)                                   # mean of 80, 60, 40, 20 = 50 -> 5.0 of 10
    doubled = scores.pillar_score("performance", {"return_1y": 80, "price_cagr_5y": 60, "sales_growth_3y": 40, "profit_growth_3y": 20},
                                  {**w, "return_1y": 3.0}, False)
    assert doubled["score"] == pytest.approx((3 * 80 + 60 + 40 + 20) / 6 / 10)
    half = scores.pillar_score("performance", {"return_1y": 80, "price_cagr_5y": 60}, w, False)
    assert half["score"] == pytest.approx(7.0)                                   # two of four known: allowed
    thin = scores.pillar_score("performance", {"return_1y": 80}, w, False)
    assert thin["score"] is None and "1 of 4" in thin["reason"]
    # Lenders are scored on their own inputs: no debt-to-equity, no Altman Z.
    bank = scores.pillar_score("health", {"nnpa_pct": 90, "cet1_pct": 70, "roa": 50, "debt_to_equity": 0},
                               scores.default_weights()["pillars"]["health"], True)
    assert bank["score"] == pytest.approx(7.0) and {i["key"] for i in bank["inputs"]} == {"nnpa_pct", "cet1_pct", "roa"}
    assert scores.light(7.0) == "green" and scores.light(4.0) == "amber" and scores.light(3.9) == "red" and scores.light(None) is None


def test_composite_and_its_reweighting():
    w = scores.DEFAULT_COMPOSITE_WEIGHTS
    pillars = {"profitability": 8.0, "health": 6.0, "growth": 4.0, "valuation": 5.0, "performance": 7.0, "entry": 5.0}
    # durability = mean(80, 60, 40) = 60; valuation = 50; momentum = mean(70, 50, RS 90) = 70
    c = scores.composite(pillars, 90.0, w)
    assert c["score"] == pytest.approx(0.4 * 60 + 0.3 * 50 + 0.3 * 70) and c["reason"] is None
    no_val = scores.composite({**pillars, "valuation": None}, 90.0, w)
    assert no_val["score"] == pytest.approx((40 * 60 + 30 * 70) / 70) and "Valuation" in no_val["reason"]
    only_one = scores.composite({"valuation": 5.0}, None, w)
    assert only_one["score"] is None
    assert scores.rsi_fit(60) == 100 and scores.rsi_fit(80) == 50 and scores.rsi_fit(20) == 0 and scores.rsi_fit(None) is None
    merged = scores.merge_weights({"pillars": {"growth": {"eps_growth_3y": 2, "nonsense": 9}}, "composite": {"valuation": -5, "momentum": 50}})
    assert merged["pillars"]["growth"]["eps_growth_3y"] == 2.0 and "nonsense" not in merged["pillars"]["growth"]
    assert merged["composite"] == {"durability": 40.0, "valuation": 30.0, "momentum": 50.0}      # a negative weight is ignored


def _year(d: date, **kw) -> tuple[date, dict]:
    base = {"revenue": 1000.0, "total_expenses": 800.0, "other_income": 20.0, "depreciation": 50.0, "interest": 20.0, "pbt": 150.0,
            "tax": 38.0, "pat": 112.0, "equity_capital": 100.0, "reserves": 500.0, "borrowings": 200.0, "total_assets": 1200.0,
            "current_assets": 500.0, "current_liabilities": 300.0, "receivables": 150.0, "inventory": 120.0, "net_block": 500.0,
            "cash": 60.0, "cfo": 130.0, "shares_outstanding": 1e8, "exceptional_items": 0.0, "employee_cost": 100.0, "other_expenses": 100.0}
    return d, {**base, **kw}


def _by(fl: list[flags.Flag]) -> dict[str, flags.Flag]:
    return {f.id: f for f in fl}


def test_clean_company_fires_nothing_and_says_what_was_not_checked():
    years = [_year(date(2023, 3, 31)), _year(date(2024, 3, 31)), _year(date(2025, 3, 31)), _year(date(2026, 3, 31))]
    fl = flags.evaluate(flags.FlagInputs(annual=years, market_cap=5000.0, pledge=[(date(2026, 9, 30), 0.0)],
                                         promoter=[(date(2025, 9, 30) if i == 0 else date(2026, 3 * i, 28), 55.0) for i in range(5)],
                                         auditor_events=[], rating_actions=[]))
    by = _by(fl)
    assert not [f for f in fl if f.triggered]
    assert by["interest_cover"].numbers["coverage"] == pytest.approx(8.5)        # EBIT 170 / interest 20
    assert by["surveillance"].triggered is None and "not been fetched" in by["surveillance"].why
    assert by["related_party"].triggered is None and by["contingent"].triggered is None
    score = flags.forensics_score(fl)
    assert score["score"] == 100.0 and score["fired"] == 0 and score["evaluated"] < score["total"]
    # Once the exchange's lists are loaded, the check runs: a listed stock raises a high flag naming the list.
    listed = _by(flags.evaluate(flags.FlagInputs(annual=years, surveillance=True, surveillance_lists=["ASM-LT Stage I"])))
    assert listed["surveillance"].triggered is True and listed["surveillance"].severity == "high"
    assert "ASM-LT Stage I" in listed["surveillance"].why
    assert _by(flags.evaluate(flags.FlagInputs(annual=years, surveillance=False)))["surveillance"].triggered is False


def test_each_rule_fires_on_its_evidence():
    y23 = _year(date(2023, 3, 31), total_expenses=700.0)                           # ROCE and margin were higher
    y24, y25 = _year(date(2024, 3, 31), shares_outstanding=1.0e8), _year(date(2025, 3, 31), shares_outstanding=1.06e8, cfo=20.0)
    y26 = _year(date(2026, 3, 31), interest=120.0, pbt=50.0, pat=37.0, borrowings=900.0, cfo=-40.0, receivables=260.0,
                shares_outstanding=1.13e8, exceptional_items=-30.0, total_expenses=820.0)
    x = flags.FlagInputs(
        annual=[y23, y24, y25, y26], market_cap=300.0,
        pledge=[(date(2025, 9, 30), 12.0), (date(2026, 9, 30), 31.0)],
        promoter=[(date(2025, 9, 30), 60.0), (date(2025, 12, 31), 59.0), (date(2026, 3, 31), 58.0), (date(2026, 6, 30), 56.5), (date(2026, 9, 30), 54.0)],
        auditor_events=[{"subject": "Resignation of Statutory Auditors", "text": "", "date": "2026-08-01"}],
        rating_actions=[{"action": "Downgrade", "agency": "CRISIL", "rating": "BBB", "date": "2026-07-01"}])
    by = _by(flags.evaluate(x))
    assert by["pledge_level"].triggered and by["pledge_level"].severity == "high"                  # 31% pledged
    assert by["pledge_rising"].triggered and by["pledge_rising"].numbers["change_points"] == 19.0
    assert by["promoter_selling"].triggered and by["promoter_selling"].numbers["change_points"] == -6.0
    assert by["interest_cover"].triggered and by["interest_cover"].severity == "medium"            # EBIT (50+120+30)/120 = 1.67: below 3, not below 1.5
    assert by["interest_cover"].numbers["coverage"] == pytest.approx(200 / 120)
    assert by["debt_rising"].triggered and by["debt_rising"].numbers["debt_to_equity"] == pytest.approx(1.5)
    assert by["cash_vs_profit"].triggered and by["cash_vs_profit"].numbers["cfo_3y"] == 110.0       # 130 + 20 - 40 against profit of 261
    assert by["working_capital"].triggered and "Receivables grew 73%" in by["working_capital"].why
    assert by["returns_falling"].triggered
    assert by["dilution"].triggered and by["dilution"].numbers["years_with_increase"] == 2
    assert by["exceptional"].triggered and by["exceptional"].numbers["share_of_pbt_pct"] == pytest.approx(60.0)
    assert by["auditor"].triggered and by["auditor"].severity == "high"
    assert by["rating"].triggered
    score = flags.forensics_score(list(by.values()))
    assert score["score"] == 0.0 and score["fired"] >= 10                                           # penalties floor at zero
    assert all(f.why and (f.period or f.group != "statements") for f in by.values() if f.triggered)


def test_lenders_get_lender_rules():
    bank_years = [(date(2025, 3, 31), {"pat": 100.0, "gnpa_pct": 2.0, "nnpa_pct": 0.6, "shares_outstanding": 1e8, "pbt": 130.0}),
                  (date(2026, 3, 31), {"pat": 90.0, "gnpa_pct": 6.2, "nnpa_pct": 3.4, "shares_outstanding": 1e8, "pbt": 120.0})]
    by = _by(flags.evaluate(flags.FlagInputs(annual=bank_years, is_lender=True, is_financial=True)))
    assert by["asset_quality"].triggered and by["asset_quality"].severity == "high"
    assert by["interest_cover"].triggered is None and "banks" in by["interest_cover"].why
    assert by["models"].triggered is None and by["cash_vs_profit"].triggered is None
    empty = flags.evaluate(flags.FlagInputs(annual=[]))
    assert all(f.triggered is None for f in empty)
    assert flags.forensics_score(empty)["score"] is None                           # nothing evaluated: no score, not 100
