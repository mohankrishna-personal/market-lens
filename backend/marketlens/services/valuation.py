"""Valuation Lab: historical bands, pre-filled DCF inputs, quick models, comparables and saved snapshots.

Banks, NBFCs and insurers get no free-cash-flow DCF: they are valued on book value and returns
(P/B against ROE, residual income, dividend discount). Every output is an estimate from the
stated assumptions, shown with the data date, and is never called a target price.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, datetime

import numpy as np

from ..calc import ratios
from ..calc import valuation as V
from ..calc.core import num
from ..calc.periods import consecutive_quarters
from ..db import duck, sqlite
from . import company as company_service
from . import fundamentals as F
from .scores import factor_after

DISCLAIMER = "An estimate from the assumptions shown, not a target price. For education and research only."
DEFAULT_WACC, DEFAULT_COE, DEFAULT_TERMINAL = 0.12, 0.13, 0.05


def _clamp(v: float | None, lo: float, hi: float, default: float) -> float:
    x = num(v)
    return default if x is None else float(max(lo, min(hi, x)))


def _avg(values: Sequence[float | None]) -> float | None:
    vals = [float(v) for v in values if v is not None and num(v) is not None]
    return sum(vals) / len(vals) if vals else None


def _context(isin: str, basis: str | None = None) -> dict | None:
    head = company_service.header(isin)
    cf = F.load_company(isin, basis, prefer=company_service.preferred_basis())
    if head is None or cf is None:
        return None
    price, shares, mcap = (head.get("price") or {}).get("v"), (head.get("shares") or {}).get("v"), (head.get("market_cap") or {}).get("v")
    kind = head.get("financial_kind")
    ctx = F.current_ctx(cf, price, shares, mcap, kind)
    return {"head": head, "cf": cf, "price": price, "shares": shares, "mcap": mcap, "kind": kind, "ctx": ctx,
            "metrics": ratios.compute(ctx), "lender": kind in ("bank", "nbfc"), "financial": kind in ("bank", "nbfc", "insurance")}


def prefill(c: dict) -> dict:
    """DCF inputs taken from the company's own history; every one of them is editable in the Lab."""
    cf, ctx = c["cf"], c["ctx"]
    years = cf.annual_periods()[-3:]
    rev_series = cf.series("A", "revenue")
    growth3 = F.cagr(rev_series, 3)[0]
    if growth3 is None:
        growth3 = F.yoy(rev_series)[0]
    g1 = _clamp(None if growth3 is None else growth3 / 100, 0.0, 0.25, 0.10)
    rev = latest_sales = ratios.resolve(ctx.pl, "revenue")
    gap = cf.gap()

    def per_sales(key: str) -> float | None:
        out = []
        for d in years:
            rev, v = ratios.resolve(cf.annual[d], "revenue"), ratios.resolve(cf.annual[d], key)
            if rev and v is not None:
                out.append(v / rev)
        if not out and gap and latest_sales:
            # Yearly sales are held back: the latest twelve months stand in (the latest year for capital expenditure).
            v = ratios.resolve(ctx.pl, key)
            v = ratios.resolve(ctx.cf, key) if v is None else v
            return None if v is None else v / latest_sales
        return _avg(out)

    margin = per_sales("ebitda")
    dep = per_sales("depreciation")
    capex = per_sales("capex")
    rate, estimated = ratios.effective_tax_rate(ctx.pl)
    bs = ctx.bs
    wc = None
    if rev:
        parts = [num(bs.get("receivables")), num(bs.get("inventory")), num(bs.get("payables"))]
        if parts[0] is not None or parts[1] is not None:
            wc = ((parts[0] or 0.0) + (parts[1] or 0.0) - (parts[2] or 0.0)) / rev
    net_debt = ratios.resolve(bs, "net_debt")
    interest = num(ctx.pl.get("interest"))
    notes = []
    if gap:
        notes.append(gap.reason + (" Margins here use the latest twelve months instead." if rev else ""))
    if capex is None:
        notes.append("Capital expenditure is not in the loaded statements; depreciation is used as its stand-in.")
    if estimated:
        notes.append("The tax rate could not be measured cleanly from the statements; 25% is assumed.")
    if growth3 is None:
        notes.append("Past sales growth could not be measured; 10% a year is assumed for the first stage.")
    inputs = V.DcfInputs(
        base_revenue=rev or 0.0, stages=[(5, round(g1, 4)), (5, round((g1 + DEFAULT_TERMINAL) / 2, 4))],
        ebitda_margin=round(_clamp(margin, 0.0, 0.8, 0.15), 4), tax_rate=round(_clamp(rate, 0.0, 0.5, 0.25), 4),
        depreciation_pct=round(_clamp(dep, 0.0, 0.3, 0.03), 4),
        capex_pct=round(_clamp(capex if capex is not None else dep, 0.0, 0.5, 0.04), 4),
        wc_pct=round(_clamp(wc, 0.0, 0.6, 0.10), 4), discount_rate=DEFAULT_WACC, terminal_growth=DEFAULT_TERMINAL,
        net_debt=round(net_debt or 0.0, 2), minority_interest=round(num(bs.get("minority_interest")) or 0.0, 2),
        shares=c["shares"] or 0.0, debt_funding=0.0, interest=round(interest or 0.0, 2))
    return {"inputs": asdict(inputs), "notes": notes, "starting_rates": {"fcff": DEFAULT_WACC, "fcfe": DEFAULT_COE},
            "from": {"sales": ctx.pl_period, "balance_sheet": ctx.bs_period, "history": f"{len(years)} year average for margins and investment",
                     "sales_growth_3y_pct": growth3, "discount_rate": "12% WACC and 13% cost of equity are starting points, not estimates: set your own."}}


