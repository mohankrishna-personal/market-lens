"""PEAD research engine: the event database, scanner, event study and results calendar.

Events are built from what is already stored (no network): results-filing listings and
announcements give the first public moment of each quarterly result; quarterly facts give the
surprise; NSE bars give the price reaction. The maths lives in calc/pead.py.

Strictness rules (see docs/DECISIONS.md, decisions 48-55)
- Event time = the earliest of the results-filing listing time and a matched results announcement
  ("Outcome of Board Meeting" carrying the results), never a meeting notice or a clarification.
- Day 0 placement uses the exchange calendar: a filing at or after 15:30, or on a non-session day,
  trades first on the next session.
- Figures are point-in-time: earlier quarters only if filed before the event; the event's own
  quarter only from the original release (filed within 24 hours of its first listing). Figures
  restated later are not used for earlier events.
- EPS is put on one share base with the splits and bonuses known at the event.
- Prices are split/bonus adjusted. Securities that later stopped trading stay in the sample.
"""
from __future__ import annotations

import bisect
import logging
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

import pandas as pd

from ..calc import pead as P
from ..calc import ratios as R
from ..calc.core import growth_pct, num
from ..calc.periods import estimated_filing_date, fiscal_label
from ..db import duck, sqlite
from .sectors import SECTOR_INDEX

log = logging.getLogger("marketlens.pead")

CALC_VERSION = 1
BENCHMARK = "Nifty 500"
PRE, POST = 20, 120                 # relative days stored per event
EST_FROM, EST_TO = -250, -30        # market-model estimation window
SAME_RELEASE = timedelta(hours=24)  # own-quarter figures must come from the original release
ANNOUNCEMENT_LEAD = timedelta(hours=36)
RESULT_SUBJECTS = ("outcome of board meeting", "integrated filing- financial", "integrated filing - financial",
                   "financial result updates")
NOTICE_WORDS = ("to consider", "will consider", "will be held", "is scheduled", "intimation", "intimate")
QUARTER_ENDS = {(3, 31), (6, 30), (9, 30), (12, 31)}


# ============================================================================ calendar and prices

def sessions() -> list[date]:
    """NSE sessions: days with NSE equity bars or a Nifty 50 close."""
    rows = duck.rows("SELECT DISTINCT date FROM price_bars WHERE exchange = 'NSE' "
                     "UNION SELECT date FROM index_bars WHERE index_name = 'Nifty 50' ORDER BY 1")
    return [r["date"] for r in rows]


def _index_closes(name: str) -> dict[date, float]:
    return {r["date"]: r["close"] for r in duck.rows(
        "SELECT date, close FROM index_bars WHERE index_name = ? AND close > 0", [name])}


def _bars(isins: list[str]) -> dict[str, pd.DataFrame]:
    if not isins:
        return {}
    df = duck.cursor().execute(
        "SELECT isin, date, open, high, low, close, volume, turnover, deliv_pct, close_unadjusted, adj_factor "
        "FROM price_bars_adj WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?)) AND close > 0 ORDER BY isin, date",
        [isins]).df()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return {str(isin): g.set_index("date") for isin, g in df.groupby("isin")}


# ============================================================================ price breaks

BREAK_MOVE = 0.25        # an adjusted one-day move this large next to a corporate action is a data break
SHARE_BASE_KINDS = ("split", "consolidation", "bonus", "isin_change")


def price_breaks(isins: list[str] | None = None) -> dict[str, list[dict]]:
    """Days on which the split/bonus-adjusted price series jumps by 25% or more within three days of a
    corporate action or an ISIN change. Such a jump is a recording problem (a bonus of debentures read
    as a share bonus, a split recorded twice or not at all) or a demerger, not a market move, so the
    research layer does not treat it as a return. kind: "factor" when an adjustment factor applied that
    day caused it (that factor is not trusted); "unadjusted" when no factor was applied."""
    flt, params = "", []
    if isins is not None:
        flt, params = "AND isin IN (SELECT unnest(?))", [isins]
    rows = duck.rows(
        f"""WITH r AS (
                SELECT isin, date, close / lag(close) OVER w - 1 AS adj_ret,
                       close_unadjusted / lag(close_unadjusted) OVER w - 1 AS raw_ret
                FROM price_bars_adj WHERE exchange = 'NSE' AND close > 0 {flt}
                WINDOW w AS (PARTITION BY isin ORDER BY date)),
            ev AS (
                SELECT isin, ex_date AS d, action_type AS kind, purpose_raw AS what FROM corporate_actions
                WHERE action_type <> 'dividend' AND upper(purpose_raw) NOT LIKE '%GENERAL MEETING%'
                UNION ALL
                SELECT isin, changed_on, 'isin_change', 'ISIN changed from ' || old_isin FROM isin_aliases)
            SELECT r.isin, r.date, r.adj_ret, r.raw_ret, list(DISTINCT ev.kind) AS kinds,
                   string_agg(DISTINCT ev.what, '; ') AS actions
            FROM r JOIN ev ON ev.isin = r.isin AND r.date BETWEEN ev.d - INTERVAL 3 DAY AND ev.d + INTERVAL 3 DAY
            WHERE abs(r.adj_ret) >= {BREAK_MOVE}
            GROUP BY ALL ORDER BY r.isin, r.date""", params)
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        applied = abs((r["adj_ret"] or 0) - (r["raw_ret"] or 0)) > 0.02
        out[r["isin"]].append({"date": r["date"], "adj_ret": r["adj_ret"], "raw_ret": r["raw_ret"],
                               "kind": "factor" if applied else "unadjusted", "actions": r["actions"],
                               "share_base": (not applied) and any(k in SHARE_BASE_KINDS for k in (r["kinds"] or []))})
    return dict(out)


def break_text(b: dict) -> str:
    move = (b["adj_ret"] or 0) * 100
    why = ("an adjustment factor recorded that day does not match the traded prices" if b["kind"] == "factor"
           else "the corporate action is not price-adjusted")
    return f"{b['date']:%d %b %Y}: adjusted price moved {move:+.0f}% ({why}; {b['actions']})"


# ============================================================================ building events

def _release_times() -> list[dict]:
    rows = duck.rows(
        """SELECT r.isin, r.period_end, min(r.filed_at) AS listing_time,
                  arg_min(r.xbrl_file, r.filed_at) AS xbrl_file, arg_min(r.symbol, r.filed_at) AS symbol
           FROM result_filings r
           WHERE r.filed_at IS NOT NULL AND CAST(r.filed_at AS DATE) > r.period_end
           GROUP BY ALL""")
    return [r for r in rows if (r["period_end"].month, r["period_end"].day) in QUARTER_ENDS]


