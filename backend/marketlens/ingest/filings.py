"""Load exchange filings into the database: results (XBRL), shareholding, pledge, announcements.

Two stages as everywhere else: files are downloaded once into the raw cache, then parsed
and loaded from it, so a parser fix can be replayed without the network. Every stored fact
carries the exchange's broadcast time as its `filed_at` (point-in-time), the file it came
from, and status `reported`. A filing that cannot be trusted is quarantined with the reason.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta

import pandas as pd

from ..calc.periods import fiscal_quarter, fiscal_year
from ..db import duck
from ..providers import xbrl
from ..providers.http import Blocked, FetchError
from ..providers.nse_filings import (
    OLD_RESULT_PARSER_VERSION,
    FilingRef,
    NseFilings,
    OldResultError,
    OldResultUnsupported,
    parse_old_result,
)
from . import store

log = logging.getLogger("marketlens.filings")

SOURCE_XBRL = "nse_xbrl"
SOURCE_VIEWER = "nse_results"
SOURCE_SHP = "nse_shp_xbrl"
SOURCE_SHP_LISTING = "nse_shp_listing"
BALANCE_TOLERANCE = 0.005            # a balance sheet whose two sides differ by more than 0.5% is not stored


# ----------------------------------------------------------------------------- results -> frames

HELD_FOR_EPS = "does not agree with the EPS"      # xbrl.py's words for a period left out because profit and EPS are far apart


def results_frames(filing: xbrl.ResultsFiling, isin: str, source_ref: str, filed_at: datetime | None,
                   source: str = SOURCE_XBRL) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """(facts, details, problems). Problems are reasons parts of the filing were left out."""
    facts: list[dict] = []
    details: list[dict] = []
    problems: list[str] = list(filing.problems)
    basis_note = "exchange" if filed_at is not None else None
    for p in filing.periods:
        items = dict(p.items)
        assets, liabilities = items.get("total_assets"), items.get("total_liabilities")
        if assets and liabilities and abs(assets - liabilities) > BALANCE_TOLERANCE * abs(assets):
            problems.append(f"balance sheet at {p.end} does not balance (assets {assets:.2f}, equity and liabilities {liabilities:.2f})")
            for key in [k for k in items if k in BALANCE_ITEMS]:
                del items[key]
        common = {"isin": isin, "basis": filing.basis, "period_type": p.period_type, "period_end": p.end, "months": p.months,
                  "source": source, "source_ref": source_ref, "filed_at": filed_at, "filed_at_basis": basis_note,
                  "status": "reported", "fiscal_year": fiscal_year(p.end), "fiscal_quarter": fiscal_quarter(p.end) if p.period_type == "Q" else None}
        for key, value in items.items():
            facts.append({**common, "line_item": key, "value": value, "unit": xbrl.unit_of(key),
                          "status": "adjusted" if key in p.worked_out else common["status"]})
        for dimension, member, value in p.details:
            details.append({k: v for k, v in common.items() if k not in ("fiscal_year", "fiscal_quarter")}
                           | {"dimension": dimension, "member": member, "value": value, "unit": "INR_CR"})
    return pd.DataFrame(facts), pd.DataFrame(details), problems


BALANCE_ITEMS = {"equity_capital", "reserves", "equity", "minority_interest", "borrowings", "other_liabilities", "payables",
                 "current_liabilities", "total_liabilities", "net_block", "cwip", "investments", "other_assets", "receivables",
                 "inventory", "cash", "current_assets", "total_assets", "deposits", "advances"}


def store_results_file(isin: str, symbol: str, file_name: str, data: bytes, filed_at: datetime | None,
                       listed_for_isin: bool = False) -> dict:
    """Parse one XBRL results file and store it. Raises XbrlError when the file is unusable.

    `listed_for_isin`: the exchange's own listing ties this file to this ISIN, so a different symbol
    inside the file is simply the company's earlier name (symbols change; ISINs identify)."""
    filing = xbrl.parse_results(data, file_name)
    if not listed_for_isin and filing.symbol and filing.symbol.strip().upper() not in (symbol.upper(), "NA", "NOTLISTED", ""):
        # Symbols do change; ISINs identify. Accept only when the file's ISIN (if given) is ours.
        if not filing.isin or filing.isin.strip().upper() != isin.upper():
            known = duck.scalar("SELECT count(*) FROM symbol_history WHERE isin = ? AND symbol = ?", [isin, filing.symbol.strip().upper()])
            if not known:
                raise xbrl.XbrlError(f"the file belongs to {filing.symbol}, not {symbol}")
    facts, details, problems = results_frames(filing, isin, file_name, filed_at)
    res = store.upsert_facts(facts)
    res += store.upsert_details(details)
    res.quarantined += report_problems(isin, symbol, file_name, problems)
    return {"kind": filing.kind, "basis": filing.basis, "periods": [(p.period_type, p.end.isoformat()) for p in filing.periods],
            "facts": len(facts), "details": len(details), "skipped": filing.skipped, "problems": problems, **res.as_dict()}


