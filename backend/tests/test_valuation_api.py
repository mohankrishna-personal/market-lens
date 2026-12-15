"""Valuation maths by hand, and the Phase 2 API routes over real filings loaded into an empty database."""
from __future__ import annotations

import math
from datetime import date, datetime

import pytest

from marketlens.calc import valuation as V

BASE = V.DcfInputs(base_revenue=1000.0, stages=[(2, 0.10)], ebitda_margin=0.20, tax_rate=0.25, depreciation_pct=0.05,
                   capex_pct=0.06, wc_pct=0.10, discount_rate=0.10, terminal_growth=0.04, net_debt=100.0, shares=1e7)


def test_fcff_dcf_by_hand():
    # Year 1: sales 1100, EBITDA 220, depreciation 55, EBIT 165, tax 41.25, capex 66, working capital 10
    #         FCFF = 165 - 41.25 + 55 - 66 - 10 = 102.75; present value 102.75 / 1.1 = 93.4091
    # Year 2: sales 1210, EBIT 181.5, tax 45.375, depreciation 60.5, capex 72.6, working capital 11
    #         FCFF = 113.025; present value 113.025 / 1.21 = 93.4091
    # Terminal value = 113.025 x 1.04 / (0.10 - 0.04) = 1959.10; present value 1619.0909
    r = V.dcf_fcff(BASE)
    assert [row["cash_flow"] for row in r["rows"]] == pytest.approx([102.75, 113.025])
    assert r["pv_cash_flows"] == pytest.approx(186.818182)
    assert r["terminal_value"] == pytest.approx(1959.1) and r["pv_terminal"] == pytest.approx(1619.090909)
    assert r["enterprise_value"] == pytest.approx(1805.909091)
    assert r["equity_value"] == pytest.approx(1705.909091)                  # less net debt of 100
    assert r["value_per_share"] == pytest.approx(1705.909091)               # 1 crore shares: crore of value = Rs per share
    assert r["terminal_share"] == pytest.approx(1619.090909 / 1805.909091)


def test_fcfe_reverse_sensitivity_and_scenarios():
    e = V.dcf_fcfe(V.DcfInputs(**{**BASE.__dict__, "interest": 20.0}))
    # Year 1: (165 - 20) x 0.75 + 55 - 66 - 10 = 87.75
    assert e["rows"][0]["cash_flow"] == pytest.approx(87.75) and e["enterprise_value"] is None
    # Reverse DCF finds the growth that reproduces a price computed with a known growth.
    target = V.dcf_fcff(V.DcfInputs(**{**BASE.__dict__, "stages": [(2, 0.17)]}))["value_per_share"]
    rev = V.reverse_dcf(BASE, target)
    assert rev["implied_growth"] == pytest.approx(0.17, abs=1e-6)
    assert V.reverse_dcf(BASE, 1e9)["implied_growth"] is None                # no sane growth explains that price
    grid = V.sensitivity(BASE)
    assert len(grid["values"]) == 5 and all(len(row) == 5 for row in grid["values"])
    assert grid["values"][2][2] == pytest.approx(1705.909091)               # the centre cell is the base case
    assert grid["values"][0][2] > grid["values"][2][2] > grid["values"][4][2]        # a lower discount rate is worth more
    assert grid["values"][2][4] > grid["values"][2][2] > grid["values"][2][0]        # higher terminal growth is worth more
    s = V.scenarios(BASE)
    assert s["bear"]["value_per_share"] < s["base"]["value_per_share"] < s["bull"]["value_per_share"]
    assert s["base"]["value_per_share"] == pytest.approx(1705.909091)


def test_dcf_refuses_impossible_inputs():
    for change, message in (({"discount_rate": 0.04}, "above the terminal growth"), ({"shares": 0}, "share count"),
                            ({"base_revenue": 0}, "Sales"), ({"stages": []}, "growth stage")):
        with pytest.raises(V.ValuationError, match=message):
            V.dcf_fcff(V.DcfInputs(**{**BASE.__dict__, **change}))


