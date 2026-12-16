"""Loading real filings into the database: idempotent, revisions logged, bad files quarantined,
filing timestamps kept for point-in-time use. Also the listing parsers against real responses."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

RIL = "INE002A01018"
HDFC = "INE040A01034"
C_FILE = "INDAS_104634_1106038_22042024074704.xml"
S_FILE = "INDAS_104633_1106029_22042024074028.xml"
BANK_FILE = "BANKING_104623_1105106_21042024122701.xml"
SHP_FILE = "SHP_1742991_21102026042504_WEB.xml"
FILED = datetime(2024, 4, 22, 19, 47, 12)


def _xml(fixtures, name) -> bytes:
    return (fixtures / "nse" / "xbrl" / name).read_bytes()


def _json(fixtures, name):
    return json.loads((fixtures / "nse" / "filings" / name).read_text())


def _securities():
    from marketlens.db import duck

    duck.cursor().executemany(
        "INSERT INTO securities (isin, nse_symbol, name, instrument, status, is_financial, financial_kind) VALUES (?, ?, ?, 'equity', 'active', ?, ?)",
        [[RIL, "RELIANCE", "Reliance Industries Limited", False, None], [HDFC, "HDFCBANK", "HDFC Bank Limited", True, "bank"]])


def test_results_file_loads_once_and_twice_the_same(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import filings

    first = filings.store_results_file(RIL, "RELIANCE", C_FILE, _xml(fixtures, C_FILE), FILED)
    assert first["new"] > 100 and first["changed"] == 0 and first["basis"] == "C"
    assert first["periods"] == [("Q", "2024-03-31"), ("A", "2024-03-31")]
    again = filings.store_results_file(RIL, "RELIANCE", C_FILE, _xml(fixtures, C_FILE), FILED)
    assert again["new"] == 0 and again["changed"] == 0 and again["unchanged"] == first["new"]
    assert duck.scalar("SELECT count(*) FROM fundamental_revisions") == 0
    row = duck.one("SELECT CAST(value AS DOUBLE) AS v, unit, source, status, filed_at, filed_at_basis, source_ref, months, fiscal_year "
                   "FROM fundamentals WHERE isin = ? AND basis = 'C' AND period_type = 'A' AND line_item = 'pat'", [RIL])
    assert row == {"v": 69621.0, "unit": "INR_CR", "source": "nse_xbrl", "status": "reported", "filed_at": FILED,
                   "filed_at_basis": "exchange", "source_ref": C_FILE, "months": 12, "fiscal_year": 2024}
    assert duck.scalar("SELECT unit FROM fundamentals WHERE line_item = 'eps_basic' LIMIT 1") == "INR"
    assert duck.scalar("SELECT count(*) FROM fundamental_details WHERE dimension = 'segment_revenue' AND period_type = 'A'") == 5


def test_a_restated_figure_is_logged_not_silently_overwritten(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import filings

    data = _xml(fixtures, S_FILE)
    filings.store_results_file(RIL, "RELIANCE", S_FILE, data, FILED)
    old = duck.scalar("SELECT CAST(value AS DOUBLE) FROM fundamentals WHERE basis = 'S' AND period_type = 'A' AND line_item = 'other_income'")
    assert old == pytest.approx(12128.0)
    revised = data.replace(b">121280000000.00<", b">121290000000.00<")          # other income restated by Rs 1 crore
    assert revised != data
    out = filings.store_results_file(RIL, "RELIANCE", "INDAS_revised.xml", revised, datetime(2024, 5, 2, 10, 0))
    assert out["changed"] >= 1
    revs = duck.rows("SELECT line_item, CAST(old_value AS DOUBLE) AS o, CAST(new_value AS DOUBLE) AS n, old_ref, new_ref "
                     "FROM fundamental_revisions WHERE period_type = 'A' AND line_item = 'other_income'")
    assert revs == [{"line_item": "other_income", "o": 12128.0, "n": 12129.0, "old_ref": S_FILE, "new_ref": "INDAS_revised.xml"}]
    assert duck.scalar("SELECT CAST(value AS DOUBLE) FROM fundamentals WHERE basis = 'S' AND period_type = 'A' AND line_item = 'other_income'") == 12129.0


def test_standalone_and_consolidated_live_side_by_side(fresh_db, fixtures):
    from marketlens.ingest import filings
    from marketlens.services import fundamentals as F

    filings.store_results_file(RIL, "RELIANCE", C_FILE, _xml(fixtures, C_FILE), FILED)
    filings.store_results_file(RIL, "RELIANCE", S_FILE, _xml(fixtures, S_FILE), FILED)
    c, s = F.load_company(RIL, "C"), F.load_company(RIL, "S")
    assert c.bases_available == ["C", "S"] and F.load_company(RIL).basis == "C"          # consolidated by default
    assert c.annual[date(2024, 3, 31)]["pat"] == 69621.0 and s.annual[date(2024, 3, 31)]["pat"] == 42042.0
    # Point in time: nothing is visible before the exchange broadcast it.
    assert RIL not in F.load_all(as_of=date(2024, 4, 21))
    assert RIL in F.load_all(as_of=date(2024, 4, 22))


def test_wrong_company_and_unbalanced_sheets_are_held_back(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers.xbrl import XbrlError

    with pytest.raises(XbrlError, match="belongs to RELIANCE"):
        filings.store_results_file(HDFC, "HDFCBANK", C_FILE, _xml(fixtures, C_FILE), FILED)
    assert duck.scalar("SELECT count(*) FROM fundamentals") == 0
    # ...unless the exchange's own listing ties the file to this ISIN: then the other symbol is just an earlier name.
    renamed = filings.store_results_file(HDFC, "NEWNAME", C_FILE, _xml(fixtures, C_FILE), FILED, listed_for_isin=True)
    assert renamed["new"] > 100
    duck.cursor().execute("DELETE FROM fundamentals; DELETE FROM fundamental_details")
    # Total assets that do not match equity and liabilities: the P&L is kept, the balance sheet is not.
    broken = _xml(fixtures, S_FILE).replace(b"<in-bse-fin:Assets ", b"<in-bse-fin:AssetsX ", 1)
    data = _xml(fixtures, S_FILE)
    start = data.index(b"<in-bse-fin:Assets ")
    end = data.index(b"</in-bse-fin:Assets>", start)
    value_start = data.index(b">", start) + 1
    broken = data[:value_start] + b"9000000000000.00" + data[end:]
    out = filings.store_results_file(RIL, "RELIANCE", "INDAS_unbalanced.xml", broken, FILED)
    assert out["problems"] and "does not balance" in out["problems"][0]
    assert duck.scalar("SELECT count(*) FROM fundamentals WHERE line_item = 'total_assets'") == 0
    assert duck.scalar("SELECT count(*) FROM fundamentals WHERE line_item = 'revenue'") == 2
    q = duck.rows("SELECT dataset, reason FROM quarantine")
    assert len(q) == 1 and q[0]["dataset"] == "fundamentals" and "does not balance" in q[0]["reason"]


def test_company_loader_quarantines_unreadable_files_and_resumes(fresh_db, fixtures, monkeypatch):
    """Drive the loader with a stand-in for the network client: one good file, one corrupt one."""
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N

    good = N.FilingRef("RELIANCE", RIL, "C", "A", date(2023, 4, 1), date(2024, 3, 31), "1", "Audited", FILED, C_FILE, "nse_results")
    bad = N.FilingRef("RELIANCE", RIL, "C", "Q", date(2023, 10, 1), date(2023, 12, 31), "2", "Un-Audited",
                      datetime(2024, 1, 19, 19, 17), "INDAS_corrupt.xml", "nse_results")
    (fresh_db / "bad.xml").write_bytes(b"<html>Service unavailable</html>")
    calls = []

    class FakeApi:
        def results(self, symbol, period, max_age=0):
            return [good, bad] if period == "Quarterly" else []

        def integrated(self, symbol, max_age=0):
            return []

        def xbrl_path(self, name):
            calls.append(name)
            return fixtures / "nse" / "xbrl" / name if name == C_FILE else fresh_db / "bad.xml"

        def result_detail(self, symbol, ref):
            return None

    stats = filings.load_company_results(RIL, "RELIANCE", FakeApi(), include_old=False)
    assert (stats["files"], stats["loaded"], stats["rejected"], stats["quarantined"]) == (2, 1, 1, 1)
    assert {r["status"] for r in duck.rows("SELECT status FROM result_filings")} == {"loaded", "rejected"}
    assert "not an XBRL" in duck.scalar("SELECT reason FROM quarantine WHERE file = 'INDAS_corrupt.xml'")
    calls.clear()
    again = filings.load_company_results(RIL, "RELIANCE", FakeApi(), include_old=False)      # nothing is downloaded twice
    assert calls == [] and again["already"] == 2 and again["new"] == 0
    assert duck.scalar("SELECT count(*) FROM quarantine") == 1


def test_bank_filing_classifies_the_company(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import daily, filings
    from marketlens.providers import nse_filings as N

    duck.cursor().execute("INSERT INTO securities (isin, nse_symbol, name, instrument, status) VALUES (?, 'HDFCBANK', 'HDFC B Limited', 'equity', 'active')", [HDFC])
    ref = N.FilingRef("HDFCBANK", HDFC, "S", "A", date(2023, 4, 1), date(2024, 3, 31), "9", "Audited", FILED, BANK_FILE, "nse_results")

    class FakeApi:
        def results(self, symbol, period, max_age=0):
            return [ref] if period == "Annual" else []

        def integrated(self, symbol, max_age=0):
            return []

        def xbrl_path(self, name):
            return fixtures / "nse" / "xbrl" / name

    filings.load_company_results(HDFC, "HDFCBANK", FakeApi(), include_old=False)
    daily.classify_financials()
    assert duck.one("SELECT is_financial, financial_kind FROM securities WHERE isin = ?", [HDFC]) == {"is_financial": True, "financial_kind": "bank"}
    assert duck.scalar("SELECT CAST(value AS DOUBLE) FROM fundamentals WHERE line_item = 'gnpa_pct' AND period_type = 'A'") == pytest.approx(1.24)
    assert duck.scalar("SELECT unit FROM fundamentals WHERE line_item = 'gnpa_pct' LIMIT 1") == "PCT"


def test_shareholding_is_idempotent_and_logs_changes(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers.xbrl import XbrlError
    from marketlens.services import ownership

    data = _xml(fixtures, SHP_FILE)
    when = datetime(2026, 10, 21, 16, 25, 15)
    first = filings.store_shareholding_file(RIL, SHP_FILE, data, when)
    assert first["as_of"] == "2026-09-30" and first["new"] == first["categories"] and first["named"] > 5
    again = filings.store_shareholding_file(RIL, SHP_FILE, data, when)
    assert again["new"] == 0 and again["changed"] == 0
    assert duck.scalar("SELECT count(*) FROM shareholding_revisions") == 0
    assert duck.scalar("SELECT pct FROM shareholding WHERE category = 'promoter'") == pytest.approx(50.44)
    assert duck.one("SELECT pledged_shares, pledged_pct_promoter FROM promoter_pledge") == {"pledged_shares": 0.0, "pledged_pct_promoter": 0.0}
    # The exchange's own summary of the same quarter, and of the quarter before, from its listing.
    from marketlens.ingest import store
    store.upsert_shareholding([
        {"isin": RIL, "period_end": date(2026, 9, 30), "category": "promoter", "source": "nse_shp_listing", "pct": 50.44},
        {"isin": RIL, "period_end": date(2026, 6, 30), "category": "promoter", "source": "nse_shp_listing", "pct": 50.48},
        {"isin": RIL, "period_end": date(2026, 6, 30), "category": "public", "source": "nse_shp_listing", "pct": 49.52}])
    changed = store.upsert_shareholding([{"isin": RIL, "period_end": date(2026, 6, 30), "category": "promoter",
                                          "source": "nse_shp_listing", "pct": 50.47}])
    assert changed.changed == 1
    assert duck.one("SELECT field, old_value, new_value FROM shareholding_revisions") == {"field": "pct", "old_value": 50.48, "new_value": 50.47}
    view = ownership.shareholding(RIL)
    assert [q["label"] for q in view["quarters"]] == ["Jun 2026", "Sep 2026"]
    assert [q["detailed"] for q in view["quarters"]] == [False, True]
    promoter = next(r for r in view["rows"] if r["key"] == "promoter")
    assert promoter["values"] == [50.47, pytest.approx(50.44)] and promoter["change_qoq"] == pytest.approx(-0.03)
    fii = next(r for r in view["rows"] if r["key"] == "fii")
    assert fii["values"][0] is None                               # not in the listing summary: missing, not zero
    assert ownership.latest_for_all()[RIL]["promoter"] == pytest.approx(50.44)
    with pytest.raises(XbrlError, match="not INE040A01034"):
        filings.store_shareholding_file(HDFC, SHP_FILE, data, when)


def test_listing_parsers_on_real_responses(fixtures):
    from marketlens.providers import nse_filings as N

    quarterly = N.parse_results_listing(_json(fixtures, "results_q_reliance.json"))
    latest = quarterly[0]
    assert (latest.symbol, latest.basis, latest.period_type, latest.period_end) == ("RELIANCE", "S", "Q", date(2024, 12, 31))
    assert latest.filed_at == datetime(2025, 1, 16, 20, 20, 21) and latest.xbrl_file == "INDAS_117298_1348254_16012025082021.xml"
    assert latest.format_hint == "general"
    old = quarterly[-1]
    assert old.xbrl_file is None and old.period_end == date(2005, 3, 31)          # "-" in the listing: no XBRL exists
    annual = N.parse_results_listing(_json(fixtures, "results_a_reliance.json"))
    assert {r.period_type for r in annual} == {"A"} and sum(1 for r in annual if r.xbrl_file) == 11
    integ = N.parse_integrated_listing(_json(fixtures, "integ_reliance.json"))
    assert len(integ) == 14 and integ[0].period_end == date(2026, 9, 30) and integ[0].basis == "C"
    assert integ[0].filed_at == datetime(2026, 10, 30, 21, 32, 55) and integ[0].xbrl_file.startswith("INTEGRATED_FILING_INDAS_")
    shp = N.parse_shareholding_listing(_json(fixtures, "shp_reliance.json"))
    assert len(shp) == 48 and shp[0]["period_end"] == date(2026, 9, 30) and shp[0]["promoter_pct"] == 50.44
    assert shp[0]["xbrl_file"] == SHP_FILE and shp[0]["filed_at"] == datetime(2026, 10, 21, 16, 25, 15)


def test_pledge_keeps_promoter_encumbrance_apart_from_depository_pledges(fixtures):
    from marketlens.providers import nse_filings as N

    (row,) = N.parse_pledge(_json(fixtures, "pledge_adaniports.json"))
    assert row["as_of"] == date(2026, 9, 30) and row["promoter_pct"] == 66.03
    assert row["pledged_shares"] == 0.0 and row["pledged_pct_promoter"] == 0.0       # promoters have pledged nothing
    assert row["demat_pledged_shares"] == 15875909 and row["demat_pledged_pct"] == 0.69     # other holders' pledges


def test_announcements_and_ratings(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N
    from marketlens.services import timeline

    _securities()
    rows = N.parse_announcements(_json(fixtures, "announcements_2026-12-14_first80.json"))
    assert len(rows) == 80 and rows[0]["id"] == "nse:106886889" and rows[0]["broadcast_at"] == datetime(2026, 12, 14, 23, 59, 55)
    assert all(r["attachment_url"] is None or r["attachment_url"].startswith("https://nsearchives.nseindia.") for r in rows)
    assert filings.store_announcements(rows) == 80
    assert filings.store_announcements(rows) == 0                                  # idempotent
    assert duck.scalar("SELECT count(*) FROM announcements") == 80
    feed = timeline.timeline(None, days=4000)
    assert len(feed["items"]) == 80 and feed["items"][0]["at"].endswith("+05:30")
    assert N.classify_announcement("Outcome of Board Meeting") == "results"
    assert N.classify_announcement("Resignation of Statutory Auditors") == "auditor"
    assert N.classify_announcement("Credit Rating") == "rating"
    assert N.classify_announcement("Analysts/Institutional Investor Meet/Con. Call Updates") == "concall"
    assert N.classify_announcement("Copy of Newspaper Publication") == "other"
    assert N.safe_link("https://evil.example.com/x.pdf") is None and N.safe_link("http://nsearchives.nseindia.com/x.pdf") is None
    assert N.xbrl_file_name("https://nsearchives.nseindia.in/corporate/xbrl/-") is None
    assert N.xbrl_file_name("https://nsearchives.nseindia.in/corporate/xbrl/../../etc/passwd") is None
    ratings = N.parse_credit_ratings(_json(fixtures, "credit_ratings_first60.json"))
    assert len(ratings) == 60 and ratings[0]["agency"] == "CARE Ratings Limited" and ratings[0]["rated_on"] == date(2026, 12, 11)
    assert ratings[0]["isin"] is None                                              # "PROPOSEDNCDS" is not an ISIN


def test_results_viewer_years_before_xbrl(fixtures):
    """Figures arrive in Rs lakh; the unit is verified against EPS before anything is stored."""
    from marketlens.providers import nse_filings as N

    detail = _json(fixtures, "detail_a2015.json")
    items = N.parse_old_result(detail)                                             # Reliance consolidated, FY2015
    assert items["revenue"] == pytest.approx(375434.87) and items["pat"] == pytest.approx(23566.03)
    assert items["pbt"] == pytest.approx(30996.12) and items["tax"] == pytest.approx(7474.37)
    assert items["interest"] == pytest.approx(3315.94) and items["depreciation"] == pytest.approx(11547.01)
    assert items["eps_basic"] == pytest.approx(80.11)
    # Operating profit as the filing states it (before other income, interest and depreciation).
    assert items["revenue"] - items["total_expenses"] == pytest.approx(25816.87 + 11547.01)
    wrong_unit = json.loads(json.dumps(detail))
    wrong_unit["resultsData2"]["re_net_profit"] = wrong_unit["resultsData2"]["re_con_pro_loss"] = "23566"        # as if typed in crore
    with pytest.raises(N.OldResultError, match="unit check failed"):
        N.parse_old_result(wrong_unit)
    with pytest.raises(N.OldResultError, match="no figures"):
        N.parse_old_result({"resultsData2": None})
    # A services company files almost all of its income as "other operating income": sales are the total
    # income from operations, not the small "net sales" line (TCS FY2014 was Rs 81,809 crore, not Rs 1,670 crore).
    services = json.loads(json.dumps(detail))
    d = services["resultsData2"]
    d["re_net_sale"], d["re_oth_opr_inc"] = "543487", "37000000"                  # same total: 37,543,487 lakh
    assert N.parse_old_result(services)["revenue"] == pytest.approx(375434.87)
    d["re_gro_inc"] = None
    assert N.parse_old_result(services)["revenue"] == pytest.approx(375434.87)
    d["re_oth_opr_inc"] = "0"                                                     # now the lines no longer add up
    with pytest.raises(N.OldResultError, match="layout check failed"):
        N.parse_old_result(services)
    with pytest.raises(N.OldResultError, match="not mapped"):
        N.parse_old_result({**detail, "resultFormat": "format7"})


def test_news_feed_parser_keeps_headline_and_link_only():
    from marketlens.providers.rss import parse_feed

    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel>
      <item><title>Reliance Q2 profit rises - Business Standard</title><link>https://news.example.com/a</link>
        <pubDate>Fri, 30 Oct 2026 16:10:00 GMT</pubDate><source url="https://www.business-standard.com">Business Standard</source>
        <description>&lt;b&gt;Full text that we do not keep&lt;/b&gt;</description></item>
      <item><title>No link</title></item>
      <item><title>Plain http</title><link>http://insecure.example.com/b</link></item>
    </channel></rss>"""
    (item,) = parse_feed(xml, "Google News")
    assert item["title"] == "Reliance Q2 profit rises" and item["publisher"] == "Business Standard"
    assert item["published_at"] == datetime(2026, 10, 30, 16, 10) and "description" not in item
    assert parse_feed(b'<!DOCTYPE rss [<!ENTITY x "y">]><rss/>', "x") == []
    assert parse_feed(b"<html>blocked</html>", "x") == []


