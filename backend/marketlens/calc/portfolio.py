"""Portfolio maths: returns, tax lots, Indian capital gains, diagnostics and the trade journal.

Money and quantities are `Decimal` throughout (exact paise; no float drift in a tax figure).
Rates of return are floats: they are outputs of root finding, not money. Nothing here
returns NaN or Infinity: a value that cannot be computed is None and the caller says why.

Conventions (see docs/DECISIONS.md, decisions 74-80):
* Tax lots are matched first in, first out (the rule for shares held in demat).
* Shares bought and sold on the same day are intraday trades (speculative business income), matched
  with each other before anything touches the delivery lots, as the brokers' tax reports do.
* A split or consolidation changes the quantity and the cost per share of a lot, never its date.
  A bonus creates a new lot with nil cost, acquired on the allotment date (taken as the record date).
* Long term means held for more than twelve months (sale date after the same date a year later).
* Securities transaction tax is part of the economic cost but is not deductible for capital gains.
* Grandfathering (listed equity bought on or before 31 Jan 2018): cost = max(actual cost,
  min(fair market value on 31 Jan 2018, sale value)).
"""
from __future__ import annotations

import bisect
import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

D = Decimal
ZERO = Decimal(0)
ONE = Decimal(1)
PAISA = Decimal("0.01")
GRANDFATHER_DATE = date(2018, 1, 31)


# ============================================================================ numbers

def dec(v) -> Decimal | None:
    """Exact decimal from text, int, float or Decimal; None for missing or non-finite values."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, Decimal):
        return v if v.is_finite() else None
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(repr(v)) if math.isfinite(v) else None
    s = str(v).strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if s in ("", "-", "—", "NA", "N/A", "nan", "None"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    try:
        out = Decimal(s)
    except InvalidOperation:
        return None
    if not out.is_finite():
        return None
    return -out if neg else out


def plain(v: Decimal) -> str:
    """Decimal as plain text without exponent or trailing zeros: 10 -> '10', 2501.50 -> '2501.5'."""
    s = format(v, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def money(v: Decimal | None) -> Decimal | None:
    """Round to the paisa, half up (the convention on contract notes)."""
    return None if v is None else v.quantize(PAISA, rounding=ROUND_HALF_UP)


def fnum(v) -> float | None:
    """Decimal -> float for the JSON payload (None stays None)."""
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(d.day, last))


def fy_of(d: date) -> str:
    """Indian financial year label of a date: 15 Jun 2024 -> 'FY2024-25'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"FY{start}-{(start + 1) % 100:02d}"


def fy_bounds(label: str) -> tuple[date, date]:
    start = int(label[2:6])
    return date(start, 4, 1), date(start + 1, 3, 31)


# ============================================================================ returns

def xnpv(rate: float, flows: list[tuple[date, float]]) -> float:
    t0 = flows[0][0]
    return sum(v / (1.0 + rate) ** ((d - t0).days / 365.0) for d, v in flows)


def xirr(flows: Sequence[tuple[date, Decimal | float]]) -> float | None:
    """Annual rate r with sum(v / (1 + r) ** (days / 365)) = 0, as Excel's XIRR (flows signed:
    money paid in is negative, money received and the closing value positive).

    None when there is no answer: fewer than one inflow and one outflow, all flows on one day,
    or no sign change of the net present value between -99.9999999% and +100,000% a year.
    """
    pts = sorted(((d, float(v)) for d, v in flows if v is not None and float(v) != 0.0), key=lambda x: x[0])
    if len(pts) < 2 or not any(v > 0 for _, v in pts) or not any(v < 0 for _, v in pts):
        return None
    if pts[0][0] == pts[-1][0]:
        return None
    from scipy.optimize import brentq

    grid = [-0.999999999, -0.9999999, -0.99999, -0.9999, -0.999, -0.99, -0.95, -0.9, -0.75, -0.5, -0.3, -0.15, 0.0, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0,
            1.5, 2.0, 3.0, 5.0, 10.0, 30.0, 100.0, 1000.0]

    def f(r: float) -> float:
        try:
            return xnpv(r, pts)
        except (OverflowError, ZeroDivisionError):
            return math.nan

    vals = [(r, f(r)) for r in grid]
    roots: list[float] = []
    for (a, fa), (b, fb) in zip(vals, vals[1:], strict=False):
        if not (math.isfinite(fa) and math.isfinite(fb)):
            continue
        if fa == 0.0:
            roots.append(a)
        elif fa * fb < 0:
            roots.append(brentq(f, a, b, xtol=1e-12, rtol=1e-12, maxiter=200))
    if not roots:
        return None
    # Several sign changes are rare (flows that switch sign repeatedly); take the root nearest 10%.
    return min(roots, key=lambda r: abs(r - 0.1))


