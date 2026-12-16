"""Mutual-fund NAVs from AMFI (official), for funds held in a portfolio only.

* The latest NAV of every scheme (`NAVAll.txt`), fetched at most once every six hours.
* The NAVs of 31 Jan 2018 (for grandfathering equity funds bought before that date), fetched once.
Only the ISINs I hold are stored; a changed NAV for a stored day is logged in `market_revisions` first.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime
from decimal import Decimal

from .. import config
from ..calc import portfolio as P
from ..db import duck
from ..providers.http import FetchError, client

log = logging.getLogger("marketlens.mf_nav")
SOURCE = "amfi"
_last_latest_fetch = 0.0


EQUITY_CATEGORIES = ("equity scheme", "equity schemes", "elss", "equity etf", "index funds - equity", "arbitrage",
                     "aggressive hybrid", "equity savings")
CATEGORY_RE = re.compile(r"^(?:Open|Close)\s+Ended\s+Schemes?\s*\((.+)\)\s*$|^Interval\s+Fund\s+Schemes?\s*\((.+)\)\s*$", re.I)


NOT_INDIAN_EQUITY = ("g-sec", "gsec", "gilt", "sdl", "bond", "debt", "liquid", "gold", "silver", "nasdaq", "s&p 500", "hang seng",
                     "global", "international", "overseas", "us ", "u.s.", "treasury", "crisil", "money market", "1d rate")


def is_equity_category(category: str | None, name: str | None = None) -> bool | None:
    """Equity-oriented for tax (65% or more in Indian shares) by AMFI's category; None when unknown.
    Overseas and fund-of-funds schemes are never counted as equity-oriented. AMFI files many index funds and ETFs
    under "Other Scheme": those count as equity when their name tracks a Nifty, Sensex or BSE index and has no
    debt, gold, silver or overseas word."""
    if not category:
        return None
    c = category.lower()
    if "overseas" in c or "fof" in c or "fund of funds" in c:
        return False
    if any(k in c for k in EQUITY_CATEGORIES):
        return True
    if ("index" in c or "etf" in c) and name:
        n = name.lower()
        return any(k in n for k in ("nifty", "sensex", "bse ")) and not any(k in n for k in NOT_INDIAN_EQUITY)
    return False


def parse_nav_text(text: str) -> list[dict]:
    """Rows of an AMFI NAV file (either layout: the columns are found by their header names), with the scheme
    category from the section heading above them."""
    cols: dict[str, int] | None = None
    out: list[dict] = []
    category: str | None = None
    for line in text.splitlines():
        head = CATEGORY_RE.match(line.strip())
        if head:
            category = re.sub(r"\s+", " ", head.group(1) or head.group(2)).strip()
            continue
        parts = [p.strip() for p in line.split(";")]
        if len(parts) < 5:
            continue
        if parts[0].lower().startswith("scheme code"):
            cols = {}
            for i, h in enumerate(parts):
                hl = h.lower()
                if hl.startswith("scheme code"):
                    cols["code"] = i
                elif hl.startswith("scheme name"):
                    cols["name"] = i
                elif "isin div payout" in hl:
                    cols["isin1"] = i
                elif "isin div reinvestment" in hl:
                    cols["isin2"] = i
                elif hl.startswith("net asset value"):
                    cols["nav"] = i
                elif hl == "date":
                    cols["date"] = i
            continue
        if cols is None or not parts[0].isdigit() or len(parts) <= max(cols.values()):
            continue
        nav = P.dec(parts[cols["nav"]])
        try:
            day = datetime.strptime(parts[cols["date"]], "%d-%b-%Y").date()
        except ValueError:
            continue
        if nav is None or nav <= 0:
            continue
        for key in ("isin1", "isin2"):
            isin = parts[cols[key]].upper() if key in cols else ""
            if len(isin) == 12 and isin.startswith("INF"):
                out.append({"isin": isin, "date": day, "scheme_code": parts[cols["code"]],
                            "scheme_name": parts[cols["name"]], "nav": nav, "category": category})
    return out


def store(rows: list[dict], isins: set[str]) -> dict:
    """Keep the NAVs of the given ISINs. New days are inserted; a different NAV for a stored day is logged, then applied."""
    keep = [r for r in rows if r["isin"] in isins]
    if not keep:
        return {"inserted": 0, "revised": 0}
    cur = duck.cursor()
    now = duck.now()
    stored = {(r["isin"], r["date"]): r for r in duck.rows(
        "SELECT isin, date, nav, category FROM mf_nav WHERE isin IN (SELECT unnest(?))", [sorted({r["isin"] for r in keep})])}
    existing = {k: v["nav"] for k, v in stored.items()}
    for r in keep:                     # fill in a category missing from rows stored before categories were read
        old_row = stored.get((r["isin"], r["date"]))
        if old_row is not None and old_row["category"] is None and r.get("category"):
            cur.execute("UPDATE mf_nav SET category = ? WHERE isin = ? AND date = ?", [r["category"], r["isin"], r["date"]])
    inserted = revised = 0
    for r in keep:
        old = existing.get((r["isin"], r["date"]))
        if old is None:
            cur.execute("INSERT INTO mf_nav (isin, date, scheme_code, scheme_name, nav, category, source, retrieved_at, status) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
                        [r["isin"], r["date"], r["scheme_code"], r["scheme_name"], r["nav"], r.get("category"), SOURCE, now])
            inserted += 1
        elif Decimal(str(old)) != r["nav"]:
            cur.execute("INSERT INTO market_revisions (dataset, row_key, field, old_value, new_value, source, revised_at) "
                        "VALUES ('mf_nav', ?, 'nav', ?, ?, ?, ?)",
                        [f"{r['isin']}|{r['date']}", str(old), str(r["nav"]), SOURCE, now])
            cur.execute("UPDATE mf_nav SET nav = ?, retrieved_at = ? WHERE isin = ? AND date = ?",
                        [r["nav"], now, r["isin"], r["date"]])
            revised += 1
    return {"inserted": inserted, "revised": revised}


def refresh_latest(isins: set[str], force: bool = False) -> dict:
    """Fetch AMFI's latest NAV file (polite client; at most every six hours unless forced)."""
    global _last_latest_fetch
    isins = {i for i in isins if i.startswith("INF")}
    if not isins:
        return {"skipped": "no funds held"}
    if not force and time.time() - _last_latest_fetch < 6 * 3600:
        return {"skipped": "fetched recently"}
    url = config.endpoints()["amfi"]["nav_latest"]
    try:
        body = client().get(url)
    except FetchError as exc:
        log.warning("AMFI NAV fetch failed: %s", exc)
        return {"error": str(exc)}
    _last_latest_fetch = time.time()
    if not body:
        return {"error": "AMFI returned no file"}
    return store(parse_nav_text(body.decode("utf-8", "replace")), isins)


