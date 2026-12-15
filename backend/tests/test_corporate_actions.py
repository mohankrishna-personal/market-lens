"""Corporate-action reading and price-adjustment decisions, on real NSE rows and closes (decision 59).

Fixture `fixtures/nse/corporate_actions/`: rows exactly as NSE listed them in its daily Bc files, the
unadjusted NSE closes around each date, and Shriram Finance's face value from NSE's market-cap file.
"""
from __future__ import annotations

import csv
from datetime import date, datetime

import pandas as pd
import pytest

from marketlens.calc.adjust import (
    SHARE_BASE_TYPES,
    Component,
    components,
    parse_purpose,
    resolve_share_base,
)

ISIN = {"HAL": "INE066F01020", "BRITANNIA": "INE216A01030", "TVSMOTOR": "INE494B01023", "SHRIRAMFIN": "INE721A01047",
        "KRITIKA": "INE00Z501029", "HDFCMFGETF": "INF179K01CN1", "TIDEWATER": "INE484C01030", "CUB": "INE491A01021",
        "INOXWIND": "INE066P01011"}


# ---------------------------------------------------------------- reading the exchange text

@pytest.mark.parametrize("text,kind,factor", [
    # bonus debentures / preference shares: no new equity shares, so no price adjustment
    ("SCH AGMT-BONUS DEBT1:1", "bonus_non_equity", None),          # Britannia, May 2021
    ("SCH OF AGMT- BONUS DEBT1:", "bonus_non_equity", None),       # Britannia, Aug 2019 (text cut off by NSE)
    ("SCH AGMT-BONUS NCRPS 4:1", "bonus_non_equity", None),        # TVS Motor, Aug 2025
    ("SCH AGMT-BONUS NCRPS46:1", "bonus_non_equity", None),        # TVS Holdings, Sep 2026
    ("BONUS NCRPS1:116", "bonus_non_equity", None),
    # face values written without "RS", or run together
    ("FVSPLTFRM100TO1", "split", 0.01),
    ("FVSPLTFRM 761.25TO76.125", "split", 0.1),                    # HDFC Nifty ETF, Feb 2021
    ("FV SPLT2503.61TO250.361", "split", 0.1),
    ("AGM/FV SPLT FRM 10 TO 1", "split", 0.1),
    # combined bonus + split in one row: both apply
    ("BON1:1/FVSPLTFRMRS5TORS2", "split", 0.2),                    # Tide Water Oil, Jul 2021
    ("BON 2:1/FVSPLIT RS2TORE1", "split", 1 / 6),
    ("BON 1:2/SPLIT RS10 TO RS5", "split", 1 / 3),
    ("BONUS1:2/FVSPLIT10TO2", "split", 0.2 * 2 / 3),
    ("BON 1:1/I DIV RS 2 PER SH", "bonus", 0.5),
    ("ADD ISSUANCE 9:1", "bonus", 0.1),                            # ICICI momentum ETF: free units
    # unchanged readings
    ("FV SPLT FRM RS 10 TO RS 5", "split", 0.5),                   # HAL, Sep 2023
    ("FV SPLT FRM RS100 TO RS1", "split", 0.01),
    ("BONUS 3:1", "bonus", 0.25),
])
def test_real_purpose_texts(text, kind, factor):
    a = parse_purpose(text)
    assert a.action_type == kind
    assert a.factor == (pytest.approx(factor) if factor is not None else None)


def test_cut_off_text_gives_no_factor():
    a = parse_purpose("FV SPLT FRM RS 10/- TO RS")                 # Container Corporation, June 2018
    assert a.action_type == "split" and a.factor is None and components(a) == []


def test_bonus_debentures_are_not_share_base_changes():
    assert "bonus_non_equity" not in SHARE_BASE_TYPES
    assert components(parse_purpose("SCH AGMT-BONUS DEBT1:1")) == []


def test_components_of_a_combined_row():
    assert components(parse_purpose("BON1:1/FVSPLTFRMRS5TORS2")) == [Component("fv", 5, 2), Component("bonus", 1, 1)]
    assert components({"action_type": "bonus", "factor": 0.5}) == [Component("factor", 1, 0.5)]  # factor without ratio


# ---------------------------------------------------------------- deciding which factors apply

def _date(text: str) -> date:
    text = text.strip()
    return date.fromisoformat(text) if "-" in text else datetime.strptime(text, "%d/%m/%Y").date()


