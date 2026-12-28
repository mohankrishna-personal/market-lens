"""Load one trading day (or the security master) into DuckDB from the exchange files."""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from ..calc.adjust import SHARE_BASE_TYPES, components, cumulative_factors, parse_purpose, resolve_share_base
from ..db import duck, sqlite
from ..providers import bse as bse_mod
from ..providers import nse as nse_mod
from ..providers.bse import BseArchive
from ..providers.nse import NseArchive
from . import store
from .fetch import BSE_UDIFF_START, FULL_BHAV_START
from .store import UpsertResult

log = logging.getLogger("marketlens.ingest")

EQUITY_SERIES_FOR_ACTIONS = {"EQ", "BE", "BZ", "SM", "ST", "SZ", "RR", "IV"}


# ----------------------------------------------------------------------------- ISIN identity

def alias_map() -> dict[str, str]:
    return {r["old_isin"]: r["isin"] for r in duck.rows("SELECT old_isin, isin FROM isin_aliases")}


def rekey_isin(old: str, new: str, changed_on: date, basis: str) -> None:
    """The company now trades under `new`. Move everything stored under `old` to it."""
    cur = duck.cursor()
    log.info("ISIN change %s -> %s (%s)", old, new, basis)
    for table in ("price_bars", "price_bar_revisions", "mcap_daily", "corporate_actions", "corporate_action_revisions",
                  "adjustment_factors",
                  "symbol_history", "index_members", "fundamentals", "fundamental_revisions", "board_meetings",
                  "fundamental_details", "result_filings", "shareholding", "shareholding_revisions", "named_holders",
                  "promoter_pledge", "announcements", "credit_ratings", "news_items", "held_back"):
        try:
            cur.execute(f"UPDATE {table} SET isin = ? WHERE isin = ?", [new, old])
        except Exception as exc:  # a key clash means both ISINs already hold that row: keep the new one
            log.warning("rekey %s in %s: %s", old, table, exc)
            cur.execute(f"DELETE FROM {table} WHERE isin = ?", [old])
    has_new = duck.scalar("SELECT count(*) FROM securities WHERE isin = ?", [new])
    if has_new:
        cur.execute("DELETE FROM securities WHERE isin = ?", [old])
    else:
        cur.execute("UPDATE securities SET isin = ? WHERE isin = ?", [new, old])
    cur.execute("UPDATE isin_aliases SET isin = ? WHERE isin = ?", [new, old])
    cur.execute("INSERT OR REPLACE INTO isin_aliases VALUES (?, ?, ?, ?)", [old, new, changed_on, basis])
    for table in ("watchlist_items", "brands", "notes"):
        try:
            sqlite.execute(f"UPDATE OR IGNORE {table} SET isin = ? WHERE isin = ?", (new, old))
        except Exception as exc:
            log.warning("rekey %s in sqlite %s: %s", old, table, exc)


def resolve_isins(bars: pd.DataFrame, day: date) -> pd.DataFrame:
    """Map old ISINs to current ones and detect ISIN changes (same issuer + share class).

    The first nine characters of an Indian equity ISIN identify issuer and security type;
    a split or consolidation only changes the serial that follows. So an unknown ISIN that
    shares those nine characters with a known one, and does not trade alongside it, is the
    same company before or after a face-value change.
    """
    if bars.empty:
        return bars
    aliases = alias_map()
    if aliases:
        bars = bars.assign(isin=bars["isin"].map(lambda x: aliases.get(x, x)))
    known = duck.rows("SELECT isin, first_seen, last_seen FROM securities")
    known_by_isin = {r["isin"]: r for r in known}
    by_prefix: dict[str, list[dict]] = {}
    for r in known:
        by_prefix.setdefault(r["isin"][:9], []).append(r)
    todays = set(bars["isin"])
    remap: dict[str, str] = {}
    for isin in todays:
        if isin in known_by_isin or not (isin.startswith("INE") and isin[7:9] == "01"):
            continue
        for cand in by_prefix.get(isin[:9], []):
            other = cand["isin"]
            if other in todays or other == isin:
                continue
            if cand["first_seen"] and day < cand["first_seen"]:
                # We are reading history backwards: `isin` is the older identity of `other`.
                duck.cursor().execute("INSERT OR REPLACE INTO isin_aliases VALUES (?, ?, ?, ?)",
                                      [isin, other, cand["first_seen"], "same issuer, earlier ISIN"])
                remap[isin] = other
                break
            if cand["last_seen"] and day > cand["last_seen"]:
                rekey_isin(other, isin, day, "same issuer, new ISIN after face-value change")
                break
    if remap:
        bars = bars.assign(isin=bars["isin"].map(lambda x: remap.get(x, x)))
        bars = bars.drop_duplicates(["isin", "exchange", "date"], keep="first")
    return bars


