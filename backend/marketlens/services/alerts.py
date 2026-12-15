"""Alert engine.

A rule watches one stock, a watchlist, a saved screen or the market. Three kinds of rule:

* level rules (price above a level, RSI above 70, Market Mood in Extreme Fear ...) fire when the
  condition becomes true, and again only after it has been false;
* daily rules (a 5% move, a volume spike, a moving-average cross, a new 52-week high ...) fire at most
  once per stock per session, for the latest session only;
* new-item rules (an announcement, a result, a bulk deal, an insider trade, a new screen match ...) fire
  once per new item published after the rule was created.

Everything runs on end-of-day data after the evening update (or on "Check now"). Each event keeps the
numbers that triggered it, their period and source. Notifications are queued here and delivered by the
Mac shell (it polls /api/native/menubar); in a browser they appear in the app only.
"""
from __future__ import annotations

import json
import logging
import math
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .. import config
from ..db import duck, sqlite

log = logging.getLogger("marketlens.alerts")

SCOPES = ("stock", "watchlist", "screen", "market")
NOTIFY_MAX_AGE_DAYS = 3
MAX_FIRES_PER_RUN = 200


def _now() -> str:
    return sqlite.utcnow()


def _f(v) -> float | None:
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _fmt_price(v: float | None) -> str:
    return "—" if v is None else f"Rs {v:,.2f}"


def _fmt_pct(v: float | None, signed: bool = True) -> str:
    if v is None:
        return "—"
    return f"{v:+.2f}%" if signed else f"{v:.2f}%"


@dataclass
class Param:
    name: str
    label: str
    kind: str = "number"              # number | select
    default: object = None
    options: list[tuple[str, str]] | None = None
    unit: str | None = None
    min: float | None = None
    max: float | None = None

    def public(self) -> dict:
        return {"name": self.name, "label": self.label, "kind": self.kind, "default": self.default, "unit": self.unit,
                "min": self.min, "max": self.max, "options": [{"value": v, "label": lbl} for v, lbl in (self.options or [])]}


@dataclass
class Fire:
    dedup: str
    title: str
    body: str
    evidence: dict
    isin: str | None = None
    symbol: str | None = None
    link: str | None = None


@dataclass
class Level:
    """A level rule's reading for one subject."""
    subject: str
    active: bool
    value: object
    fire: Fire | None = None          # what to say if it has just become true


@dataclass
class Period:
    """A period rule's reading for one subject: the latest period seen, and what to say if it qualifies."""
    subject: str
    period: str
    fire: Fire | None = None


@dataclass
class Ctx:
    alert: dict
    params: dict
    isins: list[str]
    created_at: datetime              # naive UTC
    data_date: date | None
    snap: dict[str, dict] = field(default_factory=dict)


@dataclass
class Rule:
    key: str
    group: str
    label: str
    description: str
    scopes: tuple[str, ...]
    params: list[Param]
    kind: str                         # level | daily | period | items | screen
    evaluate: Callable[[Ctx], list]
    source: str = "NSE end-of-day data"

    def public(self) -> dict:
        return {"key": self.key, "group": self.group, "label": self.label, "description": self.description, "scopes": list(self.scopes),
                "params": [p.public() for p in self.params], "kind": self.kind, "source": self.source}


DIRECTION_UP_DOWN = [("above", "above"), ("below", "below")]


def _sym(r: dict) -> str:
    return r.get("symbol") or r.get("nse_symbol") or r.get("isin") or "?"


def _company_link(isin: str | None) -> str | None:
    return f"/company/{isin}" if isin else None


def _ev(**kw) -> dict:
    return {k: (_f(v) if isinstance(v, float) else (v.isoformat() if isinstance(v, date | datetime) else v)) for k, v in kw.items()}


# ----------------------------------------------------------------------------- price and technicals

def _snap_rows(ctx: Ctx) -> list[dict]:
    return [ctx.snap[i] for i in ctx.isins if i in ctx.snap and ctx.snap[i].get("last_trade_date") == ctx.data_date]


def eval_price_cross(ctx: Ctx) -> list:
    level, direction = _f(ctx.params.get("level")), ctx.params.get("direction", "above")
    out: list = []
    if level is None:
        return out
    for r in _snap_rows(ctx):
        px = _f(r.get("price"))
        if px is None:
            continue
        active = px >= level if direction == "above" else px <= level
        word = "at or above" if direction == "above" else "at or below"
        out.append(Level(r["isin"], active, px, Fire(
            f"{r['isin']}:{ctx.data_date}", f"{_sym(r)} closed {word} {_fmt_price(level)}",
            f"Close {_fmt_price(px)} on {ctx.data_date:%d %b %Y} (level {_fmt_price(level)}).",
            _ev(close=px, level=level, date=ctx.data_date, source="NSE bhavcopy, end of day"), r["isin"], _sym(r), _company_link(r["isin"]))))
    return out


def eval_day_move(ctx: Ctx) -> list:
    pct, direction = _f(ctx.params.get("pct")) or 5.0, ctx.params.get("direction", "either")
    out: list = []
    for r in _snap_rows(ctx):
        ch = _f(r.get("change_pct"))
        if ch is None:
            continue
        hit = (ch >= pct and direction in ("up", "either")) or (ch <= -pct and direction in ("down", "either"))
        if hit:
            out.append(Fire(f"{r['isin']}:{ctx.data_date}", f"{_sym(r)} {'rose' if ch > 0 else 'fell'} {abs(ch):.1f}%",
                            f"{_fmt_pct(ch)} on {ctx.data_date:%d %b %Y}, close {_fmt_price(_f(r.get('price')))} (threshold {pct:g}%).",
                            _ev(change_pct=ch, threshold=pct, close=_f(r.get("price")), date=ctx.data_date, source="NSE bhavcopy"),
                            r["isin"], _sym(r), _company_link(r["isin"])))
    return out


def _last_two_sma(isins: list[str], n: int) -> dict[str, list[dict]]:
    if not isins:
        return {}
    rows = duck.rows(
        f"""SELECT isin, date, close, sma, cnt FROM (
              SELECT isin, date, close, avg(close) OVER w AS sma, count(*) OVER w AS cnt,
                     row_number() OVER (PARTITION BY isin ORDER BY date DESC) AS rn
              FROM price_bars_adj WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?)) AND date >= current_date - INTERVAL {int(n * 2 + 40)} DAY
              WINDOW w AS (PARTITION BY isin ORDER BY date ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW))
            WHERE rn <= 2 ORDER BY isin, date""", [isins])
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["isin"], []).append(r)
    return out


def eval_ma_cross(ctx: Ctx) -> list:
    n = int(_f(ctx.params.get("ma")) or 50)
    direction = ctx.params.get("direction", "above")
    out: list = []
    bars = _last_two_sma(ctx.isins, n)
    for isin, rows in bars.items():
        if len(rows) < 2 or rows[-1]["date"] != ctx.data_date or any(r["cnt"] < n for r in rows):
            continue
        prev, cur = rows
        up = prev["close"] <= prev["sma"] and cur["close"] > cur["sma"]
        down = prev["close"] >= prev["sma"] and cur["close"] < cur["sma"]
        if (direction == "above" and up) or (direction == "below" and down):
            r = ctx.snap.get(isin, {"isin": isin})
            out.append(Fire(f"{isin}:{ctx.data_date}", f"{_sym(r)} closed {'above' if up else 'below'} its {n}-day average",
                            f"Close {_fmt_price(cur['close'])} vs {n}-day average {_fmt_price(cur['sma'])} on {ctx.data_date:%d %b %Y}; "
                            f"the session before it was {_fmt_price(prev['close'])} vs {_fmt_price(prev['sma'])}.",
                            _ev(close=cur["close"], sma=cur["sma"], prev_close=prev["close"], prev_sma=prev["sma"], ma=n,
                                date=ctx.data_date, source="NSE bhavcopy, split/bonus adjusted"), isin, _sym(r), _company_link(isin)))
    return out


