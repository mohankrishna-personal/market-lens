"""Compare up to four companies side by side: the same figures the screener holds, plus one year of
price rebased to 100. Lenders and non-lenders can sit in one table; a measure that does not apply to
a company stays "—" rather than being judged on the other kind's terms."""
from __future__ import annotations

from datetime import timedelta

from ..calc import catalogue
from ..db import duck
from ..screener.fields import FIELDS

MAX_COMPANIES = 4
GROUPS: list[tuple[str, list[str]]] = [
    ("Size and price", ["price", "market_cap", "enterprise_value"]),
    ("Valuation", ["pe", "pb", "ev_ebitda", "peg", "pe_vs_own", "dividend_yield"]),
    ("Growth", ["sales_growth", "profit_growth", "sales_growth_3y", "profit_growth_3y", "sales_growth_qtr_yoy", "profit_growth_qtr_yoy"]),
    ("Profitability", ["opm", "npm", "roe", "roce", "roa"]),
    ("Balance sheet and cash", ["debt_to_equity", "interest_coverage", "cfo_to_pat", "fcf"]),
    ("Banks and NBFCs", ["nim", "gnpa_pct", "nnpa_pct", "cet1_pct"]),
    ("Ownership", ["promoter_holding", "pledged_pct", "fii_holding", "dii_holding"]),
    ("Scores", ["composite_score", "score_profitability", "score_growth", "score_valuation", "score_health", "piotroski",
                "forensics_score", "red_flags"]),
    ("Price behaviour", ["return_1m", "return_3m", "return_1y", "rs_rank", "from_52w_high", "volatility"]),
]


# Which way is better, where the measure's own direction differs from the formula it cites
# (or where "better" has no meaning: closeness to a 52-week high is a description, not a merit).
DIRECTION: dict[str, bool | None] = {"red_flags": False, "from_52w_high": None}


def compare(isins: list[str]) -> dict:
    isins = list(dict.fromkeys(isins))[:MAX_COMPANIES]
    if not isins:
        return {"companies": [], "groups": [], "prices": None, "notes": [], "max": MAX_COMPANIES}
    keys = [k for _, ks in GROUPS for k in ks]
    select = ", ".join(f'"{k}"' for k in keys)
    marks = ", ".join("?" for _ in isins)
    exists = duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'")
    rows = {r["isin"]: r for r in duck.rows(
        f"SELECT isin, symbol, name, industry, nse_industry, financial_kind, basis, fund_source, fund_status, pl_period, "
        f"last_trade_date, {select} FROM screener_snapshot WHERE isin IN ({marks})", isins)} if exists else {}
    names = {r["isin"]: r for r in duck.rows(f"SELECT isin, nse_symbol, bse_code, name FROM securities WHERE isin IN ({marks})", isins)}
    companies: list[dict] = []
    for isin in isins:
        r, sec = rows.get(isin), names.get(isin, {})
        companies.append({
            "isin": isin, "symbol": (r or {}).get("symbol") or sec.get("nse_symbol") or sec.get("bse_code") or isin,
            "name": (r or {}).get("name") or sec.get("name"), "industry": (r or {}).get("industry"),
            "sector": (r or {}).get("nse_industry"), "financial_kind": (r or {}).get("financial_kind"),
            "basis": (r or {}).get("basis"), "source": (r or {}).get("fund_source"), "status": (r or {}).get("fund_status"),
            "period": (r or {}).get("pl_period"),
            "as_of": r["last_trade_date"].isoformat() if r and r.get("last_trade_date") else None,
            "in_snapshot": r is not None,
        })
    groups = []
    for title, ks in GROUPS:
        out_rows = []
        for k in ks:
            f = FIELDS[k]
            spec = catalogue.FORMULAS.get(f.formula_id or "")
            values = [(rows.get(i) or {}).get(k) for i in isins]
            if all(v is None for v in values) and title == "Banks and NBFCs":
                continue
            present = [v for v in values if v is not None]
            higher = DIRECTION[k] if k in DIRECTION else (spec.higher_is_better if spec else None)
            best = None
            if higher is not None and len(present) >= 2 and len(set(present)) > 1:
                best = values.index(max(present) if higher else min(present))
            out_rows.append({"key": k, "name": f.name, "unit": f.unit, "description": f.description, "formula_id": f.formula_id,
                             "higher_is_better": higher, "values": values, "best": best})
        if out_rows:
            groups.append({"title": title, "rows": out_rows})
    kinds = {c["financial_kind"] in ("bank", "nbfc") for c in companies if c["in_snapshot"]}
    notes = []
    if len(kinds) > 1:
        notes.append("This comparison mixes lenders with other businesses. ROCE, operating margin, debt to equity and cash-flow "
                     "measures do not apply to banks and NBFCs and are left blank for them; compare them on ROE, ROA, NIM and asset quality.")
    industries = {c["industry"] for c in companies if c["industry"]}
    if len(industries) > 1:
        notes.append("These companies are in different industries, so what counts as a good margin or multiple differs between them.")
    missing = [str(c["symbol"]) for c in companies if not c["in_snapshot"]]
    if missing:
        notes.append(", ".join(missing) + ": not in the latest market snapshot (not traded recently), so no figures are shown.")
    notes.append("The marked figure in a row is the better one by that measure alone; it is not a recommendation.")
    return {"companies": companies, "groups": groups, "prices": _prices(isins, {str(c["isin"]): str(c["symbol"]) for c in companies}),
            "notes": notes, "max": MAX_COMPANIES}


def _prices(isins: list[str], symbols: dict[str, str]) -> dict | None:
    latest = duck.scalar("SELECT max(date) FROM price_bars")
    if latest is None:
        return None
    marks = ", ".join("?" for _ in isins)
    bars = duck.cursor().execute(
        f"SELECT isin, date, arg_min(close, CASE exchange WHEN 'NSE' THEN 0 ELSE 1 END) AS close FROM price_bars_adj "
        f"WHERE isin IN ({marks}) AND date >= ? GROUP BY isin, date ORDER BY date", [*isins, latest - timedelta(days=366)]).fetchall()
    by: dict[str, dict] = {}
    for isin, d, close in bars:
        by.setdefault(isin, {})[d] = close
    have = [i for i in isins if by.get(i)]
    if not have:
        return None
    common = sorted(set.intersection(*(set(by[i]) for i in have)))
    if len(common) < 20:
        return None
    dates = common[::5] if common[-1] in common[::5] else [*common[::5], common[-1]]       # about weekly, always ending today
    series = []
    for i in have:
        base = by[i][dates[0]]
        series.append({"isin": i, "symbol": symbols.get(i, i), "values": [by[i][d] / base * 100 if base else None for d in dates]})
    return {"t": [d.isoformat() for d in dates], "series": series, "from": dates[0].isoformat(),
            "note": "Adjusted closing prices rebased to 100 on the first date all the companies traded (price return, dividends not reinvested)."}