@pytest.fixture(scope="module")
def real(request):
    base = request.config.rootpath.parent / "fixtures" / "nse" / "corporate_actions"
    rows: dict[str, list[dict]] = {}
    for r in csv.DictReader(open(base / "nse_bc_rows.csv")):
        ex = r["EX_DT"].strip() or r["RECORD_DT"].strip()
        p = parse_purpose(r["PURPOSE"])
        rows.setdefault(r["SYMBOL"], []).append({"ex_date": _date(ex), "purpose": r["PURPOSE"].strip(),
                                                 "record_date": r["RECORD_DT"], "parsed": p, "series": r["SERIES"]})
    closes: dict[str, list] = {}
    for r in csv.DictReader(open(base / "nse_closes.csv")):
        closes.setdefault(r["symbol"], []).append((date.fromisoformat(r["date"]), float(r["close"])))
    fvs = [(date.fromisoformat(r["date"]), float(r["face_value"]))
           for r in csv.DictReader(open(base / "nse_mcap_face_values.csv"))]
    return {"rows": rows, "closes": closes, "fvs": fvs}


def _resolve(real, symbol: str, face_values=None):
    listed = {}
    for r in real["rows"].get(symbol, []):
        if r["parsed"].action_type in SHARE_BASE_TYPES:
            listed[(r["ex_date"], r["purpose"])] = r          # the loader keeps one row per (ex-date, text)
    rows = [{"key": k, "ex_date": r["ex_date"], "components": components(r["parsed"]), "manual_factor": None}
            for k, r in listed.items()]
    demergers = [r["ex_date"] for r in real["rows"].get(symbol, []) if r["parsed"].action_type == "demerger"]
    return resolve_share_base(rows, sorted(set(real["closes"].get(symbol, []))), face_values, demergers)


def test_hal_split_listed_twice_applies_once(real):
    """NSE listed HAL's split with ex-date 29 Sep 2023, then corrected it to 28 Sep: one split, on 28 Sep."""
    res = _resolve(real, "HAL")
    assert res.factors == [(date(2023, 9, 28), 0.5)]
    first = res.decisions[(date(2023, 9, 28), "FV SPLT FRM RS 10 TO RS 5")]
    second = res.decisions[(date(2023, 9, 29), "FV SPLT FRM RS 10 TO RS 5")]
    assert first.applied_on == date(2023, 9, 28) and "listed ex-date" in first.note
    assert "counted once" in second.note


def test_britannia_and_tvs_bonus_debentures_do_not_adjust(real):
    assert _resolve(real, "BRITANNIA").factors == [(date(2018, 11, 29), 0.5)]      # only the 2018 split
    assert _resolve(real, "TVSMOTOR").factors == []


def test_shriram_split_missing_from_the_list_is_derived_from_face_value(real):
    """Shriram Finance's 1:5 split (Rs 10 -> Rs 2, 10 Jan 2025) never appears in NSE's Bc file."""
    assert _resolve(real, "SHRIRAMFIN").factors == []
    res = _resolve(real, "SHRIRAMFIN", real["fvs"])
    assert res.factors == [(date(2025, 1, 10), pytest.approx(0.2))]
    (d,) = res.derived
    assert d["face_from"] == 10 and d["face_to"] == 2 and "market-cap file" in d["note"]


def test_combined_and_separate_rows_count_once(real):
    """Tide Water Oil: "BON1:1/FVSPLTFRMRS5TORS2" plus separate "BONUS 1:1" and "FVSPLT" rows the same day."""
    res = _resolve(real, "TIDEWATER")
    assert res.factors == [(date(2021, 7, 26), pytest.approx(0.2))]


def test_ex_date_that_did_not_hold_is_moved_to_the_price_change(real):
    res = _resolve(real, "KRITIKA")                      # listed 29 Aug 2022; the price halved... on 30 Aug
    assert res.factors[0] == (date(2022, 8, 30), pytest.approx(0.2))
    assert "30 Aug 2022" in res.decisions[(date(2022, 8, 29), "FVSPLT FRM RS 10 TO RS 2")].note
    inox = _resolve(real, "INOXWIND")                     # listed for 17 May, re-listed for 24 May 2024
    assert inox.factors == [(date(2024, 5, 24), 0.25)]
    assert "listing with ex-date 24 May 2024, counted once" in inox.decisions[(date(2024, 5, 17), "BONUS 3:1")].note
    assert "listed ex-date" in inox.decisions[(date(2024, 5, 24), "BONUS 3:1")].note