def register_securities(meta: pd.DataFrame, exchange: str, day: date, source: str) -> int:
    """Make sure every traded ISIN exists in the master; refresh symbol codes and seen dates."""
    if meta is None or meta.empty:
        return 0
    cur = duck.cursor()
    m = meta.copy()
    m["instrument"] = [nse_mod.instrument_for(i, s) for i, s in zip(m["isin"], m["series"], strict=True)]
    for col in ("name", "code"):
        if col not in m.columns:
            m[col] = None
    cur.register("stg_meta", m)
    now = duck.now()
    if exchange == "NSE":
        cur.execute(
            "INSERT INTO securities (isin, nse_symbol, name, series, instrument, status, first_seen, last_seen, source, retrieved_at) "
            "SELECT isin, symbol, name, series, instrument, 'active', ?, ?, ?, ? FROM stg_meta "
            "ON CONFLICT DO UPDATE SET nse_symbol = CASE WHEN excluded.last_seen >= COALESCE(securities.last_seen, DATE '1900-01-01') "
            "THEN excluded.nse_symbol ELSE COALESCE(securities.nse_symbol, excluded.nse_symbol) END, "
            "series = CASE WHEN excluded.last_seen >= COALESCE(securities.last_seen, DATE '1900-01-01') THEN excluded.series ELSE securities.series END, "
            "name = COALESCE(securities.name, excluded.name), "
            "first_seen = least(COALESCE(securities.first_seen, excluded.first_seen), excluded.first_seen), "
            "last_seen = greatest(COALESCE(securities.last_seen, excluded.last_seen), excluded.last_seen)",
            [day, day, source, now],
        )
    else:
        cur.execute(
            "INSERT INTO securities (isin, bse_code, bse_symbol, name, series, instrument, status, first_seen, last_seen, source, retrieved_at) "
            "SELECT isin, code, symbol, name, NULL, instrument, 'active', ?, ?, ?, ? FROM stg_meta "
            "ON CONFLICT DO UPDATE SET bse_code = CASE WHEN excluded.last_seen >= COALESCE(securities.last_seen, DATE '1900-01-01') "
            "OR securities.bse_code IS NULL THEN excluded.bse_code ELSE securities.bse_code END, "
            "bse_symbol = CASE WHEN excluded.last_seen >= COALESCE(securities.last_seen, DATE '1900-01-01') "
            "OR securities.bse_symbol IS NULL THEN excluded.bse_symbol ELSE securities.bse_symbol END, "
            "name = COALESCE(securities.name, excluded.name), "
            "first_seen = least(COALESCE(securities.first_seen, excluded.first_seen), excluded.first_seen), "
            "last_seen = greatest(COALESCE(securities.last_seen, excluded.last_seen), excluded.last_seen)",
            [day, day, source, now],
        )
    cur.unregister("stg_meta")
    return len(m)


# ----------------------------------------------------------------------------- one NSE day

