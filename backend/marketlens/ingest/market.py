"""Loading NSE market reports (Phase 4) into DuckDB.

Same rules as the rest of ingestion: loading the same report twice changes nothing; a stored value
that changes is written to `market_revisions` first; a report that fails its own checks is parked in
`quarantine` with the reason instead of being stored. Each feed records whether its last attempt
worked (`pulse_meta` key `feed:<name>`), so a widget whose source did not answer can say so.
"""
from __future__ import annotations

import json
import logging
import traceback
from collections.abc import Callable
from datetime import date, datetime, timedelta

from .. import config
from ..db import duck
from ..providers import nse_market as P
from ..providers.http import Blocked, FetchError
from . import store

log = logging.getLogger("marketlens.market")

SRC_PARTICIPANT = "nse_participant_oi"
SRC_FO = "nse_fo_bhavcopy"
SRC_FIIDII = "nse_fii_dii"
SRC_SURV = "nse_surveillance"
SRC_DEALS = "nse_large_deals"
SRC_PIT = "nse_pit"
SRC_SAST = "nse_sast"
SRC_IPO = "nse_ipo"
SRC_HOL = "nse_holidays"
SRC_CA = "nse_corporate_actions_api"
SRC_MOSPI = "mospi_iip"

PARTICIPANT_FIELDS = list(P.PARTICIPANT_COLUMNS.values())
OPTION_FIELDS = ["call_oi", "put_oi", "near_expiry", "near_call_oi", "near_put_oi", "fut_oi"]


# ----------------------------------------------------------------------------- helpers

def _now_ist() -> datetime:
    return datetime.now(config.IST)


def _meta_get(key: str):
    v = duck.scalar("SELECT value FROM pulse_meta WHERE key = ?", [key])
    return json.loads(v) if v else None


def _meta_set(key: str, value) -> None:
    duck.cursor().execute("INSERT OR REPLACE INTO pulse_meta VALUES (?, ?)", [key, json.dumps(value, default=str)])


def feed_status() -> dict[str, dict]:
    return {r["key"][5:]: json.loads(r["value"]) for r in duck.rows("SELECT key, value FROM pulse_meta WHERE key LIKE 'feed:%'")}


def _record(feed: str, ok: bool, message: str | None = None, rows: int | None = None) -> None:
    prev = _meta_get(f"feed:{feed}") or {}
    now = _now_ist().replace(microsecond=0).isoformat()
    if ok:
        prev.update({"ok": True, "last_ok_at": now, "rows": rows, "message": message})
    else:
        prev.update({"ok": False, "last_error_at": now, "error": message})
    _meta_set(f"feed:{feed}", prev)


def run_feed(feed: str, fn: Callable[[], int | dict], stats: dict) -> None:
    """Run one feed; never let it fail the others. A 403 or a server error is recorded, not retried."""
    try:
        out = fn()
        n = out if isinstance(out, int) else int(out.get("new", out.get("participant_loaded", 0)) or 0) if isinstance(out, dict) else 0
        stats[feed] = out
        _record(feed, True, rows=n)
    except Blocked as exc:
        stats[f"{feed}_error"] = f"refused: {exc}"
        _record(feed, False, f"NSE refused automated access ({exc})")
    except FetchError as exc:
        stats[f"{feed}_error"] = str(exc)
        _record(feed, False, f"NSE did not answer ({exc})")
    except Exception as exc:         # a broken report must never stop the other feeds
        log.error("feed %s failed:\n%s", feed, traceback.format_exc())
        stats[f"{feed}_error"] = f"{type(exc).__name__}: {exc}"
        _record(feed, False, f"{type(exc).__name__}: {exc}")


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a) == str(b)


