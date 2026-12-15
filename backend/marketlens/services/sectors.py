"""Sector pages: valuation, growth, returns, leverage, rotation and the companies ranked side by side.

Sectors are NSE's own industry classification from its index constituent lists (about 750
companies, the Nifty Total Market). Companies outside those lists have no official sector
and are not shown here; nothing is guessed for them.
"""
from __future__ import annotations

import numpy as np

from ..db import duck

# NSE industry -> the NSE sector index that tracks it, where one exists.
SECTOR_INDEX = {
    "Information Technology": "Nifty IT", "Financial Services": "Nifty Financial Services",
    "Automobile and Auto Components": "Nifty Auto", "Healthcare": "Nifty Healthcare Index",
    "Fast Moving Consumer Goods": "Nifty FMCG", "Metals & Mining": "Nifty Metal", "Realty": "Nifty Realty",
    "Oil Gas & Consumable Fuels": "Nifty Oil & Gas", "Consumer Durables": "Nifty Consumer Durables",
    "Capital Goods": "Nifty Capital Goods", "Chemicals": "Nifty Chemicals", "Media Entertainment & Publication": "Nifty Media",
    "Power": "Nifty Energy",
}
MEDIANS = ["pe", "pb", "ev_ebitda", "roe", "roce", "sales_growth", "profit_growth", "sales_growth_3y", "profit_growth_3y",
           "debt_to_equity", "opm", "npm", "dividend_yield", "composite_score"]
RETURNS = ["change_pct", "return_1w", "return_1m", "return_3m", "return_6m", "return_1y"]
TABLE_COLUMNS = ["price", "market_cap", "pe", "pb", "roce", "roe", "sales_growth", "profit_growth", "opm", "debt_to_equity",
                 "return_1m", "return_1y", "rs_rank", "composite_score"]


def _have_snapshot() -> bool:
    return bool(duck.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'screener_snapshot'"))


def _weighted(values, weights) -> float | None:
    v, w = np.asarray(values, dtype=float), np.asarray(weights, dtype=float)
    ok = np.isfinite(v) & np.isfinite(w) & (w > 0)
    return float((v[ok] * w[ok]).sum() / w[ok].sum()) if ok.any() else None


def _frame():
    cols = ", ".join(f'"{c}"' for c in dict.fromkeys(["isin", "symbol", "name", "nse_industry", "industry", "financial_kind", "price",
                                                      "market_cap", "dma_200", "pat", "sales", *MEDIANS, *RETURNS, *TABLE_COLUMNS]))
    return duck.cursor().execute(
        f"SELECT {cols} FROM screener_snapshot WHERE nse_industry IS NOT NULL AND instrument IN ('equity', 'sme')").df()


def _index_returns() -> dict[str, dict]:
    rows = duck.rows("SELECT index_name, date, close FROM index_bars WHERE date >= (SELECT max(date) FROM index_bars) - INTERVAL 400 DAY "
                     "ORDER BY index_name, date")
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["index_name"], []).append(r["close"])
    out = {}
    for name, closes in by.items():
        def ret(n: int, c=closes):
            return (c[-1] / c[-1 - n] - 1) * 100 if len(c) > n and c[-1 - n] else None
        out[name] = {"return_1w": ret(5), "return_1m": ret(21), "return_3m": ret(63), "return_6m": ret(126), "return_1y": ret(252)}
    return out


def _summary(name: str, g, bench: dict, index_returns: dict) -> dict:
    mcap = g["market_cap"]
    row: dict = {"name": name, "companies": int(len(g)), "market_cap": float(np.nansum(mcap)) if mcap.notna().any() else None,
                 "index": SECTOR_INDEX.get(name)}
    for c in MEDIANS:
        vals = g[c].dropna()
        row[c] = float(vals.median()) if len(vals) >= 3 else None
    # Sector P/E as a whole: total market value over total profit of the profitable and loss-making alike.
    both = g[g["pat"].notna() & mcap.notna()]
    total_pat = float(both["pat"].sum()) if len(both) else 0.0
    row["pe_aggregate"] = float(both["market_cap"].sum()) / total_pat if total_pat > 0 and len(both) >= 3 else None
    for c in RETURNS:
        row[c] = _weighted(g[c], mcap)
        row[c + "_vs_market"] = row[c] - bench[c] if row[c] is not None and bench.get(c) is not None else None
    above = g[g["dma_200"].notna()]
    row["above_200dma_pct"] = float((above["price"] > above["dma_200"]).mean() * 100) if len(above) >= 3 else None
    row["index_returns"] = index_returns.get(SECTOR_INDEX.get(name, ""), None)
    return row