def _announcements() -> dict[str, list[dict]]:
    rows = duck.rows(
        "SELECT isin, broadcast_at, attachment_url, lower(subject) AS subject, lower(coalesce(text, '')) AS text "
        "FROM announcements WHERE category = 'results' AND broadcast_at IS NOT NULL AND isin IS NOT NULL")
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        subj, text = r["subject"] or "", r["text"]
        if not any(subj.startswith(s) for s in RESULT_SUBJECTS):
            continue
        if subj.startswith("outcome of board meeting") and "financial result" not in text:
            continue
        if any(w in text for w in NOTICE_WORDS) and "submitted" not in text:
            continue                                     # a notice of a future meeting is not the result
        out[r["isin"]].append(r)
    return out


def match_announcement(candidates: list[dict], period_end: date, listing_time: datetime) -> dict | None:
    """The earliest results announcement that belongs to this release: after the quarter ended, and no
    more than 36 hours before (and not after) the results-filing listing."""
    best = None
    for a in candidates:
        t = a["broadcast_at"]
        if t.date() <= period_end or t > listing_time or t < listing_time - ANNOUNCEMENT_LEAD:
            continue
        if best is None or t < best["broadcast_at"]:
            best = a
    return best


def _facts(isins: list[str]) -> dict[str, list[tuple]]:
    """(basis, period_type, period_end, line_item, value, filed_at, priority, statement) per isin."""
    if not isins:
        return {}
    rows = duck.cursor().execute(
        """SELECT f.isin, f.basis, f.period_type, f.period_end, f.line_item, CAST(f.value AS DOUBLE) AS value,
                  f.filed_at, COALESCE(p.priority, 0) AS prio, COALESCE(s.statement, 'pl') AS stmt
           FROM fundamentals f LEFT JOIN source_priority p USING (source) LEFT JOIN line_item_statement s USING (line_item)
           WHERE f.status <> 'demo' AND f.isin IN (SELECT unnest(?))""", [isins]).fetchall()
    out: dict[str, list[tuple]] = defaultdict(list)
    for isin, basis, ptype, pend, item, value, filed, prio, stmt in rows:
        if filed is None:
            filed = estimated_filing_date(ptype, pend)
        out[isin].append((basis, ptype, pend, item, value, filed, prio, stmt))
    return out


def _pick(rows: list[tuple]) -> dict[str, dict[date, dict]]:
    """basis -> period_end -> {item: value, '_filed': {item: filed_at}}; one source per statement."""
    best: dict[tuple, int] = {}
    for basis, _pt, pend, _item, _v, _f, prio, stmt in rows:
        k = (basis, pend, stmt)
        if prio > best.get(k, -1):
            best[k] = prio
    out: dict[str, dict[date, dict]] = defaultdict(lambda: defaultdict(dict))
    for basis, _pt, pend, item, value, filed, prio, stmt in rows:
        if best.get((basis, pend, stmt)) != prio:
            continue
        d = out[basis][pend]
        d[item] = value
        d.setdefault("_filed", {})[item] = filed
    return out


def _quarter_view(facts: list[tuple], q_end: date, event_time: datetime, release_limit: datetime) -> dict[str, dict[date, dict]]:
    allowed = [r for r in facts if r[1] == "Q" and (
        (r[2] == q_end and r[5] <= release_limit) or (r[2] < q_end and r[5] <= event_time))]
    return _pick(allowed)


def _annual_view(facts: list[tuple], event_time: datetime) -> dict[str, dict[date, dict]]:
    return _pick([r for r in facts if r[1] == "A" and r[5] <= event_time])


def _revenue(d: dict, lender: bool) -> float | None:
    v = R.resolve(d, "revenue")
    if v is None and lender:
        v = num(d.get("interest_earned"))
    return v


def _op_profit(d: dict, lender: bool) -> float | None:
    """EBITDA for companies; pre-provision operating profit for lenders."""
    return R.resolve(d, "operating_profit") if lender else R.resolve(d, "ebitda")


def _series(view: dict[date, dict], fn) -> dict[int, float | None]:
    return {P.quarter_index(pend): fn(d) for pend, d in view.items()}


def _surprise(view_by_basis: dict[str, dict[date, dict]], q_end: date, at: date, factors: list[tuple[date, float]],
              lender: bool) -> dict:
    """SUE per basis, and growth/margin surprise on the headline basis (C when it has this quarter's EPS)."""
    q = P.quarter_index(q_end)
    res: dict = {"by_basis": {}, "figures": []}
    for basis, view in view_by_basis.items():
        eps_map: dict[int, float | None] = {}
        for pend, d in view.items():
            e = num(d.get("eps_basic"))
            filed = d.get("_filed", {}).get("eps_basic")
            eps_map[P.quarter_index(pend)] = P.adjust_eps(e, filed.date(), at, factors) if e is not None and filed else None
        res["by_basis"][basis] = {"sue": P.sue(eps_map, q), "has_q": q_end in view and num(view[q_end].get("eps_basic")) is not None
                                  or (q_end in view and _revenue(view[q_end], lender) is not None)}
    order = [b for b in ("C", "S") if b in res["by_basis"] and res["by_basis"][b]["has_q"]]
    if not order:
        return res
    basis = order[0]
    res["basis"] = basis
    view = view_by_basis[basis]
    rev = _series(view, lambda d: _revenue(d, lender))
    opp = _series(view, lambda d: _op_profit(d, lender))
    pat = _series(view, lambda d: num(d.get("pat")))
    pat_ex = _series(view, lambda d: P.pat_excluding_exceptionals(d.get("pat"), d.get("exceptional_items"), d.get("pbt"),
                                                                  d.get("tax")))
    res["rev"] = P.growth_surprise(rev, q)
    res["opp"] = P.growth_surprise(opp, q)
    res["pat"] = P.growth_surprise(pat, q)
    res["pat_ex_yoy"], _ = growth_pct(pat_ex.get(q), pat_ex.get(q - 4))
    cur = view.get(q_end, {})
    pbt, exc = num(cur.get("pbt")), num(cur.get("exceptional_items"))
    res["exceptional_share_pct"] = (100.0 * abs(exc) / pbt) if exc is not None and pbt and pbt > 0 else (
        0.0 if exc is None and pbt is not None else None)
    if not lender:
        res["margin_yoy_bps"] = P.margin_bps(opp.get(q), rev.get(q), opp.get(q - 4), rev.get(q - 4))
        res["margin_qoq_bps"] = P.margin_bps(opp.get(q), rev.get(q), opp.get(q - 1), rev.get(q - 1))
    for b, v in view_by_basis.items():
        for item, fn in (("revenue", lambda d: _revenue(d, lender)), ("ebitda" if not lender else "ppop", lambda d: _op_profit(d, lender)),
                         ("pat", lambda d: num(d.get("pat"))), ("eps_basic", lambda d: num(d.get("eps_basic"))),
                         ("pat_ex_exceptional", lambda d: P.pat_excluding_exceptionals(
                             d.get("pat"), d.get("exceptional_items"), d.get("pbt"), d.get("tax")))):
            s = _series(v, fn)
            if s.get(q) is None and s.get(q - 4) is None:
                continue
            filed = v.get(q_end, {}).get("_filed", {})
            res["figures"].append({"basis": b, "line_item": item, "current": s.get(q), "year_ago": s.get(q - 4),
                                   "prev_quarter": s.get(q - 1), "unit": "INR" if item == "eps_basic" else "INR_CR",
                                   "filed_at": min(filed.values()) if filed else None})
    return res


