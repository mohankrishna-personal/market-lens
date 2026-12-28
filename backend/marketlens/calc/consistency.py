"""Figures that contradict each other: a year against its own quarters, and a filing's profit against its other lines.

A full year cannot be smaller than the quarters inside it. When it is, the yearly figure is wrong at the
source, and no factor is guessed to repair it. Only quarters INSIDE the year are compared: sales really can
collapse or multiply from one year to the next (a demerger, a property company's completions), so a later
quarter proves nothing about an earlier year.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from .core import num
from .periods import fiscal_label, months_between

# All four quarters known: the audited year may be restated a little below their sum.
RESTATEMENT = 0.10
# A quarter is still missing, so the year should be well above the rest: only rounding is allowed.
ROUNDING = 0.005
MATERIAL_CR = 1.0              # differences under Rs 1 crore are never judged
PROFIT_FITS = 0.5              # the year's profit is at least half of what its known quarters add up to

Figures = tuple[float | None, float | None]          # (sales, net profit), Rs crore


@dataclass(frozen=True)
class Contradiction:
    year_end: date
    year_sales: float
    quarters: int              # how many quarters of that year are known
    quarter_sales: float       # what they add up to
    profit_fits: bool          # the same year's profit agrees with the quarters: only the sales line is wrong

    @property
    def scope(self) -> str:
        return "sales" if self.profit_fits else "all"


def contradicted_year(years: Mapping[date, Figures], quarters: Mapping[date, Figures]) -> Contradiction | None:
    """The latest year whose sales are smaller than its own quarters allow, or None. Same company, same basis.
    A year with no quarter inside it cannot be judged."""
    for end in sorted(years, reverse=True):
        sales, profit = num(years[end][0]), num(years[end][1])
        inside = [q for d, q in quarters.items() if d <= end and months_between(d, end) < 12]
        known = [v for v in (num(q[0]) for q in inside) if v is not None]
        if sales is None or not known:
            continue
        total = sum(known)
        allowed = total * (1 - (RESTATEMENT if len(known) >= 4 else ROUNDING))
        if sales >= allowed or total - sales <= MATERIAL_CR:
            continue
        profits = [v for v in (num(q[1]) for q in inside) if v is not None]
        earned = sum(profits)
        fits = bool(profits) and profit is not None and profit * earned > 0 and abs(profit) >= PROFIT_FITS * abs(earned)
        return Contradiction(end, sales, len(known), total, fits)
    return None


def _crore(value: float) -> str:
    return f"Rs {value:,.0f} crore" if abs(value) >= 10 or value == 0 else f"Rs {value:,.1f} crore"


def describe(c: Contradiction, source_name: str) -> str:
    """The reason in plain words, for the quarantine list and for the dash on the company's pages."""
    n = {1: "one quarter", 2: "two quarters", 3: "three quarters"}.get(c.quarters, "the four quarters")
    alone = f"{n} of that year alone {'comes' if c.quarters == 1 else 'add up'} to {_crore(c.quarter_sales)}"
    what = "yearly sales are" if c.scope == "sales" else "yearly figures are"
    kept = " Its yearly profit and balance sheet are kept." if c.scope == "sales" else ""
    return (f"{source_name}'s {what} held back as wrong: {_crore(c.year_sales)} of sales for {fiscal_label('A', c.year_end)}, "
            f"but {alone}.{kept}")


# ----------------------------------------------------------------------------- the owners' share of profit in a filing

SPLIT_TIES = 0.02              # owners' and minority's shares add up to the total profit, give or take this
SAME_LINE_CR = 0.5             # two filed amounts are the same figure (Rs crore)
EPS_ROUNDING = 0.005           # EPS is filed to two decimals
EPS_CONFIRMS = 0.05            # shares at the period end can differ from the average the EPS was worked out on
EPS_CONFIRMS_TOTAL = 0.03      # the total profit is only a stand-in for the owners' share, so it must fit more closely
EPS_CONTRADICTS = 0.25


@dataclass(frozen=True)
class ProfitLines:
    """One period's profit lines as filed, Rs crore."""
    owners: float
    total: float
    minority: float | None = None
    oci: float | None = None               # other comprehensive income, after tax
    income: float | None = None            # total comprehensive income
    owners_income: float | None = None     # the owners' share of it
    minority_income: float | None = None


def owners_profit(f: ProfitLines, eps: float | None, shares_cr: float | None) -> tuple[float, str | None]:
    """(the owners' share of profit, why it is not the figure on that line).

    Companies put the split of comprehensive income, or of its "other" part, on the lines for the split of profit, or swap
    the owners' and the minority's lines. The right profit then follows from the other lines of the same filing: the
    amounts must tie, and the filed EPS must confirm the result. The EPS is needed because sometimes it is the total that
    is wrong and the owners' line that is right. The filed figure stays unless the filing shows a better one: an EPS
    alone proves nothing against it (Adani Energy's FY22 EPS is 23% away from a profit that is right)."""
    if not eps or not shares_cr:
        return f.owners, None
    expected = eps * shares_cr
    minority, minority_income = f.minority or 0.0, f.minority_income or 0.0

    def off(value: float) -> float:
        return max(0.0, abs(value - expected) - EPS_ROUNDING * shares_cr) / abs(expected)

    def split_of(owners: float | None, others: float, whole: float | None) -> bool:
        """The two shares make up the whole. The minority's minus sign is often left out."""
        return owners is not None and whole is not None and any(abs(owners + m - whole) <= SAME_LINE_CR for m in (others, -others))

    line = f"the line for the owners' share of profit ({_exact(f.owners)})"
    agrees = f"which agrees with its EPS of Rs {eps:,.2f}"
    contradicted = off(f.owners) >= EPS_CONTRADICTS
    if abs(f.owners + minority - f.total) <= max(MATERIAL_CR, SPLIT_TIES * abs(f.total)):
        if contradicted and minority and off(minority) <= EPS_CONFIRMS:
            return minority, f"{line} is swapped with the minority's, which holds {_exact(minority)}, {agrees}"
        return f.owners, None
    found: tuple[float, str] | None = None
    if f.owners_income and split_of(f.owners_income, minority_income, f.total):
        found = f.owners_income, "another figure; the share of profit is on the line for comprehensive income"
    elif f.oci and split_of(f.owners, minority, f.income):
        found = f.owners - f.oci, "comprehensive income instead; the filing's other lines give a profit"
    elif f.oci and f.owners_income and split_of(f.owners, minority, f.oci) and split_of(f.owners_income, minority_income, f.income):
        found = f.owners_income - f.owners, "other comprehensive income instead; the filing's other lines give a profit"
    if found is not None and off(found[0]) <= EPS_CONFIRMS and off(found[0]) < off(f.owners):
        return found[0], f"{line} holds {found[1]}: {_exact(found[0])}, {agrees}"
    if contradicted and off(f.total) <= EPS_CONFIRMS_TOTAL:
        return f.total, f"{line} is wrong; the filing's total profit of {_exact(f.total)} is used, {agrees}"
    return f.owners, None


def _exact(value: float) -> str:
    return f"Rs {value:,.2f} crore"
