"""The XBRL parser against real exchange filings (fixtures/nse/xbrl). Expected figures were read
off the companies' published results, in Rs crore."""
from __future__ import annotations

from datetime import date

import pytest

from marketlens.providers import xbrl

X = "nse/xbrl/"


def _results(fixtures, name):
    return xbrl.parse_results((fixtures / X / name).read_bytes(), name)


def test_general_consolidated_annual_filing(fixtures):
    f = _results(fixtures, "INDAS_104634_1106038_22042024074704.xml")          # Reliance, year to March 2024
    assert (f.kind, f.basis, f.symbol, f.audited) == ("general", "C", "RELIANCE", "Audited")
    year, q4 = f.period("A"), f.period("Q")
    assert (year.start, year.end, year.months) == (date(2023, 4, 1), date(2024, 3, 31), 12)
    assert (q4.start, q4.end, q4.months) == (date(2024, 1, 1), date(2024, 3, 31), 3)
    # The year-to-date context in this file carries the quarter's dates; the period facts are what count.
    a = year.items
    assert a["revenue"] == pytest.approx(914472.0)
    assert a["pat"] == pytest.approx(69621.0)              # attributable to owners: the widely reported figure
    assert a["pat_total"] == pytest.approx(79020.0)        # before the minority's share
    assert a["minority_pat"] == pytest.approx(9399.0)
    assert a["eps_basic"] == pytest.approx(102.90)
    assert a["pbt"] == pytest.approx(104340.0) and a["tax"] == pytest.approx(25707.0)
    # Operating expenses = total expenses less finance costs and depreciation.
    assert a["total_expenses"] == pytest.approx(826189.0 - 23118.0 - 50832.0)
    assert a["interest"] == pytest.approx(23118.0) and a["depreciation"] == pytest.approx(50832.0)
    # Balance sheet at 31 March 2024, attached to both the year and the quarter that ends it.
    for p in (year, q4):
        assert p.items["total_assets"] == pytest.approx(1755986.0)
        assert p.items["total_liabilities"] == pytest.approx(1755986.0)
        assert p.items["equity"] == pytest.approx(793481.0)
        assert p.items["minority_interest"] == pytest.approx(132307.0)
        assert p.items["borrowings"] == pytest.approx(222712.0 + 101910.0)
        assert p.items["cash"] == pytest.approx(97225.0)
    # Cash flow is a year-to-date statement: stored for the year only.
    assert a["cfo"] == pytest.approx(158788.0) and a["capex"] == pytest.approx(152883.0)
    assert a["dividends_paid"] == pytest.approx(6089.0)
    assert "cfo" not in q4.items
    assert q4.items["revenue"] == pytest.approx(240715.0) and q4.items["pat"] == pytest.approx(18951.0)
    # Paid-up capital / face value gives the share count.
    assert a["shares_outstanding"] == pytest.approx(676.6e7) and a["face_value"] == 10


def test_segments_and_expense_schedule(fixtures):
    f = _results(fixtures, "INDAS_104634_1106038_22042024074704.xml")
    year = {(d, m): v for d, m, v in f.period("A").details}
    assert year[("segment_revenue", "Oil to Chemicals (O2C)")] == pytest.approx(564749.0)
    assert year[("segment_revenue", "Retail")] == pytest.approx(306848.0)
    assert year[("segment_result", "Digital Services")] == pytest.approx(33124.0)
    assert year[("other_expenses", "Excise duty")] == pytest.approx(13408.0)
    quarter = {(d, m): v for d, m, v in f.period("Q").details}
    assert quarter[("segment_assets", "Retail")] == pytest.approx(198765.0)      # filed against the quarter end
    assert quarter[("segment_liabilities", "Digital Services")] == pytest.approx(237800.0)
    assert sum(1 for (d, _), _v in year.items() if d == "segment_revenue") == 5