def test_a_statement_comes_from_one_source_per_period(fresh_db, fixtures):
    """The exchange's P&L is never blended with the fallback's own EBIT for the same period, but the
    fallback may still supply a statement the filing does not contain."""
    import pandas as pd

    from marketlens.db import duck
    from marketlens.ingest import filings, store

    def yahoo(period_type, period_end, item, value):
        return {"isin": RIL, "basis": "C", "period_type": period_type, "period_end": period_end, "line_item": item, "value": value,
                "unit": "INR_CR", "months": 12 if period_type == "A" else 3, "source": "yahoo", "source_ref": "test",
                "filed_at": None, "filed_at_basis": None, "status": "reported"}

    store.upsert_facts(pd.DataFrame([
        yahoo("A", date(2024, 3, 31), "revenue", 899041.0), yahoo("A", date(2024, 3, 31), "ebit", 123456.0),
        yahoo("Q", date(2024, 3, 31), "cfo", 40000.0),                       # a quarterly cash flow the filing does not have
        yahoo("A", date(2023, 3, 31), "revenue", 876396.0)]))                # a year with no filing loaded
    filings.store_results_file(RIL, "RELIANCE", C_FILE, _xml(fixtures, C_FILE), FILED)
    best = {(r["period_type"], r["period_end"], r["line_item"]): (r["source"], r["v"]) for r in duck.rows(
        "SELECT period_type, period_end, line_item, source, CAST(value AS DOUBLE) AS v FROM fundamentals_best WHERE isin = ?", [RIL])}
    assert best[("A", date(2024, 3, 31), "revenue")] == ("nse_xbrl", 914472.0)
    assert ("A", date(2024, 3, 31), "ebit") not in best                      # Yahoo's EBIT does not leak into the filed P&L
    assert best[("Q", date(2024, 3, 31), "cfo")] == ("yahoo", 40000.0)       # a different statement: still available, still labelled
    assert best[("A", date(2023, 3, 31), "revenue")] == ("yahoo", 876396.0)  # no filing for that year: the fallback shows
    assert duck.scalar("SELECT count(*) FROM fundamentals WHERE source = 'yahoo'") == 4      # nothing was deleted


