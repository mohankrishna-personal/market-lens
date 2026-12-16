"""Portfolio service and Phase 5 routes on a small stored market: holdings, XIRR, the benchmark, capital gains,
diagnostics, the journal, the Master Tracker, and backup and restore."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

REL, TCS, HDB = "INE002A01018", "INE467B01029", "INE040A01034"


def _weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


@pytest.fixture()
def market(fresh_db):
    """Weekday sessions from 2024 to 15 Dec 2026, Nifty flat at 20,000. RELIANCE 2,500 until its 1:1 bonus
    (ex 28 Oct 2024), 1,250 after, 1,300 on the last day; TCS 4,000, 4,400 on the last day. A Rs 10 dividend
    on RELIANCE (ex 19 Aug 2024)."""
    from marketlens.db import duck

    days = _weekdays(date(2024, 1, 1), date(2026, 12, 15))
    cur = duck.cursor()
    now = duck.now()
    cur.executemany("INSERT INTO securities (isin, nse_symbol, bse_code, name, instrument, status, industry) VALUES (?, ?, ?, ?, 'equity', 'active', ?)",
                    [(REL, "RELIANCE", "500325", "Reliance Industries Ltd", "Oil Gas"), (TCS, "TCS", "532540", "Tata Consultancy Services Ltd", "IT"),
                     (HDB, "HDFCBANK", "500180", "HDFC Bank Ltd", "Banks")])
    cur.executemany("INSERT INTO index_bars (index_name, date, close, pe, source, retrieved_at) VALUES (?, ?, 20000, 22.5, 'nse', ?)",
                    [(n, d, now) for d in days for n in ("Nifty 50", "Nifty 500")])
    bars = []
    for d in days:
        rel = 2500.0 if d < date(2024, 10, 28) else 1250.0
        bars.append((REL, "NSE", d, "RELIANCE", "EQ", rel, rel, rel, 1300.0 if d == days[-1] else rel))
        bars.append((TCS, "NSE", d, "TCS", "EQ", 4000.0, 4000.0, 4000.0, 4400.0 if d == days[-1] else 4000.0))
        bars.append((HDB, "NSE", d, "HDFCBANK", "EQ", 1500.0, 1500.0, 1500.0, 1500.0 + (d.toordinal() % 7)))
    cur.executemany("INSERT INTO price_bars (isin, exchange, date, symbol, series, open, high, low, close, volume, source, retrieved_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1000, 'test', now())", bars)
    cur.execute("INSERT INTO corporate_actions (isin, ex_date, purpose_raw, symbol, exchange, record_date, action_type, ratio_num, ratio_den, "
                "factor, source, retrieved_at, adj_ex_date) VALUES (?, DATE '2024-10-28', 'BONUS 1:1', 'RELIANCE', 'NSE', DATE '2024-10-28', "
                "'bonus', 1, 1, 0.5, 'test', now(), DATE '2024-10-28')", [REL])
    cur.execute("INSERT INTO corporate_actions (isin, ex_date, purpose_raw, symbol, exchange, action_type, dividend_amount, source, retrieved_at) "
                "VALUES (?, DATE '2024-08-19', 'DIVIDEND - RS 10 PER SHARE', 'RELIANCE', 'NSE', 'dividend', 10, 'test', now())", [REL])
    cur.execute("INSERT INTO adjustment_factors VALUES (?, DATE '2024-10-28', 0.5, 0.5)", [REL])
    return days


@pytest.fixture()
def pf(market):
    from marketlens.services import portfolio as S

    p = S.create("Long term", benchmark="Nifty 50")
    S.add_txn(p["id"], {"isin": "RELIANCE", "kind": "buy", "trade_date": "2024-01-15", "quantity": "10", "price": "2500",
                        "charges": "20", "stt": "2.5"})
    S.add_txn(p["id"], {"isin": "TCS", "kind": "buy", "trade_date": "2024-03-01", "quantity": 4, "price": 4000})
    S.add_txn(p["id"], {"isin": REL, "kind": "sell", "trade_date": "2024-06-03", "quantity": "5", "price": "2900",
                        "charges": "15", "stt": "2.9"})
    return p


def _independent_xirr(flows):
    """Bisection on the same equation, written separately from the library, as a cross-check."""
    t0 = flows[0][0]

    def npv(r):
        return sum(v / (1 + r) ** ((d - t0).days / 365) for d, v in flows)
    lo, hi = -0.9, 5.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def test_holdings_after_bonus_sale_and_dividend(pf):
    from marketlens.services import portfolio as S

    s = S.summary(pf["id"])
    h = {x["symbol"]: x for x in s["holdings"]}
    rel, tcs = h["RELIANCE"], h["TCS"]
    # RELIANCE: 10 bought at 2,502 a share with charges; 5 sold; the 1:1 bonus doubles the 5 left to 10 (5 at nil cost).
    assert rel["qty"] == D(10) and rel["invested"] == D("12510") and rel["avg_cost"] == D("1251")
    assert rel["value"] == D(13000) and rel["unrealised"] == D(490)
    # Sold 5 at 2,900 less 15 of charges: 14,485 - 12,510 = 1,975.
    assert rel["realised"] == D(1975)
    # Dividend: 5 shares held the day before the 19 Aug 2024 ex-date x Rs 10 (estimated from the exchange's record).
    assert rel["dividends"] == D(50) and rel["dividends_estimated"] is True
    assert tcs["value"] == D(17600) and tcs["unrealised"] == D(1600)
    t = s["totals"]
    assert t["value"] == D(30600) and t["invested"] == D(28510) and t["unrealised"] == D(2090)
    assert t["realised"] == D(1975) and t["dividends"] == D(50) and t["total_pnl"] == D(4115)
    flows = [(date(2024, 1, 15), -25020.0), (date(2024, 3, 1), -16000.0), (date(2024, 6, 3), 14485.0),
             (date(2024, 8, 19), 50.0), (date(2026, 12, 15), 30600.0)]
    assert t["xirr"] == pytest.approx(_independent_xirr(flows), abs=1e-7)
    assert float(rel["weight"]) == pytest.approx(13000 / 30600 * 100)
    assert float(sum(x["contribution_pct"] for x in s["holdings"])) == pytest.approx(100.0)
    assert s["corporate_actions"][0]["kind"] == "bonus" and s["corporate_actions"][0]["held_after"] == D(10)
    # The same money in a flat Nifty is worth exactly what went in, net: 25,020 + 16,000 - 14,485 = 26,535; XIRR 0.
    assert s["benchmark"]["value"] == pytest.approx(26535.0) and s["benchmark"]["xirr"] == pytest.approx(0.0, abs=1e-9)


def test_performance_series_and_time_weighted_return(pf):
    from marketlens.services import portfolio as S

    p = S.performance(pf["id"])
    first, last = p["series"][0], p["series"][-1]
    assert first["date"] == date(2024, 1, 15) and first["value"] == pytest.approx(25000.0)
    assert last["value"] == pytest.approx(30600.0) and last["net_invested"] == pytest.approx(26535.0)
    assert last["benchmark"] == pytest.approx(26535.0)
    # Day by day: first purchase 25,000 of shares for 25,020; the sale at 2,900 (value 28,500 + 14,485 taken out, on 41,000);
    # the Rs 50 dividend on 28,500; the bonus changes nothing; the last day 30,600 on 28,500.
    expected = (25000 / 25020) * (42985 / 41000) * (28550 / 28500) * (30600 / 28500) - 1
    assert p["twr"]["total"] == pytest.approx(expected, abs=1e-12)
    assert p["twr"]["annualised"] == pytest.approx((1 + expected) ** (365 / (date(2026, 12, 15) - date(2024, 1, 15)).days) - 1)


def test_tax_view(pf):
    from marketlens.services import portfolio as S

    t = S.tax(pf["id"])
    (fy,) = t["years"]
    assert fy["fy"] == "FY2024-25"
    # Short-term: 14,500 - (15 - 2.9) - 5 x (25,020 - 2.5) / 10 = 1,979.15, sold before 23 Jul 2024: 15%.
    assert fy["taxable_short_term"] == D("1979.15") and fy["tax_before_cess"] == D("296.87") and fy["tax_estimate"] == D("308.75")
    m = fy["matches"][0]
    assert (m["symbol"], m["term"], m["gain"]) == ("RELIANCE", "short", D("1979.15"))
    origins = sorted(r["origin"] for r in t["open_lots"] if r["symbol"] == "RELIANCE")
    assert origins == ["bonus", "buy"]
    assert t["exemption"]["limit"] == D(125000) and t["confirm_rates"] is True


def test_validation_and_revisions(pf):
    from marketlens.db import sqlite
    from marketlens.services import portfolio as S

    with pytest.raises(ValueError, match="price"):
        S.add_txn(pf["id"], {"isin": "TCS", "kind": "buy", "trade_date": "2024-01-02", "quantity": "1"})
    with pytest.raises(ValueError, match="Choose a company"):
        S.add_txn(pf["id"], {"isin": "NOPE", "kind": "buy", "trade_date": "2024-01-02", "quantity": "1", "price": "1"})
    with pytest.raises(ValueError, match="future"):
        S.add_txn(pf["id"], {"isin": "TCS", "kind": "buy", "trade_date": "2099-01-02", "quantity": "1", "price": "1"})
    txn = S.transactions(pf["id"])[0]
    S.update_txn(pf["id"], txn["id"], {"note": "checked"})
    S.delete_txns(pf["id"], [txn["id"]])
    revs = sqlite.query("SELECT action FROM portfolio_txn_revisions WHERE txn_id = ? ORDER BY id", (txn["id"],))
    assert [r["action"] for r in revs] == ["edit", "delete"]


def test_unknown_cost_is_left_out_of_xirr(market):
    from marketlens.services import portfolio as S

    p = S.create("From CAS")
    S.add_txn(p["id"], {"isin": "HDFCBANK", "kind": "opening", "trade_date": "2024-02-01", "quantity": "10"})
    s = S.summary(p["id"])
    h = s["holdings"][0]
    assert h["cost_unknown"] and h["unrealised"] is None and h["value"] is not None
    assert s["totals"]["xirr"] is None and s["excluded_from_xirr"][0]["reason"] == "purchase price not recorded"
    assert s["totals"]["value_cost_unknown"] == h["value"] and s["totals"]["invested"] == 0


def test_diagnostics(pf):
    from marketlens.db import duck
    from marketlens.services import portfolio as S

    cur = duck.cursor()
    cur.execute("""CREATE TABLE screener_snapshot (isin VARCHAR, symbol VARCHAR, name VARCHAR, sector VARCHAR, nse_industry VARCHAR,
                   market_cap DOUBLE, pe DOUBLE, pat DOUBLE, earnings_yield DOUBLE, pb DOUBLE, ps DOUBLE, sales_growth_3y DOUBLE,
                   profit_growth_3y DOUBLE, red_flags DOUBLE, forensics_score DOUBLE, composite_score DOUBLE, is_financial DOUBLE)""")
    cur.execute(f"INSERT INTO screener_snapshot VALUES ('{REL}', 'RELIANCE', 'Reliance', 'Energy', 'Oil Gas', 1700000, 25, 68000, 4, 2, 2, 8, 6, 1, 70, 60, 0),"
                f"('{TCS}', 'TCS', 'TCS', 'IT', 'IT', 1500000, 30, 50000, 3.3, 12, 6, 10, 9, 0, 90, 75, 0)")
    d = S.diagnostics(pf["id"])
    assert {x["name"] for x in d["sectors"]} == {"Energy", "IT"}
    # P/E: (13,000 + 17,600) / (13,000 x 68,000 / 17,00,000 + 17,600 x 50,000 / 15,00,000) = 30,600 / (520 + 586.67)
    assert d["pe"]["pe"] == pytest.approx(30600 / (520 + 17600 * 50000 / 1500000))
    assert d["pe"]["benchmarks"]["Nifty 50"]["pe"] == pytest.approx(22.5)
    assert d["concentration"]["holdings"] == 2 and d["concentration"]["top1"] == pytest.approx(17600 / 30600 * 100)
    assert 1 <= d["diversification"]["score"] <= 100
    assert d["red_flags"]["holdings"][0]["symbol"] == "RELIANCE"


@pytest.fixture()
def client(market):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as c:
        c.headers["X-ML-Token"] = "t"
        yield c


def test_routes_portfolio_journal_tracker_backup(client, fixtures):
    r = client.post("/api/portfolios", json={"name": "Trading"})
    assert r.status_code == 200
    pid = r.json()["id"]
    assert client.post("/api/portfolios", json={"name": "Trading"}).status_code == 422
    with open(fixtures / "portfolio" / "zerodha_tradebook_sample.csv", "rb") as fh:
        prev = client.post("/api/portfolio-import/preview", files={"file": ("tradebook.csv", fh, "text/csv")}).json()
    assert prev["kind"] == "zerodha" and prev["rows_total"] == 4
    res = client.post("/api/portfolio-import/commit", json={"token": prev["token"], "portfolio_id": pid}).json()
    assert res["added"] == 4
    s = client.get(f"/api/portfolios/{pid}/summary").json()
    assert {h["symbol"] for h in s["holdings"]} == {"RELIANCE", "TCS"}
    assert client.get(f"/api/portfolios/{pid}/tax").status_code == 200
    assert client.get(f"/api/portfolios/{pid}/performance").status_code == 200
    x = client.get(f"/api/portfolios/{pid}/export.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    imports = client.get(f"/api/portfolios/{pid}/imports").json()["imports"]
    rejects = client.get(f"/api/portfolios/{pid}/imports/{imports[0]['id']}/rejects").json()["rejects"]
    assert len(rejects) == 2
    # Journal
    e = client.post("/api/journal", json={"symbol": "TCS", "setup": "Breakout", "entry_date": "2024-03-01", "entry_price": 4000,
                                          "stop": 3800, "target": 4600, "quantity": 4}).json()
    assert e["isin"] == TCS and e["reward_risk"] == pytest.approx(3.0) and e["risk_amount"] == pytest.approx(800)
    closed = client.patch(f"/api/journal/{e['id']}", json={"status": "closed", "exit_date": "2024-05-02", "exit_price": 4400,
                                                           "review": "Followed the plan"}).json()
    assert closed["r_multiple"] == pytest.approx(2.0) and closed["pnl"] == pytest.approx(1600) and closed["days_held"] == 62
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    assert client.post(f"/api/journal/{e['id']}/screenshot", files={"file": ("a.png", png, "image/png")}).status_code == 200
    assert client.get(f"/api/journal/{e['id']}/screenshot").content == png
    assert client.post(f"/api/journal/{e['id']}/screenshot", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 422
    stats = client.get("/api/journal").json()["stats"]
    assert stats["closed"] == 1 and stats["win_rate"] == 1.0 and stats["avg_r"] == pytest.approx(2.0)
    # Master Tracker
    assert client.post("/api/master-tracker", json={"isin": "RELIANCE", "note": "Retail and Jio"}).json()["added"] == 1
    client.patch(f"/api/master-tracker/{REL}", json={"conviction": 4})
    t = client.get("/api/master-tracker").json()
    row = t["rows"][0]
    assert row["symbol"] == "RELIANCE" and row["conviction"] == 4 and row["note"] == "Retail and Jio" and row["held_in"] == ["Trading"]
    assert client.patch(f"/api/master-tracker/{REL}", json={"conviction": 9}).status_code == 422
    # Backup, change things, restore: everything comes back, and a safety copy of the changed state is kept.
    b = client.get("/api/backup")
    assert b.status_code == 200 and b.headers["content-type"] == "application/zip"
    data = b.content
    client.delete(f"/api/portfolios/{pid}")
    client.delete(f"/api/journal/{e['id']}")
    client.delete(f"/api/master-tracker/{REL}")
    assert client.get("/api/portfolios").json()["portfolios"] == []
    info = client.post("/api/backup/inspect", files={"file": ("b.zip", data, "application/zip")}).json()
    assert info["counts"]["portfolios"] == 1 and info["counts"]["journal_entries"] == 1 and info["counts"]["journal_screenshots"] == 1
    assert client.post("/api/backup/restore", files={"file": ("b.zip", data, "application/zip")}, data={"confirm": "no"}).status_code == 422
    done = client.post("/api/backup/restore", files={"file": ("b.zip", data, "application/zip")}, data={"confirm": "replace"}).json()
    assert done["restored"] and done["counts"]["portfolio_txns"] == 4
    assert [p["name"] for p in client.get("/api/portfolios").json()["portfolios"]] == ["Trading"]
    assert client.get(f"/api/journal/{e['id']}/screenshot").content == png
    assert client.get("/api/master-tracker").json()["rows"][0]["note"] == "Retail and Jio"
    assert client.get("/api/backup/safety").json()["backups"]
    bad = client.post("/api/backup/inspect", files={"file": ("x.zip", b"not a zip", "application/zip")})
    assert bad.status_code == 422 and "not a Market Lens backup" in bad.json()["detail"]


def test_tax_rules_settings(client):
    rules = client.get("/api/portfolio/tax-rules").json()
    assert rules["periods"][-1]["ltcg_rate"] == 12.5 and rules["confirmed"] is False
    rules["confirmed"] = True
    assert client.put("/api/portfolio/tax-rules", json=rules).json()["confirmed"] is True
    rules["periods"][-1]["stcg_rate"] = 150
    assert client.put("/api/portfolio/tax-rules", json=rules).status_code == 422
    assert client.delete("/api/portfolio/tax-rules").json()["confirmed"] is False
