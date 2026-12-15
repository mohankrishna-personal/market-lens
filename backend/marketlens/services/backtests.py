"""Backtests: strategy specifications -> point-in-time signals -> the engine in calc/backtest.py -> a report.

Strategy kinds
- pead: buy after quarterly results that pass the conditions, hold a fixed number of sessions.
- momentum: every N sessions buy the top stocks by past return among all NSE equities (including
  those that later stopped trading), with liquidity and trend filters.

Point-in-time guarantees
- PEAD conditions use only what was public at entry: the release's own figures, Day -1 market
  cap, the Day 0 open for gap conditions. Conditions that need the Day 0 close (volume, Day 0
  return) are refused for entries at the open.
- Rolling SUE breakpoints use only events whose Day 0 came before the event being judged.
- Momentum ranks on closes up to the signal session and trades at the next session's open.
"""
from __future__ import annotations

import hashlib
import json
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, timedelta

import pandas as pd

from ..calc import backtest as B
from ..calc import pead as P
from ..calc.core import num
from ..db import duck, sqlite
from . import pead as pead_service

ENGINE_VERSION = 1
MIN_TRADES = 30

DEFAULT_PORTFOLIO = {"capital": 1000000.0, "max_positions": 20, "position_pct": 5.0, "max_alloc_pct": 10.0,
                     "adv_cap_pct": 2.0, "stop_loss_pct": None}
DEFAULT_PEAD = {
    "kind": "pead",
    "filters": {"sue_min": 1.5, "sue_max": None, "rev_yoy_min": None, "pat_yoy_min": None, "roce_min": None,
                "mcap_min_cr": None, "mcap_max_cr": None, "margin_expansion": False, "gap_min": None, "gap_max": None,
                "vol_ratio_min": None, "day0_ret_min": None, "timing": [], "exclude_lenders": False, "basis": "any",
                "sue_rule": "threshold", "rolling_lookback_days": 365, "rolling_min_events": 40, "rolling_top_pct": 10.0},
    "entry": "open", "hold_sessions": 60,
    "portfolio": DEFAULT_PORTFOLIO,
    "costs": {},
    "period": {"start": None, "end": None, "split_date": None},
    "benchmark": "Nifty 500", "rf_pct": 6.5,
}
DEFAULT_MOMENTUM = {
    "kind": "momentum",
    "rules": {"lookback_sessions": 126, "skip_sessions": 5, "top_n": 15, "rebalance_sessions": 21, "min_adv_cr": 5.0,
              "above_sma": 200, "min_price": 20.0},
    "entry": "open",
    "portfolio": {**DEFAULT_PORTFOLIO, "max_positions": 15, "position_pct": 6.5},
    "costs": {},
    "period": {"start": None, "end": None, "split_date": None},
    "benchmark": "Nifty 500", "rf_pct": 6.5,
}
CLOSE_ONLY = {"vol_ratio_min": "Day 0 volume", "day0_ret_min": "Day 0 return"}


class SpecError(ValueError):
    pass


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def defaults() -> dict:
    return {"pead": DEFAULT_PEAD, "momentum": DEFAULT_MOMENTUM, "costs": B.CostModel().__dict__,
            "cost_notes": {
                "brokerage_pct": "Broker fee, % of order value (many brokers charge 0 for delivery)",
                "brokerage_cap": "Broker fee cap per order, rupees (0 = no cap)",
                "stt_pct": "Securities transaction tax, delivery: 0.1% on buy and on sell",
                "stamp_pct": "Stamp duty on the buy side: 0.015%",
                "exchange_pct": "NSE transaction charge: 0.00297% of value",
                "sebi_per_crore": "SEBI turnover fee: Rs 10 per crore",
                "gst_pct": "GST 18% on brokerage, exchange charge and SEBI fee",
                "dp_per_sell": "Depository charge per stock sold, rupees including GST (varies by broker)",
                "slippage_bps": "Assumed price impact per fill, basis points (0.01%)",
            },
            "cost_disclaimer": "Statutory rates as known in December 2026. Confirm them against your contract note; "
                               "every value is editable.",
            "benchmarks": ["Nifty 500", "Nifty 50"]}


def _merge(base: dict, over: dict | None) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    return out


