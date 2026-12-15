"""Market Mood built from stored data, the alert engine's firing rules, notifications and the Phase 4 routes."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest


def _sessions(n: int, end: date = date(2026, 12, 15)) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


@pytest.fixture()
def market(fresh_db):
    """400 sessions: Nifty rising, VIX ending at its highest, FII futures and Nifty option open interest."""
    from marketlens.db import duck

    days = _sessions(400)
    cur = duck.cursor()
    now = duck.now()
    rows = []
    for i, d in enumerate(days):
        rows.append(("Nifty 50", d, 100 + i * 0.5, "nse", now))
        rows.append(("India VIX", d, 12 + (i % 7) * 0.1 + (8 if i == len(days) - 1 else 0), "nse", now))
    cur.executemany("INSERT INTO index_bars (index_name, date, close, source, retrieved_at) VALUES (?, ?, ?, ?, ?)", rows)
    cur.executemany("INSERT INTO participant_oi (date, participant, fut_idx_long, fut_idx_short, source, retrieved_at) VALUES (?, 'FII', ?, ?, 't', ?)",
                    [(d, 40000 + (i % 11) * 1000, 100000, now) for i, d in enumerate(days)])
    cur.executemany("INSERT INTO option_oi_daily (date, underlying, call_oi, put_oi, source, retrieved_at) VALUES (?, 'NIFTY', ?, ?, 't', ?)",
                    [(d, 1000.0, 800.0 + (i % 13) * 20, now) for i, d in enumerate(days)])
    return days


def test_mood_from_four_readings(market):
    from marketlens.db import duck
    from marketlens.services import pulse

    stats = pulse.build()
    assert stats["scored_days"] > 0
    last = duck.one("SELECT * FROM mood_daily ORDER BY date DESC LIMIT 1")
    assert last["date"] == market[-1] and last["readings"] == 4
    assert set(last["missing"].split(",")) == {"breadth_50dma", "net_highs", "nifty_vs_gold"}
    subs = {r["reading"]: r["score"] for r in duck.rows("SELECT reading, score FROM mood_readings WHERE date = ?", [market[-1]])}
    # The last VIX is the highest of its 250 sessions: rank 249.5 / 250 -> 99.8, inverted -> 0.2
    assert subs["vix"] == pytest.approx(0.2)
    # A steadily rising Nifty: the EMA spread settles at a constant and ties land in the middle of the window
    assert last["score"] == pytest.approx(sum(v for k, v in subs.items() if v is not None) / 4)
    m = pulse.mood(60)
    assert m["score"] == pytest.approx(last["score"]) and m["used"] == 4
    assert "3 of 7 readings left out" in m["note"]
    missing = {r["key"]: r for r in m["readings"] if not r["used"]}
    assert missing["nifty_vs_gold"]["state"] == "missing" and missing["nifty_vs_gold"]["reason"]
    assert len(m["history"]) == 60


def test_mood_needs_history(fresh_db):
    from marketlens.services import pulse

    pulse.build()
    m = pulse.mood()
    assert m["score"] is None and "at least four" in m["note"] and len(m["missing"]) == 7


@pytest.fixture()
def world(fresh_db):
    from marketlens.db import duck, sqlite

    cur = duck.cursor()
    cur.execute("INSERT INTO securities (isin, nse_symbol, name, instrument, status) VALUES "
                "('INE000A01011', 'AAA', 'Alpha Ltd', 'equity', 'active'), ('INE000B01011', 'BBB', 'Beta Ltd', 'equity', 'active')")
    cur.execute("""CREATE TABLE screener_snapshot (isin VARCHAR, symbol VARCHAR, name VARCHAR, instrument VARCHAR, last_trade_date DATE,
                   latest_quarter DATE, basis VARCHAR, fund_source VARCHAR, price DOUBLE, change_pct DOUBLE, rsi DOUBLE, volume_ratio DOUBLE,
                   delivery_pct DOUBLE, delivery_1m DOUBLE, sales_growth_qtr_yoy DOUBLE, profit_growth_qtr_yoy DOUBLE)""")
    cur.execute("INSERT INTO screener_snapshot VALUES ('INE000A01011', 'AAA', 'Alpha Ltd', 'equity', '2026-12-15', '2026-09-30', 'C', 'nse_xbrl', "
                "1100, 6.0, 72, 3.5, 70, 40, 30, 10), ('INE000B01011', 'BBB', 'Beta Ltd', 'equity', '2026-12-15', '2026-09-30', 'C', 'nse_xbrl', "
                "500, -1.0, 40, 1.0, 30, 35, 5, 5)")
    wid = sqlite.execute("INSERT INTO watchlists (name, created_at) VALUES ('Core', ?)", (sqlite.utcnow(),))
    for i, isin in enumerate(("INE000A01011", "INE000B01011")):
        sqlite.execute("INSERT INTO watchlist_items (watchlist_id, isin, position, added_at) VALUES (?, ?, ?, ?)", (wid, isin, i, sqlite.utcnow()))
    return wid


def _snap(**changes):
    from marketlens.db import duck

    sets = ", ".join(f"{k} = ?" for k in changes)
    duck.cursor().execute(f"UPDATE screener_snapshot SET {sets} WHERE isin = 'INE000A01011'", list(changes.values()))


def test_level_rule_fires_when_it_becomes_true(world):
    from marketlens.services import alerts

    a = alerts.create({"kind": "price_cross", "scope": "stock", "target": "AAA", "params": {"direction": "above", "level": 1000}})
    assert a["target"] == "INE000A01011" and "AAA" in a["summary"]
    assert alerts.evaluate_all()["fired"] == 1               # already true when created: says so once
    assert alerts.evaluate_all()["fired"] == 0               # still true: silent
    _snap(price=950.0, last_trade_date=date(2026, 12, 16))
    assert alerts.evaluate_all()["fired"] == 0               # false: re-armed
    _snap(price=1010.0, last_trade_date=date(2026, 12, 17))
    assert alerts.evaluate_all()["fired"] == 1               # true again: fires again
    ev = alerts.events()["events"]
    assert ev[0]["evidence"]["close"] == 1010.0 and ev[0]["evidence"]["level"] == 1000.0 and ev[0]["link"] == "/company/INE000A01011"


def test_daily_and_period_rules(world):
    from marketlens.services import alerts

    alerts.create({"kind": "day_move", "scope": "watchlist", "target": world, "params": {"direction": "up", "pct": 5}})
    alerts.create({"kind": "volume_spike", "scope": "watchlist", "target": world, "params": {"ratio": 3}})
    g = alerts.create({"kind": "sales_growth", "scope": "watchlist", "target": world, "params": {"direction": "above", "pct": 20}})
    first = alerts.evaluate_all()
    assert first["fired"] == 2                               # AAA rose 6% on 3.5x volume; sales growth only arms
    assert alerts.evaluate_all()["fired"] == 0               # same session: not again
    _snap(latest_quarter=date(2026, 12, 31), sales_growth_qtr_yoy=25.0)
    assert alerts.evaluate_all(only=g["id"])["fired"] == 1   # a new quarter that qualifies
    assert alerts.evaluate_all(only=g["id"])["fired"] == 0


def test_item_rule_only_counts_items_after_creation(world):
    from marketlens.db import duck
    from marketlens.services import alerts

    a = alerts.create({"kind": "announcement", "scope": "watchlist", "target": world, "params": {"category": "any"}})
    created_ist = datetime.fromisoformat(a["created_at"]).replace(tzinfo=None) + timedelta(hours=5, minutes=30)
    duck.cursor().executemany("INSERT INTO announcements (id, isin, symbol, subject, category, broadcast_at) VALUES (?, ?, 'AAA', ?, 'orders', ?)",
                              [("nse:1", "INE000A01011", "Old order", created_ist - timedelta(days=1)),
                               ("nse:2", "INE000A01011", "New order", created_ist + timedelta(minutes=5))])
    assert alerts.evaluate_all()["fired"] == 1
    assert alerts.events()["events"][0]["title"] == "AAA: New order"
    assert alerts.evaluate_all()["fired"] == 0


def test_validation_and_notifications(world):
    from marketlens.db import sqlite
    from marketlens.services import alerts

    for bad, msg in (({"kind": "nope"}, "Choose what"), ({"kind": "rsi", "scope": "market"}, "can watch"),
                     ({"kind": "price_cross", "scope": "stock", "target": "ZZZ", "params": {"level": 1}}, "Choose a stock"),
                     ({"kind": "rsi", "scope": "stock", "target": "AAA", "params": {"level": 150}}, "at most 99")):
        with pytest.raises(ValueError, match=msg):
            alerts.create(bad)
    a = alerts.create({"kind": "rsi", "scope": "watchlist", "target": world, "params": {"direction": "above", "level": 70}})
    sqlite.set_setting("alert_notifications", False)
    quiet = alerts.create({"kind": "day_move", "scope": "watchlist", "target": world, "params": {"direction": "up", "pct": 5}})
    sqlite.set_setting("alert_notifications", True)
    alerts.evaluate_all(only=a["id"])
    pending = alerts.pending_notifications()
    assert len(pending) == 1 and pending[0]["title"].startswith("AAA RSI 72")
    alerts.ack_notifications(pending[0]["ids"])
    assert alerts.pending_notifications() == []
    sqlite.set_setting("alert_notifications", False)
    alerts.evaluate_all(only=quiet["id"])
    assert alerts.pending_notifications() == []              # fired, shown in the app, not notified
    assert alerts.events()["unread"] == 2
    assert alerts.mark_read() == 0


def test_phase4_routes(world, fixtures):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    h = {"X-ML-Token": "t"}
    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as c:
        rules = c.get("/api/alerts/rules", headers=h).json()
        assert len(rules["rules"]) >= 20 and "Market" in rules["groups"]
        bad = c.post("/api/alerts", headers=h, json={"kind": "price_cross", "scope": "stock", "target": "AAA", "params": {}})
        assert bad.status_code == 422 and "number" in bad.json()["detail"]
        # Creating an alert checks it in the background; this one stays in the app (no notification) so the queue below is only the test.
        ok = c.post("/api/alerts", headers=h, json={"kind": "price_cross", "scope": "stock", "target": "AAA", "notify": False,
                                                    "params": {"direction": "above", "level": 10}})
        assert ok.status_code == 200
        assert c.post("/api/alerts/test-notification", headers=h).json()["queued"] is True
        mb = c.get("/api/native/menubar", headers=h).json()
        assert mb["notifications"] and mb["notifications"][0]["title"] == "Market Lens test notification"
        ids = [i for n in mb["notifications"] for i in n["ids"]]
        assert c.post("/api/native/notifications/ack", headers=h, json={"ids": ids}).json()["acknowledged"] == len(ids)
        assert c.get("/api/native/menubar", headers=h).json()["notifications"] == []
        ws = c.post("/api/workspaces", headers=h, json={"name": "Morning", "layout": [{"id": "a", "widget": "mood", "size": "m"}]}).json()
        assert ws["layout"][0]["widget"] == "mood"
        assert c.post("/api/workspaces", headers=h, json={"name": "Morning", "layout": []}).status_code == 409
        upd = c.put(f"/api/workspaces/{ws['id']}", headers=h, json={"name": "Evening", "layout": [{"id": "b", "widget": "flows", "size": "zz"}]})
        assert upd.json()["layout"][0]["size"] == "m"
        for path in ("/api/pulse/mood", "/api/pulse/flows", "/api/pulse/breadth", "/api/pulse/delivery", "/api/pulse/surveillance",
                     "/api/pulse/deals", "/api/pulse/ipos", "/api/pulse/calendar", "/api/pulse/announcements", "/api/pulse/feeds",
                     "/api/pulse/overview", "/api/pulse/mcap", "/api/trackers", "/api/company/AAA/market"):
            r = c.get(path, headers=h)
            assert r.status_code == 200, path
        assert c.get("/api/pulse/surveillance?watchlist=999", headers=h).status_code == 404
        assert "Not fetched yet" in c.get("/api/pulse/deals", headers=h).json()["note"]
        csv = (fixtures / "nse" / "market" / "fao_participant_oi_15122026.csv").read_bytes()
        prev = c.post("/api/trackers/import/preview", headers=h, files={"file": ("x.csv", b"Date,Value\n2026-01-31,1\n2026-02-28,2\n")}).json()
        assert prev["date_column"] == "Date"
        com = c.post("/api/trackers/import/commit", headers=h, files={"file": ("x.csv", b"Date,Value\n2026-01-31,1\n2026-02-28,2\n")},
                     data={"meta": '{"name": "Test series", "date_column": "Date", "value_column": "Value", "frequency": "monthly"}'}).json()
        assert com["points"] == 2
        assert c.get(f"/api/trackers/{com['series_id']}", headers=h).json()["v"] == [1.0, 2.0]
        assert csv  # fixture present