def eval_rsi(ctx: Ctx) -> list:
    level, direction = _f(ctx.params.get("level")) or 70.0, ctx.params.get("direction", "above")
    out: list = []
    for r in _snap_rows(ctx):
        rsi = _f(r.get("rsi"))
        if rsi is None:
            continue
        active = rsi >= level if direction == "above" else rsi <= level
        out.append(Level(r["isin"], active, rsi, Fire(
            f"{r['isin']}:{ctx.data_date}", f"{_sym(r)} RSI {rsi:.0f} ({'above' if direction == 'above' else 'below'} {level:g})",
            f"14-day RSI {rsi:.1f} on {ctx.data_date:%d %b %Y}, close {_fmt_price(_f(r.get('price')))}.",
            _ev(rsi=rsi, level=level, date=ctx.data_date, source="NSE bhavcopy, Wilder RSI(14)"), r["isin"], _sym(r), _company_link(r["isin"]))))
    return out


def eval_volume_spike(ctx: Ctx) -> list:
    ratio = _f(ctx.params.get("ratio")) or 3.0
    out: list = []
    for r in _snap_rows(ctx):
        vr = _f(r.get("volume_ratio"))
        if vr is not None and vr >= ratio:
            out.append(Fire(f"{r['isin']}:{ctx.data_date}", f"{_sym(r)} traded {vr:.1f}x its usual volume",
                            f"Volume {vr:.1f} times the previous 20 sessions' average on {ctx.data_date:%d %b %Y}; "
                            f"price {_fmt_pct(_f(r.get('change_pct')))}.",
                            _ev(volume_ratio=vr, threshold=ratio, change_pct=_f(r.get("change_pct")), date=ctx.data_date, source="NSE bhavcopy"),
                            r["isin"], _sym(r), _company_link(r["isin"])))
    return out


def eval_delivery_spike(ctx: Ctx) -> list:
    min_pct, jump = _f(ctx.params.get("min_pct")) or 60.0, _f(ctx.params.get("jump")) or 15.0
    out: list = []
    for r in _snap_rows(ctx):
        d, avg = _f(r.get("delivery_pct")), _f(r.get("delivery_1m"))
        if d is not None and avg is not None and d >= min_pct and d - avg >= jump:
            out.append(Fire(f"{r['isin']}:{ctx.data_date}", f"{_sym(r)} delivery {d:.0f}% (usually {avg:.0f}%)",
                            f"Delivery {d:.1f}% of traded quantity on {ctx.data_date:%d %b %Y}, against a 1-month average of {avg:.1f}%.",
                            _ev(delivery_pct=d, delivery_1m=avg, min_pct=min_pct, jump=jump, date=ctx.data_date, source="NSE full bhavcopy"),
                            r["isin"], _sym(r), _company_link(r["isin"])))
    return out


def eval_52w(ctx: Ctx) -> list:
    which = ctx.params.get("direction", "high")
    if not ctx.isins:
        return []
    rows = duck.rows(
        """SELECT isin, date, high, low, hi_prev, lo_prev, n_prev FROM (
              SELECT isin, date, high, low,
                     max(high) OVER w AS hi_prev, min(low) OVER w AS lo_prev, count(*) OVER w AS n_prev,
                     row_number() OVER (PARTITION BY isin ORDER BY date DESC) AS rn
              FROM price_bars_adj WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?)) AND date >= current_date - INTERVAL 420 DAY
              WINDOW w AS (PARTITION BY isin ORDER BY date ROWS BETWEEN 251 PRECEDING AND 1 PRECEDING))
           WHERE rn = 1""", [ctx.isins])
    out: list = []
    for b in rows:
        if b["date"] != ctx.data_date or b["n_prev"] < 240:
            continue
        r = ctx.snap.get(b["isin"], {"isin": b["isin"]})
        if which == "high" and b["high"] > b["hi_prev"]:
            out.append(Fire(f"{b['isin']}:{ctx.data_date}", f"{_sym(r)} made a new 52-week high",
                            f"High {_fmt_price(b['high'])} on {ctx.data_date:%d %b %Y}, above the previous 52-week high of {_fmt_price(b['hi_prev'])}.",
                            _ev(high=b["high"], previous_high=b["hi_prev"], date=ctx.data_date, source="NSE bhavcopy, adjusted"),
                            b["isin"], _sym(r), _company_link(b["isin"])))
        if which == "low" and b["low"] < b["lo_prev"]:
            out.append(Fire(f"{b['isin']}:{ctx.data_date}", f"{_sym(r)} made a new 52-week low",
                            f"Low {_fmt_price(b['low'])} on {ctx.data_date:%d %b %Y}, below the previous 52-week low of {_fmt_price(b['lo_prev'])}.",
                            _ev(low=b["low"], previous_low=b["lo_prev"], date=ctx.data_date, source="NSE bhavcopy, adjusted"),
                            b["isin"], _sym(r), _company_link(b["isin"])))
    return out


# ----------------------------------------------------------------------------- fundamentals

def _growth_rule(field_name: str, what: str) -> Callable[[Ctx], list]:
    def run(ctx: Ctx) -> list:
        pct, direction = _f(ctx.params.get("pct")), ctx.params.get("direction", "above")
        if pct is None:
            pct = 20.0
        out: list = []
        for isin in ctx.isins:
            r = ctx.snap.get(isin)
            if not r or not r.get("latest_quarter"):
                continue
            g = _f(r.get(field_name))
            q = r["latest_quarter"]
            if g is None:
                out.append(Period(isin, str(q)))
                continue
            if (direction == "above" and g >= pct) or (direction == "below" and g <= pct):
                out.append(Period(isin, str(q), Fire(f"{isin}:{q}", f"{_sym(r)} quarterly {what} growth {_fmt_pct(g)}",
                                f"{what.capitalize()} for the quarter to {q:%b %Y} grew {_fmt_pct(g)} year on year "
                                f"({'at or above' if direction == 'above' else 'at or below'} {pct:g}%). Basis {r.get('basis') or '—'}.",
                                _ev(growth_pct=g, threshold=pct, quarter=q, basis=r.get("basis"), source=r.get("fund_source")),
                                isin, _sym(r), _company_link(isin))))
            else:
                out.append(Period(isin, str(q)))
        return out
    return run


def _annual_pairs(isin: str) -> tuple[list, object] | None:
    from . import fundamentals as F

    cf = F.load_company(isin, None)
    if cf is None:
        return None
    years = cf.annual_periods()
    return years, cf