def cagr(start_value: float | Decimal | None, end_value: float | Decimal | None, days: int) -> float | None:
    """Compound annual growth rate; None for a non-positive start or end, or under a year."""
    if start_value is None or end_value is None or days < 365:
        return None
    s, e = float(start_value), float(end_value)
    if s <= 0 or e <= 0:
        return None
    return (e / s) ** (365.0 / days) - 1.0


def time_weighted(series: list[tuple[date, float, float, float]]) -> dict:
    """Time-weighted return from a daily valuation series.

    Each point is (date, value at the close, net money put in that day, cash paid out that day).
    Money put in is buys less sales; cash paid out is dividends. Daily return:
    r_t = (V_t + paid_t - put_in_t) / V_{t-1} - 1, chained; on the first day (or after the portfolio was empty)
    r_t = (V_t + paid_t) / put_in_t - 1, so the charges and the move on the day of purchase count.
    Returns the cumulative return, its annualised form (only for at least a year) and the unit-value path.
    """
    unit = 1.0
    path: list[tuple[date, float]] = []
    prev: float | None = None
    first: date | None = None
    last: date | None = None
    for d, value, put_in, paid in series:
        r: float | None = None
        if prev is not None and prev > 0:
            r = (value + paid - put_in) / prev - 1.0
        elif put_in > 0:                        # the first day (or a fresh start): measured against the money put in
            r = (value + paid) / put_in - 1.0
        if r is not None and math.isfinite(r) and r > -1.0:
            unit *= 1.0 + r
        if value > 0 and first is None:
            first = d
        if first is not None:
            path.append((d, unit))
            last = d
        prev = value
    if first is None or last is None:
        return {"total": None, "annualised": None, "days": 0, "path": []}
    days = (last - first).days
    total = unit - 1.0
    ann = unit ** (365.0 / days) - 1.0 if days >= 365 and unit > 0 else None
    return {"total": total, "annualised": ann, "days": days, "path": path}


# ============================================================================ ledger

@dataclass
class Trade:
    """One recorded buy or sell (or an opening balance, a manual bonus or a split)."""
    id: int | str
    isin: str
    kind: str                       # buy | sell | opening | bonus | split
    date: date
    qty: Decimal
    price: Decimal | None           # per share; None = cost not known (an opening balance)
    charges: Decimal = ZERO         # every charge on the trade, STT included
    stt: Decimal = ZERO             # the securities transaction tax inside `charges`
    ratio: Decimal | None = None    # split: new shares per old share
    asset: str = "equity"           # equity | equity_fund | other_fund


@dataclass
class Action:
    """A corporate action from the exchange's records that changes share counts."""
    isin: str
    kind: str                       # split | consolidation | bonus
    ex_date: date
    allot_date: date                # bonus lots are acquired on this date
    ratio: Decimal                  # split/consolidation: new shares per old; bonus: new shares per held
    note: str = ""


@dataclass
class Lot:
    id: str
    isin: str
    acquired: date
    qty: Decimal
    unit_cost: Decimal | None       # economic cost per share (all charges)
    unit_cost_tax: Decimal | None   # cost per share for tax (STT excluded)
    origin: str                     # buy | opening | bonus
    source_id: int | str | None
    fmv_unit: Decimal | None = None  # highest price on 31 Jan 2018 (split-adjusted), for grandfathering
    asset: str = "equity"


@dataclass
class Match:
    """A sale matched against a lot (or intraday against a same-day buy)."""
    isin: str
    sell_id: int | str
    sell_date: date
    buy_date: date | None
    qty: Decimal
    sale_value: Decimal             # quantity x price, before charges
    proceeds: Decimal               # after every sale charge
    proceeds_tax: Decimal           # after sale charges except STT
    cost: Decimal | None            # economic cost
    cost_tax: Decimal | None        # actual cost for tax
    fmv: Decimal | None = None      # fair market value on 31 Jan 2018 for this quantity
    cost_for_tax: Decimal | None = None  # after grandfathering
    term: str = "short"             # short | long | intraday | unmatched
    asset: str = "equity"
    lot_origin: str | None = None
    lot_id: str | None = None
    grandfathered: bool = False
    note: str | None = None

    @property
    def gain(self) -> Decimal | None:
        return None if self.cost is None else self.proceeds - self.cost

    @property
    def gain_tax(self) -> Decimal | None:
        return None if self.cost_for_tax is None else self.proceeds_tax - self.cost_for_tax

    @property
    def holding_days(self) -> int | None:
        return None if self.buy_date is None else (self.sell_date - self.buy_date).days