def ensure_on_date(isins: set[str], day: date) -> dict:
    """NAVs of one day (used for 31 Jan 2018), cached in the raw cache so it is fetched once."""
    isins = {i for i in isins if i.startswith("INF")}
    have = {r["isin"] for r in duck.rows("SELECT isin FROM mf_nav WHERE date = ? AND isin IN (SELECT unnest(?))",
                                         [day, sorted(isins)])} if isins else set()
    missing = isins - have
    if not missing:
        return {"skipped": "already stored"}
    url = config.endpoints()["amfi"]["nav_on_date"].format(day=day.strftime("%d-%b-%Y"))
    path = config.raw_cache_dir() / "amfi" / f"nav_{day.isoformat()}.txt"
    try:
        got = client().fetch_cached(url, path)
    except FetchError as exc:
        return {"error": str(exc)}
    if got is None:
        return {"error": "AMFI has no file for that day"}
    return store(parse_nav_text(got.read_text("utf-8", "replace")), missing)


def category_of(isin: str) -> tuple[str | None, str | None]:
    """(AMFI category, scheme name) from the latest stored NAV."""
    row = duck.one("SELECT arg_max(category, date) AS category, arg_max(scheme_name, date) AS name FROM mf_nav "
                   "WHERE isin = ? AND category IS NOT NULL", [isin])
    return (row["category"], row["name"]) if row else (None, None)


def latest(isins: list[str]) -> dict[str, dict]:
    if not isins:
        return {}
    return {r["isin"]: r for r in duck.rows(
        "SELECT isin, arg_max(nav, date) AS nav, max(date) AS date, arg_max(scheme_name, date) AS name "
        "FROM mf_nav WHERE isin IN (SELECT unnest(?)) GROUP BY isin", [isins])}


def history(isins: list[str], start: date) -> dict[str, list[tuple[date, Decimal]]]:
    out: dict[str, list[tuple[date, Decimal]]] = {}
    if not isins:
        return out
    for r in duck.rows("SELECT isin, date, nav FROM mf_nav WHERE isin IN (SELECT unnest(?)) AND date >= ? ORDER BY isin, date",
                       [isins, start]):
        out.setdefault(r["isin"], []).append((r["date"], Decimal(str(r["nav"]))))
    return out
