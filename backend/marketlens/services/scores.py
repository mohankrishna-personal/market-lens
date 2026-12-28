"""Scorecard, standard models, red flags and the forensics score: for one company and for the
whole market (the screener snapshot). All arithmetic lives in calc/; this module gathers inputs."""
from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from ..calc import catalogue, flags, models, scores
from ..calc.core import num
from ..calc.periods import months_between
from ..db import duck, sqlite
from . import fundamentals as F

log = logging.getLogger("marketlens.scores")

WEIGHTS_KEY = "score_weights"
# Scorecard inputs that are not screener columns: computed from snapshot columns just before ranking.
DERIVED_INPUTS = ("sales_acceleration", "cfo_margin", "above_dma_50", "above_dma_200", "rsi_fit")
PILLAR_COLUMNS = {p: f"score_{p}" for p in scores.PILLARS}


def weights() -> dict:
    return scores.merge_weights(sqlite.get_setting(WEIGHTS_KEY))


def factor_after(actions: list[tuple[date, float]] | None, when: date) -> float:
    f = 1.0
    for ex_date, factor in actions or []:
        if ex_date > when:
            f *= factor
    return f


def statement_years(cf: F.CompanyFacts, actions: list[tuple[date, float]] | None) -> list[tuple[date, dict]]:
    """Annual statements, oldest first, with share counts restated for later splits and bonuses."""
    out = []
    for d in cf.annual_periods():
        items = dict(cf.annual[d])
        rep = num(items.get("shares_outstanding"))
        if rep:
            items["shares_outstanding"] = rep / factor_after(actions, d)
        out.append((d, items))
    return out


def with_asset_quality(isin: str, years: list[tuple[date, dict]], basis: str) -> list[tuple[date, dict]]:
    """For a consolidated view of a lender, add the gross/net NPA % it reports only in standalone results."""
    if basis != "C" or not years or all("gnpa_pct" in i for _, i in years[-2:]):
        return years
    rows = duck.rows("SELECT period_end, line_item, CAST(value AS DOUBLE) AS v FROM fundamentals_best WHERE isin = ? AND basis = 'S' "
                     "AND period_type = 'A' AND line_item IN ('gnpa_pct', 'nnpa_pct')", [isin])
    if not rows:
        return years
    extra: dict[date, dict] = {}
    for r in rows:
        extra.setdefault(r["period_end"], {})[r["line_item"]] = r["v"]
    return [(d, {**extra.get(d, {}), **i}) for d, i in years]


def consecutive(years: list[tuple[date, dict]], n: int) -> list[dict]:
    """The latest n yearly statements if they are back-to-back years, else as many as are (newest last)."""
    if not years:
        return []
    out = [years[-1]]
    for d, items in reversed(years[:-1]):
        if len(out) >= n or months_between(d, out[0][0]) != 12:
            break
        out.insert(0, (d, items))
    return [i for _, i in out]


def company_models(cf: F.CompanyFacts, market_cap: float | None, kind: str | None, actions: list | None) -> dict:
    years = statement_years(cf, actions)
    financial = kind in ("bank", "nbfc", "insurance")
    last = consecutive(years, 3)
    period = f"FY to {years[-1][0].strftime('%b %Y')}" if years else None
    if len(last) < 2:
        why = "needs two consecutive years of statements"
        pio: dict = {"id": "piotroski", "score": None, "max": 9, "passed": None, "evaluated": 0, "components": [],
               "reason": models.NOT_FOR_FINANCIALS if financial else why}
        ben: dict = {"id": "beneish_m", "score": None, "flag": None, "components": [], "reason": models.NOT_FOR_FINANCIALS if financial else why}
    else:
        pio = models.piotroski(last[-1], last[-2], last[-3] if len(last) >= 3 else None, financial)
        ben = models.beneish_m(last[-1], last[-2], financial)
    alt: dict = models.altman_z(last[-1], market_cap, financial) if last else {
        "id": "altman_z", "score": None, "zone": None, "components": [], "reason": "no statements loaded"}
    for m in (pio, alt, ben):
        m["period"], m["basis"], m["source"] = period, cf.basis, cf.source_label()
    return {"piotroski": pio, "altman_z": alt, "beneish_m": ben}


