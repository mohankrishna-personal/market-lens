"""Yearly figures that contradict the company's own quarters are held back, with the reason, and nothing else is.
The samples in fixtures/yahoo are Yahoo's real answers of December 2026, cut down to the lines used here."""
from __future__ import annotations

import json
import shutil
from datetime import date

import pandas as pd
import pytest

INDOMIM, NFL, ABREL = "INE084101034", "INE870D01012", "INE055A01016"
FY23, FY24, FY25, FY26 = (date(y, 3, 31) for y in (2023, 2024, 2025, 2026))
Q1, Q2, Q3, Q4, NEXT = date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30)


# ---------------------------------------------------------------- the rule

def _judge(year, quarters, end=FY26):
    from marketlens.calc.consistency import contradicted_year

    return contradicted_year({end: year}, quarters)


def test_a_year_smaller_than_its_own_quarters_is_contradicted():
    c = _judge((414.1, 53.4), {Q1: (1114.1, 182.4), Q2: (1112.7, 107.6)})          # Indo-MIM
    assert c is not None and (c.scope, c.quarters, c.year_end) == ("all", 2, FY26)
    assert c.quarter_sales == pytest.approx(2226.8)
    c = _judge((0.0, -0.04), {Q1: (14557.0, 1781.0), Q2: (15670.0, 2373.0)})       # an empty shell before a demerger
    assert c is not None and c.scope == "all"


def test_only_the_sales_line_goes_when_the_profit_agrees():
    c = _judge((6232.7, 211.5), {Q2: (6763.1, -35.8), Q3: (6869.8, 135.2), Q4: (4347.2, 151.5)})     # NFL: subsidy left out
    assert c is not None and c.scope == "sales"
    c = _judge((3150.8, -39.6), {Q1: (1042.8, 4.3), Q3: (1567.8, -67.9), Q4: (1483.9, 3.2)})          # FACT: a loss year
    assert c is not None and c.scope == "sales"
    c = _judge((500.0, None), {Q1: (600.0, 50.0)})                                  # no profit to vouch for the rest
    assert c is not None and c.scope == "all"


def test_a_genuine_fall_or_jump_between_years_is_not_a_contradiction():
    # Aditya Birla Real Estate: Rs 404 crore in FY26, then Rs 824 crore in one later quarter.
    assert _judge((403.8, -103.2), {Q1: (144.2, -25.5), Q3: (80.8, -72.9), Q4: (82.0, 10.8), date(2026, 9, 30): (824.3, 858.5)}) is None
    assert _judge((403.8, 1.0), {NEXT: (5000.0, 1.0)}) is None                      # only a later quarter: it proves nothing
    assert _judge((100.0, 1.0), {}) is None and _judge((None, 1.0), {Q1: (500.0, 1.0)}) is None


def test_small_restatements_and_rounding_are_allowed():
    four = {Q1: (200.0, 60.0), Q2: (200.0, 60.0), Q3: (132.5, 41.0), Q4: (307.5, 95.6)}
    assert _judge((769.0, 237.1), four) is None                                     # Lotus: audited 8% below the four quarters
    assert _judge((700.0, 237.1), four) is not None                                 # 17% below is not a restatement
    three = {Q1: (613.3, 90.0), Q2: (646.5, 100.0), Q4: (695.6, 106.2)}
    assert _judge((1955.0, 437.1), three) is None                                   # 0.02% off: rounding
    assert _judge((1930.0, 437.1), three) is not None                               # a whole quarter is missing, yet it is smaller
    assert _judge((0.4, 0.1), {Q1: (0.9, 0.1)}) is None                             # under Rs 1 crore


def test_the_reason_is_plain():
    from marketlens.calc.consistency import describe

    c = _judge((414.1, 53.4), {Q1: (1114.1, 182.4), Q2: (1112.7, 107.6)})
    assert describe(c, "Yahoo Finance") == (
        "Yahoo Finance's yearly figures are held back as wrong: Rs 414 crore of sales for FY26, "
        "but two quarters of that year alone add up to Rs 2,227 crore.")
    c = _judge((0.0, 60.0), {Q1: (600.0, 50.0)})
    assert describe(c, "Yahoo Finance").endswith("Rs 0 crore of sales for FY26, but one quarter of that year alone comes to Rs 600 crore. "
                                                 "Its yearly profit and balance sheet are kept.")


# ---------------------------------------------------------------- loading

def _seed(isin, symbol, kind=None):
    from marketlens.db import duck

    duck.cursor().execute("INSERT INTO securities (isin, nse_symbol, name, instrument, status, financial_kind) "
                          "VALUES (?, ?, ?, 'equity', 'active', ?)", [isin, symbol, f"{symbol} Limited", kind])