def test_postponed_split_is_applied_only_when_it_happened(real):
    res = _resolve(real, "HDFCMFGETF")                    # listed for Mar 2020, done in Feb 2021
    assert res.factors == [(date(2021, 2, 17), pytest.approx(0.01))]
    assert res.decisions[(date(2020, 3, 26), "FV SPLT FRM RS100 TO RS1")].applied_on is None


def test_two_bonus_texts_same_day_only_the_one_the_prices_show(real):
    res = _resolve(real, "CUB")                           # "BONUS 1:1" and "BONUS 1:10" both listed for 13 Jul 2017
    assert res.factors == [(date(2017, 7, 13), pytest.approx(10 / 11)), (date(2018, 7, 10), pytest.approx(10 / 11)),
                           (date(2026, 6, 12), pytest.approx(0.75))]
    assert res.decisions[(date(2017, 7, 13), "BONUS 1:1")].applied_on is None


def test_consolidation_during_a_suspension_applies_when_trading_resumes(real):
    """Kaushalya Infrastructure: Rs 10 -> Rs 1000 (record date 12 Jan 2024); next trade on 6 Feb 2024."""
    res = _resolve(real, "KAUSHALYA")
    assert res.factors == [(date(2024, 2, 6), pytest.approx(100.0))]


def test_listed_consolidation_and_face_value_change_count_once():
    """Shekhawati: "CNSLDATN RE 1 TO RS 10" listed for 28 Aug 2024; trading resumed on 10 Sep with the new face
    value in the market-cap file. One consolidation, not two (real closes)."""
    closes = [(date(2024, 8, 26), 9.0), (date(2024, 8, 27), 8.82), (date(2024, 9, 10), 86.43), (date(2024, 9, 11), 84.7)]
    fvs = [(date(2024, 8, 27), 1.0), (date(2024, 9, 10), 10.0)]
    res = resolve_share_base([_row(date(2024, 8, 28), Component("fv", 1, 10))], closes, fvs)
    assert res.factors == [(date(2024, 9, 10), pytest.approx(10.0))] and res.derived == []


def test_bonus_on_the_day_of_a_demerger(real):
    """Asian Hotels (East): bonus 1:2 and a demerger both ex on 6 Oct 2022; the close halved."""
    res = _resolve(real, "AHLEAST")
    assert res.factors == [(date(2022, 10, 6), pytest.approx(2 / 3))]
    assert "demerger" in res.decisions[(date(2022, 10, 6), "BONUS 1:2")].note
    lone = resolve_share_base([_row(date(2022, 10, 6), Component("bonus", 1, 2))],
                              sorted(set(real["closes"]["AHLEAST"])))
    assert lone.factors == []                             # without the demerger on record it cannot be confirmed


def _row(d: date, *comps: Component, key: str = "x") -> dict:
    return {"key": (d, key), "ex_date": d, "components": list(comps), "manual_factor": None}


def test_future_ex_date_waits_for_prices():
    closes = [(date(2026, 12, 14), 100.0), (date(2026, 12, 15), 101.0)]
    res = resolve_share_base([_row(date(2026, 12, 20), Component("bonus", 1, 1))], closes)
    assert res.factors == [] and "waiting" in res.decisions[(date(2026, 12, 20), "x")].note


def test_small_factor_applies_on_the_listed_date_without_confirmation():
    closes = [(date(2026, 3, d), 100.0) for d in range(2, 12)]
    res = resolve_share_base([_row(date(2026, 3, 6), Component("bonus", 1, 10))], closes)
    assert res.factors == [(date(2026, 3, 6), pytest.approx(10 / 11))]


def test_no_prices_around_the_date_applies_as_listed():
    res = resolve_share_base([_row(date(2019, 5, 6), Component("fv", 10, 1))], [(date(2026, 1, 1), 5.0)])
    assert res.factors == [(date(2019, 5, 6), pytest.approx(0.1))]


def test_manual_factor_is_kept():
    row = {"key": (date(2020, 1, 1), "m"), "ex_date": date(2020, 1, 1), "components": [], "manual_factor": 0.25}
    assert resolve_share_base([row], [(date(2019, 12, 31), 10.0), (date(2020, 1, 1), 10.0)]).factors == \
        [(date(2020, 1, 1), 0.25)]


