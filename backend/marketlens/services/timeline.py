"""Filings, announcements and news for the company page and the News & Filings timeline.

Everything shown is the source's own wording with a link to the original and its timestamp.
Nothing is summarised or invented; an empty list says what has not been loaded yet.
"""
from __future__ import annotations

import logging
import re
from datetime import timedelta

from .. import config
from ..db import duck, sqlite
from ..providers import nse_filings
from ..providers.http import Blocked, FetchError
from ..providers.rss import RssNews

log = logging.getLogger("marketlens.timeline")

NEWS_MAX_AGE_MINUTES = 30
CATEGORY_LABELS = {
    "results": "Results", "board_meeting": "Board meeting", "dividend": "Dividend", "rating": "Credit rating",
    "auditor": "Auditor", "concall": "Analyst / concall", "presentation": "Presentation / press release",
    "insider": "Insider / takeover disclosure", "capital": "Capital and fund raising", "management": "Management change",
    "orders": "Orders", "corporate_action": "Corporate action", "surveillance": "Clarification", "other": "Other",
}


def _ist(ts) -> str | None:
    """Exchange times are stored as IST wall clock; send them with the offset so the UI cannot misread them."""
    return ts.isoformat() + "+05:30" if ts is not None else None


def _xbrl_link(file_name: str | None) -> str | None:
    return nse_filings.url("xbrl_file", file=file_name) if file_name and nse_filings.SAFE_FILE.match(file_name) else None


def company_filings(isin: str, category: str | None = None, limit: int = 300) -> dict:
    lim = max(10, min(limit, 1000))
    params: list = [isin]
    where = "isin = ?"
    if category and category in CATEGORY_LABELS:
        where += " AND category = ?"
        params.append(category)
    ann = duck.rows(f"SELECT id, subject, text, category, broadcast_at, attachment_url FROM announcements WHERE {where} "
                    f"ORDER BY broadcast_at DESC LIMIT {lim}", params)
    results = duck.rows(
        "SELECT basis, period_type, period_end, audited, filed_at, xbrl_file, status, format FROM result_filings "
        "WHERE isin = ? AND filed_at IS NOT NULL ORDER BY filed_at DESC LIMIT 200", [isin])
    ratings = duck.rows("SELECT agency, rating, action, outlook, rated_on, broadcast_at FROM credit_ratings WHERE isin = ? "
                        "ORDER BY COALESCE(broadcast_at, CAST(rated_on AS TIMESTAMP)) DESC LIMIT 50", [isin])
    meetings = duck.rows("SELECT meeting_date, purpose, source FROM board_meetings WHERE isin = ? ORDER BY meeting_date DESC LIMIT 40", [isin])
    actions = duck.rows("SELECT ex_date, record_date, action_type, purpose_raw, dividend_amount FROM corporate_actions WHERE isin = ? "
                        "ORDER BY ex_date DESC LIMIT 60", [isin])
    counts = {r["category"]: r["n"] for r in duck.rows(
        "SELECT category, count(*) AS n FROM announcements WHERE isin = ? GROUP BY 1", [isin])}
    span = duck.one("SELECT min(broadcast_at) AS first, max(broadcast_at) AS last, max(retrieved_at) AS retrieved FROM announcements WHERE isin = ?", [isin]) or {}
    return {
        "isin": isin,
        "announcements": [{"id": a["id"], "subject": a["subject"], "text": a["text"], "category": a["category"],
                           "category_label": CATEGORY_LABELS.get(a["category"], "Other"), "at": _ist(a["broadcast_at"]),
                           "link": a["attachment_url"], "source": "NSE corporate announcements"} for a in ann],
        "categories": [{"key": k, "label": v, "count": counts.get(k, 0)} for k, v in CATEGORY_LABELS.items() if counts.get(k)],
        "results": [{"basis": r["basis"], "period_type": r["period_type"], "period_end": r["period_end"].isoformat(),
                     "audited": r["audited"], "at": _ist(r["filed_at"]), "link": _xbrl_link(r["xbrl_file"]),
                     "loaded": r["status"] == "loaded", "format": r["format"], "source": "NSE financial results filings"} for r in results],
        "ratings": [{"agency": r["agency"], "rating": r["rating"], "action": r["action"], "outlook": r["outlook"],
                     "rated_on": r["rated_on"].isoformat() if r["rated_on"] else None, "at": _ist(r["broadcast_at"]),
                     "source": "NSE credit-rating disclosures"} for r in ratings],
        "board_meetings": [{"date": m["meeting_date"].isoformat(), "purpose": m["purpose"], "source": "NSE daily bundle"} for m in meetings],
        "actions": [{"ex_date": a["ex_date"].isoformat(), "record_date": a["record_date"].isoformat() if a["record_date"] else None,
                     "type": a["action_type"], "purpose": a["purpose_raw"], "dividend": a["dividend_amount"],
                     "source": "NSE daily bundle"} for a in actions],
        "coverage": {"first": _ist(span.get("first")), "last": _ist(span.get("last")),
                     "retrieved_at": span["retrieved"].isoformat() + "Z" if span.get("retrieved") else None,
                     "total": sum(counts.values())},
        "note": None if counts else "No announcements are loaded for this company yet. Press Refresh on this page to fetch its filings from NSE.",
        "times": "Exchange broadcast time, IST.",
    }


def _news_query(name: str) -> str:
    """The company's name as people write it: without 'Limited' and similar suffixes."""
    return re.sub(r"\s+(limited|ltd\.?|ltd)$", "", name.strip(), flags=re.I).strip()