def test_relisting_a_filing_keeps_what_we_learned_about_it(fresh_db):
    """Seeing a filing in the listing again must not forget that it was already loaded or held back."""
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N

    old = N.FilingRef("RELIANCE", RIL, "C", "A", date(2014, 4, 1), date(2015, 3, 31), "127132", "Audited", FILED, None, "nse_results",
                      detail={"params": "x", "seq": "127132"})
    filings._remember(RIL, old, "no_xbrl")
    filings._remember(RIL, old, "rejected", "the layout check failed")
    filings._remember(RIL, old, "no_xbrl")                                     # the next refresh lists it again
    assert duck.one("SELECT status, message FROM result_filings") == {"status": "rejected", "message": "the layout check failed"}


def test_bulk_load_keeps_year_end_filings_of_the_other_basis(fresh_db, fixtures):
    """A company with a short consolidated history keeps its standalone years in a bulk load:
    quarters come from the main basis only, year-end filings from both."""
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N

    def ref(basis, ptype, end, name):
        return N.FilingRef("RELIANCE", RIL, basis, ptype, None, end, name, "Audited", FILED, name, "nse_results")

    listing = [ref("C", "A", date(2024, 3, 31), C_FILE), ref("S", "A", date(2024, 3, 31), S_FILE),
               ref("S", "Q", date(2023, 12, 31), "INDAS_standalone_q3.xml"), ref("C", "Q", date(2023, 12, 31), "INDAS_consolidated_q3.xml")]
    asked = []

    class FakeApi:
        def results(self, symbol, period, max_age=0):
            return [r for r in listing if (r.period_type == "A") == (period == "Annual")]

        def integrated(self, symbol, max_age=0):
            return []

        def xbrl_path(self, name):
            asked.append(name)
            return fixtures / "nse" / "xbrl" / name if name in (C_FILE, S_FILE) else None

    filings.load_company_results(RIL, "RELIANCE", FakeApi(), bases=("C",), annual_bases=("S",), include_old=False)
    assert sorted(asked) == sorted([C_FILE, S_FILE, "INDAS_consolidated_q3.xml"])      # no standalone quarter


