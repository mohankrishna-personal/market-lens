"""Build `screener_snapshot`: one wide row per actively traded security with every screenable
field. Rebuilt after each data load; screens then run as plain SQL over it in milliseconds.

With `as_of`, the same builder uses only prices up to that date and fundamentals filed by
that date, which is what historical (point-in-time) screens need.
"""
from __future__ import annotations

import logging
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ..calc import ratios
from ..calc import technicals as T
from ..calc.core import num
from ..calc.periods import months_between
from ..db import duck
from ..screener.fields import FIELDS
from . import fundamentals as F

log = logging.getLogger("marketlens.snapshot")

PRICE_SQL = """
WITH prim AS (
    SELECT isin,
           CASE WHEN max(CASE WHEN exchange = 'NSE' THEN date END) >= CAST(? AS DATE) - INTERVAL 14 DAY
                THEN 'NSE' ELSE 'BSE' END AS exchange
    FROM price_bars WHERE date <= CAST(? AS DATE) AND date >= CAST(? AS DATE) - INTERVAL 30 DAY GROUP BY isin
)
SELECT p.isin, p.exchange, p.date, p.close, p.high, p.low, p.volume, p.turnover, p.deliv_pct
FROM price_bars_adj p JOIN prim USING (isin, exchange)
WHERE p.date >= CAST(? AS DATE) AND p.date <= CAST(? AS DATE)
"""


def _last_valid(df: pd.DataFrame) -> pd.Series:
    return df.apply(lambda col: col.last_valid_index())


def price_block(as_of: date | None = None) -> tuple[pd.DataFrame, date | None]:
    """Technical and price fields for every security traded in the last 30 days."""
    latest = duck.scalar("SELECT max(date) FROM price_bars WHERE date <= ?", [as_of or date(2999, 1, 1)])
    if latest is None:
        return pd.DataFrame(), None
    start = latest - timedelta(days=620)
    cur = duck.cursor()
    bars = cur.execute(PRICE_SQL, [latest, latest, latest, start, latest]).df()
    if bars.empty:
        return pd.DataFrame(), latest
    exchange = bars.drop_duplicates("isin").set_index("isin")["exchange"]
    bars["date"] = pd.to_datetime(bars["date"])

    def wide(col: str) -> pd.DataFrame:
        return bars.pivot(index="date", columns="isin", values=col).sort_index()

    raw_close = wide("close")
    close = raw_close.ffill(limit=5)                       # a stock that skipped a session carries its last close
    high = wide("high").where(raw_close.notna()).fillna(close)
    low = wide("low").where(raw_close.notna()).fillna(close)
    volume, turnover, deliv = wide("volume"), wide("turnover"), wide("deliv_pct")
    sessions = len(close)
    out = pd.DataFrame(index=close.columns)
    out["exchange"] = exchange
    out["price"] = close.iloc[-1]
    out["last_trade_date"] = _last_valid(raw_close)
    if sessions >= 2:
        out["change_pct"] = (close.iloc[-1] / close.iloc[-2] - 1) * 100
    sma = {n: T.sma(close, n) for n in (20, 50, 100, 200)}
    for n, frame in sma.items():
        out[f"dma_{n}"] = frame.iloc[-1]
    out["rsi"] = T.rsi(close).iloc[-1]
    line, sig, hist = T.macd(close)
    out["macd"], out["macd_signal"], out["macd_hist"] = line.iloc[-1], sig.iloc[-1], hist.iloc[-1]
    if sessions > 221:
        now_above = sma[50].iloc[-1] > sma[200].iloc[-1]
        was_below = sma[50].iloc[-21] <= sma[200].iloc[-21]
        known = sma[200].iloc[-21].notna() & sma[50].iloc[-21].notna()
        out["golden_cross"] = (now_above & was_below).astype(float).where(known)
    for key, n in (("1w", 5), ("1m", 21), ("3m", 63), ("6m", 126), ("1y", 252)):
        if sessions > n:
            out[f"return_{key}"] = (close.iloc[-1] / close.iloc[-1 - n] - 1) * 100
    if sessions >= 245:                                     # a true 52-week window is loaded
        out["high_52w"] = high.tail(252).max()
        out["low_52w"] = low.tail(252).min()
        out["from_52w_high"] = (out["price"] / out["high_52w"] - 1) * 100
        out["volatility"] = T.volatility(close).iloc[-1]
        out["rs_rank"] = T.percentile_rank_1_99(T.rs_score(close))
        nifty = duck.cursor().execute(
            "SELECT date, close FROM index_bars WHERE index_name = 'Nifty 50' AND date >= ? AND date <= ? ORDER BY date",
            [start, latest]).df()
        if not nifty.empty:
            market = pd.Series(nifty["close"].to_numpy(), index=pd.to_datetime(nifty["date"]))
            out["beta"] = T.beta_matrix(close, market.reindex(close.index))
        out["traded_value_1y"] = turnover.tail(252).mean() / 1e7
    out["traded_value_1m"] = turnover.tail(21).mean() / 1e7
    out["volume"] = volume.iloc[-1]
    if sessions > 21:
        out["volume_ratio"] = volume.iloc[-1] / volume.iloc[-21:-1].mean()
    out["delivery_pct"] = deliv.iloc[-1]
    out["delivery_1w"] = deliv.tail(5).mean()
    out["delivery_1m"] = deliv.tail(21).mean()
    out["sessions_loaded"] = sessions
    if as_of is not None:
        _to_basis_of(out, latest)
    return out.replace([np.inf, -np.inf], np.nan), latest