def _upsert(table: str, key_cols: list[str], fields: list[str], row: dict, source: str, dataset: str,
            extra: dict | None = None) -> str:
    """Insert, or log and apply real changes. Never writes a null over a stored value. Returns new|changed|unchanged."""
    cur = duck.cursor()
    where = " AND ".join(f"{k} = ?" for k in key_cols)
    keyvals = [row[k] for k in key_cols]
    old = duck.one(f"SELECT {', '.join(fields)} FROM {table} WHERE {where}", keyvals)
    now = duck.now()
    extra = extra or {}
    if old is None:
        cols = key_cols + fields + ["source", "retrieved_at"] + list(extra)
        vals = keyvals + [row.get(f) for f in fields] + [source, now] + list(extra.values())
        cur.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", vals)
        return "new"
    changes = {f: row.get(f) for f in fields if row.get(f) is not None and not _same(old.get(f), row.get(f))}
    if not changes:
        return "unchanged"
    row_key = "|".join(str(v) for v in keyvals)
    cur.executemany(
        "INSERT INTO market_revisions (dataset, row_key, field, old_value, new_value, source, revised_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(dataset, row_key, f, None if old.get(f) is None else str(old.get(f)), str(v), source, now) for f, v in changes.items()])
    sets = ", ".join(f"{f} = ?" for f in changes)
    cur.execute(f"UPDATE {table} SET {sets}, source = ?, retrieved_at = ? WHERE {where}",
                [*changes.values(), source, now, *keyvals])
    return "changed"


def isin_by_symbol() -> dict[str, str]:
    """NSE symbol -> ISIN, current names first, then names a security traded under before."""
    out = {r["symbol"]: r["isin"] for r in duck.rows("SELECT symbol, isin FROM symbol_history WHERE exchange = 'NSE' ORDER BY last_date")}
    out.update({r["nse_symbol"]: r["isin"] for r in duck.rows("SELECT nse_symbol, isin FROM securities WHERE nse_symbol IS NOT NULL")})
    return out


def sessions_between(start: date, end: date) -> list[date]:
    """Trading sessions we know of: days with an official Nifty 50 close or NSE bars. Newest first."""
    rows = duck.rows(
        "SELECT DISTINCT date FROM (SELECT date FROM index_bars WHERE index_name = 'Nifty 50' AND source <> 'yahoo' "
        "UNION SELECT DISTINCT date FROM price_bars WHERE exchange = 'NSE' AND date >= ?) WHERE date BETWEEN ? AND ? ORDER BY date DESC",
        [end - timedelta(days=15), start, end])
    return [r["date"] for r in rows]


# ----------------------------------------------------------------------------- derivatives (history available)

def store_participant_oi(day: date, rows: list[dict]) -> dict:
    out = {"new": 0, "changed": 0}
    for r in rows:
        res = _upsert("participant_oi", ["date", "participant"], PARTICIPANT_FIELDS, {**r, "date": day}, SRC_PARTICIPANT, "participant_oi")
        if res in out:
            out[res] += 1
    return out


def load_participant_oi(day: date, api: P.NseMarket, network: bool = True) -> str:
    """One session's participant-wise open interest. Returns loaded | missing | rejected | skipped."""
    key = day.isoformat()
    if store.file_status(SRC_PARTICIPANT, key) in ("loaded", "missing", "rejected"):
        return "skipped"
    if not network:
        return "skipped"
    data = api.participant_oi(day)
    if data is None:
        store.mark_file(SRC_PARTICIPANT, key, "missing")
        return "missing"
    as_of, rows, problems = P.parse_participant_oi(data)
    if as_of != day:
        problems.append(f"the file says it is for {as_of}, not {day}")
    if problems:
        store.quarantine_one("participant_oi", SRC_PARTICIPANT, f"fao_participant_oi_{day:%d%m%Y}.csv", key,
                             {"rows": rows}, "; ".join(problems))
        store.mark_file(SRC_PARTICIPANT, key, "rejected", message="; ".join(problems)[:400])
        return "rejected"
    res = store_participant_oi(day, rows)
    store.mark_file(SRC_PARTICIPANT, key, "loaded", rows=len(rows), message=json.dumps(res))
    return "loaded"


def store_option_oi(frame) -> dict:
    out = {"new": 0, "changed": 0}
    for r in frame.to_dict("records"):
        row = {k: (None if v != v else v) for k, v in r.items()}       # NaN -> None
        res = _upsert("option_oi_daily", ["date", "underlying"], OPTION_FIELDS, row, SRC_FO, "option_oi_daily",
                      extra={"unit": row.get("unit")})
        if res in out:
            out[res] += 1
    return out


def load_option_oi(day: date, api: P.NseMarket, network: bool = True) -> str:
    key = day.isoformat()
    if store.file_status(SRC_FO, key) in ("loaded", "missing", "rejected") or not network:
        return "skipped"
    data = api.fo_bhavcopy(day)
    if data is None:
        store.mark_file(SRC_FO, key, "missing")
        return "missing"
    try:
        frame = P.parse_fo_oi(data, day)
    except (ValueError, KeyError) as exc:
        store.quarantine_one("option_oi_daily", SRC_FO, f"fo_{day:%Y%m%d}", key, {}, f"unreadable F&O bhavcopy: {exc}")
        store.mark_file(SRC_FO, key, "rejected", message=str(exc)[:400])
        return "rejected"
    nifty = frame[frame["underlying"] == "NIFTY"] if not frame.empty else frame
    if nifty.empty or not (nifty["call_oi"].fillna(0) > 0).all():
        store.quarantine_one("option_oi_daily", SRC_FO, f"fo_{day:%Y%m%d}", key, {"underlyings": list(frame.get("underlying", []))},
                             "no NIFTY option open interest in the file")
        store.mark_file(SRC_FO, key, "rejected", message="no NIFTY options")
        return "rejected"
    res = store_option_oi(frame)
    store.mark_file(SRC_FO, key, "loaded", rows=len(frame), message=json.dumps(res))
    return "loaded"


def load_derivatives(start: date, end: date, api: P.NseMarket | None = None, state=None, options: bool = True) -> dict:
    """Participant OI (and option OI) for every session in [start, end], newest first. Resumable."""
    api = api or P.NseMarket()
    days = sessions_between(start, end)
    stats: dict = {"sessions": len(days), "participant_loaded": 0, "options_loaded": 0, "missing": 0, "rejected": 0, "errors": 0}
    if state:
        state.total = len(days)
    for i, day in enumerate(days):
        if state:
            if state.cancel.is_set():
                break
            state.done, state.progress = i, f"derivatives {day.isoformat()}"
        for kind, fn in (("participant", load_participant_oi), ("options", load_option_oi)):
            if kind == "options" and not options:
                continue
            try:
                res = fn(day, api)
            except Blocked as exc:
                stats["blocked"] = str(exc)
                stats["errors"] += 1
                return stats
            except FetchError as exc:
                stats["errors"] += 1
                log.warning("%s %s: %s", kind, day, exc)
                continue
            if res == "loaded":
                stats[f"{kind}_loaded"] += 1
            elif res in ("missing", "rejected"):
                stats[res] += 1
    if state:
        state.done = len(days)
    return stats


# ----------------------------------------------------------------------------- daily snapshots (latest day only)

def load_fii_dii(api: P.NseMarket) -> dict:
    out: dict = {"new": 0, "changed": 0, "dates": []}
    for scope in ("all_exchanges", "nse"):
        for r in P.parse_fii_dii(api.fii_dii(scope), scope):
            res = _upsert("fii_dii_cash", ["date", "category", "scope"], ["buy_value", "sell_value", "net_value"], r, SRC_FIIDII,
                          "fii_dii_cash")
            if res in out:
                out[res] += 1
            out["dates"].append(r["date"].isoformat())
    out["dates"] = sorted(set(out["dates"]))
    if not out["dates"]:
        raise FetchError("the FII/DII report came back empty")
    return out


def store_surveillance(lst: str, as_of: date, rows: list[dict]) -> dict:
    """Keep one row per stay on a list. A member present in the previous snapshot extends its stay."""
    cur = duck.cursor()
    prev = duck.scalar("SELECT as_of FROM surveillance_meta WHERE list = ?", [lst])
    if prev is not None and as_of < prev:
        return {"skipped": f"older than the stored list ({prev})"}
    sym_isin = isin_by_symbol()
    now = duck.now()
    out = {"added": 0, "continued": 0, "removed": 0}
    open_rows = {r["symbol"]: r for r in duck.rows(
        "SELECT symbol, first_seen, stage, code FROM surveillance WHERE list = ? AND last_seen = ?", [lst, prev])} if prev else {}
    seen = set()
    for r in rows:
        sym = r["symbol"]
        if sym in seen:
            continue
        seen.add(sym)
        isin = r.get("isin") or sym_isin.get(sym)
        o = open_rows.get(sym)
        if o:
            for f in ("stage", "code"):
                if r.get(f) and o.get(f) != r.get(f):
                    cur.execute("INSERT INTO market_revisions (dataset, row_key, field, old_value, new_value, source, revised_at) "
                                "VALUES ('surveillance', ?, ?, ?, ?, ?, ?)", [f"{lst}|{sym}|{o['first_seen']}", f, o.get(f), r.get(f), SRC_SURV, now])
            cur.execute("UPDATE surveillance SET last_seen = ?, stage = ?, code = ?, description = ?, isin = coalesce(?, isin), "
                        "company = coalesce(?, company), retrieved_at = ? WHERE list = ? AND symbol = ? AND first_seen = ?",
                        [as_of, r.get("stage"), r.get("code"), r.get("description"), isin, r.get("company"), now, lst, sym, o["first_seen"]])
            out["continued"] += 1
        else:
            cur.execute("INSERT INTO surveillance VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET last_seen = excluded.last_seen, "
                        "stage = excluded.stage, code = excluded.code, retrieved_at = excluded.retrieved_at",
                        [lst, sym, isin, r.get("company"), r.get("stage"), r.get("code"), r.get("description"), as_of, as_of, SRC_SURV, now])
            out["added"] += 1
    out["removed"] = len(set(open_rows) - seen)
    cur.execute("INSERT OR REPLACE INTO surveillance_meta VALUES (?, ?, ?, ?)", [lst, as_of, len(seen), now])
    return out


def load_surveillance(api: P.NseMarket) -> dict:
    today = _now_ist().date()
    out: dict = {}
    as_of, rows = P.parse_asm(api.asm())
    if not rows:
        raise FetchError("the ASM report came back empty")
    for lst in ("ASM-LT", "ASM-ST"):
        out[lst] = store_surveillance(lst, as_of or today, [r for r in rows if r["list"] == lst])
    as_of, rows = P.parse_gsm(api.gsm())
    out["GSM"] = store_surveillance("GSM", as_of or today, rows)
    out["new"] = sum(v.get("added", 0) for v in out.values() if isinstance(v, dict))
    return out


def store_deals(rows: list[dict]) -> int:
    if not rows:
        return 0
    sym_isin = isin_by_symbol()
    before = duck.scalar("SELECT count(*) FROM deals") or 0
    now = duck.now()
    duck.cursor().executemany(
        "INSERT INTO deals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        [(r["id"], r["date"], r["kind"], r["symbol"], sym_isin.get(r["symbol"]), r.get("security"), r.get("client"), r.get("side"),
          r.get("quantity"), r.get("price"), r.get("remarks"), SRC_DEALS, now) for r in rows])
    return (duck.scalar("SELECT count(*) FROM deals") or 0) - before


