"""Market Pulse ingestion against the real NSE responses in fixtures/nse/market: parsing, idempotent
loading, revision logging, quarantine and the surveillance-list history."""
from __future__ import annotations

import json
from datetime import date

import pytest

from marketlens.providers import nse_market as P


def _json(fixtures, name):
    return json.loads((fixtures / "nse" / "market" / name).read_text())


def _bytes(fixtures, name):
    return (fixtures / "nse" / "market" / name).read_bytes()


def test_participant_oi_both_formats(fixtures):
    day, rows, problems = P.parse_participant_oi(_bytes(fixtures, "fao_participant_oi_15122026.csv"))
    assert day == date(2026, 12, 15) and problems == []
    by = {r["participant"]: r for r in rows}
    assert set(by) == {"Client", "DII", "FII", "Pro", "TOTAL"}
    assert by["FII"]["fut_idx_long"] == 46592 and by["FII"]["fut_idx_short"] == 133473
    assert by["TOTAL"]["fut_idx_long"] == by["TOTAL"]["fut_idx_short"] == 284668       # every contract has two sides
    # The 2023 file writes "Dec 15,2023" (no space) and tabs in two headers; its rows miss the TOTAL by one contract.
    day, rows, problems = P.parse_participant_oi(_bytes(fixtures, "fao_participant_oi_15122023.csv"))
    assert day == date(2023, 12, 15) and problems == [] and len(rows) == 5


def test_participant_oi_that_does_not_add_up_is_a_problem(fixtures):
    text = _bytes(fixtures, "fao_participant_oi_15122026.csv").decode().replace("FII,46592,", "FII,96592,")
    _, _, problems = P.parse_participant_oi(text.encode())
    assert any("fut_idx_long" in p for p in problems)


def test_fo_bhavcopy_option_open_interest(fixtures):
    new = P.parse_fo_oi(_bytes(fixtures, "fo_udiff_2026-12-15.csv.zip"), date(2026, 12, 15)).set_index("underlying")
    assert new.loc["NIFTY", "call_oi"] == 430794515 and new.loc["NIFTY", "put_oi"] == 382347690
    assert new.loc["NIFTY", "near_expiry"] == date(2026, 12, 15)
    assert "RELIANCE" not in new.index                     # stock derivatives are not index open interest
    old = P.parse_fo_oi(_bytes(fixtures, "fo_legacy_2024-06-28.csv.zip"), date(2024, 6, 28)).set_index("underlying")
    assert old.loc["NIFTY", "call_oi"] == 119398725 and old.loc["NIFTY", "put_oi"] == 139297600
    assert old.loc["BANKNIFTY", "fut_oi"] == 2746080
    assert P.parse_fo_oi(_bytes(fixtures, "fo_udiff_2026-12-15.csv.zip"), date(2026, 12, 14)).empty   # wrong day: nothing
    with pytest.raises(ValueError):
        P.parse_fo_oi(_bytes(fixtures, "fao_participant_oi_15122026.csv"), date(2026, 12, 15))


def test_json_listings(fixtures):
    cash = P.parse_fii_dii(_json(fixtures, "fiidii_all_2026-12-15.json"), "all_exchanges")
    fii = next(r for r in cash if r["category"] == "FII")
    assert fii["date"] == date(2026, 12, 15) and fii["net_value"] == pytest.approx(1068.2)
    assert fii["buy_value"] - fii["sell_value"] == pytest.approx(fii["net_value"])
    as_of, asm = P.parse_asm(_json(fixtures, "asm_2026-12-15.json"))
    assert as_of == date(2026, 12, 15) and {r["list"] for r in asm} == {"ASM-LT", "ASM-ST"}
    assert all(r["symbol"] for r in asm)
    _, gsm = P.parse_gsm(_json(fixtures, "gsm_2026-12-15.json"))
    assert len(gsm) == 76 and gsm[0]["list"] == "GSM"
    deals = P.parse_large_deals(_json(fixtures, "largedeal_2026-12-15.json"))
    assert {d["kind"] for d in deals} == {"bulk", "block", "short"}
    assert len({d["id"] for d in deals}) == len(deals)            # stable, unique ids
    assert all(d["side"] is None for d in deals if d["kind"] == "short")
    hol = P.parse_holidays(_json(fixtures, "holidays_2026.json"))
    assert {"segment": "CM", "date": date(2026, 1, 26), "description": "Republic Day"} in hol
    ipo = P.parse_ipos(_json(fixtures, "ipo_current_2026-12-15.json"), "open")
    assert ipo[0]["symbol"] == "ADD" and ipo[0]["segment"] == "SME" and ipo[0]["subscribed_times"] == pytest.approx(1.33)
    up = P.parse_ipos(_json(fixtures, "ipo_upcoming_2026-12-15.json"), "upcoming")
    assert up[0]["subscribed_times"] is None and up[0]["segment"] == "Mainboard"
    past = P.parse_past_ipos(_json(fixtures, "ipo_past_2026-12-15.json"), date(2026, 12, 1))
    assert past and all(r["close_date"] >= date(2026, 12, 1) for r in past)
    acts = P.parse_upcoming_actions(_json(fixtures, "corp_actions_upcoming_2026-12-16.json"))
    assert {a["symbol"] for a in acts} == {"CHOICEIN", "BOSCHLTD"}
    pit = P.parse_insider(_json(fixtures, "pit_RELIANCE_2026.json"))
    assert pit[0]["id"] == "nse:1194033:563850" and pit[0]["trade_type"] == "Sell"
    assert pit[0]["link"].startswith("https://nsearchives.nseindia.in/")
    sast = P.parse_sast(_json(fixtures, "sast_2026-12-10_15.json"))
    assert sast[0]["symbol"] == "SAIL" and sast[0]["deal_type"] == "Sale" and sast[0]["promoter"] is True
    assert sast[0]["pct_after"] == pytest.approx(58.04)