@dataclass
class Ledger:
    lots: list[Lot] = field(default_factory=list)          # open lots at the end
    matches: list[Match] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)       # corporate actions applied, with their effect
    warnings: list[dict] = field(default_factory=list)


def is_long_term(acquired: date, sold: date, months: int = 12) -> bool:
    """Held for more than `months` months: sold after the same calendar date `months` later."""
    return sold > add_months(acquired, months)


def build_ledger(trades: list[Trade], actions: list[Action] | None = None,
                 fmv_2018: dict[str, Decimal] | None = None, lt_months: dict[str, int] | None = None) -> Ledger:
    """Replay trades and corporate actions in date order, first in first out.

    `fmv_2018` gives each ISIN's highest price on 31 Jan 2018 (on that day's share base); lots held on that
    date carry it and it is divided by any later split. `lt_months` sets the long-term threshold per asset type.
    """
    lt_months = {"equity": 12, "equity_fund": 12, "other_fund": 24, **(lt_months or {})}
    fmv_2018 = fmv_2018 or {}
    out = Ledger()
    by_isin: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        by_isin[t.isin].append(t)
    acts: dict[str, list[Action]] = defaultdict(list)
    for a in actions or []:
        acts[a.isin].append(a)
    for isin in sorted(set(by_isin) | set(acts)):
        _replay(isin, sorted(by_isin.get(isin, []), key=lambda t: (t.date, str(t.id))),
                sorted(acts.get(isin, []), key=lambda a: a.ex_date), fmv_2018.get(isin), lt_months, out)
    return out


def _lot_cost(t: Trade, qty: Decimal) -> tuple[Decimal | None, Decimal | None]:
    """Unit cost (economic, tax) of `qty` of the shares bought in `t`; charges follow the quantity."""
    if t.price is None or qty == 0 or t.qty == 0:
        return None, None
    charges = t.charges * qty / t.qty
    stt = t.stt * qty / t.qty
    total = t.price * qty + charges
    return total / qty, (total - stt) / qty