def test_simple_models_by_hand():
    assert V.graham_number(10, 40)[0] == pytest.approx(math.sqrt(9000))      # sqrt(22.5 x 10 x 40) = 94.87
    assert V.graham_number(-5, 40) == (None, "needs positive earnings and positive book value")
    assert V.graham_number(None, 40)[0] is None
    assert V.ddm(5, 0.05, 0.13)[0] == pytest.approx(65.625)                  # 5 x 1.05 / 0.08
    assert V.ddm(0, 0.05, 0.13)[1] == "the company paid no dividend in the latest year"
    assert V.ddm(5, 0.13, 0.13)[0] is None
    # Two-stage: dividends 6 and 7.2 discounted, then 7.2 x 1.05 / 0.08 = 94.5 discounted two years.
    assert V.ddm(5, 0.05, 0.13, high_growth=0.20, high_years=2)[0] == pytest.approx(6 / 1.13 + 7.2 / 1.13 ** 2 + 94.5 / 1.13 ** 2)
    assert V.justified_pb(0.18, 0.13, 0.05)[0] == pytest.approx(1.625)
    assert V.residual_income(100, 0.13, 0.13)[0] == pytest.approx(100.0)     # earning exactly the cost of equity: worth book
    assert V.residual_income(100, 0.18, 0.13)[0] > 100 > V.residual_income(100, 0.08, 0.13)[0]
    assert V.eps_multiple(10, 0.10, 2, 15, 0.10)[0] == pytest.approx(150.0)  # growth and discounting cancel
    assert V.eps_multiple(-2, 0.10, 2, 15, 0.10)[0] is None
    # Book 100, ROE 20%, half paid out: dividends 10 and 11, book 121 after two years, exit at 2x book.
    assert V.book_value_model(100, 0.20, 0.5, 2, 2.0, 0.10)[0] == pytest.approx(10 / 1.1 + 11 / 1.21 + 242 / 1.21)
    assert V.peg(20, 25)[0] == pytest.approx(0.8) and V.peg(20, -5)[0] is None
    assert V.margin_of_safety(200, 150) == pytest.approx(25.0) and V.margin_of_safety(100, 150) == pytest.approx(-50.0)
    assert V.margin_of_safety(None, 150) is None and V.margin_of_safety(-10, 150) is None


def test_valuation_band_zones():
    values = [10, 12, 14, 16, 18, 20, 10, 12, 14, 16, 18, 20]               # mean 15, population SD 3.416
    b = V.band(values, current=15)
    assert b.mean == pytest.approx(15.0) and b.sd == pytest.approx(3.41565, rel=1e-4)
    assert b.low1 == pytest.approx(15 - 3.41565, rel=1e-4) and b.high2 == pytest.approx(15 + 2 * 3.41565, rel=1e-4)
    assert b.zone == "within 1 SD of its average" and b.percentile == pytest.approx(50.0)
    assert V.band(values, current=11).zone == "below its average (more than 1 SD)"
    assert V.band(values, current=23).zone == "far above its average (more than 2 SD)"
    thin = V.band([10, 12, None, -3])
    assert thin.mean is None and "needs at least 12" in thin.reason          # too little history: no band, with the reason


# ----------------------------------------------------------------------------- API over real filings

RIL, HDFC = "INE002A01018", "INE040A01034"
H = {"X-ML-Token": "t", "Host": "127.0.0.1"}


