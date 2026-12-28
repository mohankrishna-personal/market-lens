"""Ratio engine: turns statement figures into explained Metrics.

All inputs are plain dicts of canonical line items (INR crore). Every function tolerates
missing inputs, negative earnings and zero denominators, and says why a ratio is absent.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .core import Metric, add, avg2, div, metric, mul, num, pct, sub

ASSUMED_TAX_RATE = 0.25


# --------------------------------------------------------------------------- item resolution

def resolve(d: dict | None, key: str) -> float | None:
    """A line item, derived from others when the source did not report it directly."""
    if not d:
        return None
    v = num(d.get(key))
    if v is not None:
        return v
    g = lambda k: num(d.get(k))  # noqa: E731
    if key == "equity":
        return add(g("equity_capital"), g("reserves"))
    if key == "total_expenses":
        parts = [g(k) for k in ("raw_material_cost", "purchases_stock_in_trade", "change_in_inventory", "employee_cost", "power_fuel_cost",
                                "other_mfg_cost", "selling_admin_cost", "other_expenses")]
        if any(p is not None for p in parts):
            return sum(p for p in parts if p is not None)
        return sub(g("revenue"), g("operating_profit"))
    if key == "operating_profit":
        te = resolve({**d, "operating_profit": None}, "total_expenses")
        if g("revenue") is not None and te is not None:
            return g("revenue") - te  # type: ignore[operator]
        if g("operating_income") is not None and g("depreciation") is not None:
            return g("operating_income") + g("depreciation")  # type: ignore[operator]
        if g("ebitda") is not None and g("other_income") is not None:
            return g("ebitda") - g("other_income")  # type: ignore[operator]
        if g("nii") is not None and g("operating_expenses") is not None:   # banks: pre-provision profit
            return add(g("nii"), g("other_income") or 0.0, -(g("operating_expenses") or 0.0))
        return None
    if key == "ebitda":
        op = resolve({**d, "ebitda": None}, "operating_profit") if g("revenue") is not None else None
        if op is not None and g("other_income") is not None:
            return op + g("other_income")  # type: ignore[operator]
        if g("pbt") is not None and g("interest") is not None and g("depreciation") is not None:
            return g("pbt") + g("interest") + g("depreciation") - (g("exceptional_items") or 0.0)  # type: ignore[operator]
        return op
    if key == "ebit":
        if g("pbt") is not None and g("interest") is not None:
            return g("pbt") + g("interest") - (g("exceptional_items") or 0.0)  # type: ignore[operator]
        e = resolve(d, "ebitda")
        return sub(e, g("depreciation"))
    if key == "nii":
        return sub(g("interest_earned"), g("interest_expended"))
    if key == "other_income":
        if g("ebitda") is not None and g("operating_income") is not None and g("depreciation") is not None:
            return g("ebitda") - g("operating_income") - g("depreciation")  # type: ignore[operator]
        return None
    if key == "total_assets":
        return g("total_liabilities")
    if key == "total_liabilities":
        return g("total_assets")
    if key == "fcf":
        return sub(g("cfo"), g("capex"))
    if key == "capital_employed":
        eq = resolve(d, "equity")
        if eq is None or g("borrowings") is None:
            return None
        return eq + g("borrowings") + (g("minority_interest") or 0.0)  # type: ignore[operator]
    if key == "invested_capital":
        ce = resolve(d, "capital_employed")
        return None if ce is None else ce - (g("cash") or 0.0)
    if key == "net_debt":
        return sub(g("borrowings"), g("cash") or 0.0) if g("borrowings") is not None else None
    return None


def effective_tax_rate(pl: dict) -> tuple[float, bool]:
    """(rate as a fraction, was_estimated). Falls back to 25% when it cannot be measured."""
    pbt, tax = num(pl.get("pbt")), num(pl.get("tax"))
    if pbt is None or tax is None or pbt <= 0:
        return ASSUMED_TAX_RATE, True
    rate = tax / pbt
    if rate < 0 or rate > 0.5:
        return min(max(rate, 0.0), 0.5), True
    return rate, False


@dataclass
class Ctx:
    """Everything the engine needs for one company at one point in time."""

    pl: dict = field(default_factory=dict)        # reference P&L period (TTM, else latest year)
    cf: dict = field(default_factory=dict)        # cash flow for the latest year (or TTM)
    bs: dict = field(default_factory=dict)        # latest balance sheet
    bs_prev: dict = field(default_factory=dict)   # balance sheet one year earlier
    price: float | None = None
    shares: float | None = None                   # shares outstanding (count), current
    market_cap: float | None = None               # INR crore
    pl_period: str | None = None
    bs_period: str | None = None
    cf_period: str | None = None
    basis: str | None = None
    source: str | None = None
    status: str = "reported"
    financial_kind: str | None = None             # bank | nbfc | insurance | None
    eps_growth_3y: float | None = None            # % CAGR, for PEG
    dividend_amount: float | None = None          # INR crore, latest year
    gap: str | None = None                        # why the source's yearly figures are missing, when they were held back
    gap_sales_only: bool = False                  # only the sales line was held back

    @property
    def is_lender(self) -> bool:
        return self.financial_kind in ("bank", "nbfc")

    @property
    def is_financial(self) -> bool:
        return self.financial_kind in ("bank", "nbfc", "insurance")


def compute(ctx: Ctx) -> dict[str, Metric]:
    """All ratios for one company. Keys are formula ids from the catalogue."""
    pl, cf, bs, bsp = ctx.pl, ctx.cf, ctx.bs, ctx.bs_prev
    P = lambda k: resolve(pl, k)  # noqa: E731
    B = lambda k: resolve(bs, k)  # noqa: E731
    Bp = lambda k: resolve(bsp, k)  # noqa: E731
    C = lambda k: resolve(cf, k)  # noqa: E731
    out: dict[str, Metric] = {}
    common = {"basis": ctx.basis, "source": ctx.source, "status": ctx.status}

    def put(id: str, value, unit: str, inputs: dict, period: str | None, reason: str | None = None,
            status: str | None = None) -> None:
        kw = dict(common)
        if status:
            kw["status"] = status
        out[id] = metric(id, value, unit, inputs, reason, period=period, **kw)

    revenue, pat, pbt, ebit, ebitda = P("revenue"), P("pat"), P("pbt"), P("ebit"), P("ebitda")
    op, interest = P("operating_profit"), P("interest")
    if ctx.is_lender:
        # For lenders, interest is the raw material: revenue is interest earned.
        revenue = revenue if revenue is not None else P("interest_earned")
    equity, equity_prev = B("equity"), Bp("equity")
    assets, assets_prev = B("total_assets"), Bp("total_assets")
    borrowings, cash = B("borrowings"), num(bs.get("cash"))
    avg_equity, avg_assets = avg2(equity, equity_prev), avg2(assets, assets_prev)
    pp, bp_, cp = ctx.pl_period, ctx.bs_period, ctx.cf_period
    mcap = num(ctx.market_cap)

    # ---- size and valuation
    put("market_cap", mcap, "INR_CR", {"price": ctx.price, "shares": ctx.shares}, bp_)
    ev = None
    if mcap is not None and borrowings is not None and not ctx.is_lender:
        ev = mcap + borrowings + (num(bs.get("minority_interest")) or 0.0) - (cash or 0.0)
    put("enterprise_value", ev, "INR_CR",
        {"market_cap": mcap, "borrowings": borrowings, "minority_interest": bs.get("minority_interest"), "cash": cash},
        bp_, reason="not meaningful for banks and NBFCs (debt is their raw material)" if ctx.is_lender else None)
    put("pe", div(mcap, pat) if (pat or 0) > 0 else None, "x", {"market_cap": mcap, "net_profit": pat}, pp,
        reason="earnings are zero or negative" if pat is not None and pat <= 0 else None)
    put("pb", div(mcap, equity) if (equity or 0) > 0 else None, "x", {"market_cap": mcap, "shareholders_funds": equity}, bp_,
        reason="net worth is zero or negative" if equity is not None and equity <= 0 else None)
    put("ps", div(mcap, revenue) if (revenue or 0) > 0 else None, "x", {"market_cap": mcap, "sales": revenue}, pp)
    put("ev_ebitda", div(ev, ebitda) if (ebitda or 0) > 0 else None, "x", {"enterprise_value": ev, "ebitda": ebitda}, pp,
        reason=("not used for banks and NBFCs" if ctx.is_lender else
                "EBITDA is zero or negative" if ebitda is not None and ebitda <= 0 else None))
    put("ev_sales", div(ev, revenue) if (revenue or 0) > 0 else None, "x", {"enterprise_value": ev, "sales": revenue}, pp,
        reason="not used for banks and NBFCs" if ctx.is_lender else None)
    cfo, capex = C("cfo"), num(cf.get("capex"))
    fcf = C("fcf")
    put("p_cfo", div(mcap, cfo) if (cfo or 0) > 0 else None, "x", {"market_cap": mcap, "cfo": cfo}, cp,
        reason="operating cash flow is zero or negative" if cfo is not None and cfo <= 0 else None)
    put("p_fcf", div(mcap, fcf) if (fcf or 0) > 0 and not ctx.is_financial else None, "x",
        {"market_cap": mcap, "free_cash_flow": fcf}, cp,
        reason=("free cash flow is not a meaningful measure for banks, NBFCs and insurers" if ctx.is_financial else
                "free cash flow is zero or negative" if fcf is not None and fcf <= 0 else None))
    pe = out["pe"].value
    g3 = num(ctx.eps_growth_3y)
    put("peg", div(pe, g3) if pe is not None and (g3 or 0) > 0 else None, "x", {"pe": pe, "eps_growth_3y_pct": g3}, pp,
        reason="profit growth is zero or negative" if g3 is not None and g3 <= 0 else None)
    put("earnings_yield", pct(ebit, ev) if (ev or 0) > 0 else None, "pct", {"ebit": ebit, "enterprise_value": ev}, pp,
        reason="not used for banks and NBFCs" if ctx.is_lender else None)

    # ---- per share
    shares = num(ctx.shares)
    shares_cr = None if shares is None else shares / 1e7
    eps = div(pat, shares_cr)
    put("eps", eps, "INR", {"net_profit": pat, "shares_cr": shares_cr}, pp)
    put("bvps", div(equity, shares_cr), "INR", {"shareholders_funds": equity, "shares_cr": shares_cr}, bp_)
    put("sales_per_share", div(revenue, shares_cr), "INR", {"sales": revenue, "shares_cr": shares_cr}, pp)
    dividend = num(ctx.dividend_amount)
    dps = div(dividend, shares_cr)
    put("dps", dps, "INR", {"dividend_amount": dividend, "shares_cr": shares_cr}, cp)
    put("dividend_yield", pct(dps, ctx.price), "pct", {"dps": dps, "price": ctx.price}, cp)
    put("dividend_payout", pct(dividend, pat) if (pat or 0) > 0 else None, "pct", {"dividends": dividend, "net_profit": pat}, cp,
        reason="earnings are zero or negative" if pat is not None and pat <= 0 else None)

    # ---- returns
    no_avg = "; closing balance used (no opening balance)" if equity_prev is None else ""
    put("roe", pct(pat, avg_equity) if (avg_equity or 0) > 0 else None, "pct",
        {"net_profit": pat, "avg_shareholders_funds": avg_equity}, pp,
        reason="net worth is zero or negative" if avg_equity is not None and avg_equity <= 0 else None,
        status="estimated" if (equity_prev is None and equity is not None and ctx.status == "reported") else None)
    ce, ce_prev = B("capital_employed"), Bp("capital_employed")
    avg_ce = avg2(ce, ce_prev)
    put("roce", pct(ebit, avg_ce) if (avg_ce or 0) > 0 and not ctx.is_lender else None, "pct",
        {"ebit": ebit, "avg_capital_employed": avg_ce}, pp,
        reason="not used for banks and NBFCs (use ROA and ROE)" if ctx.is_lender else None)
    rate, rate_est = effective_tax_rate(pl)
    ic, ic_prev = B("invested_capital"), Bp("invested_capital")
    avg_ic = avg2(ic, ic_prev)
    nopat = mul(ebit, 1 - rate)
    put("roic", pct(nopat, avg_ic) if (avg_ic or 0) > 0 and not ctx.is_lender else None, "pct",
        {"ebit": ebit, "tax_rate": rate, "avg_invested_capital": avg_ic}, pp,
        reason="not used for banks and NBFCs" if ctx.is_lender else None,
        status="estimated" if rate_est else None)
    put("roa", pct(pat, avg_assets) if (avg_assets or 0) > 0 else None, "pct", {"net_profit": pat, "avg_total_assets": avg_assets}, pp)
    _ = no_avg

    # ---- margins
    lender_reason = "not used for banks and NBFCs" if ctx.is_lender else None
    put("opm", pct(op, revenue) if (revenue or 0) > 0 and not ctx.is_lender else None, "pct",
        {"operating_profit": op, "sales": revenue}, pp, reason=lender_reason)
    put("ebitda_margin", pct(ebitda, revenue) if (revenue or 0) > 0 and not ctx.is_lender else None, "pct",
        {"ebitda": ebitda, "sales": revenue}, pp, reason=lender_reason)
    put("ebit_margin", pct(ebit, revenue) if (revenue or 0) > 0 and not ctx.is_lender else None, "pct",
        {"ebit": ebit, "sales": revenue}, pp, reason=lender_reason)
    put("npm", pct(pat, revenue) if (revenue or 0) > 0 else None, "pct", {"net_profit": pat, "sales": revenue}, pp)
    put("tax_rate", pct(pl.get("tax"), pbt) if (pbt or 0) > 0 else None, "pct", {"tax": pl.get("tax"), "pbt": pbt}, pp,
        reason="profit before tax is zero or negative" if pbt is not None and pbt <= 0 else None)
    exc = num(pl.get("exceptional_items"))
    put("pat_ex_exceptional", None if pat is None else pat - (exc or 0.0) * (1 - rate), "INR_CR",
        {"net_profit": pat, "exceptional_items": exc, "tax_rate": rate}, pp,
        status="adjusted" if exc else None)

    # ---- efficiency
    put("asset_turnover", div(revenue, avg_assets), "x", {"sales": revenue, "avg_total_assets": avg_assets}, pp)
    avg_block = avg2(num(bs.get("net_block")), num(bsp.get("net_block")))
    put("fixed_asset_turnover", div(revenue, avg_block) if not ctx.is_financial else None, "x",
        {"sales": revenue, "avg_net_block": avg_block}, pp,
        reason="not used for financial companies" if ctx.is_financial else None)
    fin_reason = "working-capital days do not apply to financial companies" if ctx.is_financial else None
    rec, inv, pay = num(bs.get("receivables")), num(bs.get("inventory")), num(bs.get("payables"))
    dd = mul(div(rec, revenue), 365) if not ctx.is_financial and (revenue or 0) > 0 else None
    idays = mul(div(inv, revenue), 365) if not ctx.is_financial and (revenue or 0) > 0 else None
    pdays = mul(div(pay, revenue), 365) if not ctx.is_financial and (revenue or 0) > 0 else None
    put("debtor_days", dd, "days", {"receivables": rec, "sales": revenue}, bp_, reason=fin_reason)
    put("inventory_days", idays, "days", {"inventory": inv, "sales": revenue}, bp_, reason=fin_reason)
    put("payable_days", pdays, "days", {"trade_payables": pay, "sales": revenue}, bp_, reason=fin_reason)
    ccc = None if dd is None or idays is None or pdays is None else dd + idays - pdays
    put("cash_conversion_cycle", ccc, "days", {"debtor_days": dd, "inventory_days": idays, "creditor_days": pdays}, bp_,
        reason=fin_reason)

    # ---- leverage and liquidity
    put("debt_to_equity", div(borrowings, equity) if (equity or 0) > 0 and not ctx.is_lender else None, "x",
        {"borrowings": borrowings, "shareholders_funds": equity}, bp_,
        reason=("borrowing is a lender's raw material; use capital adequacy instead" if ctx.is_lender else
                "net worth is zero or negative" if equity is not None and equity <= 0 else None))
    net_debt = B("net_debt")
    put("net_debt", net_debt if not ctx.is_lender else None, "INR_CR", {"borrowings": borrowings, "cash": cash}, bp_,
        reason=lender_reason)
    put("net_debt_to_ebitda", div(net_debt, ebitda) if (ebitda or 0) > 0 and not ctx.is_lender else None, "x",
        {"net_debt": net_debt, "ebitda": ebitda}, pp,
        reason=(lender_reason or ("EBITDA is zero or negative" if ebitda is not None and ebitda <= 0 else None)))
    if interest is not None and interest == 0 and ebit is not None:
        put("interest_coverage", None, "x", {"ebit": ebit, "interest": interest}, pp, reason="no interest cost (debt-free)")
    else:
        put("interest_coverage", div(ebit, interest) if not ctx.is_lender else None, "x",
            {"ebit": ebit, "interest": interest}, pp, reason=lender_reason)
    ca, cl = num(bs.get("current_assets")), num(bs.get("current_liabilities"))
    put("current_ratio", div(ca, cl) if not ctx.is_financial else None, "x", {"current_assets": ca, "current_liabilities": cl},
        bp_, reason="not used for financial companies" if ctx.is_financial else None)
    put("quick_ratio", div(sub(ca, inv or 0.0), cl) if not ctx.is_financial else None, "x",
        {"current_assets": ca, "inventory": inv, "current_liabilities": cl}, bp_,
        reason="not used for financial companies" if ctx.is_financial else None)

    # ---- cash
    fcf_reason = "free cash flow is not a meaningful measure for banks, NBFCs and insurers" if ctx.is_financial else None
    put("fcf", fcf if not ctx.is_financial else None, "INR_CR", {"cfo": cfo, "capex": capex}, cp, reason=fcf_reason)
    put("cfo_to_pat", div(cfo, pat) if (pat or 0) > 0 and not ctx.is_financial else None, "x", {"cfo": cfo, "net_profit": pat}, cp,
        reason=("operating cash flow of a lender mostly reflects loan growth" if ctx.is_financial else
                "earnings are zero or negative" if pat is not None and pat <= 0 else None))
    put("cfo_to_ebitda", div(cfo, ebitda) if (ebitda or 0) > 0 and not ctx.is_financial else None, "x",
        {"cfo": cfo, "ebitda": ebitda}, cp, reason=fcf_reason)
    put("fcf_margin", pct(fcf, revenue) if (revenue or 0) > 0 and not ctx.is_financial else None, "pct",
        {"free_cash_flow": fcf, "sales": revenue}, cp, reason=fcf_reason)

    # ---- DuPont
    for k, m in dupont(pl, bs, bsp).items():
        m.period, m.basis, m.source = pp, ctx.basis, ctx.source
        out[k] = m

    # ---- banks and NBFCs
    if ctx.is_lender:
        nii = P("nii")
        put("nim", pct(nii, avg_assets), "pct", {"net_interest_income": nii, "avg_total_assets": avg_assets}, pp,
            status="estimated")
        income = add(nii, P("other_income") or 0.0)
        opex = num(pl.get("operating_expenses"))
        put("cost_to_income", pct(opex, income) if (income or 0) > 0 else None, "pct",
            {"operating_expenses": opex, "net_interest_income": nii, "other_income": P("other_income")}, pp)
        adv = avg2(num(bs.get("advances")), num(bsp.get("advances")))
        put("credit_cost", pct(pl.get("provisions"), adv), "pct", {"provisions": pl.get("provisions"), "avg_advances": adv}, pp)
        nnpa = num(bs.get("nnpa"))
        abv = None if equity is None or nnpa is None else equity - nnpa
        put("p_abv", div(mcap, abv) if (abv or 0) > 0 else None, "x", {"market_cap": mcap, "shareholders_funds": equity, "net_npa": nnpa}, bp_)
        for key in ("gnpa_pct", "nnpa_pct", "casa_pct", "car_pct", "cet1_pct"):
            put(key, bs.get(key), "pct", {key: bs.get(key)}, bp_, reason="not reported by the loaded source")
    if ctx.gap:
        for m in out.values():
            missing = m.inputs.get("sales", 0.0) is None if ctx.gap_sales_only else any(num(v) is None for v in m.inputs.values())
            if m.value is None and missing and (m.reason or "").startswith("missing input"):
                m.reason = f"{m.reason}. {ctx.gap}"
    return out


def dupont(pl: dict, bs: dict, bs_prev: dict) -> dict[str, Metric]:
    """Five-stage DuPont: ROE = tax burden x interest burden x EBIT margin x asset turnover x leverage."""
    pat, pbt = resolve(pl, "pat"), resolve(pl, "pbt")
    ebit, revenue = resolve(pl, "ebit"), resolve(pl, "revenue")
    avg_assets = avg2(resolve(bs, "total_assets"), resolve(bs_prev, "total_assets"))
    avg_equity = avg2(resolve(bs, "equity"), resolve(bs_prev, "equity"))
    tax_burden = div(pat, pbt)
    interest_burden = div(pbt, ebit)
    ebit_margin = div(ebit, revenue)
    turnover = div(revenue, avg_assets)
    leverage = div(avg_assets, avg_equity) if (avg_equity or 0) > 0 else None
    product = mul(tax_burden, interest_burden, ebit_margin, turnover, leverage)
    return {
        "dupont_tax_burden": metric("dupont_tax_burden", tax_burden, "x", {"net_profit": pat, "pbt": pbt}),
        "dupont_interest_burden": metric("dupont_interest_burden", interest_burden, "x", {"pbt": pbt, "ebit": ebit}),
        "dupont_ebit_margin": metric("dupont_ebit_margin", ebit_margin, "x", {"ebit": ebit, "sales": revenue}),
        "dupont_asset_turnover": metric("dupont_asset_turnover", turnover, "x", {"sales": revenue, "avg_total_assets": avg_assets}),
        "dupont_leverage": metric("dupont_leverage", leverage, "x", {"avg_total_assets": avg_assets, "avg_shareholders_funds": avg_equity}),
        "dupont_roe": metric("dupont_roe", None if product is None else product * 100, "pct",
                             {"tax_burden": tax_burden, "interest_burden": interest_burden, "ebit_margin": ebit_margin,
                              "asset_turnover": turnover, "equity_multiplier": leverage}),
    }
