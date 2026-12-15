"""Automatic pros and cons, and a business description built from the company's own filings.

Every point is produced by a transparent rule and quotes the figures and period it rests on.
Rules use a company's own numbers and its industry peers; nothing is opinion.
"""
from __future__ import annotations

from ..db import duck
from . import scores as score_service
from . import segments as segment_service

PEER_NOTE = "against peers in the same industry"


def _fmt(v: float, unit: str = "%", places: int = 1) -> str:
    return f"{v:,.{places}f}{unit}"


def pros_cons(isin: str) -> dict:
    exists = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    s = duck.one("SELECT * FROM screener_snapshot WHERE isin = ?", [isin]) if exists else None
    if s is None:
        return {"available": False, "pros": [], "cons": [], "reason": "This company is not in the latest market snapshot."}
    g = lambda k: s.get(k) if s.get(k) is not None else None  # noqa: E731
    pros: list[dict] = []
    cons: list[dict] = []
    period = s.get("pl_period")
    lender = s.get("financial_kind") in ("bank", "nbfc")

    def pro(rule: str, text: str, **numbers) -> None:
        pros.append({"rule": rule, "text": text, "numbers": numbers, "period": period})

    def con(rule: str, text: str, **numbers) -> None:
        cons.append({"rule": rule, "text": text, "numbers": numbers, "period": period})

    if g("fund_status") is None:
        return {"available": True, "pros": [], "cons": [], "basis": None,
                "reason": "No financial statements are loaded for this company yet, so no rules can be applied."}
    roce3, roce, roe, roe3 = g("roce_3y"), g("roce"), g("roe"), g("roe_3y")
    if not lender and roce3 is not None and roce3 >= 20:
        pro("ROCE 3-year average of 20% or more", f"Has averaged a ROCE of {_fmt(roce3)} over three years.", roce_3y=roce3)
    elif not lender and roce is not None and roce < 8:
        con("ROCE below 8%", f"ROCE is {_fmt(roce)}, below what borrowing typically costs.", roce=roce)
    if lender and roe is not None and roe >= 15:
        pro("ROE of 15% or more (lender)", f"Earns a return on equity of {_fmt(roe)}.", roe=roe)
    if roe3 is not None and roe3 < 8:
        con("ROE 3-year average below 8%", f"Return on equity has averaged only {_fmt(roe3)} over three years.", roe_3y=roe3)
    sg, pg = g("sales_growth_3y"), g("profit_growth_3y")
    if sg is not None and pg is not None and sg >= 15 and pg >= 15:
        pro("Sales and profit growth of 15% or more over 3 years", f"Sales have compounded at {_fmt(sg)} and profit at {_fmt(pg)} over three years.",
            sales_growth_3y=sg, profit_growth_3y=pg)
    if sg is not None and sg < 5:
        con("Sales growth below 5% over 3 years", f"Sales have grown only {_fmt(sg)} a year over three years.", sales_growth_3y=sg)
    if pg is not None and pg < 0:
        con("Profit shrinking over 3 years", f"Profit has fallen {_fmt(abs(pg))} a year over three years.", profit_growth_3y=pg)
    de = g("debt_to_equity")
    if not lender and de is not None and de < 0.1:
        pro("Debt to equity below 0.1", f"Almost debt-free: debt to equity is {de:.2f}.", debt_to_equity=de)
    elif not lender and de is not None and de > 2:
        con("Debt to equity above 2", f"Heavily borrowed: debt to equity is {de:.2f}.", debt_to_equity=de)
    c2p = g("cfo_to_pat")
    if c2p is not None and c2p >= 0.9:
        pro("Operating cash flow at least 90% of profit", f"Profit is backed by cash: cash from operations is {c2p:.2f} times net profit.", cfo_to_pat=c2p)
    elif c2p is not None and c2p < 0.4:
        con("Operating cash flow below 40% of profit", f"Only {c2p:.2f} times net profit turned up as cash from operations in the latest year.", cfo_to_pat=c2p)
    dy, payout = g("dividend_yield"), g("dividend_payout")
    if dy is not None and dy >= 2 and payout is not None and payout <= 80:
        pro("Dividend yield of 2% or more with payout up to 80%", f"Pays a dividend yield of {_fmt(dy)} from {_fmt(payout, '%', 0)} of profit.",
            dividend_yield=dy, dividend_payout=payout)
    pv, pe, pem = g("pe_vs_own"), g("pe"), g("pe_5y_median")
    if pv is not None and pe is not None and pem is not None:
        if pv <= 0.8:
            pro("P/E at least 20% below its own 5-year median", f"Trades at a P/E of {pe:.1f} against its own five-year median of {pem:.1f}.", pe=pe, pe_5y_median=pem)
        elif pv >= 1.3:
            con("P/E at least 30% above its own 5-year median", f"Trades at a P/E of {pe:.1f} against its own five-year median of {pem:.1f}.", pe=pe, pe_5y_median=pem)
    pio = g("piotroski")
    if pio is not None and pio >= 8:
        pro("Piotroski score of 8 or 9", f"Scores {pio:.0f} out of 9 on the Piotroski tests of financial strength.", piotroski=pio)
    elif pio is not None and pio <= 3:
        con("Piotroski score of 3 or less", f"Scores only {pio:.0f} out of 9 on the Piotroski tests of financial strength.", piotroski=pio)
    oc = g("opm_change_qtr_yoy")
    if not lender and oc is not None and oc >= 2:
        pro("Operating margin up 2 points or more on last year's quarter",
            f"Operating margin widened by {oc:.1f} points against the same quarter last year.", opm_change_points=oc)
    elif not lender and oc is not None and oc <= -3:
        con("Operating margin down 3 points or more on last year's quarter",
            f"Operating margin narrowed by {abs(oc):.1f} points against the same quarter last year.", opm_change_points=oc)
    pc, fc = g("promoter_change"), g("fii_change")
    ph = g("promoter_holding")
    if ph is None:
        pc = None
    if pc is not None and ph is not None and pc >= 0.5:
        pro("Promoter holding up 0.5 points or more in the quarter", f"Promoters raised their holding by {pc:.2f} points to {_fmt(ph, '%', 2)}.", promoter_change=pc)
    elif pc is not None and ph is not None and pc <= -1:
        con("Promoter holding down 1 point or more in the quarter", f"Promoter holding fell {abs(pc):.2f} points to {_fmt(ph, '%', 2)}.", promoter_change=pc)
    if fc is not None and fc >= 1:
        pro("FII holding up 1 point or more in the quarter", f"Foreign institutions raised their holding by {fc:.2f} points.", fii_change=fc)
    rs, price, dma = g("rs_rank"), g("price"), g("dma_200")
    if rs is not None and rs >= 80 and price and dma and price > dma:
        pro("Relative strength rank of 80 or more and above the 200-day average",
            f"Relative strength rank is {rs:.0f} of 99 and the price is above its 200-day average.", rs_rank=rs)
    gn, nn = g("gnpa_pct"), g("nnpa_pct")
    if lender and nn is not None and nn <= 0.5:
        pro("Net NPA of 0.5% or less", f"Bad loans are low: net NPA is {_fmt(nn, '%', 2)}" + (f" (gross {_fmt(gn, '%', 2)})." if gn is not None else "."), nnpa_pct=nn)
    # Every red flag that fired is a con, with its own evidence.
    for f in score_service.fired_flags(isin):
        cons.append({"rule": "Red flag: " + f["title"], "text": f["why"], "numbers": f["numbers"], "period": f["period"]})
    return {"available": True, "pros": pros, "cons": cons, "basis": s.get("basis"), "source": s.get("fund_source"),
            "note": "Each point comes from a fixed rule (shown on hover) applied to the figures quoted. They describe the numbers; they are not advice."}


