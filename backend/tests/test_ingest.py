"""Ingestion against the real exchange files in fixtures/: idempotency, revisions, quarantine, ISIN changes."""
from datetime import date

import pandas as pd
import pytest

from marketlens.providers import bse as bse_mod
from marketlens.providers import nse as nse_mod

D9, D10 = date(2026, 12, 9), date(2026, 12, 10)


def _seed_cache(fixtures, days=(D9, D10)):
    """Place fixture files where the loader's raw cache expects them (no network in tests)."""
    for d in days:
        for kind, suffix, name in (("udiff", ".zip", f"udiff_{d}.zip"), ("full", ".csv", f"full_{d}.csv"),
                                   ("pr", ".zip", f"pr_{d}.zip"), ("indices", ".csv", f"indices_{d}.csv")):
            target = nse_mod.cache_path(kind, d, suffix)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((fixtures / "nse" / name).read_bytes())
    target = bse_mod.cache_path(D10)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((fixtures / "bse" / f"udiff_{D10}.csv").read_bytes())


def test_parse_real_udiff_and_delivery(fixtures):
    primary = nse_mod.parse_udiff((fixtures / "nse" / "udiff_2026-12-10.zip").read_bytes())
    full = nse_mod.parse_bhav_full((fixtures / "nse" / "full_2026-12-10.csv").read_bytes())
    bars, bad = nse_mod.normalise_nse_bars(primary, full)
    assert len(bars) > 2500 and bars["isin"].is_unique
    rel = bars[bars["symbol"] == "RELIANCE"].iloc[0]
    assert rel["isin"] == "INE002A01018" and rel["date"] == D10
    assert rel["low"] <= rel["close"] <= rel["high"] and rel["volume"] > 0
    assert 0 < rel["deliv_pct"] <= 100 and rel["deliv_qty"] <= rel["volume"]
    assert set(bars["series"]) <= {"EQ", "BE", "BZ", "SM", "ST", "SZ", "RR", "IV", "E1"}      # no debt or G-secs
    assert not bars["symbol"].str.endswith("-RE").any()                                       # no rights entitlements
    # Delivery that the exchange did not publish is missing, not zero.
    assert bars["deliv_pct"].isna().sum() > 0 and (bars["deliv_pct"].dropna() >= 0).all()


def test_parse_legacy_bhavcopy(fixtures):
    df = nse_mod.parse_legacy_bhav((fixtures / "nse" / "legacy_2015-01-01.zip").read_bytes())
    bars, _ = nse_mod.normalise_nse_bars(df, None)
    row = bars[bars["symbol"] == "20MICRONS"].iloc[0]
    assert row["isin"] == "INE144J01027" and row["date"] == date(2015, 1, 1) and row["close"] == 30.4
    assert pd.isna(row["deliv_pct"])


def test_parse_daily_bundle(fixtures):
    bundle = nse_mod.parse_pr_bundle((fixtures / "nse" / "pr_2026-12-10.zip").read_bytes())
    assert {"mcap", "corporate_actions", "board_meetings"} <= set(bundle)
    mcap = bundle["mcap"]
    row = mcap[mcap["symbol"] == "RELIANCE"].iloc[0]
    assert row["shares"] > 1e10 and row["market_cap"] == pytest.approx(row["shares"] * row["close"], rel=1e-6)
    actions = bundle["corporate_actions"]
    assert actions["purpose_raw"].str.contains("SPLT|BONUS|DIV", regex=True).any()
    assert bundle["board_meetings"]["meeting_date"].notna().all()


def test_parse_bse_bhavcopy(fixtures):
    bars, bad = bse_mod.normalise_bse_bars((fixtures / "bse" / "udiff_2026-12-10.csv").read_bytes())
    assert len(bars) > 3500 and set(bars["exchange"]) == {"BSE"}
    meta = bars.attrs["meta"]
    assert meta[meta["isin"] == "INE002A01018"].iloc[0]["code"] == "500325"                 # Reliance scrip code
    assert bars["isin"].map(bse_mod.is_equity_isin).all()


def test_validation_rejects_malformed_rows():
    df = pd.DataFrame([
        {"isin": "INE000A01011", "symbol": "OK", "series": "EQ", "date": D10, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 10},
        {"isin": None, "symbol": "NOISIN", "series": "EQ", "date": D10, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 10},
        {"isin": "INE000B01019", "symbol": "HILO", "series": "EQ", "date": D10, "open": 10.0, "high": 9.0, "low": 11.0, "close": 10.0, "volume": 10},
        {"isin": "INE000C01017", "symbol": "ZERO", "series": "EQ", "date": D10, "open": 10.0, "high": 11.0, "low": 9.0, "close": 0.0, "volume": 10},
        {"isin": "INE000D01015", "symbol": "NAN", "series": "EQ", "date": D10, "open": float("nan"), "high": 11.0, "low": 9.0, "close": 10.0, "volume": 10},
    ])
    good, bad = nse_mod.validate_bars(df)
    assert good["symbol"].tolist() == ["OK"]
    assert dict(zip(bad["symbol"], bad["reason"], strict=True)) == {
        "NOISIN": "missing or malformed ISIN", "HILO": "high is below low", "ZERO": "close is not positive",
        "NAN": "open is not a number"}