def test_mospi_iip_months():
    payload = {"data": [{"base_year": "2022-23", "year": 2026, "month": "October", "type": "General", "category": "General",
                         "index": "126.3", "growth_rate": "13.2"},
                        {"base_year": "2022-23", "year": 2026, "month": "October", "type": "Sectoral", "category": "Mining",
                         "index": "99.0", "growth_rate": "1.0"},
                        {"base_year": "2022-23", "year": 2024, "month": "February", "type": "General", "category": "General",
                         "index": "-", "growth_rate": "2.0"}]}
    rows = P.parse_mospi_iip(payload)
    assert rows[0] == {"date": date(2026, 10, 31), "index": 126.3, "growth": 13.2, "base_year": "2022-23"}
    assert rows[1]["date"] == date(2024, 2, 29) and rows[1]["index"] is None          # leap year; "-" is missing, not zero
    assert len(rows) == 2


class FakeApi:
    """Serves the fixture files instead of the network."""

    def __init__(self, fixtures, participant: bytes | None = None):
        self.f = fixtures
        self.participant = participant

    def participant_oi(self, day):
        return self.participant

    def fo_bhavcopy(self, day):
        return _bytes(self.f, "fo_udiff_2026-12-15.csv.zip") if day == date(2026, 12, 15) else None

    def fii_dii(self, scope):
        return _json(self.f, "fiidii_all_2026-12-15.json" if scope == "all_exchanges" else "fiidii_nse_2026-12-15.json")

    def asm(self):
        return _json(self.f, "asm_2026-12-15.json")

    def gsm(self):
        return _json(self.f, "gsm_2026-12-15.json")

    def large_deals(self):
        return _json(self.f, "largedeal_2026-12-15.json")