def test_standalone_is_kept_apart_from_consolidated(fixtures):
    s = _results(fixtures, "INDAS_104633_1106029_22042024074028.xml")
    c = _results(fixtures, "INDAS_104634_1106038_22042024074704.xml")
    assert (s.basis, c.basis) == ("S", "C")
    assert s.period("A").items["pat"] == pytest.approx(42042.0)
    assert s.period("A").items["pat"] != c.period("A").items["pat"]
    assert "minority_interest" not in s.period("A").items or s.period("A").items["minority_interest"] == 0


def test_older_file_that_references_undefined_contexts(fixtures):
    f = _results(fixtures, "INDAS_43586_97155_19042019114014_WEB.xml")         # 2018 taxonomy namespace
    year = f.period("A", date(2019, 3, 31))
    assert year is not None and year.items["pat"] == pytest.approx(39588.0)
    assert year.items["revenue"] == pytest.approx(581020.0)


def test_integrated_filing_half_year(fixtures):
    f = _results(fixtures, "INTEGRATED_FILING_INDAS_1750537_30102026093254_WEB.xml")
    assert [(p.period_type, p.end) for p in f.periods] == [("Q", date(2026, 9, 30))]
    assert any("6-month" in s for s in f.skipped)                  # the half-year column is not a quarter or a year
    q = f.periods[0].items
    assert q["revenue"] == pytest.approx(332861.0) and q["pat"] == pytest.approx(25548.0)
    assert q["total_assets"] == pytest.approx(2275033.0)          # half-year balance sheet
    assert "cfo" not in q                                         # six-month cash flow is not an annual statement
    assert q["shares_outstanding"] == pytest.approx(1353.3e7)     # after the 1:1 bonus


def test_bank_format_with_asset_quality(fixtures):
    f = _results(fixtures, "BANKING_104623_1105106_21042024122701.xml")        # HDFC Bank standalone, FY2024
    assert (f.kind, f.basis) == ("bank", "S")
    a = f.period("A").items
    assert a["interest_earned"] == pytest.approx(258340.56)
    assert a["interest_expended"] == pytest.approx(149808.10)
    assert a["pat"] == pytest.approx(60812.27)
    assert a["deposits"] == pytest.approx(2379786.28) and a["advances"] == pytest.approx(2484861.52)
    assert a["equity"] == pytest.approx(759.69 + 436833.39)
    # Ratios are filed as fractions; they are stored as percentages.
    assert a["gnpa_pct"] == pytest.approx(1.24) and a["nnpa_pct"] == pytest.approx(0.33)
    assert a["cet1_pct"] == pytest.approx(18.8)
    assert a["gnpa"] == pytest.approx(31173.32)
    assert "revenue" not in a
    assert a["capex"] == pytest.approx(3834.89)                   # purchase of fixed assets, from the cash-flow statement
    consolidated_q = _results(fixtures, "BANKING_117525_1359016_23012025122721.xml").period("Q").items
    assert "capex" not in consolidated_q and "cfo" not in consolidated_q      # no cash flow in a quarter: missing, not zero


def test_bank_consolidated_quarter_and_nbfc(fixtures):
    b = _results(fixtures, "BANKING_117525_1359016_23012025122721.xml")
    q = b.period("Q").items
    assert b.basis == "C" and q["pat"] == pytest.approx(17656.61) and q["pat_total"] == pytest.approx(18340.11)
    assert "total_assets" not in q                                # no balance sheet in a third-quarter filing
    n = _results(fixtures, "NBFC_INDAS_104721_1108498_25042024091449.xml")     # Bajaj Finance, FY2024
    assert n.kind == "nbfc"
    a = n.period("A").items
    assert a["interest_earned"] == pytest.approx(48306.60) and a["interest_expended"] == pytest.approx(18724.69)
    assert a["provisions"] == pytest.approx(4630.70) and a["pat"] == pytest.approx(14451.17)
    assert a["advances"] == pytest.approx(326293.32) and a["deposits"] == pytest.approx(60150.92)
    # Operating expenses exclude finance costs and loan-loss provisions, so the statement still adds up:
    # total income - (operating expenses + finance costs + provisions) = profit before tax.
    income = a["interest_earned"] + a["other_income"]
    assert income - (a["operating_expenses"] + a["interest_expended"] + a["provisions"]) == pytest.approx(a["pbt"])
    assert a["pbt"] == pytest.approx(19301.93)


