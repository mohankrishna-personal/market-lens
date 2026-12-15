"""Import financial statements from my own files (CSV / Excel).

Two layouts are understood:
* the "Data Sheet" of a company workbook exported from my own Screener.in account
  (read from the file I downloaded; the website itself is never accessed);
* any table with line items down the first column and periods across the top.

Import is two steps: `preview` shows what was detected and the proposed mapping of each
row label to a canonical line item, which I can correct; `commit` writes the rows with
status "imported", revision-logged like every other source.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
import re
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl
import pandas as pd

from .. import config
from ..calc.catalogue import LINE_ITEMS
from ..calc.periods import estimated_filing_date, fiscal_quarter, fiscal_year, months_between
from ..db import duck, sqlite
from . import store

SCALES = {"crore": 1.0, "lakh": 1 / 100.0, "million": 1 / 10.0, "thousand": 1 / 1e4, "rupees": 1 / 1e7}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

# Extra spellings seen in statements. Canonical labels from LINE_ITEMS are added automatically.
SYNONYMS: dict[str, list[str]] = {
    "revenue": ["sales", "net sales", "revenue", "revenue from operations", "total revenue", "income from operations",
                "total income from operations", "net sales/income from operations", "sales turnover"],
    "other_income": ["other income"],
    "total_expenses": ["expenses", "operating expenses", "total operating expenses", "total expenditure"],
    "raw_material_cost": ["raw material cost", "cost of materials consumed", "raw materials consumed", "material cost"],
    "change_in_inventory": ["change in inventory", "changes in inventories", "change in inventories"],
    "employee_cost": ["employee cost", "employee benefit expense", "employee benefits expense", "staff cost", "employee expenses"],
    "power_fuel_cost": ["power and fuel", "power & fuel", "power and fuel cost"],
    "other_mfg_cost": ["other mfr. exp", "other manufacturing expenses", "manufacturing expenses"],
    "selling_admin_cost": ["selling and admin", "selling and administration expenses", "selling & admin", "sg&a"],
    "other_expenses": ["other expenses", "miscellaneous expenses"],
    "operating_profit": ["operating profit", "pbdit excluding other income", "operating ebitda"],
    "ebitda": ["ebitda", "pbdit"],
    "depreciation": ["depreciation", "depreciation and amortisation", "depreciation and amortization",
                     "depreciation & amortisation", "depreciation and amortisation expense"],
    "interest": ["interest", "finance costs", "finance cost", "interest expense", "interest cost"],
    "exceptional_items": ["exceptional items", "exceptional item"],
    "pbt": ["profit before tax", "pbt", "profit before taxes"],
    "tax": ["tax", "tax expense", "total tax expense", "taxes", "provision for tax"],
    "pat": ["net profit", "profit after tax", "pat", "profit for the period", "profit for the year", "net income",
            "net profit after tax"],
    "eps_basic": ["eps", "basic eps", "eps in rs", "earnings per share", "eps (basic)"],
    "eps_diluted": ["diluted eps", "eps (diluted)"],
    "dividend_amount": ["dividend amount", "dividends", "dividend paid", "equity dividend"],
    "equity_capital": ["equity share capital", "share capital", "equity capital", "paid up equity share capital"],
    "reserves": ["reserves", "reserves and surplus", "other equity", "reserves & surplus"],
    "equity": ["shareholders funds", "total equity", "net worth", "shareholders' funds", "total shareholders funds"],
    "borrowings": ["borrowings", "total debt", "total borrowings", "debt"],
    "other_liabilities": ["other liabilities"],
    "payables": ["trade payables", "payables", "sundry creditors", "accounts payable"],
    "current_liabilities": ["current liabilities", "total current liabilities"],
    "total_liabilities": ["total liabilities", "total equity and liabilities", "total liabilities and equity"],
    "net_block": ["net block", "fixed assets", "net fixed assets", "property plant and equipment", "tangible assets"],
    "cwip": ["capital work in progress", "cwip"],
    "investments": ["investments", "total investments"],
    "other_assets": ["other assets"],
    "receivables": ["receivables", "trade receivables", "sundry debtors", "debtors", "accounts receivable"],
    "inventory": ["inventory", "inventories", "stock"],
    "cash": ["cash & bank", "cash and bank", "cash and cash equivalents", "cash and bank balances", "cash equivalents"],
    "current_assets": ["current assets", "total current assets"],
    "total_assets": ["total assets"],
    "shares_outstanding": ["no. of equity shares", "number of equity shares", "number of shares", "shares outstanding"],
    "face_value": ["face value"],
    "cfo": ["cash from operating activity", "cash from operations", "net cash from operating activities",
            "cash flow from operating activities", "operating cash flow"],
    "cfi": ["cash from investing activity", "net cash from investing activities", "cash flow from investing activities"],
    "cff": ["cash from financing activity", "net cash from financing activities", "cash flow from financing activities"],
    "net_cash_flow": ["net cash flow", "net increase in cash", "net change in cash"],
    "capex": ["capex", "capital expenditure", "purchase of fixed assets", "fixed assets purchased"],
    "interest_earned": ["interest earned", "interest income"],
    "interest_expended": ["interest expended"],
    "nii": ["net interest income", "nii"],
    "provisions": ["provisions and contingencies", "provisions"],
    "gnpa": ["gross npa"], "nnpa": ["net npa"], "gnpa_pct": ["gross npa %", "gross npa (%)"], "nnpa_pct": ["net npa %", "net npa (%)"],
    "deposits": ["deposits"], "advances": ["advances", "loans and advances"],
}


def _norm(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%&./ ]+", " ", str(label).lower())).strip(" :.")


def _alias_table() -> dict[str, str]:
    table: dict[str, str] = {}
    for key, (label, _, _) in LINE_ITEMS.items():
        table.setdefault(_norm(label), key)
    for key, names in SYNONYMS.items():
        for n in names:
            table.setdefault(_norm(n), key)
    return table


ALIASES = _alias_table()


def suggest_item(label: str, saved: dict[str, str | None] | None = None) -> tuple[str | None, float]:
    """Best canonical line item for a row label, with a 0-1 confidence."""
    n = _norm(label)
    if saved and label in saved:
        return saved[label], 1.0
    if n in ALIASES:
        return ALIASES[n], 1.0
    close = difflib.get_close_matches(n, list(ALIASES), n=1, cutoff=0.86)
    if close:
        return ALIASES[close[0]], round(difflib.SequenceMatcher(None, n, close[0]).ratio(), 2)
    return None, 0.0


# ----------------------------------------------------------------------------- period labels

def month_end(year: int, month: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def parse_period(cell) -> tuple[date | None, str | None]:
    """A header cell -> (period end, 'A'/'Q' hint or None)."""
    if isinstance(cell, datetime):
        return cell.date(), None
    if isinstance(cell, date):
        return cell, None
    if cell is None:
        return None, None
    s = str(cell).strip()
    if not s:
        return None, None
    low = s.lower()
    m = re.fullmatch(r"q([1-4])\s*-?\s*fy\s*'?(\d{2}|\d{4})", low)
    if m:
        q, fy = int(m.group(1)), int(m.group(2))
        fy = fy + 2000 if fy < 100 else fy
        month = [6, 9, 12, 3][q - 1]
        return month_end(fy - 1 if month != 3 else fy, month), "Q"
    m = re.fullmatch(r"fy\s*'?(\d{2}|\d{4})", low)
    if m:
        fy = int(m.group(1))
        return date(fy + 2000 if fy < 100 else fy, 3, 31), "A"
    m = re.fullmatch(r"fy\s*(\d{4})\s*[-/]\s*(\d{2,4})", low)
    if m:
        end = int(m.group(2))
        end = (int(m.group(1)) // 100) * 100 + end if end < 100 else end
        return date(end, 3, 31), "A"
    m = re.fullmatch(r"([a-z]{3})[a-z]*[\s\-/']+(\d{2}|\d{4})", low)
    if m and m.group(1) in MONTHS:
        y = int(m.group(2))
        return month_end(y + 2000 if y < 100 else y, MONTHS[m.group(1)]), None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%Y-%m-%d %H:%M:%S", "%d-%b-%y"):
        try:
            return datetime.strptime(s, fmt).date(), None
        except ValueError:
            continue
    return None, None


def infer_period_type(dates: list[date], hints: list[str | None]) -> str:
    if any(h == "Q" for h in hints):
        return "Q"
    ordered = sorted(d for d in dates if d)
    gaps = [months_between(a, b) for a, b in zip(ordered, ordered[1:], strict=False)]
    if gaps and sum(1 for g in gaps if g == 3) >= max(1, len(gaps) // 2):
        return "Q"
    return "A"


# ----------------------------------------------------------------------------- reading files

def _to_number(cell) -> float | None | str:
    """float, None for blank, or the original text when it is not a number."""
    if cell is None:
        return None
    if isinstance(cell, bool):
        return str(cell)
    if isinstance(cell, int | float):
        return None if cell != cell else float(cell)
    s = str(cell).strip()
    if s in ("", "-", "—", "NA", "N/A", "nan", "NaN"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    cleaned = s.strip("()").replace(",", "").replace("%", "").replace("₹", "").strip()
    try:
        v = float(cleaned)
    except ValueError:
        return s
    return -v if neg else v


def _rows_from_file(data: bytes, filename: str) -> dict[str, list[list]]:
    """{sheet name: rows}. CSV files become one sheet called 'csv'."""
    lower = filename.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        out = {}
        for ws in wb.worksheets:
            rows = []
            for row in ws.iter_rows(values_only=True, max_row=600, max_col=40):
                rows.append(list(row))
            out[ws.title] = rows
        return out
    if lower.endswith(".xls"):
        raise ValueError("Old .xls files are not supported. Save the file as .xlsx or .csv and import again.")
    text = data.decode("utf-8-sig", errors="replace")
    dialect_rows = list(csv.reader(io.StringIO(text)))
    return {"csv": [[c if c != "" else None for c in r] for r in dialect_rows]}


SCREENER_SECTIONS = {
    "profit & loss": ("pl", "A", "Profit and loss (annual)"),
    "quarters": ("pl", "Q", "Quarterly results"),
    "balance sheet": ("bs", "A", "Balance sheet (annual)"),
    "cash flow:": ("cf", "A", "Cash flow (annual)"),
    "cash flow": ("cf", "A", "Cash flow (annual)"),
}


def _parse_screener(rows: list[list]) -> dict:
    """Read the 'Data Sheet' layout: section markers in column A, a 'Report Date' row, then items."""
    company = None
    meta: dict[str, float | None] = {}
    sections: list[dict] = []
    current: dict | None = None
    for row in rows:
        if not row or row[0] is None:
            continue
        label = str(row[0]).strip()
        low = label.lower()
        if low == "company name" and len(row) > 1:
            company = str(row[1]).strip() if row[1] else None
            continue
        if low in ("number of shares", "face value", "current price", "market capitalization") and len(row) > 1:
            v = _to_number(row[1])
            meta[low] = v if isinstance(v, float) else None
            continue
        if low in SCREENER_SECTIONS:
            stmt, ptype, title = SCREENER_SECTIONS[low]
            current = {"statement": stmt, "period_type": ptype, "title": title, "periods": [], "rows": [], "totals_seen": 0}
            sections.append(current)
            continue
        if low in ("price:", "derived:", "meta"):
            current = None
            continue
        if current is None:
            continue
        if low == "report date":
            parsed = [parse_period(c)[0] for c in row[1:]]
            current["columns"] = [i for i, d in enumerate(parsed) if d is not None]
            current["periods"] = [d for d in parsed if d is not None]
            continue
        if not current.get("periods"):
            continue
        values = [_to_number(row[1 + i]) if 1 + i < len(row) else None for i in current["columns"]]
        if current["statement"] == "bs" and low == "total":
            current["totals_seen"] += 1
            label = "Total liabilities" if current["totals_seen"] == 1 else "Total assets"
        current["rows"].append({"label": label, "values": values})
    return {"company": company, "meta": meta, "sections": [s for s in sections if s["periods"] and s["rows"]]}


def _parse_table(rows: list[list], sheet: str) -> dict | None:
    """Generic layout: find the header row holding period labels, items below it."""
    for r_idx, row in enumerate(rows[:40]):
        parsed = [parse_period(c) for c in row[1:]]
        cols = [i for i, (d, _) in enumerate(parsed) if d is not None]
        if len(cols) >= 2:
            dates = [parsed[i][0] for i in cols]
            hints = [parsed[i][1] for i in cols]
            ptype = infer_period_type(dates, hints)  # type: ignore[arg-type]
            items = []
            for body in rows[r_idx + 1:]:
                if not body or body[0] is None or str(body[0]).strip() == "":
                    continue
                values = [_to_number(body[1 + i]) if 1 + i < len(body) else None for i in cols]
                if all(v is None for v in values):
                    continue
                items.append({"label": str(body[0]).strip(), "values": values})
            if items:
                return {"statement": "mixed", "period_type": ptype, "title": f"Sheet '{sheet}'", "periods": dates,
                        "rows": items}
    return None


def parse_file(data: bytes, filename: str) -> dict:
    sheets = _rows_from_file(data, filename)
    data_sheet = next((n for n in sheets if n.strip().lower() == "data sheet"), None)
    if data_sheet:
        parsed = _parse_screener(sheets[data_sheet])
        if parsed["sections"]:
            return {"kind": "screener_export", **parsed}
    sections = []
    for name, rows in sheets.items():
        sec = _parse_table(rows, name)
        if sec:
            sections.append(sec)
    if not sections:
        raise ValueError("No table with period columns (for example 'Mar 2024' or '2024-03-31' across the top and "
                         "line items down the first column) was found in this file.")
    return {"kind": "table", "company": None, "meta": {}, "sections": sections}


# ----------------------------------------------------------------------------- preview + commit

def _imports_dir() -> Path:
    d = config.data_dir() / "cache" / "imports"
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*"):
        if time.time() - old.stat().st_mtime > 86400:
            old.unlink(missing_ok=True)
    return d


def _clean_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    n = re.sub(r"\b(limited|ltd|the|india|company|co|corporation|corp|industries|inds)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def match_company(name: str | None, filename: str = "") -> list[dict]:
    rows = duck.rows("SELECT isin, nse_symbol, bse_code, name, financial_kind FROM securities WHERE name IS NOT NULL")
    target = _clean_name(name or "")
    stem = re.sub(r"[^a-z0-9]+", " ", Path(filename).stem.lower()).split()
    scored = []
    for r in rows:
        score = difflib.SequenceMatcher(None, target, _clean_name(r["name"])).ratio() if target else 0.0
        if r["nse_symbol"] and r["nse_symbol"].lower() in stem:
            score = max(score, 0.9)
        if score >= 0.6:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [{"isin": r["isin"], "symbol": r["nse_symbol"] or r["bse_code"], "name": r["name"], "score": round(s, 2),
             "financial_kind": r["financial_kind"]} for s, r in scored[:5]]


def _signature(parsed: dict) -> str:
    labels = sorted({_norm(r["label"]) for s in parsed["sections"] for r in s["rows"]})
    return hashlib.sha256("|".join(labels).encode()).hexdigest()[:24]


def _saved_mapping(signature: str) -> dict:
    row = sqlite.query("SELECT mapping FROM import_mappings WHERE signature = ?", (signature,))
    return json.loads(row[0]["mapping"]) if row else {}


def preview(data: bytes, filename: str) -> dict:
    parsed = parse_file(data, filename)
    token = uuid.uuid4().hex
    suffix = Path(filename).suffix.lower() or ".csv"
    (_imports_dir() / f"{token}{suffix}").write_bytes(data)
    (_imports_dir() / f"{token}.name").write_text(filename)
    signature = _signature(parsed)
    saved = _saved_mapping(signature)
    sections = []
    warnings: list[str] = []
    for idx, sec in enumerate(parsed["sections"]):
        rows = []
        for r in sec["rows"]:
            item, conf = suggest_item(r["label"], saved.get(str(idx)))
            bad = [v for v in r["values"] if isinstance(v, str)]
            numeric = [v for v in r["values"] if isinstance(v, float)]
            rows.append({"label": r["label"], "item": item, "confidence": conf,
                         "sample": [v if isinstance(v, float) else None for v in r["values"][-4:]],
                         "non_numeric": len(bad), "filled": len(numeric)})
        sections.append({"index": idx, "title": sec["title"], "statement": sec["statement"],
                         "period_type": sec["period_type"], "periods": [d.isoformat() for d in sec["periods"]],
                         "rows": rows})
    if parsed["kind"] == "screener_export":
        warnings.append("This workbook does not say whether its figures are consolidated or standalone. "
                        "Choose the one that matches the page you exported from.")
    return {
        "token": token, "filename": filename, "kind": parsed["kind"], "company_name": parsed.get("company"),
        "matches": match_company(parsed.get("company"), filename), "basis_default": "C",
        "unit_default": "crore", "units": list(SCALES), "sections": sections, "warnings": warnings,
        "line_items": [{"key": k, "label": v[0], "statement": v[1]} for k, v in LINE_ITEMS.items()],
        "signature": signature,
    }


def build_facts(parsed: dict, isin: str, basis: str, unit: str, filename: str, financial_kind: str | None,
                overrides: dict | None = None, period_types: dict | None = None, saved: dict | None = None
                ) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Parsed file -> (facts frame, rejected rows, mapping actually used)."""
    scale = SCALES.get(unit, 1.0)
    source = "import:screener" if parsed["kind"] == "screener_export" else "import:file"
    overrides = overrides or {}
    period_types = period_types or {}
    facts: list[dict] = []
    rejected: list[dict] = []
    used: dict[str, dict[str, str | None]] = {}
    lender = financial_kind in ("bank", "nbfc")
    for idx, sec in enumerate(parsed["sections"]):
        ptype = period_types.get(str(idx), sec["period_type"])
        sec_over = overrides.get(str(idx), {})
        used[str(idx)] = {}
        for r in sec["rows"]:
            label = r["label"]
            if label in sec_over:
                item = sec_over[label] or None
            else:
                item = suggest_item(label, (saved or {}).get(str(idx)))[0]
            used[str(idx)][label] = item
            if not item or item not in LINE_ITEMS:
                continue
            unit_kind = LINE_ITEMS[item][2]
            targets = [item]
            if lender and sec["statement"] == "pl" and parsed["kind"] == "screener_export":
                # In a lender's export "Sales" is interest earned and "Interest" is interest expended.
                targets += {"revenue": ["interest_earned"], "interest": ["interest_expended"]}.get(item, [])
            for period_end, raw in zip(sec["periods"], r["values"], strict=False):
                if raw is None:
                    continue
                if isinstance(raw, str):
                    rejected.append({"label": label, "period_end": period_end.isoformat(), "value": raw,
                                     "reason": "value is not a number"})
                    continue
                value = raw * scale if unit_kind == "INR_CR" else raw
                if item == "change_in_inventory" and parsed["kind"] == "screener_export":
                    value = -value          # the export shows an inventory build-up as positive; as an expense it is negative
                if item == "capex":
                    value = abs(value)
                for target in targets:
                    facts.append({
                        "isin": isin, "basis": basis, "period_type": ptype, "period_end": period_end, "line_item": target,
                        "value": value, "unit": unit_kind, "months": 12 if ptype == "A" else 3, "source": source,
                        "source_ref": filename, "filed_at": estimated_filing_date(ptype, period_end),
                        "filed_at_basis": "estimated_lag", "status": "imported",
                        "fiscal_year": fiscal_year(period_end),
                        "fiscal_quarter": fiscal_quarter(period_end) if ptype == "Q" else None,
                    })
    return pd.DataFrame(facts), pd.DataFrame(rejected), used


