"""Macro, commodity and production trackers.

Three kinds of series:
* market: read on the fly from tables the app already loads (Brent and USD/INR from Yahoo Finance,
  gold and silver through the GOLDBEES and SILVERBEES ETFs on NSE);
* official: fetched from an official statistics API (IIP from MoSPI);
* imported: monthly or daily series I import from a CSV or Excel file (CPI, repo rate, G-sec yield,
  GST collections, vehicle registrations, cement or power data ...).

Each series can be linked to industries and stocks; the tracker shows how those stocks moved and how
their monthly returns have moved with the series (an association, never presented as a cause).
Nothing is estimated: a series with no source and no import simply is not shown.
"""
from __future__ import annotations

import io
import json
import math
import re
from datetime import date

import numpy as np
import pandas as pd

from ..db import duck

# id -> (name, category, unit, frequency, origin, source label, description, default links)
BUILTIN: dict[str, dict] = {
    "brent": {"name": "Brent crude", "category": "commodity", "unit": "USD per barrel", "frequency": "daily", "origin": "market",
              "source": "Yahoo Finance (BZ=F), delayed", "status": "reported", "ref": ("index", "Brent crude (USD)"),
              "description": "Front-month Brent crude futures. A cost for paints, tyres, airlines and chemicals; a price for oil producers.",
              "links": {"industries": ["Oil Gas & Consumable Fuels"],
                        "symbols": ["ASIANPAINT", "BERGEPAINT", "INDIGOPNTS", "KANSAINER", "PIDILITIND", "INDIGO", "APOLLOTYRE", "MRF"]}},
    "usdinr": {"name": "US dollar in rupees", "category": "macro", "unit": "INR per USD", "frequency": "daily", "origin": "market",
               "source": "Yahoo Finance (INR=X), delayed", "status": "reported", "ref": ("index", "USD/INR"),
               "description": "A weaker rupee lifts exporters' rupee revenue (IT services, pharma) and raises importers' costs.",
               "links": {"industries": ["Information Technology", "Healthcare"], "symbols": []}},
    "gold": {"name": "Gold (GOLDBEES ETF)", "category": "commodity", "unit": "Rs per unit", "frequency": "daily", "origin": "market",
             "source": "NSE bhavcopy, GOLDBEES", "status": "reported", "ref": ("symbol", "GOLDBEES"),
             "description": "Rupee gold price through the GOLDBEES exchange-traded fund (the unit split of Dec 2019 is a break, not a fall).",
             "links": {"industries": [], "symbols": ["TITAN", "KALYANKJIL", "SENCO", "RAJESHEXPO", "MUTHOOTFIN", "MANAPPURAM"]}},
    "silver": {"name": "Silver (SILVERBEES ETF)", "category": "commodity", "unit": "Rs per unit", "frequency": "daily", "origin": "market",
               "source": "NSE bhavcopy, SILVERBEES", "status": "reported", "ref": ("symbol", "SILVERBEES"),
               "description": "Rupee silver price through the SILVERBEES exchange-traded fund.",
               "links": {"industries": [], "symbols": ["HINDZINC", "VEDL"]}},
    "iip_general": {"name": "Index of Industrial Production", "category": "macro", "unit": "index (2022-23 = 100)", "frequency": "monthly",
                    "origin": "official", "source": "MoSPI official API", "status": "reported",
                    "description": "General index of industrial output, base 2022-23. Published about six weeks after the month.",
                    "links": {"industries": ["Capital Goods", "Metals & Mining", "Construction Materials", "Power"], "symbols": []}},
    "iip_growth": {"name": "IIP growth, year on year", "category": "macro", "unit": "%", "frequency": "monthly",
                   "origin": "official", "source": "MoSPI official API", "status": "reported",
                   "description": "Growth of the general IIP over the same month a year earlier, as published by MoSPI.",
                   "links": {"industries": ["Capital Goods", "Metals & Mining", "Construction Materials", "Power"], "symbols": []}},
}

