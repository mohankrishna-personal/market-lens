"""Phase 5 routes: portfolios, imports, capital gains, diagnostics, journal, Master Tracker, backup and restore.
Behind the same token guard as every other /api route."""
from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from ..db import sqlite
from ..ingest import portfolio_import
from ..services import backup, journal, master_tracker, portfolio
from ..services.company import resolve_id

router = APIRouter(prefix="/api")
MAX_UPLOAD = 25 * 1024 * 1024


def _safe(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Decimal):
        if not obj.is_finite():
            return None
        return float(obj)
    if isinstance(obj, date | datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _safe(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple | set):
        return [_safe(v) for v in obj]
    return obj


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except (portfolio.NotFound, journal.NotFound) as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ----------------------------------------------------------------------------- portfolios

class PortfolioBody(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=500)
    benchmark: str | None = None
    auto_actions: bool | None = None


@router.get("/portfolios")
def portfolios_list() -> dict:
    return _safe({"portfolios": portfolio.list_portfolios(), "benchmarks": portfolio.BENCHMARKS})


@router.post("/portfolios")
def portfolios_create(body: PortfolioBody) -> dict:
    return _safe(_run(portfolio.create, body.name or "", body.description, body.benchmark))


@router.patch("/portfolios/{pid}")
def portfolios_update(pid: int, body: PortfolioBody) -> dict:
    return _safe(_run(portfolio.update, pid, body.model_dump(exclude_unset=True)))


@router.delete("/portfolios/{pid}")
def portfolios_delete(pid: int) -> dict:
    _run(portfolio.delete, pid)
    return {"deleted": True}


@router.get("/portfolios/{pid}/summary")
def portfolio_summary(pid: int) -> dict:
    return _safe(_run(portfolio.summary, pid))


@router.get("/portfolios/{pid}/performance")
def portfolio_performance(pid: int) -> dict:
    return _safe(_run(portfolio.performance, pid))


@router.get("/portfolios/{pid}/tax")
def portfolio_tax(pid: int) -> dict:
    return _safe(_run(portfolio.tax, pid))


@router.get("/portfolios/{pid}/diagnostics")
def portfolio_diagnostics(pid: int) -> dict:
    return _safe(_run(portfolio.diagnostics, pid))


@router.get("/portfolios/{pid}/export.xlsx")
def portfolio_export(pid: int) -> Response:
    data, name = _run(portfolio.export_xlsx, pid)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/portfolios/{pid}/refresh-navs")
def portfolio_refresh_navs(pid: int) -> dict:
    from ..services import mf_nav

    funds = {r["isin"] for r in sqlite.query("SELECT DISTINCT isin FROM portfolio_txns WHERE portfolio_id = ? AND isin LIKE 'INF%'", (pid,))}
    res = mf_nav.refresh_latest(funds, force=True)
    if any(r["trade_date"] <= "2018-01-31" for r in sqlite.query(
            "SELECT trade_date FROM portfolio_txns WHERE portfolio_id = ? AND isin LIKE 'INF%'", (pid,))):
        res["jan_2018"] = mf_nav.ensure_on_date(funds, date(2018, 1, 31))
    return _safe(res)


# ----------------------------------------------------------------------------- transactions

class TxnBody(BaseModel):
    isin: str | None = Field(default=None, max_length=40)
    asset: str | None = None
    kind: str | None = None
    trade_date: str | None = None
    trade_time: str | None = Field(default=None, max_length=12)
    quantity: str | float | None = None
    price: str | float | None = None
    charges: str | float | None = None
    stt: str | float | None = None
    exchange: str | None = Field(default=None, max_length=10)
    broker: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=1000)


class IdsBody(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=5000)


@router.get("/portfolios/{pid}/transactions")
def txns_list(pid: int) -> dict:
    return _safe({"transactions": _run(portfolio.transactions, pid)})


@router.post("/portfolios/{pid}/transactions")
def txns_add(pid: int, body: TxnBody) -> dict:
    return _safe(_run(portfolio.add_txn, pid, body.model_dump(exclude_none=True)))


@router.patch("/portfolios/{pid}/transactions/{tid}")
def txns_update(pid: int, tid: int, body: TxnBody) -> dict:
    return _safe(_run(portfolio.update_txn, pid, tid, body.model_dump(exclude_unset=True)))


@router.post("/portfolios/{pid}/transactions/delete")
def txns_delete(pid: int, body: IdsBody) -> dict:
    return {"deleted": _run(portfolio.delete_txns, pid, body.ids)}


# ----------------------------------------------------------------------------- imports

@router.post("/portfolio-import/preview")
async def import_preview(file: UploadFile = File(...), password: str | None = Form(default=None),
                         kind: str | None = Form(default=None)) -> dict:
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 25 MB.")
    try:
        return _safe(portfolio_import.preview(data, file.filename or "upload.csv", password or None, kind))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(422, f"This file could not be read: {exc}") from exc


class RemapBody(BaseModel):
    token: str = Field(max_length=40)
    mapping: dict[str, str | None]


@router.post("/portfolio-import/remap")
def import_remap(body: RemapBody) -> dict:
    return _safe(_run(portfolio_import.remap, body.token, body.mapping))


class CommitBody(BaseModel):
    token: str = Field(max_length=40)
    portfolio_id: int
    broker: str | None = Field(default=None, max_length=40)


