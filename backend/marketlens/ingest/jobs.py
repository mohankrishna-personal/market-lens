"""Background jobs: end-of-day update, history backfill, security master, fundamentals.

One job runs at a time on a worker thread. Progress is kept in memory for the UI and each
run is recorded in `ingest_runs`. Jobs are resumable: every day or company that finished
is remembered, so a restart continues where it stopped.
"""
from __future__ import annotations

import logging
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .. import config
from ..db import duck
from ..providers.bse import BseArchive
from ..providers.http import Blocked, FetchError
from ..providers.nse import NseArchive
from . import daily
from .fetch import days_desc

log = logging.getLogger("marketlens.jobs")


@dataclass
class JobState:
    name: str
    label: str
    status: str = "queued"          # queued | running | ok | partial | error | cancelled
    progress: str = ""
    done: int = 0
    total: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    message: str | None = None
    stats: dict = field(default_factory=dict)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "cancel"}


def load_range(start: date, end: date, network: bool = True, state: JobState | None = None,
               include_bse: bool = True) -> dict:
    """Load every day in [start, end], newest first. Days already loaded are skipped."""
    nse = NseArchive()
    bse = BseArchive()
    stats: dict = {"days_loaded": 0, "days_missing": 0, "new": 0, "changed": 0, "filled": 0, "quarantined": 0,
             "errors": 0}
    loaded_nse = {r["key"] for r in duck.rows(
        "SELECT key FROM ingest_files WHERE source = 'nse_day' AND status IN ('loaded', 'missing')")}
    loaded_bse = {r["key"] for r in duck.rows(
        "SELECT key FROM ingest_files WHERE source = 'bse_day' AND status IN ('loaded', 'missing')")}
    days = list(days_desc(start, end))
    if state:
        state.total = len(days)
    for i, day in enumerate(days):
        if state and state.cancel.is_set():
            break
        key = day.isoformat()
        if state:
            state.done = i
            state.progress = f"{key}"
        try:
            if key not in loaded_nse:
                res = daily.load_nse_day(day, nse, network=network)
                if res["status"] == "loaded":
                    stats["days_loaded"] += 1
                    for k in ("new", "changed", "filled", "quarantined"):
                        stats[k] += res["result"][k]
                elif res["status"] == "missing":
                    stats["days_missing"] += 1
                elif res["status"] == "error":
                    stats["errors"] += 1
            if include_bse and key not in loaded_bse:
                res = daily.load_bse_day(day, bse, network=network)
                if res["status"] == "loaded":
                    for k in ("new", "changed", "filled", "quarantined"):
                        stats[k] += res["result"][k]
        except Blocked as exc:
            stats["errors"] += 1
            stats["blocked"] = str(exc)
            break
        except FetchError as exc:
            stats["errors"] += 1
            log.warning("load %s: %s", key, exc)
        except Exception:
            stats["errors"] += 1
            log.error("load %s failed:\n%s", key, traceback.format_exc())
    stats["adjustment_rows"] = daily.rebuild_adjustment_factors()
    daily.mark_inactive()
    if stats["days_loaded"] or stats["new"]:
        from ..db import sqlite

        sqlite.set_setting("snapshot_dirty", True)   # cleared by snapshot.rebuild(); checked at launch
    if state:
        state.done = len(days)
    return stats


def cached_but_unloaded_days() -> int:
    """Trading days that are already downloaded in the raw cache but not yet in the database
    (for example after `marketlens.cli fetch` ran on its own)."""
    base = config.raw_cache_dir() / "nse"
    cached = sum(1 for kind in ("udiff", "legacy") for _ in (base / kind).glob("*/*.zip")) if base.exists() else 0
    loaded = duck.scalar("SELECT count(*) FROM ingest_files WHERE source = 'nse_day' AND status = 'loaded'") or 0
    return max(0, cached - loaded)


def latest_loaded_day() -> date | None:
    return duck.scalar("SELECT max(date) FROM price_bars WHERE exchange = 'NSE'")


def expected_latest_trading_day(now: datetime | None = None) -> date:
    """The most recent weekday whose end-of-day files should already be published."""
    now = now or datetime.now(config.IST)
    day = now.date()
    if now.time() < config.EOD_JOB_TIME:
        day -= timedelta(days=1)
    holidays = _holidays()
    while day.weekday() >= 5 or day in holidays:
        day -= timedelta(days=1)
    return day


