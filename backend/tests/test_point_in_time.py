"""Screens as of a past date: nothing published after that date may be used (no look-ahead)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import pytest

A, B = "INE000A01011", "INE000B01011"
AS_OF = date(2022, 1, 14)
SPLIT = date(2022, 2, 1)              # A splits 1:2 after the screening date


def _sessions(n: int = 380) -> list[date]:      # 2 Nov 2020 to April 2022
    out, d = [], date(2020, 11, 2)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


@pytest.fixture()
def market(fresh_db):
    from marketlens.db import duck
    from marketlens.ingest import store

    cur = duck.cursor()
    cur.execute(f"INSERT INTO securities (isin, nse_symbol, name, status, instrument, financial_kind) VALUES "
                f"('{A}', 'AAA', 'Alpha Ltd', 'active', 'equity', 'general'), ('{B}', 'BBB', 'Beta Ltd', 'active', 'equity', 'general')")
    cal = _sessions()
    bars = []
    for isin, base in ((A, 400.0), (B, 100.0)):
        for i, d in enumerate(cal):
            close = base + i * 0.5
            if isin == A and d >= SPLIT:
                close = close / 2                                      # the exchange quotes the new shares after the split
            bars.append({"isin": isin, "exchange": "NSE", "date": d, "symbol": "AAA" if isin == A else "BBB", "series": "EQ",
                         "open": close, "high": close + 1, "low": close - 1, "close": close, "last": close, "prev_close": None,
                         "volume": 100_000, "turnover": close * 100_000, "trades": 100, "deliv_qty": 50_000, "deliv_pct": 50.0,
                         "source": "test", "retrieved_at": datetime(2026, 1, 1), "status": "reported"})
    df = pd.DataFrame(bars)
    cur.register("b", df)
    cur.execute("INSERT INTO price_bars BY NAME SELECT * FROM b")
    cur.unregister("b")
    cur.execute("INSERT INTO adjustment_factors VALUES (?, ?, 0.5, 0.5)", [A, SPLIT])

    def facts(isin: str, end: date, filed: datetime, pat: float, revenue: float, shares: float) -> list[dict]:
        return [{"isin": isin, "basis": "C", "period_type": "Q", "period_end": end, "line_item": k, "value": v, "unit": "INR_CR",
                 "months": 3, "source": "nse_xbrl", "source_ref": "test", "filed_at": filed, "filed_at_basis": "exchange",
                 "status": "reported", "fiscal_year": 2022, "fiscal_quarter": None}
                for k, v in (("pat", pat), ("revenue", revenue), ("shares_outstanding", shares))]

    rows = []
    for k, (end, filed) in enumerate(((date(2021, 3, 31), datetime(2021, 5, 1, 18)), (date(2021, 6, 30), datetime(2021, 7, 25, 18)),
                                      (date(2021, 9, 30), datetime(2021, 10, 25, 18)))):
        rows += facts(A, end, filed, 100.0 + k, 1000.0, 1e8)
    # Q3 ends 31 Dec 2021 but is filed on 20 Jan 2022, after the screening date: a past-date screen must not see it.
    rows += facts(A, date(2021, 12, 31), datetime(2022, 1, 20, 18), 900.0, 1000.0, 1e8)
    store.upsert_facts(pd.DataFrame(rows))
    # Shareholding filed after the date is not used either.
    cur.execute("INSERT INTO shareholding (isin, period_end, category, source, pct, filed_at) VALUES "
                f"('{A}', '2021-09-30', 'promoter', 'nse_shp_xbrl', 55.0, '2021-10-18 10:00:00'), "
                f"('{A}', '2021-12-31', 'promoter', 'nse_shp_xbrl', 40.0, '2022-01-19 10:00:00')")
    return cal


def test_a_past_date_uses_only_what_was_public_then(market):
    from marketlens.db import duck
    from marketlens.services import snapshot, snapshot_pit

    snapshot.rebuild()
    live = duck.one("SELECT price, pat, promoter_holding, latest_quarter FROM screener_snapshot WHERE symbol = 'AAA'")
    assert live["latest_quarter"] == date(2021, 12, 31) and live["promoter_holding"] == pytest.approx(40.0)
    info = snapshot_pit.ensure(AS_OF)
    assert info is not None and info["as_of"] == AS_OF.isoformat() and info["table"] == "snap_pit_20220114"
    row = duck.one(f"SELECT price, pat, promoter_holding, latest_quarter, market_cap, volume FROM {info['table']} WHERE symbol = 'AAA'")
    # The Dec quarter (filed 20 Jan) and the Dec shareholding (filed 19 Jan) were not public on 14 Jan.
    assert row["latest_quarter"] == date(2021, 9, 30) and row["promoter_holding"] == pytest.approx(55.0)
    # Live: four quarters make a TTM of 100 + 101 + 102 + 900. On 14 Jan only three were public: no TTM (null, never 0).
    assert live["pat"] == pytest.approx(1203.0) and row["pat"] is None
    # The price is the one quoted that day, on that day's share basis: the later split is not applied.
    raw = duck.scalar("SELECT close FROM price_bars WHERE isin = ? AND date = ?", [A, AS_OF])
    assert row["price"] == pytest.approx(raw) and live["price"] < raw
    assert row["market_cap"] == pytest.approx(raw * 1e8 / 1e7)                   # shares before the split, price before the split
    assert row["volume"] == pytest.approx(100_000)
    # Asking again does not rebuild; a later data load does.
    again = snapshot_pit.ensure(AS_OF)
    assert again is not None and again["built_at"] == info["built_at"]
    assert snapshot_pit.ensure(market[-1]) is None                              # today's date: the live table is used


def test_screen_route_as_of_and_its_errors(market):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app
    from marketlens.services import snapshot

    snapshot.rebuild()
    with TestClient(create_app("tok", schedule=False), base_url="http://127.0.0.1") as client:
        h = {"X-ML-Token": "tok"}
        body = {"query": "Price > 0", "columns": ["price", "promoter_holding"]}
        live = client.post("/api/screener/run", headers=h, json=body).json()
        assert live["point_in_time"] is None and live["total"] == 2
        past = client.post("/api/screener/run", headers=h, json={**body, "as_of": AS_OF.isoformat()}).json()
        assert past["as_of"] == AS_OF.isoformat() and past["point_in_time"]["requested"] == AS_OF.isoformat()
        a = next(r for r in past["rows"] if r["symbol"] == "AAA")
        assert a["promoter_holding"] == pytest.approx(55.0)
        assert past["coverage"] == [{"key": "price", "name": "Current Price", "with_value": 2, "of": 2}]
        assert any("filing time" in n for n in past["point_in_time"]["notes"])
        bad = client.post("/api/screener/run", headers=h, json={**body, "as_of": "14/01/2022"})
        assert bad.status_code == 422 and "2022-03-31" in bad.json()["detail"]["message"]
        early = client.post("/api/screener/run", headers=h, json={**body, "as_of": "2001-01-01"})
        assert early.status_code == 422 and "Prices start on" in early.json()["detail"]["message"]
        typo = client.post("/api/screener/run", headers=h, json={"query": "Prise > 0", "as_of": AS_OF.isoformat()})
        assert typo.status_code == 422                                           # a typo answers before anything is built
        x = client.post("/api/screener/export?format=xlsx", headers=h, json={**body, "as_of": AS_OF.isoformat()})
        assert x.status_code == 200 and x.content[:2] == b"PK"


def test_red_flag_events_stop_at_the_date(fresh_db):
    from marketlens.db import duck
    from marketlens.services import scores

    duck.cursor().execute(
        "INSERT INTO announcements (id, isin, symbol, subject, text, category, broadcast_at) VALUES "
        f"('n1', '{A}', 'AAA', 'Resignation of statutory auditor', '', 'auditor', '2022-03-01 10:00:00')")
    assert A in scores.EventContext.load().with_announcements
    assert A not in scores.EventContext.load(as_of=AS_OF).auditor              # published after the date
    assert A not in scores.EventContext.load(as_of=AS_OF).with_announcements
    assert A in scores.EventContext.load(as_of=date(2022, 3, 2)).auditor
    assert scores.EventContext.load(as_of=AS_OF).surveillance is None          # not checked for past dates