def load_nse_day(day: date, nse: NseArchive, network: bool = True, force: bool = False) -> dict:
    """Load bars (+delivery), market cap, corporate actions, board meetings and index closes."""
    key = day.isoformat()
    if not force and store.file_status("nse_day", key) == "loaded":
        return {"day": key, "status": "already loaded"}
    summary: dict = {"day": key, "status": "loaded"}
    total = UpsertResult()

    def path_for(kind: str):
        cached = {
            "primary": nse_mod.cache_path("udiff" if day >= nse_mod.udiff_start() else "legacy", day, ".zip"),
            "full": nse_mod.cache_path("full", day, ".csv"),
            "pr": nse_mod.cache_path("pr", day, ".zip"),
            "indices": nse_mod.cache_path("indices", day, ".csv"),
        }[kind]
        if cached.exists() and cached.stat().st_size > 0:
            return cached
        if not network:
            return None
        return {"primary": nse.primary_bhav_path, "full": nse.full_bhav_path, "pr": nse.pr_bundle_path,
                "indices": nse.index_close_path}[kind](day)

    primary_path = path_for("primary")
    if primary_path is None:
        kind = "udiff" if day >= nse_mod.udiff_start() else "legacy"
        marker = nse_mod.cache_path(kind, day, ".zip.404")
        if (network or marker.exists()) and (date.today() - day).days > 5:
            store.mark_file("nse_day", key, "missing", 0, "no bhavcopy published (holiday or weekend)")
        return {"day": key, "status": "missing"}

    data = primary_path.read_bytes()
    try:
        primary = nse_mod.parse_udiff(data) if day >= nse_mod.udiff_start() else nse_mod.parse_legacy_bhav(data)
    except Exception as exc:
        store.mark_file("nse_day", key, "error", 0, f"bhavcopy unreadable: {exc}")
        return {"day": key, "status": "error", "message": str(exc)}
    full = None
    if day >= FULL_BHAV_START:
        full_path = path_for("full")
        if full_path is not None:
            try:
                full = nse_mod.parse_bhav_full(full_path.read_bytes())
            except Exception as exc:
                summary.setdefault("warnings", []).append(f"delivery file unreadable: {exc}")
    bars, bad = nse_mod.normalise_nse_bars(primary, full)
    total.quarantined += store.quarantine_rows("price_bars", "nse_bhav", primary_path.name, bad,
                                               ["symbol", "series", "date"])
    names = bars.attrs.get("names")
    bars = resolve_isins(bars, day)
    if names is not None and not names.empty:
        amap = alias_map()
        names = names.assign(isin=names["isin"].map(lambda x: amap.get(x, x))).drop_duplicates("isin")
        names = names[names["isin"].isin(set(bars["isin"]))]
        register_securities(names, "NSE", day, "nse_bhav")
    source = "nse_udiff" if day >= nse_mod.udiff_start() else "nse_bhav_legacy"
    total += store.upsert_bars(bars, source + ("+delivery" if full is not None else ""))
    summary["bars"] = len(bars)
    symbol_to_isin = dict(zip(bars["symbol"], bars["isin"], strict=True))

    pr_path = path_for("pr")
    if pr_path is not None:
        try:
            bundle = nse_mod.parse_pr_bundle(pr_path.read_bytes())
        except Exception as exc:
            bundle = {}
            summary.setdefault("warnings", []).append(f"daily bundle unreadable: {exc}")
        if "mcap" in bundle:
            summary["mcap"] = _load_mcap(bundle["mcap"], symbol_to_isin, day)
        if "corporate_actions" in bundle:
            n, q = _load_actions(bundle["corporate_actions"], symbol_to_isin, pr_path.name)
            summary["actions"] = n
            total.quarantined += q
        if "board_meetings" in bundle:
            summary["board_meetings"] = _load_board_meetings(bundle["board_meetings"], symbol_to_isin, day)

    idx_path = path_for("indices")
    if idx_path is not None:
        try:
            summary["indices"] = _load_index_close(nse_mod.parse_index_close(idx_path.read_bytes()))
        except Exception as exc:
            summary.setdefault("warnings", []).append(f"index file unreadable: {exc}")

    store.mark_file("nse_day", key, "loaded", len(bars))
    summary["result"] = total.as_dict()
    return summary


def _load_mcap(mcap: pd.DataFrame, symbol_to_isin: dict, day: date) -> int:
    m = mcap[mcap["series"].isin(EQUITY_SERIES_FOR_ACTIONS)].copy()
    m["isin"] = m["symbol"].map(symbol_to_isin)
    m = m[m["isin"].notna() & m["shares"].notna() & (m["shares"] > 0)]
    m = m.sort_values("market_cap", ascending=False).drop_duplicates("isin")
    if m.empty:
        return 0
    m["date"] = pd.to_datetime(day)
    cur = duck.cursor()
    cur.register("stg_mcap", m)
    cur.execute(
        "INSERT INTO mcap_daily SELECT isin, CAST(date AS DATE), symbol, shares, face_value, close, market_cap, "
        "'nse_pr_mcap', ? FROM stg_mcap ON CONFLICT DO NOTHING", [duck.now()])
    cur.unregister("stg_mcap")
    return len(m)