def _holidays() -> set[date]:
    """NSE equity-market holidays, once the holiday calendar has been fetched (Market Pulse)."""
    try:
        return {r["date"] for r in duck.rows("SELECT date FROM market_holidays WHERE segment = 'CM'")}
    except Exception:            # an older database or no connection yet: weekends only
        return set()


# ----------------------------------------------------------------------------- job bodies

def _rebuild_pead(state: JobState, stats: dict) -> None:
    """New prices or filings change the PEAD events; rebuild them (about a minute). Never fails the job."""
    try:
        from ..services import pead

        state.progress = "rebuilding PEAD events"
        stats["pead"] = pead.build_events()
    except Exception as exc:     # research tables must never fail the price update
        log.exception("PEAD rebuild failed")
        stats["pead_error"] = str(exc)


def _market_pulse(state: JobState, stats: dict, feeds: bool = True) -> None:
    """Market Pulse feeds, the derived breadth and mood tables, then the alert rules. Never fails the job."""
    try:
        if feeds:
            from . import market

            stats["market"] = market.run_daily(state)
        if state.cancel.is_set():
            return
        from ..services import pulse

        stats["pulse"] = pulse.build(state)
    except Exception as exc:     # Market Pulse must never fail the price update
        log.exception("Market Pulse update failed")
        stats["pulse_error"] = str(exc)
    _check_alerts(state, stats)


def _check_alerts(state: JobState, stats: dict) -> None:
    if state.cancel.is_set():
        return
    try:
        from ..services import alerts

        state.progress = "checking alerts"
        stats["alerts"] = alerts.evaluate_all(state)
    except Exception as exc:
        log.exception("alert check failed")
        stats["alerts_error"] = str(exc)


def job_eod_update(state: JobState) -> dict:
    """Catch up every trading day missed since the last load, then refresh derived data."""
    from ..services import snapshot

    last = latest_loaded_day()
    end = date.today()
    start = (last - timedelta(days=4)) if last else end - timedelta(days=400)
    stats: dict = {}
    from ..db import sqlite

    refreshed = sqlite.get_setting("security_master_refreshed_at")
    stale = refreshed is None or (datetime.now(config.IST) - datetime.fromisoformat(refreshed)).total_seconds() > 20 * 3600
    if stale:
        state.progress = "security master"
        try:
            stats["security_master"] = daily.refresh_security_master(NseArchive())
            sqlite.set_setting("security_master_refreshed_at", datetime.now(config.IST).isoformat())
        except (FetchError, Blocked) as exc:
            stats["security_master_error"] = str(exc)
    stats.update(load_range(start, end, network=True, state=state))
    if cached_but_unloaded_days() > 3:
        # History downloaded separately (marketlens.cli fetch) is picked up here without any network use.
        state.progress = "loading downloaded history"
        older = load_range(end - timedelta(days=int(15 * 365.25)), end, network=False, state=state)
        for key in ("days_loaded", "new", "changed", "filled", "quarantined", "errors"):
            stats[key] = stats.get(key, 0) + older.get(key, 0)
    try:
        from . import yahoo_series

        stats["yahoo_series"] = yahoo_series.run(state)
    except Exception as exc:  # a fallback source must never fail the official update
        stats["yahoo_series_error"] = str(exc)
    if state.cancel.is_set():
        return stats             # stopping (for example the app is quitting): leave the rebuild for the next run
    try:
        from . import filings

        feed = filings.load_announcement_feed(days=4, state=state)
        stats["announcements_new"] = feed["new"]
        stats["ratings_new"] = filings.load_credit_ratings()
        # Incremental: companies we already hold filings for that have just announced results.
        stats["results_refreshed"] = filings.refresh_recent_results(days=4, state=state)
    except Exception as exc:     # the filings feed must never fail the price update
        stats["announcements_error"] = str(exc)
    try:
        # Mutual funds held in my portfolios: AMFI's latest NAVs (nothing is fetched when none are held).
        from ..db import sqlite as app_db
        from ..services import mf_nav

        funds = {r["isin"] for r in app_db.query("SELECT DISTINCT isin FROM portfolio_txns WHERE isin LIKE 'INF%'")}
        if funds:
            state.progress = "mutual-fund NAVs"
            stats["mf_nav"] = mf_nav.refresh_latest(funds, force=True)
    except Exception as exc:
        stats["mf_nav_error"] = str(exc)
    if state.cancel.is_set():
        return stats
    state.progress = "rebuilding screener snapshot"
    stats["snapshot_rows"] = snapshot.rebuild()
    _rebuild_pead(state, stats)
    _market_pulse(state, stats)
    return stats