def _annual_quality(annual: dict[str, dict[date, dict]], basis: str | None, kind: str | None) -> tuple[float | None, float | None]:
    """(ROCE %, CFO / PAT) from the latest full year filed before the event, through the ratio engine."""
    for b in [basis, "C", "S"]:
        view = annual.get(b or "")
        if not view:
            continue
        years = sorted(p for p, d in view.items() if num(d.get("pat")) is not None or num(d.get("revenue")) is not None)
        if not years:
            continue
        y = years[-1]
        prev = view.get(date(y.year - 1, y.month, y.day if not (y.month == 2 and y.day == 29) else 28), {})
        ctx = R.Ctx(pl=view[y], cf=view[y], bs=view[y], bs_prev=prev, basis=b, financial_kind=kind)
        m = R.compute(ctx)
        return (m["roce"].value if "roce" in m else None), (m["cfo_to_pat"].value if "cfo_to_pat" in m else None)
    return None, None


def _price_block(bars: pd.DataFrame | None, cal: list[date], d0i: int, bench: dict[date, float],
                 sector: dict[date, float] | None, breaks: set[date] | None = None) -> dict:
    out: dict = {"returns": []}
    if bars is None or bars.empty:
        out["status"] = "no_prices"
        return out
    lo, hi = max(0, d0i - 251), min(len(cal) - 1, d0i + POST)
    days = cal[lo:hi + 1]
    close = bars["close"]
    stock = [close.get(d) for d in days]
    sp = P.span_returns(stock, [bench.get(d) for d in days])
    ss = P.span_returns(stock, [sector.get(d) for d in days]) if sector else [(None, None)] * len(days)
    rel = [i + lo - d0i for i in range(len(days))]
    hit = [i for i, d in enumerate(days) if breaks and d in breaks]
    for i in hit:                               # a data break is not a return: leave that session out
        sp[i] = (None, None)
        ss[i] = (None, None)
    out["price_breaks"] = ",".join(days[i].isoformat() for i in hit if rel[i] >= -PRE) or None
    mm = P.market_model([sp[i] for i, r in enumerate(rel) if EST_FROM <= r <= EST_TO])
    ar: dict[int, float | None] = {}
    for i, r in enumerate(rel):
        if r < -PRE:
            continue
        rs, rb = sp[i]
        ar[r] = P.abnormal(rs, rb)
        out["returns"].append({"rel_day": r, "date": days[i], "ret": rs, "ar_mkt": ar[r],
                               "ar_sector": P.abnormal(ss[i][0], ss[i][1]) if sector else None,
                               "ar_mm": P.abnormal(rs, rb, mm) if mm else None})
    out.update({"beta": mm.beta if mm else None, "alpha": mm.alpha if mm else None, "mm_n": mm.n if mm else None,
                "ar0": ar.get(0)})
    for key, a, b in P.WINDOWS[1:]:
        out[f"car_{key}"] = P.window_car(ar, a, b)

    d0 = cal[d0i]
    before = bars[bars.index < d0]
    if before.empty:
        out["status"] = "no_prices"
        return out
    prev = before.iloc[-1]
    out["prev_close"], out["prev_close_raw"] = float(prev["close"]), float(prev["close_unadjusted"])
    if d0 in bars.index:
        bar = bars.loc[d0]
        o, h, lw, c = (num(bar["open"]), num(bar["high"]), num(bar["low"]), num(bar["close"]))
        out.update({"day0_open": o, "day0_high": h, "day0_low": lw, "day0_close": c})
        out["gap_pct"] = (o / out["prev_close"] - 1) * 100 if o else None
        out["day0_ret"] = (c / out["prev_close"] - 1) * 100 if c else None
        out["close_in_range"] = (c - lw) / (h - lw) if c is not None and h is not None and lw is not None and h > lw else None
        last20 = before.tail(20)
        vols = [v for v in last20["volume"].tolist() if num(v) is not None]
        v0 = num(bar["volume"])
        if len(vols) >= 10 and statistics.fmean(vols) > 0 and v0 is not None:
            out["vol_ratio"] = v0 / statistics.fmean(vols)
        dl = [v for v in last20["deliv_pct"].tolist() if num(v) is not None]
        out["deliv_pct"] = num(bar["deliv_pct"])
        if out["deliv_pct"] is not None and len(dl) >= 10:
            out["deliv_spike"] = out["deliv_pct"] - statistics.fmean(dl)
    else:
        out["day0_note"] = "the stock did not trade on Day 0"
    tv = [v for v in before.tail(20)["turnover"].tolist() if num(v) is not None]
    out["adv20_cr"] = statistics.fmean(tv) / 1e7 if len(tv) >= 10 else None
    year = before.tail(250)
    if len(year) >= 120:
        out["dist_52w_high"] = (out["prev_close"] / float(year["high"].max()) - 1) * 100
    if d0i >= 61:
        start_day = cal[d0i - 61]
        s0 = before[before.index <= start_day]
        b0, b1 = bench.get(start_day), bench.get(cal[d0i - 1])
        if not s0.empty and b0 and b1 and (cal[d0i - 1] - s0.index[-1]).days < 200:
            out["rs_pre_60"] = ((out["prev_close"] / float(s0.iloc[-1]["close"]) - 1) - (b1 / b0 - 1)) * 100
    out["sessions_after"] = min(POST, len(cal) - 1 - d0i)
    out["status"] = "ok"
    return out