# What can be imported, and why it is not automatic. Shown on the trackers page.
IMPORT_SUGGESTIONS = {
    "macro": [
        ("CPI inflation", "MoSPI's API serves the old 2012-base CPI only up to December 2025; the 2024-base series is not offered there yet."),
        ("Repo rate", "RBI publishes policy rates in press releases and its database, which has no simple public download the app can use."),
        ("10-year G-sec yield", "No free official daily file the app can reach; import RBI's or CCIL's series."),
        ("GST collections", "Published monthly as a press release by the Ministry of Finance."),
    ],
    "production": [
        ("Vahan vehicle registrations", "The Vahan dashboard has no public download for automated use."),
        ("Auto sales (monthly dispatches)", "Companies and SIAM publish these as press releases."),
        ("Cement and steel production (core sector)", "Office of the Economic Adviser releases; import the monthly table."),
        ("Power demand", "Grid-India publishes daily reports as PDFs and spreadsheets."),
    ],
    "commodity": [
        ("Steel, copper, aluminium, coal, natural gas prices", "No free official daily source the app can reach; import your own series."),
    ],
}

CATEGORIES = ("macro", "commodity", "production")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "series"


def ensure_builtin() -> None:
    cur = duck.cursor()
    now = duck.now()
    have = {r["id"] for r in duck.rows("SELECT id FROM tracker_series")}
    for sid, b in BUILTIN.items():
        if sid in have:
            continue
        cur.execute("INSERT INTO tracker_series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [sid, b["name"], b["category"], b["unit"], b["frequency"], b["origin"], b["source"], b["status"],
                     b["description"], json.dumps(b["links"]), now, now])


def _market_points(sid: str) -> pd.Series:
    kind, ref = BUILTIN[sid]["ref"]
    if kind == "index":
        rows = duck.rows("SELECT date, close FROM index_bars WHERE index_name = ? AND close IS NOT NULL ORDER BY date", [ref])
    else:
        # One row per day for the symbol across ISIN changes (unadjusted: the ETF's own price).
        rows = duck.rows("SELECT date, arg_max(close, isin) AS close FROM price_bars WHERE exchange = 'NSE' AND symbol = ? "
                         "GROUP BY date ORDER BY date", [ref])
    return pd.Series([r["close"] for r in rows], index=pd.to_datetime([r["date"] for r in rows]), dtype=float)


def points(sid: str) -> pd.Series:
    if sid in BUILTIN and BUILTIN[sid]["origin"] == "market":
        return _market_points(sid)
    rows = duck.rows("SELECT date, value FROM tracker_points WHERE series_id = ? AND value IS NOT NULL ORDER BY date", [sid])
    return pd.Series([r["value"] for r in rows], index=pd.to_datetime([r["date"] for r in rows]), dtype=float)


def _f(v) -> float | None:
    if v is None:
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def _summary(row: dict, s: pd.Series) -> dict:
    links = json.loads(row["links"] or "{}")
    out = {"id": row["id"], "name": row["name"], "category": row["category"], "unit": row["unit"], "frequency": row["frequency"],
           "origin": row["origin"], "source": row["source"], "status": row["status"], "description": row["description"],
           "links": {"industries": links.get("industries", []), "symbols": links.get("symbols", [])},
           "editable": row["origin"] == "imported", "points": int(len(s)),
           "label": {"market": "end-of-day" if "NSE" in (row["source"] or "") else "delayed", "official": "official statistics",
                     "imported": "imported"}.get(row["origin"], "imported")}
    if s.empty:
        out.update(latest=None, latest_date=None, change=None, change_label=None, first_date=None, spark=[])
        return out
    last = s.iloc[-1]
    if row["frequency"] == "monthly":
        prev = s.iloc[-2] if len(s) > 1 else None
        change_label = "vs previous month"
    else:
        month_ago = s[s.index <= s.index[-1] - pd.Timedelta(days=30)]
        prev = month_ago.iloc[-1] if not month_ago.empty else None
        change_label = "1 month"
    pct_unit = row["unit"] == "%"
    change = None
    if prev is not None and math.isfinite(prev):
        change = (last - prev) if pct_unit else ((last / prev - 1) * 100 if prev else None)
    tail = s.iloc[-90:] if row["frequency"] == "daily" else s.iloc[-36:]
    out.update(latest=_f(last), latest_date=s.index[-1].date().isoformat(), change=_f(change),
               change_label=f"{change_label} ({'points' if pct_unit else '%'})", first_date=s.index[0].date().isoformat(),
               spark=[_f(v) for v in tail.to_numpy()])
    return out