PRICE_LEVEL_COLUMNS = ("price", "dma_20", "dma_50", "dma_100", "dma_200", "macd", "macd_signal", "macd_hist", "high_52w", "low_52w")


def _to_basis_of(out: pd.DataFrame, day: date) -> None:
    """`price_bars_adj` is on today's share basis (every later split and bonus applied). A point-in-time row must
    be on the share basis of `day`: price levels are divided, and share volumes multiplied, by the product of the
    adjustment factors with an ex-date after `day`. Ratios (returns, RSI, distances) are unchanged by this."""
    later = duck.cursor().execute(
        "SELECT isin, product(factor) AS f FROM adjustment_factors WHERE ex_date > ? GROUP BY isin", [day]).df()
    if later.empty:
        return
    f = later.set_index("isin")["f"].reindex(out.index)
    f = f.where(f.notna() & (f > 0), 1.0)
    for col in PRICE_LEVEL_COLUMNS:
        if col in out.columns:
            out[col] = out[col] / f
    if "volume" in out.columns:
        out["volume"] = out["volume"] * f


def _shares_and_mcap(as_of: date) -> pd.DataFrame:
    return duck.cursor().execute(
        "SELECT isin, arg_max(shares, date) AS shares, arg_max(market_cap, date) / 1e7 AS market_cap, max(date) AS mcap_date "
        "FROM mcap_daily WHERE date <= ? AND date >= CAST(? AS DATE) - INTERVAL 10 DAY GROUP BY isin", [as_of, as_of]).df().set_index("isin")


def _later_factor(as_of: date) -> dict[str, list[tuple[date, float]]]:
    out: dict[str, list[tuple[date, float]]] = {}
    for isin, ex_date, factor in duck.cursor().execute(
            "SELECT isin, ex_date, factor FROM adjustment_factors WHERE ex_date <= ? ORDER BY isin, ex_date", [as_of]).fetchall():
        out.setdefault(isin, []).append((ex_date, factor))
    return out


def factor_after(actions: list[tuple[date, float]] | None, when: date) -> float:
    """Product of split/bonus factors with ex-date after `when` (restates old share counts)."""
    f = 1.0
    for ex_date, factor in actions or []:
        if ex_date > when:
            f *= factor
    return f


