"""Fundamentals storage (S vs C, TTM, point-in-time), file import, and the API guard."""
import io
from datetime import date, datetime

import openpyxl
import pandas as pd
import pytest

ISIN = "INE000A01011"


def fact(item, value, period_end, ptype="A", basis="C", source="import:file", filed=None, status="imported", unit="INR_CR"):
    return {"isin": ISIN, "basis": basis, "period_type": ptype, "period_end": period_end, "line_item": item, "value": value,
            "unit": unit, "months": 12 if ptype == "A" else 3, "source": source, "source_ref": "test",
            "filed_at": filed, "filed_at_basis": "exchange" if filed else None, "status": status}


def seed_security(kind=None):
    from marketlens.db import duck

    duck.cursor().execute(
        "INSERT INTO securities (isin, nse_symbol, name, instrument, status, financial_kind, is_financial) "
        "VALUES (?, 'TEST', 'Test Industries Limited', 'equity', 'active', ?, ?)", [ISIN, kind, kind is not None])


def test_facts_upsert_is_idempotent_and_logs_revisions(fresh_db):
    from marketlens.db import duck
    from marketlens.ingest import store

    rows = pd.DataFrame([fact("revenue", 1000.0, date(2026, 3, 31)), fact("pat", 100.0, date(2026, 3, 31))])
    assert store.upsert_facts(rows).as_dict()["new"] == 2
    again = store.upsert_facts(rows).as_dict()
    assert again["new"] == 0 and again["changed"] == 0 and again["unchanged"] == 2
    rows.loc[1, "value"] = 110.0                                           # a restated profit
    assert store.upsert_facts(rows).as_dict()["changed"] == 1
    rev = duck.one("SELECT line_item, CAST(old_value AS DOUBLE) o, CAST(new_value AS DOUBLE) n FROM fundamental_revisions")
    assert rev == {"line_item": "pat", "o": 100.0, "n": 110.0}
    assert duck.scalar("SELECT unit FROM fundamentals WHERE line_item = 'pat'") == "INR_CR"
    assert duck.scalar("SELECT currency FROM fundamentals WHERE line_item = 'pat'") == "INR"


def test_consolidated_preferred_standalone_fallback_is_labelled(fresh_db):
    from marketlens.ingest import store
    from marketlens.services import fundamentals as F

    d = date(2026, 3, 31)
    store.upsert_facts(pd.DataFrame([fact("revenue", 800.0, d, basis="S"), fact("pat", 80.0, d, basis="S")]))
    only_s = F.load_company(ISIN)
    assert only_s.basis == "S" and only_s.bases_available == ["S"]         # UI shows the (S) badge
    store.upsert_facts(pd.DataFrame([fact("revenue", 1000.0, d, basis="C"), fact("pat", 100.0, d, basis="C")]))
    both = F.load_company(ISIN)
    assert both.basis == "C" and both.bases_available == ["C", "S"]
    assert both.annual[d]["revenue"] == 1000.0                              # never mixed
    assert F.load_company(ISIN, "S").annual[d]["revenue"] == 800.0


def test_higher_priority_source_wins_line_by_line(fresh_db):
    from marketlens.ingest import store
    from marketlens.services import fundamentals as F

    d = date(2026, 3, 31)
    store.upsert_facts(pd.DataFrame([fact("revenue", 990.0, d, source="yahoo", status="reported"),
                                     fact("capex", 55.0, d, source="yahoo", status="reported"),
                                     fact("revenue", 1000.0, d, source="import:screener")]))
    cf = F.load_company(ISIN)
    assert cf.annual[d] == {"revenue": 1000.0, "capex": 55.0}              # my import beats the fallback; gaps filled
    assert cf.source_label() == "import:screener, yahoo"