def report_problems(isin: str, symbol: str, file_name: str, problems: list[str]) -> int:
    for reason in problems:
        store.quarantine_one("fundamentals", SOURCE_XBRL, file_name, f"{isin}|{reason[:40]}", {"isin": isin, "symbol": symbol}, reason)
    return len(problems)


def _remember(isin: str, ref: FilingRef, status: str, message: str | None = None, fmt: str | None = None,
              facts: int | None = None, loaded: bool = False, version: int | None = None) -> None:
    now = duck.now()
    duck.cursor().execute(
        "INSERT INTO result_filings (isin, symbol, basis, period_type, period_start, period_end, seq, audited, format, filed_at, "
        "xbrl_file, listing, detail_params, status, message, parser_version, facts, retrieved_at, loaded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT DO UPDATE SET status = CASE WHEN excluded.status IN ('listed', 'no_xbrl') THEN result_filings.status ELSE excluded.status END, "
        "message = CASE WHEN excluded.status IN ('listed', 'no_xbrl') THEN result_filings.message ELSE excluded.message END, "
        "format = COALESCE(excluded.format, result_filings.format), facts = COALESCE(excluded.facts, result_filings.facts), "
        "parser_version = CASE WHEN excluded.status IN ('listed', 'no_xbrl') THEN result_filings.parser_version ELSE excluded.parser_version END, "
        "filed_at = COALESCE(excluded.filed_at, result_filings.filed_at), xbrl_file = COALESCE(excluded.xbrl_file, result_filings.xbrl_file), "
        "audited = COALESCE(excluded.audited, result_filings.audited), retrieved_at = excluded.retrieved_at, "
        "loaded_at = COALESCE(excluded.loaded_at, result_filings.loaded_at)",
        [isin, ref.symbol, ref.basis, ref.period_type, ref.period_start, ref.period_end, ref.seq, ref.audited,
         fmt or ref.format_hint, ref.filed_at, ref.xbrl_file, ref.listing, json.dumps(ref.detail) if ref.detail else None,
         status, message[:500] if message else None, version or xbrl.PARSER_VERSION, facts, now, now if loaded else None])


