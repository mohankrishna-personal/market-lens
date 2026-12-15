"""Business segments, expense schedules and my own KPI rows for the Segments tab."""
from __future__ import annotations

from datetime import date

from ..calc.core import growth_pct
from ..calc.periods import fiscal_label, months_between
from ..db import duck, sqlite

DIMENSIONS = {"segment_revenue": "Segment revenue", "segment_result": "Segment result (profit before tax and finance costs)",
              "segment_assets": "Segment assets", "segment_liabilities": "Segment liabilities"}


def _rows(isin: str, basis: str) -> list[dict]:
    return duck.rows(
        "SELECT period_type, period_end, dimension, member, CAST(value AS DOUBLE) AS value, source, source_ref, filed_at "
        "FROM fundamental_details WHERE isin = ? AND basis = ? AND status <> 'demo'", [isin, basis])


def _canon(name: str) -> str:
    return " ".join(name.lower().replace("&", "and").split())


def _table(rows: list[dict], ptype: str, dimension: str, max_periods: int) -> dict | None:
    pts = [r for r in rows if r["period_type"] == ptype and r["dimension"] == dimension]
    if not pts:
        return None
    dates = sorted({r["period_end"] for r in pts})[-max_periods:]
    names: dict[str, str] = {}
    values: dict[str, dict[date, float]] = {}
    for r in sorted(pts, key=lambda r: r["period_end"]):
        key = _canon(r["member"])
        names[key] = r["member"]                       # the latest spelling wins
        values.setdefault(key, {})[r["period_end"]] = r["value"]
    totals = [sum(v[d] for v in values.values() if d in v) if any(d in v for v in values.values()) else None for d in dates]
    out_rows = []
    for key in sorted(values, key=lambda k: -(values[k].get(dates[-1]) or 0)):
        vals = [values[key].get(d) for d in dates]
        if all(v is None for v in vals):
            continue
        mix = [v / t * 100 if v is not None and t else None for v, t in zip(vals, totals, strict=True)]
        growth = []
        for i, d in enumerate(dates):
            prev = next((vals[j] for j, e in enumerate(dates) if e < d and months_between(e, d) == 12), None)
            growth.append(growth_pct(vals[i], prev)[0])
        out_rows.append({"name": names[key], "values": vals, "mix": mix, "growth": growth})
    return {"dimension": dimension, "title": DIMENSIONS[dimension],
            "periods": [{"period_end": d.isoformat(), "label": d.strftime("%b %Y"), "fiscal": fiscal_label(ptype, d)} for d in dates],
            "rows": out_rows, "totals": totals}


