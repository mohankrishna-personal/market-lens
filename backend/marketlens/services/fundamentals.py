"""Read stored fundamentals and shape them for the calculation library.

Consolidated figures are used when a company has them; otherwise standalone, and the
caller is told so it can show the (S) badge.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..calc import ratios
from ..calc.catalogue import FLOW_STATEMENTS, LINE_ITEMS, statement_of
from ..calc.core import Metric, cagr_pct, growth_pct, num
from ..calc.periods import consecutive_quarters, months_between, period_label
from ..db import duck

FLOW_ITEMS = [k for k, v in LINE_ITEMS.items() if v[1] in FLOW_STATEMENTS and v[2] == "INR_CR"]


@dataclass(frozen=True)
class HeldBack:
    """A fallback source's yearly figures were quarantined (`ingest/annual_check.py`): what is missing, and why."""
    scope: str                                   # all | sales
    year_end: date
    reason: str


@dataclass
class CompanyFacts:
    isin: str
    basis: str                                   # the basis actually used: C or S
    bases_available: list[str] = field(default_factory=list)
    annual: dict[date, dict[str, float]] = field(default_factory=dict)
    quarterly: dict[date, dict[str, float]] = field(default_factory=dict)
    sources: dict[tuple[str, date], set[str]] = field(default_factory=dict)   # (period_type, period_end) -> sources
    statuses: set[str] = field(default_factory=set)
    worked_out: set[tuple[str, date]] = field(default_factory=set)            # periods whose net profit is not the filed line (xbrl.py)
    filed: dict[tuple[str, date], tuple] = field(default_factory=dict)        # (period_type, period_end) -> (filed_at, basis)
    held_back: HeldBack | None = None

    # ---- periods
    def annual_periods(self) -> list[date]:
        return sorted(self.annual)

    def quarter_periods(self) -> list[date]:
        return sorted(self.quarterly)

    def series(self, period_type: str, item: str) -> list[tuple[date, float | None]]:
        data = self.annual if period_type == "A" else self.quarterly
        return [(d, ratios.resolve(data[d], item)) for d in sorted(data)]

    def source_label(self) -> str | None:
        names = sorted({s for ss in self.sources.values() for s in ss})
        return ", ".join(names) if names else None

    def status(self) -> str:
        if "demo" in self.statuses:
            return "demo"
        if "imported" in self.statuses:
            return "imported"
        return "reported"

    def gap(self) -> HeldBack | None:
        """Why yearly figures are missing, while they are: a filing or an import for that year fills the gap."""
        h = self.held_back
        if h is None or num(self.annual.get(h.year_end, {}).get("revenue")) is not None:
            return None
        return h

    def sales_item(self, financial_kind: str | None) -> str:
        """The line that stands for sales. Some lenders' statements give interest earned and no total income."""
        lender = financial_kind in ("bank", "nbfc")
        has_total = any(num(items.get("revenue")) is not None for items in self.annual.values())
        return "interest_earned" if lender and not has_total and self.gap() is None else "revenue"

    # ---- trailing twelve months
    def ttm(self) -> tuple[dict, str | None, str]:
        """(P&L dict, period label, kind) where kind is 'TTM' or 'FY' (fallback to latest year)."""
        def has_pl(items: dict) -> bool:
            return any(num(items.get(k)) is not None for k in ("revenue", "interest_earned", "pat"))

        qpts: list[tuple[date, float | None]] = [(d, 1.0) for d in self.quarter_periods() if has_pl(self.quarterly[d])]
        last4 = consecutive_quarters(qpts, 4)
        annual = self.annual_periods()
        if last4 and (not annual or last4[-1][0] >= annual[-1]):
            dates = [d for d, _ in last4]
            out: dict[str, float] = {}
            keys = set().union(*(self.quarterly[d].keys() for d in dates))
            for key in keys:
                if statement_of(key) not in FLOW_STATEMENTS or LINE_ITEMS.get(key, ("", "", ""))[2] != "INR_CR":
                    continue
                vals = [num(self.quarterly[d].get(key)) for d in dates]
                if all(v is not None for v in vals):
                    out[key] = sum(vals)  # type: ignore[arg-type]
            if num(out.get("revenue")) is not None or num(out.get("interest_earned")) is not None:
                return out, f"TTM to {period_label('Q', dates[-1])}", "TTM"
        if annual:
            return dict(self.annual[annual[-1]]), f"FY to {period_label('A', annual[-1])}", "FY"
        return {}, None, "none"

    def ttm_prior(self) -> dict:
        """The twelve months before the current TTM window (for TTM growth)."""
        qs = self.quarter_periods()
        if len(qs) >= 8:
            pts: list[tuple[date, float | None]] = [(d, 1.0) for d in qs]
            last8 = consecutive_quarters(pts, 8)
            if last8:
                dates = [d for d, _ in last8][:4]
                out = {}
                for key in ("revenue", "pat", "operating_profit", "interest_earned"):
                    vals = [ratios.resolve(self.quarterly[d], key) for d in dates]
                    if all(v is not None for v in vals):
                        out[key] = sum(vals)  # type: ignore[arg-type]
                return out
        return {}

    # ---- balance sheet
    def balance_points(self) -> dict[date, dict]:
        """Every period (annual or interim) that carries a balance sheet."""
        out: dict[date, dict] = {}
        for src in (self.quarterly, self.annual):       # annual wins when both exist for a date
            for d, items in src.items():
                if num(ratios.resolve(items, "total_assets")) is not None or num(ratios.resolve(items, "equity")) is not None:
                    out[d] = {**out.get(d, {}), **{k: v for k, v in items.items() if statement_of(k) == "bs"}}
        return out

    def latest_bs(self, not_after: date | None = None) -> tuple[dict, date | None]:
        pts = self.balance_points()
        dates = sorted(d for d in pts if not_after is None or d <= not_after)
        if not dates:
            return {}, None
        return pts[dates[-1]], dates[-1]

    def bs_year_before(self, when: date | None) -> dict:
        if when is None:
            return {}
        pts = self.balance_points()
        for d in pts:
            if months_between(d, when) == 12 and d < when:
                return pts[d]
        return {}

    def latest_cf(self) -> tuple[dict, date | None]:
        for d in reversed(self.annual_periods()):
            if num(self.annual[d].get("cfo")) is not None:
                return {k: v for k, v in self.annual[d].items() if statement_of(k) == "cf"}, d
        return {}, None

    def latest_dividend(self) -> float | None:
        for d in reversed(self.annual_periods()):
            v = num(self.annual[d].get("dividend_amount"))
            if v is None:
                v = num(self.annual[d].get("dividends_paid"))
            if v is not None:
                return v
        return None

    def reported_shares(self) -> tuple[float | None, date | None]:
        """The latest share count the filings state, from any period: results filings report it (paid-up
        capital / face value) even when they carry no balance sheet."""
        found: dict[date, float] = {}
        for src in (self.quarterly, self.annual):
            for d, items in src.items():
                v = num(items.get("shares_outstanding"))
                if v:
                    found[d] = v
        if not found:
            return None, None
        d = max(found)
        return found[d], d