def eval_roce_change(ctx: Ctx) -> list:
    from ..calc.flags import _roce

    pts, direction = _f(ctx.params.get("points")) or 3.0, ctx.params.get("direction", "down")
    out: list = []
    for isin in ctx.isins:
        got = _annual_pairs(isin)
        if not got:
            continue
        years, cf = got
        if len(years) < 2:
            continue
        a = cf.annual       # type: ignore[attr-defined]
        y1, y0 = years[-1], years[-2]
        prev2 = a.get(years[-3]) if len(years) >= 3 else None
        r1, r0 = _roce(a[y1], a[y0]), _roce(a[y0], prev2)
        if r1 is None or r0 is None:
            continue
        ch = r1 - r0
        fire = None
        if (direction == "up" and ch >= pts) or (direction == "down" and ch <= -pts):
            r = ctx.snap.get(isin, {"isin": isin})
            fire = Fire(f"{isin}:{y1}", f"{_sym(r)} ROCE {'rose' if ch > 0 else 'fell'} {abs(ch):.1f} points",
                        f"ROCE {r1:.1f}% for the year to {y1:%b %Y} against {r0:.1f}% a year earlier (basis {cf.basis}).",  # type: ignore[attr-defined]
                        _ev(roce=r1, roce_prev=r0, change_points=ch, year=y1, basis=cf.basis, formula="roce"),  # type: ignore[attr-defined]
                        isin, _sym(r), _company_link(isin))
        out.append(Period(isin, str(y1), fire))
    return out


def eval_debt_increase(ctx: Ctx) -> list:
    from ..calc.ratios import resolve

    pct = _f(ctx.params.get("pct")) or 25.0
    out: list = []
    for isin in ctx.isins:
        got = _annual_pairs(isin)
        if not got:
            continue
        years, cf = got
        pts: list[tuple[date, float]] = []
        for d in years:
            v = resolve(cf.annual[d], "borrowings")      # type: ignore[attr-defined]
            if v is not None:
                pts.append((d, v))
        if len(pts) < 2:
            continue
        (_, v0), (d1, v1) = pts[-2], pts[-1]
        if v0 <= 0:
            continue
        g = (v1 / v0 - 1) * 100
        fire = None
        if g >= pct:
            r = ctx.snap.get(isin, {"isin": isin})
            fire = Fire(f"{isin}:{d1}", f"{_sym(r)} borrowings up {g:.0f}%",
                        f"Borrowings Rs {v1:,.0f} crore at {d1:%b %Y} against Rs {v0:,.0f} crore a year earlier (basis {cf.basis}).",  # type: ignore[attr-defined]
                        _ev(borrowings=v1, borrowings_prev=v0, growth_pct=g, period=d1, basis=cf.basis, unit="Rs crore"),  # type: ignore[attr-defined]
                        isin, _sym(r), _company_link(isin))
        out.append(Period(isin, str(d1), fire))
    return out


# ----------------------------------------------------------------------------- ownership

def eval_promoter_fall(ctx: Ctx) -> list:
    pts = _f(ctx.params.get("points")) or 1.0
    out: list = []
    if not ctx.isins:
        return out
    rows = duck.rows("SELECT isin, period_end, arg_max(pct, CASE source WHEN 'nse_shp_xbrl' THEN 2 ELSE 1 END) AS pct FROM shareholding "
                     "WHERE category = 'promoter' AND isin IN (SELECT unnest(?)) GROUP BY 1, 2 ORDER BY 1, 2", [ctx.isins])
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["isin"], []).append(r)
    for isin, rs in by.items():
        if len(rs) < 2 or rs[-1]["pct"] is None or rs[-2]["pct"] is None:
            continue
        ch = rs[-1]["pct"] - rs[-2]["pct"]
        q = rs[-1]["period_end"]
        fire = None
        if ch <= -pts:
            r = ctx.snap.get(isin, {"isin": isin})
            fire = Fire(f"{isin}:{q}", f"{_sym(r)} promoter holding down {abs(ch):.2f} points",
                        f"Promoters held {rs[-1]['pct']:.2f}% at {q:%b %Y} against {rs[-2]['pct']:.2f}% the quarter before.",
                        _ev(promoter_pct=rs[-1]["pct"], previous=rs[-2]["pct"], change_points=ch, quarter=q, source="NSE shareholding pattern"),
                        isin, _sym(r), _company_link(isin))
        out.append(Period(isin, str(q), fire))
    return out


def eval_pledge_rise(ctx: Ctx) -> list:
    pts = _f(ctx.params.get("points")) or 2.0
    out: list = []
    if not ctx.isins:
        return out
    rows = duck.rows("SELECT isin, as_of, max(pledged_pct_promoter) AS pct FROM promoter_pledge WHERE isin IN (SELECT unnest(?)) "
                     "GROUP BY 1, 2 ORDER BY 1, 2", [ctx.isins])
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["isin"], []).append(r)
    for isin, rs in by.items():
        if len(rs) < 2 or rs[-1]["pct"] is None or rs[-2]["pct"] is None:
            continue
        ch = rs[-1]["pct"] - rs[-2]["pct"]
        d = rs[-1]["as_of"]
        fire = None
        if ch >= pts:
            r = ctx.snap.get(isin, {"isin": isin})
            fire = Fire(f"{isin}:{d}", f"{_sym(r)} promoter pledge up {ch:.2f} points",
                        f"{rs[-1]['pct']:.2f}% of the promoters' shares pledged or encumbered as of {d:%d %b %Y}, against {rs[-2]['pct']:.2f}% before.",
                        _ev(pledged_pct=rs[-1]["pct"], previous=rs[-2]["pct"], change_points=ch, as_of=d, source="NSE pledge disclosure"),
                        isin, _sym(r), _company_link(isin))
        out.append(Period(isin, str(d), fire))
    return out


# ----------------------------------------------------------------------------- events (new items)

def _names(isins: list[str]) -> dict[str, dict]:
    if not isins:
        return {}
    return {r["isin"]: r for r in duck.rows("SELECT isin, nse_symbol AS symbol, name FROM securities WHERE isin IN (SELECT unnest(?))", [isins])}


def eval_announcement(ctx: Ctx) -> list:
    cat = ctx.params.get("category") or "any"
    if not ctx.isins:
        return []
    params: list = [ctx.isins, ctx.created_at + timedelta(hours=5, minutes=30)]      # broadcast times are IST wall clock
    extra = ""
    if cat != "any":
        extra = "AND category = ?"
        params.append(cat)
    rows = duck.rows(f"SELECT id, isin, symbol, company, subject, category, broadcast_at, attachment_url FROM announcements "
                     f"WHERE isin IN (SELECT unnest(?)) AND broadcast_at >= ? {extra} ORDER BY broadcast_at LIMIT 100", params)
    return [Fire(f"ann:{r['id']}", f"{r['symbol'] or r['company']}: {r['subject']}"[:140],
                 f"Announced {r['broadcast_at']:%d %b %Y %H:%M} IST. Category: {r['category'] or 'other'}.",
                 _ev(announcement_id=r["id"], at=r["broadcast_at"], category=r["category"], link=r["attachment_url"], source="NSE announcements"),
                 r["isin"], r["symbol"], _company_link(r["isin"])) for r in rows]


