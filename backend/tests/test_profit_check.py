"""Profit filed on the wrong line: the rule on real figures, the reader on real filings, and the correction of what was stored.

Expected profits were compared with the companies' EPS and, where it has the period, with Yahoo Finance."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from marketlens.calc.consistency import ProfitLines, owners_profit
from marketlens.providers import xbrl

AIIL, TECHM, PORTS, PAINT, ZYDUS = "INE206F01022", "INE669C01036", "INE742F01042", "INE021A01026", "INE010B01027"
FILES = {
    AIIL: ("AIIL", "INTEGRATED_FILING_NBFC_INDAS_1697562_20072026083036_WEB.xml"),          # quarter to June 2026
    TECHM: ("TECHM", "INTEGRATED_FILING_INDAS_1602469_16012026045706_WEB.xml"),             # quarter to December 2025
    PORTS: ("ADANIPORTS", "INTEGRATED_FILING_INDAS_1662399_30042026063302_WEB.xml"),        # quarter and year to March 2026
    PAINT: ("ASIANPAINT", "INDAS_84207_652808_10052022110347_WEB.xml"),                     # year to March 2022
    ZYDUS: ("ZYDUSLIFE", "INDAS_106264_1128695_17052024064355.xml"),                        # quarter and year to March 2024
}


def _data(fixtures, isin) -> bytes:
    return (fixtures / "nse" / "xbrl" / FILES[isin][1]).read_bytes()


# owners' line, total, minority, OCI, comprehensive income, owners' and minority's share of it, EPS, shares (crore) -> the right profit
WRONG_LINE = [
    ("AIIL Jun 26: comprehensive income, minority's sign left out", 2593.58, 1108.22, 2.29, 1483.07, 2591.29, 0, 0, 13.05, 84.92, 1110.51),
    ("TMPV Mar 18: comprehensive income", 14990.28, 2175.16, 63.08, 12878.20, 15053.36, 0, 0, 6.24, 339.61, 2112.08),
    ("TMPV FY19: the same, in a loss", -34401.73, -28724.20, 101.76, -5575.77, -34299.97, 0, 0, -84.89, 339.61, -28825.96),
    ("GODREJCP Dec 25: no minority", 636.80, 497.91, 0, 138.89, 636.80, 138.89, 0, 4.87, 102.32, 497.91),
    ("CHOLAFIN Sep 26: only 8% out", 1763.61, 1630.34, 0, 133.27, 1763.61, None, None, 19.09, 85.78, 1630.34),
    ("TECHM Dec 25: other comprehensive income", 198.70, 1118.60, 5.10, 203.80, 1322.40, 1320.70, 1.70, 12.66, 88.56, 1122.00),
    ("ADANIPORTS FY26: shares rose during the year", 914.83, 12782.03, 322.51, 1237.34, 14019.37, 13721.04, 298.33, 58.23, 230.40, 12806.21),
    ("TATACONSUM FY19: other comprehensive income", 70.58, 456.98, 3.28, 73.86, 530.84, 478.77, 52.07, 6.47, 63.11, 408.19),
    ("CGPOWER Dec 24: profit on the lines for comprehensive income", -20.54, 237.85, 0.01, -20.55, 217.30, 240.53, 2.68, 1.57, 152.86, 240.53),
    ("ZYDUSLIFE FY24: owners and minority swapped", 113.30, 3972.80, 3859.50, -200.10, 3772.70, 3659.40, 113.30, 38.14, 100.62, 3859.50),
    ("BOSCHLTD Mar 23: unexplained, the total fits the EPS", 29.49, 398.10, 1.00, -18.50, 379.60, 0, 0, 134.99, 2.95, 398.10),
]


@pytest.mark.parametrize("case", WRONG_LINE, ids=lambda c: c[0])
def test_the_right_profit_follows_from_the_other_lines(case):
    _, *lines, eps, shares, right = case
    owners = lines[0]
    profit, why = owners_profit(ProfitLines(*lines), eps, shares)
    assert profit == pytest.approx(right, abs=0.02)
    assert why and f"{owners:,.2f}" in why and f"{right:,.2f}"[:-1] in why and "EPS" in why


LEFT_ALONE = [
    ("an ordinary filing", 69621.0, 79020.0, 9399.0, 100.0, 79120.0, 69700.0, 9420.0, 102.90, 676.6),
    ("ASIANPAINT FY22: the total is the wrong line", 3030.57, 9167.37, 54.24, None, None, None, None, 31.59, 95.92),
    ("TRENT FY23: the minority's sign is wrong", 444.69, 393.69, 51.00, 0.5, 394.19, 445.0, 50.0, 12.51, 35.55),
    ("ADANIENSOL FY22: the EPS is worked out on another base", 1204.61, 1946.90, 31.14, -251.75, 1695.15, 987.42, -3.42, 8.90, 109.98),
    ("lines that add up, an EPS from before a bonus", 161.82, 161.45, -0.37, 5.0, 166.45, 166.8, -0.35, 9.56, 84.92),
    ("lines that do not tie to anything, no close total", 29.49, 398.10, 1.00, -18.50, 379.60, 0, 0, 120.0, 2.95),
    ("no EPS to decide with", 2593.58, 1108.22, 2.29, 1483.07, 2591.29, 0, 0, None, 84.92),
    ("no share count", 2593.58, 1108.22, 2.29, 1483.07, 2591.29, 0, 0, 13.05, None),
    ("an EPS of zero", 2593.58, 1108.22, 2.29, 1483.07, 2591.29, 0, 0, 0.0, 84.92),
    ("a difference under Rs 1 crore", 1.40, 0.90, 0.0, 0.5, 1.40, None, None, 0.09, 10.0),
]


@pytest.mark.parametrize("case", LEFT_ALONE, ids=lambda c: c[0])
def test_the_filed_profit_stays_when_nothing_better_is_filed(case):
    _, *lines, eps, shares = case
    assert owners_profit(ProfitLines(*lines), eps, shares) == (lines[0], None)


def test_the_reader_corrects_real_filings(fixtures):
    f = xbrl.parse_results(_data(fixtures, AIIL), FILES[AIIL][1])
    q = f.period("Q")
    assert f.kind == "nbfc" and q.items["pat"] == pytest.approx(1110.51) and q.items["pat_total"] == pytest.approx(1108.22)
    assert q.items["minority_pat"] == pytest.approx(-2.29)             # what is left of the total
    assert q.worked_out == {"pat", "minority_pat"}
    assert len(f.problems) == 1 and f.problems[0].startswith("quarter to 2026-06-30: the line for the owners' share of profit (Rs 2,593.58 crore)")

    assert xbrl.parse_results(_data(fixtures, TECHM), FILES[TECHM][1]).period("Q").items["pat"] == pytest.approx(1122.0)

    ports = xbrl.parse_results(_data(fixtures, PORTS), FILES[PORTS][1])
    assert ports.period("A").items["pat"] == pytest.approx(12806.21) and ports.period("Q").items["pat"] == pytest.approx(3328.96)
    assert len(ports.problems) == 2

    zydus = xbrl.parse_results(_data(fixtures, ZYDUS), FILES[ZYDUS][1])             # its year used to be left out altogether
    assert zydus.period("A").items["pat"] == pytest.approx(3859.5) and zydus.period("A").items["minority_pat"] == pytest.approx(113.3)
    assert zydus.period("Q").items["pat"] == pytest.approx(1182.3)


def test_the_reader_leaves_a_right_owners_line_beside_a_wrong_total(fixtures):
    f = xbrl.parse_results(_data(fixtures, PAINT), FILES[PAINT][1])
    assert f.period("A").items["pat"] == pytest.approx(3030.57) and not f.period("A").worked_out and not f.problems


# ----------------------------------------------------------------------------- what was stored before the check

class _Cache:
    """The raw cache: hands out the sample filings."""
    def __init__(self, fixtures):
        self.dir, self.asked = fixtures / "nse" / "xbrl", []

    def xbrl_path(self, name):
        self.asked.append(name)
        path = self.dir / name
        return path if path.exists() else None


def _stored_by_the_old_reader(fixtures, monkeypatch, *isins):
    """Load the filings as version 2 of the reader did: every line taken as filed."""
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N

    with monkeypatch.context() as m:
        m.setattr(xbrl, "_check_owners_profit", lambda *_: set())
        m.setattr(xbrl, "PARSER_VERSION", 2)
        for isin in isins:
            symbol, file = FILES[isin]
            duck.cursor().execute("INSERT INTO securities (isin, nse_symbol, name, instrument, status, is_financial) VALUES (?, ?, ?, 'equity', 'active', false)",
                                  [isin, symbol, symbol])
            out = filings.store_results_file(isin, symbol, file, _data(fixtures, isin), datetime(2026, 7, 20, 20, 30), listed_for_isin=True)
            ptype, end = out["periods"][0]
            filings._remember(isin, N.FilingRef(symbol, isin, out["basis"], ptype, None, date.fromisoformat(end), "1", "Audited",
                                                datetime(2026, 7, 20, 20, 30), file, "integrated"), "loaded", "; ".join(out["problems"]) or None, fmt=out["kind"], loaded=True)


def _profit(isin, item="pat", ptype="Q"):
    from marketlens.db import duck

    r = duck.one("SELECT CAST(value AS DOUBLE) AS v, status FROM fundamentals WHERE isin = ? AND period_type = ? AND line_item = ?", [isin, ptype, item])
    return (r["v"], r["status"]) if r else None


def test_stored_profits_are_corrected_once_and_logged(fresh_db, fixtures, monkeypatch):
    from marketlens.db import duck
    from marketlens.ingest import profit_check

    _stored_by_the_old_reader(fixtures, monkeypatch, AIIL, PORTS, PAINT)
    assert _profit(AIIL) == (2593.58, "reported")
    before = duck.scalar("SELECT count(*) FROM fundamentals")
    assert profit_check.pending() == 3                                 # Asian Paints too: its lines do not add up

    api = _Cache(fixtures)
    stats = profit_check.recheck_all(api)
    assert (stats["files"], stats["errors"], stats["quarantined"]) == (3, 0, 3)
    assert _profit(AIIL) == (pytest.approx(1110.51), "adjusted") and _profit(PORTS, ptype="A") == (pytest.approx(12806.21), "adjusted")
    assert _profit(PAINT, ptype="A") == (3030.57, "reported")
    assert duck.scalar("SELECT count(*) FROM fundamentals") == before  # nothing else came or went
    log = duck.rows("SELECT line_item, CAST(old_value AS DOUBLE) AS old, CAST(new_value AS DOUBLE) AS new FROM fundamental_revisions WHERE isin = ? ORDER BY 1", [AIIL])
    assert log == [{"line_item": "minority_pat", "old": 2.29, "new": -2.29}, {"line_item": "pat", "old": 2593.58, "new": 1110.51}]
    reasons = [r["reason"] for r in duck.rows("SELECT reason FROM quarantine WHERE dataset = 'fundamentals'")]
    assert len(reasons) == 3 and all("instead" in r for r in reasons)

    assert profit_check.pending() == 0                                 # Asian Paints has been looked at: not read again at every start
    assert profit_check.recheck_all(api)["files"] == 0 and len(api.asked) == 3


def test_a_year_left_out_for_the_same_reason_comes_back(fresh_db, fixtures, monkeypatch):
    from marketlens.db import duck
    from marketlens.ingest import profit_check

    _stored_by_the_old_reader(fixtures, monkeypatch, ZYDUS)
    assert _profit(ZYDUS) == (63.8, "reported") and _profit(ZYDUS, ptype="A") is None and _profit(ZYDUS, "revenue", "A") is None
    stats = profit_check.recheck_all(_Cache(fixtures))
    assert (stats["periods_recovered"], stats["changed"], stats["quarantined"]) == (1, 2, 2)
    assert _profit(ZYDUS) == (1182.3, "adjusted") and _profit(ZYDUS, "minority_pat") == (63.8, "adjusted")
    assert _profit(ZYDUS, ptype="A") == (3859.5, "adjusted") and _profit(ZYDUS, "revenue", "A")[1] == "reported"
    assert duck.scalar("SELECT count(*) FROM fundamental_revisions") == 2   # the year is new, not revised
    assert profit_check.pending() == 0


def test_a_file_that_cannot_be_read_now_is_tried_again_later(fresh_db, fixtures, monkeypatch, tmp_path):
    from marketlens.ingest import profit_check

    _stored_by_the_old_reader(fixtures, monkeypatch, AIIL)
    api = _Cache(fixtures)
    api.dir = tmp_path
    assert profit_check.recheck_all(api)["errors"] == 1
    assert _profit(AIIL) == (2593.58, "reported") and profit_check.pending() == 1


def test_only_the_doubtful_files_are_read_again(fresh_db, fixtures, monkeypatch):
    """The new reader version must not make every company's filings load a second time."""
    from marketlens.ingest import filings

    _stored_by_the_old_reader(fixtures, monkeypatch, TECHM)
    api = _Cache(fixtures)
    stats = filings.load_company_results(TECHM, "TECHM", api, network=False)
    assert stats["already"] == 1 and stats["loaded"] == 0


def test_the_financials_page_says_the_profit_was_worked_out(fresh_db, fixtures):
    from marketlens.ingest import filings
    from marketlens.services import fundamentals as F
    from marketlens.services.company import _worked_out_note

    symbol, file = FILES[AIIL]
    filings.store_results_file(AIIL, symbol, file, _data(fixtures, AIIL), datetime(2026, 7, 20, 20, 30), listed_for_isin=True)
    cf = F.load_company(AIIL)
    assert cf is not None and cf.worked_out == {("Q", date(2026, 6, 30))} and cf.status() == "reported"
    note = _worked_out_note(cf, "Q", [date(2026, 6, 30)])
    assert note and note.startswith("Net profit for Jun 2026 is worked out")
    assert _worked_out_note(cf, "A", [date(2026, 3, 31)]) is None
