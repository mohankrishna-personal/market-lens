"""HTTP API. Every route here sits behind the session-token guard in app.py."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import config
from ..calc import catalogue
from ..calc.valuation import ValuationError
from ..db import duck, sqlite
from ..ingest import fundamentals_import, jobs, quality
from ..providers import bse as bse_mod
from ..providers import nse as nse_mod
from ..providers import nse_filings as nse_filings_mod
from ..providers import nse_market as nse_market_mod
from ..providers import rss as rss_mod
from ..providers import yahoo as yahoo_mod
from ..screener import engine, presets
from ..screener import fields as screener_fields
from ..screener.lang import QueryError, compile_expression
from ..services import backtests as backtest_service
from ..services import company, export, refresh, search, snapshot, snapshot_pit, timeline
from ..services import overview as overview_service
from ..services import ownership as ownership_service
from ..services import pead as pead_service
from ..services import scores as score_service
from ..services import sector_stages as stage_service
from ..services import sectors as sector_service
from ..services import segments as segment_service
from ..services import valuation as valuation_service

router = APIRouter(prefix="/api")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _iso(v):
    return v.isoformat() if isinstance(v, date | datetime) else v


def _rows(rows: list[dict]) -> list[dict]:
    return [{k: _iso(v) for k, v in r.items()} for r in rows]


def _isin(ident: str) -> str:
    isin = company.resolve_id(ident)
    if not isin:
        raise HTTPException(404, f"No security matches '{ident}'.")
    return isin


def provider_descriptions() -> list[dict]:
    """Which adapter serves each capability today (see providers/base.py for the interfaces)."""
    configured = [("price", nse_mod.INFO), ("price", bse_mod.INFO), ("corporate_events", nse_mod.INFO),
                  ("fundamentals", nse_filings_mod.INFO), ("fundamentals", yahoo_mod.INFO),
                  ("corporate_events", nse_filings_mod.INFO), ("news", rss_mod.INFO), ("flows", nse_market_mod.INFO),
                  ("macro", nse_market_mod.MOSPI_INFO)]
    out = [{"capability": cap, **info.__dict__} for cap, info in configured]
    planned = {"estimates": "Licensed providers only; none configured"}
    out += [{"capability": cap, "key": None, "name": "Not configured", "licence": note, "freshness": "n/a",
             "capabilities": []} for cap, note in planned.items()]
    return out


# ----------------------------------------------------------------------------- meta

@router.get("/meta/status")
def meta_status() -> dict:
    latest = duck.scalar("SELECT max(date) FROM price_bars")
    first = duck.scalar("SELECT min(date) FROM price_bars WHERE exchange = 'NSE'")
    snap = duck.one("SELECT as_of, built_at, rows FROM snapshot_meta") if duck.scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = 'snapshot_meta'") else None
    expected = jobs.expected_latest_trading_day()
    stale_days = (expected - latest).days if latest else None
    return {
        "app": config.APP_NAME, "version": config.APP_VERSION,
        "as_of": _iso(latest), "nse_as_of": _iso(jobs.latest_loaded_day()), "as_of_label": f"End of day, {latest.strftime('%d %b %Y')}" if latest else "No data loaded yet",
        "freshness": "end-of-day",
        "freshness_note": "Prices are exchange end-of-day files. No live or intraday feed is configured.",
        "first_bar": _iso(first), "expected_latest": _iso(expected),
        "behind_days": stale_days if stale_days and stale_days > 0 else 0,
        "securities": duck.scalar("SELECT count(*) FROM securities"),
        "active_securities": duck.scalar("SELECT count(*) FROM securities WHERE status = 'active'"),
        "bars": duck.scalar("SELECT count(*) FROM price_bars"),
        "trading_days": duck.scalar("SELECT count(DISTINCT date) FROM price_bars WHERE exchange = 'NSE'"),
        "companies_with_fundamentals": duck.scalar("SELECT count(DISTINCT isin) FROM fundamentals WHERE status <> 'demo'"),
        "snapshot": {k: _iso(v) for k, v in snap.items()} if snap else None,
        "jobs": jobs.runner.status()["current"],
        "estimates_provider": None,
        "estimates_note": "No consensus-estimates provider is configured, so estimate-based features are switched off.",
        "disclaimer": "For education and research only. Not investment advice.",
    }


@router.get("/formulas")
def formulas() -> dict:
    return {"formulas": catalogue.as_dicts(), "categories": catalogue.CATEGORY_TITLES,
            "line_items": [{"key": k, "label": v[0], "statement": v[1], "unit": v[2]} for k, v in catalogue.LINE_ITEMS.items()]}


@router.get("/search")
def search_all(q: str = Query("", max_length=80)) -> dict:
    return search.everything(q)


# ----------------------------------------------------------------------------- company

@router.get("/company/{ident}")
def company_header(ident: str) -> dict:
    head = company.header(_isin(ident))
    if head is None:
        raise HTTPException(404, "Unknown security.")
    return head


@router.get("/company/{ident}/prices")
def company_prices(ident: str, tf: str = "D", adjusted: bool = True, ind: str = "", exchange: str | None = None,
                   benchmark: str | None = None) -> dict:
    if tf not in ("D", "W", "M"):
        raise HTTPException(400, "Timeframe must be D, W or M (intraday needs a licensed feed).")
    wanted = [x for x in ind.split(",") if x in company.INDICATORS]
    return company.prices(_isin(ident), tf, adjusted, wanted, exchange, benchmark)


@router.get("/company/{ident}/financials")
def company_financials(ident: str, basis: str | None = None, view: str = "annual") -> dict:
    if view not in ("annual", "quarterly", "ttm"):
        raise HTTPException(400, "View must be annual, quarterly or ttm.")
    return company.financials(_isin(ident), basis if basis in ("C", "S") else None, view)


@router.get("/company/{ident}/ratios")
def company_ratios(ident: str, basis: str | None = None) -> dict:
    return company.ratios_view(_isin(ident), basis if basis in ("C", "S") else None)


@router.get("/company/{ident}/peers")
def company_peers(ident: str, columns: str = "") -> dict:
    cols = [c for c in columns.split(",") if c] or None
    return _json_safe(company.peers(_isin(ident), cols))


@router.get("/company/{ident}/events")
def company_events(ident: str) -> dict:
    isin = _isin(ident)
    actions = duck.rows(
        "SELECT ex_date, record_date, action_type, purpose_raw, factor, dividend_amount, source, status, adj_ex_date, "
        "adj_note FROM corporate_actions "
        "WHERE isin = ? ORDER BY ex_date DESC LIMIT 200", [isin])
    meetings = duck.rows(
        "SELECT meeting_date, purpose, source FROM board_meetings WHERE isin = ? ORDER BY meeting_date DESC LIMIT 50", [isin])
    return {"actions": _rows(actions), "board_meetings": _rows(meetings),
            "note": "Announcements, results filings and ratings with source links are under /filings."}


@router.get("/company/{ident}/segments")
def company_segments(ident: str, basis: str | None = None) -> dict:
    return segment_service.segments(_isin(ident), basis if basis in ("C", "S") else None)


class KpiBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    period_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    value: float | None = None
    unit: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=300)


@router.put("/company/{ident}/kpis")
def company_kpi_save(ident: str, body: KpiBody) -> dict:
    isin = _isin(ident)
    try:
        segment_service.save_kpi(isin, body.name, body.period_end, body.value, body.unit, body.note)
    except ValueError as exc:
        raise HTTPException(422, "The period must be a real date (YYYY-MM-DD).") from exc
    return segment_service.custom_kpis(isin)


@router.delete("/company/{ident}/kpis")
def company_kpi_delete(ident: str, name: str) -> dict:
    isin = _isin(ident)
    segment_service.delete_kpi(isin, name)
    return segment_service.custom_kpis(isin)


@router.get("/company/{ident}/shareholding")
def company_shareholding(ident: str) -> dict:
    return _json_safe(ownership_service.shareholding(_isin(ident)))


@router.get("/company/{ident}/scorecard")
def company_scorecard(ident: str) -> dict:
    return _json_safe(score_service.scorecard(_isin(ident)))


@router.get("/company/{ident}/pros-cons")
def company_pros_cons(ident: str) -> dict:
    return _json_safe(overview_service.pros_cons(_isin(ident)))


@router.get("/company/{ident}/valuation")
def company_valuation(ident: str, basis: str | None = None) -> dict:
    return _json_safe(valuation_service.summary(_isin(ident), basis if basis in ("C", "S") else None))


class DcfBody(BaseModel):
    method: str = "fcff"
    inputs: dict


@router.post("/company/{ident}/valuation/dcf")
def company_valuation_dcf(ident: str, body: DcfBody) -> dict:
    if body.method not in ("fcff", "fcfe"):
        raise HTTPException(400, "Method must be fcff or fcfe.")
    try:
        return _json_safe(valuation_service.run_dcf(_isin(ident), body.inputs, body.method))
    except ValuationError as exc:
        raise HTTPException(422, str(exc)) from exc


class ModelBody(BaseModel):
    method: str
    params: dict = Field(default_factory=dict)


@router.post("/company/{ident}/valuation/model")
def company_valuation_model(ident: str, body: ModelBody) -> dict:
    try:
        return _json_safe(valuation_service.run_model(_isin(ident), body.method, body.params))
    except ValuationError as exc:
        raise HTTPException(422, str(exc)) from exc


class SnapshotBody(BaseModel):
    isin: str
    method: str = Field(max_length=40)
    name: str | None = Field(default=None, max_length=80)
    inputs: dict
    result: dict
    price: float | None = None
    data_as_of: str | None = None


@router.get("/valuation/snapshots")
def valuation_snapshots(isin: str | None = None) -> dict:
    return {"snapshots": valuation_service.snapshots(_isin(isin) if isin else None)}


@router.post("/valuation/snapshots")
def valuation_snapshot_save(body: SnapshotBody) -> dict:
    return valuation_service.save_snapshot(_isin(body.isin), body.method, body.name, body.inputs, body.result, body.price, body.data_as_of)


@router.delete("/valuation/snapshots/{sid}")
def valuation_snapshot_delete(sid: int) -> dict:
    valuation_service.delete_snapshot(sid)
    return {"deleted": True}


@router.get("/company/{ident}/filings")
def company_filings(ident: str, category: str | None = None, limit: int = 300) -> dict:
    return _json_safe(timeline.company_filings(_isin(ident), category, limit))


@router.get("/company/{ident}/news")
def company_news(ident: str) -> dict:
    return _json_safe(timeline.company_news(_isin(ident)))


@router.get("/timeline")
def timeline_feed(watchlist: int | None = None, category: str | None = None, days: int = 30, limit: int = 300) -> dict:
    return _json_safe(timeline.timeline(watchlist, category, days, limit))


@router.get("/news")
def news_feed() -> dict:
    return _json_safe(timeline.market_news())


@router.get("/compare")
def compare_companies(ids: str = Query("", max_length=200)) -> dict:
    """Up to four companies side by side. `ids` is a comma-separated list of ISINs, NSE symbols or BSE codes."""
    from ..services import compare as compare_service

    snapshot.ensure()
    wanted = [x.strip() for x in ids.split(",") if x.strip()][: compare_service.MAX_COMPANIES]
    return _json_safe(compare_service.compare([_isin(x) for x in wanted]))


@router.get("/sectors")
def sectors_overview() -> dict:
    snapshot.ensure()
    return _json_safe(sector_service.overview())


@router.get("/sector-stages")
def sector_stages(level: Literal["sector", "industry"] = "sector", weight: Literal["equal", "cap"] = "equal",
                  period: Literal["1m", "3m", "6m", "1y", "3y", "5y"] = "1y") -> dict:
    snapshot.ensure()
    return _json_safe(stage_service.table(level, weight, period))


@router.get("/sectors/{name:path}")
def sector_detail(name: str) -> dict:
    snapshot.ensure()
    return _json_safe(sector_service.sector(name))


@router.get("/scores/weights")
def score_weights_get() -> dict:
    from ..calc import scores as score_calc

    return {"weights": score_service.weights(), "defaults": score_calc.default_weights(),
            "pillars": [{"key": k, "title": v["title"], "what": v["what"],
                         "inputs": [{"key": i.key, "name": i.name, "higher_is_better": i.higher_is_better,
                                     "applies_to": "lenders" if i.lenders else "non-lenders" if i.lenders is False else "all"} for i in v["inputs"]]}
                        for k, v in score_calc.PILLARS.items()],
            "composite": [{"key": k, "title": v["title"], "from": [*v["pillars"], *v["extra"]]} for k, v in score_calc.COMPOSITE_GROUPS.items()]}


@router.put("/scores/weights")
def score_weights_put(body: dict) -> dict:
    from ..calc import scores as score_calc

    merged = score_calc.merge_weights(body)
    sqlite.set_setting(score_service.WEIGHTS_KEY, merged)
    rescored = score_service.rescore()
    return {"weights": merged, "rescored": rescored}


@router.delete("/scores/weights")
def score_weights_reset() -> dict:
    from ..calc import scores as score_calc

    sqlite.set_setting(score_service.WEIGHTS_KEY, score_calc.default_weights())
    return {"weights": score_calc.default_weights(), "rescored": score_service.rescore()}


@router.post("/company/{ident}/refresh")
def company_refresh(ident: str) -> dict:
    """Fetch this one company's latest statements now and recalculate its ratios."""
    try:
        result = refresh.refresh_company(_isin(ident))
    except refresh.RefreshError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    search.invalidate()
    return result