def _group(rows: list[tuple], prefer: str | None = None) -> dict[str, CompanyFacts]:
    by_isin: dict[str, dict[str, CompanyFacts]] = {}
    for isin, basis, ptype, pend, item, value, source, status, filed_at, filed_basis in rows:
        cf = by_isin.setdefault(isin, {}).get(basis)
        if cf is None:
            cf = by_isin[isin][basis] = CompanyFacts(isin=isin, basis=basis)
        target = cf.annual if ptype == "A" else cf.quarterly
        target.setdefault(pend, {})[item] = value
        cf.sources.setdefault((ptype, pend), set()).add(source)
        cf.statuses.add(status)
        if item == "pat" and status == "adjusted":
            cf.worked_out.add((ptype, pend))
        if filed_at is not None:
            cf.filed[(ptype, pend)] = (filed_at, filed_basis)
    out: dict[str, CompanyFacts] = {}
    for isin, bases in by_isin.items():
        chosen = bases.get(prefer or "C") or bases.get("C") or bases.get("S")
        assert chosen is not None
        chosen.bases_available = sorted(bases)
        out[isin] = chosen
    return out


_SELECT = ("SELECT isin, basis, period_type, period_end, line_item, CAST(value AS DOUBLE), source, status, "
           "filed_at, filed_at_basis FROM fundamentals_best")