def list_series() -> dict:
    ensure_builtin()
    rows = duck.rows("SELECT * FROM tracker_series ORDER BY category, origin, name")
    series = [_summary(r, points(r["id"])) for r in rows]
    shown = [s for s in series if s["points"] or s["origin"] == "imported"]
    off = [{"id": s["id"], "name": s["name"], "category": s["category"], "source": s["source"],
            "reason": "No data loaded yet: it arrives with the evening update (or press Refresh in Market Pulse)."
            if s["origin"] == "official" else "Its source table has no rows yet."} for s in series if not s["points"] and s["origin"] != "imported"]
    return {"series": shown, "unavailable": off, "categories": list(CATEGORIES),
            "import_suggestions": {k: [{"name": n, "why": w} for n, w in v] for k, v in IMPORT_SUGGESTIONS.items()}}


def _linked_stocks(links: dict) -> list[dict]:
    syms = [s for s in links.get("symbols", []) if s]
    inds = [i for i in links.get("industries", []) if i]
    if not syms and not inds:
        return []
    clauses, params = [], []
    if syms:
        clauses.append(f"symbol IN ({', '.join('?' for _ in syms)})")
        params += syms
    if inds:
        clauses.append(f"nse_industry IN ({', '.join('?' for _ in inds)})")
        params += inds
    rows = duck.rows(
        f"SELECT isin, symbol, name, nse_industry AS industry, market_cap, price, change_pct, return_1m, return_3m, return_1y "
        f"FROM screener_snapshot WHERE instrument = 'equity' AND ({' OR '.join(clauses)}) ORDER BY market_cap DESC NULLS LAST LIMIT 60", params)
    picked = [r for r in rows if r["symbol"] in syms]
    by_ind: dict[str, int] = {}
    for r in rows:
        if r["symbol"] in syms:
            continue
        k = r["industry"] or ""
        if by_ind.get(k, 0) < 8:            # the largest few of each linked industry
            picked.append(r)
            by_ind[k] = by_ind.get(k, 0) + 1
    for r in picked:
        r["linked_by"] = "stock" if r["symbol"] in syms else f"industry: {r['industry']}"
    return picked


def _month_end(s: pd.Series) -> pd.Series:
    return s.resample("ME").last().dropna()


def _correlations(series: pd.Series, stocks: list[dict], frequency: str, unit: str) -> dict[str, dict]:
    """Correlation of monthly changes over the last 36 months (at least 12), stock vs series."""
    if series.empty or not stocks:
        return {}
    sm = _month_end(series).iloc[-37:]
    s_chg = sm.diff() if unit == "%" else sm.pct_change()
    isins = [r["isin"] for r in stocks]
    marks = ", ".join("?" for _ in isins)
    start = (sm.index[0] - pd.Timedelta(days=40)).date() if len(sm) else date(2020, 1, 1)
    bars = duck.rows(f"SELECT isin, date, close FROM price_bars_adj WHERE exchange = 'NSE' AND isin IN ({marks}) AND date >= ? ORDER BY date",
                     [*isins, start])
    frame = pd.DataFrame(bars)
    out: dict[str, dict] = {}
    if frame.empty:
        return out
    frame["date"] = pd.to_datetime(frame["date"])
    for isin, g in frame.groupby("isin"):
        px = _month_end(g.set_index("date")["close"]).pct_change()
        both = pd.concat({"s": s_chg, "p": px}, axis=1).dropna()
        both = both[np.isfinite(both).all(axis=1)]
        if len(both) >= 12 and both["s"].std() > 0 and both["p"].std() > 0:
            out[str(isin)] = {"r": float(both["s"].corr(both["p"])), "months": int(len(both))}
    return out