def commit(token: str, isin: str, basis: str, unit: str = "crore", overrides: dict | None = None,
           period_types: dict | None = None) -> dict:
    if basis not in ("C", "S"):
        raise ValueError("Choose consolidated (C) or standalone (S).")
    if unit not in SCALES:
        raise ValueError(f"Unknown unit '{unit}'.")
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("This import session has expired. Choose the file again.")
    files = [f for f in _imports_dir().glob(f"{token}.*") if f.suffix != ".name"]
    if not files:
        raise ValueError("This import session has expired. Choose the file again.")
    sec = duck.one("SELECT isin, name, financial_kind FROM securities WHERE isin = ?", [isin])
    if sec is None:
        raise ValueError("Unknown company (ISIN not in the security master).")
    path = files[0]
    data = path.read_bytes()
    meta_file = path.with_suffix(".name")
    filename = meta_file.read_text() if meta_file.exists() else path.name
    parsed = parse_file(data, "x" + path.suffix)
    signature = _signature(parsed)
    facts, rejected, used = build_facts(parsed, isin, basis, unit, filename, sec["financial_kind"], overrides,
                                        period_types, _saved_mapping(signature))
    result = store.upsert_facts(facts)
    quarantined = store.quarantine_rows("fundamentals_import", "import", filename, rejected, ["label", "period_end"])
    sqlite.execute(
        "INSERT INTO import_mappings(signature, mapping, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(signature) DO UPDATE SET mapping = excluded.mapping, updated_at = excluded.updated_at",
        (signature, json.dumps(used), sqlite.utcnow()))
    store.mark_file("import", f"{isin}:{basis}:{filename}", "loaded", len(facts))
    periods = sorted({d for d in facts["period_end"]}) if not facts.empty else []
    return {
        "company": sec["name"], "isin": isin, "basis": basis, "facts": len(facts), **result.as_dict(),
        "quarantined": quarantined, "periods": len(periods),
        "first_period": periods[0].isoformat() if periods else None,
        "last_period": periods[-1].isoformat() if periods else None,
        "unmapped": sorted({label for sec_map in used.values() for label, item in sec_map.items() if not item}),
    }
