"""Safe arithmetic and the Metric result type used by every calculation.

Nothing in this library returns NaN or Infinity: a value that cannot be computed is None
and carries the reason, so the UI can show "—" and say why.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal


def is_num(x) -> bool:
    if x is None or isinstance(x, bool):
        return False
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def num(x) -> float | None:
    """Coerce to a finite float, else None (never NaN/Infinity)."""
    return float(x) if is_num(x) else None


def div(a, b) -> float | None:
    """a / b, or None when either side is missing or the denominator is zero."""
    a, b = num(a), num(b)
    if a is None or b is None or b == 0:
        return None
    return a / b


def pct(a, b) -> float | None:
    r = div(a, b)
    return None if r is None else r * 100.0


def add(*xs, require_all: bool = True) -> float | None:
    """Sum; None if any term is missing (or, with require_all=False, if all are missing)."""
    vals = [num(x) for x in xs]
    if require_all and any(v is None for v in vals):
        return None
    present = [v for v in vals if v is not None]
    return sum(present) if present else None


def sub(a, b) -> float | None:
    a, b = num(a), num(b)
    return None if a is None or b is None else a - b


def mul(*xs) -> float | None:
    out = 1.0
    for x in xs:
        v = num(x)
        if v is None:
            return None
        out *= v
    return out


def avg2(a, b) -> float | None:
    """Average of opening and closing balance; falls back to whichever one exists."""
    a, b = num(a), num(b)
    if a is not None and b is not None:
        return (a + b) / 2.0
    return a if a is not None else b


def round_half_up(x, places: int = 2) -> float | None:
    """Exact decimal rounding (banker's rounding surprises people in money columns)."""
    v = num(x)
    if v is None:
        return None
    q = Decimal(1).scaleb(-places)
    return float(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))


def growth_pct(new, old) -> tuple[float | None, str | None]:
    """Percentage change from `old` to `new`.

    A percentage off a zero or negative base is meaningless (a loss of 10 turning into a
    profit of 20 is not "+300%"), so those cases return None with a reason instead.
    """
    new, old = num(new), num(old)
    if new is None or old is None:
        return None, "one of the two periods is missing"
    if old == 0:
        return None, "base period is zero"
    if old < 0:
        return None, "turned positive from a loss" if new > 0 else "base period is negative"
    return (new - old) / old * 100.0, None


def cagr_pct(end, start, years: float) -> tuple[float | None, str | None]:
    """Compound annual growth rate in percent between two positive values."""
    end, start = num(end), num(start)
    if end is None or start is None:
        return None, "start or end value is missing"
    if not years or years <= 0:
        return None, "period length is zero"
    if start <= 0:
        return None, "starting value is zero or negative"
    if end <= 0:
        return None, "ending value is zero or negative"
    return ((end / start) ** (1.0 / years) - 1.0) * 100.0, None


@dataclass
class Metric:
    """One computed number with everything needed to explain it."""

    id: str                           # formula id in calc/catalogue.py
    value: float | None
    unit: str = "x"                   # pct | x | INR_CR | INR | days | score | count
    inputs: dict[str, float | None] = field(default_factory=dict)
    period: str | None = None         # e.g. "TTM to Sep 2026" or "FY to Mar 2026"
    basis: str | None = None          # C | S
    source: str | None = None
    status: str = "reported"          # reported | adjusted | estimated | imported | demo
    reason: str | None = None         # why value is None
    calculated_on: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id, "v": num(self.value), "unit": self.unit,
            "inputs": {k: num(v) for k, v in self.inputs.items()},
            "period": self.period, "basis": self.basis, "source": self.source, "status": self.status,
            "reason": self.reason if num(self.value) is None else None,
            "calculated_on": self.calculated_on or date.today().isoformat(),
        }


def metric(id: str, value, unit: str, inputs: dict, reason: str | None = None, **kw) -> Metric:
    v = num(value)
    if v is None and reason is None:
        missing = [k for k, x in inputs.items() if num(x) is None]
        reason = ("missing input: " + ", ".join(missing)) if missing else "cannot be computed from these inputs"
    return Metric(id=id, value=v, unit=unit, inputs=inputs, reason=reason if v is None else None, **kw)