@dataclass
class EventContext:
    """Ownership and event data the red-flag rules need; loaded once for the market or for one company."""

    pledge: dict[str, list[tuple[date, float | None]]] = field(default_factory=dict)
    promoter: dict[str, list[tuple[date, float | None]]] = field(default_factory=dict)
    auditor: dict[str, list[dict]] = field(default_factory=dict)
    ratings: dict[str, list[dict]] = field(default_factory=dict)
    with_announcements: set[str] = field(default_factory=set)
    with_ratings: set[str] = field(default_factory=set)
    surveillance: dict[str, list[str]] | None = None      # ISIN -> lists it is on today; None: lists not fetched

    @classmethod
    def load(cls, isin: str | None = None, as_of: date | None = None) -> EventContext:
        """With `as_of`, only what had been published by the end of that day (point-in-time screens)."""
        ctx = cls()
        where, params = ("WHERE isin = ?", [isin]) if isin else ("", [])
        pledge_pit = ""
        if as_of is not None:
            pledge_pit = f"{'AND' if where else 'WHERE'} COALESCE(CAST(broadcast_at AS DATE), as_of + INTERVAL 30 DAY) <= ?"
        for r in duck.rows(f"SELECT isin, as_of, pledged_pct_promoter, source FROM promoter_pledge {where} {pledge_pit} "
                           f"ORDER BY isin, as_of, CASE source WHEN 'nse_pledge' THEN 1 ELSE 0 END",
                           [*params, *([as_of] if as_of is not None else [])]):
            series = ctx.pledge.setdefault(r["isin"], [])
            if series and series[-1][0] == r["as_of"]:
                series[-1] = (r["as_of"], r["pledged_pct_promoter"])
            else:
                series.append((r["as_of"], r["pledged_pct_promoter"]))
        best: dict[tuple[str, date], tuple[int, float | None]] = {}
        holding_pit = " AND COALESCE(CAST(filed_at AS DATE), period_end + INTERVAL 30 DAY) <= ?" if as_of is not None else ""
        for r in duck.rows(f"SELECT isin, period_end, pct, source FROM shareholding {where} {'AND' if where else 'WHERE'} "
                           f"category = 'promoter'{holding_pit}", [*params, *([as_of] if as_of is not None else [])]):
            rank = 2 if r["source"] == "nse_shp_xbrl" else 1
            k = (r["isin"], r["period_end"])
            if k not in best or rank > best[k][0]:
                best[k] = (rank, r["pct"])
        for (i, d), (_, pct) in sorted(best.items()):
            ctx.promoter.setdefault(i, []).append((d, pct))
        # Today: everything published (no upper bound). A past date: what was published by the end of that day.
        end = datetime.combine(as_of, datetime.max.time()) if as_of is not None else datetime(2999, 1, 1)
        since = (end if as_of is not None else duck.now()) - timedelta(days=730)
        and_ = "AND isin = ?" if isin else ""
        for r in duck.rows(f"SELECT isin, subject, text, category, broadcast_at FROM announcements WHERE broadcast_at >= ? "
                           f"AND broadcast_at <= ? AND category IN ('auditor', 'rating') AND isin IS NOT NULL {and_} "
                           f"ORDER BY broadcast_at DESC", [since, end, *params]):
            row = {"subject": r["subject"], "text": r["text"], "date": r["broadcast_at"].date().isoformat()}
            if r["category"] == "auditor":
                ctx.auditor.setdefault(r["isin"], []).append(row)
            elif "downgrad" in ((r["subject"] or "") + " " + (r["text"] or "")).lower():
                ctx.ratings.setdefault(r["isin"], []).append({"action": "Downgrade (announcement)", "agency": "see announcement",
                                                             "rating": None, "date": row["date"]})
            if r["category"] == "rating":
                ctx.with_ratings.add(r["isin"])
        ctx.with_announcements = {r["isin"] for r in duck.rows(
            f"SELECT DISTINCT isin FROM announcements WHERE isin IS NOT NULL AND broadcast_at <= ? {and_}", [end, *params])}
        for r in duck.rows(f"SELECT isin, agency, rating, action, rated_on FROM credit_ratings WHERE isin IS NOT NULL {and_} "
                           f"AND COALESCE(rated_on, CAST(broadcast_at AS DATE)) >= ? "
                           f"AND COALESCE(CAST(broadcast_at AS DATE), rated_on) <= ? ORDER BY rated_on DESC NULLS LAST",
                           [*params, since.date(), end.date()]):
            ctx.ratings.setdefault(r["isin"], []).append({"action": r["action"], "agency": r["agency"], "rating": r["rating"],
                                                          "date": r["rated_on"].isoformat() if r["rated_on"] else None})
            ctx.with_ratings.add(r["isin"])
        if as_of is None and duck.scalar("SELECT count(*) FROM surveillance_meta"):
            # Today's lists only: for a past date the check stays "not checked" (the lists are tracked from Dec 2026).
            ctx.surveillance = {}
            for r in duck.rows("SELECT s.isin, s.list, s.stage FROM surveillance s JOIN surveillance_meta m ON m.list = s.list "
                               f"AND m.as_of = s.last_seen WHERE s.isin IS NOT NULL {and_}", params):
                ctx.surveillance.setdefault(r["isin"], []).append(f"{r['list']} {r['stage'] or ''}".strip())
        return ctx