def load_deals(api: P.NseMarket) -> dict:
    payload = api.large_deals()
    rows = P.parse_large_deals(payload)
    return {"new": store_deals(rows), "published": len(rows), "as_on": (payload or {}).get("as_on_date")}


def load_holidays(api: P.NseMarket) -> dict:
    rows = P.parse_holidays(api.holidays())
    if not rows:
        raise FetchError("the holiday list came back empty")
    cur = duck.cursor()
    now = duck.now()
    years = sorted({r["date"].year for r in rows})
    segments = sorted({r["segment"] for r in rows})
    marks = ", ".join("?" for _ in segments)
    ymarks = ", ".join("?" for _ in years)
    stored = {(r["segment"], r["date"]) for r in duck.rows(
        f"SELECT segment, date FROM market_holidays WHERE segment IN ({marks}) AND year(date) IN ({ymarks})", [*segments, *years])}
    fresh = {(r["segment"], r["date"]) for r in rows}
    for seg, day in stored - fresh:          # a holiday the exchange no longer lists: logged, then removed
        cur.execute("INSERT INTO market_revisions (dataset, row_key, field, old_value, new_value, source, revised_at) "
                    "VALUES ('market_holidays', ?, 'listed', 'yes', 'no', ?, ?)", [f"{seg}|{day}", SRC_HOL, now])
        cur.execute("DELETE FROM market_holidays WHERE segment = ? AND date = ?", [seg, day])
    cur.executemany("INSERT OR REPLACE INTO market_holidays VALUES (?, ?, ?, ?, ?)",
                    [(r["segment"], r["date"], r.get("description"), SRC_HOL, now) for r in rows])
    return {"new": len(fresh - stored), "rows": len(rows), "years": years}