def segments(isin: str, basis: str | None = None) -> dict:
    bases = [r["basis"] for r in duck.rows(
        "SELECT DISTINCT basis FROM fundamental_details WHERE isin = ? AND dimension LIKE 'segment%' AND status <> 'demo'", [isin])]
    kpis = custom_kpis(isin)
    if not bases:
        any_details = duck.scalar("SELECT count(*) FROM fundamental_details WHERE isin = ?", [isin])
        return {"available": False, "kpis": kpis, "bases_available": [],
                "reason": ("This company reports a single business segment in its filings." if any_details else
                           "No segment data is loaded for this company yet. Press Refresh to fetch its filings from NSE.")}
    use: str = basis if basis and basis in bases else ("C" if "C" in bases else str(bases[0]))
    rows = _rows(isin, use)
    annual = [t for t in (_table(rows, "A", d, 10) for d in ("segment_revenue", "segment_result")) if t]
    # Segment assets and liabilities are filed against the quarter that ends the year.
    year_ends = {r["period_end"] for r in rows if r["period_type"] == "A"}
    balance_rows = [dict(r, period_type="A") for r in rows if r["period_type"] == "Q" and r["period_end"] in year_ends
                    and r["dimension"] in ("segment_assets", "segment_liabilities")]
    annual += [t for t in (_table(balance_rows, "A", d, 10) for d in ("segment_assets", "segment_liabilities")) if t]
    quarterly = [t for t in (_table(rows, "Q", d, 13) for d in ("segment_revenue", "segment_result")) if t]
    margin = None
    rev, res = next((t for t in annual if t["dimension"] == "segment_revenue"), None), next((t for t in annual if t["dimension"] == "segment_result"), None)
    if rev and res and [p["period_end"] for p in rev["periods"]] == [p["period_end"] for p in res["periods"]]:
        by = {_canon(r["name"]): r for r in res["rows"]}
        margin = {"title": "Segment margin (result / revenue)", "periods": rev["periods"], "rows": [
            {"name": r["name"], "values": [b / a * 100 if a and b is not None else None
                                           for a, b in zip(r["values"], by[_canon(r["name"])]["values"], strict=True)]}
            for r in rev["rows"] if _canon(r["name"]) in by]}
    schedules = []
    sched_rows = [r for r in rows if r["dimension"] in ("other_expenses", "other_operating_revenue") and r["period_type"] == "A"]
    for dim, title in (("other_expenses", "Inside 'other expenses'"), ("other_operating_revenue", "Inside 'other operating revenue'")):
        t = _table([dict(r, dimension="segment_revenue") for r in sched_rows if r["dimension"] == dim], "A", "segment_revenue", 10)
        if t and len(t["rows"]) > 1:
            schedules.append({**t, "dimension": dim, "title": title})
    sources = sorted({r["source"] for r in rows})
    return {"available": True, "isin": isin, "basis": use, "bases_available": sorted(bases), "annual": annual, "quarterly": quarterly,
            "margin": margin, "schedules": schedules, "kpis": kpis, "unit": "Rs crore",
            "source": "NSE results filings (XBRL)" if sources == ["nse_xbrl"] else ", ".join(sources), "status": "reported",
            "notes": ["Segment names are the company's own; a renamed segment shows as a new row.",
                      "Segment revenue includes sales between segments, so the rows can add up to more than reported sales.",
                      "Operating KPIs such as volumes or store counts are not part of results filings; add your own rows below."]}


def custom_kpis(isin: str) -> dict:
    rows = sqlite.query("SELECT id, name, unit, period_end, value, note FROM custom_kpis WHERE isin = ? ORDER BY name, period_end", (isin,))
    periods = sorted({r["period_end"] for r in rows})
    names: dict[str, dict] = {}
    for r in rows:
        slot = names.setdefault(r["name"], {"name": r["name"], "unit": r["unit"], "values": {}, "notes": {}})
        slot["values"][r["period_end"]] = r["value"]
        if r["note"]:
            slot["notes"][r["period_end"]] = r["note"]
    return {"periods": periods, "rows": list(names.values()), "status": "imported",
            "label": "My own KPI rows (typed in by me; not from a filing)"}


def save_kpi(isin: str, name: str, period_end: str, value: float | None, unit: str | None, note: str | None) -> None:
    date.fromisoformat(period_end)
    if value is None:
        sqlite.execute("DELETE FROM custom_kpis WHERE isin = ? AND name = ? AND period_end = ?", (isin, name, period_end))
        return
    sqlite.execute(
        "INSERT INTO custom_kpis (isin, name, unit, period_end, value, note, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(isin, name, period_end) DO UPDATE SET value = excluded.value, unit = excluded.unit, note = excluded.note, "
        "updated_at = excluded.updated_at", (isin, name.strip(), unit, period_end, value, note, sqlite.utcnow()))
    if unit is not None:
        sqlite.execute("UPDATE custom_kpis SET unit = ? WHERE isin = ? AND name = ?", (unit, isin, name.strip()))


def delete_kpi(isin: str, name: str) -> None:
    sqlite.execute("DELETE FROM custom_kpis WHERE isin = ? AND name = ?", (isin, name))