def fundamentals_row(cf: F.CompanyFacts, price: float | None, shares: float | None, market_cap: float | None,
                     financial_kind: str | None, actions: list[tuple[date, float]] | None) -> dict:
    """Every fundamental screener field for one company."""
    row: dict = {}
    # Shares: NSE's published count when available, else the latest reported count restated for later actions.
    if shares is None:
        rep, rep_date = cf.reported_shares()
        if rep and rep_date:
            shares = rep / factor_after(actions, rep_date)
    if market_cap is None and price and shares:
        market_cap = price * shares / 1e7

    annual = cf.annual_periods()
    revenue_key = "interest_earned" if financial_kind in ("bank", "nbfc") and not any(
        num(cf.annual[d].get("revenue")) is not None for d in annual) else "revenue"
    sales_a = cf.series("A", revenue_key)
    pat_a = cf.series("A", "pat")
    eps_a: list[tuple[date, float | None]] = []
    for d in annual:
        rep = num(cf.annual[d].get("shares_outstanding"))
        sh = rep / factor_after(actions, d) if rep else shares
        pat = num(cf.annual[d].get("pat"))
        eps_a.append((d, pat * 1e7 / sh if pat is not None and sh else None))

    for n in (3, 5, 7, 10):
        row[f"sales_growth_{n}y"] = F.cagr(sales_a, n)[0]
        row[f"profit_growth_{n}y"] = F.cagr(pat_a, n)[0]
        row[f"eps_growth_{n}y"] = F.cagr(eps_a, n)[0]

    ctx = F.current_ctx(cf, price, shares, market_cap, financial_kind, eps_growth_3y=row["eps_growth_3y"])
    m = ratios.compute(ctx)
    val = lambda k: m[k].value if k in m else None  # noqa: E731
    for key in ("market_cap", "enterprise_value", "pe", "pb", "ps", "peg", "ev_ebitda", "ev_sales", "p_fcf", "p_cfo",
                "earnings_yield", "eps", "opm", "ebitda_margin", "npm", "roe", "roce", "roic", "roa", "debt_to_equity",
                "net_debt_to_ebitda", "interest_coverage", "current_ratio", "quick_ratio", "asset_turnover",
                "debtor_days", "inventory_days", "payable_days", "cash_conversion_cycle", "fcf", "cfo_to_pat",
                "fcf_margin", "dividend_yield", "dividend_payout", "nim"):
        row[key] = val(key)
    row["book_value"] = val("bvps")
    row["sales"] = ratios.resolve(ctx.pl, revenue_key)
    row["operating_profit"] = ratios.resolve(ctx.pl, "operating_profit")
    row["ebitda"] = ratios.resolve(ctx.pl, "ebitda")
    row["pat"] = ratios.resolve(ctx.pl, "pat")
    row["debt"] = num(ctx.bs.get("borrowings"))
    row["cash"] = num(ctx.bs.get("cash"))
    row["cfo"] = num(ctx.cf.get("cfo"))

    # Year-on-year growth: TTM vs the prior TTM when eight quarters exist, else latest year vs the year before.
    prior = cf.ttm_prior()
    _, _, kind = cf.ttm()
    if kind == "TTM" and prior.get(revenue_key) is not None:
        from ..calc.core import growth_pct
        row["sales_growth"] = growth_pct(row["sales"], prior.get(revenue_key))[0]
        row["profit_growth"] = growth_pct(row["pat"], prior.get("pat"))[0]
    else:
        row["sales_growth"] = F.yoy(sales_a)[0]
        row["profit_growth"] = F.yoy(pat_a)[0]

    # Latest / preceding year
    if annual:
        last = annual[-1]
        row["sales_last_year"] = ratios.resolve(cf.annual[last], revenue_key)
        row["pat_last_year"] = num(cf.annual[last].get("pat"))
        for d in annual:
            if months_between(d, last) == 12 and d < last:
                row["sales_preceding_year"] = ratios.resolve(cf.annual[d], revenue_key)
                row["pat_preceding_year"] = num(cf.annual[d].get("pat"))

    # Quarterly
    quarters = cf.quarter_periods()
    if quarters:
        lq = quarters[-1]

        def q_opm(d: date) -> float | None:
            items = cf.quarterly[d]
            op, rev = ratios.resolve(items, "operating_profit"), ratios.resolve(items, "revenue")
            return op / rev * 100 if op is not None and rev else None

        row["sales_latest_quarter"] = ratios.resolve(cf.quarterly[lq], revenue_key)
        row["pat_latest_quarter"] = num(cf.quarterly[lq].get("pat"))
        row["opm_latest_quarter"] = q_opm(lq)
        for d in quarters:
            gap = months_between(d, lq)
            if d < lq and gap == 3:
                row["sales_preceding_quarter"] = ratios.resolve(cf.quarterly[d], revenue_key)
                row["pat_preceding_quarter"] = num(cf.quarterly[d].get("pat"))
                row["opm_preceding_quarter"] = q_opm(d)
            if d < lq and gap == 12:
                row["sales_preceding_year_quarter"] = ratios.resolve(cf.quarterly[d], revenue_key)
                row["pat_preceding_year_quarter"] = num(cf.quarterly[d].get("pat"))
                row["opm_preceding_year_quarter"] = q_opm(d)
        sales_q = cf.series("Q", revenue_key)
        pat_q = cf.series("Q", "pat")
        row["sales_growth_qtr_yoy"] = F.yoy(sales_q)[0]
        row["profit_growth_qtr_yoy"] = F.yoy(pat_q)[0]
        row["sales_growth_qoq"] = F.qoq(sales_q)[0]
        row["profit_growth_qoq"] = F.qoq(pat_q)[0]
        a, b = row.get("opm_latest_quarter"), row.get("opm_preceding_year_quarter")
        row["opm_change_qtr_yoy"] = a - b if a is not None and b is not None else None
        row["latest_quarter"] = lq

    # Multi-year averages of yearly ratios
    yearly: dict[str, list[float | None]] = {"roe": [], "roce": [], "opm": []}
    for d in annual[-10:]:
        ym = ratios.compute(F.annual_ctx(cf, d, financial_kind))
        for k in yearly:
            yearly[k].append(ym[k].value)
    for k, values in yearly.items():
        for n in (3, 5, 10):
            row[f"{k}_{n}y"] = F.average(values, n)

    row["basis"] = cf.basis
    row["fund_source"] = cf.source_label()
    row["fund_status"] = cf.status()
    row["pl_period"] = ctx.pl_period
    row["annual_years"] = len(annual)
    row["shares"] = shares
    return row