def _inputs_from(raw: dict) -> V.DcfInputs:
    try:
        stages = [(int(y), float(g)) for y, g in raw.get("stages") or []]
        return V.DcfInputs(
            base_revenue=float(raw["base_revenue"]), stages=stages, ebitda_margin=float(raw["ebitda_margin"]),
            tax_rate=float(raw["tax_rate"]), depreciation_pct=float(raw["depreciation_pct"]), capex_pct=float(raw["capex_pct"]),
            wc_pct=float(raw["wc_pct"]), discount_rate=float(raw["discount_rate"]), terminal_growth=float(raw["terminal_growth"]),
            net_debt=float(raw.get("net_debt") or 0.0), minority_interest=float(raw.get("minority_interest") or 0.0),
            shares=float(raw.get("shares") or 0.0), debt_funding=float(raw.get("debt_funding") or 0.0),
            interest=float(raw.get("interest") or 0.0))
    except (KeyError, TypeError, ValueError) as exc:
        raise V.ValuationError(f"An input is missing or not a number: {exc}") from exc


def run_dcf(isin: str, raw: dict, method: str = "fcff") -> dict:
    c = _context(isin)
    if c is None:
        raise V.ValuationError("No statements are loaded for this company yet.")
    if c["financial"]:
        raise V.ValuationError("A free-cash-flow DCF is not used for banks, NBFCs and insurers: their cash flows are their "
                               "lending and borrowing. Use P/B against ROE, residual income or the dividend discount model.")
    equity = method == "fcfe"
    i = _inputs_from(raw)
    res = V.dcf_fcfe(i) if equity else V.dcf_fcff(i)
    price = c["price"]
    out = {**res, "price": price, "margin_of_safety": V.margin_of_safety(res["value_per_share"], price),
           "sensitivity": V.sensitivity(i, equity=equity), "scenarios": V.scenarios(i, equity=equity),
           "data_as_of": c["head"].get("as_of"), "basis": c["cf"].basis, "source": c["cf"].source_label(), "disclaimer": DISCLAIMER}
    if res["value_per_share"] <= 0:
        out["warning"] = ("With these assumptions the forecast cash flows are worth less than the company's debt, so the model gives "
                          f"no positive value. Capital expenditure of {i.capex_pct * 100:.1f}% of sales against an EBITDA margin of "
                          f"{i.ebitda_margin * 100:.1f}% leaves little free cash flow: check those two inputs first.")
    if price:
        try:
            out["reverse"] = V.reverse_dcf(i, price, equity=equity)
        except V.ValuationError as exc:
            out["reverse"] = {"implied_growth": None, "reason": str(exc)}
    return out