def flag_inputs(isin: str, years: list[tuple[date, dict]], kind: str | None, market_cap: float | None,
                ctx: EventContext | None) -> flags.FlagInputs:
    x = flags.FlagInputs(annual=years, is_lender=kind in ("bank", "nbfc"), is_financial=kind in ("bank", "nbfc", "insurance"),
                         market_cap=market_cap)
    if ctx is not None:
        x.pledge = ctx.pledge.get(isin, [])
        x.promoter = ctx.promoter.get(isin, [])
        x.auditor_events = ctx.auditor.get(isin, []) if isin in ctx.with_announcements else None
        x.rating_actions = ctx.ratings.get(isin, []) if (isin in ctx.with_ratings or isin in ctx.with_announcements) else None
        if ctx.surveillance is not None:
            x.surveillance = bool(ctx.surveillance.get(isin))
            x.surveillance_lists = ctx.surveillance.get(isin, [])
    return x


def company_extras(isin: str, cf: F.CompanyFacts, market_cap: float | None, kind: str | None,
                   actions: list | None, ctx: EventContext | None, year_end_prices: dict[date, float] | None = None,
                   pe: float | None = None, any_basis: dict[str, dict] | None = None) -> dict:
    """Model scores, flag counts and bank asset-quality figures for one snapshot row."""
    row: dict = {}
    m = company_models(cf, market_cap, kind, actions)
    row["piotroski"] = m["piotroski"]["score"]
    row["altman_z"] = m["altman_z"]["score"]
    row["beneish_m"] = m["beneish_m"]["score"]
    years = with_asset_quality(isin, statement_years(cf, actions), cf.basis)
    fl = flags.evaluate(flag_inputs(isin, years, kind, market_cap, ctx))
    fs = flags.forensics_score(fl)
    row["forensics_score"] = fs["score"]
    row["red_flags"] = float(fs["fired"]) if fs["evaluated"] else None
    # Asset quality is reported every quarter, with or without a balance sheet: take the latest period that has it.
    periods = sorted({**cf.annual, **cf.quarterly})
    for key in ("gnpa_pct", "nnpa_pct", "cet1_pct"):
        row[key] = next((v for d in reversed(periods) for v in (num((cf.quarterly.get(d) or {}).get(key)),
                                                                 num((cf.annual.get(d) or {}).get(key))) if v is not None), None)
        if row[key] is None and any_basis and key in any_basis:
            row[key] = any_basis[key]["value"]            # banks file these in standalone results only
    # P/E against the company's own history: price at each of the last five year-ends over that year's EPS.
    if year_end_prices:
        pes = []
        for d, items in years[-5:]:
            price, pat, sh = year_end_prices.get(d), num(items.get("pat")), num(items.get("shares_outstanding"))
            if price and pat and pat > 0 and sh:
                pes.append(price / (pat * 1e7 / sh))
        if len(pes) >= 3:
            row["pe_5y_median"] = statistics.median(pes)
            if pe and pe > 0:
                row["pe_vs_own"] = pe / row["pe_5y_median"]
    return row