def job_yahoo_series(state: JobState) -> dict:
    from . import yahoo_series

    return yahoo_series.run(state)


def job_backfill(state: JobState, years: float = 10.0) -> dict:
    """Extend price history backwards (newest first), using cached files where present."""
    from ..services import snapshot

    end = date.today()
    start = end - timedelta(days=int(years * 365.25))
    stats = load_range(start, end, network=True, state=state)
    if state.cancel.is_set():
        return stats             # stopping (for example the app is quitting): leave the rebuild for the next run
    state.progress = "rebuilding screener snapshot"
    stats["snapshot_rows"] = snapshot.rebuild()
    _rebuild_pead(state, stats)
    return stats


def job_load_cached(state: JobState, years: float = 10.0) -> dict:
    """Load whatever is already in the raw cache (no network)."""
    from ..services import snapshot

    end = date.today()
    start = end - timedelta(days=int(years * 365.25))
    stats = load_range(start, end, network=False, state=state)
    if state.cancel.is_set():
        return stats             # stopping (for example the app is quitting): leave the rebuild for the next run
    state.progress = "rebuilding screener snapshot"
    stats["snapshot_rows"] = snapshot.rebuild()
    _rebuild_pead(state, stats)
    return stats


def job_security_master(state: JobState) -> dict:
    state.progress = "NSE equity list and index constituents"
    return daily.refresh_security_master(NseArchive())


def job_snapshot(state: JobState) -> dict:
    from ..services import snapshot

    state.progress = "rebuilding screener snapshot"
    return {"snapshot_rows": snapshot.rebuild()}


def job_yahoo_fundamentals(state: JobState, universe: str = "Nifty 500", limit: int | None = None,
                           max_age_days: int = 30) -> dict:
    from ..services import snapshot
    from . import yahoo_fundamentals

    stats = yahoo_fundamentals.run(universe=universe, limit=limit, max_age_days=max_age_days, state=state)
    if state.cancel.is_set():
        return stats             # stopping (for example the app is quitting): leave the rebuild for the next run
    state.progress = "rebuilding screener snapshot"
    stats["snapshot_rows"] = snapshot.rebuild()
    return stats


def job_nse_filings(state: JobState, universe: str = "Nifty 500", limit: int | None = None, max_age_days: int = 7) -> dict:
    """Results (XBRL), shareholding and pledge for every company in an index, largest first. Resumable."""
    from ..services import snapshot
    from . import filings

    stats = filings.run_universe(universe=universe, limit=limit, max_age_days=max_age_days, state=state)
    daily.classify_financials()
    if state.cancel.is_set():
        return stats
    state.progress = "rebuilding screener snapshot"
    stats["snapshot_rows"] = snapshot.rebuild()
    _rebuild_pead(state, stats)
    return stats


def job_announcements(state: JobState, days: int = 7) -> dict:
    """Market-wide exchange announcements for the last few days, and the credit-rating disclosures."""
    from . import filings

    stats: dict = filings.load_announcement_feed(days=max(1, min(int(days), 60)), state=state)
    try:
        stats["ratings_new"] = filings.load_credit_ratings()
    except (FetchError, Blocked) as exc:
        stats["ratings_error"] = str(exc)
    return stats


def job_pead_events(state: JobState) -> dict:
    from ..services import pead

    return pead.build_events(state)


def job_market_pulse(state: JobState) -> dict:
    """FII/DII, surveillance lists, deals, IPOs, holidays, recent derivatives; then breadth, mood and alerts."""
    stats: dict = {}
    _market_pulse(state, stats)
    return stats


def job_market_history(state: JobState, years: float = 2.0) -> dict:
    """Participant-wise and option open interest for the Market Mood gauge (about half an hour for two years while the Mac is awake)."""
    from . import market

    stats = market.run_history(years=max(0.1, min(float(years), 10.0)), state=state)
    if state.cancel.is_set():
        return stats
    _market_pulse(state, stats, feeds=False)
    return stats