def build_events(state=None) -> dict:
    """Rebuild the event database from stored filings and prices. Deterministic and idempotent."""
    started = datetime.now()
    cal = sessions()
    cal_idx = {d: i for i, d in enumerate(cal)}
    releases = _release_times()
    isins = sorted({r["isin"] for r in releases})
    sec = {r["isin"]: r for r in duck.rows(
        "SELECT isin, nse_symbol, name, status, industry, financial_kind FROM securities WHERE isin IN (SELECT unnest(?))", [isins])}
    anns = _announcements()
    facts = _facts(isins)
    breaks = price_breaks(isins)
    distrusted = {(isin, b["date"]) for isin, bs in breaks.items() for b in bs if b["kind"] == "factor"}
    factors: dict[str, list[tuple[date, float]]] = defaultdict(list)
    for r in duck.rows("SELECT isin, ex_date, factor FROM adjustment_factors ORDER BY ex_date"):
        if (r["isin"], r["ex_date"]) not in distrusted:      # a factor that breaks the price series is not trusted
            factors[r["isin"]].append((r["ex_date"], r["factor"]))
    mcaps: dict[str, list[tuple[date, float]]] = defaultdict(list)
    for r in duck.rows("SELECT isin, date, market_cap FROM mcap_daily WHERE market_cap > 0 AND isin IN (SELECT unnest(?)) "
                       "ORDER BY date", [isins]):
        mcaps[r["isin"]].append((r["date"], r["market_cap"]))
    bench = _index_closes(BENCHMARK)
    sector_cache: dict[str, dict[date, float]] = {}
    last_bar = {r["isin"]: r["d"] for r in duck.rows(
        "SELECT isin, max(date) AS d FROM price_bars WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?)) GROUP BY 1", [isins])}

    events, figures, returns = [], [], []
    by_isin: dict[str, list[dict]] = defaultdict(list)
    for r in releases:
        by_isin[r["isin"]].append(r)
    if state is not None:
        state.total = len(by_isin)
    now = duck.now()
    for n_done, (isin, rels) in enumerate(sorted(by_isin.items())):
        if state is not None:
            if state.cancel.is_set():
                break
            state.done = n_done
            state.progress = sec.get(isin, {}).get("nse_symbol") or isin
        s = sec.get(isin, {})
        kind = s.get("financial_kind")
        lender = kind in ("bank", "nbfc")
        industry = s.get("industry")
        sidx = SECTOR_INDEX.get(industry or "")
        if sidx and sidx not in sector_cache:
            sector_cache[sidx] = _index_closes(sidx)
        sector = sector_cache.get(sidx) if sidx else None
        bars = _bars([isin]).get(isin)
        f_rows = facts.get(isin, [])
        for rel in sorted(rels, key=lambda x: x["period_end"]):
            q_end, listing = rel["period_end"], rel["listing_time"]
            ann = match_announcement(anns.get(isin, []), q_end, listing)
            event_time = ann["broadcast_at"] if ann else listing
            d0, timing, reason = P.day0(event_time, cal)
            ev: dict = {
                "event_id": f"{isin}:{q_end.isoformat()}", "isin": isin, "symbol": s.get("nse_symbol") or rel["symbol"],
                "name": s.get("name"), "period_end": q_end, "fiscal_label": fiscal_label("Q", q_end),
                "event_time": event_time, "time_source": "announcement" if ann else "filing_listing",
                "listing_time": listing, "announcement_time": ann["broadcast_at"] if ann else None,
                "timing_class": timing, "day0": d0, "day0_reason": reason,
                "knowledge_cutoff": P.knowledge_cutoff(d0, timing) if d0 and timing else None,
                "source_url": (ann or {}).get("attachment_url") or (
                    f"https://nsearchives.nseindia.com/corporate/xbrl/{rel['xbrl_file']}" if rel.get("xbrl_file") else None),
                "security_status": s.get("status"), "industry": industry, "sector_index": sidx, "is_lender": lender,
                "calc_version": CALC_VERSION, "computed_at": now, "last_traded": last_bar.get(isin),
            }
            # ---- surprise (point in time)
            qview = _quarter_view(f_rows, q_end, event_time, listing + SAME_RELEASE)
            sp = _surprise(qview, q_end, event_time.date(), factors.get(isin, []), lender)
            # EPS on two share bases: a split/bonus that left no adjustment between the oldest quarter used and now.
            oldest = q_end - timedelta(days=4 * 365 + 10)
            base_breaks = [b for b in breaks.get(isin, []) if b["share_base"] and oldest < b["date"] <= event_time.date()]
            if base_breaks:
                for v in sp["by_basis"].values():
                    v["sue"].reason = (f"a split, bonus or ISIN change on {base_breaks[0]['date']:%d %b %Y} is not recorded with "
                                       "an adjustment factor, so earlier EPS may be on a different share base")
                    v["sue"].value = None
            for b, v in sp["by_basis"].items():
                ev[f"sue_{b.lower()}"] = v["sue"].value
            basis = sp.get("basis")
            ev["basis"] = basis
            if basis:
                su = sp["by_basis"][basis]["sue"]
                ev.update({"sue": su.value, "sue_n": su.n, "sue_sigma": su.sigma, "sue_flags": ",".join(su.flags) or None,
                           "sue_reason": su.reason, "eps": su.eps, "eps_year_ago": su.eps_year_ago})
                for pre, key in (("rev", "rev"), ("ebitda", "opp"), ("pat", "pat")):
                    g = sp[key]
                    ev[f"{pre}_yoy"], ev[f"{pre}_qoq"] = g["yoy"], g["qoq"]
                    ev[f"{pre}_qoq_vs_season"] = g["qoq_vs_season"]
                ev["rev_yoy_accel"] = sp["rev"]["yoy_accel"]
                ev["pat_ex_yoy"] = sp["pat_ex_yoy"]
                ev["exceptional_share_pct"] = sp["exceptional_share_pct"]
                ev["margin_yoy_bps"] = sp.get("margin_yoy_bps")
                ev["margin_qoq_bps"] = sp.get("margin_qoq_bps")
            else:
                later = [r[5] for r in f_rows if r[1] == "Q" and r[2] == q_end and r[5] > listing + SAME_RELEASE]
                ev["sue_reason"] = (
                    f"the figures on file for this quarter come from a later filing ({min(later):%d %b %Y}), not the "
                    "original release, so they are not used for this event" if later else
                    "quarterly figures for this quarter are not loaded (load its filings to include it)")
            for fg in sp["figures"]:
                figures.append({"event_id": ev["event_id"], "source": "nse_xbrl", **fg})
            ev["roce"], ev["cfo_to_pat"] = _annual_quality(_annual_view(f_rows, event_time), basis, kind)
            # ---- prices
            if d0 is None or d0 not in cal_idx:
                ev["status"] = "before_price_history" if (reason or "").startswith("filed before") else "awaiting_day0"
            else:
                pb = _price_block(bars, cal, cal_idx[d0], bench, sector, {b["date"] for b in breaks.get(isin, [])})
                for row in pb.pop("returns"):
                    returns.append({"event_id": ev["event_id"], **row})
                note = pb.pop("day0_note", None)
                if note:
                    ev["day0_reason"] = note
                ev.update(pb)
                ev["gap_meaningful"] = timing != "during_market"
                # market cap on Day -1: the exchange figure, else shares (filed by then) x price
                mc = mcaps.get(isin, [])
                prev_day = cal[cal_idx[d0] - 1] if cal_idx[d0] > 0 else None
                if prev_day and mc:
                    i = bisect.bisect_right([m[0] for m in mc], prev_day) - 1
                    if i >= 0 and (prev_day - mc[i][0]).days <= 7:
                        ev["mcap_cr"], ev["mcap_basis"] = mc[i][1] / 1e7, "exchange"
                if ev.get("mcap_cr") is None and ev.get("prev_close_raw"):
                    shares = None
                    for b in [basis, "C", "S"]:
                        view = qview.get(b or "", {})
                        pts = sorted((p, d.get("shares_outstanding")) for p, d in view.items() if num(d.get("shares_outstanding")))
                        if pts:
                            shares = pts[-1][1]
                            break
                    if shares:
                        ev["mcap_cr"], ev["mcap_basis"] = shares * ev["prev_close_raw"] / 1e7, "shares_x_price"
                if ev["status"] == "ok" and not basis:
                    ev["status"] = "no_figures"
            events.append(ev)

    ev_df = pd.DataFrame(events)
    cols = [r["column_name"] for r in duck.rows(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'pead_events' ORDER BY ordinal_position")]
    for c in cols:
        if c not in ev_df.columns:
            ev_df[c] = None
    ev_df = ev_df[cols]
    fig_df = pd.DataFrame(figures, columns=["event_id", "basis", "line_item", "current", "year_ago", "prev_quarter", "unit",
                                            "source", "filed_at"]).drop_duplicates(["event_id", "basis", "line_item"])
    ret_df = pd.DataFrame(returns, columns=["event_id", "rel_day", "date", "ret", "ar_mkt", "ar_sector", "ar_mm"])
    cur = duck.cursor()
    cur.execute("BEGIN TRANSACTION")
    try:
        cur.execute("DELETE FROM pead_events")
        cur.execute("DELETE FROM pead_event_figures")
        cur.execute("DELETE FROM pead_event_returns")
        if len(ev_df):
            cur.register("ev_df", ev_df)
            cur.execute("INSERT INTO pead_events BY NAME SELECT * FROM ev_df")
            cur.unregister("ev_df")
        if len(fig_df):
            cur.register("fig_df", fig_df)
            cur.execute("INSERT INTO pead_event_figures BY NAME SELECT * FROM fig_df")
            cur.unregister("fig_df")
        if len(ret_df):
            cur.register("ret_df", ret_df)
            cur.execute("INSERT INTO pead_event_returns BY NAME SELECT * FROM ret_df")
            cur.unregister("ret_df")
        cur.execute("INSERT OR REPLACE INTO pead_meta VALUES ('built_at', ?), ('calc_version', ?), ('sessions_to', ?)",
                    [datetime.now().isoformat(timespec="seconds"), str(CALC_VERSION), cal[-1].isoformat() if cal else ""])
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    stats = {"events": len(ev_df), "companies": len(by_isin), "with_sue": int(ev_df["sue"].notna().sum()) if len(ev_df) else 0,
             "returns_rows": len(ret_df), "seconds": round((datetime.now() - started).total_seconds(), 1)}
    log.info("PEAD events rebuilt: %s", stats)
    return stats


# ============================================================================ reading

def _meta() -> dict[str, str]:
    return {str(r["key"]): str(r["value"]) for r in duck.rows("SELECT key, value FROM pead_meta")}


def _plain(v):
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, float):
        return num(v)
    return v


def _clean(rows: list[dict]) -> list[dict]:
    return [{k: _plain(v) for k, v in r.items()} for r in rows]


def status() -> dict:
    meta = _meta()
    counts = {r["status"]: r["n"] for r in duck.rows("SELECT coalesce(status, 'unknown') AS status, count(*) AS n FROM pead_events GROUP BY 1")}
    agg = duck.one("""SELECT count(*) AS events, count(DISTINCT isin) AS companies, count(sue) AS with_sue,
                             min(day0) AS first_day0, max(day0) AS last_day0,
                             count(DISTINCT CASE WHEN security_status = 'inactive' THEN isin END) AS inactive_companies,
                             count(*) FILTER (WHERE time_source = 'announcement') AS from_announcement
                      FROM pead_events""") or {}
    timing = {r["timing_class"] or "unknown": r["n"] for r in duck.rows(
        "SELECT timing_class, count(*) AS n FROM pead_events GROUP BY 1")}
    return {"built_at": meta.get("built_at"), "calc_version": meta.get("calc_version"), "sessions_to": meta.get("sessions_to"),
            "counts": counts, "timing": timing, **{k: _plain(v) for k, v in agg.items()},
            "notes": _sample_notes(agg)}


def _sample_notes(agg: dict) -> list[str]:
    notes = [
        "Events exist only for companies whose exchange results filings are loaded (Data Management → Load results "
        "from NSE filings, or Refresh on a company page).",
        "Consensus surprise is hidden: no licensed estimates provider is configured, and estimates are never made up.",
        "Quarterly figures come from XBRL filings (about FY2019 onwards), so SUE starts around 2021-22, once 12 earlier "
        "quarters exist.",
    ]
    if agg and not agg.get("inactive_companies"):
        notes.append("Survivorship: none of the loaded companies has since stopped trading, because the companies were "
                     "chosen from today's index lists. Results may look better than a sample that includes failures.")
    return notes


def events(ident_isin: str | None = None, limit: int = 400, offset: int = 0, q: str | None = None) -> dict:
    where, params = ["1=1"], []
    if ident_isin:
        where.append("isin = ?")
        params.append(ident_isin)
    if q:
        where.append("(symbol ILIKE ? OR name ILIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    sql = f"SELECT * FROM pead_events WHERE {' AND '.join(where)} ORDER BY event_time DESC LIMIT ? OFFSET ?"
    rows = duck.rows(sql, [*params, limit, offset])
    total = duck.scalar(f"SELECT count(*) FROM pead_events WHERE {' AND '.join(where)}", params)
    return {"rows": _clean(rows), "total": total, "meta": _meta()}


def event_detail(event_id: str) -> dict | None:
    ev = duck.one("SELECT * FROM pead_events WHERE event_id = ?", [event_id])
    if not ev:
        return None
    figs = duck.rows("SELECT * FROM pead_event_figures WHERE event_id = ? ORDER BY basis, line_item", [event_id])
    rets = duck.rows("SELECT rel_day, date, ret, ar_mkt, ar_sector, ar_mm FROM pead_event_returns WHERE event_id = ? "
                     "ORDER BY rel_day", [event_id])
    car: dict[str, float | None] = {"mkt": 0.0, "sector": 0.0, "mm": 0.0}
    for r in rets:
        for k in car:
            v = r[f"ar_{k}"]
            car[k] = None if car[k] is None or v is None else car[k] + v  # type: ignore[operator]
            r[f"car_{k}"] = car[k]
    others = duck.rows("SELECT event_id, fiscal_label, day0, sue, car_d2_20, car_d2_60, timing_class FROM pead_events "
                       "WHERE isin = ? ORDER BY period_end DESC", [ev["isin"]])
    flags = [P.SUE_FLAG_TEXT.get(f, f) for f in (ev.get("sue_flags") or "").split(",") if f]
    from . import concall  # late import: the document services are not needed for the rest of PEAD

    try:
        tone = concall.tone_for_event(ev["isin"], ev["period_end"])
    except Exception:                           # the tone is context; never fail the event view for it
        tone = None
    return {"event": _clean([ev])[0], "figures": _clean(figs), "returns": _clean(rets), "history": _clean(others),
            "sue_flags_text": flags, "timing_labels": P.TIMING_LABELS,
            "concall_tone": tone, "concall_tone_note": (
                "A word count of the quarter's concall transcript in your library, shown for context. It is not part of SUE, "
                "the PEAD Score or any backtest." if tone else
                "No concall transcript for this quarter is in your library. Fetch it on the company's Documents tab to see its tone.")}


# ============================================================================ scanner

SCREENS: dict[str, dict] = {
    "recent": {"name": "All recent results", "rule": "Latest result of each company, Day 0 within the last 60 sessions"},
    "fresh_positive": {"name": "Fresh positive surprises", "rule": "Day 0 within the last 10 sessions and SUE at least 1"},
    "gap_hold": {"name": "Gap-up on high volume that held",
                 "rule": "Opened at least 2% above the previous close (filed outside market hours), Day 0 volume at least "
                         "2x its 20-session average, and the latest close still at or above the Day 0 open; within 20 sessions"},
    "consecutive_beats": {"name": "Consecutive beats (3+ quarters)",
                          "rule": "SUE above 0 in each of the latest three quarters (a beat here means EPS above the same "
                                  "quarter last year by more than usual; there are no consensus estimates)"},
    "negative_drift": {"name": "Negative-surprise drifters (avoid list)",
                       "rule": "SUE at or below -1 and the abnormal return since Day 0 still negative; within 60 sessions"},
    "preset": {"name": "Community starting preset (editable)",
               "rule": "PAT growth > 20% AND latest-quarter sales growth > 20% AND ROCE > 20% AND market cap between "
                       "Rs 500 and Rs 15,000 crore AND EBITDA margin up year on year. A common community starting point, "
                       "not a recommendation; lenders have no ROCE and drop out."},
}
DEFAULT_PRESET = {"pat_yoy_min": 20.0, "rev_yoy_min": 20.0, "roce_min": 20.0, "mcap_min_cr": 500.0, "mcap_max_cr": 15000.0,
                  "margin_expansion": True}


def weights() -> dict[str, float]:
    saved = sqlite.get_setting("pead_weights") or {}
    out = dict(P.DEFAULT_PEAD_WEIGHTS)
    for k, v in saved.items():
        x = num(v)
        if k in out and x is not None and x >= 0:
            out[k] = x
    return out


def save_weights(body: dict) -> dict[str, float]:
    clean = {k: float(v) for k, v in body.items() if k in P.DEFAULT_PEAD_WEIGHTS and num(v) is not None and 0 <= float(v) <= 100}
    sqlite.set_setting("pead_weights", clean)
    return weights()


def preset() -> dict:
    saved = sqlite.get_setting("pead_preset") or {}
    return {**DEFAULT_PRESET, **{k: v for k, v in saved.items() if k in DEFAULT_PRESET}}


def save_preset(body: dict) -> dict:
    clean: dict = {}
    for k, default in DEFAULT_PRESET.items():
        if k not in body:
            continue
        v = body[k]
        if isinstance(default, bool):
            clean[k] = bool(v)
        elif v is None or num(v) is not None:
            clean[k] = num(v)
    sqlite.set_setting("pead_preset", clean)
    return preset()


def _passes_preset(r: dict, p: dict) -> tuple[bool, str | None]:
    checks = [("pat_yoy", "pat_yoy_min", ">="), ("rev_yoy", "rev_yoy_min", ">="), ("roce", "roce_min", ">="),
              ("mcap_cr", "mcap_min_cr", ">="), ("mcap_cr", "mcap_max_cr", "<=")]
    for field, key, op in checks:
        limit = p.get(key)
        if limit is None:
            continue
        v = r.get(field)
        if v is None:
            return False, f"{field} not available"
        if (op == ">=" and v < limit) or (op == "<=" and v > limit):
            return False, None
    if p.get("margin_expansion"):
        m = r.get("margin_yoy_bps")
        if m is None or m <= 0:
            return False, None
    return True, None


def scanner(screen: str = "recent", max_sessions: int = 60, watchlist_isins: set[str] | None = None) -> dict:
    cal = sessions()
    if not cal:
        return {"rows": [], "screens": SCREENS, "weights": weights(), "meta": _meta(), "as_of": None}
    last = cal[-1]
    idx = {d: i for i, d in enumerate(cal)}
    latest = duck.rows("""SELECT * FROM pead_events e WHERE day0 IS NOT NULL
                          QUALIFY row_number() OVER (PARTITION BY isin ORDER BY period_end DESC) = 1""")
    # Peer sample for the score's percentiles: every company's latest result with Day 0 in the last 130 sessions.
    sample = [r for r in latest if r["day0"] in idx and len(cal) - 1 - idx[r["day0"]] <= 130]
    isins = [r["isin"] for r in sample]
    car_now = {r["event_id"]: r["car"] for r in duck.rows(
        "SELECT event_id, sum(ar_mkt) AS car, count(*) AS n, count(ar_mkt) AS n_ok FROM pead_event_returns "
        "WHERE rel_day >= 0 AND event_id IN (SELECT unnest(?)) GROUP BY 1 HAVING n = n_ok",
        [[r["event_id"] for r in sample]])}
    px = {r["isin"]: r for r in duck.rows(
        """SELECT isin, arg_max(close, date) AS close, max(date) AS date,
                  avg(close) FILTER (WHERE rn <= 20) AS sma20
           FROM (SELECT isin, date, close, row_number() OVER (PARTITION BY isin ORDER BY date DESC) AS rn
                 FROM price_bars_adj WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?)))
           WHERE rn <= 20 GROUP BY 1""", [isins])}
    history = defaultdict(list)
    for r in duck.rows("SELECT isin, day0, sue, car_d2_20 FROM pead_events WHERE day0 IS NOT NULL AND isin IN (SELECT unnest(?)) "
                       "ORDER BY isin, period_end DESC", [isins]):
        history[r["isin"]].append(r)
    for r in sample:
        r["sessions_since"] = len(cal) - 1 - idx[r["day0"]]
        r["car_so_far"] = car_now.get(r["event_id"])
        p = px.get(r["isin"]) or {}
        r["last_close"] = p.get("close")
        r["last_date"] = p.get("date")
        sma = p.get("sma20")
        r["dist_sma20_pct"] = (p["close"] / sma - 1) * 100 if p.get("close") and sma else None
        r["held_day0_open"] = (p["close"] >= r["day0_open"]) if p.get("close") and r.get("day0_open") else None
        sign = 1 if (r.get("sue") or 0) > 0 else -1 if (r.get("sue") or 0) < 0 else 0
        r["stage"] = P.stage(r["sessions_since"], sign, r["car_so_far"], r["dist_sma20_pct"])
        past = [h for h in history[r["isin"]] if h["day0"] < r["day0"] and h["car_d2_20"] is not None]
        r["history_car_d2_20"] = statistics.fmean(h["car_d2_20"] for h in past) if len(past) >= 3 else None
        r["history_n"] = len(past)
        recent3 = history[r["isin"]][:3]
        r["beats_in_row"] = 0
        for h in history[r["isin"]]:
            if h["sue"] is not None and h["sue"] > 0:
                r["beats_in_row"] += 1
            else:
                break
        r["consecutive_beats"] = len(recent3) == 3 and all(h["sue"] is not None and h["sue"] > 0 for h in recent3)
        r["quality_score"] = P.quality_score(r.get("exceptional_share_pct"), r.get("cfo_to_pat"))
    # percentile components across the sample
    pct = {k: P.percentile_ranks([r.get(f) for r in sample]) for k, f in (
        ("surprise", "sue"), ("revenue", "rev_yoy_accel"), ("margin", "margin_yoy_bps"), ("ar0", "ar0"),
        ("vol", "vol_ratio"), ("liquidity", "adv20_cr"), ("strength", "rs_pre_60"), ("history", "history_car_d2_20"))}
    w = weights()
    for i, r in enumerate(sample):
        react = [x for x in (pct["ar0"][i], pct["vol"][i]) if x is not None]
        comps = {"surprise": pct["surprise"][i], "revenue": pct["revenue"][i], "quality": r["quality_score"],
                 "margin": pct["margin"][i], "reaction": statistics.fmean(react) if react else None,
                 "liquidity": pct["liquidity"][i], "strength": pct["strength"][i], "history": pct["history"][i]}
        r["components"] = comps
        r["pead_score"], r["score_detail"] = P.pead_score(comps, w)
    pre = preset()
    rows = []
    for r in sample:
        ss = r["sessions_since"]
        if watchlist_isins is not None and r["isin"] not in watchlist_isins:
            continue
        sue = r.get("sue")
        keep = {
            "recent": ss <= max_sessions,
            "fresh_positive": ss <= 10 and sue is not None and sue >= 1,
            "gap_hold": ss <= 20 and bool(r.get("gap_meaningful")) and (r.get("gap_pct") or 0) >= 2
            and (r.get("vol_ratio") or 0) >= 2 and r.get("held_day0_open") is True,
            "consecutive_beats": ss <= max_sessions and r["consecutive_beats"],
            "negative_drift": ss <= 60 and sue is not None and sue <= -1 and (r.get("car_so_far") or 0) < 0,
            "preset": ss <= max_sessions and _passes_preset(r, pre)[0],
        }.get(screen, ss <= max_sessions)
        if keep:
            rows.append(r)
    rows.sort(key=lambda r: (r["pead_score"] is None, -(r["pead_score"] or 0)))
    return {"rows": _clean(rows), "screen": screen, "screens": SCREENS, "weights": w, "components": P.PEAD_COMPONENTS,
            "stages": P.STAGES, "preset": pre, "sample_size": len(sample), "as_of": last.isoformat(), "meta": _meta(),
            "timing_labels": P.TIMING_LABELS}


# ============================================================================ event study

def _select(f: dict) -> list[dict]:
    where, params = ["day0 IS NOT NULL", "status = 'ok'"], []
    if f.get("start"):
        where.append("day0 >= ?")
        params.append(f["start"])
    if f.get("end"):
        where.append("day0 <= ?")
        params.append(f["end"])
    for key, col, op in (("sue_min", "sue", ">="), ("sue_max", "sue", "<="), ("mcap_min_cr", "mcap_cr", ">="),
                         ("mcap_max_cr", "mcap_cr", "<=")):
        if num(f.get(key)) is not None:
            where.append(f"{col} {op} ?")
            params.append(float(f[key]))
    if f.get("timing"):
        where.append("timing_class IN (SELECT unnest(?))")
        params.append(list(f["timing"]))
    if f.get("basis") in ("C", "S"):
        where.append("basis = ?")
        params.append(f["basis"])
    if f.get("exclude_lenders"):
        where.append("NOT coalesce(is_lender, false)")
    if f.get("isins") is not None:
        where.append("isin IN (SELECT unnest(?))")
        params.append(list(f["isins"]))
    if f.get("require_sue", True):
        where.append("sue IS NOT NULL")
    return duck.rows(f"SELECT * FROM pead_events WHERE {' AND '.join(where)} ORDER BY day0", params)


MODELS = {"mkt": ("ar_mkt", "Minus the Nifty 500"), "sector": ("ar_sector", "Minus the sector index"),
          "mm": ("ar_mm", "Market model: minus alpha + beta x Nifty 500 (beta from Day -250 to -30)")}


def study(spec: dict) -> dict:
    """AAR/CAR curves with 95% bands, window CARs with t-statistics, and SUE groups."""
    model: str = str(spec.get("model")) if spec.get("model") in MODELS else "mkt"
    col = MODELS[model][0]
    pre = max(-PRE, min(0, int(spec.get("pre", -10))))
    post = max(1, min(POST, int(spec.get("post", 60))))
    group = spec.get("group") if spec.get("group") in ("none", "sign", "deciles") else "sign"
    threshold = float(num(spec.get("sign_threshold")) or 0.0)
    evs = _select(spec)
    ids = [e["event_id"] for e in evs]
    ar: dict[str, dict[int, float | None]] = defaultdict(dict)
    if ids:
        for r in duck.cursor().execute(
                f"SELECT event_id, rel_day, {col} AS v FROM pead_event_returns WHERE event_id IN (SELECT unnest(?)) "
                "AND rel_day BETWEEN ? AND ?", [ids, -PRE, POST]).fetchall():
            ar[r[0]][r[1]] = r[2]
    days = list(range(pre, post + 1))

    groups: list[tuple[str, list[dict]]]
    if group == "sign":
        neg = f"-{threshold:g}" if threshold else "0"
        groups = [(f"Positive surprise (SUE > {threshold:g})", [e for e in evs if e["sue"] > threshold]),
                  (f"Negative surprise (SUE < {neg})", [e for e in evs if e["sue"] < -threshold])]
    elif group == "deciles":
        dec = P.deciles([e["sue"] for e in evs])
        for e, d in zip(evs, dec, strict=True):
            e["_decile"] = d
        groups = [(f"SUE decile {d}", [e for e in evs if e.get("_decile") == d]) for d in range(1, 11)]
    else:
        groups = [("All selected events", evs)]

    def window_rows(members: list[dict]) -> dict:
        out = {}
        for key, a, b in P.WINDOWS:
            if a < -PRE or b > POST:
                continue
            out[key] = P.mean_with_t([P.window_car(ar[e["event_id"]], a, b) for e in members])
        for t in P.SNAPSHOTS:
            out[f"t{t}"] = P.mean_with_t([P.window_car(ar[e["event_id"]], 0, t) for e in members])
        return out

    result_groups = []
    for name, members in groups:
        curve = P.aar_car([ar[e["event_id"]] for e in members], days) if members else []
        result_groups.append({"name": name, "n": len(members), "curve": _clean(curve), "windows": window_rows(members),
                              "mean_sue": statistics.fmean(e["sue"] for e in members) if members else None})
    # coverage by fiscal quarter (data-gap marks)
    loaded = duck.scalar("SELECT count(DISTINCT isin) FROM pead_events") or 0
    by_q: dict[str, dict] = {}
    for e in evs:
        k = e["fiscal_label"]
        by_q.setdefault(k, {"quarter": k, "period_end": e["period_end"].isoformat(), "events": 0})["events"] += 1
    coverage = sorted(by_q.values(), key=lambda x: x["period_end"])
    for c in coverage:
        c["share_of_companies_pct"] = 100.0 * c["events"] / loaded if loaded else None
        c["incomplete"] = (c["share_of_companies_pct"] or 0) < 50
    warnings = list(_sample_notes(duck.one("SELECT count(DISTINCT CASE WHEN security_status = 'inactive' THEN isin END) "
                                            "AS inactive_companies FROM pead_events") or {}))
    if group == "deciles":
        warnings.append("Deciles are ranked within the selected sample (they use the whole period's distribution), "
                        "which describes the past but cannot be traded as is; the backtest uses fixed thresholds or "
                        "breakpoints from earlier events only.")
    incomplete = [c["quarter"] for c in coverage if c["incomplete"]]
    if incomplete:
        warnings.append("Quarters with results for under half of the loaded companies (incomplete data): " + ", ".join(incomplete))
    n_breaks = sum(1 for e in evs if e.get("price_breaks"))
    if n_breaks:
        warnings.append(f"{n_breaks} event{'s have' if n_breaks != 1 else ' has'} a day where a corporate action is not "
                        "reliably adjusted in the price history; that day's return is left out and the event leaves the "
                        "averages from there.")
    if model == "sector":
        n_sec = sum(1 for e in evs if e.get("sector_index"))
        warnings.append(f"{len(evs) - n_sec} of {len(evs)} events have no NSE sector index and are left out of the "
                        "sector-adjusted curve.")
    return {"model": model, "model_label": MODELS[model][1], "days": days, "groups": result_groups, "n_events": len(evs),
            "coverage": coverage, "warnings": warnings, "window_labels": P.WINDOW_LABELS, "snapshots": P.SNAPSHOTS,
            "method": {
                "ar": "AR(t) = stock return - benchmark return on session t (split/bonus adjusted closes).",
                "car": "CAR_i(t) = sum of AR_i from the first day of the window to t; an event leaves the sample from its first "
                       "missing day (for example after it stopped trading).",
                "band": "95% band = mean CAR +/- 1.96 x cross-sectional standard deviation / sqrt(n).",
                "t": "t = mean / (sd / sqrt(n)). Events on the same day are not independent, so treat t as optimistic.",
            }}


# ============================================================================ calendar

def calendar(days: int = 45, watchlist_isins: set[str] | None = None) -> dict:
    today = date.today()
    rows = duck.rows(
        """SELECT b.symbol, coalesce(b.isin, s.isin) AS isin, s.name, b.meeting_date, b.purpose, b.published_on,
                  s.industry
           FROM board_meetings b LEFT JOIN securities s ON s.nse_symbol = b.symbol
           WHERE b.meeting_date BETWEEN ? AND ? AND lower(b.purpose) LIKE '%result%'
           ORDER BY b.meeting_date, b.symbol""", [today - timedelta(days=3), today + timedelta(days=days)])
    if watchlist_isins is not None:
        rows = [r for r in rows if r["isin"] in watchlist_isins]
    last = {r["isin"]: r for r in duck.rows(
        """SELECT isin, fiscal_label, day0, sue, car_d2_20 FROM pead_events
           QUALIFY row_number() OVER (PARTITION BY isin ORDER BY period_end DESC) = 1""")}
    seen = set()
    out = []
    for r in rows:
        key = (r["symbol"], r["meeting_date"])
        if key in seen:
            continue
        seen.add(key)
        prev = last.get(r["isin"]) or {}
        out.append({**r, "last_result": prev.get("fiscal_label"), "last_sue": prev.get("sue"),
                    "last_car_d2_20": prev.get("car_d2_20"), "has_filings": bool(prev)})
    return {"rows": _clean(out), "from": (today - timedelta(days=3)).isoformat(), "to": (today + timedelta(days=days)).isoformat(),
            "source": "NSE board-meeting notices (daily bundle)",
            "note": "Meeting dates as notified to the exchange; companies can change them. Your portfolio arrives in Phase 5, "
                    "so the filter offers watchlists only."}