def eval_results(ctx: Ctx) -> list:
    if not ctx.isins:
        return []
    rows = duck.rows("SELECT isin, symbol, company, subject, CAST(broadcast_at AS DATE) AS day, min(broadcast_at) AS at, any_value(attachment_url) AS link "
                     "FROM announcements WHERE category = 'results' AND isin IN (SELECT unnest(?)) AND broadcast_at >= ? "
                     "GROUP BY isin, symbol, company, subject, day ORDER BY at LIMIT 100",
                     [ctx.isins, ctx.created_at + timedelta(hours=5, minutes=30)])
    seen = set()
    out: list = []
    for r in rows:
        if (r["isin"], r["day"]) in seen:
            continue
        seen.add((r["isin"], r["day"]))
        out.append(Fire(f"res:{r['isin']}:{r['day']}", f"{r['symbol'] or r['company']} filed results",
                        f"{r['subject']} ({r['at']:%d %b %Y %H:%M} IST).",
                        _ev(at=r["at"], subject=r["subject"], link=r["link"], source="NSE announcements"),
                        r["isin"], r["symbol"], f"/company/{r['isin']}?tab=financials"))
    return out


def _pead_rows(ctx: Ctx, extra: str, params: list) -> list[dict]:
    where = "day0 IS NOT NULL AND sue IS NOT NULL"
    args: list = []
    if ctx.alert["scope"] != "market":
        if not ctx.isins:
            return []
        where += " AND isin IN (SELECT unnest(?))"
        args.append(ctx.isins)
    return duck.rows(f"SELECT event_id, isin, symbol, name, fiscal_label, sue, day0, event_time, timing_class FROM pead_events "
                     f"WHERE {where} {extra} ORDER BY event_time LIMIT 200", [*args, *params])


def eval_surprise(ctx: Ctx) -> list:
    sue, direction = _f(ctx.params.get("sue")) or 2.0, ctx.params.get("direction", "positive")
    cond = {"positive": "sue >= ?", "negative": "sue <= -?", "either": "abs(sue) >= ?"}.get(direction, "sue >= ?")
    rows = _pead_rows(ctx, f"AND {cond} AND event_time >= ?", [sue, ctx.created_at + timedelta(hours=5, minutes=30)])
    return [Fire(f"sue:{r['event_id']}", f"{r['symbol']} earnings surprise: SUE {r['sue']:+.1f}",
                 f"{r['fiscal_label']} result, made public {r['event_time']:%d %b %Y %H:%M} IST ({(r['timing_class'] or '').replace('_', ' ')}); "
                 f"Day 0 is {r['day0']:%d %b %Y}.",
                 _ev(sue=r["sue"], threshold=sue, quarter=r["fiscal_label"], day0=r["day0"], formula="pead_sue", source="NSE results filings"),
                 r["isin"], r["symbol"], f"/pead?tab=events&event={r['event_id']}") for r in rows]


def eval_pead_trigger(ctx: Ctx) -> list:
    from . import pead as pead_service

    min_sue = _f(ctx.params.get("min_sue")) or 1.5
    cal = pead_service.sessions()
    if len(cal) < 2:
        return []
    recent = cal[-2]
    rows = _pead_rows(ctx, "AND sue >= ? AND day0 >= ? AND event_time >= ?", [min_sue, recent, ctx.created_at - timedelta(days=7)])
    return [Fire(f"pead:{r['event_id']}", f"PEAD trigger: {r['symbol']} (SUE {r['sue']:+.1f})",
                 f"{r['fiscal_label']} result; Day 0 {r['day0']:%d %b %Y} has just traded, with a positive surprise of SUE {r['sue']:.1f} "
                 f"(threshold {min_sue:g}). This is a research tag, not a recommendation.",
                 _ev(sue=r["sue"], threshold=min_sue, day0=r["day0"], stage="Day-0 trigger", source="PEAD events"),
                 r["isin"], r["symbol"], f"/pead?tab=events&event={r['event_id']}") for r in rows]


def eval_deal(ctx: Ctx) -> list:
    kind = ctx.params.get("kind") or "any"
    if not ctx.isins:
        return []
    params: list = [ctx.isins, ctx.created_at]
    extra = ""
    if kind in ("bulk", "block"):
        extra = "AND kind = ?"
        params.append(kind)
    rows = duck.rows(f"SELECT * FROM deals WHERE isin IN (SELECT unnest(?)) AND retrieved_at >= ? AND kind <> 'short' {extra} "
                     f"ORDER BY date LIMIT 100", params)
    out: list = []
    for r in rows:
        val = (r["quantity"] or 0) * (r["price"] or 0) / 1e7
        out.append(Fire(f"deal:{r['id']}", f"{r['symbol']}: {r['kind']} deal, {r['client'] or 'client not named'} {(r['side'] or '').lower()}",
                        f"{r['quantity']:,} shares at {_fmt_price(r['price'])} (about Rs {val:,.1f} crore) on {r['date']:%d %b %Y}.",
                        _ev(kind=r["kind"], client=r["client"], side=r["side"], quantity=r["quantity"], price=r["price"], value_cr=val,
                            date=r["date"], source="NSE large deals"), r["isin"], r["symbol"], f"/company/{r['isin']}?tab=shareholding"))
    return out


def eval_insider(ctx: Ctx) -> list:
    min_value = (_f(ctx.params.get("min_value")) or 0.0) * 1e5          # Rs lakh -> rupees
    who = ctx.params.get("category") or "any"
    if not ctx.isins:
        return []
    since = ctx.created_at + timedelta(hours=5, minutes=30)
    rows = duck.rows("SELECT * FROM insider_trades WHERE isin IN (SELECT unnest(?)) AND broadcast_at >= ? ORDER BY broadcast_at LIMIT 100",
                     [ctx.isins, since])
    out: list = []
    for r in rows:
        if (r["value"] or 0) < min_value:
            continue
        if who == "promoter" and "promoter" not in (r["category"] or "").lower():
            continue
        out.append(Fire(f"pit:{r['id']}", f"{r['symbol']}: insider {(r['trade_type'] or 'trade').lower()} by {r['person'] or 'a disclosed person'}",
                        f"{r['category'] or 'Insider'}; {r['quantity'] or 0:,.0f} {r['security_type'] or 'securities'} worth Rs {(r['value'] or 0) / 1e5:,.1f} lakh "
                        f"({r['mode'] or 'mode not stated'}), disclosed {r['broadcast_at']:%d %b %Y}.",
                        _ev(person=r["person"], category=r["category"], trade_type=r["trade_type"], quantity=r["quantity"], value=r["value"],
                            at=r["broadcast_at"], link=r["link"], source="NSE insider trading (PIT) disclosures"),
                        r["isin"], r["symbol"], f"/company/{r['isin']}?tab=shareholding"))
    for r in duck.rows("SELECT * FROM sast_disclosures WHERE isin IN (SELECT unnest(?)) AND broadcast_at >= ? ORDER BY broadcast_at LIMIT 50",
                       [ctx.isins, since]):
        if who == "promoter" and not r["promoter"]:
            continue
        out.append(Fire(f"sast:{r['id']}", f"{r['symbol']}: takeover-code disclosure ({(r['deal_type'] or '').lower()}) by {r['acquirer']}",
                        f"{r['regulation']}; holding after the transaction {_fmt_pct(_f(r['pct_after']), False)} ({r['period'] or 'period not stated'}).",
                        _ev(acquirer=r["acquirer"], deal_type=r["deal_type"], pct_after=r["pct_after"], at=r["broadcast_at"], link=r["link"],
                            source="NSE SAST disclosures"), r["isin"], r["symbol"], f"/company/{r['isin']}?tab=shareholding"))
    return out


