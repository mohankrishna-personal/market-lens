"""Hold back a fallback source's yearly figures when they contradict the company's own quarters.

Found on Indo-MIM: Yahoo's yearly statements are a tenth of the real size (sales of Rs 414 crore for a year with
two quarters of Rs 1,114 crore each), and every ratio built on them was wrong. The rule is `calc/consistency.py`.
A whole statement that is out goes to quarantine; when the profit agrees with the quarters, only the sales line does
(Yahoo leaves government subsidy out of a fertiliser maker's yearly sales, but not out of its quarters).

The whole series goes, not just the year that was disproved: the other years come from the same file, and no quarter is
loaded to vouch for them. Nothing is lost: each value is in the quarantine row and, if it had been stored, in the
revision log. When the source is put right the figures load again.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date

import pandas as pd

from ..calc.consistency import Contradiction, Figures, contradicted_year, describe
from ..calc.core import num
from ..db import duck
from . import store

log = logging.getLogger("marketlens.annual_check")

# Only fallback sources are checked. Not exchange filings: after a demerger a company rightly files a year smaller than
# quarters it filed before it. Not my own imports: those are shown to me before they are taken in.
CHECKED = {"yahoo": "Yahoo Finance"}
BASIS = "C"                       # Yahoo's figures are treated as consolidated
SALES_ITEMS = ("revenue",)
_ITEMS = ("revenue", "pat")

Periods = dict[tuple[str, date], dict[str, dict[str, float | None]]]     # (A | Q, period end) -> source -> item -> value


def _stored(isin: str | None = None) -> dict[str, Periods]:
    """Sales and net profit of every period, by source, for one company or for all that a fallback source covers."""
    where = "isin = ?" if isin else "isin IN (SELECT isin FROM fundamentals WHERE period_type = 'A' AND source IN (SELECT unnest(?)))"
    out: dict[str, Periods] = {}
    for r in duck.rows(
            "SELECT isin, period_type, period_end, source, line_item, CAST(value AS DOUBLE) AS v FROM fundamentals "
            f"WHERE {where} AND basis = ? AND line_item IN (SELECT unnest(?)) AND status <> 'demo'",
            [isin or list(CHECKED), BASIS, list(_ITEMS)]):
        out.setdefault(r["isin"], {}).setdefault((r["period_type"], r["period_end"]), {}).setdefault(r["source"], {})[r["line_item"]] = r["v"]
    return out


def _best(by_source: dict[str, dict[str, float | None]]) -> tuple[str, Figures] | None:
    """The figures the app would use for the period: the highest-priority source that gives sales."""
    given = [(duck.SOURCE_PRIORITY.get(s, 0), s) for s, items in by_source.items() if num(items.get("revenue")) is not None]
    if not given:
        return None
    source = max(given)[1]
    return source, (by_source[source].get("revenue"), by_source[source].get("pat"))


def judge(periods: Periods, source: str, already_held: bool = False) -> Contradiction | None:
    """A year that a better source also reports is not judged (the better one is shown), unless the source is already
    held back: the filing that replaced it does not make the source's other years right."""
    years: dict[date, Figures] = {}
    quarters: dict[date, Figures] = {}
    for (period_type, end), by_source in periods.items():
        best = _best(by_source)
        if best is None:
            continue
        if period_type == "Q":
            quarters[end] = best[1]
        elif source in by_source and (best[0] == source or already_held):
            years[end] = (by_source[source].get("revenue"), by_source[source].get("pat"))
    return contradicted_year(years, quarters)


def _is_held(isin: str, source: str) -> bool:
    return bool(duck.scalar("SELECT count(*) FROM held_back WHERE isin = ? AND basis = ? AND source = ?", [isin, BASIS, source]))