@pytest.fixture()
def loaded(fresh_db, fixtures, monkeypatch):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app
    from marketlens.db import duck
    from marketlens.ingest import filings

    cur = duck.cursor()
    cur.executemany(
        "INSERT INTO securities (isin, nse_symbol, name, instrument, status, is_financial, financial_kind, industry, sub_industry) "
        "VALUES (?, ?, ?, 'equity', 'active', ?, ?, ?, ?)",
        [[RIL, "RELIANCE", "Reliance Industries Limited", False, None, "Oil Gas & Consumable Fuels", "Refineries"],
         [HDFC, "HDFCBANK", "HDFC Bank Limited", True, "bank", "Financial Services", "Banks"]])
    x = fixtures / "nse" / "xbrl"
    for name, when in (("INDAS_43586_97155_19042019114014_WEB.xml", datetime(2019, 5, 6, 14, 13)),
                       ("INDAS_104634_1106038_22042024074704.xml", datetime(2024, 4, 22, 19, 47)),
                       ("INDAS_104633_1106029_22042024074028.xml", datetime(2024, 4, 22, 19, 40)),
                       ("INTEGRATED_FILING_INDAS_1750537_30102026093254_WEB.xml", datetime(2026, 10, 30, 21, 32))):
        filings.store_results_file(RIL, "RELIANCE", name, (x / name).read_bytes(), when)
    for name in ("BANKING_104623_1105106_21042024122701.xml", "BANKING_117524_1359008_23012025122553.xml"):
        filings.store_results_file(HDFC, "HDFCBANK", name, (x / name).read_bytes(), datetime(2024, 4, 21, 12, 27))
    filings.store_shareholding_file(RIL, "SHP_1742991_21102026042504_WEB.xml", (x / "SHP_1742991_21102026042504_WEB.xml").read_bytes(),
                                    datetime(2026, 10, 21, 16, 25))
    for i in range(30):                                                      # a month of prices so the header has one
        day = date(2026, 11, 2 + i) if i < 28 else date(2026, 12, i - 27)
        cur.execute("INSERT INTO price_bars (isin, exchange, date, symbol, series, open, high, low, close, volume, source, retrieved_at) "
                    "VALUES (?, 'NSE', ?, 'RELIANCE', 'EQ', 1280, 1300, 1270, 1290, 1000000, 'test', now()), "
                    "(?, 'NSE', ?, 'HDFCBANK', 'EQ', 900, 910, 890, 905, 1000000, 'test', now())", [RIL, day, HDFC, day])
    monkeypatch.setenv("ML_NO_SCHEDULE", "1")
    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as client:
        yield client


def test_segments_shareholding_and_filings_routes(loaded):
    seg = loaded.get(f"/api/company/{RIL}/segments", headers=H).json()
    assert seg["available"] and seg["basis"] == "C" and seg["bases_available"] == ["C", "S"]
    revenue = next(t for t in seg["annual"] if t["dimension"] == "segment_revenue")
    assert [p["label"] for p in revenue["periods"]] == ["Mar 2019", "Mar 2024"]
    retail = next(r for r in revenue["rows"] if r["name"] == "Retail")
    assert retail["values"][-1] == 306848.0 and retail["mix"][-1] == pytest.approx(306848 / 1109490 * 100)
    assert retail["growth"][-1] is None                                      # no figure a year earlier: no growth is invented
    assert seg["margin"]["rows"] and seg["schedules"][0]["dimension"] == "other_expenses"
    assert loaded.get(f"/api/company/{RIL}/segments?basis=S", headers=H).json()["basis"] == "S"
    sh = loaded.get(f"/api/company/{RIL}/shareholding", headers=H).json()
    assert sh["available"] and sh["quarters"] == [{"period_end": "2026-09-30", "label": "Sep 2026", "detailed": True}]
    assert next(r for r in sh["rows"] if r["key"] == "promoter")["values"] == [pytest.approx(50.44)]
    assert sh["pledge"][0]["pledged_pct_promoter"] == 0.0 and any(n["name"].startswith("Life Insurance") for n in sh["named"])
    none = loaded.get(f"/api/company/{HDFC}/shareholding", headers=H).json()
    assert none["available"] is False and "Refresh" in none["reason"]
    fil = loaded.get(f"/api/company/{RIL}/filings", headers=H).json()
    assert fil["announcements"] == [] and "No announcements" in fil["note"]
    kpi = loaded.put(f"/api/company/{RIL}/kpis", headers=H, json={"name": "Retail stores", "period_end": "2026-03-31", "value": 19340, "unit": "count"}).json()
    assert kpi["rows"][0]["values"] == {"2026-03-31": 19340.0} and kpi["status"] == "imported"
    assert loaded.put(f"/api/company/{RIL}/kpis", headers=H, json={"name": "x", "period_end": "2026-02-31", "value": 1}).status_code == 422
    assert loaded.delete(f"/api/company/{RIL}/kpis?name=Retail%20stores", headers=H).json()["rows"] == []