def normalise(spec: dict) -> dict:
    kind = spec.get("kind")
    if kind == "pead":
        s = _merge(DEFAULT_PEAD, spec)
        if s["entry"] not in ("open", "close"):
            raise SpecError("Entry must be the Day 0 open or the Day 0 close.")
        if s["entry"] == "open":
            used = [label for k, label in CLOSE_ONLY.items() if num(s["filters"].get(k)) is not None]
            if used:
                raise SpecError(f"{', '.join(used)} is only known at the Day 0 close. Choose entry at the close, or remove "
                                "that condition (otherwise the test would use information from after the entry).")
        h = int(num(s.get("hold_sessions")) or 0)
        if not 1 <= h <= pead_service.POST:
            raise SpecError("Holding period must be between 1 and 120 sessions.")
        s["hold_sessions"] = h
    elif kind == "momentum":
        s = _merge(DEFAULT_MOMENTUM, spec)
        r = s["rules"]
        for k, lo, hi in (("lookback_sessions", 20, 504), ("top_n", 1, 50), ("rebalance_sessions", 5, 126),
                          ("skip_sessions", 0, 42)):
            v = int(num(r.get(k)) or 0)
            if not lo <= v <= hi:
                raise SpecError(f"{k.replace('_', ' ')} must be between {lo} and {hi}.")
            r[k] = v
        s["portfolio"]["max_positions"] = r["top_n"]
    else:
        raise SpecError("Unknown strategy kind.")
    p = s["portfolio"]
    if (num(p.get("capital")) or 0) < 10000:
        raise SpecError("Starting capital must be at least Rs 10,000.")
    if not 1 <= int(num(p.get("max_positions")) or 0) <= 100:
        raise SpecError("Maximum positions must be between 1 and 100.")
    for k in ("start", "end", "split_date"):
        v = s["period"].get(k)
        if v:
            try:
                date.fromisoformat(str(v))
            except ValueError as exc:
                raise SpecError(f"{k} is not a date (YYYY-MM-DD).") from exc
    return s