def _store_news(rows: list[dict], isin: str | None) -> None:
    if not rows:
        return
    now = duck.now()
    duck.cursor().executemany(
        "INSERT INTO news_items VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET retrieved_at = excluded.retrieved_at",
        [[(isin or "") + ":" + r["id"], isin, r["title"], r["link"], r["publisher"], r["published_at"], r["feed"], now] for r in rows])


def _fresh(key: str) -> bool:
    last = sqlite.get_setting(f"news_fetched:{key}")
    if not last:
        return False
    from datetime import datetime

    return (datetime.now(config.IST) - datetime.fromisoformat(last)).total_seconds() < NEWS_MAX_AGE_MINUTES * 60


def _mark(key: str) -> None:
    from datetime import datetime

    sqlite.set_setting(f"news_fetched:{key}", datetime.now(config.IST).isoformat())


def _news_rows(where: str, params: list, limit: int) -> list[dict]:
    rows = duck.rows(f"SELECT title, link, publisher, published_at, feed, retrieved_at FROM news_items WHERE {where} "
                     f"ORDER BY published_at DESC NULLS LAST LIMIT {int(limit)}", params)
    return [{"title": r["title"], "link": r["link"], "publisher": r["publisher"], "feed": r["feed"],
             "at": r["published_at"].isoformat() + "Z" if r["published_at"] else None} for r in rows]


def company_news(isin: str, refresh: bool = True, limit: int = 40) -> dict:
    sec = duck.one("SELECT name FROM securities WHERE isin = ?", [isin])
    if sec is None or not sec["name"]:
        return {"available": False, "items": [], "reason": "Unknown company."}
    query = _news_query(sec["name"])
    error = None
    if refresh and not _fresh(isin):
        try:
            _store_news(RssNews().headlines(query), isin)
            _mark(isin)
        except (FetchError, Blocked) as exc:
            error = f"The news feed did not answer just now ({type(exc).__name__}). Showing what was fetched earlier."
            log.warning("news %s: %s", query, exc)
    items = _news_rows("isin = ? AND published_at >= ?", [isin, duck.now() - timedelta(days=120)], limit)
    return {"available": True, "query": query, "items": items, "error": error,
            "source": "Google News search feed for the company name (headlines and links only)",
            "note": "Headlines are matched by company name, so an item can occasionally be about a namesake. "
                    "Open the link for the article; Market Lens stores no article text." if items else
                    "No headlines were found for this company name in the last 120 days."}


def market_news(refresh: bool = True, limit: int = 60) -> dict:
    feeds = list(config.endpoints()["news"]["feeds"])
    errors = []
    if refresh:
        for name in feeds:
            if _fresh("feed:" + name):
                continue
            try:
                _store_news(RssNews().feed(name), None)
                _mark("feed:" + name)
            except (FetchError, Blocked) as exc:
                errors.append(f"{name}: did not answer ({type(exc).__name__})")
    items = _news_rows("isin IS NULL AND published_at >= ?", [duck.now() - timedelta(days=7)], limit)
    return {"items": items, "feeds": feeds, "errors": errors, "source": "Publisher RSS feeds (headlines and links only)"}


def timeline(watchlist_id: int | None = None, category: str | None = None, days: int = 30, limit: int = 300) -> dict:
    """Chronological exchange announcements for a watchlist (or the whole market)."""
    isins: list[str] | None = None
    wl_name = None
    if watchlist_id is not None:
        wl = sqlite.query("SELECT name FROM watchlists WHERE id = ?", (watchlist_id,))
        if not wl:
            return {"items": [], "note": "Watchlist not found.", "scope": None}
        wl_name = wl[0]["name"]
        isins = [r["isin"] for r in sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ?", (watchlist_id,))]
        if not isins:
            return {"items": [], "note": f"'{wl_name}' has no companies yet.", "scope": wl_name, "categories": []}
    since = duck.now() - timedelta(days=max(1, min(days, 400)))
    where: list[str] = ["a.broadcast_at >= ?"]
    params: list = [since]
    if isins is not None:
        where.append(f"a.isin IN ({', '.join('?' for _ in isins)})")
        params += isins
    counts = duck.rows(f"SELECT a.category, count(*) AS n FROM announcements a WHERE {' AND '.join(where)} GROUP BY 1", params)
    if category and category in CATEGORY_LABELS:
        where.append("a.category = ?")
        params = [*params, category]
    rows = duck.rows(
        f"SELECT a.id, a.isin, a.symbol, COALESCE(s.name, a.company) AS company, a.subject, a.text, a.category, a.broadcast_at, "
        f"a.attachment_url FROM announcements a LEFT JOIN securities s ON s.isin = a.isin WHERE {' AND '.join(where)} "
        f"ORDER BY a.broadcast_at DESC LIMIT {max(10, min(limit, 1000))}", params)
    latest = duck.scalar("SELECT max(broadcast_at) FROM announcements")
    return {
        "scope": wl_name or "All companies", "days": days,
        "items": [{"id": r["id"], "isin": r["isin"], "symbol": r["symbol"], "company": r["company"], "subject": r["subject"],
                   "text": r["text"], "category": r["category"], "category_label": CATEGORY_LABELS.get(r["category"], "Other"),
                   "at": _ist(r["broadcast_at"]), "link": r["attachment_url"]} for r in rows],
        "categories": [{"key": c["category"], "label": CATEGORY_LABELS.get(c["category"], "Other"), "count": c["n"]}
                       for c in sorted(counts, key=lambda c: -c["n"])],
        "latest": _ist(latest), "source": "NSE corporate announcements", "times": "Exchange broadcast time, IST.",
        "note": None if rows else ("No announcements in this period. Run 'Fetch exchange announcements' from Data Management, "
                                   "or press Refresh on a company page."),
    }