@router.get("/company/{ident}/export.xlsx")
def company_export(ident: str, basis: str | None = None) -> Response:
    data, filename = export.company_workbook(_isin(ident), basis if basis in ("C", "S") else None)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _plain(v):
    """JSON fallback for values the database hands back: dates, exact decimals, numpy scalars."""
    if isinstance(v, date | datetime):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "item"):
        return v.item()
    return str(v)


def _json_safe(obj):
    return json.loads(json.dumps(obj, default=_plain))


# ----------------------------------------------------------------------------- indices

HEADLINE_INDICES = ["Nifty 50", "Sensex", "Nifty Next 50", "Nifty 100", "Nifty 200", "Nifty 500", "Nifty Bank", "Nifty Midcap 150",
                    "NIFTY Midcap 100", "Nifty Smallcap 250", "NIFTY Smallcap 100", "Nifty Microcap 250", "India VIX", "USD/INR", "Brent crude (USD)",
                    "Nifty IT", "Nifty Auto", "Nifty Pharma", "Nifty FMCG", "Nifty Metal", "Nifty Realty", "Nifty Energy",
                    "Nifty PSU Bank", "Nifty Private Bank", "Nifty Financial Services", "Nifty Media", "Nifty Infrastructure",
                    "Nifty Healthcare Index", "Nifty Oil & Gas", "Nifty Consumer Durables", "Nifty India Defence",
                    "Nifty Capital Goods", "Nifty Chemicals"]


@router.get("/indices")
def indices(group: str = "headline", days: int = 90) -> dict:
    names = HEADLINE_INDICES if group == "headline" else [r["index_name"] for r in duck.rows(
        "SELECT DISTINCT index_name FROM index_bars ORDER BY 1")]
    latest = duck.scalar("SELECT max(date) FROM index_bars WHERE source <> 'yahoo'") or duck.scalar("SELECT max(date) FROM index_bars")
    if latest is None:
        return {"as_of": None, "indices": []}
    days = max(5, min(days, 400))
    rows = duck.rows(
        "SELECT index_name, date, close, pe, pb, div_yield, source FROM index_bars WHERE date >= ? ORDER BY index_name, date",
        [latest - timedelta(days=int(max(days, 70) * 1.6))])      # at least ~70 sessions, for the 3-month return
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["index_name"], []).append(r)
    out = []
    for name in names:
        full = by.get(name)
        if not full:
            continue
        series = full[-days:]                    # the sparkline; returns use the full window fetched
        last = series[-1]
        prev = series[-2]["close"] if len(series) > 1 else None

        def ret(n: int, full=full, last=last):
            return (last["close"] / full[-1 - n]["close"] - 1) * 100 if len(full) > n and full[-1 - n]["close"] else None

        out.append({"name": name, "date": _iso(last["date"]), "close": last["close"],
                    "change_pct": (last["close"] / prev - 1) * 100 if prev else None,
                    "ret_1w": ret(5), "ret_1m": ret(21), "ret_3m": ret(63),
                    "pe": last["pe"], "pb": last["pb"], "div_yield": last["div_yield"],
                    "source": "Yahoo Finance" if last["source"] == "yahoo" else "NSE index close file",
                    "freshness": "delayed" if last["source"] == "yahoo" else "end-of-day",
                    "spark": [s["close"] for s in series], "spark_from": _iso(series[0]["date"])})
    return {"as_of": _iso(latest), "source": "NSE index close files (Yahoo Finance where marked)", "freshness": "end-of-day",
            "indices": out}