def _replay(isin: str, trades: list[Trade], actions: list[Action], fmv: Decimal | None,
            lt_months: dict[str, int], out: Ledger) -> None:
    lots: list[Lot] = []
    days = sorted({t.date for t in trades} | {a.ex_date for a in actions})
    ai = 0
    seq = 0
    for day in days:
        # 1. Corporate actions take effect before the day's trades (a buy on the ex-date does not qualify).
        while ai < len(actions) and actions[ai].ex_date == day:
            a = actions[ai]
            ai += 1
            held = sum((lot.qty for lot in lots), ZERO)
            if held <= 0:
                continue
            if a.kind in ("split", "consolidation"):
                for lot in lots:
                    new_qty = lot.qty * a.ratio
                    if a.kind == "consolidation":
                        new_qty = new_qty.quantize(ONE, rounding=ROUND_DOWN) if new_qty >= 1 else new_qty
                    factor = lot.qty / new_qty if new_qty else ONE
                    lot.qty = new_qty
                    if lot.unit_cost is not None:
                        lot.unit_cost = lot.unit_cost * factor
                    if lot.unit_cost_tax is not None:
                        lot.unit_cost_tax = lot.unit_cost_tax * factor
                    if lot.fmv_unit is not None:
                        lot.fmv_unit = lot.fmv_unit * factor
                out.events.append({"isin": isin, "date": day, "kind": a.kind, "ratio": a.ratio, "held_before": held,
                                   "held_after": sum((lot.qty for lot in lots), ZERO), "note": a.note})
            elif a.kind == "bonus":
                new_lots = []
                for lot in lots:
                    extra = (lot.qty * a.ratio).quantize(ONE, rounding=ROUND_DOWN)
                    if extra <= 0:
                        continue
                    seq += 1
                    new_lots.append(Lot(f"{isin}:{seq}", isin, a.allot_date, extra, ZERO, ZERO, "bonus", None,
                                        fmv if (fmv is not None and a.allot_date <= GRANDFATHER_DATE) else None, lot.asset))
                lots.extend(new_lots)
                added = sum((x.qty for x in new_lots), ZERO)
                out.events.append({"isin": isin, "date": day, "kind": "bonus", "ratio": a.ratio, "held_before": held,
                                   "held_after": held + added, "note": a.note})
        todays = [t for t in trades if t.date == day]
        if not todays:
            continue
        # 2. Manual splits and bonuses recorded as transactions.
        for t in todays:
            if t.kind == "split" and t.ratio:
                for lot in lots:
                    lot.qty = lot.qty * t.ratio
                    for attr in ("unit_cost", "unit_cost_tax", "fmv_unit"):
                        v = getattr(lot, attr)
                        if v is not None:
                            setattr(lot, attr, v / t.ratio)
            elif t.kind == "bonus" and t.qty > 0:
                seq += 1
                lots.append(Lot(f"{isin}:{seq}", isin, t.date, t.qty, ZERO, ZERO, "bonus", t.id,
                                fmv if (fmv is not None and t.date <= GRANDFATHER_DATE) else None, t.asset))
        buys = [t for t in todays if t.kind in ("buy", "opening")]
        sells = [t for t in todays if t.kind == "sell"]
        b_total = sum((t.qty for t in buys if t.kind == "buy"), ZERO)
        s_total = sum((t.qty for t in sells), ZERO)
        intraday = min(b_total, s_total)
        # 3. Intraday: the same day's buys and sells matched with each other, in proportion.
        if intraday > 0:
            buy_cost = sum(((t.price * t.qty + t.charges) * intraday / b_total
                            for t in buys if t.kind == "buy" and t.price is not None), ZERO)
            buy_cost_tax = buy_cost - sum((t.stt * intraday / b_total for t in buys if t.kind == "buy"), ZERO)
            sale = sum((t.price * t.qty * intraday / s_total for t in sells if t.price is not None), ZERO)
            ch = sum((t.charges * intraday / s_total for t in sells), ZERO)
            stt = sum((t.stt * intraday / s_total for t in sells), ZERO)
            out.matches.append(Match(isin, sells[0].id, day, day, intraday, sale, sale - ch, sale - ch + stt,
                                     buy_cost, buy_cost_tax, None, buy_cost_tax, "intraday", sells[0].asset,
                                     note="Bought and sold on the same day: speculative business income, taxed at your slab rate."))
        # 4. Delivery buys become lots.
        for t in buys:
            qty = t.qty * (b_total - intraday) / b_total if (t.kind == "buy" and b_total) else t.qty
            if qty <= 0:
                continue
            uc, uct = _lot_cost(t, qty)
            seq += 1
            lots.append(Lot(f"{isin}:{seq}", isin, t.date, qty, uc, uct, "opening" if t.kind == "opening" else "buy", t.id,
                            fmv if (fmv is not None and t.date <= GRANDFATHER_DATE) else None, t.asset))
        # 5. Delivery sells consume lots first in, first out.
        for t in sells:
            qty = t.qty * (s_total - intraday) / s_total if s_total else t.qty
            if qty <= 0:
                continue
            price = t.price if t.price is not None else ZERO
            # Charges follow the quantity: this delivery part's share of the trade's charges, per share sold.
            charges, stt = t.charges * qty / t.qty, t.stt * qty / t.qty
            remaining = qty
            while remaining > 0 and lots:
                lot = lots[0]
                take = min(lot.qty, remaining)
                sale = price * take
                proceeds = sale - charges * take / qty
                proceeds_tax = proceeds + stt * take / qty
                cost = None if lot.unit_cost is None else lot.unit_cost * take
                cost_tax = None if lot.unit_cost_tax is None else lot.unit_cost_tax * take
                months = lt_months.get(lot.asset, 12)
                long = is_long_term(lot.acquired, t.date, months)
                m = Match(isin, t.id, t.date, lot.acquired, take, sale, proceeds, proceeds_tax, cost, cost_tax,
                          term="long" if long else "short", asset=lot.asset, lot_origin=lot.origin, lot_id=lot.id)
                m.cost_for_tax = cost_tax
                if long and lot.asset in ("equity", "equity_fund") and lot.acquired <= GRANDFATHER_DATE:
                    if lot.fmv_unit is not None:
                        m.fmv = lot.fmv_unit * take
                        m.cost_for_tax = grandfathered_cost(cost_tax, m.fmv, sale)
                        m.grandfathered = m.cost_for_tax != cost_tax
                    else:
                        m.note = "Bought before 1 Feb 2018 but the 31 Jan 2018 price is not available: actual cost used."
                if cost is None:
                    m.note = "The purchase price of these shares is not recorded: enter it to see the gain."
                out.matches.append(m)
                lot.qty -= take
                remaining -= take
                if lot.qty <= 0:
                    lots.pop(0)
            if remaining > 0:
                sale = price * remaining
                proceeds = sale - charges * remaining / qty
                out.matches.append(Match(isin, t.id, t.date, None, remaining, sale, proceeds, proceeds + stt * remaining / qty,
                                         None, None, term="unmatched", asset=t.asset,
                                         note="Sold more shares than the purchases recorded: add the earlier purchase."))
                out.warnings.append({"isin": isin, "kind": "unmatched_sell", "date": t.date, "qty": remaining,
                                     "text": f"{remaining.normalize()} shares sold on {t.date.isoformat()} have no recorded purchase."})
    out.lots.extend(lot for lot in lots if lot.qty > 0)


