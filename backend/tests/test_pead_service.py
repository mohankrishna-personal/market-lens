"""The PEAD event database and backtests over a small synthetic market built inside an empty test database.

The prices and figures here are invented test inputs that exist only in this temporary database; they
check the rules (after-hours filings, announcements, point-in-time figures, a bonus between quarters,
a delisted stock, idempotent rebuilds), not any real company.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

HOLIDAY = date(2025, 3, 14)          # a weekday with no session
BONUS_EX = date(2024, 6, 14)         # 1:1 bonus for AAA: earlier prices x 0.5, earlier EPS x 0.5
DEAD_LAST = date(2025, 4, 30)        # DEAD's last traded day
BOGUS_EX = date(2024, 11, 4)         # BBB: a wrongly recorded "bonus" (debentures) with a 0.5 price factor
QUARTERS = [date(2022, 3, 31), date(2022, 6, 30), date(2022, 9, 30), date(2022, 12, 31), date(2023, 3, 31),
            date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31), date(2024, 3, 31), date(2024, 6, 30),
            date(2024, 9, 30), date(2024, 12, 31), date(2025, 3, 31)]
EPS = [10, 11, 12, 13, 11, 12, 14, 13, 13, 12, 16, 15, 18]   # as in test_pead_calc.test_sue_by_hand: SUE 5.64076


def sessions() -> list[date]:
    out, d = [], date(2024, 1, 1)
    while d <= date(2025, 7, 31):
        if d.weekday() < 5 and d != HOLIDAY:
            out.append(d)
        d += timedelta(days=1)
    return out


def _bars(isin: str, symbol: str, cal: list[date], phase: float, jump_day: date | None, last: date | None,
          factor_before: date | None = None) -> list[dict]:
    rows, prev = [], None
    for t, d in enumerate(cal):
        if last and d > last:
            break
        adj = 100 * (1.0005 ** t) * (1 + 0.02 * math.sin(t / 3 + phase))
        if jump_day and d >= jump_day:
            adj *= 1.06
        raw = adj / 0.5 if factor_before and d < factor_before else adj
        o = (prev if prev else raw) * (1.05 if d == jump_day else 1.001)
        vol = 300000 if d == jump_day else 100000
        rows.append({"isin": isin, "exchange": "NSE", "date": d, "symbol": symbol, "series": "EQ", "open": o,
                     "high": max(o, raw) * 1.01, "low": min(o, raw) * 0.99, "close": raw, "last": raw, "prev_close": prev,
                     "volume": vol, "turnover": raw * vol, "trades": 1000, "deliv_qty": vol // 2, "deliv_pct": 50.0,
                     "source": "test", "retrieved_at": datetime(2025, 8, 1), "status": "reported"})
        prev = raw
    return rows


def _fact(isin, pend, item, value, filed, basis="C"):
    return {"isin": isin, "basis": basis, "period_type": "Q", "period_end": pend, "line_item": item, "source": "nse_xbrl",
            "value": value, "unit": "INR" if item == "eps_basic" else "INR_CR", "currency": "INR", "months": 3,
            "fiscal_year": None, "fiscal_quarter": None, "source_ref": "test", "retrieved_at": datetime(2025, 8, 1),
            "filed_at": filed, "filed_at_basis": "exchange", "status": "reported"}


def _filing(isin, symbol, pend, filed):
    return {"isin": isin, "symbol": symbol, "basis": "C", "period_type": "Q", "period_start": None, "period_end": pend,
            "seq": "1", "audited": "U", "format": "general", "filed_at": filed, "xbrl_file": f"{symbol}_{pend}.xml",
            "listing": "nse_integrated", "detail_params": None, "status": "loaded", "message": None, "parser_version": 1,
            "facts": 10, "retrieved_at": datetime(2025, 8, 1), "loaded_at": datetime(2025, 8, 1)}


def _insert(cur, table: str, rows: list[dict]) -> None:
    df = pd.DataFrame(rows)
    cur.register("tmp_df", df)
    cur.execute(f"INSERT INTO {table} BY NAME SELECT * FROM tmp_df")
    cur.unregister("tmp_df")


@pytest.fixture()
def world(fresh_db):
    from marketlens.db import duck

    cur = duck.cursor()
    cal = sessions()
    cur.execute("INSERT INTO securities (isin, nse_symbol, name, status, industry, instrument) VALUES "
                "('INE000A01011', 'AAA', 'Alpha Test Ltd', 'active', 'Information Technology', 'equity'), "
                "('INE000B01011', 'BBB', 'Beta Test Ltd', 'active', NULL, 'equity'), "
                "('INE000D01011', 'DEAD', 'Delisted Test Ltd', 'inactive', NULL, 'equity')")
    d0_aaa = date(2025, 4, 24)          # AAA announces during market hours on 24 Apr
    d0_bbb = date(2025, 4, 25)          # BBB files at 18:40 on 24 Apr: Day 0 is 25 Apr
    bars = (_bars("INE000A01011", "AAA", cal, 0.0, d0_aaa, None, BONUS_EX)
            + _bars("INE000B01011", "BBB", cal, 1.0, d0_bbb, None)
            + _bars("INE000D01011", "DEAD", cal, 2.0, d0_bbb, DEAD_LAST))
    _insert(cur, "price_bars", bars)
    idx_rows = []
    for t, d in enumerate(cal):
        for name in ("Nifty 50", "Nifty 500", "Nifty IT"):
            c = 10000 * (1.0004 ** t) * (1 + 0.005 * math.sin(t / 5))
            idx_rows.append({"index_name": name, "date": d, "open": c, "high": c, "low": c, "close": c, "source": "test",
                             "retrieved_at": datetime(2025, 8, 1)})
    _insert(cur, "index_bars", idx_rows)
    cur.execute("INSERT INTO adjustment_factors VALUES ('INE000A01011', ?, 0.5, 0.5)", [BONUS_EX])
    # A bogus factor for BBB: bonus DEBENTURES read as a share bonus. Its raw prices never halved, so the
    # adjusted series doubles on the ex-date: a data break the research layer must not trust.
    cur.execute("INSERT INTO adjustment_factors VALUES ('INE000B01011', ?, 0.5, 0.5)", [BOGUS_EX])
    cur.execute("INSERT INTO corporate_actions (isin, ex_date, purpose_raw, symbol, action_type, ratio_num, ratio_den, factor) "
                "VALUES ('INE000B01011', ?, 'SCH AGMT-BONUS DEBT1:1', 'BBB', 'bonus', 1, 1, 0.5)", [BOGUS_EX])

    facts, filings = [], []
    for i, (q, e) in enumerate(zip(QUARTERS, EPS, strict=True)):
        filed = datetime.combine(q + timedelta(days=24), datetime.min.time()).replace(hour=18, minute=40)
        aaa_eps = e * 2 if filed.date() < BONUS_EX else e        # reported on the pre-bonus share base
        for isin, eps in (("INE000A01011", aaa_eps), ("INE000B01011", e), ("INE000D01011", e)):
            f = filed
            if isin == "INE000B01011" and q == date(2024, 12, 31):
                f = datetime(2025, 5, 10, 12, 0)                  # BBB's Q3 figure on file comes from a LATER revision
            facts.append(_fact(isin, q, "eps_basic", eps, f))
            facts.append(_fact(isin, q, "revenue", 1000 + 50 * i, f))
            facts.append(_fact(isin, q, "pat", 100 + 5 * i, f))
            facts.append(_fact(isin, q, "pbt", 130 + 6 * i, f))
            facts.append(_fact(isin, q, "tax", 30 + i, f))
        for isin, sym in (("INE000A01011", "AAA"), ("INE000B01011", "BBB"), ("INE000D01011", "DEAD")):
            listed = filed
            if q == date(2024, 12, 31) and sym == "AAA":
                listed = datetime(2025, 1, 25, 11, 0)            # a Saturday
            if q == date(2024, 12, 31) and sym == "DEAD":
                listed = datetime(2025, 3, 14, 10, 0)            # the holiday
            if q == date(2025, 3, 31):
                listed = datetime(2025, 4, 24, 18, 40)           # Thursday evening, after the close
            if q < date(2024, 9, 30):
                continue                                          # older quarters: figures only, no event rows
            filings.append(_filing(isin, sym, q, listed))
    # every fact for the March 2025 quarter is filed with its listing
    for f in facts:
        if f["period_end"] == date(2025, 3, 31):
            f["filed_at"] = datetime(2025, 4, 24, 18, 40)
        if f["period_end"] == date(2024, 12, 31) and f["isin"] == "INE000A01011":
            f["filed_at"] = datetime(2025, 1, 25, 11, 0)
        if f["period_end"] == date(2024, 12, 31) and f["isin"] == "INE000D01011":
            f["filed_at"] = datetime(2025, 3, 14, 10, 0)
    _insert(cur, "fundamentals", facts)
    _insert(cur, "result_filings", filings)
    anns = [
        # The results themselves, released in market hours, before the 18:40 XBRL listing.
        {"id": "t:1", "isin": "INE000A01011", "symbol": "AAA", "company": "Alpha", "subject": "Outcome of Board Meeting",
         "text": "Alpha Test Ltd has submitted to the Exchange, the financial results for the quarter ended March 2025",
         "category": "results", "broadcast_at": datetime(2025, 4, 24, 14, 0), "attachment_url": "https://nsearchives.nseindia.com/x.pdf",
         "source": "nse", "retrieved_at": datetime(2025, 8, 1)},
        # A notice of a future meeting: must NOT be taken as the release.
        {"id": "t:2", "isin": "INE000B01011", "symbol": "BBB", "company": "Beta", "subject": "Outcome of Board Meeting",
         "text": "The Board will consider the financial results on 24 April", "category": "results",
         "broadcast_at": datetime(2025, 4, 23, 20, 0), "attachment_url": None, "source": "nse", "retrieved_at": datetime(2025, 8, 1)},
        # A clarification: not a release either.
        {"id": "t:3", "isin": "INE000B01011", "symbol": "BBB", "company": "Beta", "subject": "Clarification - Financial Results",
         "text": "clarification on financial results", "category": "results", "broadcast_at": datetime(2025, 4, 24, 10, 0),
         "attachment_url": None, "source": "nse", "retrieved_at": datetime(2025, 8, 1)},
    ]
    _insert(cur, "announcements", anns)
    return {"cal": cal}


def _ev(symbol: str, q: date) -> dict:
    from marketlens.db import duck

    row = duck.one("SELECT * FROM pead_events WHERE symbol = ? AND period_end = ?", [symbol, q])
    assert row is not None
    return row


def test_events_day0_timing_and_point_in_time(world):
    from marketlens.services import pead

    stats = pead.build_events()
    assert stats["companies"] == 3
    # BBB: listed 18:40 on a session day, no usable announcement -> post-market, Day 0 is the next session.
    b = _ev("BBB", date(2025, 3, 31))
    assert b["time_source"] == "filing_listing" and b["timing_class"] == "post_market"
    assert b["day0"] == date(2025, 4, 25) and b["event_time"] == datetime(2025, 4, 24, 18, 40)
    assert b["gap_meaningful"] is True
    # The last close before the news is 24 Apr's close (not 25 Apr's): gap = 25 Apr open / 24 Apr close - 1 = +5%.
    assert b["gap_pct"] == pytest.approx(5.0, abs=1e-6)
    assert b["vol_ratio"] == pytest.approx(3.0)
    # BBB's Q3 EPS on file came from a revision filed after this event: it is left out (7 earlier differences).
    #   differences k4..k10: 1, 1, 2, 0, 2, 0, 2 -> sd 0.899735; this quarter 18 - 13 = 5 -> SUE 5.55719
    assert b["sue_n"] == 7 and b["sue"] == pytest.approx(5.55719, abs=1e-5) and "short_history" in b["sue_flags"]
    b3 = _ev("BBB", date(2024, 12, 31))
    assert b3["sue"] is None and "later filing" in b3["sue_reason"]
    # AAA: the results announcement at 14:00 came before the listing -> during market, Day 0 the same day.
    a = _ev("AAA", date(2025, 3, 31))
    assert a["time_source"] == "announcement" and a["timing_class"] == "during_market" and a["day0"] == date(2025, 4, 24)
    assert a["gap_meaningful"] is False and a["source_url"].endswith("x.pdf")
    # AAA's earlier EPS were reported before a 1:1 bonus at twice the size; adjusted, SUE matches the hand value.
    assert a["sue"] == pytest.approx(5.64076, abs=1e-5) and a["eps_year_ago"] == pytest.approx(13.0)
    # Saturday filing -> Monday; holiday filing -> the next session.
    assert _ev("AAA", date(2024, 12, 31))["timing_class"] == "weekend_holiday"
    assert _ev("AAA", date(2024, 12, 31))["day0"] == date(2025, 1, 27)
    h = _ev("DEAD", date(2024, 12, 31))
    assert h["timing_class"] == "weekend_holiday" and h["day0"] == date(2025, 3, 17)
    # Market model from Day -250..-30 exists for these events (about 300 sessions of history).
    assert a["beta"] is not None and a["mm_n"] >= 100


def test_corporate_action_break_is_not_a_return(world):
    from marketlens.services import pead

    pead.build_events()
    br = pead.price_breaks()["INE000B01011"]
    assert [b["date"] for b in br] == [BOGUS_EX] and br[0]["kind"] == "factor"
    assert br[0]["adj_ret"] == pytest.approx(1.0, abs=0.06)               # the adjusted close doubled
    assert "INE000A01011" not in pead.price_breaks()                       # AAA's genuine bonus leaves no break
    ev = _ev("BBB", date(2024, 9, 30))                                     # Day 0 25 Oct 2024; break 6 sessions later
    assert ev["price_breaks"] == BOGUS_EX.isoformat()
    assert ev["car_d1"] is not None and ev["car_d2_20"] is None            # leaves the window averages at the break
    # The bogus factor is not used on EPS: BBB's March-2025 SUE still matches the hand value.
    assert _ev("BBB", date(2025, 3, 31))["sue"] == pytest.approx(5.55719, abs=1e-5)


def test_delisted_stock_stays_in_sample(world):
    from marketlens.services import pead

    pead.build_events()
    d = _ev("DEAD", date(2025, 3, 31))
    assert d["security_status"] == "inactive" and d["status"] == "ok"
    assert d["car_d1"] is not None                                         # traded on Day +1
    assert d["car_d2_20"] is None and d["car_d2_60"] is None               # stopped trading inside the window
    assert d["last_traded"] == DEAD_LAST
    st = pead.status()
    assert st["inactive_companies"] == 1


def test_rebuild_is_idempotent(world):
    from marketlens.db import duck
    from marketlens.services import pead

    pead.build_events()
    first = duck.rows("SELECT * EXCLUDE (computed_at) FROM pead_events ORDER BY event_id")
    n_ret = duck.scalar("SELECT count(*) FROM pead_event_returns")
    pead.build_events()
    assert duck.rows("SELECT * EXCLUDE (computed_at) FROM pead_events ORDER BY event_id") == first
    assert duck.scalar("SELECT count(*) FROM pead_event_returns") == n_ret


def test_study_scanner_and_calendar(world):
    from marketlens.services import pead

    pead.build_events()
    st = pead.study({"model": "mkt", "pre": -5, "post": 20, "group": "none"})
    assert st["n_events"] >= 3 and st["groups"][0]["curve"][0]["day"] == -5
    assert any("Survivorship" in w for w in st["warnings"]) is False      # DEAD is in the sample
    mm = pead.study({"model": "mm", "pre": -5, "post": 5, "group": "sign"})
    assert [g["name"].split(" (")[0] for g in mm["groups"]] == ["Positive surprise", "Negative surprise"]
    sc = pead.scanner("recent", 130)
    assert {r["symbol"] for r in sc["rows"]} <= {"AAA", "BBB", "DEAD"}
    assert all("stage" in r for r in sc["rows"])
    cal = pead.calendar(30)
    assert cal["rows"] == [] and "Phase 5" in cal["note"]


def test_backtest_rules(world):
    from marketlens.services import backtests as bt
    from marketlens.services import pead

    pead.build_events()
    with pytest.raises(bt.SpecError, match="only known at the Day 0 close"):
        bt.normalise({"kind": "pead", "entry": "open", "filters": {"vol_ratio_min": 2}})
    r = bt.run({"kind": "pead", "filters": {"sue_min": 1.0}, "entry": "open", "hold_sessions": 10,
                "portfolio": {"adv_cap_pct": None}}, save=False)
    trades = {t["symbol"]: t for t in r["trades"]}
    # AAA's result came out during market hours: bought at the Day +1 open, never at the Day 0 open.
    assert trades["AAA"]["entry_date"] == "2025-04-25"
    # BBB filed after the close on 24 Apr: bought at the 25 Apr open.
    assert trades["BBB"]["entry_date"] == "2025-04-25"
    # DEAD stopped trading on 30 Apr while held: closed at its last price and flagged.
    assert trades["DEAD"]["exit_reason"] == "stopped_trading"
    assert any("stopped trading" in w for w in r["warnings"])
    assert [s["name"] for s in r["sections"]][0] == "Whole period"
    assert r["spec_hash"] and r["engine_version"] == bt.ENGINE_VERSION


def test_api_routes(world):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app
    from marketlens.services import pead

    pead.build_events()
    h = {"X-ML-Token": "t"}
    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as c:
        assert c.get("/api/pead/status", headers=h).json()["companies"] == 3
        ev = c.get("/api/pead/events?id=AAA", headers=h).json()["rows"]
        assert ev and ev[0]["symbol"] == "AAA"
        det = c.get(f"/api/pead/events/{ev[0]['event_id']}", headers=h).json()
        assert det["event"]["event_id"] == ev[0]["event_id"] and det["returns"]
        assert c.get("/api/pead/scanner?screen=nope", headers=h).status_code == 400
        assert c.post("/api/pead/study", headers=h, json={"group": "deciles"}).status_code == 200
        w = c.put("/api/pead/weights", headers=h, json={"weights": {"surprise": 40}}).json()
        assert w["weights"]["surprise"] == 40
        assert c.delete("/api/pead/weights", headers=h).json()["weights"]["surprise"] == 25
        bad = c.post("/api/backtests/strategies", headers=h, json={"name": "x", "spec": {"kind": "pead", "filters": {"vol_ratio_min": 2}}})
        assert bad.status_code == 400 and "Day 0 close" in bad.json()["detail"]
        s = c.post("/api/backtests/strategies", headers=h, json={"name": "PEAD 1", "spec": {"kind": "pead"}}).json()
        assert s["version"] == 1
        s2 = c.put(f"/api/backtests/strategies/{s['id']}", headers=h,
                   json={"name": "PEAD 1", "spec": {"kind": "pead", "hold_sessions": 20}}).json()
        assert s2["version"] == 2
        run = c.post("/api/backtests/run", headers=h, json={"strategy_id": s["id"], "version": 1}).json()
        assert run["spec"]["hold_sessions"] == 60 and run["run_id"]
        again = c.get(f"/api/backtests/runs/{run['run_id']}", headers=h).json()
        assert again["spec_hash"] == run["spec_hash"]
        assert c.get("/api/backtests/runs", headers=h).json()["runs"][0]["id"] == run["run_id"]