def test_derivatives_load_idempotent_with_revision_log_and_quarantine(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import market

    good = _bytes(fixtures, "fao_participant_oi_15122026.csv")
    api = FakeApi(fixtures, good)
    day = date(2026, 12, 15)
    assert market.load_participant_oi(day, api) == "loaded"
    assert market.load_participant_oi(day, api) == "skipped"             # already loaded: not fetched again
    assert duck.scalar("SELECT count(*) FROM participant_oi") == 5
    # Re-storing identical rows changes nothing; a changed value is logged before it is applied.
    _, rows, _ = P.parse_participant_oi(good)
    assert market.store_participant_oi(day, rows) == {"new": 0, "changed": 0}
    changed = [{**r, "fut_idx_long": 46600} if r["participant"] == "FII" else r for r in rows]
    assert market.store_participant_oi(day, changed)["changed"] == 1
    rev = duck.one("SELECT * FROM market_revisions WHERE dataset = 'participant_oi'")
    assert rev["row_key"] == "2026-12-15|FII" and rev["old_value"] == "46592" and rev["new_value"] == "46600"
    # A file for another day is quarantined, not stored.
    other = date(2026, 12, 14)
    assert market.load_participant_oi(other, api) == "rejected"
    assert duck.scalar("SELECT count(*) FROM participant_oi WHERE date = ?", [other]) == 0
    assert "not 2026-12-14" in duck.scalar("SELECT reason FROM quarantine WHERE dataset = 'participant_oi'")
    # Option open interest: a missing file (holiday) is remembered as missing.
    assert market.load_option_oi(day, api) == "loaded" and market.load_option_oi(day, api) == "skipped"
    assert market.load_option_oi(other, api) == "missing"
    assert duck.scalar("SELECT put_oi FROM option_oi_daily WHERE underlying = 'NIFTY'") == 382347690


def test_daily_feeds_idempotent(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import market

    api = FakeApi(fixtures)
    first = market.load_fii_dii(api)
    assert first["new"] == 4 and market.load_fii_dii(api)["new"] == 0
    assert market.load_deals(api)["new"] == len(P.parse_large_deals(_json(fixtures, "largedeal_2026-12-15.json")))
    assert market.load_deals(api)["new"] == 0
    out = market.load_surveillance(api)
    assert out["GSM"]["added"] == 76
    again = market.load_surveillance(api)                  # the same day again: every stay continues, nothing new
    assert again["new"] == 0 and again["GSM"]["continued"] == 76
    assert duck.scalar("SELECT count(*) FROM surveillance WHERE list = 'GSM'") == 76


def test_surveillance_history_keeps_each_stay(fresh_db):
    from marketlens.db import duck
    from marketlens.ingest import market

    d1, d2, d3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
    market.store_surveillance("GSM", d1, [{"symbol": "AAA", "stage": "I"}, {"symbol": "BBB", "stage": "I"}])
    out = market.store_surveillance("GSM", d2, [{"symbol": "BBB", "stage": "II"}, {"symbol": "CCC", "stage": "I"}])
    assert out == {"added": 1, "continued": 1, "removed": 1}
    market.store_surveillance("GSM", d3, [{"symbol": "AAA", "stage": "I"}])          # AAA returns: a new stay
    stays = duck.rows("SELECT symbol, first_seen, last_seen, stage FROM surveillance ORDER BY symbol, first_seen")
    assert [(r["symbol"], r["first_seen"], r["last_seen"]) for r in stays] == [
        ("AAA", d1, d1), ("AAA", d3, d3), ("BBB", d1, d2), ("CCC", d2, d2)]
    assert duck.one("SELECT old_value, new_value FROM market_revisions WHERE dataset = 'surveillance'") == {"old_value": "I", "new_value": "II"}
    # An older list than the stored one is ignored.
    assert "skipped" in market.store_surveillance("GSM", d1, [{"symbol": "ZZZ"}])


def test_tracker_points_import_and_revisions(fresh_db):
    from marketlens.db import duck
    from marketlens.services import trackers

    csv = b"Month,CPI inflation %\nJan-2026,4.1\nFeb-2026,3.9\nMar-2026,\n"
    pre = trackers.import_preview(csv, "cpi.csv")
    assert pre["date_column"] == "Month" and pre["value_columns"] == ["CPI inflation %"]
    meta = {"name": "CPI inflation", "category": "macro", "unit": "%", "frequency": "monthly", "date_column": "Month",
            "value_column": "CPI inflation %", "symbols": ["hdfcbank"]}
    res = trackers.import_commit(csv, "cpi.csv", meta)
    assert res["points"] == 2 and res["skipped_rows"] == 1 and res["new"] == 2          # the blank month is skipped, not zero
    assert duck.scalar("SELECT date FROM tracker_points WHERE series_id = 'imp_cpi_inflation' ORDER BY date LIMIT 1") == date(2026, 1, 31)
    again = trackers.import_commit(csv.replace(b"3.9", b"4.0"), "cpi.csv", meta)
    assert again["changed"] == 1 and again["new"] == 0
    assert duck.scalar("SELECT count(*) FROM market_revisions WHERE dataset = 'tracker_points'") == 1
    listed = {s["id"]: s for s in trackers.list_series()["series"]}
    assert listed["imp_cpi_inflation"]["latest"] == pytest.approx(4.0) and listed["imp_cpi_inflation"]["links"]["symbols"] == ["HDFCBANK"]
    assert listed["imp_cpi_inflation"]["change"] == pytest.approx(-0.1)          # a % series changes in points
    assert not trackers.delete_series("brent") and trackers.delete_series("imp_cpi_inflation")
    with pytest.raises(ValueError):
        trackers.import_commit(csv, "cpi.csv", {**meta, "name": ""})