def grandfathered_cost(actual: Decimal | None, fmv: Decimal, sale_value: Decimal) -> Decimal | None:
    """Cost of acquisition for listed equity bought on or before 31 Jan 2018 and sold long term:
    the higher of the actual cost and the lower of (fair market value on 31 Jan 2018, sale value)."""
    floor = min(fmv, sale_value)
    if actual is None:
        return None
    return max(actual, floor)


def position_on(trades: list[Trade], actions: list[Action], when: date) -> Decimal:
    """Shares held at the end of `when` (trades on that day included, corporate actions applied)."""
    led = build_ledger([t for t in trades if t.date <= when], [a for a in actions if a.ex_date <= when])
    return sum((lot.qty for lot in led.lots), ZERO)


# ============================================================================ capital gains (India)

DEFAULT_TAX_RULES: dict = {
    "periods": [
        {"from": None, "to": "2018-03-31", "stcg_rate": 15.0, "ltcg_rate": 0.0, "ltcg_exemption": 0,
         "label": "Before 1 Apr 2018: long-term gains on listed shares were exempt"},
        {"from": "2018-04-01", "to": "2024-07-22", "stcg_rate": 15.0, "ltcg_rate": 10.0, "ltcg_exemption": 100000,
         "label": "1 Apr 2018 to 22 Jul 2024"},
        {"from": "2024-07-23", "to": None, "stcg_rate": 20.0, "ltcg_rate": 12.5, "ltcg_exemption": 125000,
         "label": "From 23 Jul 2024 (Budget July 2024; unchanged in the Budgets of 2025 and 2026)"},
    ],
    "cess_pct": 4.0,
    "lt_months_equity": 12,
    "grandfather_date": "2018-01-31",
    "confirmed": False,
}


def rule_for(day: date, rules: dict) -> dict:
    for p in rules["periods"]:
        lo = date.fromisoformat(p["from"]) if p.get("from") else date.min
        hi = date.fromisoformat(p["to"]) if p.get("to") else date.max
        if lo <= day <= hi:
            return p
    return rules["periods"][-1]