def detail(sid: str, years: int = 10) -> dict | None:
    ensure_builtin()
    row = duck.one("SELECT * FROM tracker_series WHERE id = ?", [sid])
    if not row:
        return None
    s = points(sid)
    summary = _summary(row, s)
    cut = s[s.index >= s.index[-1] - pd.DateOffset(years=years)] if not s.empty else s
    stocks = _linked_stocks(summary["links"])
    corr = _correlations(s, stocks, row["frequency"], row["unit"])
    for r in stocks:
        c = corr.get(r["isin"])
        r["correlation"] = c["r"] if c else None
        r["correlation_months"] = c["months"] if c else None
        for k in ("market_cap", "price", "change_pct", "return_1m", "return_3m", "return_1y"):
            r[k] = _f(r.get(k))
    revisions = duck.scalar("SELECT count(*) FROM market_revisions WHERE dataset = 'tracker_points' AND row_key LIKE ?", [f"{sid}|%"]) or 0
    return {**summary, "t": [d.date().isoformat() for d in cut.index], "v": [_f(v) for v in cut.to_numpy()], "stocks": stocks,
            "revisions": revisions,
            "correlation_note": "Correlation of monthly changes over up to the last 36 months (at least 12). It describes how the two "
                                "moved together, not why; one is not presented as the cause of the other."}


# ----------------------------------------------------------------------------- imports

def _parse_table(data: bytes, filename: str) -> pd.DataFrame:
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        df = pd.read_excel(io.BytesIO(data), dtype=object)
    else:
        text = data.decode("utf-8-sig", errors="replace")
        df = pd.read_csv(io.StringIO(text), dtype=str, sep=None, engine="python")
    df.columns = [str(c).strip() or f"Column {i + 1}" for i, c in enumerate(df.columns)]
    return df.dropna(how="all")


def _to_dates(col: pd.Series) -> pd.Series:
    parsed = pd.to_datetime(col, errors="coerce", dayfirst=True, format="mixed")
    return parsed


def _to_numbers(col: pd.Series) -> pd.Series:
    return pd.to_numeric(col.astype(str).str.replace(",", "", regex=False).str.replace("%", "", regex=False).str.strip(),
                         errors="coerce")


def import_preview(data: bytes, filename: str) -> dict:
    df = _parse_table(data, filename)
    if df.empty:
        raise ValueError("The file has no rows.")
    def share(col: pd.Series, conv) -> float:
        """Share of the non-blank cells that convert (a blank month is a gap, not a sign of a text column)."""
        filled = col[col.notna() & (col.astype(str).str.strip() != "")]
        return float(conv(filled).notna().mean()) if len(filled) else 0.0

    date_col = None
    for c in df.columns:
        if share(df[c], _to_dates) >= 0.8:
            date_col = c
            break
    numeric = [c for c in df.columns if c != date_col and share(df[c], _to_numbers) >= 0.8]
    sample = df.head(8).astype(str).where(df.head(8).notna(), "").to_dict("records")
    return {"columns": list(df.columns), "rows": int(len(df)), "date_column": date_col, "value_columns": numeric, "sample": sample,
            "note": None if date_col else "No column looks like dates. The first column must hold the date of each value."}


