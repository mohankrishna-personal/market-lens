"""Phase 4 routes: Market Pulse widgets, workspaces, trackers and alerts. Behind the same token guard."""
from __future__ import annotations

import json
import math
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from ..db import sqlite
from ..ingest import jobs
from ..services import alerts, pulse, trackers
from ..services.company import resolve_id

router = APIRouter(prefix="/api")


def _safe(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Decimal):
        f = float(obj)
        return f if math.isfinite(f) else None
    if isinstance(obj, date | datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _safe(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_safe(v) for v in obj]
    return obj


def _watchlist(watchlist: int | None) -> int | None:
    if watchlist is not None and not sqlite.query("SELECT 1 FROM watchlists WHERE id = ?", (watchlist,)):
        raise HTTPException(404, "No such watchlist.")
    return watchlist


# ----------------------------------------------------------------------------- Market Pulse

@router.get("/pulse/overview")
def pulse_overview() -> dict:
    return _safe(pulse.overview())


@router.get("/pulse/mood")
def pulse_mood(days: int = Query(250, ge=20, le=2500)) -> dict:
    return _safe(pulse.mood(days))


@router.get("/pulse/flows")
def pulse_flows(days: int = Query(60, ge=5, le=750)) -> dict:
    return _safe(pulse.flows(days))


@router.get("/pulse/breadth")
def pulse_breadth(days: int = Query(250, ge=20, le=2500)) -> dict:
    return _safe(pulse.breadth(days))


@router.get("/pulse/delivery")
def pulse_delivery(days: int = Query(120, ge=20, le=2500)) -> dict:
    return _safe(pulse.delivery(days))


@router.get("/pulse/mcap")
def pulse_mcap() -> dict:
    return _safe(pulse.mcap_distribution())


@router.get("/pulse/surveillance")
def pulse_surveillance(watchlist: int | None = None) -> dict:
    return _safe(pulse.surveillance(_watchlist(watchlist)))


@router.get("/pulse/deals")
def pulse_deals(days: int = Query(7, ge=0, le=365), kind: str | None = None, watchlist: int | None = None) -> dict:
    return _safe(pulse.deals(days, kind, _watchlist(watchlist)))


@router.get("/pulse/insider")
def pulse_insider(days: int = Query(30, ge=1, le=365), watchlist: int | None = None) -> dict:
    return _safe(pulse.insider_recent(days, _watchlist(watchlist)))


@router.get("/pulse/ipos")
def pulse_ipos() -> dict:
    return _safe(pulse.ipos())


@router.get("/pulse/calendar")
def pulse_calendar(days: int = Query(30, ge=1, le=120), watchlist: int | None = None) -> dict:
    return _safe(pulse.calendar(days, _watchlist(watchlist)))


@router.get("/pulse/announcements")
def pulse_announcements(limit: int = Query(40, ge=5, le=300), watchlist: int | None = None) -> dict:
    return _safe(pulse.announcements(limit, _watchlist(watchlist)))


@router.get("/pulse/holidays")
def pulse_holidays(year: int | None = None) -> dict:
    return _safe(pulse.holidays(year))


@router.get("/pulse/feeds")
def pulse_feeds() -> dict:
    return _safe(pulse.feeds())


@router.post("/pulse/refresh")
def pulse_refresh() -> dict:
    return jobs.runner.submit("market_pulse").public()


@router.get("/company/{ident}/market")
def company_market(ident: str) -> dict:
    isin = resolve_id(ident)
    if not isin:
        raise HTTPException(404, f"No security matches '{ident}'.")
    return _safe(pulse.company_market_data(isin))


# ----------------------------------------------------------------------------- workspaces

WIDGET_SIZES = ("s", "m", "l", "xl")


class WidgetItem(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    widget: str = Field(min_length=1, max_length=40)
    size: str = "m"
    config: dict = Field(default_factory=dict)


class WorkspaceBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    layout: list[WidgetItem] = Field(max_length=40)


def _layout_json(items: list[WidgetItem]) -> str:
    clean = []
    for it in items:
        cfg = {k: v for k, v in (it.config or {}).items() if isinstance(v, str | int | float | bool) or v is None}
        clean.append({"id": it.id, "widget": it.widget, "size": it.size if it.size in WIDGET_SIZES else "m", "config": cfg})
    return json.dumps(clean)


def _workspace(r: dict) -> dict:
    return {**r, "layout": json.loads(r["layout"] or "[]")}


@router.get("/workspaces")
def workspaces_list() -> dict:
    return {"workspaces": [_workspace(r) for r in sqlite.query("SELECT * FROM workspaces ORDER BY position, id")]}


@router.post("/workspaces")
def workspaces_create(body: WorkspaceBody) -> dict:
    if sqlite.query("SELECT 1 FROM workspaces WHERE name = ?", (body.name.strip(),)):
        raise HTTPException(409, "A workspace with this name already exists.")
    now = sqlite.utcnow()
    pos = (sqlite.query("SELECT coalesce(max(position), 0) + 1 AS p FROM workspaces")[0]["p"])
    wid = sqlite.execute("INSERT INTO workspaces (name, layout, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                         (body.name.strip(), _layout_json(body.layout), pos, now, now))
    return _workspace(sqlite.query("SELECT * FROM workspaces WHERE id = ?", (wid,))[0])


@router.put("/workspaces/{wid}")
def workspaces_update(wid: int, body: WorkspaceBody) -> dict:
    if not sqlite.query("SELECT 1 FROM workspaces WHERE id = ?", (wid,)):
        raise HTTPException(404, "No such workspace.")
    if sqlite.query("SELECT 1 FROM workspaces WHERE name = ? AND id <> ?", (body.name.strip(), wid)):
        raise HTTPException(409, "A workspace with this name already exists.")
    sqlite.execute("UPDATE workspaces SET name = ?, layout = ?, updated_at = ? WHERE id = ?",
                   (body.name.strip(), _layout_json(body.layout), sqlite.utcnow(), wid))
    return _workspace(sqlite.query("SELECT * FROM workspaces WHERE id = ?", (wid,))[0])


@router.delete("/workspaces/{wid}")
def workspaces_delete(wid: int) -> dict:
    sqlite.execute("DELETE FROM workspaces WHERE id = ?", (wid,))
    return {"deleted": True}


# ----------------------------------------------------------------------------- trackers

@router.get("/trackers")
def trackers_list() -> dict:
    return _safe(trackers.list_series())


@router.get("/trackers/industries")
def trackers_industries() -> dict:
    return {"industries": trackers.industries()}


@router.get("/trackers/{sid}")
def trackers_detail(sid: str, years: int = Query(10, ge=1, le=30)) -> dict:
    d = trackers.detail(sid, years)
    if d is None:
        raise HTTPException(404, "No such series.")
    return _safe(d)


class TrackerUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=400)
    industries: list[str] | None = None
    symbols: list[str] | None = None


@router.put("/trackers/{sid}")
def trackers_update(sid: str, body: TrackerUpdate) -> dict:
    d = trackers.update_series(sid, body.model_dump(exclude_none=True))
    if d is None:
        raise HTTPException(404, "No such series.")
    return _safe(d)


@router.delete("/trackers/{sid}")
def trackers_delete(sid: str) -> dict:
    if not trackers.delete_series(sid):
        raise HTTPException(400, "Only series you imported can be deleted.")
    return {"deleted": True}


@router.post("/trackers/import/preview")
async def trackers_import_preview(file: UploadFile = File(...)) -> dict:
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File is larger than 10 MB.")
    try:
        return trackers.import_preview(data, file.filename or "series.csv")
    except Exception as exc:
        raise HTTPException(422, f"This file could not be read: {exc}") from exc


@router.post("/trackers/import/commit")
async def trackers_import_commit(file: UploadFile = File(...), meta: str = Form(...)) -> dict:
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File is larger than 10 MB.")
    try:
        info = json.loads(meta)
        if not isinstance(info, dict):
            raise ValueError("bad form")
        return _safe(trackers.import_commit(data, file.filename or "series.csv", info))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts/rules")
def alert_rules() -> dict:
    return {"rules": [r.public() for r in alerts.RULES.values()], "groups": alerts.GROUPS, "scopes": list(alerts.SCOPES),
            "notifications": bool(sqlite.get_setting("alert_notifications", True)),
            "checked_at": sqlite.get_setting("alerts_checked_at")}


@router.get("/alerts")
def alert_list() -> dict:
    return {"alerts": alerts.list_alerts(), "checked_at": sqlite.get_setting("alerts_checked_at"),
            "notifications": bool(sqlite.get_setting("alert_notifications", True))}


class AlertBody(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    kind: str | None = None
    scope: str | None = None
    target: str | int | None = None
    params: dict | None = None
    enabled: bool | None = None
    notify: bool | None = None
    note: str | None = Field(default=None, max_length=500)


@router.post("/alerts")
def alert_create(body: AlertBody) -> dict:
    try:
        a = alerts.create(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    jobs.runner.submit("alerts", alert_id=a["id"])     # check it straight away against the latest data
    return a


@router.put("/alerts/{aid}")
def alert_update(aid: int, body: AlertBody) -> dict:
    try:
        a = alerts.update(aid, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if a is None:
        raise HTTPException(404, "No such alert.")
    return a


@router.delete("/alerts/{aid}")
def alert_delete(aid: int) -> dict:
    if not alerts.delete(aid):
        raise HTTPException(404, "No such alert.")
    return {"deleted": True}


@router.get("/alerts/events")
def alert_events(limit: int = Query(200, ge=1, le=1000), unread: bool = False, alert: int | None = None) -> dict:
    return _safe(alerts.events(limit, unread, alert))


class ReadBody(BaseModel):
    ids: list[int] | None = None


@router.post("/alerts/events/read")
def alert_events_read(body: ReadBody) -> dict:
    return {"unread": alerts.mark_read(body.ids)}


@router.post("/alerts/check")
def alert_check() -> dict:
    return jobs.runner.submit("alerts").public()


@router.post("/alerts/test-notification")
def alert_test_notification() -> dict:
    """Queue one harmless notification so I can see that Mac notifications reach me."""
    now = sqlite.utcnow()
    sqlite.execute("INSERT INTO alert_events (alert_id, alert_name, kind, title, body, evidence, link, fired_at, notify, dedup_key) "
                   "VALUES (NULL, 'Test', 'test', 'Market Lens test notification', ?, '{}', '/alerts', ?, 1, ?)",
                   ("If you can read this, alert notifications reach you.", now, f"test:{now}"))
    return {"queued": True, "note": "The Mac app shows it within a minute. In a browser, notifications appear in the app only."}