def fy_tax(matches: list[Match], rules: dict, include_cess: bool = True) -> dict:
    """Capital gains on listed equity and equity funds for one financial year, Indian rules.

    Order: losses net within their own kind; a remaining short-term loss is set off against long-term
    gains; a long-term loss only against long-term gains. Losses and the long-term exemption are applied
    to the most highly taxed gains first. Intraday trades and other funds are reported, not taxed here.
    """
    st_gain: dict[float, Decimal] = defaultdict(lambda: ZERO)
    lt_gain: dict[float, Decimal] = defaultdict(lambda: ZERO)
    st_loss = lt_loss = ZERO
    intraday = ZERO
    other = ZERO
    unknown = 0
    grandfathered = ZERO
    for m in matches:
        g = m.gain_tax
        if m.term == "unmatched" or g is None:
            unknown += 1
            continue
        if m.term == "intraday":
            intraday += g
            continue
        if m.asset == "other_fund":
            other += g
            continue
        rule = rule_for(m.sell_date, rules)
        if m.grandfathered and m.cost_tax is not None and m.cost_for_tax is not None:
            grandfathered += m.cost_for_tax - m.cost_tax
        if m.term == "long":
            if g >= 0:
                lt_gain[float(rule["ltcg_rate"])] += g
            else:
                lt_loss += -g
        else:
            if g >= 0:
                st_gain[float(rule["stcg_rate"])] += g
            else:
                st_loss += -g
    gross_st = sum(st_gain.values(), ZERO)
    gross_lt = sum(lt_gain.values(), ZERO)

    def absorb(buckets: dict[float, Decimal], amount: Decimal) -> Decimal:
        for rate in sorted(buckets, reverse=True):
            used = min(buckets[rate], amount)
            buckets[rate] -= used
            amount -= used
        return amount

    st_loss_left = absorb(st_gain, st_loss)
    st_loss_left = absorb(lt_gain, st_loss_left)
    lt_loss_left = absorb(lt_gain, lt_loss)
    exempt_limit = D(str(rules_exemption(matches, rules)))
    lt_before_exemption = sum(lt_gain.values(), ZERO)
    exemption_used = min(exempt_limit, lt_before_exemption)
    absorb(lt_gain, exemption_used)
    cess = D(str(rules.get("cess_pct", 4.0))) / 100 if include_cess else ZERO
    tax_lines = []
    total_tax = ZERO
    for label, buckets in (("Short-term", st_gain), ("Long-term", lt_gain)):
        for rate, amt in sorted(buckets.items(), reverse=True):
            if amt <= 0:
                continue
            tax = amt * D(str(rate)) / 100
            tax_lines.append({"kind": label, "rate": rate, "taxable": money(amt), "tax": money(tax)})
            total_tax += tax
    return {
        "short_term_gains": money(gross_st), "short_term_losses": money(st_loss),
        "long_term_gains": money(gross_lt), "long_term_losses": money(lt_loss),
        "net_short_term": money(gross_st - st_loss), "net_long_term": money(gross_lt - lt_loss),
        "exemption_limit": money(exempt_limit), "exemption_used": money(exemption_used),
        "taxable_short_term": money(sum(st_gain.values(), ZERO)), "taxable_long_term": money(sum(lt_gain.values(), ZERO)),
        "loss_carried_forward_short": money(st_loss_left), "loss_carried_forward_long": money(lt_loss_left),
        "tax_lines": tax_lines, "tax_before_cess": money(total_tax), "cess": money(total_tax * cess),
        "tax_estimate": money(total_tax * (ONE + cess)),
        "intraday_result": money(intraday), "other_fund_gains": money(other), "unpriced_sales": unknown,
        "grandfathering_benefit": money(grandfathered),
    }


def rules_exemption(matches: list[Match], rules: dict) -> float:
    """The year's long-term exemption: the limit in force at the end of the financial year."""
    if not matches:
        return 0.0
    fy_end = fy_bounds(fy_of(matches[0].sell_date))[1]
    return float(rule_for(fy_end, rules).get("ltcg_exemption") or 0)


# ============================================================================ dividends

def estimated_dividends(trades: list[Trade], actions: list[Action], dividends: list[tuple[date, Decimal]]) -> list[dict]:
    """Dividends implied by the exchange's records: shares held at the end of the day before the ex-date
    x the declared amount per share. Gross, before TDS; the actual credit may differ."""
    out = []
    for ex_date, per_share in dividends:
        held = position_on(trades, actions, ex_date - timedelta(days=1))
        if held > 0 and per_share and per_share > 0:
            out.append({"date": ex_date, "qty": held, "per_share": per_share, "amount": money(held * per_share)})
    return out


# ============================================================================ diagnostics

def weights(values: dict[str, Decimal | float | None]) -> dict[str, float]:
    clean = {k: float(v) for k, v in values.items() if v is not None and float(v) > 0}
    total = sum(clean.values())
    return {k: v / total for k, v in clean.items()} if total > 0 else {}


def hhi(w: dict[str, float]) -> float | None:
    """Herfindahl-Hirschman index: the sum of squared weights (1 = everything in one holding)."""
    return sum(x * x for x in w.values()) if w else None


def effective_number(w: dict[str, float]) -> float | None:
    h = hhi(w)
    return 1.0 / h if h else None


def overlap(a: dict[str, float], b: dict[str, float]) -> float | None:
    """Weight in common: the sum over shared holdings of the smaller of the two weights (0 to 1)."""
    if not a or not b:
        return None
    return sum(min(a[k], b[k]) for k in set(a) & set(b))