@router.get("/indices/{name}/bars")
def index_bars(name: str, start: date | None = None) -> dict:
    rows = duck.rows(
        "SELECT date, open, high, low, close, pe, pb, div_yield FROM index_bars WHERE index_name = ? AND date >= ? ORDER BY date",
        [name, start or date(1990, 1, 1)])
    if not rows:
        raise HTTPException(404, f"No history loaded for index '{name}'.")
    return {"name": name, "t": [_iso(r["date"]) for r in rows], "o": [r["open"] for r in rows], "h": [r["high"] for r in rows],
            "l": [r["low"] for r in rows], "c": [r["close"] for r in rows], "pe": [r["pe"] for r in rows],
            "pb": [r["pb"] for r in rows], "source": "NSE index close files"}


@router.get("/market/movers")
def market_movers(limit: int = 10) -> dict:
    """Movers and breadth from the latest end-of-day snapshot (liquid ordinary shares only)."""
    snapshot.ensure()
    meta = duck.one("SELECT as_of FROM snapshot_meta") if duck.scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = 'snapshot_meta'") else None
    n = max(3, min(limit, 30))
    cols = "isin, symbol, name, price, change_pct, market_cap, volume, volume_ratio, delivery_pct, delivery_1m, from_52w_high, traded_value_1m"
    liquid = "instrument = 'equity' AND traded_value_1m >= 1 AND price >= 5 AND last_trade_date = (SELECT max(last_trade_date) FROM screener_snapshot)"

    def top(order: str, extra: str = "TRUE") -> list[dict]:
        return _rows(duck.rows(f"SELECT {cols} FROM screener_snapshot WHERE {liquid} AND {extra} ORDER BY {order} LIMIT {n}"))

    b = duck.one(
        "SELECT count(*) FILTER (WHERE change_pct > 0) AS advances, count(*) FILTER (WHERE change_pct < 0) AS declines, "
        "count(*) FILTER (WHERE change_pct = 0) AS unchanged, "
        "count(*) FILTER (WHERE from_52w_high >= -0.5) AS highs_52w, "
        "count(*) FILTER (WHERE low_52w IS NOT NULL AND price <= low_52w * 1.005) AS lows_52w, count(high_52w) AS with_52w "
        "FROM screener_snapshot WHERE instrument = 'equity' AND last_trade_date = (SELECT max(last_trade_date) FROM screener_snapshot)") or {}
    dma = duck.one(
        "SELECT 100.0 * count(*) FILTER (WHERE s.price > s.dma_50) / NULLIF(count(s.dma_50), 0) AS a50, "
        "100.0 * count(*) FILTER (WHERE s.price > s.dma_200) / NULLIF(count(s.dma_200), 0) AS a200, count(s.dma_200) AS n200 "
        "FROM screener_snapshot s JOIN index_members m ON m.isin = s.isin AND m.index_name = 'Nifty 500'") or {}
    has_52w = bool(b.get("with_52w"))
    notes = []
    if not has_52w:
        notes.append("52-week figures appear once a full year of prices is loaded.")
    if not dma.get("n200"):
        notes.append("200-day breadth appears once 200 sessions of prices are loaded.")
    return {
        "as_of": _iso(meta["as_of"]) if meta else None,
        "universe": "NSE/BSE ordinary shares with average daily traded value of at least Rs 1 crore and price of at least Rs 5",
        "breadth": {"advances": b.get("advances", 0), "declines": b.get("declines", 0), "unchanged": b.get("unchanged", 0),
                    "above_50dma_pct": dma.get("a50"), "above_200dma_pct": dma.get("a200") if dma.get("n200") else None,
                    "highs_52w": b.get("highs_52w") if has_52w else None, "lows_52w": b.get("lows_52w") if has_52w else None},
        "gainers": top("change_pct DESC NULLS LAST", "change_pct IS NOT NULL"),
        "losers": top("change_pct ASC NULLS LAST", "change_pct IS NOT NULL"),
        "volume_shockers": top("volume_ratio DESC NULLS LAST", "volume_ratio IS NOT NULL AND volume_ratio > 2"),
        "delivery_shockers": top("(delivery_pct - delivery_1m) DESC NULLS LAST",
                                 "delivery_pct IS NOT NULL AND delivery_1m IS NOT NULL AND delivery_pct >= 50"),
        "near_highs": top("market_cap DESC NULLS LAST", "from_52w_high >= -1") if has_52w else [],
        "notes": notes,
    }


# ----------------------------------------------------------------------------- screener

class ScreenRequest(BaseModel):
    query: str = Field(max_length=4000)
    columns: list[str] | None = None
    custom_columns: list[str] | None = None
    sort: str | None = None
    descending: bool = True
    limit: int = 500
    offset: int = 0
    include: list[str] | None = None
    format: str = "xlsx"
    title: str | None = None
    as_of: str | None = Field(default=None, max_length=10)       # YYYY-MM-DD: screen as of a past date (point in time)


def _screen_table(req: ScreenRequest) -> dict | None:
    """The point-in-time table for `req.as_of`, or None for today's snapshot."""
    if not req.as_of:
        return None
    try:
        day = date.fromisoformat(req.as_of)
    except ValueError as exc:
        raise HTTPException(422, detail={"message": "The date must look like 2022-03-31."}) from exc
    try:
        return snapshot_pit.ensure(day)
    except snapshot_pit.PitError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from exc


@router.get("/screener/fields")
def screener_field_list() -> dict:
    custom = sqlite.query("SELECT id, name, expression, description FROM custom_ratios ORDER BY name")
    return {"fields": screener_fields.as_dicts(), "default_columns": screener_fields.DEFAULT_COLUMNS, "custom_ratios": custom,
            "operators": [">", "<", ">=", "<=", "=", "!=", "AND", "OR", "NOT", "+", "-", "*", "/", "(", ")"],
            "units_note": "Market cap, sales, profit and other amounts are in Rs crore; ratios in % or times."}


@router.post("/screener/validate")
def screener_validate(req: ScreenRequest) -> dict:
    return engine.validate(req.query)


@router.post("/screener/run")
def screener_run(req: ScreenRequest) -> dict:
    snapshot.ensure()
    try:
        engine.validate_or_raise(req.query)                     # a typo answers at once, before a past date is built
        pit = _screen_table(req)
        result = engine.run(req.query, req.columns, req.sort, req.descending, req.limit, req.offset, req.include,
                            custom_columns=req.custom_columns, table=pit["table"] if pit else "screener_snapshot")
    except QueryError as exc:
        raise HTTPException(422, detail=exc.to_dict()) from exc
    if pit:
        result["as_of"], result["universe"] = pit["as_of"], pit["rows"]
        result["point_in_time"] = {k: v for k, v in pit.items() if k != "table"}
        return result
    meta = duck.one("SELECT as_of, built_at, rows FROM snapshot_meta")
    result["as_of"] = _iso(meta["as_of"]) if meta else None
    result["universe"] = meta["rows"] if meta else 0
    result["point_in_time"] = None
    return result


