"""Does a source's yearly figure contradict the company's own quarters?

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
