"""Company page data: header, price series with indicators, statements, ratios and peers."""
from __future__ import annotations

import re
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ..calc import catalogue, ratios
from ..calc import technicals as T
from ..calc.core import cagr_pct, growth_pct, num
from ..calc.periods import fiscal_label, months_between, period_label
from ..db import duck
from ..screener.fields import FIELDS
from . import fundamentals as F
from .snapshot import factor_after

ISIN_RE = re.compile(r"^IN[A-Z0-9]{10}$")

ADJUSTMENT_NOTE = ("Prices are adjusted for splits and bonuses. Dividends, rights issues and demergers are shown "
                   "as markers but do not adjust the series (price return).")


def preferred_basis() -> str | None:
    """My choice in Settings (consolidated by default)."""
    from ..db import sqlite

    value = sqlite.get_setting("default_basis")
    return value if value in ("C", "S") else None


def resolve_id(ident: str) -> str | None:
    """Accepts an ISIN (current or superseded), an NSE symbol or a BSE scrip code."""
    key = ident.strip().upper()
    if not key:
        return None
    if ISIN_RE.match(key):
        hit = duck.scalar("SELECT isin FROM securities WHERE isin = ?", [key])
        if hit:
            return hit
        return duck.scalar("SELECT isin FROM isin_aliases WHERE old_isin = ?", [key])
    hit = duck.scalar("SELECT isin FROM securities WHERE nse_symbol = ? ORDER BY last_seen DESC NULLS LAST LIMIT 1", [key])
    if hit:
        return hit
    hit = duck.scalar("SELECT isin FROM securities WHERE bse_code = ? OR bse_symbol = ? ORDER BY last_seen DESC NULLS LAST LIMIT 1", [key, key])
    if hit:
        return hit
    return duck.scalar("SELECT isin FROM symbol_history WHERE symbol = ? ORDER BY last_date DESC LIMIT 1", [key])


def primary_exchange(isin: str) -> str | None:
    row = duck.one(
        "SELECT max(CASE WHEN exchange = 'NSE' THEN date END) AS nse, max(CASE WHEN exchange = 'BSE' THEN date END) AS bse "
        "FROM price_bars WHERE isin = ?", [isin])
    if not row or (row["nse"] is None and row["bse"] is None):
        return None
    if row["nse"] is not None and (row["bse"] is None or row["nse"] >= row["bse"] - timedelta(days=14)):
        return "NSE"
    return "BSE"


def _clean(values) -> list:
    """NaN/Infinity -> None, numpy scalars -> Python floats (JSON-safe)."""
    out: list = []
    for v in values:
        if v is None:
            out.append(None)
            continue
        f = float(v)
        out.append(None if not np.isfinite(f) else round(f, 4))
    return out


def _m(value, unit: str, **kw) -> dict:
    v = num(value)
    return {"v": v, "unit": unit, **({k: x for k, x in kw.items() if x is not None})}


# ----------------------------------------------------------------------------- header