def store_ipos(rows: list[dict]) -> int:
    cur = duck.cursor()
    now = duck.now()
    before = duck.scalar("SELECT count(*) FROM ipo_issues") or 0
    for r in rows:
        cur.execute(
            "INSERT INTO ipo_issues VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
            "company = coalesce(excluded.company, company), stage = excluded.stage, segment = coalesce(excluded.segment, segment), "
            "issue_type = coalesce(excluded.issue_type, issue_type), price_band = coalesce(excluded.price_band, price_band), "
            "issue_size = coalesce(excluded.issue_size, issue_size), close_date = coalesce(excluded.close_date, close_date), "
            "listing_date = coalesce(excluded.listing_date, listing_date), subscribed_times = coalesce(excluded.subscribed_times, subscribed_times), "
            "security_type = coalesce(excluded.security_type, security_type), retrieved_at = excluded.retrieved_at",
            [r["symbol"], r.get("company"), r["stage"], r.get("segment"), r.get("issue_type"), r.get("price_band"), r.get("issue_size"),
             r["open_date"], r.get("close_date"), r.get("listing_date"), r.get("subscribed_times"), r.get("security_type"), SRC_IPO, now])
    return (duck.scalar("SELECT count(*) FROM ipo_issues") or 0) - before


def load_ipos(api: P.NseMarket) -> dict:
    out = {"new": 0}
    rows = P.parse_ipos(api.ipos("open"), "open") + P.parse_ipos(api.ipos("upcoming"), "upcoming")
    last_past = _meta_get("ipo_past_fetched")
    today = _now_ist().date()
    if not last_past or (today - date.fromisoformat(last_past)).days >= 3:
        rows += P.parse_past_ipos(api.ipos("closed"), today - timedelta(days=120))
        _meta_set("ipo_past_fetched", today.isoformat())
    # An issue no longer listed as open or upcoming has closed: the exchange moves it to the past list.
    open_now = {(r["symbol"], r["open_date"]) for r in rows if r["stage"] in ("open", "upcoming")}
    for r in duck.rows("SELECT symbol, open_date FROM ipo_issues WHERE stage IN ('open', 'upcoming')"):
        if (r["symbol"], r["open_date"]) not in open_now and r["open_date"] <= today:
            duck.cursor().execute("UPDATE ipo_issues SET stage = 'closed' WHERE symbol = ? AND open_date = ?", [r["symbol"], r["open_date"]])
    out["new"] = store_ipos(rows)
    out["rows"] = len(rows)
    return out


