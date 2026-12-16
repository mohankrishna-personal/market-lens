"""Portfolios: my trades and holdings, returns, the benchmark, Indian capital gains and diagnostics.

Prices are the exchange's end-of-day closes (NSE, else BSE); mutual funds use AMFI's NAVs. Splits, bonuses
and dividends come from the exchange's corporate-action records (decision 75). Every figure that cannot be
computed is None with the reason; nothing is filled in.
"""
from __future__ import annotations

import io
import json
import logging
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pandas as pd

from .. import config
from ..calc import portfolio as P
from ..db import duck, sqlite
from . import mf_nav

log = logging.getLogger("marketlens.portfolio")
D = Decimal
ZERO = Decimal(0)
KINDS = ("buy", "sell", "opening", "bonus", "split", "dividend")
ASSETS = ("equity", "equity_fund", "other_fund")
BENCHMARKS = ["Nifty 50", "Nifty 500", "Nifty 100", "Nifty 200", "NIFTY Midcap 100", "NIFTY Smallcap 100"]
ASSET_LABELS = {"equity": "Shares / equity ETF", "equity_fund": "Equity mutual fund", "other_fund": "Other fund or ETF"}


class NotFound(LookupError):
    pass


def today_ist() -> date:
    return datetime.now(config.IST).date()


# ============================================================================ portfolios (CRUD)

def _pf_row(r: dict) -> dict:
    return {**r, "auto_actions": bool(r["auto_actions"])}


def list_portfolios() -> list[dict]:
    rows = sqlite.query(
        "SELECT p.*, (SELECT count(*) FROM portfolio_txns t WHERE t.portfolio_id = p.id) AS txns, "
        "(SELECT count(DISTINCT isin) FROM portfolio_txns t WHERE t.portfolio_id = p.id) AS securities "
        "FROM portfolios p ORDER BY p.position, p.id")
    return [_pf_row(r) for r in rows]


def get(pid: int) -> dict:
    rows = sqlite.query("SELECT * FROM portfolios WHERE id = ?", (pid,))
    if not rows:
        raise NotFound("No such portfolio.")
    return _pf_row(rows[0])


def _check_benchmark(b: str | None) -> str:
    b = b or "Nifty 50"
    if b not in BENCHMARKS:
        raise ValueError(f"Choose a benchmark from: {', '.join(BENCHMARKS)}.")
    return b