def test_ttm_from_quarters_and_latest_balance_sheet(fresh_db):
    from marketlens.ingest import store
    from marketlens.services import fundamentals as F

    quarters = [date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)]
    rows = [fact("revenue", v, q, "Q") for q, v in zip(quarters, (100.0, 110.0, 120.0, 130.0), strict=True)]
    rows += [fact("pat", v, q, "Q") for q, v in zip(quarters, (10.0, -5.0, 12.0, 13.0), strict=True)]
    rows += [fact("revenue", 400.0, date(2026, 3, 31)), fact("pat", 30.0, date(2026, 3, 31)),
             fact("total_assets", 900.0, date(2026, 3, 31)), fact("equity", 500.0, date(2026, 3, 31)),
             fact("total_assets", 950.0, date(2026, 9, 30), "Q"), fact("equity", 520.0, date(2026, 9, 30), "Q"),
             fact("equity", 400.0, date(2025, 9, 30), "Q"), fact("total_assets", 800.0, date(2025, 9, 30), "Q")]
    store.upsert_facts(pd.DataFrame(rows))
    cf = F.load_company(ISIN)
    pl, label, kind = cf.ttm()
    assert kind == "TTM" and label == "TTM to Sep 2026"
    assert pl["revenue"] == 460.0 and pl["pat"] == 30.0                    # flows are summed (losses included)
    assert "total_assets" not in pl                                         # balances are never summed
    bs, when = cf.latest_bs()
    assert when == date(2026, 9, 30) and bs["total_assets"] == 950.0       # latest value
    assert cf.bs_year_before(when)["equity"] == 400.0


def test_ttm_falls_back_to_latest_year_when_quarters_are_incomplete(fresh_db):
    from marketlens.ingest import store
    from marketlens.services import fundamentals as F

    store.upsert_facts(pd.DataFrame([fact("revenue", 100.0, date(2026, 6, 30), "Q"), fact("revenue", 400.0, date(2026, 3, 31)),
                                     fact("pat", 40.0, date(2026, 3, 31))]))
    pl, label, kind = F.load_company(ISIN).ttm()
    assert kind == "FY" and label == "FY to Mar 2026" and pl["revenue"] == 400.0


def test_point_in_time_uses_only_what_was_filed(fresh_db):
    from marketlens.ingest import store
    from marketlens.services import fundamentals as F

    store.upsert_facts(pd.DataFrame([
        fact("pat", 100.0, date(2025, 3, 31), filed=datetime(2025, 5, 20, 18, 30)),
        fact("pat", 150.0, date(2026, 3, 31), filed=datetime(2026, 5, 25, 19, 0)),
    ]))
    before = F.load_all(as_of=date(2026, 5, 24))[ISIN]
    assert before.annual_periods() == [date(2025, 3, 31)]                   # FY26 not public yet on 24 May
    after = F.load_all(as_of=date(2026, 5, 25))[ISIN]
    assert after.annual_periods() == [date(2025, 3, 31), date(2026, 3, 31)]
    assert F.load_all(as_of=date(2025, 1, 1)) == {}


def test_growth_helpers():
    from marketlens.services import fundamentals as F

    pts = [(date(2023, 3, 31), 100.0), (date(2024, 3, 31), 120.0), (date(2025, 3, 31), 150.0), (date(2026, 3, 31), 200.0)]
    assert F.cagr(pts, 3)[0] == pytest.approx((2.0 ** (1 / 3) - 1) * 100)
    assert F.cagr(pts, 5) == (None, "needs 6 years of annual data")
    assert F.yoy(pts)[0] == pytest.approx(33.3333, abs=1e-3)
    assert F.average([10.0, 20.0, 30.0], 3) == 20.0 and F.average([10.0, None, 30.0], 3) is None
    q = [(date(2026, 6, 30), 50.0), (date(2026, 9, 30), 60.0)]
    assert F.qoq(q)[0] == pytest.approx(20.0)


# ---------------------------------------------------------------- import

