"""Group indices and stages by hand, and the /api/sector-stages service over a small made-up market."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from marketlens.calc import stages as S


def _days(n: int, end: str = "2026-12-24") -> pd.DatetimeIndex:
    return pd.bdate_range(end=end, periods=n)


def test_equal_and_value_weighted_index_by_hand():
    d = _days(3)
    closes = pd.DataFrame({"A": [100, 110, 110], "B": [50, 50, 55], "C": [10, 9, 9]}, index=d, dtype=float)
    r = S.member_returns(closes)
    # Day 2: (10% + 0% - 10%) / 3 = 0; day 3: (0 + 10% + 0) / 3 = 3.3333%
    assert S.group_index(r).tolist() == pytest.approx([100, 100, 103.333333])
    # Values at the previous close, 1, 2 and 10 shares: day 2 = (100x10% + 100x0 - 100x10%) / 300 = 0; day 3 = 100x10% / (110+100+90)
    values = closes.shift(1) * pd.Series({"A": 1, "B": 2, "C": 10})
    assert S.group_index(r, values).tolist() == pytest.approx([100, 100, 103.333333])
    heavy = closes.shift(1) * pd.Series({"A": 1, "B": 20, "C": 10})
    assert S.group_index(r, heavy).iloc[-1] == pytest.approx(100 * (1 + 100 / 1200))       # day 3: 1000 x 10% / (110 + 1000 + 90)


def test_breaks_gaps_and_too_few_members():
    d = _days(12)
    closes = pd.DataFrame({k: np.full(12, 100.0) for k in "ABC"}, index=d)
    closes.loc[d[6]:, "A"] = 50.0                                    # an unadjusted corporate action, not a fall
    assert S.group_index(S.member_returns(closes)).iloc[-1] == pytest.approx(100 * (1 - 0.5 / 3))
    assert S.group_index(S.member_returns(closes, {"A": [d[6].date()]}), min_members=2).iloc[-1] == pytest.approx(100)
    # That day has only two returns: with a minimum of three the index restarts after it instead of bridging it.
    late = S.group_index(S.member_returns(closes, {"A": [d[6].date()]}))
    assert late.index[0] == d[6] and late.iloc[0] == 100
    # A short halt keeps the last close and its move is counted on the day trading resumes.
    halt = pd.DataFrame({k: np.full(12, 100.0) for k in "ABC"}, index=d)
    halt.loc[d[3]:d[5], "A"] = np.nan
    halt.loc[d[6]:, "A"] = 130.0
    assert S.group_index(S.member_returns(halt)).iloc[-1] == pytest.approx(110)
    assert S.group_index(S.member_returns(closes[["A", "B"]])).empty


def test_classify_rules():
    assert S.classify(110, 100, 2, None) == 2 and S.classify(90, 100, -2, 2) == 4
    assert S.classify(95, 100, 2, 2) == 3 and S.classify(110, 100, 0.5, 2) == 3 and S.classify(90, 100, 0, 3) == 3
    assert S.classify(110, 100, -2, 4) == 1 and S.classify(110, 100, 0.5, 1) == 1
    assert S.classify(110, 100, 0.5, None) is None                       # a base and a top look the same without history
    assert S.classify(110, 100, 1.0, 4) == 1                              # exactly +1% still counts as flat
    assert S.classify(float("nan"), 100, 2, 4) == 4


def _path(*legs: tuple[int, float]) -> pd.Series:
    steps = np.concatenate([np.full(n, g) for n, g in legs])
    return pd.Series(100 * np.cumprod(1 + steps), index=_days(len(steps)))


def test_full_cycle_visits_the_stages_in_order():
    t = S.weekly_stages(_path((300, 0.002), (200, 0.0), (250, -0.002), (200, 0.0), (250, 0.002)))
    order = [s for i, s in enumerate(t["stage"]) if s is not None and (i == 0 or s != t["stage"].iloc[i - 1])]
    assert order == [2, 3, 4, 1, 2]


def test_current_stage_counts_weeks_and_says_when_it_cannot_tell():
    up = S.current_stage(_path((400, 0.001)))
    assert up["stage"] == 2 and up["at_least"] is True and up["slope_pct"] == pytest.approx((1.001 ** 20 - 1) * 100)
    assert up["distance_pct"] > 0
    turn = S.current_stage(_path((400, 0.002), (60, -0.004)))
    assert turn["stage"] in (3, 4) and turn["at_least"] is False and turn["weeks"] >= 1
    short = S.current_stage(_path((100, 0.002)))
    assert short["stage"] is None and "170 sessions" in short["reason"]
    flat = S.current_stage(_path((400, 0.0)))
    assert flat["stage"] is None and "cannot be told" in flat["reason"]
    assert S.current_stage(pd.Series(dtype=float))["stage"] is None


def test_week_ends_use_the_last_session_and_the_latest_day():
    d = pd.DatetimeIndex(["2026-12-16", "2026-12-17", "2026-12-21", "2026-12-23"])
    assert list(S.week_ends(d)) == [d[1], d[3]]


@pytest.fixture()
def market(fresh_db):
    from marketlens.db import duck

    days = _days(700)
    cur = duck.cursor()
    snap = []
    groups = {"Up Sector": ("Up Industry", 0.002), "Down Sector": ("Down Industry", -0.002), "Tiny": ("Tiny Industry", 0.001)}
    bars = []
    for sector, (industry, g) in groups.items():
        for k in range(1 if sector == "Tiny" else 3):
            isin = f"INE{sector[0]}{k:08d}"
            cur.execute("INSERT INTO securities (isin, nse_symbol, name, industry, sub_industry) VALUES (?, ?, ?, ?, ?)",
                        [isin, f"{sector[0]}{k}", f"{sector} {k}", sector, industry])
            closes = 100 * (1 + g) ** np.arange(len(days))
            bars += [(isin, "NSE", d.date(), "EQ", float(c)) for d, c in zip(days, closes, strict=True)]
            snap.append((isin, f"{sector[0]}{k}", f"{sector} {k}", sector, industry, "equity", float(closes[-1]), 1000.0))
    frame = pd.DataFrame(bars, columns=["isin", "exchange", "date", "series", "close"])
    cur.register("f", frame)
    cur.execute("INSERT INTO price_bars (isin, exchange, date, series, close) SELECT * FROM f")
    idx = pd.DataFrame({"index_name": "Nifty 500", "date": [d.date() for d in days], "close": 1000.0})
    cur.register("x", idx)
    cur.execute("INSERT INTO index_bars (index_name, date, close) SELECT * FROM x")
    cur.register("s", pd.DataFrame(snap, columns=["isin", "symbol", "name", "nse_industry", "industry", "instrument", "price", "market_cap"]))
    cur.execute("CREATE TABLE screener_snapshot AS SELECT * FROM s")
    cur.execute("CREATE TABLE snapshot_meta AS SELECT DATE '2026-12-24' AS as_of")
    return days


@pytest.mark.parametrize("weight", ["equal", "cap"])
def test_service_table(market, weight):
    from marketlens.services import sector_stages

    r = sector_stages.table("sector", weight, "1y")
    assert r["available"] and r["as_of"] == "2026-12-24" and r["benchmark_return"] == 0
    assert [g["name"] for g in r["groups"]] == ["Up Sector", "Down Sector"] and [t["name"] for t in r["too_small"]] == ["Tiny"]
    up, down = r["groups"]
    assert (up["stage"], up["up"], up["down"]) == (2, 3, 0) and (down["stage"], down["up"], down["down"]) == (4, 0, 3)
    n = int((market > pd.Timestamp("2025-12-24")).sum())
    assert up["return_pct"] == pytest.approx((1.002 ** n - 1) * 100) == pytest.approx(up["vs_benchmark"])
    assert up["points"][0] == ["2025-12-24", 100.0, pytest.approx(up["points"][0][2]), 100.0]
    assert up["points"][-1][1] == pytest.approx(100 + up["return_pct"], abs=0.01)          # the line and the printed return agree
    assert up["members"][0]["return_pct"] == pytest.approx(up["return_pct"])
    # Longer than the history: no return and no benchmark claim, but the line that exists is still drawn.
    long = sector_stages.table("industry", weight, "5y")["groups"][0]
    assert long["return_pct"] is None and long["vs_benchmark"] is None and len(long["points"]) > 100


def test_service_without_data_and_bad_arguments(fresh_db):
    from marketlens.services import sector_stages

    assert sector_stages.table()["available"] is False
    with pytest.raises(ValueError):
        sector_stages.table("sector", "equal", "9y")


def test_new_prices_rebuild_the_table(market):
    from marketlens.db import duck
    from marketlens.services import sector_stages

    assert sector_stages.table()["as_of"] == "2026-12-24"
    duck.cursor().execute("INSERT INTO price_bars (isin, exchange, date, series, close) SELECT isin, 'NSE', DATE '2026-12-28', 'EQ', close "
                          "FROM price_bars WHERE date = DATE '2026-12-24'")
    assert sector_stages.table()["as_of"] == date(2026, 12, 28).isoformat()


def test_group_return_is_the_change_in_total_value():
    # 100 -> 300 and 100 -> 100: the pair went from 200 to 400, +100%. Weighting by today's size would say +150%.
    assert S.group_return([200, 0], [300, 100]) == pytest.approx(100)
    # 100 -> 50 and 300 -> 330: 400 to 380
    assert S.group_return([-50, 10], [50, 330]) == pytest.approx(-5)
    # Missing returns or values leave the company out; nothing usable is None, not zero.
    assert S.group_return([200, 0, None, 50], [300, 100, 500, None]) == pytest.approx(100)
    assert S.group_return([None], [100]) is None and S.group_return([-100], [100]) is None and S.group_return([], []) is None


def test_sectors_page_uses_starting_values(monkeypatch):
    from marketlens.services import sectors

    cols = {c: [np.nan] * 3 for c in [*sectors.MEDIANS, *sectors.TABLE_COLUMNS, "dma_200", "pat", "sales"]}
    df = pd.DataFrame({**cols, **{c: [200.0, 0.0, 0.0] for c in sectors.RETURNS}, "market_cap": [300.0, 100.0, 200.0],
                       "nse_industry": ["A", "A", "B"], "isin": ["I1", "I2", "I3"], "symbol": ["S1", "S2", "S3"], "industry": ["x", "x", "y"],
                       "name": ["n1", "n2", "n3"], "financial_kind": None})
    monkeypatch.setattr(sectors, "_have_snapshot", lambda: True)
    monkeypatch.setattr(sectors, "_frame", lambda: df)
    monkeypatch.setattr(sectors, "_index_returns", dict)
    monkeypatch.setattr(sectors.duck, "one", lambda *_: None)
    days = [{"date": d.date()} for d in _days(253)][::-1]
    monkeypatch.setattr(sectors.duck, "rows", lambda *_: days)
    monkeypatch.setattr("marketlens.services.pead.price_breaks", lambda *_: {})
    r = sectors.overview()
    a = next(s for s in r["sectors"] if s["name"] == "A")
    assert a["return_1y"] == pytest.approx(100) and r["benchmark"]["return_1y"] == pytest.approx(50)
    assert a["return_1y_vs_market"] == pytest.approx(50)

    # A demerger 100 sessions ago: S1 is left out of the 6-month and 1-year returns only, and is named.
    monkeypatch.setattr("marketlens.services.pead.price_breaks", lambda *_: {"I1": [{"date": days[99]["date"]}]})
    r = sectors.overview()
    a = next(s for s in r["sectors"] if s["name"] == "A")
    assert a["return_3m"] == pytest.approx(100) and a["return_6m"] == 0 and a["return_1y"] == 0
    assert "S1" in r["note"] and "S2" not in r["note"]
    one = sectors.sector("A")
    assert one["summary"]["return_1y"] == 0 and "S1" in one["note"] and "S1" not in sectors.sector("B")["note"]
    assert next(x for x in one["rows"] if x["symbol"] == "S1")["return_1y"] == 200          # the company's own row is untouched
    # The session of the event itself decides: 63 sessions ago is inside 3 months, 64 is not.
    for back, expected in ((62, 0), (63, 100)):
        monkeypatch.setattr("marketlens.services.pead.price_breaks", lambda *_, b=back: {"I1": [{"date": days[b]["date"]}]})
        assert next(s for s in sectors.overview()["sectors"] if s["name"] == "A")["return_3m"] == pytest.approx(expected)
