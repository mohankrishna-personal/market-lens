"""Safe arithmetic, growth, CAGR, Indian financial periods and TTM."""
from datetime import date

import pytest

from marketlens.calc import core
from marketlens.calc.periods import (
    consecutive_quarters,
    estimated_filing_date,
    fiscal_label,
    fiscal_quarter,
    fiscal_year,
    latest_value,
    ttm_sum,
)


def test_division_never_blows_up():
    assert core.div(10, 4) == 2.5
    assert core.div(10, 0) is None           # zero denominator
    assert core.div(None, 4) is None         # missing is None, never 0
    assert core.div(float("nan"), 4) is None
    assert core.div(1, float("inf")) is None
    assert core.pct(1, 4) == 25.0


def test_add_requires_every_term_by_default():
    assert core.add(1, 2, 3) == 6
    assert core.add(1, None) is None
    assert core.add(1, None, require_all=False) == 1
    assert core.add(None, None, require_all=False) is None


def test_growth_handles_negative_and_zero_bases():
    assert core.growth_pct(120, 100) == (pytest.approx(20.0), None)
    assert core.growth_pct(80, 100)[0] == pytest.approx(-20.0)
    value, reason = core.growth_pct(20, -10)          # loss turning into profit is not "+300%"
    assert value is None and "loss" in reason
    assert core.growth_pct(-20, -10) == (None, "base period is negative")
    assert core.growth_pct(5, 0) == (None, "base period is zero")
    assert core.growth_pct(None, 5)[0] is None


def test_cagr_hand_checked():
    # 100 -> 200 in 5 years: 2^(1/5) - 1 = 14.8698...%
    value, reason = core.cagr_pct(200, 100, 5)
    assert value == pytest.approx(14.8698, abs=1e-4) and reason is None
    assert core.cagr_pct(100, 100, 3)[0] == pytest.approx(0.0)
    assert core.cagr_pct(50, -10, 3) == (None, "starting value is zero or negative")
    assert core.cagr_pct(-5, 10, 3) == (None, "ending value is zero or negative")
    assert core.cagr_pct(5, 10, 0)[0] is None


def test_exact_rounding_is_half_up():
    assert core.round_half_up(2.675, 2) == 2.68       # binary floats alone would give 2.67
    assert core.round_half_up(0.125, 2) == 0.13
    assert core.round_half_up(None) is None


def test_metric_never_serialises_nan():
    m = core.metric("pe", float("nan"), "x", {"market_cap": 100, "net_profit": None})
    d = m.to_dict()
    assert d["v"] is None and "net_profit" in d["reason"]


def test_indian_fiscal_year_and_quarters():
    assert fiscal_year(date(2026, 3, 31)) == 2026      # Apr 2025 - Mar 2026 is FY2026
    assert fiscal_year(date(2025, 4, 1)) == 2026
    assert fiscal_quarter(date(2025, 6, 30)) == 1      # Q1 = Apr-Jun
    assert fiscal_quarter(date(2025, 9, 30)) == 2
    assert fiscal_quarter(date(2025, 12, 31)) == 3
    assert fiscal_quarter(date(2026, 3, 31)) == 4
    assert fiscal_label("Q", date(2026, 9, 30)) == "Q2 FY27"
    assert fiscal_label("A", date(2026, 3, 31)) == "FY26"


def test_ttm_is_sum_of_last_four_quarters():
    q = [(date(2025, 6, 30), 10.0), (date(2025, 9, 30), 12.0), (date(2025, 12, 31), 11.0),
         (date(2026, 3, 31), 14.0), (date(2026, 6, 30), 15.0)]
    assert ttm_sum(q) == (52.0, None)                  # 12 + 11 + 14 + 15


def test_ttm_refuses_gaps_and_missing_quarters():
    gap = [(date(2025, 3, 31), 9.0), (date(2025, 9, 30), 12.0), (date(2025, 12, 31), 11.0), (date(2026, 3, 31), 14.0)]
    assert ttm_sum(gap)[0] is None                      # Jun 2025 quarter missing
    hole = [(date(2025, 6, 30), 10.0), (date(2025, 9, 30), None), (date(2025, 12, 31), 11.0), (date(2026, 3, 31), 14.0)]
    assert ttm_sum(hole) == (None, "one of the last four quarters is missing")
    assert ttm_sum([(date(2026, 3, 31), 14.0)])[0] is None
    assert consecutive_quarters(gap, 4) is None


def test_ttm_with_losses_sums_signed_values():
    q = [(date(2025, 6, 30), -5.0), (date(2025, 9, 30), 2.0), (date(2025, 12, 31), -1.0), (date(2026, 3, 31), 3.0)]
    assert ttm_sum(q) == (-1.0, None)


def test_balance_sheet_uses_latest_value_not_a_sum():
    pts = [(date(2025, 3, 31), 500.0), (date(2026, 3, 31), 650.0), (date(2025, 9, 30), None)]
    assert latest_value(pts) == (date(2026, 3, 31), 650.0)


def test_estimated_filing_lag_is_the_regulatory_deadline():
    assert estimated_filing_date("Q", date(2026, 6, 30)).date() == date(2026, 8, 14)    # +45 days
    assert estimated_filing_date("A", date(2026, 3, 31)).date() == date(2026, 5, 30)    # +60 days