# ----------------------------------------------------------------------------- market-wide ranking

def _percentile_in(df: pd.DataFrame, col: str, group: pd.Series, higher_is_better: bool) -> tuple[pd.Series, pd.Series]:
    """(percentile 0-100 within `group`, number of peers with a value)."""
    vals = df[col]
    count = vals.groupby(group).transform("count")
    rank = vals.groupby(group).rank(method="average")
    pct = (rank - 1) / (count - 1) * 100.0
    pct = pct.where(count > 1)
    if not higher_is_better:
        pct = 100.0 - pct
    return pct, count


def rank_inputs(df: pd.DataFrame) -> pd.DataFrame:
    """Long frame (isin, pillar, input, value, percentile, peer_group, peer_count) for every company.

    Peers are the same industry and the same type of business (lender or not). When fewer than
    five peers have the figure, the sector is used, then the whole market; the group used is recorded.
    """
    d = df.copy()
    d["sales_acceleration"] = d["sales_growth_qtr_yoy"] - d["sales_growth_3y"]
    d["cfo_margin"] = (d["cfo"] / d["sales"] * 100).where(d["sales"] > 0)
    d["above_dma_50"] = (d["price"] / d["dma_50"] - 1) * 100
    d["above_dma_200"] = (d["price"] / d["dma_200"] - 1) * 100
    d["rsi_fit"] = d["rsi"].map(scores.rsi_fit)
    lender = d["financial_kind"].isin(["bank", "nbfc"])
    tag = np.where(lender, " (lenders)", "")
    industry = (d["industry"].fillna("?") + tag).where(d["industry"].notna())
    sector = (d["sector"].fillna("?") + tag).where(d["sector"].notna())
    market = pd.Series(np.where(lender, "All lenders", "All companies"), index=d.index)
    frames = []
    seen: set[tuple[str, str]] = set()
    for pillar, spec in scores.PILLARS.items():
        for inp in spec["inputs"]:
            if inp.key not in d.columns:
                continue
            vals = pd.to_numeric(d[inp.key], errors="coerce")
            d[inp.key] = vals
            mask = pd.Series(True, index=d.index) if inp.lenders is None else (lender if inp.lenders else ~lender)
            if inp.absolute:
                pct, group, count = vals.copy(), pd.Series("absolute scale", index=d.index), pd.Series(np.nan, index=d.index)
            else:
                pct = pd.Series(np.nan, index=d.index)
                group = pd.Series(None, index=d.index, dtype="object")
                count = pd.Series(np.nan, index=d.index)
                for level in (industry, sector, market):
                    p, c = _percentile_in(d, inp.key, level, inp.higher_is_better)
                    take = pct.isna() & p.notna() & (c >= scores.MIN_PEERS)
                    pct = pct.where(~take, p)
                    group = group.where(~take, level)       # type: ignore[arg-type]
                    count = count.where(~take, c)
            out = pd.DataFrame({"isin": d["isin"], "pillar": pillar, "input": inp.key, "value": vals, "percentile": pct,
                                "peer_group": group, "peer_count": count})
            frames.append(out[mask & vals.notna()])
            seen.add((pillar, inp.key))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        columns=["isin", "pillar", "input", "value", "percentile", "peer_group", "peer_count"])