def test_loading_a_day_twice_changes_nothing(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import daily
    from marketlens.providers.nse import NseArchive

    _seed_cache(fixtures)
    first = daily.load_nse_day(D10, NseArchive(), network=False)
    assert first["status"] == "loaded" and first["result"]["new"] > 2500 and first["result"]["changed"] == 0
    counts = {t: duck.scalar(f"SELECT count(*) FROM {t}") for t in
              ("price_bars", "mcap_daily", "corporate_actions", "board_meetings", "index_bars", "securities", "quarantine")}
    assert daily.load_nse_day(D10, NseArchive(), network=False)["status"] == "already loaded"
    again = daily.load_nse_day(D10, NseArchive(), network=False, force=True)
    assert again["result"]["new"] == 0 and again["result"]["changed"] == 0 and again["result"]["filled"] == 0
    for table, n in counts.items():
        assert duck.scalar(f"SELECT count(*) FROM {table}") == n, table
    assert duck.scalar("SELECT count(*) FROM price_bar_revisions") == 0
    rel = duck.one("SELECT close, deliv_pct, source, status FROM price_bars WHERE symbol = 'RELIANCE'")
    assert rel["close"] > 0 and rel["deliv_pct"] > 0 and rel["status"] == "reported" and "nse" in rel["source"]
    assert duck.scalar("SELECT count(*) FROM index_bars WHERE index_name = 'Nifty 50'") == 1
    assert duck.scalar("SELECT pe FROM index_bars WHERE index_name = 'Nifty 50'") > 5


def test_changed_values_are_logged_not_silently_overwritten(fresh_db):
    from marketlens.db import duck
    from marketlens.ingest import store

    def bar(close, deliv=None):
        return pd.DataFrame([{"isin": "INE000A01011", "exchange": "NSE", "date": D10, "symbol": "TEST", "series": "EQ",
                              "open": 100.0, "high": 110.0, "low": 95.0, "close": close, "last": close, "prev_close": 99.0,
                              "volume": 1000, "turnover": 1e5, "trades": 10, "deliv_qty": deliv, "deliv_pct": None}])

    assert store.upsert_bars(bar(105.0), "first").as_dict()["new"] == 1
    filled = store.upsert_bars(bar(105.0, deliv=400), "delivery").as_dict()
    assert filled["filled"] == 1 and filled["changed"] == 0                  # filling a gap is not a revision
    assert duck.scalar("SELECT count(*) FROM price_bar_revisions") == 0
    changed = store.upsert_bars(bar(106.0), "correction").as_dict()
    assert changed["changed"] == 1 and changed["new"] == 0
    revs = duck.rows("SELECT field, old_value, new_value, old_source, new_source FROM price_bar_revisions ORDER BY field")
    assert [(r["field"], r["old_value"], r["new_value"]) for r in revs] == [("close", 105.0, 106.0), ("last", 105.0, 106.0)]
    assert revs[0]["old_source"] == "delivery" and revs[0]["new_source"] == "correction"
    row = duck.one("SELECT close, deliv_qty FROM price_bars")
    assert row == {"close": 106.0, "deliv_qty": 400}                         # the null in the correction did not erase delivery


def test_quarantine_is_idempotent(fresh_db):
    from marketlens.db import duck
    from marketlens.ingest import store

    bad = pd.DataFrame([{"symbol": "X", "series": "EQ", "date": D10, "close": -1.0, "reason": "close is not positive"}])
    assert store.quarantine_rows("price_bars", "nse_bhav", "file.csv", bad, ["symbol", "series", "date"]) == 1
    store.quarantine_rows("price_bars", "nse_bhav", "file.csv", bad, ["symbol", "series", "date"])
    rows = duck.rows("SELECT dataset, reason, raw FROM quarantine")
    assert len(rows) == 1 and rows[0]["reason"] == "close is not positive" and '"symbol": "X"' in rows[0]["raw"]


def test_isin_change_on_split_is_linked_in_both_directions(fresh_db, fixtures):
    """KAPSTON and SPAL split on 10 Dec 2026 and received new ISINs."""
    from marketlens.db import duck
    from marketlens.ingest import daily
    from marketlens.providers.nse import NseArchive

    _seed_cache(fixtures)
    # Newest first (how backfill runs): the older ISIN becomes an alias of the current one.
    daily.load_nse_day(D10, NseArchive(), network=False)
    daily.load_nse_day(D9, NseArchive(), network=False)
    for symbol in ("KAPSTON", "SPAL"):
        isins = duck.rows("SELECT DISTINCT isin FROM price_bars WHERE symbol = ? AND exchange = 'NSE'", [symbol])
        assert len(isins) == 1, symbol                                        # one identity across the split
        assert duck.scalar("SELECT count(*) FROM price_bars WHERE isin = ?", [isins[0]["isin"]]) == 2
        assert duck.scalar("SELECT count(*) FROM isin_aliases WHERE isin = ?", [isins[0]["isin"]]) == 1
    daily.rebuild_adjustment_factors()
    k = duck.rows("SELECT date, close, close_unadjusted, adj_factor FROM price_bars_adj WHERE symbol = 'KAPSTON' ORDER BY date")
    assert k[0]["adj_factor"] == pytest.approx(0.2) and k[1]["adj_factor"] == 1.0      # Rs 5 -> Re 1
    assert k[0]["close"] == pytest.approx(k[0]["close_unadjusted"] * 0.2)
    assert abs(k[1]["close"] / k[0]["close"] - 1) < 0.25                               # no false 80% drop on the chart


def test_isin_change_forward_rekeys_history(fresh_db, fixtures):
    from marketlens.db import duck, sqlite
    from marketlens.ingest import daily
    from marketlens.providers.nse import NseArchive

    _seed_cache(fixtures)
    daily.load_nse_day(D9, NseArchive(), network=False)
    old = duck.scalar("SELECT isin FROM price_bars WHERE symbol = 'KAPSTON'")
    sqlite.execute("INSERT INTO watchlists (name, position, created_at) VALUES ('w', 0, 'now')")
    sqlite.execute("INSERT INTO watchlist_items (watchlist_id, isin, position, added_at) VALUES (1, ?, 0, 'now')", (old,))
    daily.load_nse_day(D10, NseArchive(), network=False)                      # oldest first (how daily updates run)
    new = duck.scalar("SELECT isin FROM price_bars WHERE symbol = 'KAPSTON' AND date = ?", [D10])
    assert new != old
    assert duck.scalar("SELECT count(*) FROM price_bars WHERE isin = ?", [new]) == 2
    assert duck.scalar("SELECT count(*) FROM price_bars WHERE isin = ?", [old]) == 0
    assert duck.scalar("SELECT isin FROM isin_aliases WHERE old_isin = ?", [old]) == new
    assert sqlite.query("SELECT isin FROM watchlist_items")[0]["isin"] == new     # my watchlist follows the company
    from marketlens.services import company
    assert company.resolve_id(old) == new                                     # the old ISIN still finds it


def test_security_master_and_delisted_names(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.ingest import daily, store
    from marketlens.providers.nse import NseArchive, parse_equity_list, parse_index_list

    _seed_cache(fixtures)
    eq = parse_equity_list((fixtures / "nse" / "equity_list.csv").read_bytes())
    assert {"isin", "nse_symbol", "name", "listing_date", "face_value"} <= set(eq.columns) and len(eq) > 2000
    members = parse_index_list((fixtures / "nse" / "indexlist_nifty_50.csv").read_bytes())
    assert len(members) == 50 and members["isin"].str.len().eq(12).all()
    daily.load_nse_day(D10, NseArchive(), network=False)
    daily.load_bse_day(D10, __import__("marketlens.providers.bse", fromlist=["BseArchive"]).BseArchive(), network=False)
    rel = duck.one("SELECT nse_symbol, bse_code, status FROM securities WHERE isin = 'INE002A01018'")
    assert rel == {"nse_symbol": "RELIANCE", "bse_code": "500325", "status": "active"}
    # A company that stopped trading months ago stays in the database (history kept) but is marked inactive.
    gone = pd.DataFrame([{"isin": "INE999Z01010", "exchange": "NSE", "date": date(2026, 6, 1), "symbol": "GONE", "series": "EQ",
                          "open": 5.0, "high": 5.0, "low": 5.0, "close": 5.0, "last": 5.0, "prev_close": 5.0, "volume": 1,
                          "turnover": 5.0, "trades": 1, "deliv_qty": None, "deliv_pct": None}])
    store.upsert_bars(gone, "test")
    daily.register_securities(pd.DataFrame([{"isin": "INE999Z01010", "symbol": "GONE", "series": "EQ", "name": "Gone Ltd"}]),
                              "NSE", date(2026, 6, 1), "test")
    daily.mark_inactive()
    assert duck.scalar("SELECT status FROM securities WHERE isin = 'INE999Z01010'") == "inactive"
    assert duck.scalar("SELECT count(*) FROM price_bars WHERE isin = 'INE999Z01010'") == 1