def load_upcoming_actions(api: P.NseMarket, days: int = 60) -> dict:
    today = _now_ist().date()
    rows = P.parse_upcoming_actions(api.upcoming_actions(today, today + timedelta(days=days)))
    cur = duck.cursor()
    now = duck.now()
    sym_isin = isin_by_symbol()
    # A forward calendar: the latest listing replaces what was listed for the same dates.
    cur.execute("DELETE FROM upcoming_actions WHERE ex_date >= ?", [today])
    cur.executemany("INSERT OR REPLACE INTO upcoming_actions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(r["symbol"], r.get("isin") or sym_isin.get(r["symbol"]), r.get("company"), r["subject"], r["ex_date"],
                      r.get("record_date"), SRC_CA, now) for r in rows])
    return {"new": len(rows)}


def store_insider(rows: list[dict]) -> int:
    if not rows:
        return 0
    sym_isin = isin_by_symbol()
    before = duck.scalar("SELECT count(*) FROM insider_trades") or 0
    now = duck.now()
    duck.cursor().executemany(
        "INSERT INTO insider_trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        [(r["id"], sym_isin.get(r["symbol"]), r["symbol"], r.get("company"), r.get("person"), r.get("category"), r.get("security_type"),
          r.get("trade_type"), r.get("mode"), r.get("quantity"), r.get("value"), r.get("before_pct"), r.get("after_pct"),
          r.get("from_date"), r.get("to_date"), r.get("intimated_on"), r.get("broadcast_at"), r.get("link"), SRC_PIT, now)
         for r in rows])
    return (duck.scalar("SELECT count(*) FROM insider_trades") or 0) - before