def _symbol_lookup(symbols: set[str], symbol_to_isin: dict) -> dict:
    missing = [s for s in symbols if s not in symbol_to_isin]
    out = dict(symbol_to_isin)
    if missing:
        cur = duck.cursor()
        cur.register("stg_syms", pd.DataFrame({"symbol": missing}))
        for sym, isin in cur.execute(
            "SELECT h.symbol, arg_max(h.isin, h.last_date) FROM symbol_history h JOIN stg_syms s USING (symbol) "
            "WHERE h.exchange = 'NSE' GROUP BY h.symbol").fetchall():
            out[sym] = isin
        cur.unregister("stg_syms")
    return out


ACTION_COLUMNS = ("isin, ex_date, purpose_raw, symbol, exchange, series, record_date, action_type, ratio_num, ratio_den, "
                  "face_from, face_to, dividend_amount, factor, factor_basis, source, retrieved_at, status")


def _load_actions(actions: pd.DataFrame, symbol_to_isin: dict, file: str) -> tuple[int, int]:
    a = actions[actions["series"].isin(EQUITY_SERIES_FOR_ACTIONS)].copy()
    a = a[a["purpose_raw"].notna() & (a["purpose_raw"] != "")]
    if a.empty:
        return 0, 0
    lookup = _symbol_lookup(set(a["symbol"]), symbol_to_isin)
    a["isin"] = a["symbol"].map(lookup)
    a["ex_date"] = a["ex_date"].where(a["ex_date"].notna(), a["record_date"])
    bad = a[a["isin"].isna() | a["ex_date"].isna()].copy()
    bad["reason"] = bad.apply(lambda r: "symbol not in security master" if pd.isna(r["isin"]) else "no ex-date or record date", axis=1)
    # Unknown symbols in this file are overwhelmingly debt instruments; only keep real equity doubts.
    bad = bad[bad["purpose_raw"].str.contains("BONUS|SPL|DIV|RIGHT|CONSOL|CNSLD", case=False, na=False)]
    quarantined = store.quarantine_rows("corporate_actions", "nse_pr_bc", file, bad, ["symbol", "purpose_raw"])
    a = a[a["isin"].notna() & a["ex_date"].notna()].drop_duplicates(["isin", "ex_date", "purpose_raw"])
    rows = []
    now = duck.now()
    for r in a.to_dict("records"):
        p = parse_purpose(r["purpose_raw"])
        rows.append((r["isin"], r["ex_date"], r["purpose_raw"], r["symbol"], "NSE", r["series"],
                     r["record_date"] if not pd.isna(r["record_date"]) else None, p.action_type, p.ratio_num,
                     p.ratio_den, p.face_from, p.face_to, p.dividend_amount, p.factor,
                     "parsed" if p.factor else None, "nse_pr_bc", now, "reported"))
    if rows:
        # A row already stored keeps its values here; rebuild_adjustment_factors() re-reads every stored
        # text with the current parser and logs each change in corporate_action_revisions.
        duck.cursor().executemany(
            f"INSERT INTO corporate_actions ({ACTION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT DO NOTHING", rows)
    return len(rows), quarantined


def _load_board_meetings(bm: pd.DataFrame, symbol_to_isin: dict, day: date) -> int:
    if bm.empty:
        return 0
    b = bm.drop_duplicates(["symbol", "meeting_date", "purpose"]).copy()
    lookup = _symbol_lookup(set(b["symbol"]), symbol_to_isin)
    b["isin"] = b["symbol"].map(lookup)
    now = duck.now()
    rows = [(r["symbol"], r["isin"] if not pd.isna(r["isin"]) else None, r["meeting_date"], r["purpose"],
             "nse_pr_bm", day, now) for r in b.to_dict("records")]
    duck.cursor().executemany("INSERT INTO board_meetings VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", rows)
    return len(rows)


def _load_index_close(idx: pd.DataFrame) -> int:
    i = idx[idx["date"].notna() & idx["close"].notna() & (idx["close"] > 0)].copy()
    if i.empty:
        return 0
    i["index_name"] = i["index_name"].map(nse_mod.canonical_index_name)
    i = i.drop_duplicates(["index_name", "date"])
    i["date"] = pd.to_datetime(i["date"])
    cur = duck.cursor()
    cur.register("stg_idx", i)
    nn = lambda c: f"CASE WHEN isnan({c}) THEN NULL ELSE {c} END"  # noqa: E731
    cur.execute(
        f"INSERT INTO index_bars SELECT index_name, CAST(date AS DATE), {nn('open')}, {nn('high')}, {nn('low')}, close, "
        f"{nn('volume')}, {nn('turnover_cr')}, {nn('pe')}, {nn('pb')}, {nn('div_yield')}, 'nse_index_close', ?, 'reported' "
        f"FROM stg_idx ON CONFLICT DO NOTHING", [duck.now()])
    cur.unregister("stg_idx")
    return len(i)