@router.post("/screener/export")
def screener_export(req: ScreenRequest) -> Response:
    snapshot.ensure()
    try:
        engine.validate_or_raise(req.query)
        pit = _screen_table(req)
        result = engine.run(req.query, req.columns, req.sort, req.descending, engine.MAX_ROWS, 0, req.include,
                            custom_columns=req.custom_columns, table=pit["table"] if pit else "screener_snapshot")
    except QueryError as exc:
        raise HTTPException(422, detail=exc.to_dict()) from exc
    cols = export.screen_columns(result["columns"], result["custom_columns"])
    if req.format == "csv":
        return Response(export.table_csv(cols, result["rows"]), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="screen_results.csv"'})
    meta = duck.one("SELECT as_of FROM snapshot_meta")
    about = [("Query", req.query), ("Matches", str(result["total"])),
             ("Data as of", f"End of day {pit['as_of']}, point in time: only figures filed by then" if pit else
              f"End of day {_iso(meta['as_of'])}" if meta else "—")]
    if pit and pit["unavailable"]:
        about.append(("Not available on that date", ", ".join(u["name"] for u in pit["unavailable"])))
    data = export.table_xlsx(req.title or "Screen results", cols, result["rows"], about)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": 'attachment; filename="screen_results.xlsx"'})


@router.get("/screener/presets")
def screener_presets() -> dict:
    return {"presets": presets.all_presets()}


class ScreenSave(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    query: str = Field(max_length=4000)
    columns: list[str] | None = None
    sort_key: str | None = None
    sort_desc: bool = True
    description: str | None = None


def _screen(row: dict) -> dict:
    row["columns"] = json.loads(row["columns"]) if row.get("columns") else None
    row["sort_desc"] = bool(row.get("sort_desc", 1))
    return row


@router.get("/screens")
def screens_list() -> dict:
    return {"screens": [_screen(r) for r in sqlite.query("SELECT * FROM saved_screens ORDER BY name")]}


@router.post("/screens")
def screens_create(body: ScreenSave) -> dict:
    check = engine.validate(body.query)
    if not check["ok"]:
        raise HTTPException(422, detail=check["error"])
    if sqlite.query("SELECT 1 FROM saved_screens WHERE name = ?", (body.name,)):
        raise HTTPException(409, "A screen with this name already exists.")
    now = sqlite.utcnow()
    cols = json.dumps(body.columns) if body.columns else None
    sid = sqlite.execute(
        "INSERT INTO saved_screens (name, query, columns, sort_key, sort_desc, description, version, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)", (body.name, body.query, cols, body.sort_key, int(body.sort_desc), body.description, now, now))
    sqlite.execute("INSERT INTO saved_screen_versions VALUES (?, 1, ?, ?, ?)", (sid, body.query, cols, now))
    return _screen(sqlite.query("SELECT * FROM saved_screens WHERE id = ?", (sid,))[0])


@router.put("/screens/{screen_id}")
def screens_update(screen_id: int, body: ScreenSave) -> dict:
    rows = sqlite.query("SELECT * FROM saved_screens WHERE id = ?", (screen_id,))
    if not rows:
        raise HTTPException(404, "Screen not found.")
    check = engine.validate(body.query)
    if not check["ok"]:
        raise HTTPException(422, detail=check["error"])
    clash = sqlite.query("SELECT 1 FROM saved_screens WHERE name = ? AND id <> ?", (body.name, screen_id))
    if clash:
        raise HTTPException(409, "A screen with this name already exists.")
    cols = json.dumps(body.columns) if body.columns else None
    now = sqlite.utcnow()
    changed = rows[0]["query"] != body.query or rows[0]["columns"] != cols
    version = rows[0]["version"] + (1 if changed else 0)
    sqlite.execute(
        "UPDATE saved_screens SET name = ?, query = ?, columns = ?, sort_key = ?, sort_desc = ?, description = ?, version = ?, "
        "updated_at = ? WHERE id = ?", (body.name, body.query, cols, body.sort_key, int(body.sort_desc), body.description, version, now, screen_id))
    if changed:
        sqlite.execute("INSERT INTO saved_screen_versions VALUES (?, ?, ?, ?, ?)", (screen_id, version, body.query, cols, now))
    return _screen(sqlite.query("SELECT * FROM saved_screens WHERE id = ?", (screen_id,))[0])


@router.get("/screens/{screen_id}/versions")
def screens_versions(screen_id: int) -> dict:
    return {"versions": sqlite.query(
        "SELECT version, query, saved_at FROM saved_screen_versions WHERE screen_id = ? ORDER BY version DESC", (screen_id,))}


@router.post("/screens/{screen_id}/duplicate")
def screens_duplicate(screen_id: int) -> dict:
    rows = sqlite.query("SELECT * FROM saved_screens WHERE id = ?", (screen_id,))
    if not rows:
        raise HTTPException(404, "Screen not found.")
    src = rows[0]
    name, n = f"{src['name']} (copy)", 2
    while sqlite.query("SELECT 1 FROM saved_screens WHERE name = ?", (name,)):
        name, n = f"{src['name']} (copy {n})", n + 1
    now = sqlite.utcnow()
    sid = sqlite.execute(
        "INSERT INTO saved_screens (name, query, columns, sort_key, sort_desc, description, version, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)", (name, src["query"], src["columns"], src["sort_key"], src["sort_desc"], src["description"], now, now))
    sqlite.execute("INSERT INTO saved_screen_versions VALUES (?, 1, ?, ?, ?)", (sid, src["query"], src["columns"], now))
    return _screen(sqlite.query("SELECT * FROM saved_screens WHERE id = ?", (sid,))[0])


@router.delete("/screens/{screen_id}")
def screens_delete(screen_id: int) -> dict:
    sqlite.execute("DELETE FROM saved_screens WHERE id = ?", (screen_id,))
    return {"deleted": True}


class RatioSave(BaseModel):
    name: str = Field(min_length=2, max_length=60, pattern=r"^[A-Za-z][A-Za-z0-9 _%/&.\-]*$")
    expression: str = Field(max_length=1000)
    description: str | None = None


@router.post("/custom-ratios")
def custom_ratio_create(body: RatioSave) -> dict:
    if screener_fields.normalise(body.name) in screener_fields.alias_index():
        raise HTTPException(409, "This name is already used by a built-in field. Choose another name.")
    if body.name.lower() in ("and", "or", "not"):
        raise HTTPException(422, "AND, OR and NOT cannot be used as names.")
    others = {k: v for k, v in engine.custom_ratios().items() if k != body.name}
    try:
        compile_expression(body.expression, others)
    except QueryError as exc:
        raise HTTPException(422, detail=exc.to_dict()) from exc
    sqlite.execute(
        "INSERT INTO custom_ratios (name, expression, description, created_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(name) DO UPDATE SET expression = excluded.expression, description = excluded.description",
        (body.name, body.expression, body.description, sqlite.utcnow()))
    return {"saved": True}


@router.delete("/custom-ratios/{ratio_id}")
def custom_ratio_delete(ratio_id: int) -> dict:
    sqlite.execute("DELETE FROM custom_ratios WHERE id = ?", (ratio_id,))
    return {"deleted": True}


# ----------------------------------------------------------------------------- watchlists

class WatchlistBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    color: str | None = None
    columns: list[str] | None = None


class ItemBody(BaseModel):
    isin: str | None = None
    note: str | None = Field(default=None, max_length=2000)
    tag_color: str | None = None


class OrderBody(BaseModel):
    isins: list[str]


def _watchlists() -> list[dict]:
    rows = sqlite.query(
        "SELECT w.*, (SELECT count(*) FROM watchlist_items i WHERE i.watchlist_id = w.id) AS items "
        "FROM watchlists w ORDER BY w.position, w.id")
    for r in rows:
        r["columns"] = json.loads(r["columns"]) if r["columns"] else None
    return rows


@router.get("/watchlists")
def watchlists_list() -> dict:
    return {"watchlists": _watchlists()}


@router.post("/watchlists")
def watchlists_create(body: WatchlistBody) -> dict:
    if not body.name:
        raise HTTPException(422, "Give the watchlist a name.")
    if sqlite.query("SELECT 1 FROM watchlists WHERE name = ?", (body.name,)):
        raise HTTPException(409, "A watchlist with this name already exists.")
    pos = (sqlite.query("SELECT COALESCE(max(position), -1) + 1 AS p FROM watchlists")[0]["p"])
    wid = sqlite.execute("INSERT INTO watchlists (name, color, position, created_at) VALUES (?, ?, ?, ?)",
                         (body.name, body.color, pos, sqlite.utcnow()))
    return next(w for w in _watchlists() if w["id"] == wid)


@router.patch("/watchlists/{wid}")
def watchlists_update(wid: int, body: WatchlistBody) -> dict:
    if not sqlite.query("SELECT 1 FROM watchlists WHERE id = ?", (wid,)):
        raise HTTPException(404, "Watchlist not found.")
    if body.name is not None:
        if sqlite.query("SELECT 1 FROM watchlists WHERE name = ? AND id <> ?", (body.name, wid)):
            raise HTTPException(409, "A watchlist with this name already exists.")
        sqlite.execute("UPDATE watchlists SET name = ? WHERE id = ?", (body.name, wid))
    if body.color is not None:
        sqlite.execute("UPDATE watchlists SET color = ? WHERE id = ?", (body.color, wid))
    if body.columns is not None:
        cols = [c for c in body.columns if c in screener_fields.FIELDS]
        sqlite.execute("UPDATE watchlists SET columns = ? WHERE id = ?", (json.dumps(cols), wid))
    return next(w for w in _watchlists() if w["id"] == wid)


@router.delete("/watchlists/{wid}")
def watchlists_delete(wid: int) -> dict:
    sqlite.execute("DELETE FROM watchlist_items WHERE watchlist_id = ?", (wid,))
    sqlite.execute("DELETE FROM watchlists WHERE id = ?", (wid,))
    return {"deleted": True}


WATCH_DEFAULT_COLUMNS = ["price", "change_pct", "market_cap", "pe", "roce", "return_1m", "return_1y", "from_52w_high",
                         "rs_rank", "delivery_1w"]


@router.get("/watchlists/{wid}/table")
def watchlists_table(wid: int) -> dict:
    lists = [w for w in _watchlists() if w["id"] == wid]
    if not lists:
        raise HTTPException(404, "Watchlist not found.")
    wl = lists[0]
    items = sqlite.query("SELECT isin, position, tag_color, note, added_at FROM watchlist_items WHERE watchlist_id = ? "
                         "ORDER BY position, added_at", (wid,))
    cols = [c for c in (wl["columns"] or WATCH_DEFAULT_COLUMNS) if c in screener_fields.FIELDS and c not in ("symbol", "name")]
    snapshot.ensure()
    data: dict[str, dict] = {}
    if items:
        select = ", ".join(f'"{c}"' for c in cols)
        marks = ", ".join("?" for _ in items)
        for r in duck.rows(f'SELECT isin, symbol, name, exchange, basis, last_trade_date, {select} FROM screener_snapshot '
                           f"WHERE isin IN ({marks})", [i["isin"] for i in items]):
            data[r["isin"]] = r
    rows = []
    for it in items:
        snap = data.get(it["isin"])
        if snap is None:
            sec = duck.one("SELECT nse_symbol, bse_code, name FROM securities WHERE isin = ?", [it["isin"]]) or {}
            snap = {"isin": it["isin"], "symbol": sec.get("nse_symbol") or sec.get("bse_code") or it["isin"], "name": sec.get("name"),
                    "not_in_snapshot": True}
        rows.append({**{k: _iso(v) for k, v in snap.items()}, "tag_color": it["tag_color"], "note": it["note"],
                     "added_at": it["added_at"], "position": it["position"]})
    meta = duck.one("SELECT as_of FROM snapshot_meta")
    return {"watchlist": wl, "columns": cols, "rows": rows, "as_of": _iso(meta["as_of"]) if meta else None}


@router.post("/watchlists/{wid}/items")
def watchlists_add(wid: int, body: ItemBody) -> dict:
    if not sqlite.query("SELECT 1 FROM watchlists WHERE id = ?", (wid,)):
        raise HTTPException(404, "Watchlist not found.")
    isin = _isin(body.isin or "")
    pos = sqlite.query("SELECT COALESCE(max(position), -1) + 1 AS p FROM watchlist_items WHERE watchlist_id = ?", (wid,))[0]["p"]
    sqlite.execute("INSERT OR IGNORE INTO watchlist_items (watchlist_id, isin, position, tag_color, note, added_at) "
                   "VALUES (?, ?, ?, ?, ?, ?)", (wid, isin, pos, body.tag_color, body.note, sqlite.utcnow()))
    return {"added": True, "isin": isin}


@router.patch("/watchlists/{wid}/items/{isin}")
def watchlists_item_update(wid: int, isin: str, body: ItemBody) -> dict:
    if body.note is not None:
        sqlite.execute("UPDATE watchlist_items SET note = ? WHERE watchlist_id = ? AND isin = ?", (body.note, wid, isin))
    if body.tag_color is not None:
        sqlite.execute("UPDATE watchlist_items SET tag_color = ? WHERE watchlist_id = ? AND isin = ?",
                       (body.tag_color or None, wid, isin))
    return {"updated": True}


@router.delete("/watchlists/{wid}/items/{isin}")
def watchlists_remove(wid: int, isin: str) -> dict:
    sqlite.execute("DELETE FROM watchlist_items WHERE watchlist_id = ? AND isin = ?", (wid, isin))
    return {"removed": True}


@router.put("/watchlists/{wid}/order")
def watchlists_order(wid: int, body: OrderBody) -> dict:
    for pos, isin in enumerate(body.isins):
        sqlite.execute("UPDATE watchlist_items SET position = ? WHERE watchlist_id = ? AND isin = ?", (pos, wid, isin))
    return {"ordered": True}


@router.get("/watchlists/membership/{ident}")
def watchlists_membership(ident: str) -> dict:
    isin = _isin(ident)
    ids = [r["watchlist_id"] for r in sqlite.query("SELECT watchlist_id FROM watchlist_items WHERE isin = ?", (isin,))]
    return {"isin": isin, "watchlist_ids": ids}


# ----------------------------------------------------------------------------- import

@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...)) -> dict:
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "File is larger than 25 MB.")
    try:
        return fundamentals_import.preview(data, file.filename or "upload.csv")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(422, f"This file could not be read: {exc}") from exc