def spec_hash(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ============================================================================ signals

def _pead_signals(s: dict, cal: list[date], idx: dict[date, int]) -> tuple[list[B.Signal], dict, list[dict]]:
    f = s["filters"]
    evs = duck.rows("SELECT * FROM pead_events WHERE day0 IS NOT NULL AND status = 'ok' ORDER BY day0, event_time")
    counts: dict[str, int] = defaultdict(int)
    counts["events_considered"] = len(evs)
    signals: list[B.Signal] = []
    chosen: list[dict] = []
    history: list[tuple[date, float]] = []     # (day0, sue) of earlier events, for rolling breakpoints
    hist_i = 0
    evs_by_day0 = sorted([e for e in evs if e["sue"] is not None], key=lambda e: e["day0"])
    for e in evs:
        d0 = e["day0"]
        while hist_i < len(evs_by_day0) and evs_by_day0[hist_i]["day0"] < d0:
            history.append((evs_by_day0[hist_i]["day0"], evs_by_day0[hist_i]["sue"]))
            hist_i += 1

        def fail(reason: str) -> None:
            counts[reason] += 1
        sue = e["sue"]
        if sue is None:
            fail("no SUE (not enough quarterly history or figures)")
            continue
        if f.get("sue_rule") == "rolling_top_decile":
            lookback = d0 - timedelta(days=int(num(f.get("rolling_lookback_days")) or 365))
            prior = [v for d, v in history if d >= lookback]
            if len(prior) < int(num(f.get("rolling_min_events")) or 40):
                fail("too few earlier events to set the rolling SUE breakpoint")
                continue
            q = 1 - float(num(f.get("rolling_top_pct")) or 10) / 100.0
            breakpoint_ = statistics.quantiles(prior, n=1000, method="inclusive")[max(0, min(998, int(q * 1000) - 1))]
            if sue < breakpoint_:
                fail("SUE below the rolling breakpoint")
                continue
        checks = [("sue", "sue_min", ">="), ("sue", "sue_max", "<="), ("rev_yoy", "rev_yoy_min", ">="),
                  ("pat_yoy", "pat_yoy_min", ">="), ("roce", "roce_min", ">="), ("mcap_cr", "mcap_min_cr", ">="),
                  ("mcap_cr", "mcap_max_cr", "<="), ("vol_ratio", "vol_ratio_min", ">="), ("day0_ret", "day0_ret_min", ">=")]
        if f.get("sue_rule") == "rolling_top_decile":
            checks = checks[2:]
        ok = True
        for field, key, op in checks:
            lim = num(f.get(key))
            if lim is None:
                continue
            v = e.get(field)
            if v is None:
                fail(f"{field.replace('_', ' ')} not available")
                ok = False
                break
            if (op == ">=" and v < lim) or (op == "<=" and v > lim):
                fail("did not meet the conditions")
                ok = False
                break
        if not ok:
            continue
        if num(f.get("gap_min")) is not None or num(f.get("gap_max")) is not None:
            g = e.get("gap_pct")
            if not e.get("gap_meaningful") or g is None:
                fail("gap not meaningful (filed during market hours) or missing")
                continue
            if (num(f.get("gap_min")) is not None and g < float(f["gap_min"])) or (
                    num(f.get("gap_max")) is not None and g > float(f["gap_max"])):
                fail("did not meet the conditions")
                continue
        if f.get("margin_expansion") and not ((e.get("margin_yoy_bps") or 0) > 0):
            fail("did not meet the conditions")
            continue
        if f.get("timing") and e["timing_class"] not in f["timing"]:
            fail("did not meet the conditions")
            continue
        if f.get("exclude_lenders") and e.get("is_lender"):
            fail("did not meet the conditions")
            continue
        if f.get("basis") in ("C", "S") and e.get("basis") != f["basis"]:
            fail("did not meet the conditions")
            continue
        rel, fld = P.entry_session(e["timing_class"], s["entry"])
        d0i = idx.get(d0)
        if d0i is None or d0i + rel >= len(cal):
            fail("entry session not in the price history yet")
            continue
        counts["signals"] += 1
        if rel == 1:
            counts["in-market filings moved to the Day +1 open"] += 1
        signals.append(B.Signal(id=e["event_id"], isin=e["isin"], symbol=e["symbol"] or e["isin"], entry_index=d0i + rel,
                                entry_field=fld, hold_sessions=s["hold_sessions"], rank=float(sue),
                                adv=(e["adv20_cr"] * 1e7) if e.get("adv20_cr") else None,
                                meta={"quarter": e["fiscal_label"], "sue": sue, "timing": e["timing_class"],
                                      "day0": d0.isoformat(), "event_time": e["event_time"].isoformat(timespec="minutes")}))
        chosen.append(e)
    return signals, dict(counts), chosen


def _price_matrix(start: date, end: date, isins: list[str] | None = None) -> pd.DataFrame:
    params: list = [start, end]
    extra = ""
    if isins is not None:
        extra = " AND isin IN (SELECT unnest(?))"
        params.append(isins)
    df = duck.cursor().execute(
        "SELECT isin, date, open, high, low, close, close_unadjusted, adj_factor, turnover FROM price_bars_adj "
        f"WHERE exchange = 'NSE' AND date BETWEEN ? AND ? AND close > 0{extra}", params).df()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def _momentum_signals(s: dict, cal: list[date], idx: dict[date, int], start_i: int, end_i: int) -> tuple[list[B.Signal], dict]:
    r = s["rules"]
    lb, skip, top, every = r["lookback_sessions"], r["skip_sessions"], r["top_n"], r["rebalance_sessions"]
    sma_n = int(num(r.get("above_sma")) or 0)
    warm = max(lb + skip, sma_n, 20) + 5
    first = max(0, start_i - warm)
    df = _price_matrix(cal[first], cal[end_i])
    eq = set(r_["isin"] for r_ in duck.rows("SELECT isin FROM securities WHERE instrument IN ('equity', 'sme')"))
    df = df[df["isin"].isin(eq)]
    close = df.pivot(index="date", columns="isin", values="close").reindex(cal[first:end_i + 1])
    tv = df.pivot(index="date", columns="isin", values="turnover").reindex(cal[first:end_i + 1])
    raw = df.pivot(index="date", columns="isin", values="close_unadjusted").reindex(cal[first:end_i + 1])
    adv = tv.rolling(20, min_periods=15).mean()
    sma = close.rolling(sma_n, min_periods=int(sma_n * 0.9)).mean() if sma_n else None
    signals: list[B.Signal] = []
    counts: dict[str, int] = defaultdict(int)
    brk = pead_service.price_breaks()
    pos_of: dict[date, int] = {d: i for i, d in enumerate(close.index)}
    break_pos: dict[str, list[int]] = {}
    for isin, bs in brk.items():
        if isin in close.columns:
            break_pos[isin] = [pos_of[b["date"]] for b in bs if b["date"] in pos_of]
    rebalance_days = list(range(start_i, end_i, every))
    for ri in rebalance_days:
        d = cal[ri]
        pos = pos_of.get(d)
        if pos is None:
            continue
        if pos - lb - skip < 0:
            counts["rebalances skipped: not enough history"] += 1
            continue
        c_now = close.iloc[pos - skip] if skip else close.iloc[pos]
        c_then = close.iloc[pos - lb - skip]
        ret = (c_now / c_then - 1.0) * 100.0
        ok = close.iloc[pos].notna() & (adv.iloc[pos] / 1e7 >= float(num(r.get("min_adv_cr")) or 0))
        ok &= raw.iloc[pos] >= float(num(r.get("min_price")) or 0)
        if sma is not None:
            ok &= close.iloc[pos] > sma.iloc[pos]
        lo_pos = pos - lb - skip - (sma_n or 0)
        broken = [isin for isin, ps in break_pos.items() if any(lo_pos < p <= pos for p in ps)]
        if broken:
            ok[broken] = False                 # a return measured across a data break is not a return
            counts["stocks left out of a ranking: price break in the look-back"] += len([b for b in broken if b in ok.index])
        cand = ret[ok & ret.notna()].sort_values(ascending=False)
        counts["rebalances"] += 1
        for rank, (isin, v) in enumerate(cand.head(top).items()):
            if ri + 1 > end_i:
                break
            signals.append(B.Signal(id=f"{isin}:{d.isoformat()}", isin=isin, symbol=isin, entry_index=ri + 1,
                                    entry_field="open", hold_sessions=every, rank=float(top - rank), rebalance=True,
                                    adv=float(adv.iloc[pos][isin]) if pd.notna(adv.iloc[pos][isin]) else None,
                                    meta={"signal_date": d.isoformat(), "past_return_pct": float(v), "rank": rank + 1}))
            counts["signals"] += 1
    sym = {x["isin"]: x["nse_symbol"] for x in duck.rows(
        "SELECT isin, nse_symbol FROM securities WHERE isin IN (SELECT unnest(?))", [list({sg.isin for sg in signals})])}
    for sg in signals:
        sg.symbol = sym.get(sg.isin) or sg.isin
    return signals, dict(counts)


def _bars_for(isins: list[str], cal: list[date], idx: dict[date, int], start_i: int, end_i: int
              ) -> tuple[dict[str, dict[int, B.Bar]], dict[str, int]]:
    if not isins:
        return {}, {}
    df = _price_matrix(cal[start_i], cal[end_i], isins)
    bars: dict[str, dict[int, B.Bar]] = defaultdict(dict)
    for row in df.to_dict("records"):
        i = idx.get(row["date"])
        if i is None:
            continue
        f = num(row["adj_factor"]) or 1.0
        o = num(row["open"])
        bars[str(row["isin"])][i] = B.Bar(open=o, high=num(row["high"]), low=num(row["low"]), close=num(row["close"]),
                                          raw_close=num(row["close_unadjusted"]), raw_open=(o / f) if o else None,
                                          traded_value=num(row["turnover"]))
    last = {r["isin"]: idx.get(r["d"], -1) for r in duck.rows(
        "SELECT isin, max(date) AS d FROM price_bars WHERE exchange = 'NSE' AND isin IN (SELECT unnest(?)) GROUP BY 1", [isins])}
    return dict(bars), last


# ============================================================================ run

def _rebased(values: list[float], base: float) -> list[float]:
    return [v / values[0] * base for v in values] if values and values[0] else values


def _section(name: str, dates: list[date], equity: list[float], bench: list[float | None], trades: list[dict],
             rf: float) -> dict:
    perf = B.performance(dates, equity, rf) if len(equity) >= 2 else {"reason": "no sessions in this period"}
    bvals = [b for b in bench if b is not None]
    bdates = [d for d, b in zip(dates, bench, strict=True) if b is not None]
    bperf = B.performance(bdates, bvals, rf) if len(bvals) >= 2 else {}
    years = (dates[-1] - dates[0]).days / 365.25 if len(dates) >= 2 else 0
    ts = B.trade_stats(trades)
    gross = B.trade_stats(trades, "gross_return_pct")
    return {"name": name, "from": dates[0].isoformat() if dates else None, "to": dates[-1].isoformat() if dates else None,
            **perf, "benchmark": {k: bperf.get(k) for k in ("total_return_pct", "cagr_pct", "max_drawdown_pct", "sharpe")},
            "excess_cagr_pct": (perf.get("cagr_pct") - bperf["cagr_pct"]) if perf.get("cagr_pct") is not None
            and bperf.get("cagr_pct") is not None else None,
            "trades": ts, "gross_avg_return_pct": gross.get("avg_return_pct"),
            "turnover_x": B.turnover(trades, equity, years),
            "costs_total": sum(t["costs"] for t in trades), "charges_total": sum(t["charges"] for t in trades),
            "slippage_total": sum(t["slippage"] for t in trades),
            "exposure_pct": None, "avg_invested_pct": None}


def run(spec: dict, save: bool = True, strategy_id: int | None = None, version: int | None = None, name: str | None = None) -> dict:
    s = normalise(spec)
    cal = pead_service.sessions()
    if len(cal) < 300:
        raise SpecError("Not enough price history is loaded to run a backtest.")
    idx = {d: i for i, d in enumerate(cal)}
    start = date.fromisoformat(s["period"]["start"]) if s["period"].get("start") else None
    end = date.fromisoformat(s["period"]["end"]) if s["period"].get("end") else cal[-1]
    warnings: list[str] = []
    if s["kind"] == "pead":
        signals, counts, chosen = _pead_signals(s, cal, idx)
        first_sig = min((sg.entry_index for sg in signals), default=None)
        start_i = idx[start] if start in idx else (bisect_left(cal, start) if start else (first_sig or 0))
        start_i = max(0, min(start_i, len(cal) - 2))
        end_i = min(len(cal) - 1, bisect_right(cal, end) - 1)
        signals = [sg for sg in signals if start_i <= sg.entry_index <= end_i]
        chosen = [e for e in chosen if e["event_id"] in {sg.id for sg in signals}]
    else:
        default_start = cal[min(len(cal) - 1, 300)]
        start_i = bisect_left(cal, start or default_start)
        end_i = min(len(cal) - 1, bisect_right(cal, end) - 1)
        signals, counts = _momentum_signals(s, cal, idx, start_i, end_i)
        chosen = []
    if end_i <= start_i:
        raise SpecError("The test period is empty.")
    isins = sorted({sg.isin for sg in signals})
    bars, last_index = _bars_for(isins, cal, idx, start_i, end_i)
    port = s["portfolio"]
    cfg = B.Config(capital=float(port["capital"]), max_positions=int(port["max_positions"]),
                   position_pct=float(num(port.get("position_pct")) or 5), max_alloc_pct=float(num(port.get("max_alloc_pct")) or 10),
                   adv_cap_pct=num(port.get("adv_cap_pct")), stop_loss_pct=num(port.get("stop_loss_pct")))
    costs = B.CostModel.from_dict(s.get("costs"))
    sess = cal[start_i:end_i + 1]
    shifted = {sg.isin: {i - start_i: b for i, b in bars.get(sg.isin, {}).items()} for sg in signals}
    sigs = [B.Signal(**{**sg.__dict__, "entry_index": sg.entry_index - start_i}) for sg in signals]
    brk_all = pead_service.price_breaks(isins) if isins else {}
    brk_idx = {isin: {idx[b["date"]] - start_i for b in bs if b["date"] in idx and start_i <= idx[b["date"]] <= end_i}
               for isin, bs in brk_all.items()}
    sim = B.simulate(sess, shifted, sigs, cfg, costs, {k: v - start_i for k, v in last_index.items()}, brk_idx)
    trades = sim["trades"]
    eq_dates = [date.fromisoformat(r["date"]) for r in sim["equity"]]
    eq = [r["equity"] for r in sim["equity"]]
    bench_close = pead_service._index_closes(s.get("benchmark") or "Nifty 500")
    bench = [bench_close.get(d) for d in eq_dates]
    first_b = next((b for b in bench if b), None)
    bench_curve = [(b / first_b * cfg.capital) if b and first_b else None for b in bench]
    dd = B.drawdown_series(eq)
    # in-sample / out-of-sample split by date
    split = date.fromisoformat(s["period"]["split_date"]) if s["period"].get("split_date") else (
        eq_dates[int(len(eq_dates) * 0.7)] if eq_dates else None)
    rf = float(num(s.get("rf_pct")) or 0)
    sections = [_section("Whole period", eq_dates, eq, bench, trades, rf)]
    if split and eq_dates and eq_dates[0] < split <= eq_dates[-1]:
        k = bisect_left(eq_dates, split)
        is_tr = [t for t in trades if t["entry_date"] < split.isoformat()]
        oos_tr = [t for t in trades if t["entry_date"] >= split.isoformat()]
        sections.append(_section("In-sample", eq_dates[:k + 1], eq[:k + 1], bench[:k + 1], is_tr, rf))
        sections.append(_section("Out-of-sample", eq_dates[k:], eq[k:], bench[k:], oos_tr, rf))
        if len(oos_tr) < MIN_TRADES:
            warnings.append(f"Only {_n(len(oos_tr), 'trade')} out of sample: too few to judge the strategy.")
    else:
        warnings.append("No out-of-sample period: the split date falls outside the test.")
    exposure = statistics.fmean(1.0 if r["positions"] else 0.0 for r in sim["equity"]) * 100 if sim["equity"] else None
    sections[0]["exposure_pct"] = exposure
    invested = [1 - r["cash"] / r["equity"] for r in sim["equity"] if r["equity"] > 0]
    sections[0]["avg_invested_pct"] = statistics.fmean(invested) * 100 if invested else None
    if len(trades) < MIN_TRADES:
        warnings.append(f"Only {_n(len(trades), 'trade')} in total: results this thin can be luck.")
    stopped = [t for t in trades if t["exit_reason"] == "stopped_trading"]
    if stopped:
        warnings.append(f"{_n(len(stopped), 'position')} closed at the last traded price because the stock stopped "
                        "trading while held (delisting or suspension). The real outcome could be worse.")
    broke = [t for t in trades if t["exit_reason"] == "price_break"]
    if broke:
        names = sorted({t["symbol"] for t in broke})
        warnings.append(f"{_n(len(broke), 'position')} closed at the previous close because a corporate action is not "
                        f"reliably adjusted in the price history ({', '.join(names[:8])}{'…' if len(names) > 8 else ''}). "
                        "See Data gaps for the dates.")
    open_end = [t for t in trades if t["exit_reason"] == "end_of_test"]
    if open_end:
        warnings.append(f"{_n(len(open_end), 'position')} still open at the end, valued at the last close.")
    if s["kind"] == "pead":
        notes = pead_service._sample_notes(duck.one(
            "SELECT count(DISTINCT CASE WHEN security_status = 'inactive' THEN isin END) AS inactive_companies "
            "FROM pead_events") or {})
        warnings.extend(n for n in notes if n.startswith(("Events exist only", "Survivorship")))
        warnings.append("The PEAD Score is not used in backtests: its percentiles compare against today's cross-section.")
        moved = counts.get("in-market filings moved to the Day +1 open", 0)
        if moved:
            warnings.append(f"{_n(moved, 'result')} filed during market hours could not be bought at the Day 0 open (the open came "
                            "before the news) and were entered at the Day +1 open instead.")
    else:
        warnings.append("Momentum ranks every NSE equity with prices on each rebalance date, including companies that later "
                        "stopped trading, so the universe is free of survivorship bias as far as the bhavcopy history goes.")
    gaps = _data_gaps(cal, start_i, end_i, s, chosen)
    sym = {r["isin"]: r["nse_symbol"] for r in duck.rows("SELECT isin, nse_symbol FROM securities WHERE isin IN (SELECT unnest(?))",
                                                         [list(brk_all)])} if brk_all else {}
    for isin, bs in brk_all.items():
        for b in bs:
            if cal[start_i] <= b["date"] <= cal[end_i]:
                gaps["rows"].append({"what": f"{sym.get(isin) or isin} {pead_service.break_text(b)}", "sessions": 1,
                                     "first": b["date"].isoformat(), "last": None, "incomplete": True})
    warnings.extend(gaps["warnings"])
    # event-level view (PEAD): average abnormal path of the events actually signalled
    car_curve = []
    if chosen:
        ar: dict[str, dict[int, float | None]] = defaultdict(dict)
        for r in duck.cursor().execute(
                "SELECT event_id, rel_day, ar_mkt FROM pead_event_returns WHERE event_id IN (SELECT unnest(?)) "
                "AND rel_day BETWEEN -5 AND ?", [[e["event_id"] for e in chosen], min(120, s["hold_sessions"] + 5)]).fetchall():
            ar[r[0]][r[1]] = r[2]
        car_curve = P.aar_car([ar[e["event_id"]] for e in chosen], list(range(-5, min(120, s["hold_sessions"] + 5) + 1)))
    step = max(1, len(eq_dates) // 900)
    curve = [{"date": d.isoformat(), "equity": v, "benchmark": b, "drawdown": x}
             for j, (d, v, b, x) in enumerate(zip(eq_dates, eq, bench_curve, dd, strict=True))
             if j % step == 0 or j == len(eq_dates) - 1]
    meta = pead_service._meta()
    result = {
        "kind": s["kind"], "spec": s, "spec_hash": spec_hash(s), "engine_version": ENGINE_VERSION,
        "data_as_of": cal[-1].isoformat(), "events_built_at": meta.get("built_at"),
        "split_date": split.isoformat() if split else None,
        "sections": sections, "curve": curve, "car_curve": [{k: num(v) if isinstance(v, float) else v for k, v in r.items()}
                                                            for r in car_curve],
        "trades": [{k: (num(v) if isinstance(v, float) else v) for k, v in t.items()} for t in trades],
        "signals": counts, "skipped": sim["skipped"], "warnings": warnings, "data_gaps": gaps["rows"],
        "costs": costs.__dict__,
        "round_trip_cost_pct_1_lakh": B.round_trip_cost_pct(100000.0, costs),
        "method": {
            "entry": "PEAD: Day 0 open (Day +1 open for results filed during market hours) or Day 0 close. Momentum: the "
                     "open after the rebalance session.",
            "exit": "At the close after the holding period; a stop-loss is checked on closes and filled at the next open; "
                    "a stock that stops trading is closed at its last price. Momentum: holdings not re-selected are sold "
                    "at the rebalance open.",
            "sizing": "Target % of equity per position, capped by the maximum allocation, the cash available and a share "
                      "of the stock's 20-session average traded value. Whole shares only.",
            "stats": "Sharpe and Sortino use daily returns over the risk-free rate given, annualised with 252 sessions; "
                     "CAGR uses calendar days.",
        },
    }
    if save:
        summary = {"cagr_pct": sections[0].get("cagr_pct"), "max_drawdown_pct": sections[0].get("max_drawdown_pct"),
                   "sharpe": sections[0].get("sharpe"), "trades": sections[0]["trades"]["trades"],
                   "oos_cagr_pct": sections[2].get("cagr_pct") if len(sections) > 2 else None}
        rid = sqlite.execute(
            "INSERT INTO backtest_runs (strategy_id, version, name, kind, spec, spec_hash, engine_version, data_as_of, "
            "events_built_at, summary, result, ran_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (strategy_id, version, name, s["kind"], json.dumps(s, default=str), result["spec_hash"], ENGINE_VERSION,
             result["data_as_of"], result["events_built_at"], json.dumps(summary, default=str),
             json.dumps(result, default=str), sqlite.utcnow()))
        result["run_id"] = rid
    return result


def _data_gaps(cal: list[date], start_i: int, end_i: int, s: dict, chosen: list[dict]) -> dict:
    rows: list[dict] = []
    warnings: list[str] = []
    bench = pead_service._index_closes(s.get("benchmark") or "Nifty 500")
    missing_b = [d for d in cal[start_i:end_i + 1] if d not in bench]
    if missing_b:
        rows.append({"what": f"{s.get('benchmark')} close missing", "sessions": len(missing_b),
                     "first": missing_b[0].isoformat(), "last": missing_b[-1].isoformat()})
    if s["kind"] == "pead":
        loaded = duck.scalar("SELECT count(DISTINCT isin) FROM pead_events") or 0
        per_q = {r["fiscal_label"]: r for r in duck.rows(
            "SELECT fiscal_label, min(period_end) AS pe, count(*) AS events, count(sue) AS with_sue FROM pead_events "
            "WHERE day0 BETWEEN ? AND ? GROUP BY 1 ORDER BY 2", [cal[start_i], cal[end_i]])}
        for q, r in per_q.items():
            share = 100.0 * r["with_sue"] / loaded if loaded else 0
            if share < 50:
                rows.append({"what": f"{q}: SUE for {r['with_sue']} of {loaded} companies ({share:.0f}%)",
                             "sessions": None, "first": r["pe"].isoformat(), "last": None, "incomplete": True})
        inc = [str(r["what"]).split(":")[0] for r in rows if r.get("incomplete")]
        if inc:
            warnings.append("Quarters with incomplete data (SUE for under half of the loaded companies): " + ", ".join(inc)
                            + ". Signals in those quarters come from a partial universe.")
    return {"rows": rows, "warnings": warnings}


# ============================================================================ saved strategies and runs

def strategies() -> list[dict]:
    rows = sqlite.query("SELECT s.*, v.spec, v.spec_hash FROM strategies s JOIN strategy_versions v "
                        "ON v.strategy_id = s.id AND v.version = s.version ORDER BY s.updated_at DESC")
    for r in rows:
        r["spec"] = json.loads(r["spec"])
    return rows


def save_strategy(name: str, spec: dict, strategy_id: int | None = None) -> dict:
    s = normalise(spec)
    h = spec_hash(s)
    now = sqlite.utcnow()
    name = name.strip()[:80]
    if not name:
        raise SpecError("Give the strategy a name.")
    if strategy_id is None:
        if sqlite.query("SELECT 1 FROM strategies WHERE name = ?", (name,)):
            raise SpecError("A strategy with this name exists already.")
        sid = sqlite.execute("INSERT INTO strategies (name, kind, version, created_at, updated_at) VALUES (?,?,1,?,?)",
                             (name, s["kind"], now, now))
        sqlite.execute("INSERT INTO strategy_versions VALUES (?,?,?,?,?)", (sid, 1, json.dumps(s, default=str), h, now))
        return {"id": sid, "version": 1, "spec_hash": h}
    cur = sqlite.query("SELECT * FROM strategies WHERE id = ?", (strategy_id,))
    if not cur:
        raise SpecError("No such strategy.")
    last = sqlite.query("SELECT spec_hash FROM strategy_versions WHERE strategy_id = ? AND version = ?",
                        (strategy_id, cur[0]["version"]))
    if last and last[0]["spec_hash"] == h and cur[0]["name"] == name:
        return {"id": strategy_id, "version": cur[0]["version"], "spec_hash": h, "unchanged": True}
    v = cur[0]["version"] + (0 if last and last[0]["spec_hash"] == h else 1)
    if v != cur[0]["version"]:
        sqlite.execute("INSERT INTO strategy_versions VALUES (?,?,?,?,?)", (strategy_id, v, json.dumps(s, default=str), h, now))
    sqlite.execute("UPDATE strategies SET name = ?, version = ?, kind = ?, updated_at = ? WHERE id = ?",
                   (name, v, s["kind"], now, strategy_id))
    return {"id": strategy_id, "version": v, "spec_hash": h}


def strategy_versions(strategy_id: int) -> list[dict]:
    rows = sqlite.query("SELECT version, spec, spec_hash, saved_at FROM strategy_versions WHERE strategy_id = ? "
                        "ORDER BY version DESC", (strategy_id,))
    for r in rows:
        r["spec"] = json.loads(r["spec"])
    return rows


def delete_strategy(strategy_id: int) -> None:
    sqlite.execute("DELETE FROM strategies WHERE id = ?", (strategy_id,))


def runs(limit: int = 50) -> list[dict]:
    rows = sqlite.query("SELECT id, strategy_id, version, name, kind, spec_hash, engine_version, data_as_of, summary, ran_at "
                        "FROM backtest_runs ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["summary"] = json.loads(r["summary"] or "{}")
    return rows


def get_run(run_id: int) -> dict | None:
    rows = sqlite.query("SELECT * FROM backtest_runs WHERE id = ?", (run_id,))
    if not rows:
        return None
    res = json.loads(rows[0]["result"])
    res["run_id"] = run_id
    res["ran_at"] = rows[0]["ran_at"]
    res["name"] = rows[0]["name"]
    return res


def delete_run(run_id: int) -> None:
    sqlite.execute("DELETE FROM backtest_runs WHERE id = ?", (run_id,))