# ----------------------------------------------------------------------------- one BSE day

def load_bse_day(day: date, bse: BseArchive, network: bool = True, force: bool = False) -> dict:
    key = day.isoformat()
    if day < BSE_UDIFF_START:
        return {"day": key, "status": "before BSE UDiFF"}
    if not force and store.file_status("bse_day", key) == "loaded":
        return {"day": key, "status": "already loaded"}
    cached = bse_mod.cache_path(day)
    if cached.exists() and nse_mod.looks_like_html(cached.read_bytes()[:400]):
        cached.unlink()             # an error page saved by an older build: not a bhavcopy
    path = cached if cached.exists() and cached.stat().st_size > 0 else (bse.bhav_path(day) if network else None)
    if path is None:
        if network and (date.today() - day).days > 5:
            store.mark_file("bse_day", key, "missing", 0, "no bhavcopy published")
        return {"day": key, "status": "missing"}
    try:
        bars, bad = bse_mod.normalise_bse_bars(path.read_bytes())
    except Exception as exc:
        store.mark_file("bse_day", key, "error", 0, f"bhavcopy unreadable: {exc}")
        return {"day": key, "status": "error", "message": str(exc)}
    total = UpsertResult()
    total.quarantined += store.quarantine_rows("price_bars", "bse_bhav", path.name, bad, ["symbol", "series", "date"])
    meta = bars.attrs.get("meta")
    bars = resolve_isins(bars, day)
    if meta is not None:
        amap = alias_map()
        meta = meta.assign(isin=meta["isin"].map(lambda x: amap.get(x, x))).drop_duplicates("isin")
        register_securities(meta[meta["isin"].isin(set(bars["isin"]))], "BSE", day, "bse_bhav")
    total += store.upsert_bars(bars, "bse_udiff")
    store.mark_file("bse_day", key, "loaded", len(bars))
    return {"day": key, "status": "loaded", "bars": len(bars), "result": total.as_dict()}


# ----------------------------------------------------------------------------- derived + master

PARSED_FIELDS = ("action_type", "ratio_num", "ratio_den", "face_from", "face_to", "dividend_amount", "factor", "factor_basis")
DERIVED_COVERED_NOTE = "not applied: an action listed by the exchange now accounts for this face-value change"
NON_EQUITY_NOTE = "not applied: a bonus of debentures or preference shares does not change the number of equity shares"


def _text(v) -> str | None:
    return None if v is None else str(v)


def _revise(cur, changes: list[tuple], reason: str, now) -> None:
    """changes: [(isin, ex_date, purpose_raw, {field: (old, new)})] -> update the rows and log every change."""
    log_rows = []
    for isin, ex_date, purpose, diff in changes:
        sets = ", ".join(f"{f} = ?" for f in diff)
        cur.execute(f"UPDATE corporate_actions SET {sets} WHERE isin = ? AND ex_date = ? AND purpose_raw = ?",
                    [v[1] for v in diff.values()] + [isin, ex_date, purpose])
        log_rows += [(isin, ex_date, purpose, f, _text(o), _text(n), reason, now) for f, (o, n) in diff.items()]
    if log_rows:
        cur.executemany("INSERT INTO corporate_action_revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", log_rows)


def _differs(a, b) -> bool:
    if a is None or b is None:
        return (a is None) != (b is None)
    if isinstance(a, float) or isinstance(b, float):
        return abs(float(a) - float(b)) > 1e-9 * max(1.0, abs(float(a)))
    return a != b


def _derived_text(d: dict) -> str:
    return f"FACE VALUE RS {d['face_from']:g} TO RS {d['face_to']:g} (DERIVED FROM NSE MARKET-CAP FILE)"