def _with_held_back(facts: dict[str, CompanyFacts], isin: str | None = None) -> dict[str, CompanyFacts]:
    for r in duck.rows(f"SELECT isin, basis, scope, year_end, reason FROM held_back {'WHERE isin = ?' if isin else ''}", [isin] if isin else []):
        cf = facts.get(r["isin"])
        if cf is not None and cf.basis == r["basis"]:
            cf.held_back = HeldBack(r["scope"], r["year_end"], r["reason"])
    return facts


def without_yearly_figures() -> dict[str, str]:
    """isin -> why, for companies whose whole yearly statement is held back and nothing has filled the gap."""
    return {r["isin"]: r["reason"] for r in duck.rows(
        "SELECT h.isin, h.reason FROM held_back h WHERE h.scope = 'all' AND NOT EXISTS (SELECT 1 FROM fundamentals f "
        "WHERE f.isin = h.isin AND f.basis = h.basis AND f.period_type = 'A' AND f.period_end = h.year_end AND f.line_item = 'revenue' "
        "AND f.value IS NOT NULL AND f.status <> 'demo')")}


def load_all(as_of: date | None = None) -> dict[str, CompanyFacts]:
    """Facts for every company. With `as_of`, only what had been filed by that date (point-in-time)."""
    cur = duck.cursor()
    if as_of is None:
        cur.execute(_SELECT)
    else:
        cur.execute(_SELECT + " WHERE filed_at IS NOT NULL AND CAST(filed_at AS DATE) <= ?", [as_of])
    return _with_held_back(_group(cur.fetchall()))


def load_company(isin: str, basis: str | None = None, prefer: str | None = None) -> CompanyFacts | None:
    """One company's facts. `basis` insists on C or S; `prefer` is used when both exist and
    no basis was asked for (default: consolidated, falling back to standalone)."""
    cur = duck.cursor()
    cur.execute(_SELECT + " WHERE isin = ?", [isin])
    rows = cur.fetchall()
    if not rows:
        return None
    if basis in ("C", "S"):
        available = sorted({r[1] for r in rows})
        picked = [r for r in rows if r[1] == basis]
        if not picked:
            return None
        cf = _with_held_back(_group(picked), isin)[isin]
        cf.bases_available = available
        return cf
    return _with_held_back(_group(rows, prefer), isin)[isin]


# ----------------------------------------------------------------------------- contexts

def current_ctx(cf: CompanyFacts, price: float | None, shares: float | None, market_cap_cr: float | None,
                financial_kind: str | None, eps_growth_3y: float | None = None) -> ratios.Ctx:
    pl, pl_label, _ = cf.ttm()
    bs, bs_date = cf.latest_bs()
    cash, cf_date = cf.latest_cf()
    h = cf.gap()
    return ratios.Ctx(
        pl=pl, cf=cash, bs=bs, bs_prev=cf.bs_year_before(bs_date), price=price, shares=shares,
        market_cap=market_cap_cr, pl_period=pl_label,
        bs_period=f"as of {period_label('A', bs_date)}" if bs_date else None,
        cf_period=f"FY to {period_label('A', cf_date)}" if cf_date else None,
        basis=cf.basis, source=cf.source_label(), status=cf.status(), financial_kind=financial_kind,
        eps_growth_3y=eps_growth_3y, dividend_amount=cf.latest_dividend(),
        gap=h.reason if h else None, gap_sales_only=h is not None and h.scope == "sales",
    )