def load_insider_company(symbol: str, api: P.NseMarket | None = None, days: int = 730) -> int:
    api = api or P.NseMarket()
    today = _now_ist().date()
    n = store_insider(P.parse_insider(api.insider(symbol, today - timedelta(days=days), today)))
    store.mark_file(SRC_PIT, symbol, "loaded", rows=n)
    return n


def load_insider_watchlists(api: P.NseMarket, limit: int = 30, max_age_days: int = 3, state=None) -> dict:
    """Insider trades for companies on my watchlists (NSE lists them only per company)."""
    from ..db import sqlite

    isins = [r["isin"] for r in sqlite.query("SELECT DISTINCT isin FROM watchlist_items")]
    if not isins:
        return {"new": 0, "companies": 0}
    marks = ", ".join("?" for _ in isins)
    syms = [r["nse_symbol"] for r in duck.rows(f"SELECT nse_symbol FROM securities WHERE isin IN ({marks}) AND nse_symbol IS NOT NULL", isins)]
    fresh = {r["key"] for r in duck.rows("SELECT key FROM ingest_files WHERE source = ? AND loaded_at >= ?",
                                         [SRC_PIT, duck.now() - timedelta(days=max_age_days)])}
    todo = [s for s in syms if s not in fresh][:limit]
    new = 0
    for i, sym in enumerate(todo):
        if state:
            if state.cancel.is_set():
                break
            state.progress = f"insider trades {sym} ({i + 1}/{len(todo)})"
        new += load_insider_company(sym, api, days=730 if store.file_status(SRC_PIT, sym) is None else 30)
    return {"new": new, "companies": len(todo)}


def store_sast(rows: list[dict]) -> int:
    if not rows:
        return 0
    sym_isin = isin_by_symbol()
    before = duck.scalar("SELECT count(*) FROM sast_disclosures") or 0
    now = duck.now()
    duck.cursor().executemany(
        "INSERT INTO sast_disclosures VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        [(r["id"], sym_isin.get(r["symbol"]), r["symbol"], r.get("company"), r.get("acquirer"), r.get("regulation"), r.get("deal_type"),
          r.get("promoter"), r.get("shares_after"), r.get("pct_after"), r.get("period"), r.get("broadcast_at"), r.get("link"), SRC_SAST, now)
         for r in rows])
    return (duck.scalar("SELECT count(*) FROM sast_disclosures") or 0) - before