def test_shareholding_pattern(fixtures):
    s = xbrl.parse_shareholding((fixtures / X / "SHP_1742991_21102026042504_WEB.xml").read_bytes())
    assert (s.symbol, s.isin, s.as_of) == ("RELIANCE", "INE002A01018", date(2026, 9, 30))
    c = s.categories
    assert c["promoter"]["pct"] == pytest.approx(50.44) and c["public"]["pct"] == pytest.approx(49.56)
    assert c["fii"]["pct"] == pytest.approx(16.67) and c["dii"]["pct"] == pytest.approx(21.72)
    assert c["mutual_funds"]["pct"] == pytest.approx(10.31)
    assert c["total"]["shares"] == 13532538722 and c["total"]["pct"] == pytest.approx(100.0)
    assert s.pledged_shares == 0.0                                 # the filing states nothing is encumbered
    lic = next(n for n in s.named if n["name"].startswith("Life Insurance Corporation"))
    assert lic["group"] == "public" and lic["pct"] == pytest.approx(7.11)
    assert any(n["group"] == "promoter" for n in s.named)


def test_unusable_files_are_refused_with_a_reason():
    with pytest.raises(xbrl.XbrlError, match="DTD"):
        xbrl.read_instance(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><xbrl/>')
    with pytest.raises(xbrl.XbrlError, match="well-formed"):
        xbrl.read_instance(b"<xbrl><unclosed>")
    with pytest.raises(xbrl.XbrlError, match="not an XBRL"):
        xbrl.read_instance(b"<html><body>Access denied</body></html>")


def test_unscaled_amounts_are_held_back(fixtures):
    """A filer who types crores where rupees belong would be off by 10,000,000x: refuse, do not guess."""
    data = (fixtures / X / "INDAS_104633_1106029_22042024074028.xml").read_bytes()
    broken = data.replace(b">67660000000.00<", b">6766.00<")
    with pytest.raises(xbrl.XbrlError, match="unscaled"):
        xbrl.parse_results(broken, "INDAS_x.xml")


def test_percentages_use_the_amounts_as_a_check():
    assert xbrl._pct(0.0124) == pytest.approx(1.24)
    assert xbrl._pct(1.24, check=1.25) == pytest.approx(1.24)       # already a percentage: not multiplied again
    assert xbrl._pct(0.0124, check=1.25) == pytest.approx(1.24)
    assert xbrl._pct(None) is None


def test_profit_that_contradicts_its_own_eps_is_held_back(fixtures):
    """A real filing once reported a full-year profit of Rs 2,000 next to an EPS of Rs 10: a typing error.
    The same slip is reproduced here on a good file; the year is held back and the quarter is kept."""
    data = (fixtures / X / "INDAS_104633_1106029_22042024074028.xml").read_bytes()
    marker = b'contextRef="FourD"'
    start = data.index(b"<in-bse-fin:ProfitLossForPeriod ", data.index(b"DateOfStartOfReportingPeriod " + marker))
    assert marker in data[start:start + 200]
    value_start = data.index(b">", start) + 1
    broken = data[:value_start] + b"2000.00" + data[data.index(b"<", value_start):]
    f = xbrl.parse_results(broken, "INDAS_x.xml")
    assert [p.period_type for p in f.periods] == ["Q"]
    assert len(f.problems) == 1 and "does not agree with the EPS" in f.problems[0]


def test_a_half_year_only_report_is_set_aside_not_quarantined(fixtures):
    """Some companies file a separate half-year report: a valid filing with no period we store."""
    data = (fixtures / X / "INTEGRATED_FILING_INDAS_1750537_30102026093254_WEB.xml").read_bytes()
    half_only = data.replace(b">2026-07-01<", b">2026-04-01<")           # the quarter column now spans six months too
    with pytest.raises(xbrl.XbrlUnsupported, match="no full quarter or full year"):
        xbrl.parse_results(half_only, "INTEGRATED_FILING_INDAS_x.xml")