def group_weights(w: dict[str, float], key: dict[str, str | None], missing: str = "Unclassified") -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for k, x in w.items():
        out[key.get(k) or missing] += x
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def average_correlation(pairs: dict[tuple[str, str], float], w: dict[str, float]) -> float | None:
    """Weight-averaged pairwise correlation of daily returns: sum(w_a w_b rho_ab) / sum(w_a w_b) over the pairs given."""
    num_ = den = 0.0
    for (a, b), rho in pairs.items():
        if a in w and b in w and rho is not None and math.isfinite(rho):
            ww = w[a] * w[b]
            num_ += ww * rho
            den += ww
    return num_ / den if den else None


DIVERSIFICATION_WEIGHTS = {"stocks": 0.35, "sectors": 0.30, "correlation": 0.20, "size": 0.15}


def diversification_score(w: dict[str, float], sectors: dict[str, str | None], sizes: dict[str, str | None],
                          avg_corr: float | None) -> dict:
    """Our own 1-100 score (published in the formula catalogue). Four parts, each 0 to 1:
    stocks = effective number of holdings / 20; sectors = effective number of sectors / 8;
    correlation = 1 - average pairwise correlation / 0.6 (floored at 0); size = effective number of size buckets / 2.5.
    Each part is capped at 1; a part that cannot be computed is left out and the weights rescale."""
    if not w:
        return {"score": None, "parts": {}, "reason": "No holdings with a current value."}
    parts: dict[str, float | None] = {}
    n_eff = effective_number(w)
    parts["stocks"] = min(1.0, n_eff / 20.0) if n_eff else None
    sw = group_weights(w, sectors)
    sw.pop("Unclassified", None)
    parts["sectors"] = min(1.0, (effective_number(sw) or 0) / 8.0) if sw else None
    parts["correlation"] = None if avg_corr is None else max(0.0, min(1.0, 1.0 - avg_corr / 0.6))
    zw = group_weights(w, sizes)
    zw.pop("Unclassified", None)
    parts["size"] = min(1.0, (effective_number(zw) or 0) / 2.5) if zw else None
    used = {k: v for k, v in parts.items() if v is not None}
    total_w = sum(DIVERSIFICATION_WEIGHTS[k] for k in used)
    if not used or total_w == 0:
        return {"score": None, "parts": parts, "reason": "Not enough information about the holdings."}
    raw = sum(DIVERSIFICATION_WEIGHTS[k] * v for k, v in used.items()) / total_w
    pts = D(str(round(raw * 100, 9))).quantize(ONE, rounding=ROUND_HALF_UP)
    return {"score": max(1, min(100, int(pts))), "parts": parts,
            "weights": DIVERSIFICATION_WEIGHTS, "left_out": [k for k, v in parts.items() if v is None],
            "effective_holdings": n_eff}


def percentile_ranks(values: list[float | None]) -> list[float | None]:
    """Percentile rank 0-100 of each present value among the present values (ties share the average rank)."""
    present = sorted(v for v in values if v is not None)
    n = len(present)
    if n == 0:
        return [None] * len(values)
    out: list[float | None] = []
    for v in values:
        if v is None:
            out.append(None)
            continue
        lo = bisect.bisect_left(present, v)              # how many are below v
        eq = bisect.bisect_right(present, v) - lo        # how many equal it (ties share the average rank)
        out.append(100.0 * (lo + 0.5 * eq) / n)
    return out


def size_bucket(rank: int | None) -> str | None:
    """SEBI's categorisation by full market capitalisation: 1-100 large, 101-250 mid, the rest small."""
    if rank is None:
        return None
    return "Large" if rank <= 100 else "Mid" if rank <= 250 else "Small"


def style_label(net: float | None, lower: float, upper: float) -> str | None:
    if net is None:
        return None
    return "Value" if net <= lower else "Growth" if net >= upper else "Blend"


def portfolio_pe(holdings: list[tuple[float, float | None, float | None]]) -> dict:
    """Portfolio P/E = sum of values / sum of each holding's share of TTM earnings
    (value x profit / market cap). Loss-makers count with their losses. Items: (value, pat, market_cap)."""
    v_sum = e_sum = 0.0
    covered = total = 0.0
    for value, pat, mcap in holdings:
        total += value
        if pat is None or not mcap:
            continue
        v_sum += value
        e_sum += value * pat / mcap
        covered += value
    if v_sum == 0:
        return {"pe": None, "coverage": 0.0, "reason": "No holding has both earnings and market value."}
    if e_sum <= 0:
        return {"pe": None, "coverage": covered / total if total else None,
                "reason": "The holdings' combined earnings are negative: a P/E is not meaningful."}
    return {"pe": v_sum / e_sum, "coverage": covered / total if total else None, "earnings_yield": e_sum / v_sum}