def overview() -> dict:
    if not _have_snapshot():
        return {"available": False, "reason": "The market snapshot has not been built yet."}
    df = _frame()
    if df.empty:
        return {"available": False, "reason": "No sector classification is loaded yet. Run 'Refresh security master and index lists' from Data Management."}
    bench = {c: _weighted(df[c], df["market_cap"]) for c in RETURNS}
    idx = _index_returns()
    sectors = [_summary(name, g, bench, idx) for name, g in df.groupby("nse_industry")]
    sectors.sort(key=lambda s: -(s["market_cap"] or 0))
    meta = duck.one("SELECT as_of FROM snapshot_meta")
    return {"available": True, "as_of": meta["as_of"].isoformat() if meta else None, "sectors": sectors, "companies": int(len(df)),
            "benchmark": {"name": "All classified companies (market-cap weighted)", **bench},
            "nifty_500": idx.get("Nifty 500"),
            "note": "Sectors are NSE's industry classification from its index lists (the Nifty Total Market, about 750 companies). "
                    "Returns are market-cap weighted; ratios are medians of the companies with the figure (at least three).",
            "source": "NSE index constituent lists; prices from NSE/BSE end-of-day files; fundamentals as loaded per company"}


def sector(name: str) -> dict:
    if not _have_snapshot():
        return {"available": False, "reason": "The market snapshot has not been built yet."}
    df = _frame()
    g = df[df["nse_industry"] == name]
    if g.empty:
        return {"available": False, "reason": f"No companies are classified under '{name}'."}
    bench = {c: _weighted(df[c], df["market_cap"]) for c in RETURNS}
    summary = _summary(name, g, bench, _index_returns())
    sub = [{"name": n, "companies": int(len(s)), "market_cap": float(np.nansum(s["market_cap"])),
            "pe": float(s["pe"].median()) if s["pe"].notna().sum() >= 3 else None,
            "roce": float(s["roce"].median()) if s["roce"].notna().sum() >= 3 else None,
            "return_1y": _weighted(s["return_1y"], s["market_cap"])} for n, s in g.groupby("industry")]
    sub.sort(key=lambda s: -(s["market_cap"] or 0))
    table = g.sort_values("market_cap", ascending=False)
    rows = [{k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in r.items()}
            for r in table[["isin", "symbol", "name", "industry", "financial_kind", *TABLE_COLUMNS]].to_dict("records")]
    index_series = None
    index_name = SECTOR_INDEX.get(name)
    if index_name:
        pts = duck.rows("SELECT date, close FROM index_bars WHERE index_name = ? AND date >= (SELECT max(date) FROM index_bars) - INTERVAL 370 DAY ORDER BY date", [index_name])
        base = duck.rows("SELECT date, close FROM index_bars WHERE index_name = 'Nifty 500' AND date >= (SELECT max(date) FROM index_bars) - INTERVAL 370 DAY ORDER BY date")
        if len(pts) > 20 and len(base) > 20:
            b = {r["date"]: r["close"] for r in base}
            p0, b0 = pts[0]["close"], b.get(pts[0]["date"])
            index_series = {"index": index_name, "benchmark": "Nifty 500",
                            "points": [{"d": r["date"].isoformat(), "sector": r["close"] / p0 * 100,
                                        "benchmark": b[r["date"]] / b0 * 100 if b0 and r["date"] in b else None} for r in pts]}
    meta = duck.one("SELECT as_of FROM snapshot_meta")
    return {"available": True, "name": name, "as_of": meta["as_of"].isoformat() if meta else None, "summary": summary,
            "sub_industries": sub, "columns": TABLE_COLUMNS, "rows": rows, "index_series": index_series, "benchmark": bench,
            "note": "Banks and other lenders are not comparable with non-lenders on ROCE, margins or debt; those cells are blank for them."}