def load_company_results(isin: str, symbol: str, api: NseFilings | None = None, years: float | None = None,
                         bases: tuple[str, ...] = ("C", "S"), include_old: bool = True, old_years: int = 8,
                         network: bool = True, force: bool = False, state=None,
                         annual_bases: tuple[str, ...] = ()) -> dict:
    """Listings -> XBRL files -> facts, for one company. `years` limits how far back quarterly files go
    (annual filings are always taken: they carry the balance sheet, cash flow and segments).
    `annual_bases` are further bases of which only the year-end filings are taken."""
    api = api or NseFilings()
    stats: dict = {"files": 0, "loaded": 0, "already": 0, "rejected": 0, "missing": 0, "new": 0, "changed": 0,
                   "quarantined": 0, "old_years": 0, "errors": 0}
    refs: list[FilingRef] = []
    if network:
        refs += api.results(symbol, "Quarterly") + api.results(symbol, "Annual") + api.integrated(symbol)
        for ref in refs:
            _remember(isin, ref, "listed" if ref.xbrl_file else "no_xbrl")
    else:
        refs = _refs_from_db(isin)
    refs = [r for r in refs if r.basis in bases or r.basis in annual_bases]
    cutoff = date.today() - timedelta(days=int(years * 365.25)) if years else None
    annual_files = {r.xbrl_file for r in refs if r.period_type == "A" and r.xbrl_file}
    # The month the company's financial year ends in (March for most; December for some multinationals).
    year_end_months = {r.period_end.month for r in refs if r.period_type == "A"} or {3}
    wanted: dict[str, FilingRef] = {}
    for ref in sorted(refs, key=lambda r: (r.filed_at or datetime.min, r.period_type == "A")):
        if not ref.xbrl_file:
            continue
        year_end = ref.xbrl_file in annual_files or ref.period_end.month in year_end_months
        if ref.basis not in bases and not year_end:
            continue
        if cutoff and ref.period_end < cutoff and not year_end:
            continue
        wanted[ref.xbrl_file] = wanted.get(ref.xbrl_file) or ref
    done = {r["xbrl_file"] for r in duck.rows(
        "SELECT DISTINCT xbrl_file FROM result_filings WHERE isin = ? AND status IN ('loaded', 'rejected', 'unsupported') AND parser_version >= ?",
        [isin, xbrl.STILL_GOOD])} if not force else set()
    stats["files"] = len(wanted)
    old_isins = {r["old_isin"] for r in duck.rows("SELECT old_isin FROM isin_aliases WHERE isin = ?", [isin])}
    for i, (file_name, ref) in enumerate(wanted.items()):
        if state is not None:
            if state.cancel.is_set():
                break
            state.progress = f"{symbol}: filing {i + 1} of {len(wanted)}"
        if file_name in done:
            stats["already"] += 1
            continue
        try:
            path = api.xbrl_path(file_name) if network else _cached_xbrl(api, file_name)
            if path is None:
                stats["missing"] += 1
                _remember(isin, ref, "error", "the XBRL file is not on the archive host")
                continue
            out = store_results_file(isin, symbol, file_name, path.read_bytes(), ref.filed_at,
                                     listed_for_isin=ref.isin is not None and (ref.isin == isin or ref.isin in old_isins))
        except xbrl.XbrlUnsupported as exc:
            stats["unsupported"] = stats.get("unsupported", 0) + 1
            _mark_file(isin, file_name, "unsupported", str(exc))
            continue
        except xbrl.XbrlError as exc:
            stats["rejected"] += 1
            stats["quarantined"] += 1
            store.quarantine_one("fundamentals", SOURCE_XBRL, file_name, f"{isin}|{file_name}",
                                 {"isin": isin, "symbol": symbol, "period_end": ref.period_end, "basis": ref.basis}, str(exc))
            _mark_file(isin, file_name, "rejected", str(exc))
            continue
        except (Blocked, FetchError):
            raise
        except Exception as exc:                      # one bad file must not stop the company
            stats["errors"] += 1
            log.exception("results file %s failed", file_name)
            _mark_file(isin, file_name, "error", f"{type(exc).__name__}: {exc}")
            continue
        stats["loaded"] += 1
        for k in ("new", "changed", "quarantined"):
            stats[k] += out[k]
        _mark_file(isin, file_name, "loaded", "; ".join(out["skipped"] + out["problems"]) or None, out["kind"], out["facts"])
    if include_old and network and not (state is not None and state.cancel.is_set()):
        stats["old_years"] = _load_old_annuals(isin, symbol, api, refs, old_years, stats)
    return stats


def _mark_file(isin: str, file_name: str, status: str, message: str | None, fmt: str | None = None, facts: int | None = None) -> None:
    duck.cursor().execute(
        "UPDATE result_filings SET status = ?, message = ?, format = COALESCE(?, format), facts = COALESCE(?, facts), "
        "parser_version = ?, loaded_at = ? WHERE isin = ? AND xbrl_file = ?",
        [status, message[:500] if message else None, fmt, facts, xbrl.PARSER_VERSION, duck.now(), isin, file_name])


def mark_read(isin: str, file_name: str, loaded: str | None = None) -> None:
    """The current reader has been over a file read before. `loaded`: it gave figures now; the note to keep with it."""
    if loaded is not None:
        _mark_file(isin, file_name, "loaded", loaded)
    else:
        duck.cursor().execute("UPDATE result_filings SET parser_version = ? WHERE isin = ? AND xbrl_file = ?", [xbrl.PARSER_VERSION, isin, file_name])


def _cached_xbrl(api: NseFilings, file_name: str):
    path = api._dir("xbrl") / file_name.split("_", 1)[0].lower() / file_name
    return path if path.exists() and path.stat().st_size > 0 else None