def parse_points(data: bytes, filename: str, date_column: str, value_column: str, monthly: bool) -> tuple[list[tuple[date, float]], int]:
    df = _parse_table(data, filename)
    if date_column not in df.columns or value_column not in df.columns:
        raise ValueError("Choose a date column and a value column from the file.")
    dates, values = _to_dates(df[date_column]), _to_numbers(df[value_column])
    ok = dates.notna() & values.notna() & np.isfinite(values)
    pts = []
    for d, v in zip(dates[ok], values[ok], strict=True):
        day = d.date()
        if monthly:          # a monthly value is dated at its month's last day
            day = (pd.Timestamp(day) + pd.offsets.MonthEnd(0)).date()
        pts.append((day, float(v)))
    dedup = dict(sorted(pts))
    return list(dedup.items()), int((~ok).sum())


def import_commit(data: bytes, filename: str, meta: dict) -> dict:
    from ..ingest.market import store_tracker_points

    name = (meta.get("name") or "").strip()
    if not name:
        raise ValueError("Give the series a name.")
    category = meta.get("category") if meta.get("category") in CATEGORIES else "macro"
    frequency = meta.get("frequency") if meta.get("frequency") in ("daily", "monthly", "quarterly", "irregular") else "monthly"
    pts, skipped = parse_points(data, filename, meta.get("date_column") or "", meta.get("value_column") or "", frequency == "monthly")
    if not pts:
        raise ValueError("No row had both a date and a number.")
    sid = meta.get("series_id") or f"imp_{_slug(name)}"
    if sid in BUILTIN:
        raise ValueError("Built-in series cannot be replaced by an import; give it another name.")
    links = {"industries": [i for i in (meta.get("industries") or []) if isinstance(i, str)][:10],
             "symbols": [s.strip().upper() for s in (meta.get("symbols") or []) if isinstance(s, str) and s.strip()][:20]}
    now = duck.now()
    cur = duck.cursor()
    cur.execute("INSERT INTO tracker_series VALUES (?, ?, ?, ?, ?, 'imported', ?, 'imported', ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
                "name = excluded.name, category = excluded.category, unit = excluded.unit, frequency = excluded.frequency, "
                "source = excluded.source, description = excluded.description, links = excluded.links, updated_at = excluded.updated_at",
                [sid, name, category, (meta.get("unit") or "").strip() or None, frequency, f"my file: {filename}"[:200],
                 (meta.get("description") or "").strip() or None, json.dumps(links), now, now])
    res = store_tracker_points(sid, pts, f"import:{filename}"[:120], "imported")
    return {"series_id": sid, "points": len(pts), "skipped_rows": skipped, **res}


def update_series(sid: str, body: dict) -> dict | None:
    row = duck.one("SELECT * FROM tracker_series WHERE id = ?", [sid])
    if not row:
        return None
    links = json.loads(row["links"] or "{}")
    if "industries" in body:
        links["industries"] = [i for i in body["industries"] if isinstance(i, str)][:10]
    if "symbols" in body:
        links["symbols"] = [s.strip().upper() for s in body["symbols"] if isinstance(s, str) and s.strip()][:20]
    sets, params = ["links = ?", "updated_at = ?"], [json.dumps(links), duck.now()]
    if row["origin"] == "imported":
        for k in ("name", "unit", "description"):
            if isinstance(body.get(k), str) and body[k].strip():
                sets.append(f"{k} = ?")
                params.append(body[k].strip())
    duck.cursor().execute(f"UPDATE tracker_series SET {', '.join(sets)} WHERE id = ?", [*params, sid])
    return detail(sid)


def delete_series(sid: str) -> bool:
    row = duck.one("SELECT origin FROM tracker_series WHERE id = ?", [sid])
    if not row or row["origin"] != "imported":
        return False
    cur = duck.cursor()
    cur.execute("DELETE FROM tracker_points WHERE series_id = ?", [sid])
    cur.execute("DELETE FROM tracker_series WHERE id = ?", [sid])
    return True


def industries() -> list[str]:
    return [r["industry"] for r in duck.rows("SELECT DISTINCT industry FROM index_members WHERE industry IS NOT NULL ORDER BY 1")]