def create(name: str, description: str | None = None, benchmark: str | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("Give the portfolio a name.")
    if sqlite.query("SELECT 1 FROM portfolios WHERE name = ?", (name,)):
        raise ValueError("A portfolio with this name already exists.")
    now = sqlite.utcnow()
    pos = sqlite.query("SELECT COALESCE(max(position), -1) + 1 AS p FROM portfolios")[0]["p"]
    pid = sqlite.execute("INSERT INTO portfolios (name, description, benchmark, position, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (name, description, _check_benchmark(benchmark), pos, now, now))
    return get(pid)


def update(pid: int, body: dict) -> dict:
    get(pid)
    if "name" in body and body["name"] is not None:
        name = str(body["name"]).strip()
        if not name:
            raise ValueError("Give the portfolio a name.")
        if sqlite.query("SELECT 1 FROM portfolios WHERE name = ? AND id <> ?", (name, pid)):
            raise ValueError("A portfolio with this name already exists.")
        sqlite.execute("UPDATE portfolios SET name = ? WHERE id = ?", (name, pid))
    if "description" in body:
        sqlite.execute("UPDATE portfolios SET description = ? WHERE id = ?", (body["description"], pid))
    if body.get("benchmark") is not None:
        sqlite.execute("UPDATE portfolios SET benchmark = ? WHERE id = ?", (_check_benchmark(body["benchmark"]), pid))
    if body.get("auto_actions") is not None:
        sqlite.execute("UPDATE portfolios SET auto_actions = ? WHERE id = ?", (1 if body["auto_actions"] else 0, pid))
    sqlite.execute("UPDATE portfolios SET updated_at = ? WHERE id = ?", (sqlite.utcnow(), pid))
    return get(pid)


def delete(pid: int) -> None:
    get(pid)
    sqlite.execute("DELETE FROM portfolios WHERE id = ?", (pid,))


# ============================================================================ transactions

TXN_FIELDS = ("isin", "asset", "kind", "trade_date", "trade_time", "quantity", "price", "charges", "stt", "exchange", "broker",
              "note")


def _names(isins: list[str]) -> dict[str, dict]:
    if not isins:
        return {}
    out = {r["isin"]: r for r in duck.rows(
        "SELECT isin, nse_symbol, bse_code, name, instrument, industry, sector, financial_kind FROM securities "
        "WHERE isin IN (SELECT unnest(?))", [isins])}
    funds = [i for i in isins if i not in out]
    for isin, r in mf_nav.latest(funds).items():
        out[isin] = {"isin": isin, "nse_symbol": None, "bse_code": None, "name": r["name"], "instrument": "mutual_fund"}
    return out


def transactions(pid: int) -> list[dict]:
    get(pid)
    rows = sqlite.query("SELECT * FROM portfolio_txns WHERE portfolio_id = ? ORDER BY trade_date DESC, id DESC", (pid,))
    names = _names(sorted({r["isin"] for r in rows}))
    for r in rows:
        n = names.get(r["isin"], {})
        r["name"] = n.get("name") or r["symbol_raw"]
        r["symbol"] = (r["name"] or r["isin"]) if n.get("instrument") == "mutual_fund" else (
            n.get("nse_symbol") or n.get("bse_code") or r["symbol_raw"] or r["isin"])
        r["asset_label"] = ASSET_LABELS.get(r["asset"], r["asset"])
    return rows


def _validate_txn(body: dict, existing: dict | None = None) -> dict:
    from ..ingest.portfolio_import import ISIN_RE, asset_of
    from .company import resolve_id

    t = {**(existing or {}), **{k: v for k, v in body.items() if k in TXN_FIELDS}}
    kind = t.get("kind")
    if kind not in KINDS:
        raise ValueError(f"Kind must be one of: {', '.join(KINDS)}.")
    ident = str(t.get("isin") or "").strip().upper()
    isin = resolve_id(ident) if ident else None
    if isin is None and ISIN_RE.fullmatch(ident) and ident.startswith("INF"):
        isin = ident                      # a mutual fund (not exchange-traded): valued with AMFI's NAV
    if isin is None:
        raise ValueError("Choose a company, ETF or fund (ISIN, NSE symbol or BSE code).")
    t["isin"] = isin
    if isin.startswith("INF") and not duck.scalar("SELECT count(*) FROM securities WHERE isin = ?", [isin]) \
            and not duck.scalar("SELECT count(*) FROM mf_nav WHERE isin = ?", [isin]):
        # A fund seen for the first time: fetch AMFI's NAVs now (polite, at most every six hours) for its value and category.
        mf_nav.refresh_latest({isin})
    if t.get("asset") not in ASSETS:
        t["asset"] = asset_of(isin)
    try:
        d = date.fromisoformat(str(t.get("trade_date"))[:10])
    except ValueError as exc:
        raise ValueError("The date must be a date (YYYY-MM-DD).") from exc
    if d > today_ist() + timedelta(days=1):
        raise ValueError("The date is in the future.")
    t["trade_date"] = d.isoformat()
    qty = P.dec(t.get("quantity"))
    price = P.dec(t.get("price"))
    charges = P.dec(t.get("charges")) or ZERO
    stt = P.dec(t.get("stt")) or ZERO
    if kind == "dividend":
        if price is None or price <= 0:
            raise ValueError("Enter the dividend amount received.")
        qty = qty if qty and qty > 0 else D(1)
    elif kind == "split":
        if qty is None or qty <= 0:
            raise ValueError("Enter the split ratio as new shares for each old share (2 for a 1:2 split).")
        price = None
    else:
        if qty is None or qty <= 0:
            raise ValueError("Enter a quantity above zero.")
        if kind in ("buy", "sell") and (price is None or price <= 0):
            raise ValueError("Enter the price per share.")
        if kind == "opening" and price is not None and price < 0:
            raise ValueError("The cost per share cannot be negative.")
        if kind == "bonus":
            price = ZERO
    if charges < 0 or stt < 0:
        raise ValueError("Charges cannot be negative.")
    if stt > charges:
        charges += stt
    t.update(quantity=P.plain(qty), price=None if price is None else P.plain(price),
             charges=P.plain(charges), stt=P.plain(stt))
    return t


def add_txn(pid: int, body: dict) -> dict:
    get(pid)
    t = _validate_txn(body)
    now = sqlite.utcnow()
    tid = sqlite.execute(
        "INSERT INTO portfolio_txns (portfolio_id, isin, asset, kind, trade_date, trade_time, quantity, price, charges, stt, "
        "exchange, broker, note, source, dedup_key, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?)",
        (pid, t["isin"], t["asset"], t["kind"], t["trade_date"], t.get("trade_time"), t["quantity"], t["price"], t["charges"],
         t["stt"], t.get("exchange"), t.get("broker"), t.get("note"), f"m|{uuid.uuid4().hex}", now, now))
    sqlite.execute("UPDATE portfolios SET updated_at = ? WHERE id = ?", (now, pid))
    return next(r for r in transactions(pid) if r["id"] == tid)


def update_txn(pid: int, tid: int, body: dict) -> dict:
    rows = sqlite.query("SELECT * FROM portfolio_txns WHERE id = ? AND portfolio_id = ?", (tid, pid))
    if not rows:
        raise NotFound("No such transaction.")
    old = rows[0]
    t = _validate_txn(body, {k: old[k] for k in TXN_FIELDS})
    now = sqlite.utcnow()
    c = sqlite.conn()
    c.execute("INSERT INTO portfolio_txn_revisions (txn_id, action, old_value, new_value, changed_at) VALUES (?, 'edit', ?, ?, ?)",
              (tid, json.dumps(old), json.dumps({k: t.get(k) for k in TXN_FIELDS}), now))
    c.execute("UPDATE portfolio_txns SET isin = ?, asset = ?, kind = ?, trade_date = ?, trade_time = ?, quantity = ?, price = ?, "
              "charges = ?, stt = ?, exchange = ?, broker = ?, note = ?, updated_at = ? WHERE id = ?",
              (t["isin"], t["asset"], t["kind"], t["trade_date"], t.get("trade_time"), t["quantity"], t["price"], t["charges"],
               t["stt"], t.get("exchange"), t.get("broker"), t.get("note"), now, tid))
    c.commit()
    return next(r for r in transactions(pid) if r["id"] == tid)


def delete_txns(pid: int, ids: list[int]) -> int:
    get(pid)
    now = sqlite.utcnow()
    c = sqlite.conn()
    n = 0
    for tid in ids:
        rows = sqlite.query("SELECT * FROM portfolio_txns WHERE id = ? AND portfolio_id = ?", (tid, pid))
        if not rows:
            continue
        c.execute("INSERT INTO portfolio_txn_revisions (txn_id, action, old_value, changed_at) VALUES (?, 'delete', ?, ?)",
                  (tid, json.dumps(rows[0]), now))
        c.execute("DELETE FROM portfolio_txns WHERE id = ?", (tid,))
        n += 1
    c.commit()
    return n


def imports(pid: int) -> list[dict]:
    get(pid)
    rows = sqlite.query("SELECT i.*, (SELECT count(*) FROM portfolio_txns t WHERE t.import_id = i.id) AS rows_present "
                        "FROM portfolio_imports i WHERE portfolio_id = ? ORDER BY id DESC", (pid,))
    for r in rows:
        r["mapping"] = json.loads(r["mapping"]) if r["mapping"] else None
    return rows


def import_rejects(pid: int, import_id: int) -> list[dict]:
    if not sqlite.query("SELECT 1 FROM portfolio_imports WHERE id = ? AND portfolio_id = ?", (import_id, pid)):
        raise NotFound("No such import.")
    rows = sqlite.query("SELECT * FROM portfolio_import_rejects WHERE import_id = ? ORDER BY row_no, id", (import_id,))
    for r in rows:
        r["raw"] = json.loads(r["raw"])
    return rows


def undo_import(pid: int, import_id: int) -> int:
    ids = [r["id"] for r in sqlite.query("SELECT id FROM portfolio_txns WHERE portfolio_id = ? AND import_id = ?", (pid, import_id))]
    n = delete_txns(pid, ids)
    sqlite.execute("DELETE FROM portfolio_imports WHERE id = ? AND portfolio_id = ?", (import_id, pid))
    return n


# ============================================================================ loading one portfolio

@dataclass
class Ctx:
    pf: dict
    txns: list[dict]
    trades: list[P.Trade]
    manual_divs: list[dict]
    actions: dict[str, list[P.Action]]
    dividend_records: dict[str, list[tuple[date, Decimal]]]
    fmv: dict[str, Decimal]
    info: dict[str, dict]
    prices: dict[str, dict]
    as_of: date | None
    ledger: P.Ledger
    notes: list[str] = field(default_factory=list)

    @property
    def isins(self) -> list[str]:
        return sorted({t.isin for t in self.trades} | {d["isin"] for d in self.manual_divs})

    def asset(self, isin: str) -> str:
        return next((t.asset for t in self.trades if t.isin == isin), "equity")


def _trade(r: dict) -> P.Trade:
    return P.Trade(r["id"], r["isin"], r["kind"], date.fromisoformat(r["trade_date"]), P.dec(r["quantity"]) or ZERO,
                   P.dec(r["price"]), P.dec(r["charges"]) or ZERO, P.dec(r["stt"]) or ZERO,
                   P.dec(r["quantity"]) if r["kind"] == "split" else None, r["asset"])


def _corporate_actions(isins: list[str], manual: list[P.Trade]) -> tuple[dict[str, list[P.Action]], list[str]]:
    out: dict[str, list[P.Action]] = defaultdict(list)
    notes: list[str] = []
    if not isins:
        return out, notes
    rows = duck.rows(
        "SELECT isin, ex_date, adj_ex_date, record_date, action_type, ratio_num, ratio_den, face_from, face_to, factor, purpose_raw "
        "FROM corporate_actions WHERE isin IN (SELECT unnest(?)) AND action_type IN ('split', 'consolidation', 'bonus') "
        "AND adj_ex_date IS NOT NULL ORDER BY adj_ex_date", [isins])
    for r in rows:
        ex = r["adj_ex_date"]
        if any(t.isin == r["isin"] and t.kind in ("split", "bonus") and abs((t.date - ex).days) <= 10 for t in manual):
            notes.append(f"{r['purpose_raw']} on {ex.isoformat()} is not applied automatically: you recorded it yourself.")
            continue
        ratio: Decimal | None = None
        if r["action_type"] in ("split", "consolidation"):
            if r["face_from"] and r["face_to"]:
                ratio = P.dec(r["face_from"]) / P.dec(r["face_to"])  # type: ignore[operator]
            elif r["factor"]:
                ratio = 1 / D(repr(r["factor"]))
        else:
            if r["ratio_num"] and r["ratio_den"]:
                ratio = P.dec(r["ratio_num"]) / P.dec(r["ratio_den"])  # type: ignore[operator]
            elif r["factor"]:
                ratio = 1 / D(repr(r["factor"])) - 1
        if not ratio or ratio <= 0:
            continue
        allot = r["record_date"] if r["action_type"] == "bonus" and r["record_date"] and r["record_date"] >= ex else ex
        out[r["isin"]].append(P.Action(r["isin"], "consolidation" if r["action_type"] == "consolidation" else r["action_type"],
                                       ex, allot, ratio, r["purpose_raw"] or ""))
    return out, notes


def _dividend_records(isins: list[str]) -> dict[str, list[tuple[date, Decimal]]]:
    out: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    if not isins:
        return out
    seen = set()
    for r in duck.rows("SELECT isin, ex_date, dividend_amount FROM corporate_actions WHERE isin IN (SELECT unnest(?)) "
                       "AND dividend_amount > 0 ORDER BY ex_date", [isins]):
        key = (r["isin"], r["ex_date"], r["dividend_amount"])
        if key in seen:
            continue
        seen.add(key)
        out[r["isin"]].append((r["ex_date"], D(repr(float(r["dividend_amount"])))))
    return out


def _fmv_2018(isins: list[str]) -> dict[str, Decimal]:
    """Highest price on 31 Jan 2018 (or the last day before it that the share traded), across NSE and BSE."""
    if not isins:
        return {}
    rows = duck.rows(
        """SELECT isin, max(high) AS high, date FROM price_bars
           WHERE isin IN (SELECT unnest(?)) AND date BETWEEN DATE '2018-01-01' AND DATE '2018-01-31' AND high > 0
           GROUP BY isin, date QUALIFY row_number() OVER (PARTITION BY isin ORDER BY date DESC) = 1""", [isins])
    return {r["isin"]: D(repr(float(r["high"]))) for r in rows}


def _prices(ctx_isins: list[str], funds: list[str]) -> dict[str, dict]:
    """Latest close (and the one before, on today's share base) per security: NSE, or BSE when NSE has no bar
    within 14 days of BSE's latest. Mutual funds: AMFI's latest two NAVs."""
    out: dict[str, dict] = {}
    equities = [i for i in ctx_isins if i not in funds]
    if equities:
        bars: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
        for r in duck.rows(
            """SELECT isin, exchange, date, close FROM (
                 SELECT isin, exchange, date, close,
                        row_number() OVER (PARTITION BY isin, exchange ORDER BY date DESC) AS rn
                 FROM price_bars_adj WHERE isin IN (SELECT unnest(?)) AND close > 0) WHERE rn <= 2
               ORDER BY isin, exchange, date DESC""", [equities]):
            bars[r["isin"]][r["exchange"]].append(r)
        for isin, ex in bars.items():
            nse, bse = ex.get("NSE"), ex.get("BSE")
            pick = nse if nse and (not bse or nse[0]["date"] >= bse[0]["date"] - timedelta(days=14)) else bse
            if not pick:
                continue
            out[isin] = {"price": D(repr(float(pick[0]["close"]))), "date": pick[0]["date"], "exchange": pick[0]["exchange"],
                         "prev": D(repr(float(pick[1]["close"]))) if len(pick) > 1 else None,
                         "source": f"{pick[0]['exchange']} close"}
    for isin, rows in mf_nav.history(funds, today_ist() - timedelta(days=20)).items():
        if rows:
            out[isin] = {"price": rows[-1][1], "date": rows[-1][0], "exchange": None,
                         "prev": rows[-2][1] if len(rows) > 1 else None, "source": "AMFI NAV"}
    return out


_nav_lock = threading.Lock()


def _refresh_navs_async(funds: list[str], need_2018: bool) -> None:
    """Fetch NAVs in the background so a page never waits on AMFI."""
    if not funds or not _nav_lock.acquire(blocking=False):
        return

    def run():
        try:
            mf_nav.refresh_latest(set(funds))
            if need_2018:
                mf_nav.ensure_on_date(set(funds), P.GRANDFATHER_DATE)
        except Exception:
            log.exception("NAV refresh failed")
        finally:
            _nav_lock.release()

    threading.Thread(target=run, daemon=True, name="nav-refresh").start()


def load(pid: int, refresh_navs: bool = True) -> Ctx:
    pf = get(pid)
    txns = sqlite.query("SELECT * FROM portfolio_txns WHERE portfolio_id = ? ORDER BY trade_date, id", (pid,))
    trades = [_trade(r) for r in txns if r["kind"] != "dividend"]
    manual_divs = [{"isin": r["isin"], "date": date.fromisoformat(r["trade_date"]), "amount": P.dec(r["price"]) or ZERO, "id": r["id"]}
                   for r in txns if r["kind"] == "dividend"]
    isins = sorted({r["isin"] for r in txns})
    info = _names(isins)
    funds = [i for i in isins if (info.get(i, {}).get("instrument") in (None, "mutual_fund")) and i.startswith("INF")]
    equities = [i for i in isins if i not in funds]
    early = {t.isin for t in trades if t.date <= P.GRANDFATHER_DATE}
    if refresh_navs and funds:
        _refresh_navs_async(funds, bool(early & set(funds)))
    actions, notes = (_corporate_actions(equities, [t for t in trades if t.kind in ("split", "bonus")])
                      if pf["auto_actions"] else ({}, []))
    fmv = _fmv_2018(sorted(early & set(equities)))
    if early & set(funds):
        for r in duck.rows("SELECT isin, nav FROM mf_nav WHERE date = ? AND isin IN (SELECT unnest(?))",
                           [P.GRANDFATHER_DATE, sorted(early & set(funds))]):
            fmv[r["isin"]] = D(str(r["nav"]))
    divs = _dividend_records(equities) if pf["auto_actions"] else {}
    prices = _prices(isins, funds)
    as_of = duck.scalar("SELECT max(date) FROM index_bars WHERE index_name = 'Nifty 50'")
    all_actions = [a for lst in actions.values() for a in lst]
    ledger = P.build_ledger(trades, all_actions, fmv)
    return Ctx(pf, txns, trades, manual_divs, dict(actions), dict(divs), fmv, info, prices, as_of, ledger, notes)


def dividends_of(ctx: Ctx, isin: str) -> list[dict]:
    """Dividends I recorded, plus those implied by the exchange's records where I recorded none near that date."""
    mine = [d for d in ctx.manual_divs if d["isin"] == isin]
    out = [{"date": d["date"], "amount": d["amount"], "status": "recorded", "per_share": None, "qty": None} for d in mine]
    trades = [t for t in ctx.trades if t.isin == isin]
    for est in P.estimated_dividends(trades, ctx.actions.get(isin, []), ctx.dividend_records.get(isin, [])):
        if any(est["date"] - timedelta(days=7) <= d["date"] <= est["date"] + timedelta(days=60) for d in mine):
            continue
        if ctx.as_of and est["date"] > ctx.as_of:
            continue
        out.append({**est, "status": "estimated"})
    return sorted(out, key=lambda x: x["date"])


# ============================================================================ holdings and returns

def _label(ctx: Ctx, isin: str) -> tuple[str, str]:
    """(short label, full name). A mutual fund (not exchange-traded) is labelled by its scheme name."""
    n = ctx.info.get(isin, {})
    raw = next((r["symbol_raw"] for r in ctx.txns if r["isin"] == isin and r["symbol_raw"]), None)
    name = n.get("name") or raw or isin
    if n.get("instrument") == "mutual_fund" or (isin.startswith("INF") and not n):
        return name, name
    return (n.get("nse_symbol") or n.get("bse_code") or raw or isin), name


def _flows(ctx: Ctx, isin: str) -> tuple[list[tuple[date, Decimal]], bool]:
    """Money in (negative) and out (positive) for one security, and whether every purchase price is known."""
    flows: list[tuple[date, Decimal]] = []
    known = True
    for t in ctx.trades:
        if t.isin != isin:
            continue
        if t.kind in ("buy", "opening"):
            if t.price is None:
                known = False
                continue
            flows.append((t.date, -(t.price * t.qty + t.charges)))
        elif t.kind == "sell" and t.price is not None:
            flows.append((t.date, t.price * t.qty - t.charges))
    for d in dividends_of(ctx, isin):
        flows.append((d["date"], d["amount"]))
    return flows, known


def summary(pid: int) -> dict:
    ctx = load(pid)
    return _summary(ctx)


def _summary(ctx: Ctx) -> dict:
    as_of = ctx.as_of or today_ist()
    today = today_ist()
    lots_by: dict[str, list[P.Lot]] = defaultdict(list)
    for lot in ctx.ledger.lots:
        lots_by[lot.isin].append(lot)
    matches_by: dict[str, list[P.Match]] = defaultdict(list)
    for m in ctx.ledger.matches:
        matches_by[m.isin].append(m)
    holdings: list[dict[str, Any]] = []
    closed: list[dict[str, Any]] = []
    all_flows: list[tuple[date, Decimal]] = []
    excluded: list[dict] = []
    tot: dict[str, Decimal] = defaultdict(lambda: ZERO)
    unknown_value = False
    for isin in ctx.isins:
        symbol, name = _label(ctx, isin)
        lots = lots_by.get(isin, [])
        qty = sum((lot.qty for lot in lots), ZERO)
        cost_known = all(lot.unit_cost is not None for lot in lots)
        invested = sum((lot.unit_cost * lot.qty for lot in lots if lot.unit_cost is not None), ZERO) if cost_known else None
        px = ctx.prices.get(isin)
        value = px["price"] * qty if (px and qty > 0) else (ZERO if qty == 0 else None)
        unreal = value - invested if (value is not None and invested is not None) else None
        realised_ms = [m for m in matches_by.get(isin, []) if m.gain is not None]
        realised = sum((m.gain for m in realised_ms if m.gain is not None), ZERO)
        divs = dividends_of(ctx, isin)
        div_total = sum((d["amount"] for d in divs), ZERO)
        flows, known = _flows(ctx, isin)
        price_ok = qty == 0 or px is not None
        if known and price_ok and not any(m.term == "unmatched" for m in matches_by.get(isin, [])):
            f = flows + ([(px["date"], value)] if qty > 0 and px and value is not None else [])
            x = P.xirr(f)
            all_flows += f
        else:
            x = None
            excluded.append({"isin": isin, "symbol": symbol,
                             "reason": "purchase price not recorded" if not known else "no current price" if not price_ok
                             else "sales without a recorded purchase"})
        long_qty = sum((lot.qty for lot in lots if P.is_long_term(lot.acquired, today, 24 if lot.asset == "other_fund" else 12)), ZERO)
        short_lots = [lot for lot in lots if not P.is_long_term(lot.acquired, today, 24 if lot.asset == "other_fund" else 12)]
        next_lt = min((P.add_months(lot.acquired, 24 if lot.asset == "other_fund" else 12) + timedelta(days=1)
                       for lot in short_lots), default=None)
        charges = sum((t.charges for t in ctx.trades if t.isin == isin), ZERO)
        total_pnl = (realised + (unreal if unreal is not None else ZERO) + div_total) if (unreal is not None or qty == 0) else None
        row: dict[str, Any] = {
            "isin": isin, "symbol": symbol, "name": name, "asset": ctx.asset(isin), "qty": qty,
            "avg_cost": (invested / qty) if (invested is not None and qty > 0) else None, "invested": invested,
            "price": px["price"] if px else None, "price_date": px["date"] if px else None,
            "price_source": px["source"] if px else None, "value": value if qty > 0 else None,
            "unrealised": unreal if qty > 0 else None,
            "unrealised_pct": (unreal / invested * 100) if (unreal is not None and invested and qty > 0) else None,
            "day_change": (px["price"] - px["prev"]) * qty if (px and px.get("prev") and qty > 0) else None,
            "day_change_pct": ((px["price"] / px["prev"] - 1) * 100) if (px and px.get("prev")) else None,
            "realised": realised if realised_ms else None, "dividends": div_total if divs else None,
            "dividends_estimated": any(d["status"] == "estimated" for d in divs), "total_pnl": total_pnl,
            "xirr": x, "qty_long_term": long_qty, "qty_short_term": qty - long_qty, "next_long_term": next_lt,
            "cost_unknown": not cost_known, "charges": charges,
            "reason": None if px or qty == 0 else "No end-of-day price or NAV is stored for this security.",
        }
        if qty > 0:
            holdings.append(row)
            if value is None:
                unknown_value = True
            else:
                tot["value"] += value
                if not cost_known:
                    tot["value_cost_unknown"] += value
            if invested is not None:
                tot["invested"] += invested
            if unreal is not None:
                tot["unrealised"] += unreal
            if row["day_change"] is not None:
                tot["day_change"] += row["day_change"]
                tot["prev_value"] += px["prev"] * qty  # type: ignore[index]
        else:
            last_sale = max((m.sell_date for m in matches_by.get(isin, [])), default=None)
            closed.append({**row, "last_sale": last_sale})
        tot["realised"] += realised
        tot["dividends"] += div_total
        tot["charges"] += charges
    total_value = tot["value"]
    for h in holdings:
        h["weight"] = (h["value"] / total_value * 100) if (h["value"] is not None and total_value > 0) else None
    total_pnl = tot["realised"] + tot["unrealised"] + tot["dividends"]
    for h in holdings + closed:
        h["contribution_pct"] = (h["total_pnl"] / total_pnl * 100) if (h["total_pnl"] is not None and total_pnl != 0) else None
    portfolio_xirr = P.xirr(all_flows) if all_flows else None
    first = min((t.date for t in ctx.trades), default=None)
    span = (as_of - first).days if first else 0
    perf = _value_series(ctx)
    bench = _benchmark(ctx, all_flows, holdings)
    totals = {
        "value": total_value if holdings else None, "invested": tot["invested"] if holdings else None,
        "unrealised": tot["unrealised"] if holdings else None,
        "unrealised_pct": (tot["unrealised"] / tot["invested"] * 100) if tot["invested"] > 0 else None,
        "realised": tot["realised"], "dividends": tot["dividends"], "charges": tot["charges"], "total_pnl": total_pnl,
        "day_change": tot["day_change"] if tot["prev_value"] > 0 else None,
        "day_change_pct": (tot["day_change"] / tot["prev_value"] * 100) if tot["prev_value"] > 0 else None,
        "xirr": portfolio_xirr,
        "xirr_note": ("Less than a year of history: an annual rate over a short span exaggerates both gains and losses."
                      if portfolio_xirr is not None and span < 365 else None),
        "twr_total": perf["twr"]["total"], "twr_cagr": perf["twr"]["annualised"],
        "twr_reason": None if perf["twr"]["annualised"] is not None else (
            "Needs at least a year of history." if perf["twr"]["total"] is not None else "No priced holdings yet."),
        "since": first, "holdings": len(holdings), "value_incomplete": unknown_value,
        "value_cost_unknown": tot["value_cost_unknown"] if tot["value_cost_unknown"] > 0 else None,
    }
    holdings.sort(key=lambda h: -float(h["value"] or 0))
    closed.sort(key=lambda h: h["last_sale"] or date.min, reverse=True)
    warnings = [{"text": w["text"], "isin": w["isin"]} for w in ctx.ledger.warnings]
    for isin in ctx.isins:
        for r in duck.rows("SELECT ex_date, action_type, purpose_raw FROM corporate_actions WHERE isin = ? "
                           "AND action_type IN ('demerger', 'rights') ORDER BY ex_date", [isin]) if not isin.startswith("INF") else []:
            if any(t.isin == isin and t.date < r["ex_date"] for t in ctx.trades) and \
                    any(lot.isin == isin and lot.acquired < r["ex_date"] for lot in ctx.ledger.lots):
                sym = _label(ctx, isin)[0]
                what = ("the cost must be split between the companies in the ratio the company announced; record the new "
                        "company's shares as an opening balance with their share of the cost" if r["action_type"] == "demerger"
                        else "if you took up the rights, record them as a purchase")
                warnings.append({"isin": isin, "text": f"{sym}: {r['purpose_raw']} (ex-date {r['ex_date'].isoformat()}): {what}."})
    return {
        "portfolio": ctx.pf, "as_of": as_of, "totals": totals, "holdings": holdings, "closed": closed,
        "benchmark": bench, "excluded_from_xirr": excluded, "warnings": warnings, "notes": ctx.notes,
        "corporate_actions": [{**e, "symbol": _label(ctx, e["isin"])[0]} for e in ctx.ledger.events],
        "sources": {
            "prices": "End-of-day closes from NSE (BSE when NSE has none); mutual funds at AMFI's latest NAV.",
            "dividends": "Recorded by you, or estimated from the exchange's corporate-action records (gross, before TDS: the "
                         "amount credited may differ) when you recorded none.",
            "actions": "Splits and bonuses from NSE's corporate-action records." if ctx.pf["auto_actions"]
                       else "Automatic splits, bonuses and dividends are switched off for this portfolio.",
        },
    }


def _sessions(start: date, end: date) -> list[date]:
    return [r["date"] for r in duck.rows("SELECT date FROM index_bars WHERE index_name = 'Nifty 50' AND date BETWEEN ? AND ? "
                                         "ORDER BY date", [start, end])]


def _closes(isins: list[str], start: date) -> dict[str, dict[date, Decimal]]:
    out: dict[str, dict[date, Decimal]] = defaultdict(dict)
    if not isins:
        return out
    for r in duck.rows(
        """SELECT isin, date, close FROM price_bars WHERE isin IN (SELECT unnest(?)) AND date >= ? AND close > 0
           QUALIFY row_number() OVER (PARTITION BY isin, date ORDER BY exchange = 'NSE' DESC) = 1""", [isins, start - timedelta(days=10)]):
        out[r["isin"]][r["date"]] = D(repr(float(r["close"])))
    return out


def _value_series(ctx: Ctx) -> dict:
    """Daily value, net money put in and the benchmark bought with the same money, plus the time-weighted return."""
    if not ctx.trades:
        return {"series": [], "twr": {"total": None, "annualised": None, "days": 0, "path": []}}
    start = min(t.date for t in ctx.trades)
    end = ctx.as_of or today_ist()
    days = _sessions(start, end)
    if not days:
        return {"series": [], "twr": {"total": None, "annualised": None, "days": 0, "path": []}}
    funds = [i for i in ctx.isins if ctx.prices.get(i, {}).get("source") == "AMFI NAV" or
             (i.startswith("INF") and ctx.info.get(i, {}).get("instrument") in (None, "mutual_fund"))]
    closes = _closes([i for i in ctx.isins if i not in funds], start)
    navs = mf_nav.history(funds, start)
    for i in funds:                           # NAVs seen on my own transactions fill the gaps between AMFI files
        known = dict(navs.get(i, []))
        for t in ctx.trades:
            if t.isin == i and t.price and t.kind in ("buy", "sell"):
                known.setdefault(t.date, t.price)
        closes[i] = dict(sorted(known.items()))

    def to_session(d: date) -> date | None:
        for s in days:
            if s >= d:
                return s
        return None

    put_in: dict[date, float] = defaultdict(float)
    paid: dict[date, float] = defaultdict(float)
    for t in ctx.trades:
        s = to_session(t.date)
        if s is None:
            continue
        if t.kind in ("buy", "opening"):
            px = t.price if t.price is not None else _last(closes.get(t.isin, {}), t.date)
            if px is not None:
                put_in[s] += float(px * t.qty + t.charges)
        elif t.kind == "sell" and t.price is not None:
            put_in[s] -= float(t.price * t.qty - t.charges)
    for isin in ctx.isins:
        for dv in dividends_of(ctx, isin):
            s = to_session(dv["date"])
            if s is not None:
                paid[s] += float(dv["amount"])
    value = [0.0] * len(days)
    for isin in ctx.isins:
        q = P.quantity_path([t for t in ctx.trades if t.isin == isin], ctx.actions.get(isin, []), days)
        c = closes.get(isin, {})
        keys = sorted(c)
        k = 0
        last: Decimal | None = None
        for j, d in enumerate(days):
            while k < len(keys) and keys[k] <= d:
                last = c[keys[k]]
                k += 1
            if q[j] > 0 and last is not None:
                value[j] += float(q[j] * last)
    bench_name = ctx.pf["benchmark"]
    idx = {r["date"]: float(r["close"]) for r in duck.rows(
        "SELECT date, close FROM index_bars WHERE index_name = ? AND date BETWEEN ? AND ?", [bench_name, start, end])}
    units = 0.0
    net = 0.0
    series = []
    tw_input = []
    for j, d in enumerate(days):
        net += put_in.get(d, 0.0)
        lvl = idx.get(d)
        if lvl:
            units += put_in.get(d, 0.0) / lvl
        tw_input.append((d, value[j], put_in.get(d, 0.0), paid.get(d, 0.0)))
        series.append({"date": d, "value": round(value[j], 2), "net_invested": round(net, 2),
                       "benchmark": round(units * lvl, 2) if lvl else None})
    twr = P.time_weighted(tw_input)
    return {"series": series, "twr": twr, "benchmark": bench_name}


def _last(c: dict[date, Decimal], d: date) -> Decimal | None:
    best = None
    for k in sorted(c):
        if k <= d:
            best = c[k]
        else:
            break
    return best


def _benchmark(ctx: Ctx, flows: list[tuple[date, Decimal]], holdings: list[dict]) -> dict:
    """The same money, on the same dates, in the benchmark index (a price index: its dividends are not included)."""
    name = ctx.pf["benchmark"]
    out: dict = {"name": name, "value": None, "xirr": None, "note": (
        f"{name} is a price index: the dividends its companies pay are not included (NSE's total-return series is not "
        "loaded), so the benchmark is understated by roughly its dividend yield, about 1 to 1.5% a year.")}
    if not flows:
        return out
    idx = duck.rows("SELECT date, close FROM index_bars WHERE index_name = ? ORDER BY date", [name])
    if not idx:
        out["reason"] = f"No {name} closes are stored."
        return out
    closes = [(r["date"], float(r["close"])) for r in idx]
    dates = [d for d, _ in closes]
    import bisect

    units = 0.0
    bflows: list[tuple[date, float]] = []
    trade_flows = _trade_flows(ctx)
    for d, amount in trade_flows:
        i = bisect.bisect_right(dates, d) - 1
        if i < 0:
            out["reason"] = f"{name} history starts on {dates[0].isoformat()}, after your first trade."
            return out
        units += -float(amount) / closes[i][1]
        bflows.append((d, float(amount)))
    last_d, last_c = closes[-1]
    out["value"] = units * last_c
    out["as_of"] = last_d
    if units < 0:
        out["reason"] = "Your sales took out more than the benchmark holding would have been worth: no comparison."
        out["value"] = None
        return out
    out["xirr"] = P.xirr(bflows + [(last_d, out["value"])])
    return out


def _trade_flows(ctx: Ctx) -> list[tuple[date, Decimal]]:
    """Purchases and sales of the securities included in the return (dividends and closing value excluded)."""
    out = []
    bad = set()
    for isin in ctx.isins:
        _, known = _flows(ctx, isin)
        if not known or (isin not in ctx.prices and any(lot.isin == isin for lot in ctx.ledger.lots)):
            bad.add(isin)
    for t in ctx.trades:
        if t.isin in bad or t.price is None:
            continue
        if t.kind in ("buy", "opening"):
            out.append((t.date, -(t.price * t.qty + t.charges)))
        elif t.kind == "sell":
            out.append((t.date, t.price * t.qty - t.charges))
    return sorted(out, key=lambda x: x[0])


def performance(pid: int) -> dict:
    ctx = load(pid)
    perf = _value_series(ctx)
    path = perf["twr"].pop("path", [])
    perf["unit_value"] = [{"date": d, "value": round(v * 100, 4)} for d, v in path]
    yearly = []
    by_year: dict[int, list[tuple[date, float]]] = defaultdict(list)
    for d, v in path:
        by_year[d.year].append((d, v))
    prev = None
    for y in sorted(by_year):
        end = by_year[y][-1][1]
        base = prev if prev is not None else by_year[y][0][1]
        yearly.append({"year": y, "return": end / base - 1 if base else None, "partial": prev is None or y == today_ist().year})
        prev = end
    perf["yearly"] = yearly
    return perf


# ============================================================================ capital gains

def tax(pid: int, rules: dict | None = None) -> dict:
    ctx = load(pid)
    rules = rules or tax_rules()
    today = today_ist()
    by_fy: dict[str, list[P.Match]] = defaultdict(list)
    for m in ctx.ledger.matches:
        by_fy[P.fy_of(m.sell_date)].append(m)
    years = []
    for fy in sorted(by_fy, reverse=True):
        ms = by_fy[fy]
        s = P.fy_tax(ms, rules, include_cess=True)
        s["fy"] = fy
        s["matches"] = [_match_row(ctx, m) for m in sorted(ms, key=lambda m: (m.sell_date, m.isin))]
        years.append(s)
    this_fy = P.fy_of(today)
    current = next((y for y in years if y["fy"] == this_fy), None)
    limit = D(str(P.rule_for(P.fy_bounds(this_fy)[1], rules).get("ltcg_exemption") or 0))
    used = D(str(current["exemption_used"])) if current else ZERO
    open_lots = []
    upcoming = []
    unreal: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for lot in ctx.ledger.lots:
        px = ctx.prices.get(lot.isin)
        months = 24 if lot.asset == "other_fund" else 12
        lt_date = P.add_months(lot.acquired, months) + timedelta(days=1)
        long = P.is_long_term(lot.acquired, today, months)
        value = px["price"] * lot.qty if px else None
        cost_tax = lot.unit_cost_tax * lot.qty if lot.unit_cost_tax is not None else None
        cost_used = cost_tax
        if long and lot.fmv_unit is not None and value is not None and cost_tax is not None:
            cost_used = P.grandfathered_cost(cost_tax, lot.fmv_unit * lot.qty, value)
        gain = value - cost_used if (value is not None and cost_used is not None) else None
        sym, name = _label(ctx, lot.isin)
        row = {"isin": lot.isin, "symbol": sym, "name": name, "acquired": lot.acquired, "qty": lot.qty, "origin": lot.origin,
               "cost": cost_tax, "cost_for_tax": cost_used, "value": value, "gain": gain, "term": "long" if long else "short",
               "long_term_from": lt_date, "asset": lot.asset, "grandfathered": cost_used != cost_tax}
        open_lots.append(row)
        if gain is not None and lot.asset != "other_fund":
            unreal["long" if long else "short"] += gain
        if not long and lt_date <= today + timedelta(days=60):
            upcoming.append(row)
    return {
        "years": years, "this_fy": this_fy, "rules": rules,
        "exemption": {"fy": this_fy, "limit": limit, "used": used, "left": max(ZERO, limit - used)},
        "unrealised": {"short": unreal["short"], "long": unreal["long"]},
        "open_lots": sorted(open_lots, key=lambda r: (r["symbol"], r["acquired"])),
        "turning_long_term": sorted(upcoming, key=lambda r: r["long_term_from"]),
        "notes": [
            "Listed shares and equity funds only. Bought and sold the same day = intraday (speculative business income, "
            "taxed at your slab rate) and shown apart. Other funds (debt, gold, international) are listed but not taxed here.",
            "Surcharge, your slab rate, and losses brought forward from earlier years are not included.",
            "Securities transaction tax is not deducted from gains (the Income-tax Act does not allow it); other charges are.",
            "Shares bought on or before 31 Jan 2018 use the higher of their cost and the lower of the 31 Jan 2018 price "
            "(the day's highest on NSE or BSE) and the sale value.",
        ],
        "confirm_rates": not rules.get("confirmed"),
    }


def _match_row(ctx: Ctx, m: P.Match) -> dict:
    sym, name = _label(ctx, m.isin)
    return {"isin": m.isin, "symbol": sym, "name": name, "buy_date": m.buy_date, "sell_date": m.sell_date, "qty": m.qty,
            "sale_value": m.sale_value, "proceeds": m.proceeds_tax, "cost": m.cost_tax, "fmv": m.fmv,
            "cost_for_tax": m.cost_for_tax, "gain": m.gain_tax, "gain_after_all_charges": m.gain, "term": m.term,
            "asset": m.asset, "grandfathered": m.grandfathered, "lot_origin": m.lot_origin, "days": m.holding_days,
            "note": m.note}


def tax_rules() -> dict:
    saved = sqlite.get_setting("tax_rules")
    return saved if isinstance(saved, dict) and saved.get("periods") else json.loads(json.dumps(P.DEFAULT_TAX_RULES))


def save_tax_rules(body: dict) -> dict:
    periods = body.get("periods")
    if not isinstance(periods, list) or not periods:
        raise ValueError("Give at least one period of rates.")
    clean = []
    for p in periods:
        try:
            item: dict = {"from": p.get("from") or None, "to": p.get("to") or None, "stcg_rate": float(p["stcg_rate"]),
                    "ltcg_rate": float(p["ltcg_rate"]), "ltcg_exemption": float(p.get("ltcg_exemption") or 0),
                    "label": str(p.get("label") or "")[:200]}
            for k in ("from", "to"):
                if item[k]:
                    date.fromisoformat(item[k])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Each period needs valid dates and rates.") from exc
        if not (0 <= item["stcg_rate"] <= 100 and 0 <= item["ltcg_rate"] <= 100 and item["ltcg_exemption"] >= 0):
            raise ValueError("Rates must be between 0 and 100%, and the exemption not negative.")
        clean.append(item)
    out = {"periods": clean, "cess_pct": float(body.get("cess_pct", 4.0)), "lt_months_equity": 12,
           "grandfather_date": "2018-01-31", "confirmed": bool(body.get("confirmed", False))}
    sqlite.set_setting("tax_rules", out)
    return out


def reset_tax_rules() -> dict:
    sqlite.execute("DELETE FROM settings WHERE key = 'tax_rules'")
    return tax_rules()


# ============================================================================ diagnostics

def _snapshot(isins: list[str] | None = None) -> pd.DataFrame:
    from . import snapshot

    snapshot.ensure()
    cols = ["isin", "symbol", "name", "sector", "nse_industry", "market_cap", "pe", "pat", "earnings_yield", "pb", "ps",
            "sales_growth_3y", "profit_growth_3y", "red_flags", "forensics_score", "composite_score", "is_financial"]
    have = {r["column_name"] for r in duck.rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'screener_snapshot'")}
    sel = ", ".join(f'"{c}"' if c in have else f'NULL AS "{c}"' for c in cols)
    return duck.cursor().execute(f"SELECT {sel} FROM screener_snapshot WHERE isin LIKE 'INE%'").fetchdf()


def style_universe(df: pd.DataFrame) -> pd.DataFrame:
    """Size bucket (SEBI's ranks by market cap) and style (our value and growth scores) for every company."""
    u = df[df["market_cap"].notna() & (df["market_cap"] > 0)].copy()
    u["rank"] = u["market_cap"].rank(ascending=False, method="first").astype(int)
    u["size"] = [P.size_bucket(int(r)) for r in u["rank"]]
    u["book_yield"] = [1 / x if x and x > 0 else None for x in u["pb"]]
    u["sales_yield"] = [1 / x if x and x > 0 else None for x in u["ps"]]
    for col in ("earnings_yield", "book_yield", "sales_yield", "sales_growth_3y", "profit_growth_3y"):
        vals = [None if pd.isna(v) else float(v) for v in u[col]]
        u[f"p_{col}"] = P.percentile_ranks(vals)

    def mean_of(row, cols, need):
        vals = [row[c] for c in cols if row[c] is not None and not pd.isna(row[c])]
        return sum(vals) / len(vals) if len(vals) >= need else None

    u["value_score"] = [mean_of(r, ["p_earnings_yield", "p_book_yield", "p_sales_yield"], 2) for _, r in u.iterrows()]
    u["growth_score"] = [mean_of(r, ["p_sales_growth_3y", "p_profit_growth_3y"], 1) for _, r in u.iterrows()]
    u["style_net"] = [g - v if g is not None and v is not None else None for g, v in zip(u["growth_score"], u["value_score"], strict=False)]
    u["style"] = None
    for _size, grp in u.groupby("size"):
        nets = grp["style_net"].dropna()
        if len(nets) < 9:
            continue
        lo, hi = float(nets.quantile(1 / 3)), float(nets.quantile(2 / 3))
        labels = [P.style_label(None if pd.isna(x) else float(x), lo, hi) for x in grp["style_net"]]
        u.loc[list(grp.index), "style"] = labels  # type: ignore[index]
    return u.set_index("isin")


def current_weights(pid: int) -> dict[str, float]:
    ctx = load(pid, refresh_navs=False)
    vals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for lot in ctx.ledger.lots:
        px = ctx.prices.get(lot.isin)
        if px:
            vals[lot.isin] += px["price"] * lot.qty
    return P.weights(dict(vals))


def diagnostics(pid: int) -> dict:
    ctx = load(pid)
    s = _summary(ctx)
    held = [h for h in s["holdings"] if h["value"] is not None and h["value"] > 0]
    w = P.weights({h["isin"]: h["value"] for h in held})
    if not w:
        return {"empty": True, "reason": "No holdings with a current price yet."}
    snap = _snapshot()
    uni = style_universe(snap)
    by = snap.set_index("isin")
    sector: dict[str, str | None] = {}
    size: dict[str, str | None] = {}
    style: dict[str, str | None] = {}
    rows = []
    for h in held:
        i = h["isin"]
        fund = h["asset"] != "equity" or i.startswith("INF")
        if fund:
            sector[i] = "Funds and ETFs"
            size[i] = None
            style[i] = None
        else:
            r = by.loc[i] if i in by.index else None
            sector[i] = (None if r is None else (r["sector"] if isinstance(r["sector"], str) and r["sector"] else r["nse_industry"]
                                                 if isinstance(r["nse_industry"], str) else None))
            size[i] = uni.loc[i, "size"] if i in uni.index else None
            style[i] = uni.loc[i, "style"] if i in uni.index else None
        r = by.loc[i] if i in by.index else None
        rows.append({"isin": i, "symbol": h["symbol"], "name": h["name"], "weight": w[i] * 100, "sector": sector[i] or "Unclassified",
                     "size": size[i], "style": style[i],
                     "pe": None if r is None or pd.isna(r["pe"]) else float(r["pe"]),
                     "red_flags": None if r is None or pd.isna(r["red_flags"]) else int(r["red_flags"]),
                     "forensics_score": None if r is None or pd.isna(r["forensics_score"]) else float(r["forensics_score"]),
                     "composite_score": None if r is None or pd.isna(r["composite_score"]) else float(r["composite_score"])})
    # P/E: each holding's share of TTM earnings = value x profit / market cap.
    pe_in = []
    for h in held:
        r = by.loc[h["isin"]] if h["isin"] in by.index else None
        pat = None if r is None or pd.isna(r["pat"]) else float(r["pat"])
        mcap = None if r is None or pd.isna(r["market_cap"]) else float(r["market_cap"])
        pe_in.append((float(h["value"]), pat, mcap))
    pe = P.portfolio_pe(pe_in)
    bench_pe = {r["index_name"]: {"pe": r["pe"], "date": r["date"]} for r in duck.rows(
        "SELECT index_name, arg_max(pe, date) AS pe, max(date) AS date FROM index_bars WHERE index_name IN ('Nifty 50', 'Nifty 500') "
        "AND pe IS NOT NULL GROUP BY 1")}
    # Style box: size x style weights.
    box = {f"{z}|{st}": 0.0 for z in ("Large", "Mid", "Small") for st in ("Value", "Blend", "Growth")}
    unboxed = 0.0
    for i, x in w.items():
        if size.get(i) and style.get(i):
            box[f"{size[i]}|{style[i]}"] += x * 100
        else:
            unboxed += x * 100
    # Correlation of daily returns over the last year.
    eq = [i for i in w if i.startswith("INE")]
    pairs: dict[tuple[str, str], float] = {}
    if len(eq) >= 2:
        df = duck.cursor().execute(
            """SELECT isin, date, close FROM price_bars_adj WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?))
               AND date >= (SELECT max(date) FROM index_bars WHERE index_name = 'Nifty 50') - INTERVAL 370 DAY""", [eq]).fetchdf()
        if not df.empty:
            rets = df.pivot_table(index="date", columns="isin", values="close").sort_index().pct_change(fill_method=None)
            corr = rets.corr(min_periods=60)
            for a_i, a in enumerate(corr.columns):
                for b in corr.columns[a_i + 1:]:
                    v = corr.loc[a, b]
                    if not pd.isna(v):
                        pairs[(str(a), str(b))] = float(v)  # type: ignore[arg-type]
    avg_corr = P.average_correlation(pairs, w)
    div = P.diversification_score(w, sector, size, avg_corr)
    # Overlap with my other portfolios and with index membership.
    others = []
    for pf in list_portfolios():
        if pf["id"] == pid:
            continue
        ow = current_weights(pf["id"])
        ov = P.overlap(w, ow)
        if ov is not None:
            others.append({"id": pf["id"], "name": pf["name"], "overlap": ov * 100,
                           "common": sorted(_label(ctx, i)[0] for i in set(w) & set(ow))})
    members = defaultdict(set)
    for r in duck.rows("SELECT index_name, isin FROM index_members WHERE index_name IN ('Nifty 50', 'Nifty 500') "
                       "AND isin IN (SELECT unnest(?))", [list(w)]):
        members[r["index_name"]].add(r["isin"])
    index_share = {k: sum(w[i] for i in members[k]) * 100 for k in ("Nifty 50", "Nifty 500")}
    flagged = [r for r in rows if r["red_flags"]]
    for r in flagged[:15]:
        try:
            from . import scores as score_service

            r["flags"] = [f["title"] if "title" in f else f.get("name") for f in score_service.fired_flags(r["isin"])][:6]
        except Exception:
            r["flags"] = None
    surv = []
    try:
        latest = {m["list"]: m["as_of"] for m in duck.rows("SELECT list, as_of FROM surveillance_meta")}
        for r in duck.rows("SELECT list, symbol, isin, stage, last_seen FROM surveillance WHERE isin IN (SELECT unnest(?))", [list(w)]):
            if latest.get(r["list"]) and r["last_seen"] == latest[r["list"]]:
                surv.append({"isin": r["isin"], "symbol": r["symbol"], "list": r["list"], "stage": r["stage"],
                             "weight": w[r["isin"]] * 100})
    except Exception:
        log.exception("surveillance lookup failed")
    sorted_w = sorted(w.values(), reverse=True)
    sector_w = P.group_weights(w, sector)
    return {
        "empty": False, "as_of": s["as_of"], "holdings": sorted(rows, key=lambda r: -r["weight"]),
        "sectors": [{"name": k, "weight": v * 100} for k, v in sector_w.items()],
        "sizes": [{"name": k, "weight": v * 100} for k, v in P.group_weights(
            w, {i: (size.get(i) or ("Funds and ETFs" if sector.get(i) == "Funds and ETFs" else None)) for i in w}).items()],
        "style_box": box, "unboxed": unboxed,
        "pe": {**pe, "benchmarks": bench_pe},
        "concentration": {"top1": sorted_w[0] * 100, "top5": sum(sorted_w[:5]) * 100, "hhi": P.hhi(w),
                          "effective_holdings": P.effective_number(w), "holdings": len(w),
                          "sector_hhi": P.hhi(sector_w), "effective_sectors": P.effective_number(
                              {k: v for k, v in sector_w.items() if k != "Unclassified"})},
        "correlation": {"average": avg_corr, "pairs": len(pairs)},
        "diversification": div,
        "overlap": {"portfolios": others, "index_share": index_share},
        "red_flags": {"weight": sum(r["weight"] for r in flagged), "holdings": flagged,
                      "not_scored": [r["symbol"] for r in rows if r["red_flags"] is None and not r["isin"].startswith("INF")]},
        "surveillance": surv,
        "notes": [
            "Size: SEBI's rule by full market capitalisation (1-100 large, 101-250 mid, the rest small), ranked by us on the latest "
            "snapshot; AMFI's half-yearly list can differ slightly.",
            "Style: our own score. Value = average percentile of earnings yield, book-to-price and sales-to-price; growth = average "
            "percentile of three-year sales and profit growth. Growth minus value, split into thirds within each size group.",
            "Funds and ETFs are counted in weights but have no size, style or P/E here.",
        ],
    }


# ============================================================================ export

def export_xlsx(pid: int) -> tuple[bytes, str]:
    import xlsxwriter

    s = summary(pid)
    txns = transactions(pid)
    tx = tax(pid)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    bold = wb.add_format({"bold": True})
    note = wb.add_format({"italic": True, "font_color": "#666666"})

    def sheet(name: str, header: list[str], rows: list[list]):
        ws = wb.add_worksheet(name)
        ws.write_row(0, 0, header, bold)
        for i, r in enumerate(rows, 1):
            ws.write_row(i, 0, [_plain(v) for v in r])
        ws.freeze_panes(1, 0)
        return ws

    ws = sheet("Holdings", ["Symbol", "Name", "ISIN", "Quantity", "Average cost", "Invested", "Price", "Price date", "Value",
                            "Unrealised", "Realised", "Dividends", "XIRR %", "Weight %"],
               [[h["symbol"], h["name"], h["isin"], h["qty"], h["avg_cost"], h["invested"], h["price"], h["price_date"], h["value"],
                 h["unrealised"], h["realised"], h["dividends"], None if h["xirr"] is None else h["xirr"] * 100, h["weight"]]
                for h in s["holdings"]])
    ws.write(len(s["holdings"]) + 2, 0, f"Market Lens export of {s['portfolio']['name']}, data as of {s['as_of']}. Personal data.", note)
    sheet("Transactions", ["Date", "Kind", "Symbol", "ISIN", "Quantity", "Price", "Charges", "STT", "Source", "Note"],
          [[t["trade_date"], t["kind"], t["symbol"], t["isin"], t["quantity"], t["price"], t["charges"], t["stt"], t["source"], t["note"]]
           for t in reversed(txns)])
    sheet("Realised gains", ["FY", "Symbol", "ISIN", "Bought", "Sold", "Quantity", "Sale value", "Proceeds (tax)", "Cost",
                             "31 Jan 2018 value", "Cost for tax", "Gain", "Term"],
          [[y["fy"], m["symbol"], m["isin"], m["buy_date"], m["sell_date"], m["qty"], m["sale_value"], m["proceeds"], m["cost"],
            m["fmv"], m["cost_for_tax"], m["gain"], m["term"]] for y in tx["years"] for m in y["matches"]])
    sheet("Capital gains by year", ["FY", "Short-term gains", "Short-term losses", "Long-term gains", "Long-term losses",
                                    "Exemption used", "Taxable short-term", "Taxable long-term", "Tax estimate (with cess)",
                                    "Intraday result"],
          [[y["fy"], y["short_term_gains"], y["short_term_losses"], y["long_term_gains"], y["long_term_losses"], y["exemption_used"],
            y["taxable_short_term"], y["taxable_long_term"], y["tax_estimate"], y["intraday_result"]] for y in tx["years"]])
    wb.close()
    name = "".join(c if c.isalnum() else "_" for c in s["portfolio"]["name"]).strip("_").lower() or "portfolio"
    return buf.getvalue(), f"{name}_{s['as_of']}.xlsx"


def _plain(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v != v:
        return None
    return v
