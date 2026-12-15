"""The general backtesting engine: Indian transaction costs, a day-by-day portfolio simulation and
performance statistics. Pure functions over plain data; the service layer (services/backtests.py)
builds signals and price tables from the database.

Rules the engine enforces
- A trade can only start at or after its signal's `entry_date` and price field, which the signal
  builder sets from information that was public by then (no look-ahead).
- Prices are split/bonus adjusted; share quantities are whole shares of the unadjusted price at
  entry, so a later split cannot create fractional holdings or phantom returns.
- A stop-loss is checked on the session close and filled at the NEXT session's open (you cannot
  sell at a close you have not seen yet).
- A stock that stops trading while held (delisting, long suspension) is closed at its last traded
  close and the trade is flagged; it is never silently dropped.
- On a rebalance, holdings that were not selected again are sold at that session's open before the
  new selection is bought; holdings selected again are kept (no needless round trip).
- Costs and slippage are charged on every fill.
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date

from .core import round_half_up

TRADING_DAYS = 252


# --------------------------------------------------------------------------- costs

@dataclass
class CostModel:
    """Indian equity delivery charges. Defaults as of December 2026; every value is editable.

    brokerage_pct / brokerage_cap: % of trade value, capped per order in rupees (0 = free delivery)
    stt_pct: securities transaction tax on delivery, both buy and sell
    stamp_pct: stamp duty on the buy side
    exchange_pct: NSE transaction charge, both sides
    sebi_per_crore: SEBI turnover fee in rupees per crore of value, both sides
    gst_pct: GST on brokerage + exchange charge + SEBI fee
    dp_per_sell: depository charge per scrip on each sell, rupees (including GST)
    slippage_bps: assumed price impact per fill, basis points of value (buy higher, sell lower)
    """
    brokerage_pct: float = 0.03
    brokerage_cap: float = 20.0
    stt_pct: float = 0.1
    stamp_pct: float = 0.015
    exchange_pct: float = 0.00297
    sebi_per_crore: float = 10.0
    gst_pct: float = 18.0
    dp_per_sell: float = 15.34
    slippage_bps: float = 10.0

    @classmethod
    def from_dict(cls, d: dict | None) -> CostModel:
        base = cls()
        if not d:
            return base
        kw = {}
        for k, v in asdict(base).items():
            x = d.get(k, v)
            try:
                x = float(x)
            except (TypeError, ValueError):
                x = v
            kw[k] = x if math.isfinite(x) and x >= 0 else v
        return cls(**kw)


def trade_charges(value: float, side: str, c: CostModel) -> dict[str, float]:
    """Statutory and broker charges for one delivery order of `value` rupees (slippage excluded).
    Each component is rounded to the paisa, half up."""
    if value <= 0:
        return {"brokerage": 0.0, "stt": 0.0, "stamp": 0.0, "exchange": 0.0, "sebi": 0.0, "gst": 0.0, "dp": 0.0,
                "total": 0.0}
    r = lambda x: round_half_up(x, 2) or 0.0  # noqa: E731
    brokerage = value * c.brokerage_pct / 100.0
    if c.brokerage_cap > 0:
        brokerage = min(brokerage, c.brokerage_cap)
    exchange = value * c.exchange_pct / 100.0
    sebi = value * c.sebi_per_crore / 1e7
    out = {
        "brokerage": r(brokerage),
        "stt": r(value * c.stt_pct / 100.0),
        "stamp": r(value * c.stamp_pct / 100.0) if side == "buy" else 0.0,
        "exchange": r(exchange),
        "sebi": r(sebi),
        "gst": r((brokerage + exchange + sebi) * c.gst_pct / 100.0),
        "dp": r(c.dp_per_sell) if side == "sell" else 0.0,
    }
    out["total"] = r(sum(out.values()))
    return out


def round_trip_cost_pct(value: float, c: CostModel) -> float:
    """Charges plus slippage for buying and later selling `value` rupees, as % of value."""
    if value <= 0:
        return 0.0
    charges = trade_charges(value, "buy", c)["total"] + trade_charges(value, "sell", c)["total"]
    return 100.0 * charges / value + 2 * c.slippage_bps / 100.0


# --------------------------------------------------------------------------- engine

@dataclass
class Bar:
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    raw_close: float | None = None       # unadjusted close (for whole-share sizing)
    raw_open: float | None = None
    traded_value: float | None = None    # rupees


@dataclass
class Signal:
    id: str
    isin: str
    symbol: str
    entry_index: int                     # session index at which the entry may first happen
    entry_field: str                     # open | close
    hold_sessions: int                   # exit at the close this many sessions after entry
    rank: float = 0.0                    # higher is taken first when slots are short
    adv: float | None = None             # 20-session average traded value before entry, rupees
    meta: dict = field(default_factory=dict)
    rebalance: bool = False              # part of a periodic selection: holdings not re-selected are sold


@dataclass
class Config:
    capital: float = 10_00_000.0
    max_positions: int = 20
    position_pct: float = 5.0            # target size, % of current equity
    max_alloc_pct: float = 10.0          # hard cap per position, % of equity
    adv_cap_pct: float | None = 2.0      # position may not exceed this % of 20-session traded value
    stop_loss_pct: float | None = None   # close-based stop, filled next open
    extend_on_repeat: bool = True        # a new signal for a held stock extends the holding


@dataclass
class Position:
    signal: Signal
    entry_idx: int
    entry_price: float                   # adjusted, after slippage
    qty_adj: float                       # quantity in adjusted-price units
    qty_raw: int
    cost_in: float
    exit_due: int
    value_in: float
    stop_pending: bool = False


def _px(bar: Bar | None, fld: str) -> float | None:
    if bar is None:
        return None
    v = getattr(bar, fld)
    return float(v) if v is not None and math.isfinite(v) and v > 0 else None


def simulate(sessions: Sequence[date], bars: dict[str, dict[int, Bar]], signals: Sequence[Signal], cfg: Config,
             costs: CostModel, last_index: dict[str, int] | None = None,
             breaks: dict[str, set[int]] | None = None) -> dict:
    """Run the portfolio day by day over `sessions`.

    bars[isin][session_index] holds that stock's bar; `last_index[isin]` is its last bar in the
    whole price history (to tell a delisting from a one-day gap). `breaks[isin]` holds sessions on
    which the adjusted price series is broken by a badly recorded corporate action: a position is
    closed at the previous close instead of booking a move that never happened (value-neutral
    assumption, flagged), and no entry is made on such a session. Returns trades, the daily equity
    curve and the reasons any signal was skipped.
    """
    breaks = breaks or {}
    last_index = last_index or {isin: max(b) for isin, b in bars.items() if b}
    by_day: dict[int, list[Signal]] = {}
    for s in signals:
        by_day.setdefault(s.entry_index, []).append(s)
    cash = float(cfg.capital)
    open_pos: dict[str, Position] = {}
    trades: list[dict] = []
    skipped: dict[str, int] = {}
    equity: list[dict] = []
    last_close: dict[str, float] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    def close_position(isin: str, idx: int, price: float, reason: str, flags: list[str] | None = None) -> None:
        nonlocal cash
        p = open_pos.pop(isin)
        slip = costs.slippage_bps / 10000.0
        fill = price * (1 - slip)
        value_out = p.qty_adj * fill
        ch = trade_charges(value_out, "sell", costs)
        cash += value_out - ch["total"]
        quoted_entry = p.entry_price / (1 + slip)            # the market price before our slippage
        slippage_cost = p.qty_adj * (p.entry_price - quoted_entry) + p.qty_adj * (price - fill)
        net_pnl = value_out - ch["total"] - p.value_in - p.cost_in
        trades.append({
            "id": p.signal.id, "isin": isin, "symbol": p.signal.symbol,
            "entry_date": sessions[p.entry_idx].isoformat(), "entry_price": p.entry_price,
            "exit_date": sessions[idx].isoformat(), "exit_price": fill, "exit_reason": reason,
            "qty": p.qty_raw, "value_in": p.value_in, "value_out": value_out,
            "gross_return_pct": 100.0 * (price / quoted_entry - 1.0),
            "net_return_pct": 100.0 * net_pnl / (p.value_in + p.cost_in),
            "net_pnl": net_pnl,
            "charges": p.cost_in + ch["total"],
            "slippage": slippage_cost,
            "costs": p.cost_in + ch["total"] + slippage_cost,
            "sessions_held": idx - p.entry_idx, "flags": flags or [], **{f"m_{k}": v for k, v in p.signal.meta.items()},
        })

    def equity_now(idx: int) -> float:
        total = cash
        for isin, p in open_pos.items():
            px = _px(bars.get(isin, {}).get(idx), "close") or last_close.get(isin, p.entry_price)
            total += p.qty_adj * px
        return total

    for idx, day in enumerate(sessions):
        # 0. A broken price series ahead: close at the last good close (value-neutral assumption).
        for isin in list(open_pos):
            if idx in breaks.get(isin, ()):
                close_position(isin, max(idx - 1, open_pos[isin].entry_idx), last_close.get(isin, open_pos[isin].entry_price),
                               "price_break", ["closed at the previous close: a corporate action is not reliably adjusted in "
                                               "the price history on the next session"])
        # 1. Fills at the open: pending stops, then entries at the open.
        for isin in list(open_pos):
            p = open_pos[isin]
            if p.stop_pending:
                px = _px(bars.get(isin, {}).get(idx), "open")
                if px is not None:
                    close_position(isin, idx, px, "stop_loss")
        todays = sorted(by_day.get(idx, []), key=lambda s: (-s.rank, s.isin, s.id))
        if any(s.rebalance for s in todays):
            # Rebalance: positions from an earlier selection that were not selected again are sold at this open.
            chosen = {s.isin for s in todays}
            for isin in list(open_pos):
                p = open_pos[isin]
                if p.signal.rebalance and isin not in chosen:
                    px = _px(bars.get(isin, {}).get(idx), "open")
                    if px is not None:
                        close_position(isin, idx, px, "rebalance")
        eq_open = equity_now(idx - 1) if idx > 0 else cash
        for field_name in ("open", "close"):
            for s in todays:
                if s.entry_field != field_name:
                    continue
                if s.isin in open_pos:
                    if cfg.extend_on_repeat:
                        open_pos[s.isin].exit_due = max(open_pos[s.isin].exit_due, idx + s.hold_sessions)
                        skip("already held: holding extended")
                    else:
                        skip("already held")
                    continue
                if len(open_pos) >= cfg.max_positions:
                    skip("all position slots were full")
                    continue
                if idx in breaks.get(s.isin, ()):
                    skip("price series broken by a corporate action on the entry session")
                    continue
                bar = bars.get(s.isin, {}).get(idx)
                px = _px(bar, field_name)
                raw = _px(bar, "raw_open" if field_name == "open" else "raw_close")
                if px is None or raw is None:
                    skip("no price on the entry session")
                    continue
                target = eq_open * cfg.position_pct / 100.0
                target = min(target, eq_open * cfg.max_alloc_pct / 100.0)
                if cfg.adv_cap_pct is not None:
                    if s.adv is None or s.adv <= 0:
                        skip("no traded-value history for the liquidity cap")
                        continue
                    target = min(target, s.adv * cfg.adv_cap_pct / 100.0)
                fill_raw = raw * (1 + costs.slippage_bps / 10000.0)
                qty_raw = int(min(target, cash) // fill_raw)
                # Whole shares within the target; fewer only if the charges would not fit in the cash.
                while qty_raw >= 1 and qty_raw * fill_raw + trade_charges(qty_raw * fill_raw, "buy", costs)["total"] > cash:
                    qty_raw -= 1
                if qty_raw < 1:
                    skip("not enough cash or liquidity for one share")
                    continue
                value_in = qty_raw * fill_raw
                ch = trade_charges(value_in, "buy", costs)
                cash -= value_in + ch["total"]
                qty_adj = qty_raw * raw / px
                open_pos[s.isin] = Position(signal=s, entry_idx=idx, entry_price=px * (1 + costs.slippage_bps / 10000.0),
                                            qty_adj=qty_adj, qty_raw=qty_raw, cost_in=ch["total"],
                                            exit_due=idx + max(0, s.hold_sessions), value_in=value_in)
        # 2. Closes: time exits, delistings, stop checks.
        for isin in list(open_pos):
            p = open_pos[isin]
            bar = bars.get(isin, {}).get(idx)
            close = _px(bar, "close")
            if close is not None:
                last_close[isin] = close
            li = last_index.get(isin, -1)
            if close is None and idx > li:
                # The stock has no bar today or ever again: it stopped trading while held.
                last_px = last_close.get(isin, p.entry_price)
                close_position(isin, idx, last_px, "stopped_trading",
                               ["closed at its last traded price: the stock stopped trading while held"])
                continue
            if close is None:
                continue
            if idx >= p.exit_due:
                close_position(isin, idx, close, "time")
                continue
            if cfg.stop_loss_pct is not None and close <= p.entry_price * (1 - cfg.stop_loss_pct / 100.0):
                p.stop_pending = True
        equity.append({"date": day.isoformat(), "equity": equity_now(idx), "cash": cash, "positions": len(open_pos)})
    # Anything still open at the end is marked to market, not sold.
    end_idx = len(sessions) - 1
    for isin in list(open_pos):
        px = last_close.get(isin, open_pos[isin].entry_price)
        close_position(isin, end_idx, px, "end_of_test", ["still open at the end of the test: valued at the last close"])
    return {"trades": trades, "equity": equity, "skipped": skipped}


# --------------------------------------------------------------------------- statistics

def max_drawdown(values: Sequence[float]) -> tuple[float | None, int | None, int | None]:
    """(max drawdown %, peak index, trough index); drawdown is negative or zero."""
    if not values:
        return None, None, None
    peak_v, peak_i = values[0], 0
    worst, wp, wt = 0.0, 0, 0
    for i, v in enumerate(values):
        if v > peak_v:
            peak_v, peak_i = v, i
        dd = (v / peak_v - 1.0) * 100.0 if peak_v > 0 else 0.0
        if dd < worst:
            worst, wp, wt = dd, peak_i, i
    return worst, wp, wt


def drawdown_series(values: Sequence[float]) -> list[float]:
    out, peak = [], None
    for v in values:
        peak = v if peak is None or v > peak else peak
        out.append((v / peak - 1.0) * 100.0 if peak and peak > 0 else 0.0)
    return out


def performance(dates: Sequence[date], values: Sequence[float], rf_pct: float = 0.0) -> dict:
    """Total and annualised return, CAGR, volatility, Sharpe, Sortino and max drawdown of a value series.

    Daily returns r_t = V_t / V_t-1 - 1. Risk-free per session = (1 + rf)^(1/252) - 1.
    Sharpe = mean(r - rf) / sd(r - rf) x sqrt(252). Sortino = mean(r - rf) / downside deviation x sqrt(252),
    downside deviation = sqrt(mean(min(0, r - rf)^2)). CAGR uses calendar time (days / 365.25).
    """
    out: dict = {k: None for k in ("total_return_pct", "cagr_pct", "ann_return_pct", "ann_vol_pct", "sharpe", "sortino",
                                   "max_drawdown_pct", "max_drawdown_peak", "max_drawdown_trough", "sessions")}
    if len(values) < 2 or values[0] <= 0:
        out["reason"] = "fewer than two sessions"
        return out
    out["sessions"] = len(values)
    out["total_return_pct"] = (values[-1] / values[0] - 1.0) * 100.0
    years = (dates[-1] - dates[0]).days / 365.25
    if years > 0 and values[-1] > 0:
        out["cagr_pct"] = ((values[-1] / values[0]) ** (1 / years) - 1.0) * 100.0
    rets = [values[i] / values[i - 1] - 1.0 for i in range(1, len(values)) if values[i - 1] > 0]
    rf_d = (1 + rf_pct / 100.0) ** (1 / TRADING_DAYS) - 1.0
    ex = [r - rf_d for r in rets]
    if len(rets) >= 2:
        mean = statistics.fmean(rets)
        out["ann_return_pct"] = ((1 + mean) ** TRADING_DAYS - 1.0) * 100.0
        sd = statistics.stdev(rets)
        out["ann_vol_pct"] = sd * math.sqrt(TRADING_DAYS) * 100.0
        sd_ex = statistics.stdev(ex)
        out["sharpe"] = statistics.fmean(ex) / sd_ex * math.sqrt(TRADING_DAYS) if sd_ex > 0 else None
        downside = math.sqrt(statistics.fmean([min(0.0, x) ** 2 for x in ex]))
        out["sortino"] = statistics.fmean(ex) / downside * math.sqrt(TRADING_DAYS) if downside > 0 else None
    dd, pi, ti = max_drawdown(values)
    out["max_drawdown_pct"] = dd
    out["max_drawdown_peak"] = dates[pi].isoformat() if pi is not None else None
    out["max_drawdown_trough"] = dates[ti].isoformat() if ti is not None else None
    return out


def trade_stats(trades: Sequence[dict], key: str = "net_return_pct") -> dict:
    """Count, win rate, mean and median return per trade, average holding."""
    xs = [t[key] for t in trades if t.get(key) is not None and math.isfinite(t[key])]
    n = len(xs)
    if not n:
        return {"trades": 0, "win_rate_pct": None, "avg_return_pct": None, "median_return_pct": None,
                "avg_sessions_held": None, "best_pct": None, "worst_pct": None}
    held = [t["sessions_held"] for t in trades if t.get("sessions_held") is not None]
    return {"trades": n, "win_rate_pct": 100.0 * sum(1 for x in xs if x > 0) / n, "avg_return_pct": statistics.fmean(xs),
            "median_return_pct": statistics.median(xs), "avg_sessions_held": statistics.fmean(held) if held else None,
            "best_pct": max(xs), "worst_pct": min(xs)}


def turnover(trades: Sequence[dict], equity: Sequence[float], years: float) -> float | None:
    """Annual turnover: value bought per year divided by average equity (1.0 = 100%)."""
    if years <= 0 or not equity:
        return None
    avg = statistics.fmean(equity)
    if avg <= 0:
        return None
    bought = sum(t["value_in"] for t in trades)
    return bought / avg / years