def eval_surveillance(ctx: Ctx) -> list:
    if not ctx.isins:
        return []
    rows = duck.rows("SELECT s.* FROM surveillance s WHERE s.isin IN (SELECT unnest(?)) AND s.retrieved_at >= ? "
                     "AND s.first_seen > (SELECT min(first_seen) FROM surveillance) ORDER BY first_seen", [ctx.isins, ctx.created_at])
    return [Fire(f"surv:{r['list']}:{r['symbol']}:{r['first_seen']}", f"{r['symbol']} added to {r['list']} ({r['stage'] or 'stage not stated'})",
                 f"{r['description'] or r['code'] or ''}. First listed {r['first_seen']:%d %b %Y}.",
                 _ev(list=r["list"], stage=r["stage"], code=r["code"], first_seen=r["first_seen"], source="NSE surveillance reports"),
                 r["isin"], r["symbol"], _company_link(r["isin"])) for r in rows]


# ----------------------------------------------------------------------------- screens and market

def eval_screen(ctx: Ctx) -> list:
    """Returns ('matches', set) for the engine to compare with what it saw last time."""
    from ..screener import engine

    sid = ctx.alert.get("target")
    scr = sqlite.query("SELECT id, name, query FROM saved_screens WHERE id = ?", (int(sid),)) if sid and str(sid).isdigit() else []
    if not scr:
        raise ValueError("The saved screen this alert watches no longer exists.")
    res = engine.run(scr[0]["query"], columns=["market_cap"], limit=5000)
    return [("matches", {r["isin"]: r.get("symbol") or r.get("name") for r in res["rows"]}, scr[0]["name"])]


def eval_mood_zone(ctx: Ctx) -> list:
    want = ctx.params.get("zone") or "Extreme Fear"
    r = duck.one("SELECT date, score, zone, readings FROM mood_daily WHERE score IS NOT NULL ORDER BY date DESC LIMIT 1")
    if not r:
        return []
    active = r["zone"] == want
    return [Level("market", active, r["zone"], Fire(
        f"mood:{r['date']}", f"Market Mood: {r['zone']} ({r['score']:.0f})",
        f"The gauge read {r['score']:.0f} on {r['date']:%d %b %Y} from {r['readings']} of 7 readings.",
        _ev(score=r["score"], zone=r["zone"], readings=r["readings"], date=r["date"], formula="mood_gauge", source="Market Mood gauge"),
        None, None, "/pulse"))]


def eval_index_move(ctx: Ctx) -> list:
    name, pct = ctx.params.get("index") or "Nifty 50", _f(ctx.params.get("pct")) or 2.0
    direction = ctx.params.get("direction", "either")
    rows = duck.rows("SELECT date, close FROM index_bars WHERE index_name = ? AND source <> 'yahoo' ORDER BY date DESC LIMIT 2", [name])
    if len(rows) < 2 or not rows[1]["close"]:
        return []
    ch = (rows[0]["close"] / rows[1]["close"] - 1) * 100
    hit = (ch >= pct and direction in ("up", "either")) or (ch <= -pct and direction in ("down", "either"))
    if not hit:
        return []
    return [Fire(f"idx:{name}:{rows[0]['date']}", f"{name} {'rose' if ch > 0 else 'fell'} {abs(ch):.2f}%",
                 f"Closed at {rows[0]['close']:,.2f} on {rows[0]['date']:%d %b %Y} ({_fmt_pct(ch)}).",
                 _ev(index=name, close=rows[0]["close"], change_pct=ch, threshold=pct, date=rows[0]["date"], source="NSE index close file"),
                 None, None, "/pulse")]


def eval_fii_flow(ctx: Ctx) -> list:
    amount, direction = _f(ctx.params.get("amount")) or 3000.0, ctx.params.get("direction", "sell")
    r = duck.one("SELECT date, net_value FROM fii_dii_cash WHERE category = 'FII' AND scope = 'all_exchanges' ORDER BY date DESC LIMIT 1")
    if not r or r["net_value"] is None:
        return []
    net = float(r["net_value"])
    if (direction == "buy" and net >= amount) or (direction == "sell" and net <= -amount):
        return [Fire(f"fii:{r['date']}", f"FII net {'buying' if net > 0 else 'selling'} Rs {abs(net):,.0f} crore",
                     f"Provisional figure for {r['date']:%d %b %Y} (NSE, BSE and MSEI cash market).",
                     _ev(net_value=net, threshold=amount, date=r["date"], unit="Rs crore", source="NSE FII/DII report"), None, None, "/pulse")]
    return []


# ----------------------------------------------------------------------------- the catalogue