class ImportCommit(BaseModel):
    token: str
    isin: str
    basis: str = "C"
    unit: str = "crore"
    overrides: dict[str, dict[str, str | None]] | None = None
    period_types: dict[str, str] | None = None


@router.post("/import/commit")
def import_commit(body: ImportCommit) -> dict:
    try:
        result = fundamentals_import.commit(body.token, _isin(body.isin), body.basis, body.unit, body.overrides, body.period_types)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    result["snapshot_rows"] = snapshot.rebuild()
    search.invalidate()
    return result


# ----------------------------------------------------------------------------- data management

@router.get("/data/overview")
def data_overview() -> dict:
    def stat(sql: str):
        return duck.one(sql) or {}

    bars = duck.rows("SELECT exchange, count(*) AS rows, count(DISTINCT isin) AS securities, min(date) AS first, max(date) AS last, "
                     "max(retrieved_at) AS retrieved FROM price_bars GROUP BY exchange")
    by_ex = {b["exchange"]: b for b in bars}
    fund = duck.rows("SELECT source, count(*) AS rows, count(DISTINCT isin) AS companies, min(period_end) AS first, "
                     "max(period_end) AS last, max(retrieved_at) AS retrieved FROM fundamentals GROUP BY source")
    last_run = {r["job"]: r for r in duck.rows(
        "SELECT job, max(finished_at) AS finished FROM ingest_runs WHERE status IN ('ok', 'partial') GROUP BY job")}

    def src(key, name, label, licence, rows, coverage, first, last, retrieved, note=""):
        return {"key": key, "name": name, "label": label, "licence": licence, "rows": rows, "coverage": coverage,
                "first": _iso(first), "last": _iso(last), "retrieved_at": _iso(retrieved), "note": note,
                "status": "ok" if rows else "empty"}

    n, b = by_ex.get("NSE", {}), by_ex.get("BSE", {})
    m = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM mcap_daily")
    ca = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, min(ex_date) AS first, max(ex_date) AS last, max(retrieved_at) AS r FROM corporate_actions")
    ix = stat("SELECT count(*) AS rows, count(DISTINCT index_name) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM index_bars WHERE source <> 'yahoo'")
    ys = stat("SELECT count(*) AS rows, count(DISTINCT index_name) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM index_bars WHERE source = 'yahoo'")
    sm = stat("SELECT count(*) AS rows, count(nse_symbol) AS nse, count(bse_code) AS bse, max(retrieved_at) AS r FROM securities")
    im = stat("SELECT count(*) AS rows, count(DISTINCT index_name) AS n, max(retrieved_at) AS r FROM index_members")
    bm = stat("SELECT count(*) AS rows, min(meeting_date) AS first, max(meeting_date) AS last, max(retrieved_at) AS r FROM board_meetings")
    deliv = duck.scalar("SELECT count(deliv_pct) FROM price_bars WHERE exchange = 'NSE'") or 0
    sources = [
        src("nse_bars", "NSE daily prices (bhavcopy)", "end-of-day", "official", n.get("rows", 0), f"{n.get('securities', 0)} securities",
            n.get("first"), n.get("last"), n.get("retrieved")),
        src("nse_delivery", "NSE delivery quantity and %", "end-of-day", "official", deliv, "published from 2020", None, n.get("last"), n.get("retrieved")),
        src("bse_bars", "BSE daily prices (bhavcopy)", "end-of-day", "official", b.get("rows", 0), f"{b.get('securities', 0)} securities",
            b.get("first"), b.get("last"), b.get("retrieved"), "UDiFF format, available from July 2024."),
        src("mcap", "Shares outstanding and market cap (NSE)", "end-of-day", "official", m.get("rows", 0), f"{m.get('n', 0)} securities",
            m.get("first"), m.get("last"), m.get("r")),
        src("actions", "Corporate actions (NSE)", "end-of-day", "official", ca.get("rows", 0), f"{ca.get('n', 0)} securities",
            ca.get("first"), ca.get("last"), ca.get("r"), "Splits, bonuses and consolidations adjust prices."),
        src("indices", "Index closes, P/E, P/B, yield (NSE)", "end-of-day", "official", ix.get("rows", 0), f"{ix.get('n', 0)} indices",
            ix.get("first"), ix.get("last"), ix.get("r")),
        src("master", "Security master (NSE list + bhavcopies)", "end-of-day", "official", sm.get("rows", 0),
            f"{sm.get('nse', 0)} NSE, {sm.get('bse', 0)} BSE", None, None, sm.get("r")),
        src("index_lists", "Index constituents and NSE industry", "end-of-day", "official", im.get("rows", 0), f"{im.get('n', 0)} indices",
            None, None, im.get("r")),
        src("yahoo_series", "Sensex, USD/INR, Brent crude (Yahoo Finance)", "delayed", "unofficial aggregator", ys.get("rows", 0),
            f"{ys.get('n', 0)} series", ys.get("first"), ys.get("last"), ys.get("r"), SERIES_SOURCE_NOTE),
        src("board_meetings", "Board meeting notices (NSE)", "end-of-day", "official", bm.get("rows", 0), "", bm.get("first"), bm.get("last"), bm.get("r")),
    ]
    sh = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, min(period_end) AS first, max(period_end) AS last, max(retrieved_at) AS r FROM shareholding")
    pl = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, min(as_of) AS first, max(as_of) AS last, max(retrieved_at) AS r FROM promoter_pledge")
    sg = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, min(period_end) AS first, max(period_end) AS last, max(retrieved_at) AS r FROM fundamental_details")
    an = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, CAST(min(broadcast_at) AS DATE) AS first, CAST(max(broadcast_at) AS DATE) AS last, max(retrieved_at) AS r FROM announcements")
    cr = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, min(rated_on) AS first, max(rated_on) AS last, max(retrieved_at) AS r FROM credit_ratings")
    nw = stat("SELECT count(*) AS rows, CAST(min(published_at) AS DATE) AS first, CAST(max(published_at) AS DATE) AS last, max(retrieved_at) AS r FROM news_items")
    rf = stat("SELECT count(*) FILTER (WHERE status = 'loaded') AS loaded, count(*) FILTER (WHERE status = 'rejected') AS rejected, count(DISTINCT isin) AS n FROM result_filings")
    sources += [
        src("segments", "Segments and schedules (NSE results XBRL)", "end-of-day", "official", sg.get("rows", 0), f"{sg.get('n', 0)} companies",
            sg.get("first"), sg.get("last"), sg.get("r")),
        src("shareholding", "Shareholding pattern (NSE filings)", "end-of-day", "official", sh.get("rows", 0), f"{sh.get('n', 0)} companies",
            sh.get("first"), sh.get("last"), sh.get("r")),
        src("pledge", "Promoter pledge (NSE disclosures)", "end-of-day", "official", pl.get("rows", 0), f"{pl.get('n', 0)} companies",
            pl.get("first"), pl.get("last"), pl.get("r")),
        src("announcements", "Exchange announcements (NSE)", "end-of-day", "official", an.get("rows", 0), f"{an.get('n', 0)} companies",
            an.get("first"), an.get("last"), an.get("r"), "Subject, text, broadcast time (IST) and a link to the original."),
        src("ratings", "Credit-rating disclosures (NSE)", "end-of-day", "official", cr.get("rows", 0), f"{cr.get('n', 0)} companies matched",
            cr.get("first"), cr.get("last"), cr.get("r")),
        src("news", "News headlines (RSS)", "delayed", "public RSS feeds", nw.get("rows", 0), "headlines and links only",
            nw.get("first"), nw.get("last"), nw.get("r"), "Google News by company name, Economic Times, Business Standard. No article text is stored."),
    ]
    po = stat("SELECT count(*) AS rows, count(DISTINCT date) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM participant_oi")
    oo = stat("SELECT count(*) AS rows, count(DISTINCT date) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM option_oi_daily")
    fd = stat("SELECT count(*) AS rows, count(DISTINCT date) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM fii_dii_cash")
    sv = stat("SELECT count(*) AS rows, count(DISTINCT symbol) AS n, min(first_seen) AS first, max(last_seen) AS last, max(retrieved_at) AS r FROM surveillance")
    dl = stat("SELECT count(*) AS rows, count(DISTINCT symbol) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM deals")
    it = stat("SELECT count(*) AS rows, count(DISTINCT isin) AS n, CAST(min(broadcast_at) AS DATE) AS first, CAST(max(broadcast_at) AS DATE) AS last, max(retrieved_at) AS r FROM insider_trades")
    sa = stat("SELECT count(*) AS rows, count(DISTINCT symbol) AS n, CAST(min(broadcast_at) AS DATE) AS first, CAST(max(broadcast_at) AS DATE) AS last, max(retrieved_at) AS r FROM sast_disclosures")
    ip = stat("SELECT count(*) AS rows, min(open_date) AS first, max(open_date) AS last, max(retrieved_at) AS r FROM ipo_issues")
    hl = stat("SELECT count(*) AS rows, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM market_holidays WHERE segment = 'CM'")
    tp = stat("SELECT count(*) AS rows, count(DISTINCT series_id) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM tracker_points WHERE status = 'reported'")
    ti = stat("SELECT count(*) AS rows, count(DISTINCT series_id) AS n, min(date) AS first, max(date) AS last, max(retrieved_at) AS r FROM tracker_points WHERE status = 'imported'")
    sources += [
        src("participant_oi", "Participant-wise F&O open interest (NSE)", "end-of-day", "official", po.get("rows", 0), f"{po.get('n', 0)} sessions",
            po.get("first"), po.get("last"), po.get("r"), "History: run 'Market Pulse history'. Feeds the FII futures reading of the mood gauge."),
        src("option_oi", "Index option open interest (NSE F&O bhavcopy)", "end-of-day", "official", oo.get("rows", 0), f"{oo.get('n', 0)} sessions",
            oo.get("first"), oo.get("last"), oo.get("r"), "Only open interest per index is kept (the 1 MB daily file is not stored). Feeds the put-call ratio."),
        src("fii_dii", "FII/DII cash market activity (NSE)", "end-of-day", "official", fd.get("rows", 0), f"{fd.get('n', 0)} days",
            fd.get("first"), fd.get("last"), fd.get("r"), "Provisional. NSE publishes only the latest day, so history builds up from the first evening."),
        src("surveillance", "ASM and GSM surveillance lists (NSE)", "end-of-day", "official", sv.get("rows", 0), f"{sv.get('n', 0)} stocks",
            sv.get("first"), sv.get("last"), sv.get("r"), "Additions and removals are tracked from the first fetch."),
        src("deals", "Bulk, block and short deals (NSE)", "end-of-day", "official", dl.get("rows", 0), f"{dl.get('n', 0)} stocks",
            dl.get("first"), dl.get("last"), dl.get("r"), "NSE's historical deals listing refuses automated requests; history builds up daily."),
        src("insider", "Insider trades, PIT (NSE, per company)", "end-of-day", "official", it.get("rows", 0), f"{it.get('n', 0)} companies",
            it.get("first"), it.get("last"), it.get("r"), "Fetched for watchlist companies each evening and on Refresh; the market-wide listing returns nothing."),
        src("sast", "Takeover disclosures, SAST Reg. 29 (NSE)", "end-of-day", "official", sa.get("rows", 0), f"{sa.get('n', 0)} companies",
            sa.get("first"), sa.get("last"), sa.get("r")),
        src("ipos", "IPOs: open, upcoming and recent (NSE)", "end-of-day", "official", ip.get("rows", 0), "", ip.get("first"), ip.get("last"), ip.get("r")),
        src("holidays", "Trading holidays (NSE)", "end-of-day", "official", hl.get("rows", 0), "equities segment", hl.get("first"), hl.get("last"), hl.get("r")),
        src("official_stats", "Industrial production, IIP (MoSPI API)", "official statistics", "official", tp.get("rows", 0), f"{tp.get('n', 0)} series",
            tp.get("first"), tp.get("last"), tp.get("r"), "Monthly, base 2022-23. CPI's 2024-base series is not offered by the API yet: import it."),
        src("tracker_imports", "Tracker series I imported", "imported", "my own files", ti.get("rows", 0), f"{ti.get('n', 0)} series",
            ti.get("first"), ti.get("last"), ti.get("r")),
    ]
    labels = {"yahoo": ("Fundamentals: Yahoo Finance (fallback)", "delayed", "unofficial aggregator"),
              "import:screener": ("Fundamentals: my Screener.in exports", "imported", "my own files"),
              "import:file": ("Fundamentals: my CSV/Excel files", "imported", "my own files"),
              "nse_xbrl": ("Fundamentals: NSE results filings (XBRL)", "end-of-day", "official"),
              "nse_results": ("Fundamentals: NSE results viewer (years before XBRL, P&L only)", "end-of-day", "official"),
              "demo": ("Demonstration dataset", "demo", "not real data")}
    for f in fund:
        name, label, licence = labels.get(f["source"], (f"Fundamentals: {f['source']}", "imported", ""))
        sources.append(src(f"fund:{f['source']}", name, label, licence, f["rows"], f"{f['companies']} companies", f["first"],
                           f["last"], f["retrieved"]))
    if not any(f["source"] == "nse_xbrl" for f in fund):
        sources.append(src("fund:nse_xbrl", "Fundamentals: NSE results filings (XBRL)", "end-of-day", "official", 0, "", None, None, None,
                           "Nothing loaded yet. Run 'Load results, shareholding and pledge from NSE filings', or press Refresh on a company."))
    for item in sources:
        if item["key"] == "fund:nse_xbrl":
            item["note"] = (f"{rf.get('loaded', 0)} filings parsed for {rf.get('n', 0)} companies; {rf.get('rejected', 0)} held back "
                            "(see quarantine). BSE's filings API refuses automated access and is not used.")
    sources.append({**src("estimates", "Consensus estimates", "n/a", "licensed providers only", 0, "", None, None, None,
                          "No provider configured; estimate-based features are switched off rather than filled with made-up numbers."),
                    "status": "off"})
    return _json_safe({
        "sources": sources, "providers": provider_descriptions(), "last_runs": {k: _iso(v["finished"]) for k, v in last_run.items()},
        "labels": {"live": "streamed from a licensed feed (none configured)", "delayed": "from an aggregator, not exchange-timed",
                   "end-of-day": "official exchange end-of-day files", "imported": "from files I imported",
                   "demo": "demonstration data, never mixed with real data"},
        "data_dir": str(config.data_dir()), "schedule": f"Daily at {config.EOD_JOB_TIME.strftime('%H:%M')} IST, plus catch-up on launch",
    })


