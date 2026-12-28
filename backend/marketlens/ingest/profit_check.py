"""Correct stored profits that a company filed on the wrong line (read before the reader checked for it).

Found on Authum: its June 2026 filing gives comprehensive income (Rs 2,593.58 crore) on the line for the owners' share of
profit, next to a total profit of Rs 1,108.22 crore, and the P/E came out at half its true size. The rule is
`calc/consistency.owners_profit`; new filings go through it in the reader. This module finds what was stored before and
reads those files once more, from the cache:

* periods whose profit lines do not add up, or whose owners' and minority's lines look swapped: only the profit items
  are touched;
* periods left out altogether because profit and EPS were far apart: they are stored if the profit can be put right.

Every change is in the revision log, and the reason is in the quarantine list.
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from ..calc.consistency import EPS_CONTRADICTS, MATERIAL_CR, SPLIT_TIES
from ..db import duck
from ..providers import xbrl
from ..providers.http import Blocked, FetchError
from ..providers.nse_filings import NseFilings
from . import filings, store

log = logging.getLogger("marketlens.profit_check")

ITEMS = ("pat", "minority_pat")

_FILES = """
SELECT isin, xbrl_file AS file, any_value(symbol) AS symbol, max(filed_at) AS filed_at, bool_or(contains(coalesce(message, ''), ?)) AS held
FROM result_filings WHERE xbrl_file IS NOT NULL AND parser_version < ? AND coalesce(format, '') <> 'bank'
AND status IN ('loaded', 'rejected', 'unsupported') GROUP BY isin, xbrl_file"""

_DOUBTFUL = f"""
WITH files AS ({_FILES}), lines AS (
    SELECT isin, period_type, period_end, max(source_ref) FILTER (line_item = 'pat') AS file,
           max(value) FILTER (line_item = 'pat') AS owners, max(value) FILTER (line_item = 'pat_total') AS total,
           coalesce(max(value) FILTER (line_item = 'minority_pat'), 0) AS minority,
           max(value) FILTER (line_item = 'eps_basic')::DOUBLE * max(value) FILTER (line_item = 'shares_outstanding')::DOUBLE / 1e7 AS by_eps
    FROM fundamentals WHERE source = ? AND line_item IN ('pat', 'pat_total', 'minority_pat', 'eps_basic', 'shares_outstanding')
    GROUP BY isin, basis, period_type, period_end
)
SELECT f.*, l.period_type, l.period_end FROM files f JOIN lines l ON l.isin = f.isin AND l.file = f.file
WHERE abs(l.owners + l.minority - l.total) > greatest(?, ? * abs(l.total))
   OR (l.minority <> 0 AND abs(l.owners - l.by_eps) >= ? * abs(l.by_eps) AND abs(l.minority - l.by_eps) < abs(l.owners - l.by_eps))
UNION ALL SELECT f.*, NULL, NULL FROM files f WHERE f.held
ORDER BY symbol, file, period_end"""


def _doubtful() -> dict[tuple[str, str], list[dict]]:
    """(isin, file) -> the stored periods to look at again; a row without a period stands for one that was left out."""
    out: dict[tuple[str, str], list[dict]] = {}
    for r in duck.rows(_DOUBTFUL, [filings.HELD_FOR_EPS, xbrl.PARSER_VERSION, filings.SOURCE_XBRL, MATERIAL_CR, SPLIT_TIES, EPS_CONTRADICTS]):
        out.setdefault((r["isin"], r["file"]), []).append(r)
    return out


def pending() -> int:
    """Files an older reader read whose profits need a second look."""
    return len(_doubtful())


def _leave_out(isin: str, basis: str, period_type: str, end: date, item: str) -> int:
    """Remove a stored figure the filing does not support after all (the minority's share, when only the total profit
    is known); its value stays in the revision log."""
    where = "isin = ? AND basis = ? AND period_type = ? AND period_end = ? AND line_item = ? AND source = ?"
    key = [isin, basis, period_type, end, item, filings.SOURCE_XBRL]
    if not duck.scalar(f"SELECT count(*) FROM fundamentals WHERE {where}", key):
        return 0
    cur = duck.cursor()
    cur.execute("BEGIN TRANSACTION")
    try:
        cur.execute("INSERT INTO fundamental_revisions SELECT isin, basis, period_type, period_end, line_item, source, value, NULL, "
                    f"source_ref, 'left out (see quarantine)', ? FROM fundamentals WHERE {where}", [duck.now(), *key])
        cur.execute(f"DELETE FROM fundamentals WHERE {where}", key)
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    return 1


def _of(frame: pd.DataFrame, periods: set[tuple[str, date]]) -> pd.DataFrame:
    if frame.empty:
        return frame
    return frame[[k in periods for k in zip(frame["period_type"], frame["period_end"], strict=True)]]


def _correct(isin: str, file: str, rows: list[dict], filing: xbrl.ResultsFiling, stats: dict) -> None:
    symbol = rows[0]["symbol"]
    facts, details, _ = filings.results_frames(filing, isin, file, rows[0]["filed_at"])
    doubtful = {(r["period_type"], r["period_end"]) for r in rows if r["period_type"]}
    fixed = {(p.period_type, p.end) for p in filing.periods if p.worked_out}
    known = {(r["period_type"], r["period_end"]) for r in duck.rows(
        "SELECT DISTINCT period_type, period_end FROM fundamentals WHERE isin = ? AND basis = ? AND source = ?", [isin, filing.basis, filings.SOURCE_XBRL])}
    corrected, recovered = doubtful & fixed, (fixed - known) if rows[0]["held"] else set()
    if corrected:
        mine = _of(facts[facts["line_item"].isin(ITEMS)], corrected)
        stats["changed"] += store.upsert_facts(mine).changed
        given = set(zip(mine["period_type"], mine["period_end"], mine["line_item"], strict=True))
        stats["changed"] += sum(_leave_out(isin, filing.basis, *p, item) for p in corrected for item in ITEMS if (*p, item) not in given)
    if recovered:
        stats["new"] += store.upsert_facts(_of(facts, recovered)).new + store.upsert_details(_of(details, recovered)).new
        stats["periods_recovered"] += len(recovered)
    reasons = [r for r in filing.problems if any(r.startswith(xbrl.period_name(*p)) for p in corrected | recovered)]
    stats["quarantined"] += filings.report_problems(isin, symbol, file, reasons)
    for reason in reasons:
        log.info("%s: %s", symbol, reason)
    filings.mark_read(isin, file, "; ".join(filing.skipped + filing.problems) if corrected or recovered else None)


def recheck_all(api: NseFilings | None = None, state=None) -> dict:
    api = api or NseFilings()
    stats = {"files": 0, "changed": 0, "new": 0, "periods_recovered": 0, "quarantined": 0, "errors": 0}
    todo = _doubtful()
    for (isin, file), rows in todo.items():
        if state is not None:
            if state.cancel.is_set():
                break
            state.progress = f"{rows[0]['symbol']} ({stats['files'] + 1} of {len(todo)})"
        stats["files"] += 1
        try:
            path = api.xbrl_path(file)                      # from the cache; fetched again only if the copy is gone
            if path is None:
                raise FetchError("the XBRL file is not on the archive host")
            _correct(isin, file, rows, xbrl.parse_results(path.read_bytes(), file), stats)
        except xbrl.XbrlError:
            filings.mark_read(isin, file)                   # still unusable, for the reason already recorded
        except (Blocked, FetchError) as exc:
            stats["errors"] += 1
            log.warning("%s %s: %s", rows[0]["symbol"], file, exc)
    return stats