def test_only_companies_with_new_results_are_reread(fresh_db, fixtures):
    """After an end-of-day update, a company is re-read only if we hold its filings and it has announced
    results since we last checked it."""
    from datetime import timedelta

    from marketlens.db import duck
    from marketlens.ingest import filings, store

    _securities()
    filings.store_results_file(RIL, "RELIANCE", C_FILE, _xml(fixtures, C_FILE), FILED)
    cur = duck.cursor()
    cur.execute("INSERT INTO result_filings (isin, symbol, basis, period_type, period_end, seq, status) VALUES (?, 'RELIANCE', 'C', 'A', DATE '2024-03-31', '1', 'loaded')", [RIL])
    ist_now = duck.now() + timedelta(minutes=330)

    def announce(ident, isin, symbol, category, when):
        cur.execute("INSERT INTO announcements VALUES (?, ?, ?, 'x', 'Financial Result Updates', '', ?, ?, NULL, 'nse', now())",
                    [ident, isin, symbol, category, when])

    announce("nse:1", RIL, "RELIANCE", "results", ist_now - timedelta(hours=2))
    announce("nse:2", HDFC, "HDFCBANK", "results", ist_now - timedelta(hours=2))      # no filings held for the bank: not ours to refresh
    announce("nse:3", RIL, "RELIANCE", "dividend", ist_now - timedelta(hours=1))
    assert [c["symbol"] for c in filings.companies_with_new_results()] == ["RELIANCE"]
    store.mark_file("nse_filings", RIL, "loaded", 1)                                 # checked just now
    assert filings.companies_with_new_results() == []
    announce("nse:4", RIL, "RELIANCE", "results", ist_now + timedelta(minutes=5))    # a later announcement brings it back
    assert [c["symbol"] for c in filings.companies_with_new_results()] == ["RELIANCE"]


