"""Refresh one company on demand: fetch its latest filings now and recalculate.

The on-demand source is the exchange: results (XBRL), shareholding, pledge and announcements
from NSE. Yahoo Finance remains the clearly labelled fallback for companies the exchange has
no usable results for (and for the industry classification NSE does not publish in a file).
Prices are exchange end-of-day files: if the latest session has not been loaded yet, the
end-of-day update is started as well.
"""
from __future__ import annotations

import logging

from ..db import duck
from ..ingest import daily, filings, jobs, yahoo_fundamentals
from ..providers import yahoo
from ..providers.http import Blocked, FetchError
from ..providers.nse_filings import NseFilings

log = logging.getLogger("marketlens.refresh")

COOLDOWN_SECONDS = 60          # repeated clicks within a minute reuse the copy just fetched
YAHOO_LABEL = "Yahoo Finance (fallback)"
EXCHANGE_LABEL = "NSE filings (XBRL)"
SOURCE_LABEL = "NSE filings (XBRL); Yahoo Finance as the fallback"
OFFICIAL_SOURCES = ("nse_xbrl", "nse_results")


class RefreshError(Exception):
    """A refresh that could not be done, with a message fit to show."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message = message
        self.status = status


def _state(isin: str) -> dict:
    row = duck.one(
        "SELECT count(*) AS facts, max(retrieved_at) AS retrieved_at, "
        "max(CASE WHEN period_type = 'A' THEN period_end END) AS latest_annual, "
        "max(CASE WHEN period_type = 'Q' THEN period_end END) AS latest_quarter "
        "FROM fundamentals WHERE isin = ? AND status <> 'demo'", [isin]) or {}
    return row


def retrieved_at(isin: str) -> str | None:
    """When this company's statements were last checked against a source (a check that
    finds nothing new still counts: the figures shown are confirmed as current)."""
    stored = _state(isin).get("retrieved_at")
    checked = duck.scalar("SELECT max(loaded_at) FROM ingest_files WHERE source IN ('yahoo_fundamentals', 'nse_filings') AND key = ? "
                          "AND status = 'loaded'", [isin])
    value = max((v for v in (stored, checked) if v is not None), default=None) if stored else None
    return value.isoformat() + "Z" if value else None


def _official_facts(isin: str) -> int:
    return duck.scalar("SELECT count(*) FROM fundamentals WHERE isin = ? AND source IN (?, ?)", [isin, *OFFICIAL_SOURCES]) or 0


def exchange_refresh(isin: str, symbol: str) -> dict:
    """Everything NSE has filed for the company. Never raises: the outcome says what happened."""
    try:
        out = filings.refresh_company(isin, symbol, NseFilings(listing_max_age=COOLDOWN_SECONDS), depth="full")
    except Blocked as exc:
        return {"status": "blocked", "message": f"NSE refused the request ({exc}). Nothing was worked around."}
    except FetchError as exc:
        return {"status": "unreachable", "message": f"NSE did not answer just now ({exc})."}
    except Exception as exc:                                  # a parser surprise must not take the refresh down
        log.exception("exchange refresh failed for %s", symbol)
        return {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
    r, s = out["results"], out["shareholding"]
    return {"status": "ok" if r["files"] or r["old_years"] else "empty",
            "files": r["files"], "files_loaded": r["loaded"], "files_rejected": r["rejected"], "earlier_years": r["old_years"],
            "new": r["new"] + s["new"], "changed": r["changed"] + s["changed"], "quarantined": r["quarantined"] + s["quarantined"],
            "shareholding_quarters": s["quarters_listed"], "shareholding_detailed": s["detailed"] + s["already"],
            "announcements_new": out.get("announcements_new"), "pledge_rows": out.get("pledge_rows"),
            "message": None if r["files"] else "NSE lists no results filings with XBRL for this company."}


def refresh_company(isin: str) -> dict:
    sec = duck.one("SELECT nse_symbol, bse_code, financial_kind, name, instrument, sub_industry FROM securities WHERE isin = ?", [isin])
    if sec is None:
        raise RefreshError("Unknown company.", 404)
    if sec["instrument"] not in ("equity", "sme"):
        raise RefreshError("Financial statements apply to companies, not to ETFs, REITs or InvITs.")
    if sec["nse_symbol"]:
        symbol, suffix = sec["nse_symbol"], ".NS"
    elif sec["bse_code"]:
        symbol, suffix = sec["bse_code"], ".BO"
    else:
        raise RefreshError("This security has no exchange symbol to look up.")
    before = _state(isin)
    exchange = exchange_refresh(isin, sec["nse_symbol"]) if sec["nse_symbol"] else {
        "status": "not_listed", "message": "Not listed on NSE; BSE's filings API refuses automated access, so only the fallback applies."}
    official = _official_facts(isin)
    insider: int | str | None = None
    if sec["nse_symbol"]:
        # Insider-trading disclosures: NSE lists them only company by company (Phase 4).
        try:
            from ..ingest import market

            insider = market.load_insider_company(sec["nse_symbol"])
        except Exception as exc:        # never fail the refresh over this
            insider = f"not fetched ({type(exc).__name__})"

    # Yahoo: the fallback for statements, and the source of the finer industry used for peers.
    result: dict = {"status": "skipped"}
    fetched = False
    yahoo_error = None
    if not official or not sec["sub_industry"]:
        try:
            path, fetched = yahoo.fetch_to_cache(symbol, suffix=suffix, max_age_seconds=COOLDOWN_SECONDS)
        except Exception as exc:
            if not official:
                raise RefreshError(
                    f"Yahoo Finance did not answer just now ({type(exc).__name__}). It may be limiting requests; "
                    "try again in a minute.", 503) from exc
            path, yahoo_error = None, type(exc).__name__
        if path is None and not official:
            return {"status": "no_data", "source": SOURCE_LABEL, "fetched": fetched, "exchange": exchange,
                    "message": f"NSE has no XBRL results for {symbol} and Yahoo Finance has no statements for {symbol}{suffix}. "
                               "You can import a file for this company from Data Management instead."}
        if path is not None:
            result = yahoo_fundamentals.load_cached(isin, symbol, sec["financial_kind"])
            if result["status"] == "rejected" and not official:
                return {"status": "rejected", "source": YAHOO_LABEL, "fetched": fetched, "exchange": exchange,
                        "message": f"Not loaded: {result['reason']}. Import a file for this company instead."}
    daily.classify_financials()
    after = _state(isin)

    # Prices are end-of-day. If the latest published session is not loaded yet, fetch it too;
    # either way the screener and peer tables are rebuilt in the background.
    latest, expected = jobs.latest_loaded_day(), jobs.expected_latest_trading_day()
    prices_updating = latest is None or latest < expected
    jobs.runner.submit("eod_update" if prices_updating else "snapshot")

    other_sources = duck.rows(
        "SELECT DISTINCT source FROM fundamentals WHERE isin = ? AND source <> 'yahoo' AND status <> 'demo'", [isin])
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    used = EXCHANGE_LABEL if exchange.get("status") == "ok" else YAHOO_LABEL
    message = None
    if exchange.get("status") not in ("ok", "not_listed"):
        message = exchange.get("message")
    elif exchange.get("status") == "not_listed":
        message = exchange["message"]
    elif result["status"] == "skipped" and not exchange.get("files_loaded") and not exchange.get("new"):
        message = "Checked NSE: nothing new since the last refresh."
    if result["status"] != "skipped" and not fetched and message is None:
        message = "Used the copy fetched less than a minute ago."
    return {
        "status": "ok", "source": used, "fetched": fetched or exchange.get("status") == "ok", "company": sec["name"],
        "new": result.get("new", 0) + (exchange.get("new") or 0), "changed": result.get("changed", 0) + (exchange.get("changed") or 0),
        "unchanged": result.get("unchanged", 0),
        "latest_annual": iso(after.get("latest_annual")), "latest_quarter": iso(after.get("latest_quarter")),
        "previous_latest_quarter": iso(before.get("latest_quarter")),
        "retrieved_at": retrieved_at(isin),
        "prices_as_of": iso(latest), "prices_updating": prices_updating,
        "higher_priority_sources": [r["source"] for r in other_sources] if used == YAHOO_LABEL else [],
        "exchange": exchange, "yahoo_error": yahoo_error, "insider_new": insider,
        "message": message,
    }