def test_scorecard_and_financials_from_xbrl(loaded):
    fin = loaded.get(f"/api/company/{RIL}/financials?view=annual", headers=H).json()
    assert fin["available"] and fin["basis"] == "C" and fin["source"] == "nse_xbrl" and fin["status"] == "reported"
    last = fin["periods"][-1]
    assert last["label"] == "Mar 2024" and last["filed_at"] == "2024-04-22T19:47:00" and last["filed_at_basis"] == "exchange"
    pl = next(s for s in fin["statements"] if s["key"] == "pl")
    assert next(r for r in pl["rows"] if r["key"] == "pat")["values"][-1] == 69621.0
    assert next(r for r in pl["rows"] if r["key"] == "purchases_stock_in_trade")["values"][-1] == 189881.0
    bank = loaded.get(f"/api/company/{HDFC}/financials?view=annual&basis=S", headers=H).json()
    assert bank["layout"] == "bank"
    bs = next(s for s in bank["statements"] if s["key"] == "bs")
    assert next(r for r in bs["rows"] if r["key"] == "gnpa_pct")["values"][-1] == pytest.approx(1.24)
    assert next(r for r in bs["rows"] if r["key"] == "cet1_pct")["values"][-1] == pytest.approx(18.8)
    assert next(r for r in bs["rows"] if r["key"] == "casa_pct")["values"][-1] is None     # not in the filing: missing, not zero
    card = loaded.get(f"/api/company/{RIL}/scorecard", headers=H).json()
    assert card["available"] and [p["key"] for p in card["pillars"]] == ["performance", "growth", "profitability", "valuation", "health", "entry"]
    assert card["models"]["piotroski"]["reason"]                              # 2019 and 2024 are not consecutive years
    assert card["models"]["altman_z"]["components"]
    flags = {f["id"]: f for f in card["flags"]}
    assert flags["surveillance"]["triggered"] is None and flags["pledge_level"]["triggered"] is False
    assert card["forensics"]["trend"] and card["weights"]["composite"] == {"durability": 40.0, "valuation": 30.0, "momentum": 30.0}
    bank_card = loaded.get(f"/api/company/{HDFC}/scorecard", headers=H).json()
    assert bank_card["is_lender"] and bank_card["models"]["altman_z"]["reason"] == "not meaningful for banks, NBFCs and insurers"
    assert {f["id"]: f for f in bank_card["flags"]}["asset_quality"]["triggered"] is False


