"""The four-point checklist: each rule by hand, then the service over a small made-up market."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketlens.calc import checklist as C


def test_rules_by_hand():
    assert C.trend(110, 100) == {"passed": True, "value": pytest.approx(10), "reason": None}
    assert C.trend(100, 100)["passed"] is False and C.trend(110, None)["passed"] is None
    assert C.volume(150, 100)["value"] == 1.5 and C.volume(150, 100)["passed"] is True
    assert C.volume(150, 100, 2.0)["passed"] is False and C.volume(100, 100)["passed"] is False
    assert C.volume(100, 0)["passed"] is None and C.volume(float("nan"), 5)["passed"] is None
    # Stock +20%, index +5%: +15 points
    r = C.strength(120, 100, 105, 100, 55)
    assert r["value"] == pytest.approx(15) and r["passed"] is True
    assert C.strength(90, 100, 95, 100, 55)["passed"] is False               # fell more than the index
    assert C.strength(95, 100, 90, 100, 55)["passed"] is True                # fell less than the index
    assert C.strength(120, None, 105, 100, 55)["passed"] is None and C.strength(120, 0, 105, 100, 55)["passed"] is None
    assert C.industry(2, 1.0)["passed"] is True and C.industry(2, -1.0)["passed"] is False and C.industry(3, 9.0)["passed"] is False
    assert C.industry(None, 5.0)["passed"] is None and C.industry(2, None)["passed"] is None


def test_unknown_is_neither_passed_nor_failed():
    t = {"passed": True}
    assert C.tally({"trend": t, "volume": {"passed": None}, "industry": {"passed": False}, "strength": t}) == {"passed": 2, "known": 3}


@pytest.fixture()
def market(fresh_db):
    from marketlens.db import duck

    days = pd.bdate_range(end="2026-12-24", periods=300)
    cur, bars, snap = duck.cursor(), [], []
    # three rising stocks with rising volume in one industry, three falling ones, and a recent listing with no industry
    for k in range(7):
        isin, up, new = f"INE{k:09d}", k < 3, k == 6
        g = 0.002 if up else -0.002
        ind = None if new else ("Up" if up else "Down")
        cur.execute("INSERT INTO securities (isin, nse_symbol, name, industry, sub_industry, instrument) VALUES (?, ?, ?, ?, ?, 'equity')",
                    [isin, f"S{k}", f"Stock {k}", ind, ind and ind + " ind"])
        n = 30 if new else 300
        closes = 100 * (1 + g) ** np.arange(n)
        vols = np.full(n, 1000)
        vols[-10:] = 1500 if up else 800
        bars += [(isin, "NSE", d.date(), "EQ", float(c), int(v), 2e7 if k else 1e5) for d, c, v in zip(days[-n:], closes, vols, strict=True)]
        if ind:
            snap.append((isin, f"S{k}", f"Stock {k}", ind, "equity", float(closes[-1]), 1000.0))
    cur.register("f", pd.DataFrame(bars, columns=["isin", "exchange", "date", "series", "close", "volume", "turnover"]))
    cur.execute("INSERT INTO price_bars (isin, exchange, date, series, close, volume, turnover) SELECT * FROM f")
    for name in ("Nifty 50", "Nifty 500"):
        cur.register("x", pd.DataFrame({"n": name, "d": [d.date() for d in days], "c": 1000.0}))
        cur.execute("INSERT INTO index_bars (index_name, date, close) SELECT * FROM x")
    cur.register("s", pd.DataFrame(snap, columns=["isin", "symbol", "name", "nse_industry", "instrument", "price", "market_cap"]))
    cur.execute("CREATE TABLE screener_snapshot AS SELECT * FROM s")
    cur.execute("CREATE TABLE snapshot_meta AS SELECT DATE '2026-12-24' AS as_of, now() AS built_at, 6 AS \"rows\"")
    return days


def test_service(market):
    from marketlens.services import checklist

    r = checklist.table()
    rows = {x["symbol"]: x for x in r["rows"]}
    assert r["as_of"] == "2026-12-24" and len(rows) == 7
    assert (rows["S1"]["passed"], rows["S1"]["known"]) == (4, 4) and (rows["S4"]["passed"], rows["S4"]["known"]) == (0, 4)
    assert rows["S1"]["checks"]["strength"]["value"] == pytest.approx((1.002 ** 55 - 1) * 100)
    assert rows["S1"]["checks"]["volume"]["value"] == pytest.approx(1.5)
    assert rows["S1"]["group"]["name"] == "Up ind" and rows["S1"]["group"]["stage"] == 2
    assert (rows["S6"]["passed"], rows["S6"]["known"]) == (0, 0)                  # 30 sessions, no industry: nothing can be said
    assert rows["S0"]["liquid"] is False and rows["S1"]["liquid"] is True
    assert [x["symbol"] for x in checklist.table(watchlist_isins={"INE000000004"})["rows"]] == ["S4"]
    assert checklist.table(min_volume=2.0)["rows"][0]["passed"] == 3
    assert checklist.table(watchlist_isins=set())["available"] is False
    with pytest.raises(ValueError):
        checklist.table(window=60)


def test_route(market):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    h = {"X-ML-Token": "t"}
    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as client:
        ask = "/api/technicals/checklist?benchmark=Nifty+500&min_volume=1.5&window="
        r = client.get(ask + "123", headers=h)
        assert r.status_code == 200 and r.json()["params"]["window"] == 123 and r.json()["params"]["benchmark"] == "Nifty 500"
        assert client.get(ask + "60", headers=h).status_code == 400
        assert client.get(ask + "55&watchlist=99", headers=h).status_code == 404
        assert client.get(ask + "55").status_code == 401


def test_status_gives_nse_its_own_date(market):
    """BSE's file can arrive first; the refresh button must not call that an update for NSE stocks."""
    from marketlens.api.routes import meta_status
    from marketlens.db import duck

    duck.cursor().execute("INSERT INTO price_bars (isin, exchange, date, series, close) VALUES ('INE000000001', 'BSE', '2026-12-28', 'A', 100)")
    m = meta_status()
    assert (m["as_of"], m["nse_as_of"]) == ("2026-12-28", "2026-12-24")


def test_a_demerger_blanks_the_checks_it_spoils(market, monkeypatch):
    from marketlens.services import checklist

    def on(back: int) -> dict:
        monkeypatch.setattr(checklist.pead_service, "price_breaks", lambda *_: {"INE000000001": [{"date": market[-back].date()}]})
        return next(x for x in checklist.table()["rows"] if x["symbol"] == "S1")["checks"]

    recent = on(55)                                    # its move is the first inside the 55-session return
    assert recent["trend"]["passed"] is None and recent["strength"]["passed"] is None and recent["volume"]["passed"] is True
    assert "demerger" in recent["strength"]["reason"]
    older = on(56)
    assert older["strength"]["passed"] is True and older["trend"]["passed"] is None
    assert on(200)["trend"]["passed"] is True                                    # all 200 closes are after it


def test_no_prices(fresh_db):
    from marketlens.services import checklist

    assert checklist.table()["available"] is False