def test_face_value_typo_without_a_price_move_is_ignored():
    closes = [(date(2025, 2, d), 100.0 + d) for d in range(3, 15)]
    fvs = [(date(2025, 2, 5), 10.0), (date(2025, 2, 6), 1.0), (date(2025, 2, 7), 10.0)]
    res = resolve_share_base([], closes, fvs)
    assert res.factors == [] and res.derived == []


# ---------------------------------------------------------------- stored rows: re-read, logged, rebuilt

def test_rebuild_corrects_stored_rows_with_a_revision_log(fresh_db, real):
    from marketlens.db import duck
    from marketlens.ingest import daily, store

    bars = []
    for sym in ("HAL", "BRITANNIA", "SHRIRAMFIN"):
        for d, c in real["closes"][sym]:
            bars.append({"isin": ISIN[sym], "exchange": "NSE", "date": d, "symbol": sym, "series": "EQ", "open": c,
                         "high": c, "low": c, "close": c, "last": c, "prev_close": c, "volume": 1000,
                         "turnover": c * 1000, "trades": 10, "deliv_qty": 500, "deliv_pct": 50.0})
    store.upsert_bars(pd.DataFrame(bars).drop_duplicates(["isin", "date"]), "test")
    # HAL through the loader, from the rows exactly as NSE listed them
    hal = pd.DataFrame([{"series": "EQ", "symbol": "HAL", "record_date": _date(r["record_date"]),
                         "ex_date": r["ex_date"], "purpose_raw": r["purpose"]} for r in real["rows"]["HAL"]])
    daily._load_actions(hal, {"HAL": ISIN["HAL"]}, "fixture")
    # Britannia's bonus debentures as the Phase 1 reader stored them (a 1:1 share bonus, factor 0.5)
    duck.cursor().execute(
        "INSERT INTO corporate_actions (isin, ex_date, purpose_raw, symbol, action_type, ratio_num, ratio_den, factor, "
        "factor_basis, source, status) VALUES (?, DATE '2021-05-25', 'SCH AGMT-BONUS DEBT1:1', 'BRITANNIA', 'bonus', "
        "1, 1, 0.5, 'parsed', 'nse_pr_bc', 'reported')", [ISIN["BRITANNIA"]])
    duck.cursor().executemany(
        "INSERT INTO mcap_daily (isin, date, symbol, face_value, source) VALUES (?, ?, 'SHRIRAMFIN', ?, 'nse_pr_mcap')",
        [(ISIN["SHRIRAMFIN"], d, fv) for d, fv in real["fvs"]])

    daily.rebuild_adjustment_factors()
    factors = {(r["isin"], r["ex_date"]): r["factor"] for r in duck.rows("SELECT * FROM adjustment_factors")}
    assert factors == {(ISIN["HAL"], date(2023, 9, 28)): 0.5, (ISIN["SHRIRAMFIN"], date(2025, 1, 10)): pytest.approx(0.2)}

    brit = duck.one("SELECT * FROM corporate_actions WHERE isin = ?", [ISIN["BRITANNIA"]])
    assert brit["action_type"] == "bonus_non_equity" and brit["factor"] is None and brit["adj_ex_date"] is None
    log = {(r["field"], r["old_value"], r["new_value"]) for r in duck.rows(
        "SELECT * FROM corporate_action_revisions WHERE isin = ?", [ISIN["BRITANNIA"]])}
    assert ("action_type", "bonus", "bonus_non_equity") in log and ("factor", "0.5", None) in log

    derived = duck.one("SELECT * FROM corporate_actions WHERE isin = ?", [ISIN["SHRIRAMFIN"]])
    assert derived["source"] == "nse_pr_mcap" and derived["status"] == "estimated"
    assert derived["symbol"] == "SHRIRAMFIN" and derived["adj_ex_date"] == date(2025, 1, 10)

    adj = {r["date"]: r["close"] for r in duck.rows(
        "SELECT date, close FROM price_bars_adj WHERE isin = ? AND date BETWEEN '2023-09-27' AND '2023-09-29'",
        [ISIN["HAL"]])}
    assert adj[date(2023, 9, 27)] == pytest.approx(3837.7 / 2) and adj[date(2023, 9, 28)] == 1889.15

    n_log = duck.scalar("SELECT count(*) FROM corporate_action_revisions")
    daily.rebuild_adjustment_factors()                       # idempotent: nothing more to change or log
    assert duck.scalar("SELECT count(*) FROM corporate_action_revisions") == n_log
    assert duck.scalar("SELECT count(*) FROM corporate_actions WHERE source = 'nse_pr_mcap'") == 1