ABOVE_BELOW = DIRECTION_UP_DOWN
RULES: dict[str, Rule] = {r.key: r for r in [
    Rule("price_cross", "Price and technicals", "Price crosses a level", "Fires when the closing price reaches the level.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "above", ABOVE_BELOW), Param("level", "Level", "number", None, unit="Rs", min=0)],
         "level", eval_price_cross),
    Rule("day_move", "Price and technicals", "Big daily move", "Fires when a stock closes up or down by at least this much in one session.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "either", [("up", "up"), ("down", "down"), ("either", "either way")]),
                                  Param("pct", "Move", "number", 5, unit="%", min=0.5)], "daily", eval_day_move),
    Rule("ma_cross", "Price and technicals", "Crosses a moving average", "Fires on the session the close crosses its simple moving average.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "above", ABOVE_BELOW),
                                  Param("ma", "Average", "select", "50", [("20", "20-day"), ("50", "50-day"), ("100", "100-day"), ("200", "200-day")])],
         "daily", eval_ma_cross),
    Rule("rsi", "Price and technicals", "RSI threshold", "Fires when the 14-day RSI reaches the level.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "above", ABOVE_BELOW), Param("level", "RSI", "number", 70, min=1, max=99)],
         "level", eval_rsi),
    Rule("volume_spike", "Price and technicals", "Volume spike", "Fires when volume is at least this many times its previous 20-session average.",
         ("stock", "watchlist"), [Param("ratio", "Times average", "number", 3, unit="x", min=1.5)], "daily", eval_volume_spike),
    Rule("delivery_spike", "Price and technicals", "Delivery spike", "Fires when delivery % is high and well above its 1-month average.",
         ("stock", "watchlist"), [Param("min_pct", "Delivery at least", "number", 60, unit="%", min=10, max=100),
                                  Param("jump", "Above its average by", "number", 15, unit="points", min=1)], "daily", eval_delivery_spike,
         "NSE full bhavcopy (delivery)"),
    Rule("new_52w", "Price and technicals", "New 52-week high or low", "Fires on a session that makes a new 52-week high (or low).",
         ("stock", "watchlist"), [Param("direction", "Which", "select", "high", [("high", "new high"), ("low", "new low")])], "daily", eval_52w),
    Rule("sales_growth", "Fundamentals", "Quarterly sales growth", "From the next quarterly result on: fires when year-on-year sales growth passes the threshold.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "above", ABOVE_BELOW), Param("pct", "Growth", "number", 20, unit="%")],
         "period", _growth_rule("sales_growth_qtr_yoy", "sales"), "Results filings (point in time of loading)"),
    Rule("profit_growth", "Fundamentals", "Quarterly profit growth", "From the next quarterly result on: fires when year-on-year profit growth passes the threshold.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "above", ABOVE_BELOW), Param("pct", "Growth", "number", 20, unit="%")],
         "period", _growth_rule("profit_growth_qtr_yoy", "profit"), "Results filings"),
    Rule("roce_change", "Fundamentals", "ROCE change", "From the next annual result on: fires when ROCE moves by at least this many points from the year before.",
         ("stock", "watchlist"), [Param("direction", "Direction", "select", "down", [("up", "rises"), ("down", "falls")]),
                                  Param("points", "By at least", "number", 3, unit="points", min=0.5)], "period", eval_roce_change, "Annual results"),
    Rule("debt_increase", "Fundamentals", "Debt increase", "From the next annual balance sheet on: fires when borrowings grow by at least this much in a year.",
         ("stock", "watchlist"), [Param("pct", "Growth", "number", 25, unit="%", min=1)], "period", eval_debt_increase, "Annual balance sheets"),
    Rule("promoter_fall", "Ownership", "Promoter holding falls", "From the next shareholding pattern on: fires when promoter holding falls by at least this much in a quarter.",
         ("stock", "watchlist"), [Param("points", "By at least", "number", 1, unit="points", min=0.01)], "period", eval_promoter_fall,
         "NSE shareholding patterns"),
    Rule("pledge_rise", "Ownership", "Promoter pledge rises", "From the next pledge disclosure on: fires when the pledged share of promoter holding rises by at least this much.",
         ("stock", "watchlist"), [Param("points", "By at least", "number", 2, unit="points", min=0.01)], "period", eval_pledge_rise,
         "NSE pledge disclosures"),
    Rule("announcement", "Events", "New announcement", "Fires for every exchange announcement published after the alert was created.",
         ("stock", "watchlist"), [Param("category", "Kind", "select", "any", [("any", "any"), ("results", "results"), ("board_meeting", "board meeting"),
                                                                              ("dividend", "dividend"), ("rating", "credit rating"), ("auditor", "auditor"),
                                                                              ("management", "management change"), ("orders", "orders"),
                                                                              ("capital", "capital and fund raising"), ("insider", "insider / takeover")])],
         "items", eval_announcement, "NSE announcements"),
    Rule("results_filed", "Events", "Results filed", "Fires when a company files its results.", ("stock", "watchlist"), [], "items", eval_results,
         "NSE announcements"),
    Rule("earnings_surprise", "Events", "Strong earnings surprise", "Fires for a new result whose SUE passes the threshold.",
         ("stock", "watchlist", "market"), [Param("direction", "Direction", "select", "positive", [("positive", "positive"), ("negative", "negative"),
                                                                                                   ("either", "either")]),
                                            Param("sue", "SUE at least", "number", 2, min=0.5)], "items", eval_surprise, "PEAD events"),
    Rule("pead_trigger", "Events", "PEAD trigger", "Fires when a positive-surprise result's Day 0 has just been traded (the Day-0 trigger stage).",
         ("stock", "watchlist", "market"), [Param("min_sue", "SUE at least", "number", 1.5, min=0.5)], "items", eval_pead_trigger, "PEAD events"),
    Rule("deal", "Events", "Bulk or block deal", "Fires for every bulk or block deal in the stock.", ("stock", "watchlist"),
         [Param("kind", "Kind", "select", "any", [("any", "bulk or block"), ("bulk", "bulk"), ("block", "block")])], "items", eval_deal, "NSE large deals"),
    Rule("insider", "Events", "Insider or takeover disclosure", "Fires for every insider-trading (PIT) or takeover (SAST) disclosure.",
         ("stock", "watchlist"), [Param("category", "Who", "select", "any", [("any", "anyone"), ("promoter", "promoters only")]),
                                  Param("min_value", "Value at least", "number", 0, unit="Rs lakh", min=0)], "items", eval_insider,
         "NSE PIT and SAST disclosures"),
    Rule("surveillance", "Events", "Added to ASM/GSM", "Fires when the stock is added to an exchange surveillance list.", ("stock", "watchlist"), [],
         "items", eval_surveillance, "NSE surveillance reports"),
    Rule("screen_match", "Screens", "New match in a saved screen", "Runs the saved screen each evening and fires when stocks join it.",
         ("screen",), [], "screen", eval_screen, "Screener snapshot"),
    Rule("mood_zone", "Market", "Market Mood zone", "Fires when the Market Mood gauge enters the zone.", ("market",),
         [Param("zone", "Zone", "select", "Extreme Fear", [(z, z) for z in ("Extreme Fear", "Fear", "Greed", "Extreme Greed")])], "level",
         eval_mood_zone, "Market Mood gauge"),
    Rule("index_move", "Market", "Index move", "Fires when the index closes up or down by at least this much.", ("market",),
         [Param("index", "Index", "select", "Nifty 50", [(n, n) for n in ("Nifty 50", "Nifty 500", "Nifty Bank", "Nifty Midcap 150", "Nifty Smallcap 250",
                                                                          "India VIX")]),
          Param("direction", "Direction", "select", "either", [("up", "up"), ("down", "down"), ("either", "either way")]),
          Param("pct", "Move", "number", 2, unit="%", min=0.2)], "daily", eval_index_move, "NSE index close file"),
    Rule("fii_flow", "Market", "Large FII cash flow", "Fires when FII net buying or selling in the cash market passes the amount.", ("market",),
         [Param("direction", "Direction", "select", "sell", [("buy", "net buying"), ("sell", "net selling")]),
          Param("amount", "At least", "number", 3000, unit="Rs crore", min=100)], "daily", eval_fii_flow, "NSE FII/DII report"),
]}

GROUPS = ["Price and technicals", "Fundamentals", "Ownership", "Events", "Screens", "Market"]


# ----------------------------------------------------------------------------- storage

def _alert_row(r: dict) -> dict:
    rule = RULES.get(r["kind"])
    params = json.loads(r["params"] or "{}")
    return {**r, "params": params, "enabled": bool(r["enabled"]), "notify": bool(r["notify"]),
            "rule_label": rule.label if rule else r["kind"], "group": rule.group if rule else None,
            "summary": describe(r["kind"], r["scope"], r["target"], params)}


def _target_label(scope: str, target) -> str:
    if scope == "stock" and target:
        s = duck.one("SELECT nse_symbol, name FROM securities WHERE isin = ?", [target])
        return s["nse_symbol"] or s["name"] if s else str(target)
    if scope == "watchlist" and target:
        w = sqlite.query("SELECT name FROM watchlists WHERE id = ?", (int(target),)) if str(target).isdigit() else []
        return f"watchlist '{w[0]['name']}'" if w else "a deleted watchlist"
    if scope == "screen" and target:
        sc = sqlite.query("SELECT name FROM saved_screens WHERE id = ?", (int(target),)) if str(target).isdigit() else []
        return f"screen '{sc[0]['name']}'" if sc else "a deleted screen"
    return "the market"