@router.get("/data/runs")
def data_runs(limit: int = 40) -> dict:
    return {"runs": _rows(duck.rows("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT ?", [max(1, min(limit, 200))]))}


@router.get("/data/quarantine")
def data_quarantine(limit: int = 100) -> dict:
    rows = duck.rows("SELECT id, dataset, source, file, raw, reason, created_at, resolved FROM quarantine "
                     "WHERE NOT resolved ORDER BY id DESC LIMIT ?", [max(1, min(limit, 500))])
    summary = duck.rows("SELECT dataset, reason, count(*) AS rows FROM quarantine WHERE NOT resolved GROUP BY ALL ORDER BY rows DESC")
    return {"rows": _rows(rows), "summary": summary}


@router.post("/data/quarantine/{qid}/resolve")
def data_quarantine_resolve(qid: int) -> dict:
    duck.cursor().execute("UPDATE quarantine SET resolved = TRUE WHERE id = ?", [qid])
    return {"resolved": True}


@router.get("/data/quality")
def data_quality() -> dict:
    return _json_safe({"checks": quality.run_checks(), "checked_at": datetime.now(config.IST).isoformat()})


@router.get("/data/revisions")
def data_revisions(limit: int = 50) -> dict:
    lim = max(1, min(limit, 500))
    prices = duck.rows(
        "SELECT r.*, s.nse_symbol AS symbol FROM price_bar_revisions r LEFT JOIN securities s USING (isin) ORDER BY revised_at DESC LIMIT ?", [lim])
    facts = duck.rows(
        "SELECT r.*, s.nse_symbol AS symbol FROM fundamental_revisions r LEFT JOIN securities s USING (isin) ORDER BY revised_at DESC LIMIT ?", [lim])
    return _json_safe({"prices": prices, "fundamentals": facts})