def build_frame(as_of: date | None = None) -> tuple[pd.DataFrame, date | None]:
    prices, latest = price_block(as_of)
    if latest is None or prices.empty:
        return pd.DataFrame(), latest
    secs = duck.cursor().execute(
        "SELECT isin, nse_symbol, bse_code, bse_symbol, name, instrument, industry AS nse_industry, sector, "
        "sub_industry, is_financial, financial_kind, status FROM securities").df().set_index("isin")
    mcap = _shares_and_mcap(latest)
    facts = F.load_all(as_of)
    actions = _later_factor(latest)
    from . import ownership, scores

    events = scores.EventContext.load(as_of=as_of)
    year_ends = scores.year_end_prices(latest, actions)
    five_years_ago = scores.price_five_years_ago(latest, actions)
    holdings = ownership.latest_for_all(as_of)
    any_basis = F.latest_reported() if as_of is None else {}
    rows = []
    for isin in prices.index:
        cf = facts.get(isin)
        price = num(prices.at[isin, "price"])
        sh = num(mcap.at[isin, "shares"]) if isin in mcap.index else None
        mc = num(mcap.at[isin, "market_cap"]) if isin in mcap.index else None
        kind = secs.at[isin, "financial_kind"] if isin in secs.index else None
        kind = kind if isinstance(kind, str) else None
        if cf is not None:
            try:
                row = fundamentals_row(cf, price, sh, mc, kind, actions.get(isin))
            except Exception:
                log.exception("snapshot row failed for %s", isin)
                row = {}
            try:
                row.update(scores.company_extras(isin, cf, row.get("market_cap") or mc, kind, actions.get(isin), events,
                                                 year_ends.get(isin), row.get("pe"), any_basis.get(isin)))
            except Exception:
                log.exception("snapshot scores failed for %s", isin)
        else:
            row = {}
        if row.get("market_cap") is None:
            row["market_cap"] = mc
        own = holdings.get(isin)
        if own:
            row.update(promoter_holding=own.get("promoter"), fii_holding=own.get("fii"), dii_holding=own.get("dii"),
                       public_holding=own.get("public"), pledged_pct=own.get("pledged"), promoter_change=own.get("promoter_change"),
                       fii_change=own.get("fii_change"), dii_change=own.get("dii_change"))
        then = five_years_ago.get(isin)
        if price and then and then > 0:
            row["price_cagr_5y"] = ((price / then) ** (1 / 5.0) - 1) * 100
        row["isin"] = isin
        rows.append(row)
    fund = pd.DataFrame(rows).set_index("isin")
    df = prices.join(fund, how="left").join(secs, how="left")
    df["symbol"] = df["nse_symbol"].where(df["exchange"] == "NSE", df["bse_symbol"]).fillna(df["nse_symbol"]).fillna(df["bse_symbol"])
    df["industry"] = df["sub_industry"].fillna(df["nse_industry"])
    df["sector"] = df["sector"].fillna(df["nse_industry"])
    df["is_financial"] = df["is_financial"].fillna(False).astype(float)
    df["is_sme"] = (df["instrument"] == "sme").astype(float)
    missing = {key: (np.nan if f.kind == "number" else None) for key, f in FIELDS.items() if key not in df.columns}
    if missing:
        df = pd.concat([df, pd.DataFrame(missing, index=df.index)], axis=1)
    df = df.copy()
    numeric = [k for k, f in FIELDS.items() if f.kind == "number"]
    cleaned = df[numeric].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    df = pd.concat([df.drop(columns=numeric), cleaned], axis=1).reset_index()
    try:
        df = scores.apply_scores(df, write=as_of is None)
    except Exception:
        log.exception("scorecard ranking failed; the snapshot is kept without scores")
    return df, latest