def header(isin: str) -> dict | None:
    sec = duck.one("SELECT * FROM securities WHERE isin = ?", [isin])
    if sec is None:
        return None
    exchange = primary_exchange(isin)
    out: dict = {
        "isin": isin, "name": sec["name"], "nse_symbol": sec["nse_symbol"], "bse_code": sec["bse_code"],
        "bse_symbol": sec["bse_symbol"], "series": sec["series"], "instrument": sec["instrument"],
        "status": sec["status"], "sector": sec["sector"] or sec["industry"],
        "industry": sec["sub_industry"] or sec["industry"], "nse_industry": sec["industry"],
        "classification_source": sec["classification_source"], "is_financial": bool(sec["is_financial"]),
        "financial_kind": sec["financial_kind"], "listing_date": sec["listing_date"].isoformat() if sec["listing_date"] else None,
        "face_value": num(sec["face_value"]), "summary": sec["summary"],
        "summary_source": "Yahoo Finance company profile" if sec["summary"] else None, "website": sec["website"],
        "exchange": exchange, "freshness": "end-of-day", "red_flags": None, "scorecard": None,
        "red_flags_note": None,
    }
    try:
        from . import overview as overview_service
        from . import scores as score_service

        summary = score_service.header_summary(isin)
        out["scorecard"] = summary["scorecard"]
        out["red_flags_note"] = summary["note"]
        if sec["instrument"] in ("equity", "sme"):
            out["red_flags"] = [{"id": f["id"], "title": f["title"], "severity": f["severity"], "why": f["why"], "period": f["period"]}
                                for f in score_service.fired_flags(isin)]
            out["business_from_filings"] = overview_service.business_from_filings(isin)
    except Exception:                                   # scores must never take the header down
        import logging

        logging.getLogger("marketlens.company").exception("header scores failed for %s", isin)
        out["red_flags_note"] = "Scores could not be computed just now."
    if exchange is None:
        out["price"] = _m(None, "INR", reason="no price bars loaded for this security")
        return out
    bars = duck.cursor().execute(
        "SELECT date, close, high, low, volume, deliv_pct, close_unadjusted, source, retrieved_at FROM price_bars_adj "
        "WHERE isin = ? AND exchange = ? ORDER BY date DESC LIMIT 260", [isin, exchange]).fetchall()
    last = bars[0]
    last_date: date = last[0]
    prev_close = bars[1][1] if len(bars) > 1 else None
    source = f"{exchange} bhavcopy ({last[7]})"
    out["as_of"] = last_date.isoformat()
    out["as_of_label"] = f"End of day, {last_date.strftime('%d %b %Y')} ({exchange})"
    out["retrieved_at"] = last[8].isoformat() + "Z" if last[8] else None
    out["price"] = _m(last[1], "INR", source=source, period=last_date.isoformat(), status="reported")
    out["prev_close"] = _m(prev_close, "INR", source=source)
    change = None if prev_close in (None, 0) else last[1] - prev_close
    out["change"] = _m(change, "INR")
    out["change_pct"] = _m(None if change is None else change / prev_close * 100, "pct",
                           reason=None if change is not None else "previous session not loaded")
    out["volume"] = _m(last[4], "count", source=source)
    out["delivery_pct"] = _m(last[5], "pct", source=source, formula_id="delivery_pct",
                             reason=None if last[5] is not None else "the exchange did not publish delivery data for this session")
    year_ago = last_date - timedelta(days=365)
    window = [b for b in bars if b[0] >= year_ago]
    first_loaded = bars[-1][0]
    complete = first_loaded <= year_ago + timedelta(days=7) or (sec["listing_date"] is not None and sec["listing_date"] >= year_ago)
    reason = None if complete else "price history for the full year is still loading"
    out["high_52w"] = _m(max(b[2] for b in window) if complete else None, "INR", reason=reason)
    out["low_52w"] = _m(min(b[3] for b in window) if complete else None, "INR", reason=reason)

    mcap_row = duck.one("SELECT date, shares, market_cap FROM mcap_daily WHERE isin = ? ORDER BY date DESC LIMIT 1", [isin])
    cf = F.load_company(isin, prefer=preferred_basis())
    shares = mcap = None
    mcap_source = None
    if mcap_row and mcap_row["date"] >= last_date - timedelta(days=10):
        shares, mcap = mcap_row["shares"], mcap_row["market_cap"] / 1e7
        mcap_source = f"NSE daily market-cap file, {mcap_row['date'].isoformat()}"
    elif cf is not None:
        rep, rep_date = cf.reported_shares()
        if rep and rep_date:
            acts = [(r["ex_date"], r["factor"]) for r in duck.rows(
                "SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin])]
            shares = rep / factor_after(acts, rep_date)
            mcap = last[1] * shares / 1e7
            mcap_source = f"latest close x shares reported as of {rep_date.isoformat()} ({cf.source_label()})"
    out["market_cap"] = _m(mcap, "INR_CR", source=mcap_source, formula_id="market_cap",
                           status="reported" if mcap_row else "estimated",
                           reason=None if mcap is not None else "shares outstanding are not available for this security")
    out["shares"] = _m(shares, "count", source=mcap_source)
    out["basis"] = cf.basis if cf else None
    out["bases_available"] = cf.bases_available if cf else []
    out["fundamentals_source"] = cf.source_label() if cf else None
    out["fundamentals_status"] = cf.status() if cf else None
    from . import refresh

    out["fundamentals_retrieved_at"] = refresh.retrieved_at(isin) if cf else None
    out["refreshable"] = sec["instrument"] in ("equity", "sme") and bool(sec["nse_symbol"] or sec["bse_code"])
    out["refresh_source"] = refresh.SOURCE_LABEL
    if cf is not None:
        ctx = F.current_ctx(cf, last[1], shares, mcap, sec["financial_kind"])
        metrics = ratios.compute(ctx)
        out["enterprise_value"] = metrics["enterprise_value"].to_dict()
        keys = (["pe", "pb", "roe", "roa", "nim", "dividend_yield", "eps", "bvps"] if ctx.is_lender else
                ["pe", "pb", "roce", "roe", "debt_to_equity", "dividend_yield", "eps", "bvps", "opm", "ev_ebitda"])
        out["key_ratios"] = {k: metrics[k].to_dict() for k in keys if k in metrics}
    else:
        out["enterprise_value"] = _m(None, "INR_CR", reason="no financial statements loaded for this company yet")
        out["key_ratios"] = {}
    return out


# ----------------------------------------------------------------------------- prices

INDICATORS = ["sma20", "sma50", "sma100", "sma200", "ema20", "ema50", "ema100", "ema200", "bb", "rsi", "macd",
              "atr", "adx", "supertrend", "vwap"]


def prices(isin: str, tf: str = "D", adjusted: bool = True, indicators: list[str] | None = None,
           exchange: str | None = None, benchmark: str | None = None) -> dict:
    exchange = exchange if exchange in ("NSE", "BSE") else primary_exchange(isin)
    if exchange is None:
        return {"t": [], "meta": {"reason": "no price bars loaded for this security"}}
    table = "price_bars_adj" if adjusted else "price_bars"
    df = duck.cursor().execute(
        f"SELECT date, open, high, low, close, volume, deliv_qty, deliv_pct, turnover FROM {table} "
        f"WHERE isin = ? AND exchange = ? ORDER BY date", [isin, exchange]).df()
    if df.empty:
        return {"t": [], "meta": {"reason": f"no {exchange} bars loaded for this security"}}
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date")
    for col in ("open", "high", "low", "close", "volume", "deliv_qty", "deliv_pct", "turnover"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    if tf in ("W", "M"):
        df = T.resample_ohlcv(df, tf)
    close, high, low, volume = df["close"], df["high"], df["low"], df["volume"]
    ind: dict[str, list] = {}
    for name in indicators or []:
        if name.startswith("sma") and name[3:].isdigit():
            ind[name] = _clean(T.sma(close, int(name[3:])))
        elif name.startswith("ema") and name[3:].isdigit():
            ind[name] = _clean(T.ema(close, int(name[3:])))
        elif name == "bb":
            mid, up, lo = T.bollinger(close)
            ind["bb_mid"], ind["bb_upper"], ind["bb_lower"] = _clean(mid), _clean(up), _clean(lo)
        elif name == "rsi":
            ind["rsi"] = _clean(T.rsi(close))
        elif name == "macd":
            line, sig, hist = T.macd(close)
            ind["macd"], ind["macd_signal"], ind["macd_hist"] = _clean(line), _clean(sig), _clean(hist)
        elif name == "atr":
            ind["atr"] = _clean(T.atr(high, low, close))
        elif name == "adx":
            a, p, m = T.adx(high, low, close)
            ind["adx"], ind["plus_di"], ind["minus_di"] = _clean(a), _clean(p), _clean(m)
        elif name == "supertrend":
            line, direction = T.supertrend(high, low, close)
            ind["supertrend"], ind["supertrend_dir"] = _clean(line), _clean(direction)
        elif name == "vwap":
            ind["vwap"] = _clean(T.rolling_vwap(high, low, close, volume))
    out: dict = {
        "t": [d.strftime("%Y-%m-%d") for d in df.index],
        "o": _clean(df["open"]), "h": _clean(high), "l": _clean(low), "c": _clean(close),
        "v": _clean(volume), "dp": _clean(df["deliv_pct"]),
        "ind": ind,
    }
    actions = duck.rows(
        "SELECT ex_date, action_type, purpose_raw, factor, dividend_amount, ratio_num, ratio_den, adj_ex_date, adj_note "
        "FROM corporate_actions WHERE isin = ? ORDER BY ex_date", [isin])
    markers: dict[tuple, dict] = {}       # NSE lists an action on several days: one marker per date and text
    for a in actions:
        if a["action_type"] == "other":
            continue
        day = (a["adj_ex_date"] or a["ex_date"]).isoformat()
        markers.setdefault((day, a["purpose_raw"]), {
            "date": day, "type": a["action_type"], "label": a["purpose_raw"],
            "factor": num(a["factor"]), "dividend": num(a["dividend_amount"]),
            "adjusts_price": a["adj_ex_date"] is not None, "note": a["adj_note"]})
    out["markers"] = list(markers.values())
    if benchmark:
        idx = duck.cursor().execute(
            "SELECT date, close FROM index_bars WHERE index_name = ? AND date >= ? ORDER BY date",
            [benchmark, df.index[0].date()]).df()
        if not idx.empty:
            series = pd.Series(idx["close"].to_numpy(), index=pd.to_datetime(idx["date"]))
            if tf in ("W", "M"):
                series = series.resample({"W": "W-FRI", "M": "ME"}[tf]).last()
                series.index = df.index[df.index.searchsorted(series.index, side="right").clip(1, len(df.index)) - 1]
                series = series[~series.index.duplicated(keep="last")]
            out["benchmark"] = {"name": benchmark, "c": _clean(series.reindex(df.index))}
    out["meta"] = {
        "isin": isin, "exchange": exchange, "tf": tf, "adjusted": adjusted, "bars": len(df),
        "first": out["t"][0], "last": out["t"][-1], "freshness": "end-of-day",
        "source": f"{exchange} bhavcopy archives", "note": ADJUSTMENT_NOTE if adjusted else "Unadjusted prices as published by the exchange.",
        "delivery_note": "Delivery % is published by NSE from 2020 onwards; BSE files do not carry it.",
    }
    return out


# ----------------------------------------------------------------------------- financials

def _period_meta(cf: F.CompanyFacts, ptype: str, d: date) -> dict:
    filed = cf.filed.get((ptype, d))
    return {
        "period_end": d.isoformat(), "label": period_label(ptype, d), "fiscal": fiscal_label(ptype, d),
        "type": ptype, "sources": sorted(cf.sources.get((ptype, d), [])),
        "filed_at": filed[0].isoformat() if filed and filed[0] else None,
        "filed_at_basis": filed[1] if filed else None,
    }


def _worked_out_note(cf: F.CompanyFacts, ptype: str, dates: list[date]) -> str | None:
    labels = [period_label(ptype, d) for d in dates if (ptype, d) in cf.worked_out]
    if not labels:
        return None
    return (f"Net profit for {', '.join(labels)} is worked out from the other lines of the company's filing: the line for the owners' share "
            "of profit holds a different figure there. It was checked against the filed EPS.")


def _shares_for(cf: F.CompanyFacts, items: dict, d: date, current_shares: float | None, actions: list) -> tuple[float | None, bool]:
    rep = num(items.get("shares_outstanding"))
    if rep:
        return rep / factor_after(actions, d), False
    return current_shares, True


def financials(isin: str, basis: str | None = None, view: str = "annual") -> dict:
    sec = duck.one("SELECT financial_kind, name FROM securities WHERE isin = ?", [isin])
    cf = F.load_company(isin, basis, prefer=preferred_basis())
    if cf is None:
        other = F.load_company(isin)
        return {"available": False, "basis": basis, "bases_available": other.bases_available if other else [],
                "reason": ("No statements are loaded for this company yet. Import a file (for example an export from "
                           "your own Screener.in account) from Data Management, or run the fundamentals job.")
                if other is None else f"No {'consolidated' if basis == 'C' else 'standalone'} statements are loaded."}
    kind = sec["financial_kind"] if sec else None
    gap = cf.gap()
    is_bank_layout = kind in ("bank", "nbfc")
    layout = catalogue.LAYOUT_BANK if is_bank_layout else catalogue.LAYOUT_GENERAL
    ptype = "Q" if view == "quarterly" else "A"
    data = cf.quarterly if ptype == "Q" else cf.annual
    dates = sorted(data)[-(13 if ptype == "Q" else 15):]
    periods = [_period_meta(cf, ptype, d) for d in dates]
    columns: list[dict] = [dict(items=data[d], d=d) for d in dates]
    ttm_label = None
    if view == "ttm":
        pl, ttm_label, kind_ttm = cf.ttm()
        bs, bs_date = cf.latest_bs()
        cash, _ = cf.latest_cf()
        if kind_ttm == "TTM":
            merged = {**cash, **bs, **pl}
            columns.append(dict(items=merged, d=None))
            periods.append({"period_end": None, "label": "TTM", "fiscal": ttm_label, "type": "TTM", "sources": sorted(
                {s for (pt, _d), ss in cf.sources.items() if pt == "Q" for s in ss}),
                "note": f"P&L: {ttm_label}. Balance sheet: latest ({bs_date.isoformat() if bs_date else 'n/a'}). Cash flow: latest full year."})
    actions = [(r["ex_date"], r["factor"]) for r in duck.rows("SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin])]
    mrow = duck.one("SELECT shares FROM mcap_daily WHERE isin = ? ORDER BY date DESC LIMIT 1", [isin])
    current_shares = mrow["shares"] if mrow else None
    eps_estimated = False

    def value(key: str, col: dict) -> float | None:
        nonlocal eps_estimated
        items = col["items"]
        if key == "opm":
            op, rev = ratios.resolve(items, "operating_profit"), ratios.resolve(items, "revenue")
            return op / rev * 100 if op is not None and rev else None
        if key == "tax_rate":
            pbt, tax = num(items.get("pbt")), num(items.get("tax"))
            return tax / pbt * 100 if tax is not None and pbt and pbt > 0 else None
        if key == "eps":
            pat = num(items.get("pat"))
            when = col["d"] or date.today()
            sh, est = _shares_for(cf, items, when, current_shares, actions)
            eps_estimated = eps_estimated or est
            return pat * 1e7 / sh if pat is not None and sh else None
        if key == "dividend_payout":
            pat = num(items.get("pat"))
            div = num(items.get("dividend_amount"))
            if div is None:
                div = num(items.get("dividends_paid"))
            return div / pat * 100 if div is not None and pat and pat > 0 else None
        return ratios.resolve(items, key)

    statements = []
    for stmt, title in (("pl", "Profit and loss"), ("bs", "Balance sheet"), ("cf", "Cash flow")):
        if ptype == "Q" and stmt != "pl":
            # Interim balance sheets/cash flows are usually half-yearly; shown only where the source has them.
            if not any(num(ratios.resolve(c["items"], "total_assets" if stmt == "bs" else "cfo")) is not None for c in columns):
                continue
        base_key = "interest_earned" if is_bank_layout and stmt == "pl" else ("revenue" if stmt == "pl" else "total_assets")
        base = [value(base_key, c) if stmt != "cf" else value("revenue", c) for c in columns]
        rows = []
        for key, indent, row_kind in layout[stmt]:
            vals = [value(key, c) for c in columns]
            if all(v is None for v in vals) and indent > 0:
                continue                                    # hide empty schedule lines
            label = catalogue.DERIVED_ROW_LABELS.get(key) or catalogue.LINE_ITEMS.get(key, (key, "", ""))[0]
            unit = "pct" if row_kind == "pct" else ("INR" if key == "eps" else "INR_CR")
            row: dict = {"key": key, "label": label, "indent": indent, "kind": row_kind, "unit": unit,
                         "values": _clean(vals)}
            is_amount = unit == "INR_CR" or key == "eps"
            if is_amount:
                yoy: list = []
                for i, col in enumerate(columns):
                    prev = None
                    if col["d"] is not None:
                        for j, earlier in enumerate(columns):
                            if earlier["d"] is not None and earlier["d"] < col["d"] and months_between(earlier["d"], col["d"]) == 12:
                                prev = vals[j]
                    yoy.append(growth_pct(vals[i], prev)[0])
                row["yoy"] = _clean(yoy)
                if ptype == "Q":
                    qoq: list = [None]
                    for i in range(1, len(columns)):
                        a, b = columns[i - 1]["d"], columns[i]["d"]
                        ok = a is not None and b is not None and months_between(a, b) == 3
                        qoq.append(growth_pct(vals[i], vals[i - 1])[0] if ok else None)
                    row["qoq"] = _clean(qoq)
                if ptype == "A" and stmt in ("pl", "cf") and row_kind in ("total", "line", "derived"):
                    pts = [(c["d"], v) for c, v in zip(columns, vals, strict=True) if c["d"] is not None]
                    row["cagr"] = {str(n): num(F.cagr(pts, n)[0]) for n in (3, 5, 10)}
                if unit == "INR_CR" and stmt in ("pl", "bs"):
                    row["common"] = _clean([v / b * 100 if v is not None and b else None for v, b in zip(vals, base, strict=True)])
            rows.append(row)
        statements.append({"key": stmt, "title": title, "rows": rows,
                           "common_base": "sales" if stmt == "pl" else "total assets"})
    return {
        "available": True, "isin": isin, "basis": cf.basis, "bases_available": cf.bases_available, "view": view,
        "layout": "bank" if is_bank_layout else "general", "periods": periods, "statements": statements,
        "unit": "Rs crore", "source": cf.source_label(), "status": cf.status(), "ttm_label": ttm_label,
        "held_back": {"scope": gap.scope, "reason": gap.reason} if gap else None,
        "notes": [n for n in [
            gap.reason if gap else None,
            _worked_out_note(cf, ptype, dates),
            "EPS uses the current share count for years where the source gives no share count, so it ignores past dilution." if eps_estimated else None,
            "Yahoo Finance does not state consolidated or standalone; its figures are treated as consolidated." if "yahoo" in (cf.source_label() or "") else None,
            "Filing dates marked 'estimated' assume the regulatory deadline (45 days after a quarter, 60 after a year)." if any(
                v[1] == "estimated_lag" for v in cf.filed.values()) else None,
        ] if n],
    }


# ----------------------------------------------------------------------------- ratios

RATIO_GROUPS = [
    ("Valuation", ["pe", "pb", "ps", "ev_ebitda", "ev_sales", "p_cfo", "p_fcf", "peg", "earnings_yield", "dividend_yield"]),
    ("Returns", ["roe", "roce", "roic", "roa"]),
    ("Margins", ["opm", "ebitda_margin", "ebit_margin", "npm", "tax_rate", "pat_ex_exceptional"]),
    ("Efficiency", ["asset_turnover", "fixed_asset_turnover", "debtor_days", "inventory_days", "payable_days", "cash_conversion_cycle"]),
    ("Leverage and liquidity", ["debt_to_equity", "net_debt", "net_debt_to_ebitda", "interest_coverage", "current_ratio", "quick_ratio"]),
    ("Cash conversion", ["fcf", "cfo_to_pat", "cfo_to_ebitda", "fcf_margin", "dividend_payout"]),
    ("Per share", ["eps", "bvps", "dps", "sales_per_share"]),
]
BANK_GROUPS = [
    ("Valuation", ["pe", "pb", "p_abv", "dividend_yield"]),
    ("Returns", ["roe", "roa"]),
    ("Banking", ["nim", "cost_to_income", "credit_cost", "gnpa_pct", "nnpa_pct", "cet1_pct", "car_pct", "casa_pct"]),
    ("Margins", ["npm", "tax_rate"]),
    ("Per share", ["eps", "bvps", "dps"]),
]
HISTORY_KEYS = ["roe", "roce", "roic", "roa", "opm", "npm", "asset_turnover", "debtor_days", "inventory_days",
                "payable_days", "cash_conversion_cycle", "debt_to_equity", "interest_coverage", "cfo_to_pat", "fcf"]
BANK_HISTORY_KEYS = ["roe", "roa", "nim", "cost_to_income", "npm"]
DUPONT_KEYS = ["dupont_tax_burden", "dupont_interest_burden", "dupont_ebit_margin", "dupont_asset_turnover",
               "dupont_leverage", "dupont_roe"]


def _with_formula(m: dict) -> dict:
    f = catalogue.FORMULAS.get(m["id"])
    if f:
        m.update(name=f.name, meaning=f.meaning, formula=f.formula, higher_is_better=f.higher_is_better, notes=f.notes)
    return m


def ratios_view(isin: str, basis: str | None = None) -> dict:
    sec = duck.one("SELECT financial_kind FROM securities WHERE isin = ?", [isin])
    cf = F.load_company(isin, basis, prefer=preferred_basis())
    if cf is None:
        return {"available": False, "reason": "No statements are loaded for this company yet."}
    kind = sec["financial_kind"] if sec else None
    head = header(isin) or {}
    price = (head.get("price") or {}).get("v")
    shares = (head.get("shares") or {}).get("v")
    mcap = (head.get("market_cap") or {}).get("v")
    actions = [(r["ex_date"], r["factor"]) for r in duck.rows("SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin])]
    annual = cf.annual_periods()
    pat_a = cf.series("A", "pat")
    eps_a = []
    for d in annual:
        sh, _ = _shares_for(cf, cf.annual[d], d, shares, actions)
        pat = num(cf.annual[d].get("pat"))
        eps_a.append((d, pat * 1e7 / sh if pat is not None and sh else None))
    eps_g3 = F.cagr(eps_a, 3)[0]
    ctx = F.current_ctx(cf, price, shares, mcap, kind, eps_growth_3y=eps_g3)
    current = ratios.compute(ctx)
    lender = ctx.is_lender
    if lender:
        # Banks report asset quality and capital ratios in standalone results only: show those, labelled (S).
        other = F.latest_reported(isin).get(isin, {})
        for key in ("gnpa_pct", "nnpa_pct", "cet1_pct", "car_pct", "casa_pct"):
            got = other.get(key)
            if key in current and current[key].value is None and got:
                m = current[key]
                m.value, m.basis, m.source, m.reason = got["value"], got["basis"], got["source"], None
                m.period = f"as of {period_label('A', got['period_end'])}"
                m.inputs = {key: got["value"]}
            elif key in current and current[key].value is None:
                current[key].reason = ("not part of results filings; import it to see it here" if key in ("casa_pct", "car_pct")
                                       else "not reported in the loaded filings")
    groups = [{"title": title, "metrics": [_with_formula(current[k].to_dict()) for k in keys if k in current]}
              for title, keys in (BANK_GROUPS if lender else RATIO_GROUPS)]
    years = annual[-11:]
    per_year = {d: ratios.compute(F.annual_ctx(cf, d, kind)) for d in years}
    hist_keys = BANK_HISTORY_KEYS if lender else HISTORY_KEYS
    history = {
        "periods": [{"period_end": d.isoformat(), "label": period_label("A", d)} for d in years],
        "rows": [{"id": k, **{x: getattr(catalogue.FORMULAS[k], x) for x in ("name", "meaning", "formula", "unit", "higher_is_better")},
                  "values": _clean([per_year[d][k].value if k in per_year[d] else None for d in years])} for k in hist_keys],
    }
    dupont = {
        "periods": history["periods"],
        "rows": [{"id": k, **{x: getattr(catalogue.FORMULAS[k], x) for x in ("name", "meaning", "formula", "unit")},
                  "values": _clean([per_year[d][k].value for d in years])} for k in DUPONT_KEYS],
        "note": "ROE = tax burden x interest burden x EBIT margin x asset turnover x equity multiplier.",
    }
    revenue_key = cf.sales_item(kind)
    gap = cf.gap()
    growth_rows = []
    for label, pts in (("Sales", cf.series("A", revenue_key)), ("Net profit", pat_a), ("EPS", eps_a)):
        cells = {}
        for n in (1, 3, 5, 10):
            v, reason = (F.yoy(pts) if n == 1 else F.cagr(pts, n))
            if v is None and gap and (gap.scope == "all" or label == "Sales"):
                reason = gap.reason
            cells[str(n)] = {"v": num(v), "unit": "pct", "reason": reason if v is None else None,
                             "formula_id": "growth_yoy" if n == 1 else "cagr"}
        growth_rows.append({"label": label, "cells": cells})
    positives = [v for _, v in pat_a if v is not None]
    consistency = None
    if len(positives) >= 3:
        ups = sum(1 for a, b in zip(positives, positives[1:], strict=False) if b > a)
        consistency = {"years": len(positives), "profit_up_years": ups, "loss_years": sum(1 for v in positives if v < 0),
                       "text": f"Net profit rose in {ups} of the last {len(positives) - 1} year-on-year comparisons; "
                               f"{sum(1 for v in positives if v < 0)} loss year(s)."}
    return {
        "available": True, "isin": isin, "basis": cf.basis, "bases_available": cf.bases_available,
        "layout": "bank" if lender else "general", "groups": groups, "history": history, "dupont": dupont,
        "growth": growth_rows, "consistency": consistency, "source": cf.source_label(), "status": cf.status(),
        "pl_period": ctx.pl_period, "bs_period": ctx.bs_period, "cf_period": ctx.cf_period,
        "years_available": len(annual), "retrieved_at": head.get("fundamentals_retrieved_at"),
        "held_back": gap.reason if gap else None,
    }


# ----------------------------------------------------------------------------- peers

DEFAULT_PEER_COLUMNS = ["price", "market_cap", "pe", "pb", "roce", "roe", "sales_growth", "profit_growth", "opm", "debt_to_equity"]
BANK_PEER_COLUMNS = ["price", "market_cap", "pe", "pb", "roe", "roa", "nim", "sales_growth", "profit_growth", "npm"]


def peers(isin: str, columns: list[str] | None = None, limit: int = 8) -> dict:
    me = duck.one('SELECT isin, symbol, name, industry, sector, market_cap, financial_kind, is_financial FROM screener_snapshot WHERE isin = ?', [isin])
    if me is None:
        return {"available": False, "reason": "This security is not in the latest market snapshot (not traded recently)."}
    if not me["industry"]:
        return {"available": False, "reason": "No industry classification is loaded for this company yet, so peers cannot be chosen."}
    default = BANK_PEER_COLUMNS if me["financial_kind"] in ("bank", "nbfc") else DEFAULT_PEER_COLUMNS
    cols = [c for c in (columns or default) if c in FIELDS and FIELDS[c].kind == "number"] or default
    select = ", ".join(f'"{c}"' for c in cols)
    members = duck.rows(
        f'SELECT isin, symbol, name, basis, fund_status, {select} FROM screener_snapshot WHERE industry = ? '
        f"AND instrument IN ('equity', 'sme') AND COALESCE(financial_kind, '') = COALESCE(?, '') "
        f"ORDER BY market_cap DESC NULLS LAST", [me["industry"], me["financial_kind"]])
    idx = next((i for i, r in enumerate(members) if r["isin"] == isin), 0)
    # The company plus its nearest neighbours by market cap (so like is compared with like).
    lo = max(0, min(idx - limit // 2, len(members) - (limit + 1)))
    chosen = members[lo:lo + limit + 1]
    if not any(r["isin"] == isin for r in chosen):
        chosen = [members[idx], *chosen[:limit]]
    median = {}
    for c in cols:
        vals = [r[c] for r in members if r[c] is not None]
        median[c] = float(np.median(vals)) if vals else None
    return {
        "available": True, "industry": me["industry"], "sector": me["sector"], "industry_count": len(members),
        "columns": [{"key": c, "name": FIELDS[c].name, "unit": FIELDS[c].unit, "description": FIELDS[c].description,
                     "formula_id": FIELDS[c].formula_id,
                     "higher_is_better": _higher_is_better(FIELDS[c].formula_id)} for c in cols],
        "rows": [{**r, "is_self": r["isin"] == isin} for r in chosen],
        "median": median,
        "note": f"Peers share the industry '{me['industry']}'"
                + (" and the same type of financial business" if me["financial_kind"] else "")
                + f"; {len(members)} companies in it. The median row covers all of them.",
    }


def _higher_is_better(formula_id: str | None) -> bool | None:
    f = catalogue.FORMULAS.get(formula_id or "")
    return f.higher_is_better if f else None


def cagr_between(start_price: float, end_price: float, start: date, end: date) -> dict:
    years = (end - start).days / 365.25
    total, _ = growth_pct(end_price, start_price)
    c, reason = cagr_pct(end_price, start_price, years) if years >= 1 else (None, "less than a year")
    return {"total_return_pct": num(total), "cagr_pct": num(c), "years": round(years, 2), "reason": reason}