class JobRequest(BaseModel):
    params: dict = Field(default_factory=dict)


JOB_PARAMS = {"backfill": {"years"}, "load_cached": {"years"}, "yahoo_fundamentals": {"universe", "limit", "max_age_days"},
              "nse_filings": {"universe", "limit", "max_age_days"}, "announcements": {"days"}, "market_history": {"years"},
              "alerts": {"alert_id"}}

SERIES_SOURCE_NOTE = "Sensex, USD/INR and Brent crude are not in the NSE files; they come from Yahoo Finance and are marked delayed."


@router.get("/data/jobs")
def data_jobs() -> dict:
    return jobs.runner.status()


@router.post("/data/jobs/{name}")
def data_job_start(name: str, body: JobRequest | None = None) -> dict:
    if name not in jobs.JOBS:
        raise HTTPException(404, "Unknown job.")
    params = {k: v for k, v in ((body.params if body else {}) or {}).items() if k in JOB_PARAMS.get(name, set())}
    return jobs.runner.submit(name, **params).public()


@router.post("/data/jobs/{name}/cancel")
def data_job_cancel(name: str) -> dict:
    return {"cancelled": jobs.runner.cancel(name)}


# ----------------------------------------------------------------------------- settings, brands

DEFAULT_SETTINGS = {
    "theme": "system", "accent": "indigo", "number_format": "indian", "colorblind": False, "density": "compact",
    "default_basis": "C", "menubar_watchlist": None, "alert_notifications": True, "menubar_mood": True,
}


@router.get("/settings")
def settings_get() -> dict:
    return {**DEFAULT_SETTINGS, **{k: v for k, v in sqlite.all_settings().items() if k in DEFAULT_SETTINGS}}


@router.put("/settings")
def settings_put(body: dict) -> dict:
    for k, v in body.items():
        if k in DEFAULT_SETTINGS:
            sqlite.set_setting(k, v)
    return settings_get()


class BrandBody(BaseModel):
    brand: str = Field(min_length=1, max_length=60)
    isin: str


@router.get("/brands")
def brands_list() -> dict:
    rows = sqlite.query("SELECT brand, isin FROM brands ORDER BY brand")
    names = {r["isin"]: r for r in duck.rows("SELECT isin, nse_symbol, name FROM securities")}
    return {"brands": [{**r, "symbol": names.get(r["isin"], {}).get("nse_symbol"), "name": names.get(r["isin"], {}).get("name")} for r in rows]}


@router.post("/brands")
def brands_add(body: BrandBody) -> dict:
    sqlite.execute("INSERT OR IGNORE INTO brands (brand, isin) VALUES (?, ?)", (body.brand.strip(), _isin(body.isin)))
    return {"added": True}


@router.delete("/brands")
def brands_delete(brand: str, isin: str) -> dict:
    sqlite.execute("DELETE FROM brands WHERE brand = ? AND isin = ?", (brand, isin))
    return {"deleted": True}


# ----------------------------------------------------------------------------- native shell