@router.post("/portfolio-import/commit")
def import_commit(body: CommitBody) -> dict:
    return _safe(_run(portfolio_import.commit, body.token, body.portfolio_id, body.broker))


@router.get("/portfolios/{pid}/imports")
def imports_list(pid: int) -> dict:
    return _safe({"imports": _run(portfolio.imports, pid)})


@router.get("/portfolios/{pid}/imports/{iid}/rejects")
def import_rejects(pid: int, iid: int) -> dict:
    return _safe({"rejects": _run(portfolio.import_rejects, pid, iid)})


@router.delete("/portfolios/{pid}/imports/{iid}")
def import_undo(pid: int, iid: int) -> dict:
    return {"removed": _run(portfolio.undo_import, pid, iid)}


# ----------------------------------------------------------------------------- tax rules

@router.get("/portfolio/tax-rules")
def tax_rules_get() -> dict:
    return portfolio.tax_rules()


@router.put("/portfolio/tax-rules")
def tax_rules_put(body: dict) -> dict:
    return _run(portfolio.save_tax_rules, body)


@router.delete("/portfolio/tax-rules")
def tax_rules_reset() -> dict:
    return portfolio.reset_tax_rules()


# ----------------------------------------------------------------------------- journal

class JournalBody(BaseModel):
    isin: str | None = Field(default=None, max_length=40)
    symbol: str | None = Field(default=None, max_length=40)
    portfolio_id: int | None = None
    direction: str | None = None
    status: str | None = None
    setup: str | None = Field(default=None, max_length=200)
    thesis: str | None = Field(default=None, max_length=8000)
    entry_date: str | None = None
    entry_price: str | float | None = None
    quantity: str | float | None = None
    stop: str | float | None = None
    target: str | float | None = None
    exit_date: str | None = None
    exit_price: str | float | None = None
    exit_reason: str | None = Field(default=None, max_length=200)
    fees: str | float | None = None
    review: str | None = Field(default=None, max_length=8000)
    grade: str | None = Field(default=None, max_length=2)
    tags: list[str] | str | None = None


@router.get("/journal")
def journal_list(status: str | None = None, setup: str | None = None) -> dict:
    return _safe({"entries": journal.entries(status, setup), "stats": journal.stats()})


@router.post("/journal")
def journal_create(body: JournalBody) -> dict:
    return _safe(_run(journal.create, body.model_dump(exclude_unset=True)))


@router.patch("/journal/{eid}")
def journal_update(eid: int, body: JournalBody) -> dict:
    return _safe(_run(journal.update, eid, body.model_dump(exclude_unset=True)))


@router.delete("/journal/{eid}")
def journal_delete(eid: int) -> dict:
    _run(journal.delete, eid)
    return {"deleted": True}


@router.post("/journal/{eid}/screenshot")
async def journal_screenshot(eid: int, file: UploadFile = File(...)) -> dict:
    data = await file.read()
    return _safe(_run(journal.save_screenshot, eid, data))


@router.delete("/journal/{eid}/screenshot")
def journal_screenshot_delete(eid: int) -> dict:
    return _safe(_run(journal.remove_screenshot, eid))


@router.get("/journal/{eid}/screenshot")
def journal_screenshot_get(eid: int) -> FileResponse:
    p = _run(journal.screenshot_path, eid)
    if p is None:
        raise HTTPException(404, "No screenshot.")
    return FileResponse(p, headers={"Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- Master Tracker

class TrackerBody(BaseModel):
    isin: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=2000)
    conviction: int | None = None
    watchlist_id: int | None = None


class OrderBody(BaseModel):
    isins: list[str] = Field(max_length=1000)


@router.get("/master-tracker")
def tracker_table() -> dict:
    return _safe(master_tracker.table())


@router.post("/master-tracker")
def tracker_add(body: TrackerBody) -> dict:
    if body.watchlist_id is not None:
        return {"added": master_tracker.add_watchlist(body.watchlist_id)}
    isin = resolve_id(body.isin or "")
    if not isin:
        raise HTTPException(404, "Unknown company.")
    master_tracker.add(isin, body.note, body.conviction)
    return {"added": 1, "isin": isin}


@router.patch("/master-tracker/{isin}")
def tracker_update(isin: str, body: TrackerBody) -> dict:
    _run(master_tracker.update, isin, body.model_dump(exclude_unset=True))
    return {"updated": True}


@router.delete("/master-tracker/{isin}")
def tracker_remove(isin: str) -> dict:
    master_tracker.remove(isin)
    return {"removed": True}


@router.put("/master-tracker/order")
def tracker_order(body: OrderBody) -> dict:
    master_tracker.reorder(body.isins)
    return {"ordered": True}


# ----------------------------------------------------------------------------- backup and restore

@router.get("/backup")
def backup_create() -> Response:
    data, name, _ = backup.create()
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/backup/inspect")
async def backup_inspect(file: UploadFile = File(...)) -> dict:
    data = await file.read()
    try:
        manifest, _ = backup.inspect(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _safe(manifest)


@router.post("/backup/restore")
async def backup_restore(file: UploadFile = File(...), confirm: str = Form(...)) -> dict:
    if confirm != "replace":
        raise HTTPException(422, "Restoring replaces your current data: confirm it first.")
    data = await file.read()
    try:
        return _safe(backup.restore(data))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/backup/safety")
def backup_safety(limit: int = Query(20, ge=1, le=100)) -> dict:
    return {"backups": backup.safety_backups()[:limit]}