def _cache(fixtures, symbol, change=None):
    from marketlens.providers import yahoo

    path = yahoo.cache_file(symbol)
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(fixtures / "yahoo" / f"{symbol}.json", path)
    if change:
        raw = json.loads(path.read_text())
        change(raw)
        path.write_text(json.dumps(raw))


def _load(isin, symbol, kind=None):
    from marketlens.ingest import yahoo_fundamentals

    return yahoo_fundamentals.load_cached(isin, symbol, kind)


def _fact(isin, item, value, end, period_type="Q", source="nse_xbrl", basis="C"):
    return {"isin": isin, "basis": basis, "period_type": period_type, "period_end": end, "line_item": item, "value": value, "unit": "INR_CR",
            "months": 12 if period_type == "A" else 3, "source": source, "source_ref": "test", "status": "reported"}


def _years(isin, item="revenue", source="yahoo"):
    from marketlens.db import duck

    return {r["period_end"]: r["v"] for r in duck.rows(
        "SELECT period_end, CAST(value AS DOUBLE) AS v FROM fundamentals WHERE isin = ? AND period_type = 'A' AND line_item = ? AND source = ?",
        [isin, item, source])}


def _held(isin):
    from marketlens.db import duck

    return duck.one("SELECT scope, year_end, reason FROM held_back WHERE isin = ?", [isin])


def _quarantined(unresolved=True):
    from marketlens.db import duck

    return duck.rows(f"SELECT raw, reason FROM quarantine WHERE dataset = 'fundamentals' {'AND NOT resolved' if unresolved else ''} ORDER BY row_key")


def test_indo_mim_years_are_quarantined_and_its_quarters_kept(fresh_db, fixtures):
    from marketlens.db import duck

    _seed(INDOMIM, "INDOMIM")
    _cache(fixtures, "INDOMIM")
    res = _load(INDOMIM, "INDOMIM")
    assert res["status"] == "loaded" and "Rs 414 crore" in res["held_back"]
    assert duck.scalar("SELECT count(*) FROM fundamentals WHERE isin = ? AND period_type = 'A'", [INDOMIM]) == 0
    assert duck.scalar("SELECT CAST(value AS DOUBLE) FROM fundamentals WHERE isin = ? AND period_end = ? AND line_item = 'revenue'",
                       [INDOMIM, Q1]) == pytest.approx(1114.098)
    rows = _quarantined()
    assert len(rows) == 4 and all("held back as wrong" in r["reason"] for r in rows)
    last = json.loads(rows[-1]["raw"])                                              # every figure is kept for review
    assert last["year_end"] == "2026-03-31" and last["figures"]["revenue"] == pytest.approx(414.1056)
    assert last["figures"]["total_assets"] == pytest.approx(489.7333)
    _load(INDOMIM, "INDOMIM")                                                       # the same file again changes nothing
    assert len(_quarantined(unresolved=False)) == 4 and _held(INDOMIM)["scope"] == "all"
    assert duck.scalar("SELECT count(*) FROM fundamental_revisions") == 0           # nothing had been stored, so nothing was revised


def test_the_company_page_shows_a_dash_with_the_reason(fresh_db, fixtures):
    from marketlens.calc.scores import PILLARS
    from marketlens.db import duck
    from marketlens.services import company, scores, valuation

    _seed(INDOMIM, "INDOMIM")
    _cache(fixtures, "INDOMIM")
    _load(INDOMIM, "INDOMIM")
    fin = company.financials(INDOMIM)
    assert fin["available"] and fin["periods"] == [] and fin["held_back"]["scope"] == "all" and fin["notes"][0] == fin["held_back"]["reason"]
    assert [p["label"] for p in company.financials(INDOMIM, view="quarterly")["periods"]][-1] == "Sep 2026"
    view = company.ratios_view(INDOMIM)
    metrics = {m["id"]: m for g in view["groups"] for m in g["metrics"]}
    for key in ("pe", "roe", "roce", "opm", "eps"):
        assert metrics[key]["v"] is None and "held back as wrong" in metrics[key]["reason"], key
    assert metrics["debt_to_equity"]["v"] is not None                               # the latest filed balance sheet still counts
    assert all("held back" in c["reason"] for g in view["growth"] for c in g["cells"].values())
    card = scores.scorecard(INDOMIM)
    assert "held back" in card["models"]["piotroski"]["reason"]
    # Good quarterly growth and a rising share price alone must not read as a high overall score.
    assert card["composite"]["score"] is None and "held back" in card["composite"]["reason"]
    ranked = pd.DataFrame([{"isin": i, "pillar": p, "input": k.key, "percentile": 90.0} for i in (INDOMIM, ABREL) for p in PILLARS for k in PILLARS[p]["inputs"]])
    meta = pd.DataFrame([{"isin": i, "financial_kind": None, "rs_rank": 95.0} for i in (INDOMIM, ABREL)])
    composite = scores.score_columns(ranked, meta).set_index("isin")["composite_score"]
    assert pd.isna(composite[INDOMIM]) and composite[ABREL] > 80
    duck.cursor().execute("CREATE TABLE screener_snapshot (isin VARCHAR, industry VARCHAR, instrument VARCHAR, financial_kind VARCHAR, "
                          "eps_growth_3y DOUBLE, profit_growth_3y DOUBLE, pe_5y_median DOUBLE)")
    ddm = next(q for q in valuation.summary(INDOMIM)["quick"] if q["id"] == "ddm")
    assert ddm["value"] is None and "held back" in ddm["reason"]                    # not "the company paid no dividend"