def _bands(isin: str, c: dict) -> dict:
    """Monthly P/E, P/B and EV/EBITDA using only statements that had been filed by each month end."""
    cf: F.CompanyFacts = c["cf"]
    exchange = company_service.primary_exchange(isin)
    if exchange is None:
        return {}
    prices = duck.cursor().execute(
        "SELECT last_day(date) AS m, arg_max(close, date) AS close, max(date) AS d FROM price_bars WHERE isin = ? AND exchange = ? "
        "GROUP BY 1 ORDER BY 1", [isin, exchange]).fetchall()
    caps = {m: cap for m, cap in duck.cursor().execute(
        "SELECT last_day(date), arg_max(market_cap, date) / 1e7 FROM mcap_daily WHERE isin = ? GROUP BY 1", [isin]).fetchall()}
    actions = [(r["ex_date"], r["factor"]) for r in duck.rows("SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin])]

    def filed_by(ptype: str, pend: date, when: date) -> bool:
        f = cf.filed.get((ptype, pend))
        return f is not None and f[0] is not None and f[0].date() <= when

    quarters, annual = cf.quarter_periods(), cf.annual_periods()
    balance = cf.balance_points()
    out: dict[str, list[dict]] = {"pe": [], "pb": [], "ev_ebitda": []}
    for month, close, bar_date in prices:
        known_q: list[tuple[date, float | None]] = [(d, 1.0) for d in quarters if filed_by("Q", d, bar_date)]
        last4 = consecutive_quarters(known_q, 4)
        pat: float | None = None
        ebitda: float | None = None
        if last4:
            ds = [d for d, _ in last4]
            pats = [ratios.resolve(cf.quarterly[d], "pat") for d in ds]
            ebs = [ratios.resolve(cf.quarterly[d], "ebitda") for d in ds]
            pat = sum(pats) if all(v is not None for v in pats) else None           # type: ignore[arg-type]
            ebitda = sum(ebs) if all(v is not None for v in ebs) else None          # type: ignore[arg-type]
        if pat is None:
            known_a = [d for d in annual if filed_by("A", d, bar_date)]
            if known_a:
                pat = ratios.resolve(cf.annual[known_a[-1]], "pat")
                ebitda = ratios.resolve(cf.annual[known_a[-1]], "ebitda")
        known_b = [d for d in sorted(balance) if d <= bar_date and (filed_by("A", d, bar_date) or filed_by("Q", d, bar_date))]
        bs = balance[known_b[-1]] if known_b else {}
        cap = caps.get(month)
        if cap is None:
            rep = next((num(balance[d].get("shares_outstanding")) for d in reversed(known_b) if num(balance[d].get("shares_outstanding"))), None)
            if rep and known_b:
                # Unadjusted close x the share count of that time (restated only for actions between the two dates).
                between = [(e, f) for e, f in actions if known_b[-1] < e <= bar_date]
                cap = close * (rep / factor_after(between, known_b[-1])) / 1e7
        if cap is None:
            continue
        label = bar_date.isoformat()
        if pat and pat > 0:
            out["pe"].append({"d": label, "v": cap / pat})
        equity = ratios.resolve(bs, "equity")
        if equity and equity > 0:
            out["pb"].append({"d": label, "v": cap / equity})
        debt = num(bs.get("borrowings"))
        if not c["lender"] and ebitda and ebitda > 0 and debt is not None:
            ev = cap + debt + (num(bs.get("minority_interest")) or 0.0) - (num(bs.get("cash")) or 0.0)
            out["ev_ebitda"].append({"d": label, "v": ev / ebitda})
    return out


BAND_TITLES = {"pe": ("P/E", "pe"), "pb": ("P/B", "pb"), "ev_ebitda": ("EV/EBITDA", "ev_ebitda")}


def _trim(points: list[dict]) -> list[dict]:
    """Drop absurd outliers (a P/E of 900 in a near-zero-profit quarter) so the band is not distorted."""
    if len(points) < 8:
        return points
    vals = np.array([p["v"] for p in points])
    cap = float(np.percentile(vals, 97.5)) * 1.5
    return [p for p in points if p["v"] <= cap]


def summary(isin: str, basis: str | None = None) -> dict:
    c = _context(isin, basis)
    if c is None:
        return {"available": False, "reason": "No statements are loaded for this company yet, so nothing can be valued."}
    m = c["metrics"]
    series = _bands(isin, c)
    bands = []
    for key, (title, metric_id) in BAND_TITLES.items():
        if key == "ev_ebitda" and c["lender"]:
            continue
        pts = _trim(series.get(key, []))
        current = m[metric_id].value if metric_id in m else None
        b = V.band([p["v"] for p in pts], current)
        bands.append({"key": key, "title": title, "points": pts, "current": current, "count": b.points,
                      **{k: v for k, v in asdict(b).items() if k not in ("extra", "current", "points")}, "formula_id": metric_id})
    eps, bvps, dps = m["eps"].value, m["bvps"].value, m["dps"].value
    price = c["price"]
    roe = m["roe"].value
    quick = []

    # With every yearly figure held back, that is the reason, not "no dividend was paid" or "earnings are missing".
    gap = c["cf"].gap()
    withheld = gap.reason if gap and gap.scope == "all" else None
    for entry in bands:
        if withheld and entry["current"] is None:
            entry["reason"] = withheld

    def add(id_: str, title: str, value, reason, assumptions: str, formula_id: str) -> None:
        reason = withheld or reason
        quick.append({"id": id_, "title": title, "value": num(value), "reason": reason if num(value) is None else None,
                      "margin_of_safety": V.margin_of_safety(value, price), "assumptions": assumptions, "formula_id": formula_id})

    g, why = V.graham_number(eps, bvps)
    add("graham", "Graham number", g, why, "sqrt(22.5 x EPS x book value per share)", "graham_number")
    snap = duck.one('SELECT industry, eps_growth_3y, profit_growth_3y, pe_5y_median FROM screener_snapshot WHERE isin = ?', [isin]) or {}
    growth = num(snap.get("eps_growth_3y")) if num(snap.get("eps_growth_3y")) is not None else num(snap.get("profit_growth_3y"))
    own_pe = num(snap.get("pe_5y_median"))
    if own_pe:
        add("own_pe", "EPS x own 5-year median P/E", None if not eps or eps <= 0 else eps * own_pe,
            "needs positive earnings per share", f"TTM EPS x {own_pe:.1f} (median P/E at the last five year-ends)", "pe_vs_own")
    if c["lender"]:
        if roe is not None:
            jp, why = V.justified_pb(roe / 100, DEFAULT_COE, DEFAULT_TERMINAL)
            add("pb_roe", "P/B justified by ROE", None if jp is None or not bvps else jp * bvps, why or "book value per share is missing",
                f"(ROE {roe:.1f}% - growth 5%) / (cost of equity 13% - growth 5%) x book value per share", "justified_pb")
            ri, why = V.residual_income(bvps, roe / 100, DEFAULT_COE)
            add("residual_income", "Residual income", ri, why, f"ROE {roe:.1f}% held for 10 years, cost of equity 13%, payout 20%, no growth afterwards", "residual_income")
    else:
        if growth is not None:
            v, why = V.eps_multiple(eps, _clamp(growth / 100, 0.0, 0.25, 0.1), 5, own_pe or 15.0, DEFAULT_COE)
            add("eps_multiple", "EPS growth and exit multiple", v, why,
                f"EPS grown {_clamp(growth / 100, 0.0, 0.25, 0.1) * 100:.0f}% a year for 5 years, exit P/E {own_pe or 15.0:.1f}, discounted at 13%", "eps_multiple")
    d, why = V.ddm(dps, DEFAULT_TERMINAL, DEFAULT_COE)
    add("ddm", "Dividend discount (Gordon growth)", d, why, "Latest dividend per share growing 5% a year, cost of equity 13%", "ddm")
    pg, why = V.peg(m["pe"].value, growth)
    comps = comparables(isin, c)
    dcf = None
    pre = None
    if not c["financial"]:
        pre = prefill(c)
        try:
            base = V.dcf_fcff(_inputs_from(pre["inputs"]))
            dcf = {"value_per_share": base["value_per_share"], "margin_of_safety": V.margin_of_safety(base["value_per_share"], price),
                   "terminal_share": base["terminal_share"],
                   "reason": None if base["value_per_share"] > 0 else
                   "the history-based starting assumptions leave no free cash flow after capital expenditure; edit them in the Lab"}
        except V.ValuationError as exc:
            dcf = {"value_per_share": None, "reason": withheld or str(exc)}
    cf = c["cf"]
    return {
        "available": True, "isin": isin, "name": c["head"].get("name"), "symbol": c["head"].get("nse_symbol") or c["head"].get("bse_code"),
        "price": price, "data_as_of": c["head"].get("as_of"), "basis": cf.basis, "bases_available": cf.bases_available,
        "source": cf.source_label(), "status": cf.status(), "is_lender": c["lender"], "is_financial": c["financial"], "financial_kind": c["kind"],
        "bands": bands, "quick": quick, "peg": {"v": num(pg), "reason": (withheld or why) if pg is None else None, "growth_pct": growth},
        "comparables": comps, "prefill": pre, "dcf_base": dcf,
        "per_share": {"eps": m["eps"].to_dict(), "bvps": m["bvps"].to_dict(), "dps": m["dps"].to_dict(), "roe": m["roe"].to_dict()},
        "methods": (["residual_income", "pb_roe", "ddm"] if c["financial"] else ["fcff", "fcfe", "reverse", "eps_multiple", "book_value", "ddm", "graham"]),
        "dcf_note": ("No free-cash-flow DCF is offered for banks, NBFCs and insurers: lending and borrowing are their operations, so "
                     "'free cash flow' has no clean meaning. They are valued on book value and returns instead.") if c["financial"] else None,
        "band_note": "Each month uses only results that had been filed by then, and the market value of that month. "
                     "Bands are the average and 1 and 2 standard deviations either side.",
        "disclaimer": DISCLAIMER,
    }


def comparables(isin: str, c: dict) -> dict:
    exists = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    me = duck.one("SELECT industry, financial_kind FROM screener_snapshot WHERE isin = ?", [isin]) if exists else None
    if me is None or not me["industry"]:
        return {"available": False, "reason": "No industry classification is loaded for this company, so comparable companies cannot be chosen."}
    med = duck.one(
        "SELECT count(*) AS n, median(pe) AS pe, median(pb) AS pb, median(ev_ebitda) AS ev_ebitda, count(pe) AS n_pe, count(pb) AS n_pb, "
        "count(ev_ebitda) AS n_ev FROM screener_snapshot WHERE industry = ? AND COALESCE(financial_kind, '') = COALESCE(?, '') "
        "AND instrument IN ('equity', 'sme') AND isin <> ?", [me["industry"], me["financial_kind"], isin]) or {}
    m, price = c["metrics"], c["price"]
    eps, bvps = m["eps"].value, m["bvps"].value
    rows = []
    if med.get("pe") and med.get("n_pe", 0) >= 3:
        v = eps * med["pe"] if eps and eps > 0 else None
        rows.append({"multiple": "P/E", "peer_median": med["pe"], "peers": med["n_pe"], "own": m["pe"].value, "implied_value": v,
                     "margin_of_safety": V.margin_of_safety(v, price), "reason": None if v else "needs positive earnings per share"})
    if med.get("pb") and med.get("n_pb", 0) >= 3:
        v = bvps * med["pb"] if bvps and bvps > 0 else None
        rows.append({"multiple": "P/B", "peer_median": med["pb"], "peers": med["n_pb"], "own": m["pb"].value, "implied_value": v,
                     "margin_of_safety": V.margin_of_safety(v, price), "reason": None if v else "needs positive book value"})
    if not c["lender"] and med.get("ev_ebitda") and med.get("n_ev", 0) >= 3:
        ebitda, shares = ratios.resolve(c["ctx"].pl, "ebitda"), c["shares"]
        net_debt = ratios.resolve(c["ctx"].bs, "net_debt")
        v = None
        if ebitda and ebitda > 0 and shares and net_debt is not None:
            v = (med["ev_ebitda"] * ebitda - net_debt - (num(c["ctx"].bs.get("minority_interest")) or 0.0)) * 1e7 / shares
        rows.append({"multiple": "EV/EBITDA", "peer_median": med["ev_ebitda"], "peers": med["n_ev"], "own": m["ev_ebitda"].value,
                     "implied_value": v, "margin_of_safety": V.margin_of_safety(v, price),
                     "reason": None if v else "needs positive EBITDA, net debt and the share count"})
    gap = c["cf"].gap()
    if gap and gap.scope == "all":
        for r in rows:
            r["reason"] = gap.reason if r["implied_value"] is None else None
    return {"available": bool(rows), "industry": me["industry"], "rows": rows,
            "reason": None if rows else "Fewer than three peers in this industry have the multiples needed.",
            "note": f"Peer medians are for the industry '{me['industry']}' and the same type of business, excluding the company itself."}


def run_model(isin: str, method: str, p: dict) -> dict:
    """The simpler models with my own assumptions."""
    c = _context(isin)
    if c is None:
        raise V.ValuationError("No statements are loaded for this company yet.")
    m, price = c["metrics"], c["price"]
    eps, bvps, dps = m["eps"].value, m["bvps"].value, m["dps"].value

    def f(key: str, default: float) -> float:
        v = num(p.get(key))
        return default if v is None else v

    if method == "eps_multiple":
        value, why = V.eps_multiple(eps, f("growth", 0.1), int(f("years", 5)), f("exit_pe", 15), f("discount_rate", DEFAULT_COE))
    elif method == "book_value":
        value, why = V.book_value_model(bvps, f("roe", (m["roe"].value or 12) / 100), f("payout", 0.2), int(f("years", 5)),
                                        f("exit_pb", m["pb"].value or 2.0), f("discount_rate", DEFAULT_COE))
    elif method == "ddm":
        value, why = V.ddm(dps, f("growth", DEFAULT_TERMINAL), f("discount_rate", DEFAULT_COE), p.get("high_growth"), int(f("high_years", 0)))
    elif method == "residual_income":
        value, why = V.residual_income(bvps, f("roe", (m["roe"].value or 12) / 100), f("discount_rate", DEFAULT_COE), int(f("years", 10)),
                                       f("payout", 0.2), f("terminal_growth", 0.0))
    elif method == "pb_roe":
        jp, why = V.justified_pb(f("roe", (m["roe"].value or 12) / 100), f("discount_rate", DEFAULT_COE), f("growth", DEFAULT_TERMINAL))
        value = None if jp is None or not bvps else jp * bvps
        why = why or (None if value is not None else "book value per share is missing")
    elif method == "graham":
        value, why = V.graham_number(eps, bvps)
    else:
        raise V.ValuationError("Unknown method.")
    return {"method": method, "value_per_share": num(value), "reason": why if num(value) is None else None, "price": price,
            "margin_of_safety": V.margin_of_safety(value, price), "inputs": p,
            "per_share": {"eps": eps, "bvps": bvps, "dps": dps, "roe_pct": m["roe"].value},
            "data_as_of": c["head"].get("as_of"), "disclaimer": DISCLAIMER}


# ----------------------------------------------------------------------------- saved snapshots

def snapshots(isin: str | None = None) -> list[dict]:
    rows = sqlite.query("SELECT * FROM valuation_snapshots " + ("WHERE isin = ? " if isin else "") + "ORDER BY created_at DESC LIMIT 200",
                        (isin,) if isin else ())
    names = {r["isin"]: r for r in duck.rows("SELECT isin, nse_symbol, name FROM securities")} if rows else {}
    for r in rows:
        r["inputs"], r["result"] = json.loads(r["inputs"]), json.loads(r["result"])
        r["symbol"] = (names.get(r["isin"]) or {}).get("nse_symbol")
        r["company"] = (names.get(r["isin"]) or {}).get("name")
    return rows


def save_snapshot(isin: str, method: str, name: str | None, inputs: dict, result: dict, price: float | None, data_as_of: str | None) -> dict:
    keep = {k: result.get(k) for k in ("value_per_share", "equity_value", "enterprise_value", "margin_of_safety", "terminal_share") if k in result}
    sid = sqlite.execute(
        "INSERT INTO valuation_snapshots (isin, method, name, inputs, result, price, data_as_of, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (isin, method, name, json.dumps(inputs), json.dumps(keep), price, data_as_of, datetime.now().astimezone().isoformat(timespec="seconds")))
    return {"id": sid}


def delete_snapshot(sid: int) -> None:
    sqlite.execute("DELETE FROM valuation_snapshots WHERE id = ?", (sid,))