def reparse_actions() -> int:
    """Re-read every stored exchange purpose text with the current parser; log and apply what changed.
    Rows with a manual factor keep it."""
    cur = duck.cursor()
    stored = duck.rows(f"SELECT isin, ex_date, purpose_raw, {', '.join(PARSED_FIELDS)} FROM corporate_actions "
                       "WHERE source = 'nse_pr_bc'")
    changes = []
    for r in stored:
        p = parse_purpose(r["purpose_raw"])
        new = {"action_type": p.action_type, "ratio_num": p.ratio_num, "ratio_den": p.ratio_den,
               "face_from": p.face_from, "face_to": p.face_to, "dividend_amount": p.dividend_amount,
               "factor": p.factor, "factor_basis": "parsed" if p.factor else None}
        if r["factor_basis"] == "manual":
            new["factor"], new["factor_basis"] = r["factor"], "manual"
        diff = {f: (r[f], new[f]) for f in PARSED_FIELDS if _differs(r[f], new[f])}
        if diff:
            changes.append((r["isin"], r["ex_date"], r["purpose_raw"], diff))
    if changes:
        cur.execute("BEGIN")
        _revise(cur, changes, "re-read with the corrected purpose-text parser", duck.now())
        cur.execute("COMMIT")
        log.info("corporate actions re-read: %d rows changed", len(changes))
    return len(changes)


def _closes_and_face_values(isins: list[str]) -> tuple[dict, dict, dict]:
    """Unadjusted closes (NSE where it trades there, else BSE), the market-cap file's face values (the days
    around each change) and its symbol on those days."""
    cur = duck.cursor()
    cur.register("stg_adj_isins", pd.DataFrame({"isin": isins}))
    closes: dict[str, list] = {}
    symbols: dict[tuple, str] = {}
    for isin, d, close in cur.execute(
            """SELECT p.isin, p.date, p.close FROM price_bars p JOIN stg_adj_isins USING (isin)
               WHERE p.close > 0 AND (p.exchange = 'NSE' OR (p.exchange = 'BSE' AND p.isin NOT IN
                     (SELECT DISTINCT isin FROM price_bars WHERE exchange = 'NSE')))
               ORDER BY p.isin, p.date""").fetchall():
        closes.setdefault(isin, []).append((d, close))
    fvs: dict[str, list] = {}
    for isin, d, fv, _sym in cur.execute(
            """SELECT isin, date, face_value, symbol FROM (
                   SELECT isin, date, face_value, symbol, lag(face_value) OVER (PARTITION BY isin ORDER BY date) AS prev,
                          lead(face_value) OVER (PARTITION BY isin ORDER BY date) AS next
                   FROM mcap_daily WHERE face_value > 0)
               WHERE prev IS DISTINCT FROM face_value OR next IS DISTINCT FROM face_value
               ORDER BY isin, date""").fetchall():
        fvs.setdefault(isin, []).append((d, fv))
        symbols[(isin, d)] = _sym
    cur.unregister("stg_adj_isins")
    return closes, fvs, symbols