def test_original_and_restated_year_are_applied_in_filing_order(fresh_db, fixtures):
    """The exchange can list two filings for one pre-XBRL year. Whatever order the listing gives them in,
    the later filing is the one kept, and the earlier figure goes to the revision log."""
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N

    original = _json(fixtures, "detail_a2015.json")
    restated = json.loads(json.dumps(original))
    d = restated["resultsData2"]
    d["re_oth_inc_new"] = str(float(d["re_oth_inc_new"]) + 10000)                    # other income restated by Rs 100 crore
    payloads = {"1": original, "2": restated}

    def ref(seq, when):
        return N.FilingRef("RELIANCE", RIL, "C", "A", date(2014, 4, 1), date(2015, 3, 31), seq, "Audited", when, None, "nse_results",
                           detail={"params": "p", "seq": seq})

    class FakeApi:
        def result_detail(self, symbol, r):
            return payloads[r.seq]

    later_first = [ref("2", datetime(2016, 6, 1, 10, 0)), ref("1", datetime(2015, 4, 20, 11, 41))]
    stats = {"new": 0, "changed": 0, "quarantined": 0}
    assert filings._load_old_annuals(RIL, "RELIANCE", FakeApi(), later_first, 8, stats) == 2
    kept = duck.one("SELECT CAST(value AS DOUBLE) AS v, source_ref, filed_at FROM fundamentals WHERE line_item = 'other_income'")
    assert kept == {"v": pytest.approx(8595.19), "source_ref": "results-viewer:2", "filed_at": datetime(2016, 6, 1, 10, 0)}
    rev = duck.one("SELECT CAST(old_value AS DOUBLE) AS o, CAST(new_value AS DOUBLE) AS n FROM fundamental_revisions WHERE line_item = 'other_income'")
    assert rev == {"o": pytest.approx(8495.19), "n": pytest.approx(8595.19)}
    assert filings._load_old_annuals(RIL, "RELIANCE", FakeApi(), later_first, 8, stats) == 0       # nothing is re-read