def load_sast(api: P.NseMarket, days: int = 7) -> dict:
    today = _now_ist().date()
    return {"new": store_sast(P.parse_sast(api.sast(today - timedelta(days=days), today)))}


# ----------------------------------------------------------------------------- official statistics (MoSPI)

IIP_SERIES = {
    "iip_general": ("Index of Industrial Production (general, base 2022-23)", "index", "index"),
    "iip_growth": ("IIP growth, year on year", "pct", "growth"),
}


def store_tracker_points(series_id: str, points, source: str, status: str) -> dict:
    """points: (date, value) pairs; a missing value is skipped, never stored as zero."""
    out = {"new": 0, "changed": 0}
    for d, v in points:
        if v is None:
            continue
        res = _upsert("tracker_points", ["series_id", "date"], ["value"], {"series_id": series_id, "date": d, "value": v}, source,
                      "tracker_points", extra={"status": status})
        if res in out:
            out[res] += 1
    return out


def load_iip(api: P.NseMarket, max_age_days: int = 7) -> dict:
    last = _meta_get("iip_fetched")
    today = _now_ist().date()
    if last and (today - date.fromisoformat(last)).days < max_age_days:
        return {"new": 0, "skipped": "fetched recently"}
    rows: list[dict] = []
    for page in (1, 2, 3):
        payload = api.mospi_iip("2022-23", page)
        got = P.parse_mospi_iip(payload)
        rows += got
        pages = ((payload or {}).get("meta_data") or {}).get("totalPages") or 1
        if page >= pages:
            break
    if not rows:
        raise FetchError("MoSPI returned no IIP rows")
    from ..services import trackers

    trackers.ensure_builtin()
    out = {"new": 0, "changed": 0}
    for sid, (_, _, field) in IIP_SERIES.items():
        res = store_tracker_points(sid, [(r["date"], r[field]) for r in rows], SRC_MOSPI, "reported")
        out["new"] += res["new"]
        out["changed"] += res["changed"]
    _meta_set("iip_fetched", today.isoformat())
    out["latest"] = max(r["date"] for r in rows).isoformat()
    return out


# ----------------------------------------------------------------------------- jobs

def run_daily(state=None, api: P.NseMarket | None = None) -> dict:
    """The evening Market Pulse update: every daily report, recent derivatives, then the derived tables."""
    api = api or P.NseMarket()
    stats: dict = {}
    today = _now_ist().date()
    steps: list[tuple[str, Callable[[], int | dict]]] = [
        ("fii_dii", lambda: load_fii_dii(api)),
        ("surveillance", lambda: load_surveillance(api)),
        ("deals", lambda: load_deals(api)),
        ("ipos", lambda: load_ipos(api)),
        ("holidays", lambda: load_holidays(api)),
        ("corporate_actions", lambda: load_upcoming_actions(api)),
        ("sast", lambda: load_sast(api)),
        ("derivatives", lambda: load_derivatives(today - timedelta(days=14), today, api)),
        ("insider", lambda: load_insider_watchlists(api, state=state)),
        ("iip", lambda: load_iip(api)),
    ]
    for name, fn in steps:
        if state:
            if state.cancel.is_set():
                break
            state.progress = name.replace("_", " ")
        run_feed(name, fn, stats)
        if name == "derivatives" and isinstance(stats.get("derivatives"), dict) and stats["derivatives"].get("blocked"):
            _record("derivatives", False, f"NSE refused automated access ({stats['derivatives']['blocked']})")
    return stats


def run_history(years: float = 2.0, state=None, api: P.NseMarket | None = None) -> dict:
    """Backfill participant and option open interest (about 1,000 small requests for two years)."""
    api = api or P.NseMarket()
    end = _now_ist().date()
    start = end - timedelta(days=int(years * 365.25))
    stats = load_derivatives(start, end, api, state=state)
    _record("derivatives", not stats.get("blocked"), stats.get("blocked"), rows=stats.get("participant_loaded"))
    return stats