def _hold(isin: str, source: str, found: Contradiction, incoming: pd.DataFrame | None = None) -> int:
    """Move the yearly rows to quarantine: what is stored (each value logged as revised to nothing) and what is
    being loaded. Returns the number of years put there."""
    reason = describe(found, CHECKED[source])
    only = "" if found.scope == "all" else "AND line_item IN (SELECT unnest(?))"
    where = f"isin = ? AND basis = ? AND source = ? AND period_type = 'A' {only}"
    params: list = [isin, BASIS, source, *([] if found.scope == "all" else [list(SALES_ITEMS)])]
    figures: dict[date, dict[str, float]] = {}
    file = source
    rows = duck.rows(f"SELECT period_end, line_item, CAST(value AS DOUBLE) AS value, source_ref FROM fundamentals WHERE {where}", params)
    for r in [*rows, *(incoming.to_dict("records") if incoming is not None else [])]:
        figures.setdefault(r["period_end"], {})[r["line_item"]] = float(r["value"])
        file = str(r["source_ref"] or source).rsplit(":", 1)[0]          # "yfinance:INDOMIM.NS:income" -> the ticker's file
    symbol = duck.scalar("SELECT coalesce(nse_symbol, bse_code) FROM securities WHERE isin = ?", [isin])
    bad = pd.DataFrame([{"key": f"{isin}|{BASIS}|A|{end}", "symbol": symbol, "isin": isin, "basis": BASIS, "year_end": end,
                         "figures": figures[end], "reason": reason} for end in sorted(figures)])
    cur = duck.cursor()
    cur.execute("BEGIN TRANSACTION")
    try:
        # The same years held earlier for a reason worded with other figures: superseded, not a second problem.
        cur.execute("UPDATE quarantine SET resolved = TRUE WHERE dataset = 'fundamentals' AND source = ? AND NOT resolved "
                    "AND starts_with(row_key, ?) AND reason <> ?", [source, f"{isin}|{BASIS}|A|", reason])
        store.quarantine_rows("fundamentals", source, file, bad, ["key"])
        cur.execute(
            "INSERT INTO fundamental_revisions SELECT isin, basis, period_type, period_end, line_item, source, value, NULL, "
            f"source_ref, 'held back (see quarantine)', ? FROM fundamentals WHERE {where}", [duck.now(), *params])
        cur.execute(f"DELETE FROM fundamentals WHERE {where}", params)
        cur.execute("INSERT OR REPLACE INTO held_back VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [isin, BASIS, source, found.scope, found.year_end, reason, duck.now()])
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    log.info("%s: %s", symbol or isin, reason)
    return len(figures)


def _release(isin: str, source: str) -> None:
    """The source's years no longer contradict the quarters: its earlier rows in quarantine are settled."""
    cur = duck.cursor()
    cur.execute("DELETE FROM held_back WHERE isin = ? AND basis = ? AND source = ?", [isin, BASIS, source])
    cur.execute("UPDATE quarantine SET resolved = TRUE WHERE dataset = 'fundamentals' AND source = ? AND NOT resolved "
                "AND starts_with(row_key, ?)", [source, f"{isin}|{BASIS}|A|"])


def screen(isin: str, source: str, facts: pd.DataFrame) -> tuple[pd.DataFrame, str | None]:
    """Check a freshly read file before it is stored: (the rows that may be stored, why the others were held back)."""
    periods = _stored(isin).get(isin, {})                  # quarters the source no longer lists still count as evidence
    used = facts[(facts["basis"] == BASIS) & facts["line_item"].isin(_ITEMS)]
    for r in used.to_dict("records"):
        periods.setdefault((r["period_type"], r["period_end"]), {}).setdefault(source, {})[r["line_item"]] = r["value"]
    held = _is_held(isin, source)
    found = judge(periods, source, held)
    if found is None:
        if held:
            _release(isin, source)
        return facts, None
    out = (facts["period_type"] == "A") & (facts["basis"] == BASIS)
    if found.scope == "sales":
        out &= facts["line_item"].isin(SALES_ITEMS)
    _hold(isin, source, found, facts[out])
    return facts[~out], describe(found, CHECKED[source])


def _contradictions(stored: dict[str, Periods]) -> Iterable[tuple[str, str, Contradiction]]:
    for isin, periods in stored.items():
        for source in CHECKED:
            found = judge(periods, source)
            if found is not None:
                yield isin, source, found


def recheck(isin: str) -> int:
    """After other figures of one company changed (its quarters were just filed): years now held back."""
    return sum(_hold(i, source, found) for i, source, found in list(_contradictions(_stored(isin))))


def pending() -> int:
    """Companies whose stored yearly figures contradict their quarters (loaded before this check existed)."""
    return sum(1 for _ in _contradictions(_stored()))


def recheck_all() -> dict:
    stats = {"companies_held_back": 0, "quarantined": 0}
    for isin, source, found in list(_contradictions(_stored())):
        stats["companies_held_back"] += 1
        stats["quarantined"] += _hold(isin, source, found)
    return stats
