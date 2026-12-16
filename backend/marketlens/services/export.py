"""Excel/CSV exports. Every workbook carries a provenance sheet: what, from where, as of when."""
from __future__ import annotations

import csv
import io
from datetime import datetime

import xlsxwriter

from .. import config
from ..screener.fields import FIELDS
from . import company

DISCLAIMER = "For education and research only. Not investment advice."


def _formats(wb) -> dict:
    return {
        "title": wb.add_format({"bold": True, "font_size": 14}),
        "head": wb.add_format({"bold": True, "bg_color": "#E8EEF7", "border": 1, "align": "right"}),
        "head_left": wb.add_format({"bold": True, "bg_color": "#E8EEF7", "border": 1}),
        "num": wb.add_format({"num_format": "#,##0.00"}),
        "bold_num": wb.add_format({"num_format": "#,##0.00", "bold": True}),
        "pct": wb.add_format({"num_format": '0.0"%"'}),
        "int": wb.add_format({"num_format": "#,##0"}),
        "bold": wb.add_format({"bold": True}),
        "muted": wb.add_format({"font_color": "#666666", "italic": True}),
        "wrap": wb.add_format({"text_wrap": True, "valign": "top"}),
        "raw": wb.add_format({"num_format": "#,##0.00"}),
        "date": wb.add_format({"num_format": "mmm yyyy", "bold": True, "bg_color": "#E8EEF7", "border": 1, "align": "right"}),
    }


def _data_sheet(wb, fmt: dict, isin: str, basis: str | None) -> None:
    """The sheet "Data": raw figures in the fixed layout of `excel_template.DATA_SECTIONS`, so a workbook built
    on top of this export can be added as an Excel template and refilled for any company. Blank = not available."""
    from . import excel_template as xt

    try:
        cd = xt.company_data(isin, basis)
    except (xt.TemplateError, xt.NotFound):
        cd = None                                     # no statements yet: the layout is still written, with blanks
    ws = wb.add_worksheet("Data")
    ws.write(0, 0, xt.DATA_MARKER, fmt["title"])
    ws.write(0, 1, "Rs crore unless the label says otherwise. A blank cell means the figure is not available.", fmt["muted"])
    r = 1
    for block in xt.data_sheet_cells(cd):
        if block["kind"] == "meta":
            for label, _key, value in block["rows"]:
                ws.write(r, 0, label, fmt["bold"])
                if value is None:
                    ws.write_blank(r, 1, None, fmt["raw"])
                elif isinstance(value, str):
                    ws.write_string(r, 1, value)
                else:
                    ws.write_number(r, 1, value, fmt["raw"])
                r += 1
            r += 1
            continue
        ws.write(r, 0, block["title"], fmt["bold"])
        ws.write(r + 1, 0, "Report Date", fmt["head_left"])
        for j, d in enumerate(block["dates"]):
            if d is None:
                ws.write_blank(r + 1, j + 1, None, fmt["date"])
            else:
                ws.write_datetime(r + 1, j + 1, datetime(d.year, d.month, d.day), fmt["date"])
        r += 2
        for label, _key, values in block["rows"]:
            ws.write(r, 0, label)
            for j, v in enumerate(values):
                if v is None:
                    ws.write_blank(r, j + 1, None, fmt["raw"])
                else:
                    ws.write_number(r, j + 1, v, fmt["raw"])
            r += 1
        r += 1
    ws.set_column(0, 0, 42)
    ws.set_column(1, 15, 13)
    ws.freeze_panes(0, 1)