def test_valuation_routes_and_no_fcf_dcf_for_banks(loaded):
    val = loaded.get(f"/api/company/{RIL}/valuation", headers=H).json()
    assert val["available"] and not val["is_lender"] and "fcff" in val["methods"]
    pre = val["prefill"]["inputs"]
    assert pre["base_revenue"] == pytest.approx(914472.0) and pre["shares"] > 0 and pre["discount_rate"] == 0.12
    assert "never" not in val["disclaimer"] and "not a target price" in val["disclaimer"]
    run = loaded.post(f"/api/company/{RIL}/valuation/dcf", headers=H, json={"method": "fcff", "inputs": pre}).json()
    assert run["value_per_share"] == pytest.approx(val["dcf_base"]["value_per_share"])
    assert len(run["sensitivity"]["values"]) == 5 and set(run["scenarios"]) == {"bear", "base", "bull"}
    assert run["price"] == 1290.0 and "reverse" in run
    # Reliance's heavy capital expenditure leaves no free cash flow on history-based inputs: the model says so
    # plainly instead of printing a negative "value", and lighter capex gives a positive one.
    assert run["value_per_share"] < 0 and run["margin_of_safety"] is None and "no positive value" in run["warning"]
    light = loaded.post(f"/api/company/{RIL}/valuation/dcf", headers=H, json={"method": "fcff", "inputs": {**pre, "capex_pct": 0.06}}).json()
    assert light["value_per_share"] > 0 and light["margin_of_safety"] is not None and "warning" not in light
    assert light["reverse"]["implied_growth"] is None or -0.5 <= light["reverse"]["implied_growth"] <= 1.0
    bad = loaded.post(f"/api/company/{RIL}/valuation/dcf", headers=H, json={"method": "fcff", "inputs": {**pre, "discount_rate": 0.01}})
    assert bad.status_code == 422 and "terminal growth" in bad.json()["detail"]
    bank = loaded.get(f"/api/company/{HDFC}/valuation", headers=H).json()
    assert bank["is_lender"] and bank["prefill"] is None and bank["dcf_base"] is None and "fcff" not in bank["methods"]
    assert {q["id"] for q in bank["quick"]} >= {"pb_roe", "residual_income"}
    refused = loaded.post(f"/api/company/{HDFC}/valuation/dcf", headers=H, json={"method": "fcff", "inputs": pre})
    assert refused.status_code == 422 and "not used for banks" in refused.json()["detail"]
    model = loaded.post(f"/api/company/{HDFC}/valuation/model", headers=H, json={"method": "pb_roe", "params": {"roe": 0.17}}).json()
    assert model["value_per_share"] == pytest.approx((0.17 - 0.05) / (0.13 - 0.05) * model["per_share"]["bvps"])
    saved = loaded.post("/api/valuation/snapshots", headers=H, json={"isin": RIL, "method": "fcff", "name": "Base case", "inputs": pre,
                                                                    "result": run, "price": run["price"], "data_as_of": run["data_as_of"]}).json()
    snaps = loaded.get(f"/api/valuation/snapshots?isin={RIL}", headers=H).json()["snapshots"]
    assert snaps[0]["id"] == saved["id"] and snaps[0]["result"]["value_per_share"] == pytest.approx(run["value_per_share"])
    assert loaded.delete(f"/api/valuation/snapshots/{saved['id']}", headers=H).json() == {"deleted": True}


def test_snapshot_scores_sectors_and_weights(loaded):
    from marketlens.db import duck
    from marketlens.services import snapshot

    assert snapshot.rebuild() == 2
    row = duck.one("SELECT promoter_holding, pledged_pct, gnpa_pct, red_flags FROM screener_snapshot WHERE isin = ?", [RIL])
    assert row["promoter_holding"] == pytest.approx(50.44) and row["pledged_pct"] == 0.0 and row["gnpa_pct"] is None
    assert duck.scalar("SELECT gnpa_pct FROM screener_snapshot WHERE isin = ?", [HDFC]) == pytest.approx(1.42)     # the latest quarter filed
    run = loaded.post("/api/screener/run", headers=H, json={"query": "Promoter holding > 50 AND Pledged percentage < 1"}).json()
    assert [r["symbol"] for r in run["rows"]] == ["RELIANCE"]
    assert loaded.post("/api/screener/run", headers=H, json={"query": "Gross NPA % > 1"}).json()["total"] == 1
    sectors = loaded.get("/api/sectors", headers=H).json()
    assert {s["name"] for s in sectors["sectors"]} == {"Oil Gas & Consumable Fuels", "Financial Services"}
    one = loaded.get("/api/sectors/Oil%20Gas%20%26%20Consumable%20Fuels", headers=H).json()
    assert one["available"] and one["rows"][0]["symbol"] == "RELIANCE" and one["summary"]["pe"] is None      # one company: no median
    weights = loaded.put("/api/scores/weights", headers=H, json={"composite": {"valuation": 50}}).json()
    assert weights["weights"]["composite"]["valuation"] == 50.0 and weights["rescored"] == 2
    assert loaded.delete("/api/scores/weights", headers=H).json()["weights"]["composite"]["valuation"] == 30.0
    head = loaded.get(f"/api/company/{RIL}", headers=H).json()
    assert head["scorecard"] is not None and isinstance(head["red_flags"], list)
    assert "business segment" in head["business_from_filings"]["text"]
    pros = loaded.get(f"/api/company/{RIL}/pros-cons", headers=H).json()
    assert pros["available"] and all(p["rule"] and p["text"] for p in pros["pros"] + pros["cons"])


