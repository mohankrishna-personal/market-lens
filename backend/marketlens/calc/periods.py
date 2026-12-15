"""Indian financial periods (April-March year, Q1 = Apr-Jun) and trailing-twelve-month maths."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .core import is_num, num

FY_START_MONTH = 4


def fiscal_year(period_end: date, fy_start_month: int = FY_START_MONTH) -> int:
    """FY label by the calendar year in which the year ends: Apr 2025-Mar 2026 is FY2026."""
    return period_end.year + 1 if period_end.month >= fy_start_month else period_end.year


def fiscal_quarter(period_end: date, fy_start_month: int = FY_START_MONTH) -> int:
    """Q1 = Apr-Jun, Q2 = Jul-Sep, Q3 = Oct-Dec, Q4 = Jan-Mar."""
    return ((period_end.month - fy_start_month) % 12) // 3 + 1


def period_label(period_type: str, period_end: date) -> str:
    return period_end.strftime("%b %Y")


def fiscal_label(period_type: str, period_end: date) -> str:
    fy = fiscal_year(period_end) % 100
    if period_type == "Q":
        return f"Q{fiscal_quarter(period_end)} FY{fy:02d}"
    return f"FY{fy:02d}"


def months_between(a: date, b: date) -> int:
    return abs((b.year - a.year) * 12 + (b.month - a.month))


def estimated_filing_date(period_type: str, period_end: date) -> datetime:
    """When a filing date is unknown, assume the regulatory deadline: results are due
    45 days after a quarter ends and 60 days after the financial year ends. Used only for
    point-in-time screens and marked `estimated_lag`, never shown as a real filing time."""
    days = 60 if period_type == "A" else 45
    d = period_end + timedelta(days=days)
    return datetime(d.year, d.month, d.day)


def consecutive_quarters(points: list[tuple[date, float | None]], n: int = 4) -> list[tuple[date, float | None]] | None:
    """The latest n quarter points if they are back-to-back quarters, else None."""
    pts = sorted((p for p in points if p[0] is not None), key=lambda p: p[0])
    if len(pts) < n:
        return None
    last = pts[-n:]
    for a, b in zip(last, last[1:], strict=False):
        if months_between(a[0], b[0]) != 3:
            return None
    return last


def ttm_sum(points: list[tuple[date, float | None]]) -> tuple[float | None, str | None]:
    """Trailing twelve months for a P&L or cash-flow item: the sum of the last four quarters.

    Returns (value, reason). None when fewer than four back-to-back quarters exist or when
    any of the four is missing: a partial sum would silently understate the year.
    """
    last = consecutive_quarters(points, 4)
    if last is None:
        return None, "needs four consecutive quarters"
    if not all(is_num(v) for _, v in last):
        return None, "one of the last four quarters is missing"
    return sum(float(v) for _, v in last if v is not None), None


def latest_value(points: list[tuple[date, float | None]]) -> tuple[date | None, float | None]:
    """Balance-sheet items use the most recent reported value, not a sum."""
    pts = sorted((p for p in points if p[0] is not None and is_num(p[1])), key=lambda p: p[0])
    if not pts:
        return None, None
    return pts[-1][0], num(pts[-1][1])


def same_quarter_last_year(points: list[tuple[date, float | None]], period_end: date) -> float | None:
    for d, v in points:
        if d is not None and months_between(d, period_end) == 12 and d < period_end:
            return num(v)
    return None


def previous_quarter(points: list[tuple[date, float | None]], period_end: date) -> float | None:
    for d, v in points:
        if d is not None and months_between(d, period_end) == 3 and d < period_end:
            return num(v)
    return None