def score_columns(inputs: pd.DataFrame, meta: pd.DataFrame, w: dict | None = None) -> pd.DataFrame:
    """Pillar scores and the composite for every company, from ranked inputs and my weights.
    `meta` needs isin, financial_kind and rs_rank."""
    w = w or weights()
    by_isin: dict[str, dict[str, dict[str, float | None]]] = {}
    for isin, pillar, key, pct in inputs[["isin", "pillar", "input", "percentile"]].itertuples(index=False):
        by_isin.setdefault(isin, {}).setdefault(pillar, {})[key] = None if pd.isna(pct) else float(pct)
    # Quarterly growth and the share price alone must not pass for a view of the whole company.
    unscored = F.without_yearly_figures()
    rows = []
    for isin, kind, rs in meta[["isin", "financial_kind", "rs_rank"]].itertuples(index=False):
        lender = kind in ("bank", "nbfc")
        ps = {p: scores.pillar_score(p, by_isin.get(isin, {}).get(p, {}), w["pillars"][p], lender)["score"] for p in scores.PILLARS}
        comp = scores.composite(ps, None if pd.isna(rs) else float(rs), w["composite"])
        rows.append({"isin": isin, **{PILLAR_COLUMNS[p]: v for p, v in ps.items()}, "composite_score": None if isin in unscored else comp["score"]})
    return pd.DataFrame(rows)


def apply_scores(df: pd.DataFrame, write: bool = True) -> pd.DataFrame:
    """Add score columns to a snapshot frame; with `write`, replace the stored score inputs."""
    universe = df[df["instrument"].isin(["equity", "sme"])].copy()
    if universe.empty:
        return df
    inputs = rank_inputs(universe)
    cols = score_columns(inputs, universe)
    if write:
        cur = duck.cursor()
        cur.execute("DELETE FROM score_inputs")
        if not inputs.empty:
            cur.register("stg_scores", inputs)
            cur.execute("INSERT INTO score_inputs SELECT isin, pillar, input, value, percentile, peer_group, CAST(peer_count AS INTEGER) FROM stg_scores")
            cur.unregister("stg_scores")
    drop = [c for c in cols.columns if c != "isin" and c in df.columns]
    return df.drop(columns=drop).merge(cols, on="isin", how="left")


def rescore() -> int:
    """Recompute the score columns of the stored snapshot from the stored inputs (after my weights change)."""
    cur = duck.cursor()
    if not duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'"):
        return 0
    inputs = cur.execute("SELECT isin, pillar, input, value, percentile FROM score_inputs").df()
    meta = cur.execute("SELECT isin, financial_kind, rs_rank FROM screener_snapshot WHERE instrument IN ('equity', 'sme')").df()
    if meta.empty:
        return 0
    cols = score_columns(inputs, meta)
    cur.register("stg_rescore", cols)
    sets = ", ".join(f'"{c}" = s."{c}"' for c in cols.columns if c != "isin")
    cur.execute(f"UPDATE screener_snapshot AS t SET {sets} FROM stg_rescore s WHERE t.isin = s.isin")
    cur.unregister("stg_rescore")
    return len(cols)


def year_end_prices(as_of: date, actions: dict[str, list[tuple[date, float]]]) -> dict[str, dict[date, float]]:
    """Adjusted closing price at each annual period end of the last six years, per company (NSE, else BSE)."""
    rows = duck.cursor().execute(
        "WITH pts AS (SELECT DISTINCT isin, period_end FROM fundamentals WHERE period_type = 'A' AND line_item = 'pat' "
        "             AND status <> 'demo' AND period_end >= ? AND period_end <= ?) "
        "SELECT p.isin, p.period_end, b.date, b.close FROM pts p ASOF JOIN "
        "(SELECT isin, date, arg_min(close, CASE exchange WHEN 'NSE' THEN 0 ELSE 1 END) AS close FROM price_bars GROUP BY isin, date) b "
        "ON p.isin = b.isin AND p.period_end >= b.date WHERE b.date >= p.period_end - INTERVAL 10 DAY",
        [as_of - timedelta(days=6 * 366), as_of]).fetchall()
    out: dict[str, dict[date, float]] = {}
    for isin, period_end, bar_date, close in rows:
        if close:
            out.setdefault(isin, {})[period_end] = close * factor_after(actions.get(isin), bar_date)
    return out