def test_snapshot_from_an_earlier_version_gains_its_new_columns(fresh_db):
    """A snapshot table built before Phase 2 must not make new screener fields fail with a database error."""
    from marketlens.db import duck, sqlite
    from marketlens.screener import engine
    from marketlens.services import snapshot

    duck.cursor().execute("CREATE TABLE screener_snapshot AS SELECT 'INE002A01018' AS isin, 'RELIANCE' AS symbol, 21.0 AS pe, 'equity' AS instrument")
    snapshot.ensure()
    cols = {r["column_name"] for r in duck.rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'screener_snapshot'")}
    assert {"promoter_holding", "composite_score", "piotroski", "pledged_pct", "industry"} <= cols
    assert sqlite.get_setting("snapshot_dirty") is True                      # the real figures come with the queued rebuild
    assert duck.scalar("SELECT promoter_holding FROM screener_snapshot") is None       # empty until then, never zero
    assert engine.run("Promoter holding > 50 OR P/E > 20")["total"] == 1


def test_compare_side_by_side(loaded):
    from marketlens.services import snapshot

    snapshot.rebuild()
    out = loaded.get("/api/compare?ids=RELIANCE,HDFCBANK,RELIANCE", headers=H).json()
    assert [c["symbol"] for c in out["companies"]] == ["RELIANCE", "HDFCBANK"]              # duplicates collapse
    rows = {r["key"]: r for g in out["groups"] for r in g["rows"]}
    assert rows["promoter_holding"]["values"] == [pytest.approx(50.44), None]              # not loaded for the bank: missing, not zero
    assert rows["roce"]["values"][1] is None and rows["gnpa_pct"]["values"] == [None, pytest.approx(1.42)]
    assert rows["price"]["values"] == [1290.0, 905.0] and rows["price"]["best"] is None    # a price is not "better"
    assert rows["red_flags"]["higher_is_better"] is False                                  # fewer red flags is the better side
    flags = rows["red_flags"]["values"]
    if None not in flags and flags[0] != flags[1]:
        assert rows["red_flags"]["best"] == flags.index(min(flags))
    assert rows["from_52w_high"]["best"] is None
    assert any("mixes lenders" in n for n in out["notes"])
    assert out["prices"]["series"][0]["values"][0] == 100.0 and len(out["prices"]["t"]) >= 5
    assert loaded.get("/api/compare?ids=NOSUCHCO", headers=H).status_code == 404
    assert loaded.get("/api/compare", headers=H).json()["companies"] == []


def test_revision_log_is_readable_once_a_figure_has_been_restated(loaded, fixtures):
    """The revisions list holds exact decimals; it must still come back as plain numbers."""
    from marketlens.ingest import filings

    name = "INDAS_104633_1106029_22042024074028.xml"
    data = (fixtures / "nse" / "xbrl" / name).read_bytes().replace(b">121280000000.00<", b">121290000000.00<")
    filings.store_results_file(RIL, "RELIANCE", "INDAS_restated.xml", data, datetime(2024, 5, 2, 10, 0))
    out = loaded.get("/api/data/revisions", headers=H)
    assert out.status_code == 200
    row = next(r for r in out.json()["fundamentals"] if r["line_item"] == "other_income" and r["period_type"] == "A")
    assert (row["old_value"], row["new_value"], row["symbol"]) == (12128.0, 12129.0, "RELIANCE")