def _refs_from_db(isin: str) -> list[FilingRef]:
    return [FilingRef(symbol=r["symbol"], isin=isin, basis=r["basis"], period_type=r["period_type"], period_start=r["period_start"],
                      period_end=r["period_end"], seq=r["seq"], audited=r["audited"], filed_at=r["filed_at"], xbrl_file=r["xbrl_file"],
                      listing=r["listing"], format_hint=r["format"], detail=json.loads(r["detail_params"]) if r["detail_params"] else {})
            for r in duck.rows("SELECT * FROM result_filings WHERE isin = ?", [isin])]


def _load_old_annuals(isin: str, symbol: str, api: NseFilings, refs: list[FilingRef], max_years: int, stats: dict) -> int:
    """Annual P&L for years filed before XBRL, from the exchange's results viewer (one small request a year)."""
    have = {(r["basis"], r["period_end"]) for r in duck.rows(
        "SELECT DISTINCT basis, period_end FROM fundamentals WHERE isin = ? AND period_type = 'A' AND source = ?",
        [isin, SOURCE_XBRL])}
    # A year read by an earlier version of the viewer reader is read again once (from the raw cache): years it
    # could not read may now be readable, and every year then follows the same rules (changes are revision-logged).
    tried = {(r["basis"], r["period_end"]) for r in duck.rows(
        "SELECT basis, period_end FROM result_filings WHERE isin = ? AND period_type = 'A' AND xbrl_file IS NULL "
        "AND status IN ('loaded', 'rejected', 'unsupported') AND parser_version = ?", [isin, OLD_RESULT_PARSER_VERSION])}
    viewer = [r for r in refs if r.period_type == "A" and not r.xbrl_file and r.detail.get("params")]
    # The latest `max_years` pre-XBRL years per basis, counted over everything the exchange lists (so the
    # limit is a fixed total, not "that many more on every refresh"). A year can have more than one filing
    # (the original and a later restatement): they are applied oldest first, so the latest filing is the
    # one kept and the change is written to the revision log.
    keep: set[tuple[str, date]] = set()
    for basis in {r.basis for r in viewer}:
        ends = sorted({r.period_end for r in viewer if r.basis == basis}, reverse=True)[:max_years]
        keep.update((basis, d) for d in ends)
    olds = sorted((r for r in viewer if (r.basis, r.period_end) in keep
                   and (r.basis, r.period_end) not in have and (r.basis, r.period_end) not in tried),
                  key=lambda r: (r.period_end, r.filed_at or datetime.min, r.seq))
    loaded = 0
    for ref in olds:
        name = f"results-viewer:{ref.detail.get('seq')}"
        try:
            detail = api.result_detail(symbol, ref)
            if not detail or not (detail.get("resultsData2") or detail.get("resultsData")):
                _remember(isin, ref, "unsupported", "the exchange holds no figures for this filing", version=OLD_RESULT_PARSER_VERSION)
                continue
            items = parse_old_result(detail)
        except OldResultUnsupported as exc:
            _remember(isin, ref, "unsupported", str(exc), version=OLD_RESULT_PARSER_VERSION)
            continue
        except OldResultError as exc:
            store.quarantine_one("fundamentals", SOURCE_VIEWER, name, f"{isin}|{ref.basis}|{ref.period_end}",
                                 {"isin": isin, "symbol": symbol, "period_end": ref.period_end, "basis": ref.basis}, str(exc))
            _remember(isin, ref, "rejected", str(exc), version=OLD_RESULT_PARSER_VERSION)
            stats["quarantined"] += 1
            continue
        start = ref.period_start or date(ref.period_end.year - 1, ref.period_end.month, 1)
        months = xbrl.months_between(start, ref.period_end)
        if months != 12:
            _remember(isin, ref, "rejected", f"covers {months} months, not a full year", version=OLD_RESULT_PARSER_VERSION)
            continue
        rows = [{"isin": isin, "basis": ref.basis, "period_type": "A", "period_end": ref.period_end, "line_item": k, "value": v,
                 "unit": xbrl.unit_of(k), "months": 12, "source": SOURCE_VIEWER, "source_ref": name, "filed_at": ref.filed_at,
                 "filed_at_basis": "exchange" if ref.filed_at else None, "status": "reported",
                 "fiscal_year": fiscal_year(ref.period_end), "fiscal_quarter": None} for k, v in items.items()]
        res = store.upsert_facts(pd.DataFrame(rows))
        stats["new"] += res.new
        stats["changed"] += res.changed
        _remember(isin, ref, "loaded", None, facts=len(rows), loaded=True, version=OLD_RESULT_PARSER_VERSION)
        loaded += 1
    return loaded