def price_five_years_ago(as_of: date, actions: dict[str, list[tuple[date, float]]]) -> dict[str, float]:
    target = date(as_of.year - 5, as_of.month, min(as_of.day, 28))
    rows = duck.cursor().execute(
        "SELECT isin, arg_max(close, date), max(date) FROM price_bars WHERE date <= ? AND date >= ? "
        "AND exchange = 'NSE' GROUP BY isin", [target, target - timedelta(days=10)]).fetchall()
    return {isin: close * factor_after(actions.get(isin), d) for isin, close, d in rows if close}


# ----------------------------------------------------------------------------- one company

def scorecard(isin: str) -> dict:
    from . import company as company_service

    sec = duck.one("SELECT financial_kind, name, instrument FROM securities WHERE isin = ?", [isin])
    if sec is None:
        return {"available": False, "reason": "Unknown company."}
    kind = sec["financial_kind"]
    lender = kind in ("bank", "nbfc")
    w = weights()
    snap = duck.one('SELECT industry, sector, rs_rank, market_cap, price, pe, pe_5y_median, last_trade_date FROM screener_snapshot WHERE isin = ?', [isin]) if duck.scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'") else None
    rows = duck.rows("SELECT pillar, input, value, percentile, peer_group, peer_count FROM score_inputs WHERE isin = ?", [isin])
    by: dict[str, dict[str, dict]] = {}
    for r in rows:
        by.setdefault(r["pillar"], {})[r["input"]] = r
    fields = {}
    try:
        from ..screener.fields import FIELDS
        fields = FIELDS
    except Exception:                                   # pragma: no cover
        pass
    pillars, pillar_scores = [], {}
    for key, spec in scores.PILLARS.items():
        got = by.get(key, {})
        res = scores.pillar_score(key, {k: v["percentile"] for k, v in got.items()}, w["pillars"][key], lender)
        pillar_scores[key] = res["score"]
        for inp in res["inputs"]:
            src = got.get(inp["key"])
            f = fields.get(inp["key"])
            inp.update(value=src["value"] if src else None, peer_group=src["peer_group"] if src else None,
                       peer_count=src["peer_count"] if src else None, unit=f.unit if f else INPUT_UNITS.get(inp["key"], "x"),
                       formula_id=f.formula_id if f else None,
                       reason=None if src and src["percentile"] is not None else (
                           "not available for this company" if not src else "too few peers have this figure to rank it"))
        pillars.append({"key": key, "title": spec["title"], "what": spec["what"], "score": res["score"], "light": scores.light(res["score"]),
                        "inputs": res["inputs"], "reason": res["reason"]})
    comp = scores.composite(pillar_scores, snap["rs_rank"] if snap else None, w["composite"])
    withheld = F.without_yearly_figures().get(isin)
    if withheld:
        comp.update(score=None, reason=withheld)
    cf = F.load_company(isin, prefer=company_service.preferred_basis())
    actions = [(r["ex_date"], r["factor"]) for r in duck.rows("SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin])]
    market_cap = snap["market_cap"] if snap else None
    ctx = EventContext.load(isin)
    if cf is None:
        m: dict = {k: {"id": k, "score": None, "components": [], "reason": "no statements loaded"} for k in ("piotroski", "altman_z", "beneish_m")}
        years: list[tuple[date, dict]] = []
    else:
        m = company_models(cf, market_cap, kind, actions)
        years = with_asset_quality(isin, statement_years(cf, actions), cf.basis)
    fl = flags.evaluate(flag_inputs(isin, years, kind, market_cap, ctx))
    fs = flags.forensics_score(fl)
    trend: list[dict] = []
    for i in range(max(0, len(years) - 5), len(years)):
        part = [f for f in flags.evaluate(flag_inputs(isin, years[: i + 1], kind, None, None)) if f.group == "statements"]
        s = flags.forensics_score(part)
        trend.append({"period_end": years[i][0].isoformat(), "label": years[i][0].strftime("%b %Y"), "score": s["score"],
                      "fired": s["fired"], "evaluated": s["evaluated"]})
    gap = cf.gap() if cf else None
    for model in m.values():
        if gap and model["score"] is None and model["reason"] and model["reason"] != models.NOT_FOR_FINANCIALS:
            model["reason"] = f"{model['reason']}. {gap.reason}"
        entry = catalogue.FORMULAS.get(str(model["id"]))
        if entry:
            model.update(name=entry.name, meaning=entry.meaning, formula=entry.formula, notes=entry.notes)
    return {
        "available": True, "isin": isin, "is_lender": lender, "financial_kind": kind,
        "peer_industry": snap["industry"] if snap else None, "as_of": snap["last_trade_date"].isoformat() if snap and snap["last_trade_date"] else None,
        "pillars": pillars, "composite": {**comp, "light": scores.light(None if comp["score"] is None else comp["score"] / 10)},
        "weights": w, "default_weights": scores.default_weights(), "rs_rank": snap["rs_rank"] if snap else None,
        "models": m,
        "flags": [f.to_dict() for f in fl], "forensics": {**fs, "trend": trend,
                                                         "trend_note": "The yearly trend uses the statement-based checks only; ownership and event checks have no history here."},
        "basis": cf.basis if cf else None, "source": cf.source_label() if cf else None, "status": cf.status() if cf else None,
        "notes": [n for n in [
            "Scores are Market Lens's own transparent model: each pillar is the weighted average of percentile ranks among peers "
            "(same industry and type of business; the sector or the whole market when fewer than five peers have a figure).",
            "Scores are rebuilt with each end-of-day update. Change the weights in Settings.",
            None if rows else "No score inputs are stored for this company yet (it is not in the latest snapshot, or the snapshot predates Phase 2). "
                              "Run 'Rebuild screener snapshot' from Data Management.",
        ] if n],
    }


INPUT_UNITS = {"sales_acceleration": "pct", "cfo_margin": "pct", "above_dma_50": "pct", "above_dma_200": "pct", "rsi_fit": "score",
               "pe_vs_own": "x", "price_cagr_5y": "pct"}


def header_summary(isin: str) -> dict:
    """Compact scores and fired flags for the company header (reads the snapshot; no heavy work)."""
    exists = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    cols = duck.rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'screener_snapshot'") if exists else []
    names = {c["column_name"] for c in cols}
    if "composite_score" not in names:
        return {"scorecard": None, "red_flags": None, "note": "Scores appear after the next snapshot rebuild."}
    select = ", ".join(f'"{c}"' for c in ["composite_score", "forensics_score", "red_flags", "piotroski", *PILLAR_COLUMNS.values()])
    snap = duck.one(f"SELECT {select}, financial_kind FROM screener_snapshot WHERE isin = ?", [isin])
    if snap is None:
        return {"scorecard": None, "red_flags": None, "note": "Not in the latest market snapshot."}
    chips = [{"key": p, "title": scores.PILLARS[p]["title"], "score": snap[c], "light": scores.light(snap[c])} for p, c in PILLAR_COLUMNS.items()]
    return {"scorecard": {"composite": snap["composite_score"], "pillars": chips, "forensics": snap["forensics_score"],
                          "piotroski": snap["piotroski"]},
            "red_flags_count": snap["red_flags"], "note": None}


def fired_flags(isin: str) -> list[dict]:
    """The red flags that fired, for the header pills (computed on demand for one company)."""
    from . import company as company_service

    sec = duck.one("SELECT financial_kind FROM securities WHERE isin = ?", [isin])
    cf = F.load_company(isin, prefer=company_service.preferred_basis())
    if sec is None or cf is None:
        return []
    actions = [(r["ex_date"], r["factor"]) for r in duck.rows("SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin])]
    mcap = duck.scalar("SELECT arg_max(market_cap, date) / 1e7 FROM mcap_daily WHERE isin = ?", [isin])
    years = with_asset_quality(isin, statement_years(cf, actions), cf.basis)
    fl = flags.evaluate(flag_inputs(isin, years, sec["financial_kind"], mcap, EventContext.load(isin)))
    return [f.to_dict() for f in fl if f.triggered]