def company_workbook(isin: str, basis: str | None = None) -> tuple[bytes, str]:
    head = company.header(isin) or {}
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    fmt = _formats(wb)
    name = head.get("name") or isin
    symbol = head.get("nse_symbol") or head.get("bse_code") or isin
    notes: list[str] = []
    for view, sheet_prefix in (("annual", "Annual"), ("quarterly", "Quarterly")):
        fin = company.financials(isin, basis, view)
        if not fin.get("available"):
            continue
        notes += fin.get("notes", [])
        for st in fin["statements"]:
            ws = wb.add_worksheet(f"{sheet_prefix} {st['title']}"[:31])
            ws.write(0, 0, f"{name} ({symbol}): {st['title']}, {view}", fmt["title"])
            ws.write(1, 0, f"{'Consolidated' if fin['basis'] == 'C' else 'Standalone'} · {fin['unit']} · source: {fin['source']}", fmt["muted"])
            ws.write(3, 0, "Particulars", fmt["head_left"])
            for j, p in enumerate(fin["periods"]):
                ws.write(3, j + 1, p["label"], fmt["head"])
            for i, row in enumerate(st["rows"]):
                label = ("    " * row["indent"]) + row["label"]
                ws.write(4 + i, 0, label, fmt["bold"] if row["kind"] == "total" else None)
                for j, v in enumerate(row["values"]):
                    if v is None:
                        ws.write(4 + i, j + 1, "—")
                    else:
                        ws.write_number(4 + i, j + 1, v, fmt["pct"] if row["unit"] == "pct" else
                                        (fmt["bold_num"] if row["kind"] == "total" else fmt["num"]))
            ws.set_column(0, 0, 38)
            ws.set_column(1, len(fin["periods"]), 13)
            ws.freeze_panes(4, 1)
    rat = company.ratios_view(isin, basis)
    if rat.get("available"):
        ws = wb.add_worksheet("Ratios")
        ws.write(0, 0, f"{name} ({symbol}): ratios by year", fmt["title"])
        ws.write(2, 0, "Ratio", fmt["head_left"])
        ws.write(2, 1, "Formula", fmt["head_left"])
        periods = rat["history"]["periods"]
        for j, p in enumerate(periods):
            ws.write(2, j + 2, p["label"], fmt["head"])
        r = 3
        for row in rat["history"]["rows"] + rat["dupont"]["rows"]:
            ws.write(r, 0, row["name"])
            ws.write(r, 1, row["formula"], fmt["muted"])
            for j, v in enumerate(row["values"]):
                if v is None:
                    ws.write(r, j + 2, "—")
                else:
                    ws.write_number(r, j + 2, v, fmt["num"])
            r += 1
        ws.set_column(0, 0, 28)
        ws.set_column(1, 1, 60)
        ws.set_column(2, len(periods) + 1, 12)
        ws.freeze_panes(3, 1)
    _data_sheet(wb, fmt, isin, basis)
    ws = wb.add_worksheet("About this file")
    lines = [
        ("Company", name), ("ISIN", isin), ("NSE symbol", head.get("nse_symbol") or "—"), ("BSE code", head.get("bse_code") or "—"),
        ("Basis", {"C": "Consolidated", "S": "Standalone"}.get(head.get("basis") or "", "—")),
        ("Fundamentals source", head.get("fundamentals_source") or "—"),
        ("Fundamentals status", head.get("fundamentals_status") or "—"),
        ("Price as of", head.get("as_of_label") or "—"),
        ("Exported", datetime.now(config.IST).strftime("%d %b %Y %H:%M IST")),
        ("Units", "Rs crore unless stated; per-share figures in Rs; missing data shown as —"),
        ("Data sheet", "The sheet 'Data' holds the raw figures in a fixed layout (annual and quarterly profit and loss, "
                       "balance sheet, cash flow; blank = not available). Build your own sheets on formulas that point to "
                       "it, then add the workbook under Settings > Excel templates: later exports fill it for any company "
                       "and keep your formulas."),
        ("Note", DISCLAIMER),
    ] + [("Note", n) for n in dict.fromkeys(notes)]
    for i, (k, v) in enumerate(lines):
        ws.write(i, 0, k, fmt["bold"])
        ws.write(i, 1, v)
    ws.set_column(0, 0, 22)
    ws.set_column(1, 1, 100)
    wb.close()
    return buf.getvalue(), f"{symbol}_financials.xlsx"


def table_xlsx(title: str, columns: list[dict], rows: list[dict], about: list[tuple[str, str]]) -> bytes:
    """Generic table export. columns: [{key, name, unit}]."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    fmt = _formats(wb)
    ws = wb.add_worksheet("Results")
    for j, c in enumerate(columns):
        ws.write(0, j, c["name"], fmt["head"] if c.get("unit") != "text" else fmt["head_left"])
    for i, row in enumerate(rows, 1):
        for j, c in enumerate(columns):
            v = row.get(c["key"])
            if v is None:
                ws.write(i, j, "—")
            elif isinstance(v, int | float):
                ws.write_number(i, j, v, fmt["pct"] if c.get("unit") == "pct" else fmt["num"])
            else:
                ws.write(i, j, str(v))
    ws.set_column(0, 0, 14)
    ws.set_column(1, 1, 34)
    ws.set_column(2, max(2, len(columns) - 1), 14)
    ws.freeze_panes(1, 2)
    ws.autofilter(0, 0, max(1, len(rows)), max(0, len(columns) - 1))
    info = wb.add_worksheet("About this file")
    for i, (k, v) in enumerate([("Title", title), *about, ("Exported", datetime.now(config.IST).strftime("%d %b %Y %H:%M IST")),
                                ("Units", "Market cap, sales and profit in Rs crore; missing data shown as —"), ("Note", DISCLAIMER)]):
        info.write(i, 0, k, fmt["bold"])
        info.write(i, 1, v, fmt["wrap"])
    info.set_column(0, 0, 18)
    info.set_column(1, 1, 110)
    wb.close()
    return buf.getvalue()


def table_csv(columns: list[dict], rows: list[dict]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([c["name"] for c in columns])
    for row in rows:
        cells = []
        for c in columns:
            v = row.get(c["key"])
            cells.append("" if v is None else (round(v, 4) if isinstance(v, float) else v))   # blank = not available
        writer.writerow(cells)
    return out.getvalue().encode("utf-8-sig")


def screen_columns(keys: list[str], custom: list[str] | None = None) -> list[dict]:
    cols = [{"key": "symbol", "name": "Symbol", "unit": "text"}, {"key": "name", "name": "Name", "unit": "text"}]
    cols += [{"key": k, "name": FIELDS[k].name, "unit": FIELDS[k].unit} for k in keys if k in FIELDS and k not in ("symbol", "name")]
    cols += [{"key": f"custom:{n}", "name": n, "unit": "x"} for n in (custom or [])]
    cols += [{"key": "basis", "name": "Basis (C/S)", "unit": "text"}, {"key": "fund_source", "name": "Fundamentals source", "unit": "text"},
             {"key": "isin", "name": "ISIN", "unit": "text"}]
    return cols