# ----------------------------------------------------------------------------- results viewer: banks, NBFCs, FY2018 layouts
# Real filings from the exchange's results viewer (figures in Rs lakh), copied from the raw cache on 16 Dec 2026.
# Expected values are the filing's own lines divided by 100 (crore), checked by hand against each other below.

def test_bank_results_before_xbrl_in_the_general_layout(fixtures):
    from marketlens.providers import nse_filings as N

    s = N.parse_old_result(_json(fixtures, "detail_HDFCBANK_1006252.json"))          # HDFC Bank standalone, FY2016 (format1)
    assert s["interest_earned"] == pytest.approx(60221.45) and s["interest_expended"] == pytest.approx(32629.93)
    assert s["other_income"] == pytest.approx(10751.72) and s["operating_expenses"] == pytest.approx(16979.69)
    assert s["employee_cost"] == pytest.approx(5702.20) and s["provisions"] == pytest.approx(2725.61)
    # 60,221.45 + 10,751.72 - 32,629.93 - 16,979.69 - 2,725.61 = 18,637.94 profit before tax; less 6,341.71 tax = 12,296.23
    assert s["pbt"] == pytest.approx(18637.94) and s["tax"] == pytest.approx(6341.71) and s["pat"] == pytest.approx(12296.23)
    assert s["eps_basic"] == pytest.approx(48.8) and s["car_pct"] == pytest.approx(15.5)
    assert "revenue" not in s and "depreciation" not in s and "gnpa" not in s      # no NPA from this layout's ambiguous field
    c = N.parse_old_result(_json(fixtures, "detail_HDFCBANK_1006253.json"))          # consolidated: profit after minority interest
    assert c["pat"] == pytest.approx(12793.89) and c["pat_total"] == pytest.approx(12817.33) and c["minority_pat"] == pytest.approx(19.72)
    assert "car_pct" not in c                                                         # filed as 0: not given, never "0%"