def describe(kind: str, scope: str, target, params: dict) -> str:
    rule = RULES.get(kind)
    if not rule:
        return kind
    bits = []
    for p in rule.params:
        v = params.get(p.name, p.default)
        if p.options:
            v = next((lbl for val, lbl in p.options if str(val) == str(v)), v)
        if p.kind == "number" and isinstance(v, int | float):
            num = f"{v:,.2f}".rstrip("0").rstrip(".")
            unit = p.unit or ""
            v = (f"Rs {num}" if unit == "Rs" else f"Rs {num} {unit[3:]}" if unit.startswith("Rs ") else f"{num}%" if unit == "%"
                 else f"{num} {unit}" if unit else num)
        bits.append(str(v))
    return f"{rule.label}{': ' + ', '.join(str(b) for b in bits) if bits else ''} — {_target_label(scope, target)}"


def list_alerts() -> list[dict]:
    rows = sqlite.query("SELECT * FROM alerts ORDER BY created_at DESC, id DESC")
    counts = {r["alert_id"]: r for r in sqlite.query(
        "SELECT alert_id, count(*) AS fired, max(fired_at) AS last_fired FROM alert_events GROUP BY alert_id")}
    out: list = []
    for r in rows:
        a = _alert_row(r)
        c = counts.get(r["id"]) or {}
        a["fired"], a["last_fired"] = c.get("fired", 0), c.get("last_fired")
        if r["kind"] == "screen_match":
            st = sqlite.query("SELECT value, updated_at FROM alert_state WHERE alert_id = ? AND subject = 'matches'", (r["id"],))
            a["watching"] = len(json.loads(st[0]["value"])) if st else None
        out.append(a)
    return out


def validate(body: dict) -> dict:
    kind = body.get("kind")
    rule = RULES.get(kind or "")
    if not rule:
        raise ValueError("Choose what the alert should watch for.")
    scope = body.get("scope") or rule.scopes[0]
    if scope not in rule.scopes:
        raise ValueError(f"'{rule.label}' can watch: {', '.join(rule.scopes)}.")
    target = body.get("target")
    if scope == "stock":
        from .company import resolve_id

        isin = resolve_id(str(target or ""))
        if not isin:
            raise ValueError("Choose a stock.")
        target = isin
    elif scope == "watchlist":
        if not target or not sqlite.query("SELECT 1 FROM watchlists WHERE id = ?", (int(target),)):
            raise ValueError("Choose a watchlist.")
        target = str(int(target))
    elif scope == "screen":
        if not target or not sqlite.query("SELECT 1 FROM saved_screens WHERE id = ?", (int(target),)):
            raise ValueError("Choose a saved screen.")
        target = str(int(target))
    else:
        target = None
    params: dict = {}
    raw = body.get("params") or {}
    for p in rule.params:
        v = raw.get(p.name, p.default)
        if p.kind == "number":
            f = _f(v)
            if f is None:
                raise ValueError(f"Enter a number for '{p.label}'.")
            if p.min is not None and f < p.min:
                raise ValueError(f"'{p.label}' must be at least {p.min:g}{(' ' + p.unit) if p.unit else ''}.")
            if p.max is not None and f > p.max:
                raise ValueError(f"'{p.label}' must be at most {p.max:g}{(' ' + p.unit) if p.unit else ''}.")
            params[p.name] = f
        else:
            allowed = [str(o[0]) for o in (p.options or [])]
            if str(v) not in allowed:
                raise ValueError(f"Choose a value for '{p.label}'.")
            params[p.name] = str(v)
    name = (body.get("name") or "").strip() or describe(str(kind), scope, target, params)[:120]
    return {"kind": kind, "scope": scope, "target": target, "params": params, "name": name[:160],
            "notify": 1 if body.get("notify", True) else 0, "enabled": 1 if body.get("enabled", True) else 0,
            "note": (body.get("note") or "").strip()[:500] or None}


def create(body: dict) -> dict:
    v = validate(body)
    now = _now()
    aid = sqlite.execute("INSERT INTO alerts (name, kind, scope, target, params, enabled, notify, note, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (v["name"], v["kind"], v["scope"], v["target"], json.dumps(v["params"]), v["enabled"], v["notify"], v["note"], now, now))
    return get(aid)       # type: ignore[return-value]


def update(aid: int, body: dict) -> dict | None:
    cur = get(aid)
    if not cur:
        return None
    merged = {"kind": cur["kind"], "scope": cur["scope"], "target": cur["target"], "params": cur["params"], "name": cur["name"],
              "notify": cur["notify"], "enabled": cur["enabled"], "note": cur["note"], **body}
    v = validate(merged)
    changed_rule = (v["kind"], v["scope"], v["target"], v["params"]) != (cur["kind"], cur["scope"], cur["target"], cur["params"])
    sqlite.execute("UPDATE alerts SET name = ?, kind = ?, scope = ?, target = ?, params = ?, enabled = ?, notify = ?, note = ?, updated_at = ? "
                   "WHERE id = ?", (v["name"], v["kind"], v["scope"], v["target"], json.dumps(v["params"]), v["enabled"], v["notify"], v["note"],
                                    _now(), aid))
    if changed_rule:
        sqlite.execute("DELETE FROM alert_state WHERE alert_id = ?", (aid,))     # a changed rule starts watching afresh
    return get(aid)


def get(aid: int) -> dict | None:
    rows = sqlite.query("SELECT * FROM alerts WHERE id = ?", (aid,))
    return _alert_row(rows[0]) if rows else None


def delete(aid: int) -> bool:
    if not sqlite.query("SELECT 1 FROM alerts WHERE id = ?", (aid,)):
        return False
    sqlite.execute("DELETE FROM alerts WHERE id = ?", (aid,))
    return True


def events(limit: int = 200, unread_only: bool = False, alert_id: int | None = None) -> dict:
    where, params = [], []
    if unread_only:
        where.append("read_at IS NULL")
    if alert_id is not None:
        where.append("alert_id = ?")
        params.append(alert_id)
    sql = "SELECT * FROM alert_events" + (f" WHERE {' AND '.join(where)}" if where else "") + " ORDER BY fired_at DESC, id DESC LIMIT ?"
    rows = sqlite.query(sql, (*params, max(1, min(limit, 1000))))
    for r in rows:
        r["evidence"] = json.loads(r["evidence"]) if r["evidence"] else {}
    unread = sqlite.query("SELECT count(*) AS n FROM alert_events WHERE read_at IS NULL")[0]["n"]
    return {"events": rows, "unread": unread}


def mark_read(ids: list[int] | None = None) -> int:
    now = _now()
    if ids:
        marks = ", ".join("?" for _ in ids)
        sqlite.execute(f"UPDATE alert_events SET read_at = ? WHERE read_at IS NULL AND id IN ({marks})", (now, *ids))
    else:
        sqlite.execute("UPDATE alert_events SET read_at = ? WHERE read_at IS NULL", (now,))
    return sqlite.query("SELECT count(*) AS n FROM alert_events WHERE read_at IS NULL")[0]["n"]


# ----------------------------------------------------------------------------- evaluation

def _subjects(alert: dict) -> list[str]:
    if alert["scope"] == "stock":
        return [alert["target"]] if alert["target"] else []
    if alert["scope"] == "watchlist":
        return [r["isin"] for r in sqlite.query("SELECT isin FROM watchlist_items WHERE watchlist_id = ? ORDER BY position",
                                                (int(alert["target"]),))]
    return []


def _snapshot(isins: list[str]) -> dict[str, dict]:
    if not isins or not duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'"):
        return {}
    return {r["isin"]: r for r in duck.rows(
        "SELECT isin, symbol, name, last_trade_date, latest_quarter, basis, fund_source, price, change_pct, rsi, volume_ratio, delivery_pct, "
        "delivery_1m, sales_growth_qtr_yoy, profit_growth_qtr_yoy FROM screener_snapshot WHERE isin IN (SELECT unnest(?))", [isins])}


def _store_fire(alert: dict, fire: Fire, data_date: date | None, notify_on: bool) -> bool:
    try:
        sqlite.execute(
            "INSERT INTO alert_events (alert_id, alert_name, kind, isin, symbol, title, body, evidence, link, data_date, fired_at, notify, dedup_key) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (alert["id"], alert["name"], alert["kind"], fire.isin, fire.symbol, fire.title, fire.body, json.dumps(fire.evidence, default=str),
             fire.link, data_date.isoformat() if data_date else None, _now(), 1 if (alert["notify"] and notify_on) else 0,
             f"{alert['id']}:{fire.dedup}"))
        return True
    except Exception as exc:          # the dedup key says it has fired before
        if "UNIQUE" in str(exc):
            return False
        raise