def old_annuals_pending() -> int:
    """Pre-XBRL annual filings last read by an older version of the results-viewer reader."""
    return int(duck.scalar(
        "SELECT count(*) FROM result_filings WHERE xbrl_file IS NULL AND period_type = 'A' "
        "AND status IN ('loaded', 'rejected', 'unsupported') AND coalesce(parser_version, 0) <> ?", [OLD_RESULT_PARSER_VERSION]) or 0)


def reread_old_annuals(api: NseFilings | None = None, state=None, max_years: int = 8) -> dict:
    """Read again, with the current reader, every pre-XBRL annual filing an older reader handled (or could not
    handle). The filings' figures come from the raw cache (kept a year), so this needs the network only for a
    filing whose cached copy is gone. Changed figures go to the revision log; refused ones to quarantine."""
    api = api or NseFilings()
    companies = duck.rows(
        "SELECT isin, any_value(symbol) AS symbol FROM result_filings WHERE xbrl_file IS NULL AND period_type = 'A' "
        "AND status IN ('loaded', 'rejected', 'unsupported') AND coalesce(parser_version, 0) <> ? GROUP BY isin ORDER BY 2",
        [OLD_RESULT_PARSER_VERSION])
    stats: dict = {"companies": len(companies), "years_loaded": 0, "new": 0, "changed": 0, "quarantined": 0, "errors": 0}
    for i, c in enumerate(companies, 1):
        if state is not None:
            if state.cancel.is_set():
                break
            state.progress = f"{c['symbol']} ({i} of {len(companies)})"
        try:
            stats["years_loaded"] += _load_old_annuals(c["isin"], c["symbol"], api, _refs_from_db(c["isin"]), max_years, stats)
        except (Blocked, FetchError) as exc:
            stats["errors"] += 1
            log.warning("old results for %s: %s", c["symbol"], exc)
    return stats


# ----------------------------------------------------------------------------- shareholding and pledge