def job_old_results(state: JobState) -> dict:
    """Re-read annual results filed before XBRL with the current reader (banks, NBFCs, FY2018 layouts), from the cache."""
    from ..services import snapshot
    from . import filings

    stats = filings.reread_old_annuals(state=state)
    if state.cancel.is_set():
        return stats
    state.progress = "rebuilding screener snapshot"
    stats["snapshot_rows"] = snapshot.rebuild()
    return stats


def job_alerts(state: JobState, alert_id: int | None = None) -> dict:
    from ..services import alerts

    return alerts.evaluate_all(state, only=alert_id)


def job_annual_check(state: JobState) -> dict:
    """Quarantine stored yearly figures of a fallback source that contradict the company's own quarters."""
    from ..services import snapshot
    from . import annual_check

    state.progress = "comparing yearly figures with the quarters"
    stats = annual_check.recheck_all()
    if stats["companies_held_back"] and not state.cancel.is_set():
        state.progress = "rebuilding screener snapshot"
        stats["snapshot_rows"] = snapshot.rebuild()
    return stats


def job_profit_check(state: JobState) -> dict:
    """Read again the filings whose stored profit lines do not add up, and correct the profit where the filing shows how."""
    from ..services import snapshot
    from . import profit_check

    stats = profit_check.recheck_all(state=state)
    if (stats["changed"] or stats["new"]) and not state.cancel.is_set():
        state.progress = "rebuilding screener snapshot"
        stats["snapshot_rows"] = snapshot.rebuild()
        _rebuild_pead(state, stats)
    return stats


JOBS: dict[str, tuple[str, Callable]] = {
    "eod_update": ("End-of-day update (catch up missed days)", job_eod_update),
    "backfill": ("Backfill price history", job_backfill),
    "load_cached": ("Load downloaded files", job_load_cached),
    "security_master": ("Refresh security master and index lists", job_security_master),
    "snapshot": ("Rebuild screener snapshot", job_snapshot),
    "yahoo_fundamentals": ("Load fundamentals from Yahoo Finance", job_yahoo_fundamentals),
    "yahoo_series": ("Refresh Sensex, USD/INR and Brent from Yahoo Finance", job_yahoo_series),
    "nse_filings": ("Load results, shareholding and pledge from NSE filings (XBRL)", job_nse_filings),
    "announcements": ("Fetch exchange announcements and credit ratings", job_announcements),
    "pead_events": ("Rebuild PEAD result events (from loaded filings and prices)", job_pead_events),
    "market_pulse": ("Market Pulse update (FII/DII, ASM/GSM, deals, IPOs, derivatives, mood, alerts)", job_market_pulse),
    "market_history": ("Market Pulse history (participant and option open interest, two years)", job_market_history),
    "alerts": ("Check alerts now", job_alerts),
    "old_results": ("Re-read results filed before XBRL (banks, NBFCs and FY2018 layouts; from the cache)", job_old_results),
    "annual_check": ("Check yearly figures against the quarters", job_annual_check),
    "profit_check": ("Check filed profits against the rest of the filing", job_profit_check),
}


# ----------------------------------------------------------------------------- runner

class JobRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queue: list[tuple[JobState, dict]] = []
        self._history: list[JobState] = []
        self._current: JobState | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._scheduler: threading.Thread | None = None

    def start(self, schedule: bool = True) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ml-jobs", daemon=True)
            self._thread.start()
        if schedule and self._scheduler is None:
            self._scheduler = threading.Thread(target=self._schedule_loop, name="ml-schedule", daemon=True)
            self._scheduler.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            if self._current:
                self._current.cancel.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2.5)   # the shell allows 3 s before it kills the process group

    def submit(self, name: str, **params) -> JobState:
        if name not in JOBS:
            raise KeyError(name)
        with self._lock:
            for state, _ in self._queue:
                if state.name == name:
                    return state
            if self._current and self._current.name == name:
                return self._current
            state = JobState(name=name, label=JOBS[name][0])
            self._queue.append((state, params))
        self._wake.set()
        return state

    def cancel(self, name: str) -> bool:
        with self._lock:
            if self._current and self._current.name == name:
                self._current.cancel.set()
                return True
            before = len(self._queue)
            self._queue = [(s, p) for s, p in self._queue if s.name != name]
            return len(self._queue) != before

    def status(self) -> dict:
        with self._lock:
            return {
                "current": self._current.public() if self._current else None,
                "queued": [s.public() for s, _ in self._queue],
                "recent": [s.public() for s in self._history[-10:]][::-1],
                "available": [{"name": k, "label": v[0]} for k, v in JOBS.items()],
            }

    def busy(self) -> bool:
        with self._lock:
            return self._current is not None or bool(self._queue)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(timeout=1.0)
            self._wake.clear()
            while not self._stop.is_set():
                with self._lock:
                    if not self._queue:
                        break
                    state, params = self._queue.pop(0)
                    self._current = state
                self._run(state, params)
                with self._lock:
                    self._history.append(state)
                    self._current = None

    def _run(self, state: JobState, params: dict) -> None:
        cur = duck.cursor()
        state.status = "running"
        started = duck.now()
        state.started_at = started.isoformat() + "Z"
        run_id = cur.execute(
            "INSERT INTO ingest_runs (job, started_at, status) VALUES (?, ?, 'running') RETURNING id",
            [state.name, started]).fetchall()[0][0]
        try:
            stats = JOBS[state.name][1](state, **params) or {}
            state.stats = stats
            cancelled = state.cancel.is_set()
            state.status = "cancelled" if cancelled else ("partial" if stats.get("errors") else "ok")
            state.message = stats.get("blocked")
        except Exception as exc:
            log.error("job %s failed:\n%s", state.name, traceback.format_exc())
            state.status = "error"
            state.message = f"{type(exc).__name__}: {exc}"
        finished = duck.now()
        state.finished_at = finished.isoformat() + "Z"
        state.progress = ""
        s = state.stats
        cur.execute(
            "UPDATE ingest_runs SET finished_at = ?, status = ?, rows_new = ?, rows_changed = ?, "
            "rows_quarantined = ?, message = ? WHERE id = ?",
            [finished, state.status, int(s.get("new", 0)), int(s.get("changed", 0)),
             int(s.get("quarantined", 0)), (state.message or str({k: v for k, v in s.items() if k != 'security_master'}))[:900], run_id])

    def _first_pulse(self) -> None:
        """First launch with Market Pulse: fetch today's reports and, once, two years of derivatives history."""
        from ..db import sqlite

        if not duck.scalar("SELECT count(*) FROM pulse_meta WHERE key LIKE 'feed:%'"):
            self.submit("market_pulse")
        if not duck.scalar("SELECT count(*) FROM participant_oi") and not sqlite.get_setting("market_history_requested"):
            sqlite.set_setting("market_history_requested", datetime.now(config.IST).isoformat())
            self.submit("market_history", years=2)

    def _schedule_loop(self) -> None:
        """On launch: catch up if a trading day was missed. Then run daily after 19:00 IST."""
        time.sleep(3)
        try:
            last = latest_loaded_day()
            if last is None or last < expected_latest_trading_day():
                self.submit("eod_update")
            if cached_but_unloaded_days() > 3:
                self.submit("load_cached", years=15)
            else:
                from ..db import sqlite

                if sqlite.get_setting("snapshot_dirty"):
                    self.submit("snapshot")      # a load was interrupted before the screener was rebuilt
            self._first_pulse()
            from . import filings

            if filings.old_annuals_pending():
                self.submit("old_results")       # a newer results-viewer reader: re-read those years once, from the cache
            from . import annual_check

            if annual_check.pending():
                self.submit("annual_check")      # yearly figures stored before they were checked against the quarters
            from . import profit_check

            if profit_check.pending():
                self.submit("profit_check")      # profits stored before the reader checked them against the filing's other lines
        except Exception:
            log.error("startup catch-up check failed:\n%s", traceback.format_exc())
        last_attempt: datetime | None = None
        while not self._stop.wait(timeout=60):
            now = datetime.now(config.IST)
            due = now.time() >= config.EOD_JOB_TIME and now.weekday() < 5
            rested = last_attempt is None or (now - last_attempt).total_seconds() >= 45 * 60
            if due and rested and not self.busy():
                try:
                    last = latest_loaded_day()
                    if last is None or last < now.date():
                        # Files can be late; retry every 45 minutes until today's bars are in.
                        last_attempt = now
                        self.submit("eod_update")
                except Exception:
                    log.error("scheduled update failed to start:\n%s", traceback.format_exc())


runner = JobRunner()
