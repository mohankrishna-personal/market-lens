"""Valuation models. Pure functions: inputs in, a full working table out.

Every result is an estimate built from the stated assumptions, never a target price.
Rates are fractions (0.12 = 12%); amounts are Rs crore; per-share values are Rs.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass, field

from .core import num


class ValuationError(ValueError):
    pass


@dataclass
class DcfInputs:
    base_revenue: float                       # latest twelve months of sales
    stages: list[tuple[int, float]]           # [(years, yearly sales growth), ...] in order
    ebitda_margin: float
    tax_rate: float
    depreciation_pct: float                   # depreciation as a share of sales
    capex_pct: float                          # capital expenditure as a share of sales
    wc_pct: float                             # extra working capital needed per rupee of extra sales
    discount_rate: float                      # WACC for FCFF, cost of equity for FCFE
    terminal_growth: float
    net_debt: float = 0.0                     # borrowings less cash (FCFF only)
    minority_interest: float = 0.0
    shares: float = 0.0                       # count
    debt_funding: float = 0.0                 # FCFE: share of reinvestment funded by new borrowing
    interest: float = 0.0                     # FCFE: yearly interest cost, held at today's level

    def checked(self) -> DcfInputs:
        if not self.base_revenue or self.base_revenue <= 0:
            raise ValuationError("Sales must be positive.")
        if not self.stages or any(y <= 0 for y, _ in self.stages):
            raise ValuationError("Give at least one growth stage with a positive number of years.")
        if sum(y for y, _ in self.stages) > 40:
            raise ValuationError("The forecast period is limited to 40 years.")
        if self.discount_rate <= self.terminal_growth:
            raise ValuationError("The discount rate must be above the terminal growth rate, or the value has no limit.")
        if self.discount_rate <= 0 or self.discount_rate > 0.6:
            raise ValuationError("The discount rate must be between 0% and 60%.")
        if not self.shares or self.shares <= 0:
            raise ValuationError("The share count is missing.")
        return self


def _project(i: DcfInputs, equity: bool) -> dict:
    i.checked()
    rows = []
    revenue = i.base_revenue
    pv_total = 0.0
    year = 0
    cash = 0.0
    for years, growth in i.stages:
        for _ in range(int(years)):
            year += 1
            prev = revenue
            revenue = prev * (1 + growth)
            ebitda = revenue * i.ebitda_margin
            dep = revenue * i.depreciation_pct
            ebit = ebitda - dep
            capex = revenue * i.capex_pct
            wc = (revenue - prev) * i.wc_pct
            if equity:
                pbt = ebit - i.interest
                tax = max(pbt, 0.0) * i.tax_rate
                reinvest = capex - dep + wc
                cash = pbt - tax + dep - capex - wc + i.debt_funding * max(reinvest, 0.0)
            else:
                tax = max(ebit, 0.0) * i.tax_rate
                cash = ebit - tax + dep - capex - wc
            factor = (1 + i.discount_rate) ** year
            pv = cash / factor
            pv_total += pv
            rows.append({"year": year, "growth": growth, "revenue": revenue, "ebitda": ebitda, "depreciation": dep, "ebit": ebit,
                         "tax": tax, "capex": capex, "working_capital": wc, "cash_flow": cash, "discount_factor": 1 / factor,
                         "present_value": pv})
    terminal = cash * (1 + i.terminal_growth) / (i.discount_rate - i.terminal_growth)
    pv_terminal = terminal / (1 + i.discount_rate) ** year
    total = pv_total + pv_terminal
    if equity:
        equity_value = total
        enterprise = None
    else:
        enterprise = total
        equity_value = total - i.net_debt - i.minority_interest
    per_share = equity_value * 1e7 / i.shares
    return {"method": "fcfe" if equity else "fcff", "rows": rows, "pv_cash_flows": pv_total, "terminal_value": terminal,
            "pv_terminal": pv_terminal, "terminal_share": pv_terminal / total if total else None,
            "enterprise_value": enterprise, "equity_value": equity_value, "value_per_share": per_share,
            "inputs": asdict(i)}


def dcf_fcff(i: DcfInputs) -> dict:
    """Free cash flow to the firm, discounted at WACC; net debt and minority interest are then deducted."""
    return _project(i, equity=False)


def dcf_fcfe(i: DcfInputs) -> dict:
    """Free cash flow to equity, discounted at the cost of equity."""
    return _project(i, equity=True)


def sensitivity(i: DcfInputs, rate_step: float = 0.01, growth_step: float = 0.005, equity: bool = False) -> dict:
    """5 x 5 table of value per share: discount rate down the side, terminal growth across the top."""
    rates = [i.discount_rate + rate_step * k for k in (-2, -1, 0, 1, 2)]
    growths = [i.terminal_growth + growth_step * k for k in (-2, -1, 0, 1, 2)]
    grid: list[list[float | None]] = []
    for r in rates:
        row: list[float | None] = []
        for g in growths:
            try:
                row.append(_project(DcfInputs(**{**asdict(i), "discount_rate": r, "terminal_growth": g}), equity)["value_per_share"])
            except ValuationError:
                row.append(None)
        grid.append(row)
    return {"discount_rates": rates, "terminal_growths": growths, "values": grid}


def scenarios(i: DcfInputs, growth_shift: float = 0.03, margin_shift: float = 0.02, rate_shift: float = 0.01,
              equity: bool = False) -> dict:
    """Bear, base and bull: growth and margin moved down/up and the discount rate up/down by the stated shifts."""
    out = {}
    for name, sign in (("bear", -1), ("base", 0), ("bull", 1)):
        d = asdict(i)
        d["stages"] = [(y, g + sign * growth_shift) for y, g in i.stages]
        d["ebitda_margin"] = i.ebitda_margin + sign * margin_shift
        d["discount_rate"] = i.discount_rate - sign * rate_shift
        try:
            res = _project(DcfInputs(**d), equity)
            out[name] = {"value_per_share": res["value_per_share"], "equity_value": res["equity_value"],
                         "assumptions": {"growth_shift": sign * growth_shift, "margin_shift": sign * margin_shift,
                                         "discount_rate": d["discount_rate"]}}
        except ValuationError as exc:
            out[name] = {"value_per_share": None, "reason": str(exc)}
    return out


def reverse_dcf(i: DcfInputs, price: float, equity: bool = False, lo: float = -0.5, hi: float = 1.0) -> dict:
    """The first-stage sales growth at which the model's value per share equals today's price."""
    if not price or price <= 0:
        raise ValuationError("The current price is missing.")

    def value(g: float) -> float:
        d = asdict(i)
        d["stages"] = [(i.stages[0][0], g), *i.stages[1:]]
        return _project(DcfInputs(**d), equity)["value_per_share"]

    v_lo, v_hi = value(lo), value(hi)
    if not (min(v_lo, v_hi) <= price <= max(v_lo, v_hi)):
        return {"implied_growth": None, "reason": "no growth rate between -50% and +100% a year explains this price with these assumptions",
                "value_at_low": v_lo, "value_at_high": v_hi}
    for _ in range(80):
        mid = (lo + hi) / 2
        if (value(mid) - price) * (v_lo - price) > 0:
            lo = mid
        else:
            hi = mid
    g = (lo + hi) / 2
    return {"implied_growth": g, "years": i.stages[0][0], "reason": None}


def margin_of_safety(value: float | None, price: float | None) -> float | None:
    """How far the price sits below the estimate, as a percentage of the estimate (negative: above it)."""
    v, p = num(value), num(price)
    if v is None or p is None or v <= 0:
        return None
    return (v - p) / v * 100.0


def graham_number(eps: float | None, bvps: float | None) -> tuple[float | None, str | None]:
    e, b = num(eps), num(bvps)
    if e is None or b is None:
        return None, "EPS or book value per share is missing"
    if e <= 0 or b <= 0:
        return None, "needs positive earnings and positive book value"
    return math.sqrt(22.5 * e * b), None


def eps_multiple(eps: float | None, growth: float, years: int, exit_pe: float, discount_rate: float) -> tuple[float | None, str | None]:
    """Grow EPS for `years`, apply an exit P/E, and discount the result back to today."""
    e = num(eps)
    if e is None or e <= 0:
        return None, "needs positive earnings per share"
    if years <= 0 or exit_pe <= 0 or discount_rate <= -1:
        return None, "years and exit P/E must be positive"
    return e * (1 + growth) ** years * exit_pe / (1 + discount_rate) ** years, None


def book_value_model(bvps: float | None, roe: float, payout: float, years: int, exit_pb: float,
                     discount_rate: float) -> tuple[float | None, str | None]:
    """Compound book value at ROE x (1 - payout), apply an exit P/B, add discounted dividends."""
    b = num(bvps)
    if b is None or b <= 0:
        return None, "needs positive book value per share"
    if years <= 0 or exit_pb <= 0:
        return None, "years and exit P/B must be positive"
    value = 0.0
    for t in range(1, years + 1):
        earnings = b * roe
        value += earnings * payout / (1 + discount_rate) ** t
        b += earnings * (1 - payout)
    return value + b * exit_pb / (1 + discount_rate) ** years, None


def ddm(dps: float | None, growth: float, cost_of_equity: float, high_growth: float | None = None,
        high_years: int = 0) -> tuple[float | None, str | None]:
    """Dividend discount model: Gordon growth, or two stages when `high_growth` and `high_years` are given."""
    d = num(dps)
    if d is None or d <= 0:
        return None, "the company paid no dividend in the latest year"
    if cost_of_equity <= growth:
        return None, "the cost of equity must be above the long-term dividend growth rate"
    value, div_t = 0.0, d
    for t in range(1, high_years + 1):
        div_t *= 1 + (high_growth or 0.0)
        value += div_t / (1 + cost_of_equity) ** t
    terminal = div_t * (1 + growth) / (cost_of_equity - growth)
    return value + terminal / (1 + cost_of_equity) ** high_years, None


def residual_income(bvps: float | None, roe: float, cost_of_equity: float, years: int = 10, payout: float = 0.2,
                    terminal_growth: float = 0.0) -> tuple[float | None, str | None]:
    """Book value plus the present value of profits earned above the cost of equity (used for lenders)."""
    b = num(bvps)
    if b is None or b <= 0:
        return None, "needs positive book value per share"
    if cost_of_equity <= terminal_growth:
        return None, "the cost of equity must be above the terminal growth rate"
    value, book = b, b
    ri = 0.0
    for t in range(1, years + 1):
        ri = book * (roe - cost_of_equity)
        value += ri / (1 + cost_of_equity) ** t
        book += book * roe * (1 - payout)
    terminal = ri * (1 + terminal_growth) / (cost_of_equity - terminal_growth)
    return value + terminal / (1 + cost_of_equity) ** years, None


def justified_pb(roe: float, cost_of_equity: float, growth: float) -> tuple[float | None, str | None]:
    """P/B a lender deserves for its ROE: (ROE - g) / (cost of equity - g)."""
    if cost_of_equity <= growth:
        return None, "the cost of equity must be above the growth rate"
    return (roe - growth) / (cost_of_equity - growth), None


def peg(pe: float | None, growth_pct: float | None) -> tuple[float | None, str | None]:
    p, g = num(pe), num(growth_pct)
    if p is None or g is None:
        return None, "P/E or growth is missing"
    if g <= 0:
        return None, "profit growth is zero or negative"
    return p / g, None


@dataclass
class Band:
    mean: float | None = None
    median: float | None = None
    sd: float | None = None
    low2: float | None = None
    low1: float | None = None
    high1: float | None = None
    high2: float | None = None
    current: float | None = None
    percentile: float | None = None
    zone: str | None = None
    points: int = 0
    reason: str | None = None
    extra: dict = field(default_factory=dict)


def band(values: list[float | None], current: float | None = None, min_points: int = 12) -> Band:
    """Mean and +/-1 and +/-2 standard deviation lines for a valuation multiple, and where today sits."""
    vals = [float(v) for v in values if v is not None and num(v) is not None and float(v) > 0]
    if len(vals) < min_points:
        return Band(points=len(vals), reason=f"needs at least {min_points} observations, {len(vals)} available")
    mean, sd = statistics.fmean(vals), statistics.pstdev(vals)
    cur = num(current) if current is not None else vals[-1]
    b = Band(mean=mean, median=statistics.median(vals), sd=sd, low2=mean - 2 * sd, low1=mean - sd, high1=mean + sd,
             high2=mean + 2 * sd, current=cur, points=len(vals))
    if cur is not None and cur > 0:
        b.percentile = sum(1 for v in vals if v <= cur) / len(vals) * 100.0
        if sd == 0:
            b.zone = "at its average"
        elif cur <= mean - 2 * sd:
            b.zone = "far below its average (more than 2 SD)"
        elif cur <= mean - sd:
            b.zone = "below its average (more than 1 SD)"
        elif cur >= mean + 2 * sd:
            b.zone = "far above its average (more than 2 SD)"
        elif cur >= mean + sd:
            b.zone = "above its average (more than 1 SD)"
        else:
            b.zone = "within 1 SD of its average"
    return b
