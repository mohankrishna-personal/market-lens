"""Download-only stage: pull the exchange files for a range of days into the raw cache.

Kept separate from loading so a long, polite history download (about one request a second)
can run on its own; loading from the cache afterwards is fast and needs no network.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import date, timedelta

from ..providers.bse import BseArchive
from ..providers.http import Blocked, FetchError
from ..providers.nse import NseArchive

log = logging.getLogger("marketlens.fetch")

# sec_bhavdata_full (with delivery) is published from 2020 onwards.
FULL_BHAV_START = date(2020, 1, 1)
# BSE CM-UDiFF bhavcopies start in 2024.
BSE_UDIFF_START = date(2024, 7, 8)


def days_desc(start: date, end: date) -> Iterator[date]:
    """Calendar days from `end` back to `start`, newest first."""
    d = end
    while d >= start:
        yield d
        d -= timedelta(days=1)


def fetch_day(day: date, nse: NseArchive, bse: BseArchive | None = None) -> dict:
    """Fetch every file for one day. Returns which files exist. Weekends are probed with a
    single request (special sessions do happen); the rest is skipped when there was no trading."""
    out: dict = {"day": day.isoformat(), "trading": False, "files": []}
    try:
        primary = nse.primary_bhav_path(day)
    except Blocked as exc:
        out["error"] = str(exc)
        return out
    if primary is None:
        return out
    out["trading"] = True
    out["files"].append("bhav")
    steps: list[tuple[str, Callable]] = [("pr", nse.pr_bundle_path), ("indices", nse.index_close_path)]
    if day >= FULL_BHAV_START:
        steps.insert(0, ("full", nse.full_bhav_path))
    if bse is not None and day >= BSE_UDIFF_START:
        steps.append(("bse", bse.bhav_path))
    for name, fn in steps:
        try:
            if fn(day) is not None:
                out["files"].append(name)
        except (FetchError, Blocked) as exc:
            log.warning("%s %s: %s", name, day, exc)
            out.setdefault("warnings", []).append(f"{name}: {exc}")
    return out


def fetch_range(start: date, end: date, progress: Callable[[dict], None] | None = None,
                include_bse: bool = True, should_stop: Callable[[], bool] | None = None) -> dict:
    nse = NseArchive()
    bse = BseArchive() if include_bse else None
    summary = {"days": 0, "trading_days": 0, "errors": 0}
    for day in days_desc(start, end):
        if should_stop and should_stop():
            break
        try:
            res = fetch_day(day, nse, bse)
        except FetchError as exc:
            res = {"day": day.isoformat(), "trading": False, "files": [], "error": str(exc)}
        summary["days"] += 1
        summary["trading_days"] += int(res["trading"])
        summary["errors"] += int("error" in res)
        if progress:
            progress(res)
    return summary