def annual_ctx(cf: CompanyFacts, period_end: date, financial_kind: str | None, shares: float | None = None,
               price: float | None = None) -> ratios.Ctx:
    items = cf.annual[period_end]
    prev = {}
    for d in cf.annual:
        if months_between(d, period_end) == 12 and d < period_end:
            prev = cf.annual[d]
    dividend = num(items.get("dividend_amount"))
    if dividend is None:
        dividend = num(items.get("dividends_paid"))
    mcap = price * shares / 1e7 if price and shares else None
    label = f"FY to {period_label('A', period_end)}"
    return ratios.Ctx(pl=items, cf=items, bs=items, bs_prev=prev, price=price, shares=shares, market_cap=mcap,
                      pl_period=label, bs_period=f"as of {period_label('A', period_end)}", cf_period=label,
                      basis=cf.basis, source=", ".join(sorted(cf.sources.get(("A", period_end), []))) or None,
                      status=cf.status(), financial_kind=financial_kind, dividend_amount=dividend)


# ----------------------------------------------------------------------------- growth helpers

def cagr(points: list[tuple[date, float | None]], years: int) -> tuple[float | None, str | None]:
    """CAGR over `years` using annual points exactly `years` apart, ending at the latest year."""
    pts = [(d, v) for d, v in points if d is not None]
    if not pts:
        return None, "no annual data"
    pts.sort(key=lambda p: p[0])
    end_d, end_v = pts[-1]
    for d, v in pts:
        if months_between(d, end_d) == years * 12:
            return cagr_pct(end_v, v, years)
    return None, f"needs {years + 1} years of annual data"


def average(values: list[float | None], n: int) -> float | None:
    """Mean of the latest n values; None unless all n exist."""
    tail = values[-n:]
    if len(tail) < n or any(num(v) is None for v in tail):
        return None
    return sum(float(v) for v in tail if v is not None) / n


def yoy(points: list[tuple[date, float | None]]) -> tuple[float | None, str | None]:
    pts = sorted((p for p in points if p[0] is not None), key=lambda p: p[0])
    if not pts:
        return None, "no data"
    end_d, end_v = pts[-1]
    for d, v in pts:
        if months_between(d, end_d) == 12 and d < end_d:
            return growth_pct(end_v, v)
    return None, "same period a year earlier is missing"


def qoq(points: list[tuple[date, float | None]]) -> tuple[float | None, str | None]:
    pts = sorted((p for p in points if p[0] is not None), key=lambda p: p[0])
    if len(pts) < 2:
        return None, "previous quarter is missing"
    (pd_, pv), (ld, lv) = pts[-2], pts[-1]
    if months_between(pd_, ld) != 3:
        return None, "previous quarter is missing"
    return growth_pct(lv, pv)


def metric_dicts(metrics: dict[str, Metric]) -> dict[str, dict]:
    return {k: m.to_dict() for k, m in metrics.items()}


BANK_ONLY_STANDALONE = ("gnpa_pct", "nnpa_pct", "cet1_pct", "car_pct", "casa_pct", "gnpa", "nnpa")


def latest_reported(isin: str | None = None, keys: tuple[str, ...] = BANK_ONLY_STANDALONE) -> dict[str, dict[str, dict]]:
    """isin -> line item -> {value, period_end, basis, source}: the most recent figure on any basis.

    Banks report asset quality and capital ratios in their standalone results only, so a consolidated
    view falls back to these, always labelled with the basis they came from."""
    marks = ", ".join("?" for _ in keys)
    where = "AND isin = ?" if isin else ""
    rows = duck.rows(
        f"SELECT isin, line_item, basis, period_end, CAST(value AS DOUBLE) AS value, source FROM fundamentals_best "
        f"WHERE line_item IN ({marks}) {where} QUALIFY row_number() OVER (PARTITION BY isin, line_item "
        f"ORDER BY period_end DESC, CASE basis WHEN 'C' THEN 0 ELSE 1 END) = 1", [*keys, *([isin] if isin else [])])
    out: dict[str, dict[str, dict]] = {}
    for r in rows:
        out.setdefault(r["isin"], {})[r["line_item"]] = r
    return out