def test_figures_stored_before_the_check_are_moved_and_logged(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import annual_check, store
    from marketlens.providers import yahoo

    for isin, symbol in ((INDOMIM, "INDOMIM"), (NFL, "NFL"), (ABREL, "ABREL")):
        _seed(isin, symbol)
        store.upsert_facts(yahoo.parse_raw(json.loads((fixtures / "yahoo" / f"{symbol}.json").read_text()), isin)[0])
    stored = duck.scalar("SELECT count(*) FROM fundamentals WHERE isin = ? AND period_type = 'A'", [INDOMIM])
    others = duck.rows("SELECT * FROM fundamentals WHERE isin = ? ORDER BY ALL", [ABREL])
    assert annual_check.pending() == 2
    assert annual_check.recheck_all() == {"companies_held_back": 2, "quarantined": 8}
    assert annual_check.pending() == 0 and annual_check.recheck_all()["companies_held_back"] == 0
    logged = duck.rows("SELECT CAST(old_value AS DOUBLE) AS old, new_value, new_ref FROM fundamental_revisions WHERE isin = ?", [INDOMIM])
    assert len(logged) == stored and all(r["new_value"] is None and "quarantine" in r["new_ref"] for r in logged)
    assert 414.1056 in [pytest.approx(r["old"]) for r in logged]
    assert duck.rows("SELECT * FROM fundamentals WHERE isin = ? ORDER BY ALL", [ABREL]) == others and _held(ABREL) is None
    # The next load of the same file finds them already in quarantine.
    _cache(fixtures, "INDOMIM")
    _load(INDOMIM, "INDOMIM")
    assert len([r for r in _quarantined() if "INDOMIM" in r["raw"]]) == 4


def test_nfl_loses_only_its_yearly_sales(fresh_db, fixtures):
    from marketlens.services import company, valuation

    _seed(NFL, "NFL")
    _cache(fixtures, "NFL")
    _load(NFL, "NFL")
    assert _held(NFL)["scope"] == "sales" and _years(NFL) == {}
    assert _years(NFL, "pat")[FY26] == pytest.approx(211.49) and _years(NFL, "total_assets")[FY26] == pytest.approx(11724.31)
    fin = company.financials(NFL)
    rows = {r["key"]: r for s in fin["statements"] for r in s["rows"]}
    assert rows["revenue"]["values"] == [None] * 4 and rows["pat"]["values"][-1] == pytest.approx(211.49)
    view = company.ratios_view(NFL)
    metrics = {m["id"]: m for g in view["groups"] for m in g["metrics"]}
    assert metrics["opm"]["v"] is not None and metrics["roe"]["v"] is not None      # the latest twelve months come from the quarters
    growth = {g["label"]: g["cells"]["1"] for g in view["growth"]}
    assert "held back" in growth["Sales"]["reason"] and growth["Net profit"]["v"] is not None
    pre = valuation.prefill(valuation._context(NFL))
    assert pre["inputs"]["ebitda_margin"] == pytest.approx(0.057, abs=0.001) and "twelve months" in pre["notes"][0]


def test_a_real_fall_in_sales_is_left_alone(fresh_db, fixtures):
    _seed(ABREL, "ABREL")
    _cache(fixtures, "ABREL")
    assert _load(ABREL, "ABREL")["held_back"] is None
    assert _years(ABREL)[FY26] == pytest.approx(403.77) and _quarantined() == []


def test_corrected_figures_load_again(fresh_db, fixtures):
    from marketlens.services import company

    def times_ten(raw):                                                             # what a corrected file would hold
        for block in ("income_a", "balance_a", "cash_a"):
            for values in raw[block].values():
                for k in values:
                    if k != "Ordinary Shares Number":
                        values[k] *= 10

    _seed(INDOMIM, "INDOMIM")
    _cache(fixtures, "INDOMIM")
    _load(INDOMIM, "INDOMIM")
    _cache(fixtures, "INDOMIM", times_ten)
    assert _load(INDOMIM, "INDOMIM")["held_back"] is None
    assert _years(INDOMIM)[FY26] == pytest.approx(4141.056) and _held(INDOMIM) is None and _quarantined() == []
    assert len(_quarantined(unresolved=False)) == 4                                 # the history of what was refused stays
    assert company.financials(INDOMIM)["held_back"] is None


# ---------------------------------------------------------------- against better sources

def test_an_official_or_imported_year_fills_the_gap(fresh_db, fixtures):
    from marketlens.ingest import store
    from marketlens.services import company

    _seed(INDOMIM, "INDOMIM")
    _cache(fixtures, "INDOMIM")
    _load(INDOMIM, "INDOMIM")
    store.upsert_facts(pd.DataFrame([_fact(INDOMIM, "revenue", 4141.1, FY26, "A", "import:screener"), _fact(INDOMIM, "pat", 533.5, FY26, "A", "import:screener")]))
    fin = company.financials(INDOMIM)
    assert fin["held_back"] is None and [p["label"] for p in fin["periods"]] == ["Mar 2026"]
    _load(INDOMIM, "INDOMIM")                                                       # Yahoo's other years are still wrong
    assert _held(INDOMIM) is not None and _years(INDOMIM) == {}


def test_a_filed_year_is_never_held_back(fresh_db):
    from marketlens.ingest import annual_check, store

    _seed(NFL, "NFL")
    rows = [_fact(NFL, "revenue", 78437.0, FY26, "A"), _fact(NFL, "pat", 17391.0, FY26, "A"), _fact(NFL, "revenue", 60000.0, FY26, "A", "yahoo")]
    rows += [_fact(NFL, "revenue", v, q) for q, v in ((Q1, 37000.0), (Q2, 39000.0), (Q3, 39868.0), (Q4, 9802.0))]
    store.upsert_facts(pd.DataFrame(rows))
    assert annual_check.pending() == 0                                              # a demerger restated the year; the fallback is not in use


def test_quarters_filed_later_disprove_a_stored_year(fresh_db, monkeypatch):
    from marketlens.ingest import annual_check, store

    _seed(NFL, "NFL")
    store.upsert_facts(pd.DataFrame([_fact(NFL, "revenue", 400.0, FY26, "A", "yahoo"), _fact(NFL, "pat", 40.0, FY26, "A", "yahoo")]))
    assert annual_check.recheck(NFL) == 0
    store.upsert_facts(pd.DataFrame([_fact(NFL, "revenue", 900.0, Q1, basis="S")]))
    assert annual_check.recheck(NFL) == 0                                           # standalone quarters are another basis
    store.upsert_facts(pd.DataFrame([_fact(NFL, "revenue", 1100.0, Q1), _fact(NFL, "pat", 110.0, Q1)]))
    assert annual_check.recheck(NFL) == 1 and _held(NFL)["scope"] == "all" and _years(NFL) == {}


def test_a_lender_keeps_total_income_as_its_sales_line(fresh_db):
    from marketlens.ingest import annual_check, store
    from marketlens.services import fundamentals as F

    _seed(NFL, "NFL", "nbfc")
    rows = [_fact(NFL, "revenue", 5808.6, FY26, "A", "yahoo"), _fact(NFL, "pat", 546.6, FY26, "A", "yahoo"), _fact(NFL, "interest_earned", 2810.1, FY26, "A", "yahoo")]
    rows += [_fact(NFL, item, v, q, source="yahoo") for q, r, p in ((Q2, 1300.0, 200.0), (Q3, 1375.0, 192.0), (Q4, 3801.4, 87.6)) for item, v in (("revenue", r), ("pat", p))]
    store.upsert_facts(pd.DataFrame(rows))
    assert annual_check.recheck_all()["companies_held_back"] == 1
    cf = F.load_company(NFL)
    assert cf.gap().scope == "sales" and cf.sales_item("nbfc") == "revenue"         # interest earned must not pass for sales


def test_the_job_reports_and_rebuilds(fresh_db, fixtures, monkeypatch):
    from marketlens.ingest import jobs, store
    from marketlens.providers import yahoo
    from marketlens.services import snapshot

    _seed(INDOMIM, "INDOMIM")
    store.upsert_facts(yahoo.parse_raw(json.loads((fixtures / "yahoo" / "INDOMIM.json").read_text()), INDOMIM)[0])
    rebuilt = []
    monkeypatch.setattr(snapshot, "rebuild", lambda: rebuilt.append(1) or 7)
    state = jobs.JobState(name="annual_check", label="t")
    assert jobs.JOBS["annual_check"][1](state) == {"companies_held_back": 1, "quarantined": 4, "snapshot_rows": 7}
    assert "snapshot_rows" not in jobs.JOBS["annual_check"][1](state) and len(rebuilt) == 1      # nothing left to do: no rebuild