# ============================================================================ journal

def r_multiple(direction: str, entry: Decimal | None, stop: Decimal | None, exit_: Decimal | None) -> Decimal | None:
    """Result in units of the risk taken: (exit - entry) / (entry - stop) for a long; mirrored for a short.
    None when the stop is missing, equal to the entry or on the wrong side of it."""
    if entry is None or stop is None or exit_ is None:
        return None
    risk = entry - stop if direction == "long" else stop - entry
    if risk <= 0:
        return None
    gain = exit_ - entry if direction == "long" else entry - exit_
    return gain / risk


def journal_stats(trades: list[dict]) -> dict:
    """Win rate, average R, expectancy, profit factor and per-setup results for closed journal trades.
    Each trade: {setup, pnl (Decimal|None), r (Decimal|None)}."""
    closed = [t for t in trades if t.get("pnl") is not None]
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] < 0]
    rs = [t["r"] for t in closed if t.get("r") is not None]
    gross_win = sum((t["pnl"] for t in wins), ZERO)
    gross_loss = -sum((t["pnl"] for t in losses), ZERO)
    by_setup: dict[str, list[dict]] = defaultdict(list)
    for t in closed:
        by_setup[(t.get("setup") or "No setup").strip() or "No setup"].append(t)
    setups = []
    for name, ts in by_setup.items():
        srs = [t["r"] for t in ts if t.get("r") is not None]
        setups.append({
            "setup": name, "trades": len(ts), "wins": sum(1 for t in ts if t["pnl"] > 0),
            "win_rate": sum(1 for t in ts if t["pnl"] > 0) / len(ts),
            "avg_r": float(sum(srs, ZERO) / len(srs)) if srs else None,
            "pnl": money(sum((t["pnl"] for t in ts), ZERO)),
        })
    setups.sort(key=lambda s: (s["avg_r"] is None, -float(s["avg_r"] or 0)))  # type: ignore[arg-type]
    ranked = [s for s in setups if s["avg_r"] is not None]
    return {
        "closed": len(closed), "wins": len(wins), "losses": len(losses),
        "win_rate": len(wins) / len(closed) if closed else None,
        "avg_r": float(sum(rs, ZERO) / len(rs)) if rs else None,
        "avg_win": money(gross_win / len(wins)) if wins else None,
        "avg_loss": money(-gross_loss / len(losses)) if losses else None,
        "profit_factor": float(gross_win / gross_loss) if gross_loss > 0 else None,
        "total_pnl": money(sum((t["pnl"] for t in closed), ZERO)) if closed else None,
        "setups": setups,
        "best_setup": ranked[0]["setup"] if ranked else None,
        "worst_setup": ranked[-1]["setup"] if len(ranked) > 1 else None,
    }


def quantity_path(trades: list[Trade], actions: list[Action], days: list[date]) -> list[Decimal]:
    """Shares held at the end of each day in `days` (ascending), on that day's share base: corporate actions
    take effect on their ex-date before that day's trades; a bonus adds whole shares on the total held."""
    evs: list[tuple[date, int, object]] = [(a.ex_date, 0, a) for a in actions] + [(t.date, 1, t) for t in trades]
    evs.sort(key=lambda e: (e[0], e[1]))
    out: list[Decimal] = []
    q = ZERO
    i = 0
    for d in days:
        while i < len(evs) and evs[i][0] <= d:
            _, typ, ev = evs[i]
            i += 1
            if typ == 0:
                a = ev  # type: ignore[assignment]
                if q > 0:
                    if a.kind == "bonus":  # type: ignore[attr-defined]
                        q += (q * a.ratio).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[attr-defined]
                    else:
                        q = q * a.ratio  # type: ignore[attr-defined]
            else:
                t = ev  # type: ignore[assignment]
                if t.kind in ("buy", "opening", "bonus"):  # type: ignore[attr-defined]
                    q += t.qty  # type: ignore[attr-defined]
                elif t.kind == "sell":  # type: ignore[attr-defined]
                    q = max(ZERO, q - t.qty)  # type: ignore[attr-defined]
                elif t.kind == "split" and t.ratio:  # type: ignore[attr-defined]
                    q = q * t.ratio  # type: ignore[attr-defined]
        out.append(q)
    return out