def test_bank_layout_with_npas_a_loss_and_an_exceptional_gain(fixtures):
    from marketlens.providers import nse_filings as N

    h = N.parse_old_result(_json(fixtures, "detail_HDFCBANK_1038632.json"))          # HDFC Bank standalone, FY2018 (format3)
    assert (h["gnpa"], h["nnpa"], h["gnpa_pct"], h["nnpa_pct"]) == pytest.approx((8606.97, 2601.02, 1.3, 0.4))
    assert h["cet1_pct"] == pytest.approx(14.8) and h["pat"] == pytest.approx(17486.75)
    sbi = _json(fixtures, "detail_SBIN_1046383.json")                                # SBI standalone, FY2018: a loss year
    s = N.parse_old_result(sbi)
    # Operating profit 54,074.78 - provisions 75,039.19 + exceptional gain 5,436.17 = -15,528.24; tax credit 8,980.79.
    assert s["pbt"] == pytest.approx(-15528.24) and s["exceptional_items"] == pytest.approx(5436.17)
    assert s["pat"] == pytest.approx(-6547.45) and s["eps_basic"] == pytest.approx(-7.67) and s["gnpa"] == pytest.approx(223427.46)
    broken = json.loads(json.dumps(sbi))
    broken["resultsData2"]["re_oth_pro_cont"] = "6503919"                            # provisions off by Rs 10,000 crore
    with pytest.raises(N.OldResultError, match="bank layout check failed: operating profit less provisions"):
        N.parse_old_result(broken)


