"""The four-point price checklist: above the 200-day average, higher volume, a hot industry, relative strength above zero.

Each check is True, False or None. None means it could not be worked out (with a reason); it is never counted as a fail.
The checks describe what has happened; they are not a forecast or a recommendation.
"""
from __future__ import annotations

import math

AVERAGE_SESSIONS = 200
VOLUME_RECENT = 10
VOLUME_BASE = 50
RS_WINDOWS = (55, 123, 252)
DEFAULT_RS_WINDOW = 55
CHECKS = ("trend", "volume", "industry", "strength")


def _ok(*values: float | None) -> bool:
    return all(v is not None and math.isfinite(v) for v in values)


def trend(close: float | None, average: float | None) -> dict:
    """Close above its 200-session average."""
    if not _ok(close, average) or not average or average <= 0:                     # type: ignore[operator]
        return {"passed": None, "value": None, "reason": f"Needs {AVERAGE_SESSIONS} sessions of prices"}
    return {"passed": close > average, "value": (close / average - 1.0) * 100.0, "reason": None}    # type: ignore[operator]


def volume(recent: float | None, base: float | None, minimum: float = 1.0) -> dict:
    """Average volume of the last 10 sessions against the average of the 50 sessions before them."""
    if not _ok(recent, base) or not base or base <= 0:                             # type: ignore[operator]
        return {"passed": None, "value": None, "reason": f"Needs {VOLUME_RECENT + VOLUME_BASE} sessions of volume"}
    ratio = recent / base                                                          # type: ignore[operator]
    return {"passed": ratio > minimum, "value": ratio, "reason": None}


def strength(close: float | None, close_then: float | None, index: float | None, index_then: float | None, window: int) -> dict:
    """Stock return minus index return over the same sessions, in percentage points."""
    if not _ok(close, close_then, index, index_then) or not close_then or not index_then:
        return {"passed": None, "value": None, "reason": f"Needs prices for the stock and the index {window} sessions ago"}
    gap = (close / close_then - index / index_then) * 100.0                        # type: ignore[operator]
    return {"passed": gap > 0, "value": gap, "reason": None}


def industry(stage: int | None, vs_benchmark: float | None) -> dict:
    """A group is hot when it is in Stage 2 (advancing) and beat the Nifty 500 over three months."""
    if stage is None or not _ok(vs_benchmark):
        return {"passed": None, "value": vs_benchmark, "reason": "Its industry has too little history for a stage or a return"}
    return {"passed": stage == 2 and vs_benchmark > 0, "value": vs_benchmark, "reason": None}       # type: ignore[operator]


def tally(checks: dict[str, dict]) -> dict:
    results = [checks[k]["passed"] for k in CHECKS]
    return {"passed": sum(r is True for r in results), "known": sum(r is not None for r in results)}