def _state(aid: int) -> dict[str, dict]:
    return {r["subject"]: r for r in sqlite.query("SELECT subject, active, value FROM alert_state WHERE alert_id = ?", (aid,))}


def _set_state(aid: int, subject: str, active: bool, value) -> None:
    sqlite.execute("INSERT INTO alert_state (alert_id, subject, active, value, updated_at) VALUES (?, ?, ?, ?, ?) "
                   "ON CONFLICT(alert_id, subject) DO UPDATE SET active = excluded.active, value = excluded.value, updated_at = excluded.updated_at",
                   (aid, subject, 1 if active else 0, json.dumps(value, default=str), _now()))


def evaluate_one(alert: dict, data_date: date | None, notify_on: bool = True) -> int:
    rule = RULES.get(alert["kind"])
    if not rule:
        raise ValueError(f"Unknown rule '{alert['kind']}'.")
    params = alert["params"] if isinstance(alert["params"], dict) else json.loads(alert["params"] or "{}")
    isins = _subjects(alert)
    created = datetime.fromisoformat(alert["created_at"]).replace(tzinfo=None)
    ctx = Ctx(alert=alert, params=params, isins=isins, created_at=created, data_date=data_date, snap=_snapshot(isins))
    fired = 0
    results = rule.evaluate(ctx)
    if rule.kind == "level":
        levels = _state(alert["id"])
        for lv in results:
            was = levels.get(lv.subject)
            if lv.active and (was is None or not was["active"]) and lv.fire:
                fired += _store_fire(alert, lv.fire, data_date, notify_on)
            _set_state(alert["id"], lv.subject, lv.active, lv.value)
    elif rule.kind == "period":
        periods = _state(alert["id"])
        for pr in results:
            was = periods.get(pr.subject)
            seen = json.loads(was["value"]) if was and was["value"] else None
            if was is not None and pr.period != seen and pr.fire:
                fired += _store_fire(alert, pr.fire, data_date, notify_on)
            _set_state(alert["id"], pr.subject, pr.fire is not None, pr.period)
    elif rule.kind == "screen":
        seen_before = _state(alert["id"]).get("matches")
        for _, matches, screen_name in results:
            if seen_before is not None:
                before = set(json.loads(seen_before["value"]))
                new = [i for i in matches if i not in before]
                if new:
                    names = [matches[i] or i for i in new]
                    shown = ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")
                    fire = Fire(f"screen:{data_date}:{len(matches)}:{','.join(sorted(new))[:200]}",
                                f"{len(new)} new in '{screen_name}'", f"Joined the screen on {data_date:%d %b %Y}: {shown}." if data_date
                                else f"Joined the screen: {shown}.", _ev(new=names, total=len(matches), screen=screen_name, date=data_date),
                                new[0] if len(new) == 1 else None, names[0] if len(new) == 1 else None,
                                f"/screener?screen={alert['target']}")
                    fired += _store_fire(alert, fire, data_date, notify_on)
            _set_state(alert["id"], "matches", True, sorted(matches))
    else:
        for fire in results[:MAX_FIRES_PER_RUN]:
            fired += _store_fire(alert, fire, data_date, notify_on)
    return fired


def evaluate_all(state=None, only: int | None = None) -> dict:
    data_date = duck.scalar("SELECT max(last_trade_date) FROM screener_snapshot") if duck.scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'") else None
    notify_on = bool(sqlite.get_setting("alert_notifications", True))
    rows = sqlite.query("SELECT * FROM alerts WHERE enabled = 1" + (" AND id = ?" if only else ""), (only,) if only else ())
    stats: dict = {"alerts": len(rows), "fired": 0, "errors": 0, "data_date": data_date.isoformat() if data_date else None}
    for r in rows:
        if state:
            if state.cancel.is_set():
                break
            state.progress = f"alert: {r['name'][:40]}"
        err = None
        try:
            stats["fired"] += evaluate_one(_alert_row(r), data_date, notify_on)
        except Exception as exc:
            stats["errors"] += 1
            err = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("alert %s failed:\n%s", r["id"], traceback.format_exc())
        sqlite.execute("UPDATE alerts SET last_checked_at = ?, last_data_date = ?, last_error = ? WHERE id = ?",
                       (_now(), stats["data_date"], err, r["id"]))
    sqlite.set_setting("alerts_checked_at", datetime.now(config.IST).replace(microsecond=0).isoformat())
    return stats


# ----------------------------------------------------------------------------- notifications (delivered by the Mac shell)

def pending_notifications(limit: int = 4) -> list[dict]:
    """Events waiting for a Mac notification. Older than three days: shown in the app only."""
    cutoff = (datetime.fromisoformat(_now()) - timedelta(days=NOTIFY_MAX_AGE_DAYS)).isoformat()
    rows = sqlite.query("SELECT id, title, body, alert_name, link FROM alert_events WHERE notify = 1 AND notified_at IS NULL AND fired_at >= ? "
                        "ORDER BY fired_at, id", (cutoff,))
    if not rows:
        return []
    out = [{"ids": [r["id"]], "title": r["title"], "body": r["body"], "subtitle": f"Alert: {r['alert_name']}"[:80], "path": r["link"] or "/alerts"}
           for r in rows[:limit]]
    rest = rows[limit:]
    if rest:
        out.append({"ids": [r["id"] for r in rest], "title": f"{len(rest)} more Market Lens alerts", "path": "/alerts",
                    "body": "; ".join(r["title"] for r in rest[:5])[:200], "subtitle": "Open Alerts to see them all"})
    return out


def ack_notifications(ids: list[int], via: str | None = None) -> int:
    if not ids:
        return 0
    marks = ", ".join("?" for _ in ids)
    sqlite.execute(f"UPDATE alert_events SET notified_at = ? WHERE notified_at IS NULL AND id IN ({marks})", (_now(), *ids))
    return len(ids)


def menu_items(limit: int = 5) -> dict:
    rows = sqlite.query("SELECT id, title, link, fired_at FROM alert_events ORDER BY fired_at DESC, id DESC LIMIT ?", (limit,))
    unread = sqlite.query("SELECT count(*) AS n FROM alert_events WHERE read_at IS NULL")[0]["n"]
    return {"unread": unread, "recent": [{"id": r["id"], "title": r["title"][:70], "path": r["link"] or "/alerts"} for r in rows]}