EXTRA_COLUMNS = ["isin", "exchange", "nse_symbol", "bse_code", "bse_symbol", "instrument", "financial_kind",
                 "basis", "fund_source", "fund_status", "pl_period", "annual_years", "last_trade_date",
                 "latest_quarter", "shares", "sessions_loaded"]


def write_table(df: pd.DataFrame, table: str = "screener_snapshot") -> int:
    cur = duck.cursor()
    numeric = [k for k, f in FIELDS.items() if f.kind == "number"]
    text = [k for k, f in FIELDS.items() if f.kind == "text"]
    frame = df.copy()
    absent = {c: (np.nan if c in numeric else None) for c in [*EXTRA_COLUMNS, *numeric, *text] if c not in frame.columns}
    if absent:
        frame = pd.concat([frame, pd.DataFrame(absent, index=frame.index)], axis=1)
    for col in ("last_trade_date", "latest_quarter"):
        frame[col] = pd.to_datetime(frame[col], errors="coerce")
    for col in ("annual_years", "shares", "sessions_loaded"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce").astype("float64")
    for col in numeric:
        frame[col] = frame[col].astype("float64")
    for col in text + ["isin", "exchange", "nse_symbol", "bse_code", "bse_symbol", "instrument", "financial_kind",
                       "basis", "fund_source", "fund_status", "pl_period"]:
        frame[col] = frame[col].astype("object").where(frame[col].notna(), None)
    cur.register("snap_df", frame)
    selects = [f'CAST("{c}" AS VARCHAR) AS "{c}"' for c in
               ["isin", "exchange", "nse_symbol", "bse_code", "bse_symbol", "instrument", "financial_kind", "basis",
                "fund_source", "fund_status", "pl_period", *text]]
    selects += [f'CAST("{c}" AS DATE) AS "{c}"' for c in ("last_trade_date", "latest_quarter")]
    selects += [f'CASE WHEN isnan("{c}") THEN NULL ELSE "{c}" END AS "{c}"' for c in
                ["annual_years", "shares", "sessions_loaded", *numeric]]
    cur.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT {', '.join(selects)} FROM snap_df")
    cur.unregister("snap_df")
    return len(frame)


def rebuild() -> int:
    started = time.time()
    df, latest = build_frame()
    cur = duck.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS snapshot_meta (as_of DATE, built_at TIMESTAMP, rows BIGINT, seconds DOUBLE)")
    if df.empty:
        return 0
    n = write_table(df)
    cur.execute("DELETE FROM snapshot_meta")
    cur.execute("INSERT INTO snapshot_meta VALUES (?, ?, ?, ?)", [latest, duck.now(), n, time.time() - started])
    from ..db import sqlite

    sqlite.set_setting("snapshot_dirty", False)
    log.info("screener snapshot rebuilt: %d rows as of %s in %.1fs", n, latest, time.time() - started)
    return n


def ensure() -> None:
    """Make sure a snapshot table with every screener column exists, so queries never hit a missing
    table or column. A table built by an earlier version gets its new columns added empty, and a
    rebuild is requested (the job runner does it in the background at launch)."""
    exists = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    if not exists:
        rebuild()
        exists = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
        if not exists:
            write_table(pd.DataFrame(columns=["isin"]))
        return
    have = {r["column_name"] for r in duck.rows(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'screener_snapshot'")}
    missing = [(k, "DOUBLE" if f.kind == "number" else "VARCHAR") for k, f in FIELDS.items() if k not in have]
    missing += [(k, "DATE" if k in ("last_trade_date", "latest_quarter") else
                 "DOUBLE" if k in ("annual_years", "shares", "sessions_loaded") else "VARCHAR")
                for k in EXTRA_COLUMNS if k not in have]
    if missing:
        cur = duck.cursor()
        for key, sql_type in missing:
            cur.execute(f'ALTER TABLE screener_snapshot ADD COLUMN "{key}" {sql_type}')
        from ..db import sqlite

        sqlite.set_setting("snapshot_dirty", True)
        log.info("screener snapshot gained %d new columns; a rebuild is queued", len(missing))