def store_shareholding_file(isin: str, file_name: str, data: bytes, filed_at: datetime | None,
                            expect_end: date | None = None) -> dict:
    filing = xbrl.parse_shareholding(data)
    if filing.isin and filing.isin.strip().upper() != isin.upper():
        alias = duck.scalar("SELECT count(*) FROM isin_aliases WHERE old_isin = ? AND isin = ?", [filing.isin.strip().upper(), isin])
        if not alias:
            raise xbrl.XbrlError(f"the file is for ISIN {filing.isin}, not {isin}")
    # The date inside the file is the authority (the listing sometimes shows the submission date of an
    # interim pattern filed after a bonus or merger); `expect_end` is kept only for the caller's records.
    _ = expect_end
    total = (filing.categories.get("total") or {}).get("pct")
    promoter = (filing.categories.get("promoter") or {}).get("pct") or 0.0
    public = (filing.categories.get("public") or {}).get("pct") or 0.0
    other = (filing.categories.get("non_promoter_non_public") or {}).get("pct") or 0.0
    if total is not None and abs(total - 100.0) > 0.5 or abs(promoter + public + other - 100.0) > 1.5:
        raise xbrl.XbrlError(f"shareholding does not add up to 100% (promoter {promoter:.2f} + public {public:.2f} + other {other:.2f})")
    rows = [{"isin": isin, "period_end": filing.as_of, "category": key, "source": SOURCE_SHP, "holders": v.get("holders"),
             "shares": v.get("shares"), "pct": v.get("pct"), "source_ref": file_name, "filed_at": filed_at}
            for key, v in filing.categories.items()]
    res = store.upsert_shareholding(rows)
    cur = duck.cursor()
    cur.execute("DELETE FROM named_holders WHERE isin = ? AND period_end = ?", [isin, filing.as_of])
    now = duck.now()
    named = [n for n in filing.named if n["group"] == "promoter" or (n["pct"] or 0) >= 1.0][:80]
    if named:
        cur.executemany("INSERT INTO named_holders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                        [[isin, filing.as_of, n["group"], n["name"], n["shares"], n["pct"], SOURCE_SHP, file_name, now] for n in named])
    if filing.pledged_shares is not None:
        p = filing.categories.get("promoter") or {}
        total_shares = (filing.categories.get("total") or {}).get("shares")
        cur.execute(
            "INSERT OR REPLACE INTO promoter_pledge (isin, as_of, source, promoter_pct, promoter_shares, total_shares, pledged_shares, "
            "pledged_pct_promoter, pledged_pct_total, broadcast_at, retrieved_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
            [isin, filing.as_of, SOURCE_SHP, p.get("pct"), p.get("shares"), total_shares, filing.pledged_shares,
             filing.pledged_pct_promoter,
             filing.pledged_shares / total_shares * 100 if total_shares else None, filed_at, now])
    return {"as_of": filing.as_of.isoformat(), "categories": len(rows), "named": len(named), **res.as_dict()}


def load_company_shareholding(isin: str, symbol: str, api: NseFilings | None = None, quarters: int = 12,
                              network: bool = True, state=None) -> dict:
    """Promoter/public % for every quarter the exchange lists, and the full category table for the latest `quarters`."""
    api = api or NseFilings()
    stats: dict = {"quarters_listed": 0, "detailed": 0, "already": 0, "rejected": 0, "new": 0, "changed": 0, "quarantined": 0}
    if not network:
        return stats
    listing = sorted(api.shareholding(symbol), key=lambda r: r["period_end"], reverse=True)
    stats["quarters_listed"] = len(listing)
    summary = []
    for r in listing:
        for category, key in (("promoter", "promoter_pct"), ("public", "public_pct")):
            if r[key] is not None:
                summary.append({"isin": isin, "period_end": r["period_end"], "category": category, "source": SOURCE_SHP_LISTING,
                                "pct": r[key], "filed_at": r["filed_at"], "source_ref": f"shareholding-listing:{r['record_id']}"})
    res = store.upsert_shareholding(summary)
    stats["new"] += res.new
    stats["changed"] += res.changed
    have = {r["source_ref"] for r in duck.rows(
        "SELECT DISTINCT source_ref FROM shareholding WHERE isin = ? AND source = ?", [isin, SOURCE_SHP])}
    bad = {r["file"] for r in duck.rows("SELECT DISTINCT file FROM quarantine WHERE dataset = 'shareholding' AND row_key LIKE ?", [isin + "|%"])}
    for i, r in enumerate(listing[:quarters]):
        if state is not None and state.cancel.is_set():
            break
        file_name = r["xbrl_file"]
        if not file_name:
            continue
        if file_name in have or file_name in bad:
            stats["already"] += 1
            continue
        if state is not None:
            state.progress = f"{symbol}: shareholding {i + 1} of {min(quarters, len(listing))}"
        path = api.xbrl_path(file_name)
        if path is None:
            continue
        try:
            out = store_shareholding_file(isin, file_name, path.read_bytes(), r["filed_at"], r["period_end"])
        except xbrl.XbrlError as exc:
            stats["rejected"] += 1
            stats["quarantined"] += 1
            store.quarantine_one("shareholding", SOURCE_SHP, file_name, f"{isin}|{r['period_end']}",
                                 {"isin": isin, "symbol": symbol, "period_end": r["period_end"]}, str(exc))
            continue
        stats["detailed"] += 1
        stats["new"] += out["new"]
        stats["changed"] += out["changed"]
    return stats


def load_company_pledge(isin: str, symbol: str, api: NseFilings | None = None) -> int:
    api = api or NseFilings()
    rows = api.pledge(symbol)
    cur = duck.cursor()
    now = duck.now()
    for r in rows:
        cur.execute(
            "INSERT OR REPLACE INTO promoter_pledge (isin, as_of, source, promoter_pct, promoter_shares, total_shares, pledged_shares, "
            "pledged_pct_promoter, pledged_pct_total, demat_pledged_shares, demat_pledged_pct, broadcast_at, retrieved_at, status) "
            "VALUES (?, ?, 'nse_pledge', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
            [isin, r["as_of"], r["promoter_pct"], r["promoter_shares"], r["total_shares"], r["pledged_shares"],
             r["pledged_pct_promoter"], r["pledged_pct_total"], r["demat_pledged_shares"], r["demat_pledged_pct"],
             r["broadcast_at"], now])
    return len(rows)


# ----------------------------------------------------------------------------- announcements and ratings

def store_announcements(rows: list[dict], isin_for_symbol: dict[str, str] | None = None) -> int:
    """Insert announcements not seen before (they are immutable once broadcast). Returns how many were new."""
    if not rows:
        return 0
    cur = duck.cursor()
    now = duck.now()
    lookup = isin_for_symbol
    if lookup is None:
        lookup = {r["nse_symbol"]: r["isin"] for r in duck.rows("SELECT nse_symbol, isin FROM securities WHERE nse_symbol IS NOT NULL")}
    aliases = {r["old_isin"]: r["isin"] for r in duck.rows("SELECT old_isin, isin FROM isin_aliases")}
    before = duck.scalar("SELECT count(*) FROM announcements") or 0
    payload = []
    for r in rows:
        isin = lookup.get(r["symbol"]) or aliases.get(r.get("isin") or "", r.get("isin"))
        payload.append([r["id"], isin, r["symbol"], r.get("company"), r.get("subject"), r.get("text"), r.get("category"),
                        r["broadcast_at"], r.get("attachment_url"), "nse", now])
    cur.executemany("INSERT INTO announcements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", payload)
    return (duck.scalar("SELECT count(*) FROM announcements") or 0) - before


def load_company_announcements(isin: str, symbol: str, api: NseFilings | None = None, days: int = 730) -> int:
    api = api or NseFilings()
    end = date.today()
    return store_announcements(api.announcements(symbol, end - timedelta(days=days), end), {symbol: isin})


def load_announcement_feed(api: NseFilings | None = None, days: int = 3, state=None) -> dict:
    """Market-wide announcements for the last `days` days (one request a day; older days come from the cache)."""
    api = api or NseFilings()
    stats = {"days": 0, "new": 0}
    for back in range(days):
        if state is not None and state.cancel.is_set():
            break
        day = date.today() - timedelta(days=back)
        if state is not None:
            state.progress = f"announcements {day.isoformat()}"
        stats["new"] += store_announcements(api.announcements_for_day(day))
        stats["days"] += 1
    return stats


def load_credit_ratings(api: NseFilings | None = None) -> int:
    api = api or NseFilings()
    rows = api.credit_ratings()
    if not rows:
        return 0
    cur = duck.cursor()
    now = duck.now()
    lookup = {r["nse_symbol"]: r["isin"] for r in duck.rows("SELECT nse_symbol, isin FROM securities WHERE nse_symbol IS NOT NULL")}
    names = {r["name"].strip().lower(): r["isin"] for r in duck.rows("SELECT name, isin FROM securities WHERE name IS NOT NULL AND instrument IN ('equity', 'sme')")}
    before = duck.scalar("SELECT count(*) FROM credit_ratings") or 0
    payload = []
    for r in rows:
        # Ratings are filed against debt ISINs; the company is matched by symbol, else by its exact name.
        isin = lookup.get(r.get("symbol") or "") or names.get((r.get("company") or "").strip().lower())
        payload.append([r["id"], isin, r.get("symbol"), r.get("company"), r.get("agency"), r.get("rating"), r.get("action"),
                        r.get("outlook"), r.get("rated_on"), r.get("broadcast_at"), "nse", now])
    cur.executemany("INSERT INTO credit_ratings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", payload)
    return (duck.scalar("SELECT count(*) FROM credit_ratings") or 0) - before


# ----------------------------------------------------------------------------- one company, or many

def refresh_company(isin: str, symbol: str, api: NseFilings | None = None, depth: str = "full", state=None) -> dict:
    """Everything the exchange has filed for one company. depth 'full' takes both bases and 12 quarters
    of shareholding detail; 'bulk' takes the lighter set used when loading hundreds of companies."""
    api = api or NseFilings()
    full = depth == "full"
    out: dict = {}
    has_consolidated = None
    if not full:
        # In bulk, take consolidated statements when the company files them, else standalone.
        listing = api.results(symbol, "Annual") + api.integrated(symbol)
        has_consolidated = any(r.basis == "C" for r in listing)
    # Bulk: quarters for the main basis only, but the year-end filings of both. A company that began
    # consolidating recently has years of standalone history that must not be lost.
    out["results"] = load_company_results(
        isin, symbol, api, years=None if full else 3.25,
        bases=("C", "S") if full or has_consolidated is None else (("C",) if has_consolidated else ("S",)),
        annual_bases=() if full or not has_consolidated else ("S",),
        include_old=True, old_years=8 if full else 6, state=state)
    from . import annual_check

    out["results"]["quarantined"] += annual_check.recheck(isin)      # the new quarters may disprove a fallback source's years
    out["shareholding"] = load_company_shareholding(isin, symbol, api, quarters=12 if full else 2, state=state)
    try:
        out["pledge_rows"] = load_company_pledge(isin, symbol, api)
    except FetchError as exc:
        out["pledge_error"] = str(exc)
    if full:
        try:
            out["announcements_new"] = load_company_announcements(isin, symbol, api)
        except FetchError as exc:
            out["announcements_error"] = str(exc)
    store.mark_file("nse_filings", isin, "loaded", out["results"].get("loaded", 0))
    return out


def companies_with_new_results(days: int = 4) -> list[dict]:
    """Companies whose official filings we already hold and who have announced results since we last
    checked them: the ones worth re-reading after an end-of-day update."""
    return duck.rows(
        "SELECT a.isin, s.nse_symbol AS symbol, max(a.broadcast_at) AS announced FROM announcements a "
        "JOIN securities s USING (isin) "
        "LEFT JOIN ingest_files f ON f.source = 'nse_filings' AND f.key = a.isin AND f.status = 'loaded' "
        "WHERE a.category = 'results' AND a.broadcast_at >= ? AND s.nse_symbol IS NOT NULL "
        "AND a.isin IN (SELECT DISTINCT isin FROM result_filings WHERE status = 'loaded') "
        "GROUP BY a.isin, s.nse_symbol, f.loaded_at "
        "HAVING f.loaded_at IS NULL OR f.loaded_at + INTERVAL 330 MINUTE < max(a.broadcast_at) "     # loaded_at is UTC, broadcasts are IST
        "ORDER BY announced DESC", [duck.now() + timedelta(minutes=330) - timedelta(days=days)])


def refresh_recent_results(days: int = 4, limit: int = 40, state=None) -> dict:
    """Re-read the filings of companies that have just announced results (incremental: only those)."""
    api = NseFilings(listing_max_age=1800)
    todo = companies_with_new_results(days)[:limit]
    stats = {"companies": len(todo), "files_loaded": 0, "errors": 0}
    for c in todo:
        if state is not None:
            if state.cancel.is_set():
                break
            state.progress = f"new results: {c['symbol']}"
        try:
            out = refresh_company(c["isin"], c["symbol"], api, depth="bulk", state=state)
            stats["files_loaded"] += out["results"].get("loaded", 0)
        except Blocked:
            raise
        except Exception:
            stats["errors"] += 1
            log.exception("refresh after results failed for %s", c["symbol"])
    return stats


def run_universe(universe: str = "Nifty 500", limit: int | None = None, max_age_days: int = 7, state=None) -> dict:
    """Bulk load for an index (largest companies first). Resumable: a company checked within
    `max_age_days` is skipped, and files already parsed are never downloaded again."""
    from .yahoo_fundamentals import universe_symbols

    api = NseFilings()
    companies = universe_symbols(universe, limit)
    fresh = {r["key"] for r in duck.rows(
        "SELECT key FROM ingest_files WHERE source = 'nse_filings' AND status = 'loaded' AND loaded_at >= ?",
        [duck.now() - timedelta(days=max_age_days)])}
    stats: dict = {"companies": len(companies), "checked": 0, "skipped_fresh": 0, "files_loaded": 0, "new": 0, "changed": 0,
                   "quarantined": 0, "errors": 0}
    if state:
        state.total = len(companies)
    for i, c in enumerate(companies):
        if state:
            if state.cancel.is_set():
                break
            state.done = i
            state.progress = c["symbol"]
        if c["isin"] in fresh:
            stats["skipped_fresh"] += 1
            continue
        try:
            out = refresh_company(c["isin"], c["symbol"], api, depth="bulk", state=state)
        except Blocked as exc:
            stats["blocked"] = f"The exchange refused access ({exc}); stopped. Nothing was worked around."
            break
        except FetchError as exc:
            stats["errors"] += 1
            log.warning("filings %s: %s", c["symbol"], exc)
            continue
        except Exception:
            stats["errors"] += 1
            log.exception("filings %s failed", c["symbol"])
            continue
        stats["checked"] += 1
        r = out["results"]
        stats["files_loaded"] += r.get("loaded", 0)
        stats["new"] += r.get("new", 0) + out["shareholding"].get("new", 0)
        stats["changed"] += r.get("changed", 0) + out["shareholding"].get("changed", 0)
        stats["quarantined"] += r.get("quarantined", 0) + out["shareholding"].get("quarantined", 0)
    if state:
        state.done = min(len(companies), state.done + 1)
    return stats
