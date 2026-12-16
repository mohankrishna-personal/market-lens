"""Phase 6 routes: the Technicals page (one stock's levels, gaps, crossovers and breakouts; the market
scan; my own indicators). Behind the same token guard."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import sqlite
from ..services import technicals
from ..services.company import resolve_id

router = APIRouter(prefix="/api")


def _isin(ident: str) -> str:
    isin = resolve_id(ident)
    if not isin:
        raise HTTPException(404, f"No security matches '{ident}'.")
    return isin


@router.get("/company/{ident}/technicals")
def company_technicals(ident: str, lookback: str = technicals.DEFAULT_LOOKBACK,
                       min_gap: float = Query(technicals.GAP_MIN_PCT, ge=0, le=50)) -> dict:
    if lookback not in technicals.LOOKBACKS:
        raise HTTPException(400, "The period must be one of: " + ", ".join(technicals.LOOKBACKS) + ".")
    return technicals.analysis(_isin(ident), lookback, min_gap)


@router.get("/company/{ident}/technicals/indicators")
def company_indicator_series(ident: str, ids: str = "", tf: str = "D", adjusted: bool = True) -> dict:
    if tf not in ("D", "W", "M"):
        raise HTTPException(400, "Timeframe must be D, W or M (intraday needs a licensed feed).")
    wanted = [int(x) for x in ids.split(",") if x.strip().isdigit()] if ids.strip() else None
    return technicals.indicator_series(_isin(ident), wanted, tf, adjusted)


@router.get("/technicals/scan")
def technicals_scan(watchlist: int | None = None, min_gap: float = Query(technicals.GAP_MIN_PCT, ge=0, le=50),
                    min_volume: float = Query(technicals.SCAN_VOLUME_MULTIPLE, ge=0, le=100), liquid: bool = True) -> dict:
    if watchlist is not None and not sqlite.query("SELECT 1 FROM watchlists WHERE id = ?", (watchlist,)):
        raise HTTPException(404, "No such watchlist.")
    return technicals.scan(technicals.watchlist_isins(watchlist), min_gap, min_volume, liquid)


class IndicatorBody(BaseModel):
    name: str = Field(max_length=200)
    type: str
    params: dict[str, float] = Field(default_factory=dict)


@router.get("/technicals/indicators")
def indicators_list() -> dict:
    return technicals.list_indicators()


@router.post("/technicals/indicators")
def indicators_create(body: IndicatorBody) -> dict:
    try:
        return technicals.create_indicator(body.name, body.type, body.params)
    except technicals.IndicatorError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/technicals/indicators/{indicator_id}")
def indicators_update(indicator_id: int, body: IndicatorBody) -> dict:
    try:
        item = technicals.update_indicator(indicator_id, body.name, body.type, body.params)
    except technicals.IndicatorError as exc:
        raise HTTPException(400, str(exc)) from exc
    if item is None:
        raise HTTPException(404, "No such indicator.")
    return item


@router.delete("/technicals/indicators/{indicator_id}")
def indicators_delete(indicator_id: int) -> dict:
    if not technicals.delete_indicator(indicator_id):
        raise HTTPException(404, "No such indicator.")
    return {"deleted": indicator_id}