def business_from_filings(isin: str) -> dict | None:
    """What the company's own results filings say about its business mix."""
    seg = segment_service.segments(isin)
    kind = duck.scalar("SELECT format FROM result_filings WHERE isin = ? AND status = 'loaded' AND format IS NOT NULL ORDER BY filed_at DESC LIMIT 1", [isin])
    lines = []
    if kind == "bank":
        lines.append("Files its results in the banking format.")
    elif kind == "nbfc":
        lines.append("Files its results in the format for non-banking finance companies.")
    period = None
    if seg.get("available"):
        table = next((t for t in seg["annual"] if t["dimension"] == "segment_revenue"), None)
        if table and table["rows"]:
            period = table["periods"][-1]["fiscal"]
            parts = [f"{r['name']} ({r['mix'][-1]:.0f}%)" for r in table["rows"] if r["mix"][-1] is not None and r["mix"][-1] >= 0.5]
            if parts:
                lines.append(f"Reports {len(parts)} business segment{'s' if len(parts) != 1 else ''} "
                             f"({'consolidated' if seg['basis'] == 'C' else 'standalone'}, share of {period} segment revenue): " + ", ".join(parts) + ".")
    elif seg.get("reason", "").startswith("This company reports a single"):
        lines.append("Reports a single business segment.")
    if not lines:
        return None
    return {"text": " ".join(lines), "period": period, "source": "NSE results filings (XBRL)", "status": "reported"}