def test_fy2018_general_and_nbfc_layouts(fixtures):
    from marketlens.providers import nse_filings as N

    r = N.parse_old_result(_json(fixtures, "detail_RELIANCE_1038931.json"))         # Reliance consolidated, FY2018 (format4)
    assert r["revenue"] == pytest.approx(408265.0) and r["pbt"] == pytest.approx(49367.0)
    assert r["pat"] == pytest.approx(36075.0) and r["pat_total"] == pytest.approx(36080.0)   # owners' share, apart from minority
    assert r["eps_basic"] == pytest.approx(60.94) and r["depreciation"] == pytest.approx(16706.0)
    b = N.parse_old_result(_json(fixtures, "detail_BAJFINANCE_1064622.json"))       # Bajaj Finance standalone, FY2019 (format5)
    # Revenue 15,345.64 interest + 1,630.90 fees + 256.73 fair-value gains + 62.90 services + 87.80 other = 17,383.97;
    # expenses 11,365.55 = 5,938.85 finance + 1,476.29 impairment + 3,950.41 the rest; PBT 17,400.85 - 11,365.55 = 6,035.30.
    assert b["revenue"] == pytest.approx(17383.97) and b["interest_earned"] == pytest.approx(15345.64)
    assert b["interest_expended"] == pytest.approx(5938.85) and b["provisions"] == pytest.approx(1476.29)
    assert b["operating_expenses"] == pytest.approx(3950.41) and b["pbt"] == pytest.approx(6035.30)
    assert b["pat"] == pytest.approx(3890.34) and b["eps_basic"] == pytest.approx(67.52)
    p = N.parse_old_result(_json(fixtures, "detail_PFC_1049466.json"))              # PFC standalone, FY2018 (format3, general lines)
    assert p["revenue"] == pytest.approx(26414.47) and p["pat"] == pytest.approx(5855.22) and p["eps_basic"] == pytest.approx(22.18)


def test_years_read_by_an_older_viewer_reader_are_read_again_once(fresh_db, fixtures):
    """A bank year the old reader could not read is read again by the new one (from the cache), then not again."""
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.providers import nse_filings as N

    hdfc = "INE040A01018"
    ref = N.FilingRef("HDFCBANK", hdfc, "S", "A", date(2015, 4, 1), date(2016, 3, 31), "1006252", "Audited",
                      datetime(2016, 4, 29, 11, 48), None, "nse_results", detail={"params": "p", "seq": "1006252"})
    filings._remember(hdfc, ref, "unsupported", "profit before tax, net profit, total expenditure or depreciation is missing", version=2)

    class FakeApi:
        def result_detail(self, symbol, r):
            return _json(fixtures, "detail_HDFCBANK_1006252.json")

    stats = {"new": 0, "changed": 0, "quarantined": 0}
    assert filings._load_old_annuals(hdfc, "HDFCBANK", FakeApi(), [ref], 8, stats) == 1
    got = duck.one("SELECT CAST(value AS DOUBLE) AS v, source, filed_at FROM fundamentals WHERE line_item = 'interest_earned'")
    assert got == {"v": pytest.approx(60221.45), "source": filings.SOURCE_VIEWER, "filed_at": datetime(2016, 4, 29, 11, 48)}
    assert duck.one("SELECT status, parser_version FROM result_filings WHERE seq = '1006252'") == {
        "status": "loaded", "parser_version": N.OLD_RESULT_PARSER_VERSION}
    assert filings._load_old_annuals(hdfc, "HDFCBANK", FakeApi(), [ref], 8, stats) == 0     # read once, not on every refresh