def _menubar_extras(settings: dict) -> dict:
    """Market Mood, recent alerts and the notifications waiting for the Mac shell to show."""
    from ..services import alerts as alert_service
    from ..services import pulse as pulse_service

    out: dict = {"alerts": alert_service.menu_items(), "notifications": []}
    if settings.get("alert_notifications", True):
        out["notifications"] = alert_service.pending_notifications()
    if settings.get("menubar_mood", True):
        out["mood"] = pulse_service.mood_brief()
    return out


@router.get("/native/menubar")
def menubar() -> dict:
    nifty = duck.rows("SELECT date, close FROM index_bars WHERE index_name = 'Nifty 50' ORDER BY date DESC LIMIT 2")
    settings = settings_get()
    extras = _menubar_extras(settings)
    if not nifty:
        return {"title": "Market Lens", "as_of": None, "freshness": "end-of-day", "items": [], "colorblind": settings["colorblind"], **extras}
    last = nifty[0]
    change = (last["close"] / nifty[1]["close"] - 1) * 100 if len(nifty) > 1 else None
    arrow = "" if change is None else ("▲" if change >= 0 else "▼")
    title = f"NIFTY {last['close']:,.0f} {arrow}{abs(change):.2f}%" if change is not None else f"NIFTY {last['close']:,.0f}"
    wid = settings.get("menubar_watchlist")
    lists = sqlite.query("SELECT id, name FROM watchlists ORDER BY position, id")
    chosen = next((w for w in lists if w["id"] == wid), lists[0] if lists else None)
    items = []
    if chosen:
        isins = [r["isin"] for r in sqlite.query(
            "SELECT isin FROM watchlist_items WHERE watchlist_id = ? ORDER BY position LIMIT 15", (chosen["id"],))]
        if isins and duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'"):
            marks = ", ".join("?" for _ in isins)
            found = {r["isin"]: r for r in duck.rows(
                f"SELECT isin, symbol, name, price, change_pct FROM screener_snapshot WHERE isin IN ({marks})", isins)}
            items = [found[i] for i in isins if i in found]
    return _json_safe({"title": title, "as_of": _iso(last["date"]), "freshness": "end-of-day", "watchlist": chosen["name"] if chosen else None,
                       "items": items, "colorblind": settings["colorblind"], **extras})


class NotificationAck(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=500)
    via: str | None = Field(default=None, max_length=40)


@router.post("/native/notifications/ack")
def notifications_ack(body: NotificationAck) -> dict:
    """The Mac shell has shown these alert notifications (or tried to): do not show them again."""
    from ..services import alerts as alert_service

    return {"acknowledged": alert_service.ack_notifications(body.ids, body.via)}


# ----------------------------------------------------------------------------- PEAD research (Phase 3)

def _watchlist_isins(watchlist: int | None) -> set[str] | None:
    if watchlist is None:
        return None
    if not sqlite.query("SELECT 1 FROM watchlists WHERE id = ?", (watchlist,)):
        raise HTTPException(404, "No such watchlist.")
    return {r["isin"] for r in sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ?", (watchlist,))}


@router.get("/pead/status")
def pead_status() -> dict:
    return pead_service.status()


@router.get("/pead/scanner")
def pead_scanner(screen: str = "recent", sessions: int = Query(60, ge=1, le=130), watchlist: int | None = None) -> dict:
    if screen not in pead_service.SCREENS:
        raise HTTPException(400, f"Unknown screen '{screen}'.")
    return pead_service.scanner(screen, sessions, _watchlist_isins(watchlist))


@router.get("/pead/events")
def pead_events(id: str | None = None, q: str | None = Query(None, max_length=40), limit: int = Query(300, ge=1, le=2000),
                offset: int = Query(0, ge=0)) -> dict:
    return pead_service.events(_isin(id) if id else None, limit, offset, q)


@router.get("/pead/events/{event_id}")
def pead_event(event_id: str) -> dict:
    detail = pead_service.event_detail(event_id)
    if not detail:
        raise HTTPException(404, "No such result event.")
    return detail


class StudyRequest(BaseModel):
    model: str = "mkt"
    pre: int = -10
    post: int = 60
    group: str = "sign"
    sign_threshold: float = 0.0
    start: date | None = None
    end: date | None = None
    sue_min: float | None = None
    sue_max: float | None = None
    mcap_min_cr: float | None = None
    mcap_max_cr: float | None = None
    timing: list[str] = Field(default_factory=list)
    basis: str = "any"
    exclude_lenders: bool = False
    watchlist: int | None = None


@router.post("/pead/study")
def pead_study(req: StudyRequest) -> dict:
    spec = req.model_dump()
    isins = _watchlist_isins(req.watchlist)
    if isins is not None:
        spec["isins"] = sorted(isins)
    return pead_service.study(spec)


@router.get("/pead/calendar")
def pead_calendar(days: int = Query(45, ge=1, le=120), watchlist: int | None = None) -> dict:
    return pead_service.calendar(days, _watchlist_isins(watchlist))


@router.get("/pead/weights")
def pead_weights_get() -> dict:
    from ..calc import pead as pead_calc

    return {"weights": pead_service.weights(), "defaults": pead_calc.DEFAULT_PEAD_WEIGHTS,
            "components": pead_calc.PEAD_COMPONENTS, "preset": pead_service.preset(), "preset_defaults": pead_service.DEFAULT_PRESET}


@router.put("/pead/weights")
def pead_weights_put(body: dict) -> dict:
    return {"weights": pead_service.save_weights(body.get("weights") or {}),
            "preset": pead_service.save_preset(body["preset"]) if isinstance(body.get("preset"), dict) else pead_service.preset()}


@router.delete("/pead/weights")
def pead_weights_reset() -> dict:
    sqlite.execute("DELETE FROM settings WHERE key IN ('pead_weights', 'pead_preset')")
    return pead_weights_get()


# ----------------------------------------------------------------------------- backtests (Phase 3)

@router.get("/backtests/defaults")
def backtest_defaults() -> dict:
    return backtest_service.defaults()


class StrategyBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    spec: dict


@router.get("/backtests/strategies")
def backtest_strategies() -> dict:
    return {"strategies": backtest_service.strategies()}


@router.post("/backtests/strategies")
def backtest_strategy_create(body: StrategyBody) -> dict:
    try:
        return backtest_service.save_strategy(body.name, body.spec)
    except backtest_service.SpecError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/backtests/strategies/{sid}")
def backtest_strategy_update(sid: int, body: StrategyBody) -> dict:
    try:
        return backtest_service.save_strategy(body.name, body.spec, sid)
    except backtest_service.SpecError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/backtests/strategies/{sid}/versions")
def backtest_strategy_versions(sid: int) -> dict:
    return {"versions": backtest_service.strategy_versions(sid)}


@router.delete("/backtests/strategies/{sid}")
def backtest_strategy_delete(sid: int) -> dict:
    backtest_service.delete_strategy(sid)
    return {"ok": True}


class RunBody(BaseModel):
    spec: dict | None = None
    strategy_id: int | None = None
    version: int | None = None


@router.post("/backtests/run")
def backtest_run(body: RunBody) -> dict:
    spec, name = body.spec, None
    if body.strategy_id is not None:
        rows = sqlite.query("SELECT s.name, v.spec, v.version FROM strategies s JOIN strategy_versions v ON v.strategy_id = s.id "
                            "WHERE s.id = ? AND v.version = coalesce(?, s.version)", (body.strategy_id, body.version))
        if not rows:
            raise HTTPException(404, "No such strategy version.")
        spec, name = json.loads(rows[0]["spec"]), rows[0]["name"]
        body.version = rows[0]["version"]
    if not spec:
        raise HTTPException(400, "Give a strategy or a specification to run.")
    try:
        return _json_safe(backtest_service.run(spec, save=True, strategy_id=body.strategy_id, version=body.version, name=name))
    except backtest_service.SpecError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/backtests/runs")
def backtest_runs(limit: int = Query(50, ge=1, le=500)) -> dict:
    return {"runs": backtest_service.runs(limit)}


@router.get("/backtests/runs/{rid}")
def backtest_run_get(rid: int) -> dict:
    res = backtest_service.get_run(rid)
    if not res:
        raise HTTPException(404, "No such backtest run.")
    return res


@router.delete("/backtests/runs/{rid}")
def backtest_run_delete(rid: int) -> dict:
    backtest_service.delete_run(rid)
    return {"ok": True}