def rebuild_adjustment_factors() -> int:
    """Decide which splits, bonuses and consolidations adjust prices and from which session (decision 59),
    then recompute the cumulative factors. Changes to stored rows are logged in corporate_action_revisions."""
    reparse_actions()
    cur = duck.cursor()
    rows = duck.rows(
        "SELECT isin, ex_date, purpose_raw, action_type, ratio_num, ratio_den, face_from, face_to, factor, factor_basis, "
        "adj_ex_date, adj_note FROM corporate_actions WHERE action_type IN ('split', 'bonus', 'consolidation', "
        "'bonus_non_equity') ORDER BY isin, ex_date")
    by_isin: dict[str, list[dict]] = {}
    for r in rows:
        by_isin.setdefault(r["isin"], []).append(r)
    demergers: dict[str, list] = {}
    for r in duck.rows("SELECT isin, ex_date FROM corporate_actions WHERE action_type = 'demerger'"):
        demergers.setdefault(r["isin"], []).append(r["ex_date"])
    fv_isins = [r["isin"] for r in duck.rows(
        "SELECT isin FROM mcap_daily WHERE face_value > 0 GROUP BY isin HAVING count(DISTINCT face_value) > 1")]
    isins = sorted(set(by_isin) | set(fv_isins))
    closes, fvs, fv_symbols = _closes_and_face_values(isins)
    now = duck.now()
    changes, derived_rows, factor_rows = [], [], []
    for isin in isins:
        stored = by_isin.get(isin, [])
        # rows derived from face-value changes are re-derived on every rebuild, never treated as listed
        share_rows = [r for r in stored if r["action_type"] in SHARE_BASE_TYPES and r["factor_basis"] != "face_value_change"]
        res = resolve_share_base(
            [{"key": (r["ex_date"], r["purpose_raw"]), "ex_date": r["ex_date"], "components": components(r),
              "manual_factor": r["factor"] if r["factor_basis"] == "manual" else None} for r in share_rows],
            closes.get(isin, []), fvs.get(isin), demergers.get(isin))
        derived = {(d["ex_date"], _derived_text(d)): d for d in res.derived}
        for r in stored:
            if r["action_type"] == "bonus_non_equity":
                target = (None, NON_EQUITY_NOTE)
            elif r["factor_basis"] == "face_value_change":
                again = derived.pop((r["ex_date"], r["purpose_raw"]), None)
                target = (r["ex_date"], r["adj_note"] or again["note"]) if again else (None, DERIVED_COVERED_NOTE)
            else:
                dec = res.decisions[(r["ex_date"], r["purpose_raw"])]
                target = (dec.applied_on, dec.note)
            diff = {f: (old, new) for f, old, new in (("adj_ex_date", r["adj_ex_date"], target[0]),
                                                       ("adj_note", r["adj_note"], target[1])) if _differs(old, new)}
            if diff:
                changes.append((isin, r["ex_date"], r["purpose_raw"], diff))
        for (_, text), d in derived.items():                # derived now and not stored yet
            kind = "split" if d["factor"] < 1 else "consolidation"
            derived_rows.append((isin, d["ex_date"], text, fv_symbols.get((isin, d["seen_on"])), "NSE", None, None, kind, None, None, d["face_from"],
                                 d["face_to"], None, d["factor"], "face_value_change", "nse_pr_mcap", now, "estimated",
                                 d["ex_date"], d["note"]))
        for ex_date, factor, cum in cumulative_factors(res.factors):
            factor_rows.append((isin, ex_date, factor, cum))
    cur.execute("BEGIN")
    _revise(cur, changes, "adjustment checked against the closes", now)
    if derived_rows:
        cur.executemany(f"INSERT INTO corporate_actions ({ACTION_COLUMNS}, adj_ex_date, adj_note) VALUES "
                        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", derived_rows)
    cur.execute("DELETE FROM adjustment_factors")
    if factor_rows:
        cur.executemany("INSERT INTO adjustment_factors VALUES (?, ?, ?, ?)", factor_rows)
    cur.execute("COMMIT")
    log.info("adjustment factors: %d rows; %d corporate-action rows revised; %d derived from face-value changes",
             len(factor_rows), len(changes), len(derived_rows))
    return len(factor_rows)


FINANCIAL_PATTERNS = [
    ("insurance", r"\b(insurance|assurance)\b"),
    ("bank", r"\bbank\b"),
    ("nbfc", r"\b(finance|financial|finserv|fincorp|capital|credit|housing finance|leasing|microfin|holdings & investment)\b"),
]


def refresh_security_master(nse: NseArchive) -> dict:
    """NSE equity list + index constituent lists -> securities, index_members, classification."""
    cur = duck.cursor()
    now = duck.now()
    summary: dict = {}
    eq = nse.equity_list()
    amap = alias_map()
    eq["isin"] = eq["isin"].map(lambda x: amap.get(x, x))
    eq = eq[eq["isin"].notna()].drop_duplicates("isin")
    eq["instrument"] = [nse_mod.instrument_for(i, s) for i, s in zip(eq["isin"], eq["series"], strict=True)]
    eq["listing_date"] = pd.to_datetime(eq["listing_date"])
    cur.register("stg_eq", eq)
    cur.execute(
        "INSERT INTO securities (isin, nse_symbol, name, series, listing_date, face_value, instrument, status, source, retrieved_at) "
        "SELECT isin, nse_symbol, name, series, CAST(listing_date AS DATE), face_value, instrument, 'active', 'nse_equity_list', ? FROM stg_eq "
        "ON CONFLICT DO UPDATE SET nse_symbol = excluded.nse_symbol, name = excluded.name, series = excluded.series, "
        "listing_date = excluded.listing_date, face_value = excluded.face_value, retrieved_at = excluded.retrieved_at",
        [now])
    cur.unregister("stg_eq")
    summary["equity_list"] = len(eq)

    loaded_lists = 0
    missing_lists = []
    for index_name in nse_mod._ep()["index_lists"]:
        try:
            members = nse.index_list(index_name)
        except Exception as exc:
            members = None
            log.warning("index list %s: %s", index_name, exc)
        if members is None or members.empty:
            missing_lists.append(index_name)
            continue
        members["isin"] = members["isin"].map(lambda x: amap.get(x, x))
        members = members[members["isin"].notna()].drop_duplicates("isin")
        cur.register("stg_members", members)
        cur.execute("DELETE FROM index_members WHERE index_name = ?", [index_name])
        cur.execute(
            "INSERT INTO index_members SELECT ?, isin, symbol, company_name, industry, 'nse_index_list', ? FROM stg_members",
            [index_name, now])
        cur.unregister("stg_members")
        loaded_lists += 1
    summary["index_lists"] = loaded_lists
    summary["index_lists_missing"] = missing_lists

    # Industry: broadest list wins (Total Market covers 750 names); never overwrite a finer source.
    cur.execute(
        "UPDATE securities SET industry = m.industry, classification_source = 'NSE index list' FROM ("
        "  SELECT isin, arg_max(industry, CASE index_name WHEN 'Nifty Total Market' THEN 3 WHEN 'Nifty 500' THEN 2 ELSE 1 END) AS industry "
        "  FROM index_members WHERE industry IS NOT NULL GROUP BY isin) m "
        "WHERE securities.isin = m.isin AND (securities.classification_source IS NULL OR securities.classification_source = 'NSE index list')")
    classify_financials()
    mark_inactive()
    seed_brands()
    return summary


def classify_financials() -> None:
    """Flag banks, NBFCs and insurers: they use different statements and metrics."""
    cur = duck.cursor()
    cur.execute("UPDATE securities SET is_financial = FALSE, financial_kind = NULL WHERE instrument <> 'etf'")
    # Members of the bank indices are banks.
    cur.execute(
        "UPDATE securities SET is_financial = TRUE, financial_kind = 'bank' WHERE isin IN ("
        "SELECT isin FROM index_members WHERE index_name IN ('Nifty Bank', 'Nifty PSU Bank', 'Nifty Private Bank'))")
    # Yahoo's finer industry, when loaded.
    cur.execute(
        "UPDATE securities SET is_financial = TRUE, financial_kind = CASE "
        "WHEN lower(sub_industry) LIKE 'banks%' THEN 'bank' "
        "WHEN lower(sub_industry) LIKE 'insurance%' THEN 'insurance' "
        "WHEN lower(sub_industry) IN ('credit services', 'mortgage finance') THEN 'nbfc' END "
        "WHERE lower(sub_industry) LIKE 'banks%' OR lower(sub_industry) LIKE 'insurance%' "
        "OR lower(sub_industry) IN ('credit services', 'mortgage finance')")
    # The format a company files its results in is the best evidence there is.
    cur.execute(
        "UPDATE securities SET is_financial = TRUE, financial_kind = f.kind FROM ("
        "  SELECT isin, arg_max(format, filed_at) AS kind FROM result_filings "
        "  WHERE status = 'loaded' AND format IN ('bank', 'nbfc') AND filed_at IS NOT NULL GROUP BY isin) f "
        "WHERE securities.isin = f.isin")
    # Name-based fallback inside the Financial Services industry (or when no industry is known).
    for kind, pattern in FINANCIAL_PATTERNS:
        cur.execute(
            "UPDATE securities SET is_financial = TRUE, financial_kind = ? WHERE financial_kind IS NULL "
            "AND instrument IN ('equity', 'sme') AND regexp_matches(lower(name), ?) "
            "AND (industry = 'Financial Services' OR (industry IS NULL AND ? <> 'nbfc'))",
            [kind, pattern, kind])


def mark_inactive() -> None:
    cur = duck.cursor()
    latest = duck.scalar("SELECT max(date) FROM price_bars")
    if latest is None:
        return
    cur.execute(
        "UPDATE securities SET status = CASE WHEN last_seen IS NOT NULL AND last_seen < ? - INTERVAL 30 DAY "
        "THEN 'inactive' ELSE 'active' END WHERE last_seen IS NOT NULL", [latest])


def seed_brands() -> None:
    """First run only: a small editable brand -> company list for search (Dove -> Hindustan Unilever)."""
    if sqlite.get_setting("brands_seeded"):
        return
    symbols = {r["nse_symbol"]: r["isin"] for r in duck.rows("SELECT nse_symbol, isin FROM securities WHERE nse_symbol IS NOT NULL")}
    for brand, symbol in sqlite.DEFAULT_BRANDS.items():
        if symbol and symbol in symbols:
            sqlite.execute("INSERT OR IGNORE INTO brands (brand, isin) VALUES (?, ?)", (brand, symbols[symbol]))
    sqlite.set_setting("brands_seeded", True)