def screener_style_workbook() -> bytes:
    """A workbook in the 'Data Sheet' layout, filled with made-up figures for a made-up company."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data Sheet"
    years = [datetime(2024, 3, 31), datetime(2025, 3, 31), datetime(2026, 3, 31)]
    qtrs = [datetime(2026, 3, 31), datetime(2026, 6, 30), datetime(2026, 9, 30)]
    rows = [
        ["COMPANY NAME", "TEST INDUSTRIES LTD"], ["META"], ["Number of shares", 10.0], ["Face Value", 10], [],
        ["PROFIT & LOSS"], ["Report Date", *years],
        ["Sales", 800.0, 900.0, 1000.0], ["Raw Material Cost", 400.0, 450.0, 500.0], ["Change in Inventory", 10.0, -5.0, 20.0],
        ["Employee Cost", 100.0, 110.0, 120.0], ["Other Expenses", 150.0, 160.0, 200.0], ["Other Income", 10.0, 15.0, 20.0],
        ["Depreciation", 30.0, 35.0, 40.0], ["Interest", 20.0, 25.0, 30.0], ["Profit before tax", 120.0, 130.0, 150.0],
        ["Tax", 30.0, 32.5, 37.5], ["Net profit", 90.0, 97.5, 112.5], ["Dividend Amount", 20.0, 25.0, "n.a."], [],
        ["Quarters"], ["Report Date", *qtrs],
        ["Sales", 250.0, 260.0, 270.0], ["Expenses", 200.0, 205.0, 212.0], ["Net profit", 28.0, 30.0, 31.0],
        ["Operating Profit", 50.0, 55.0, 58.0], [],
        ["BALANCE SHEET"], ["Report Date", *years],
        ["Equity Share Capital", 100.0, 100.0, 100.0], ["Reserves", 250.0, 300.0, 400.0], ["Borrowings", 300.0, 250.0, 200.0],
        ["Other Liabilities", 100.0, 150.0, 200.0], ["Total", 750.0, 800.0, 900.0], ["Net Block", 400.0, 420.0, 450.0],
        ["Other Assets", 350.0, 380.0, 450.0], ["Total", 750.0, 800.0, 900.0], ["Receivables", 80.0, 90.0, 100.0],
        ["Inventory", 120.0, 130.0, 150.0], ["Cash & Bank", 30.0, 40.0, 50.0], ["No. of Equity Shares", 1e8, 1e8, 1e8], [],
        ["CASH FLOW:"], ["Report Date", *years],
        ["Cash from Operating Activity", 100.0, 115.0, 130.0], ["Cash from Investing Activity", -60.0, -50.0, -70.0], [],
        ["PRICE:", 50.0, 70.0, 90.0],
    ]
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_screener_style_export(fresh_db):
    from marketlens.db import duck
    from marketlens.ingest import fundamentals_import as imp
    from marketlens.services import fundamentals as F

    seed_security()
    preview = imp.preview(screener_style_workbook(), "test_industries.xlsx")
    assert preview["kind"] == "screener_export" and preview["company_name"] == "TEST INDUSTRIES LTD"
    assert preview["matches"][0]["isin"] == ISIN                              # matched by name, I can still change it
    titles = [s["title"] for s in preview["sections"]]
    assert titles == ["Profit and loss (annual)", "Quarterly results", "Balance sheet (annual)", "Cash flow (annual)"]
    mapping = {r["label"]: r["item"] for r in preview["sections"][2]["rows"]}
    assert mapping["Total liabilities"] == "total_liabilities" and mapping["Total assets"] == "total_assets"
    assert mapping["Cash & Bank"] == "cash" and mapping["No. of Equity Shares"] == "shares_outstanding"
    result = imp.commit(preview["token"], ISIN, "C")
    assert result["new"] > 60 and result["quarantined"] == 1                  # the "n.a." dividend cell is quarantined
    assert result["first_period"] == "2024-03-31" and result["last_period"] == "2026-09-30"
    cf = F.load_company(ISIN)
    fy26 = cf.annual[date(2026, 3, 31)]
    assert fy26["revenue"] == 1000.0 and fy26["pat"] == 112.5 and fy26["shares_outstanding"] == 1e8
    assert fy26["change_in_inventory"] == -20.0                               # sign flipped so expense lines add up
    from marketlens.calc.ratios import resolve
    assert resolve(fy26, "total_expenses") == 800.0 and resolve(fy26, "operating_profit") == 200.0
    assert cf.quarterly[date(2026, 9, 30)]["operating_profit"] == 58.0
    assert cf.status() == "imported" and cf.source_label() == "import:screener"
    meta = duck.one("SELECT status, source_ref, filed_at_basis, unit FROM fundamentals WHERE line_item = 'revenue' AND period_type = 'A' LIMIT 1")
    assert meta == {"status": "imported", "source_ref": "test_industries.xlsx", "filed_at_basis": "estimated_lag", "unit": "INR_CR"}
    q = duck.one("SELECT dataset, reason FROM quarantine")
    assert q == {"dataset": "fundamentals_import", "reason": "value is not a number"}
    # Importing the same file again is a no-op.
    preview2 = imp.preview(screener_style_workbook(), "test_industries.xlsx")
    again = imp.commit(preview2["token"], ISIN, "C")
    assert again["new"] == 0 and again["changed"] == 0
    assert duck.scalar("SELECT count(*) FROM quarantine") == 1


def test_import_generic_csv_with_units_and_corrected_mapping(fresh_db):
    from marketlens.ingest import fundamentals_import as imp
    from marketlens.services import fundamentals as F

    seed_security()
    csv = "Particulars,Mar 2025,Mar 2026\nRevenue from operations,\"90,000\",\"1,00,000\"\nProfit for the year,9000,(500)\nMystery line,1,2\n"
    preview = imp.preview(csv.encode(), "my_numbers.csv")
    assert preview["kind"] == "table" and preview["sections"][0]["period_type"] == "A"
    rows = {r["label"]: r["item"] for r in preview["sections"][0]["rows"]}
    assert rows == {"Revenue from operations": "revenue", "Profit for the year": "pat", "Mystery line": None}
    result = imp.commit(preview["token"], ISIN, "S", unit="lakh", overrides={"0": {"Mystery line": "other_income"}})
    assert result["unmapped"] == []
    fy26 = F.load_company(ISIN).annual[date(2026, 3, 31)]
    assert fy26["revenue"] == 1000.0                                          # 1,00,000 lakh = 1,000 crore
    assert fy26["pat"] == -5.0                                                # (500) is a loss
    assert fy26["other_income"] == 0.02
    assert F.load_company(ISIN).basis == "S"
    # The corrected mapping is remembered for the next file with the same layout.
    again = imp.preview(csv.encode(), "my_numbers.csv")
    assert {r["label"]: r["item"] for r in again["sections"][0]["rows"]}["Mystery line"] == "other_income"


@pytest.mark.parametrize("cell,expected,hint", [
    ("Mar 2024", date(2024, 3, 31), None), ("Mar-24", date(2024, 3, 31), None), ("2024-03-31", date(2024, 3, 31), None),
    ("31/03/2024", date(2024, 3, 31), None), ("FY24", date(2024, 3, 31), "A"), ("FY 2023-24", date(2024, 3, 31), "A"),
    ("Q1FY25", date(2024, 6, 30), "Q"), ("Q4 FY25", date(2025, 3, 31), "Q"), ("Jun 2024", date(2024, 6, 30), None),
    ("Feb 2024", date(2024, 2, 29), None), ("TTM", None, None), ("Particulars", None, None),
])
def test_period_header_parsing(cell, expected, hint):
    from marketlens.ingest.fundamentals_import import parse_period

    assert parse_period(cell) == (expected, hint)


def test_import_rejects_files_without_a_period_table(fresh_db):
    from marketlens.ingest import fundamentals_import as imp

    with pytest.raises(ValueError, match="period columns"):
        imp.preview(b"hello,world\n1,2\n", "junk.csv")
    with pytest.raises(ValueError, match="expired"):
        imp.commit("0" * 32, ISIN, "C")
    with pytest.raises(ValueError, match="expired"):
        imp.commit("../../etc/passwd", ISIN, "C")


# ---------------------------------------------------------------- snapshot + API

def test_snapshot_and_bank_row(fresh_db):
    """End to end on a tiny market: prices + imported fundamentals -> snapshot -> screen."""
    from marketlens.db import duck
    from marketlens.ingest import store
    from marketlens.screener import engine
    from marketlens.services import snapshot

    seed_security()
    days = pd.bdate_range("2026-11-02", periods=30)
    bars = pd.DataFrame([{"isin": ISIN, "exchange": "NSE", "date": d.date(), "symbol": "TEST", "series": "EQ", "open": 90.0,
                          "high": 91.0 + i, "low": 89.0, "close": 90.0 + i, "last": 90.0 + i, "prev_close": 89.0 + i,
                          "volume": 1000 + i, "turnover": 1e7, "trades": 10, "deliv_qty": 500, "deliv_pct": 50.0}
                         for i, d in enumerate(days)])
    store.upsert_bars(bars, "test")
    last = days[-1].date()
    duck.cursor().execute("INSERT INTO mcap_daily VALUES (?, ?, 'TEST', 1e8, 10, 119, 1.19e10, 'test', now())", [ISIN, last])
    rows = []
    for d, rev, pat, eq, debt in ((date(2025, 3, 31), 900.0, 97.5, 400.0, 250.0), (date(2026, 3, 31), 1000.0, 112.5, 500.0, 200.0)):
        rows += [fact("revenue", rev, d), fact("total_expenses", rev * 0.8, d), fact("other_income", 20.0, d),
                 fact("depreciation", 40.0, d), fact("interest", 30.0, d), fact("pbt", pat / 0.75, d), fact("tax", pat / 3, d),
                 fact("pat", pat, d), fact("equity", eq, d), fact("borrowings", debt, d), fact("total_assets", eq + debt + 200, d),
                 fact("cash", 50.0, d), fact("cfo", 130.0, d), fact("capex", 60.0, d)]
    store.upsert_facts(pd.DataFrame(rows))
    assert snapshot.rebuild() == 1
    row = duck.one("SELECT * FROM screener_snapshot")
    assert row["symbol"] == "TEST" and row["price"] == 119.0 and row["market_cap"] == pytest.approx(1190.0)
    assert row["pe"] == pytest.approx(1190 / 112.5) and row["roe"] == pytest.approx(25.0)
    assert row["debt_to_equity"] == pytest.approx(0.4) and row["sales_growth"] == pytest.approx(11.1111, abs=1e-3)
    assert row["fcf"] == pytest.approx(70.0) and row["basis"] == "C" and row["fund_status"] == "imported"
    assert row["high_52w"] is None and row["rs_rank"] is None                 # under a year of prices: blank, not guessed
    assert row["sales_growth_3y"] is None and row["dma_200"] is None
    assert row["dma_20"] == pytest.approx(sum(90.0 + i for i in range(10, 30)) / 20)
    assert row["delivery_1m"] == pytest.approx(50.0)
    res = engine.run("ROE > 20 AND Debt to equity < 0.5 AND Current Price > DMA 20")
    assert res["total"] == 1 and res["elapsed_ms"] < 1000


def test_api_requires_token_and_loopback_host(fresh_db):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    app = create_app("secret-token", None, None, schedule=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/health").json()["status"] == "ok"
        assert client.get("/health", headers={"X-ML-Token": "secret-token"}).json()["token_ok"] is True
        assert client.get("/health", headers={"X-ML-Token": "nope"}).json()["token_ok"] is False
        assert client.get("/api/meta/status").status_code == 401                       # no token
        assert client.get("/api/meta/status", headers={"X-ML-Token": "wrong"}).status_code == 401
        ok = client.get("/api/meta/status", headers={"X-ML-Token": "secret-token"})
        assert ok.status_code == 200 and ok.json()["freshness"] == "end-of-day"
        assert ok.json()["estimates_provider"] is None                                 # nothing fabricated
        assert "access-control-allow-origin" not in ok.headers                         # no CORS: other pages cannot read it
        evil = client.get("/health", headers={"Host": "evil.example.com"})
        assert evil.status_code == 403                                                 # DNS-rebinding guard
        h = {"X-ML-Token": "secret-token"}
        assert client.get("/api/company/NOSUCH", headers=h).status_code == 404
        bad = client.post("/api/screener/run", headers=h, json={"query": "ROCE > 1; DROP TABLE securities"})
        assert bad.status_code == 422 and "message" in bad.json()["detail"]
        assert client.post("/api/screener/run", headers=h, json={"query": "ROCE > 1"}).json()["total"] == 0
        wl = client.post("/api/watchlists", headers=h, json={"name": "Ideas"}).json()
        assert wl["name"] == "Ideas" and client.post("/api/watchlists", headers=h, json={"name": "Ideas"}).status_code == 409
        saved = client.post("/api/screens", headers=h, json={"name": "Quality", "query": "ROCE > 20"}).json()
        updated = client.put(f"/api/screens/{saved['id']}", headers=h, json={"name": "Quality", "query": "ROCE > 25"}).json()
        assert updated["version"] == 2
        assert len(client.get(f"/api/screens/{saved['id']}/versions", headers=h).json()["versions"]) == 2
        assert client.post("/api/custom-ratios", headers=h, json={"name": "ROE", "expression": "1"}).status_code == 409
        assert client.post("/api/custom-ratios", headers=h, json={"name": "Mcap to sales", "expression": "Market Cap / Sales"}).status_code == 200
        assert client.post("/api/screener/validate", headers=h, json={"query": "Mcap to sales < 2"}).json()["ok"] is True


def test_json_never_contains_nan_or_infinity():
    import json

    import numpy as np

    from marketlens.app import SafeJSONResponse

    body = SafeJSONResponse({"a": float("nan"), "b": [float("inf"), 1.5, np.float64("nan"), np.int64(3)], "d": date(2026, 1, 1)}).body
    assert json.loads(body) == {"a": None, "b": [None, 1.5, None, 3], "d": "2026-01-01"}
    assert b"NaN" not in body and b"Infinity" not in body


# ---------------------------------------------------------------- on-demand refresh of one company

def _yahoo_payload(pat_latest: float = 112.5, currency: str = "INR") -> dict:
    cr = 1e7
    return {
        "symbol": "TEST", "ticker": "TEST.NS", "retrieved_at": "2026-12-15T00:00:00+00:00",
        "income_a": {"2025-03-31": {"Operating Revenue": 900 * cr, "Net Income": 97.5 * cr, "Pretax Income": 130 * cr, "Tax Provision": 32.5 * cr},
                     "2026-03-31": {"Operating Revenue": 1000 * cr, "Net Income": pat_latest * cr, "Pretax Income": 150 * cr, "Tax Provision": 37.5 * cr}},
        "income_q": {}, "balance_q": {}, "cash_q": {}, "cash_a": {},
        "balance_a": {"2025-03-31": {"Stockholders Equity": 400 * cr, "Total Debt": 250 * cr, "Total Assets": 850 * cr},
                      "2026-03-31": {"Stockholders Equity": 500 * cr, "Total Debt": 200 * cr, "Total Assets": 900 * cr}},
        "info": {"sector": "Industrials", "industry": "Specialty Industrial Machinery", "financialCurrency": currency},
    }


def test_refresh_one_company_fetches_loads_and_recalculates(fresh_db, monkeypatch):
    from marketlens.db import duck
    from marketlens.ingest import jobs
    from marketlens.providers import yahoo
    from marketlens.services import company, refresh

    seed_security()
    calls = []
    queued = []
    monkeypatch.setattr(jobs.runner, "submit", lambda name, **kw: queued.append(name))

    def fake_fetch(symbol, suffix=".NS"):
        calls.append(symbol + suffix)
        return _yahoo_payload(pat_latest=112.5 if len(calls) == 1 else 120.0)

    monkeypatch.setattr(yahoo, "fetch_raw", fake_fetch)
    assert company.ratios_view(ISIN)["available"] is False                 # nothing loaded yet

    first = refresh.refresh_company(ISIN)
    assert calls == ["TEST.NS"] and first["status"] == "ok" and first["fetched"] is True
    assert first["new"] > 0 and first["latest_annual"] == "2026-03-31" and first["retrieved_at"]
    assert first["source"] == "Yahoo Finance (fallback)"
    assert queued == ["eod_update"] and first["prices_updating"] is True   # no prices loaded: fetch the latest session too
    view = company.ratios_view(ISIN)
    assert view["available"] and view["source"] == "yahoo"
    roe = next(m for g in view["groups"] for m in g["metrics"] if m["id"] == "roe")
    assert roe["v"] == pytest.approx(25.0)                                  # 112.5 / avg(500, 400)
    assert duck.scalar("SELECT sub_industry FROM securities WHERE isin = ?", [ISIN]) == "Specialty Industrial Machinery"

    again = refresh.refresh_company(ISIN)                                   # within a minute: no second request
    assert calls == ["TEST.NS"] and again["fetched"] is False and again["new"] == 0 and again["changed"] == 0

    monkeypatch.setattr(refresh, "COOLDOWN_SECONDS", 0)                     # later: the source restated a figure
    third = refresh.refresh_company(ISIN)
    assert len(calls) == 2 and third["fetched"] is True and third["changed"] == 1
    assert duck.scalar("SELECT count(*) FROM fundamental_revisions") == 1   # the old value is kept, not overwritten
    roe = next(m for g in company.ratios_view(ISIN)["groups"] for m in g["metrics"] if m["id"] == "roe")
    assert roe["v"] == pytest.approx(120 / 450 * 100)


def test_refresh_reports_problems_plainly(fresh_db, monkeypatch):
    from marketlens.ingest import jobs
    from marketlens.providers import yahoo
    from marketlens.services import refresh

    seed_security()
    monkeypatch.setattr(jobs.runner, "submit", lambda name, **kw: None)
    monkeypatch.setattr(refresh, "COOLDOWN_SECONDS", 0)
    monkeypatch.setattr(yahoo, "fetch_raw", lambda symbol, suffix=".NS": {"symbol": symbol, "info": {}})
    assert refresh.refresh_company(ISIN)["status"] == "no_data"

    monkeypatch.setattr(yahoo, "fetch_raw", lambda symbol, suffix=".NS": _yahoo_payload(currency="USD"))
    rejected = refresh.refresh_company(ISIN)
    assert rejected["status"] == "rejected" and "USD" in rejected["message"]   # not converted, not loaded

    def boom(symbol, suffix=".NS"):
        raise RuntimeError("Too Many Requests")

    monkeypatch.setattr(yahoo, "fetch_raw", boom)
    with pytest.raises(refresh.RefreshError) as err:
        refresh.refresh_company(ISIN)
    assert err.value.status == 503 and "try again" in err.value.message
    with pytest.raises(refresh.RefreshError) as err:
        refresh.refresh_company("INE999X01019")
    assert err.value.status == 404
