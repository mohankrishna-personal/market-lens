"""Excel template sync: my own formatted workbook, refilled with any company's figures.

A template is an .xlsx/.xlsm workbook with one **data sheet**: raw figures in labelled rows under a row of
period dates. My other sheets point at it with formulas. An export fills only that sheet:

* sections are found by their header row (first cell "Report Date", or two or more date/period cells);
* each row under a header is matched by its first label to a line item (the import mapping in reverse),
  and I can correct any match; rows that are not recognised are left exactly as they are;
* a section with N period columns receives the latest N periods, oldest to newest, right-aligned;
* a figure we do not have is left blank, never 0; a cell that holds a formula is never written to.

The workbook is never re-saved through a spreadsheet library (that would drop charts, images and macros).
The file is edited as a zip: only the data sheet's cells, `fullCalcOnLoad` in `xl/workbook.xml`, the stale
cached results of formula cells, and one added sheet "Market Lens info" (provenance) change. Every other
part is copied through byte for byte. Macros are never run and formulas are never evaluated here.

The standard export carries a sheet "Data" in the fixed layout of `DATA_SECTIONS`, so it can be used as a
starting template.
"""
from __future__ import annotations

import bisect
import hashlib
import io
import json
import math
import posixpath
import re
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import openpyxl

from .. import config
from ..calc import ratios
from ..calc.catalogue import LINE_ITEMS
from ..calc.periods import fiscal_quarter, fiscal_year
from ..db import duck, sqlite
from ..ingest.fundamentals_import import (
    SCREENER_SECTIONS,
    _norm,
    infer_period_type,
    parse_period,
    suggest_item,
)
from . import fundamentals as F

MAX_UPLOAD = 25 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_UNPACKED = 200 * 1024 * 1024
MAX_STORED_TOTAL = 100 * 1024 * 1024
MAX_TEMPLATES = 30
MAX_ROWS = 5000
MAX_COLS = 200
STORED_RE = re.compile(r"^[0-9a-f]{32}\.(xlsx|xlsm)$")
INFO_SHEET = "Market Lens info"
DATA_SHEET_NAMES = ("data sheet", "data", "ml data")
DATA_MARKER = "Market Lens data sheet"
HEADER_LABELS = {"report date", "period end", "period ending", "period ended", "year ending", "year ended", "date"}
MEDIA = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12"}

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
SHEET_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
SHEET_REL = NS_REL + "/worksheet"


class TemplateError(ValueError):
    """Something about the file or the request that I can fix; the message is shown as is."""


class NotFound(LookupError):
    pass


# ----------------------------------------------------------------------------- what a row can receive

SPECIALS = {
    "special:price": "Share price at period end (Rs, adjusted for splits and bonuses)",
    "special:adjusted_shares": "Adjusted equity shares (crore)",
}
META = {
    "meta:company_name": "Company name",
    "meta:isin": "ISIN",
    "meta:symbol": "NSE symbol (BSE code when not on NSE)",
    "meta:basis": "Consolidated or standalone",
    "meta:price": "Current price (Rs)",
    "meta:market_cap": "Market capitalisation (Rs crore)",
    "meta:shares": "Number of shares (crore)",
    "meta:face_value": "Face value (Rs)",
}
CLEAR = "clear"
_META_ALIASES = {
    "meta:company_name": ["company name", "name of the company", "name of company", "company"],
    "meta:isin": ["isin"],
    "meta:symbol": ["nse symbol", "symbol", "ticker", "nse code"],
    "meta:basis": ["basis", "consolidated or standalone"],
    "meta:price": ["current price", "cmp", "current market price", "share price", "price"],
    "meta:market_cap": ["market capitalization", "market capitalisation", "market cap", "mcap"],
    "meta:shares": ["number of shares", "no. of shares", "no of shares", "shares outstanding"],
    "meta:face_value": ["face value"],
}
META_LABELS = {_norm(n): key for key, names in _META_ALIASES.items() for n in names}
# Labels that only make sense as one cell, wherever they sit in the sheet.
META_ONLY = {n for n, key in META_LABELS.items() if key in ("meta:company_name", "meta:isin", "meta:symbol", "meta:basis",
                                                             "meta:market_cap") or n in ("current price", "cmp", "current market price")}
# Row labels the import mapping does not know (it has nothing to import them into).
ROW_ALIASES = {_norm(n): key for key, names in {
    "special:price": ["price", "share price", "share price at period end", "year end price", "closing price"],
    "special:adjusted_shares": ["adjusted equity shares in cr", "adjusted equity shares", "adjusted equity shares crore",
                                "adjusted equity shares (crore)", "adjusted number of shares in cr"],
    "operating_expenses": ["operating expenses (banks)"],
}.items() for n in names}

# The fixed layout of the "Data" sheet in the standard export: (title, period type, columns, statement or None).
DATA_SECTIONS: list[tuple[str, str, int, str | None]] = [
    ("Annual profit and loss", "A", 15, "pl"),
    ("Quarterly profit and loss", "Q", 13, "pl"),
    ("Balance sheet (annual)", "A", 15, "bs"),
    ("Cash flow (annual)", "A", 15, "cf"),
    ("Share price and share count (annual)", "A", 15, None),
]
DATA_META = ["meta:company_name", "meta:isin", "meta:symbol", "meta:basis", "meta:price", "meta:market_cap", "meta:shares",
             "meta:face_value"]
DATA_META_LABELS = {"meta:company_name": "Company name", "meta:isin": "ISIN", "meta:symbol": "NSE symbol", "meta:basis": "Basis",
                    "meta:price": "Current price", "meta:market_cap": "Market capitalisation", "meta:shares": "Number of shares",
                    "meta:face_value": "Face value"}
DATA_LABELS = {"operating_expenses": "Operating expenses (banks)", "special:price": "Share price at period end",
               "special:adjusted_shares": "Adjusted equity shares in Cr"}


def data_label(target: str) -> str:
    return DATA_LABELS.get(target) or LINE_ITEMS[target][0]


def data_rows(statement: str | None) -> list[str]:
    """The rows of one section of the "Data" sheet, in order."""
    if statement is None:
        return list(SPECIALS)
    return [k for k, v in LINE_ITEMS.items() if v[1] == statement]


def target_label(target: str | None) -> str | None:
    if target is None:
        return None
    if target == CLEAR:
        return "Clear this row"
    if target in LINE_ITEMS:
        return LINE_ITEMS[target][0]
    return SPECIALS.get(target) or META.get(target) or target


def targets() -> list[dict]:
    """Everything a row can be pointed at, for the correction picker."""
    groups = {"pl": "Profit and loss", "bs": "Balance sheet", "cf": "Cash flow"}
    out = [{"key": k, "label": v[0] + (" (banks)" if k == "operating_expenses" else ""), "group": groups[v[1]],
            "unit": v[2]} for k, v in LINE_ITEMS.items()]
    out += [{"key": k, "label": v, "group": "Price and shares", "unit": "INR" if k == "special:price" else "CR"}
            for k, v in SPECIALS.items()]
    out += [{"key": k, "label": v, "group": "Company details (one cell)", "unit": "text"} for k, v in META.items()]
    out.append({"key": CLEAR, "label": "Clear this row on every export", "group": "Other", "unit": "text"})
    return out


def _valid_target(target: str | None) -> bool:
    return target is None or target == CLEAR or target in LINE_ITEMS or target in SPECIALS or target in META


# ----------------------------------------------------------------------------- reading the package safely

@dataclass
class Package:
    infos: list[zipfile.ZipInfo]
    parts: dict[str, bytes]


def _unsafe_name(name: str) -> bool:
    if not name or "\x00" in name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return True
    return any(seg == ".." for seg in name.split("/"))


def read_package(data: bytes) -> Package:
    """Open an uploaded workbook as a zip, refusing anything that is not a plain, sane workbook."""
    if len(data) > MAX_UPLOAD:
        raise TemplateError("This file is larger than 25 MB. A template should hold your layout, not years of raw data.")
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise TemplateError("This is an old .xls file or a password-protected workbook. Save it as .xlsx without a "
                            "password and upload it again.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError, EOFError) as exc:
        raise TemplateError("This is not an Excel workbook (.xlsx or .xlsm): the file could not be opened.") from exc
    if len(infos) > MAX_ENTRIES:
        raise TemplateError("This file holds far more parts than a workbook should. It was refused.")
    if sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise TemplateError("This file unpacks to more than 200 MB, which no template should. It was refused.")
    seen: set[str] = set()
    for i in infos:
        if _unsafe_name(i.filename):
            raise TemplateError("This file contains an entry that points outside the workbook. It was refused.")
        if i.filename.lower() in seen:
            raise TemplateError("This file contains the same part twice, which a real workbook never does. It was refused.")
        seen.add(i.filename.lower())
        if i.flag_bits & 0x1:
            raise TemplateError("This workbook is password-protected. Remove the password and upload it again.")
    parts: dict[str, bytes] = {}
    total = 0
    for i in infos:
        try:
            body = z.read(i)
        except (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError, OSError, ValueError) as exc:
            raise TemplateError("This workbook is damaged: part of it could not be read.") from exc
        total += len(body)
        if total > MAX_UNPACKED:
            raise TemplateError("This file unpacks to more than 200 MB, which no template should. It was refused.")
        low = i.filename.lower()
        if low.endswith((".xml", ".rels", ".vml")) and (b"<!DOCTYPE" in body or b"<!ENTITY" in body):
            raise TemplateError("This workbook contains XML that no spreadsheet program writes. It was refused.")
        parts[i.filename] = body
    if "[Content_Types].xml" not in parts:
        raise TemplateError("This is not an Excel workbook (.xlsx or .xlsm): its list of contents is missing.")
    return Package(infos, parts)


def _xml(body: bytes, what: str) -> ET.Element:
    try:
        return ET.fromstring(body)
    except ET.ParseError as exc:
        raise TemplateError(f"This workbook is damaged: {what} could not be read.") from exc


def _text(body: bytes, what: str) -> str:
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateError(f"This workbook stores {what} in a way Market Lens cannot edit safely. Open it in Excel, "
                            "save it again and upload that copy.") from exc


def _rels_path(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def _resolve(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), target))


@dataclass
class Structure:
    workbook_part: str
    rels_part: str
    sheets: list[dict]            # {name, sheet_id, rid, part, kind}
    date1904: bool

    def worksheet(self, name: str) -> dict | None:
        return next((s for s in self.sheets if s["kind"] == "worksheet" and s["name"] == name), None)

    def worksheets(self) -> list[dict]:
        return [s for s in self.sheets if s["kind"] == "worksheet" and s["part"]]


def structure(pkg: Package) -> Structure:
    wb_part = "xl/workbook.xml"
    root_rels = pkg.parts.get("_rels/.rels")
    if root_rels is not None:
        for rel in _xml(root_rels, "its list of contents"):
            if rel.get("Type", "").endswith("/officeDocument") and rel.get("Target"):
                wb_part = _resolve("", rel.get("Target", ""))
    if wb_part not in pkg.parts:
        raise TemplateError("This is not an Excel workbook (.xlsx or .xlsm): the workbook part is missing.")
    rels_part = _rels_path(wb_part)
    if rels_part not in pkg.parts:
        raise TemplateError("This workbook is damaged: its list of sheets is missing.")
    rels = {r.get("Id"): r for r in _xml(pkg.parts[rels_part], "its list of sheets")}
    root = _xml(pkg.parts[wb_part], "the workbook part")
    if root.tag != f"{{{NS_MAIN}}}workbook":
        raise TemplateError("This workbook uses a file format Market Lens cannot fill (for example 'Strict Open XML'). "
                            "Save it as a normal Excel workbook (.xlsx) and upload that copy.")
    pr = root.find(f"{{{NS_MAIN}}}workbookPr")
    date1904 = pr is not None and pr.get("date1904", "0").lower() in ("1", "true")
    sheets = []
    holder = root.find(f"{{{NS_MAIN}}}sheets")
    for el in list(holder) if holder is not None else []:
        rid = el.get(f"{{{NS_REL}}}id")
        link = rels.get(rid)
        kind, part = "other", None
        if link is not None and link.get("TargetMode") != "External":
            part = _resolve(wb_part, link.get("Target", ""))
            kind = "worksheet" if link.get("Type", "").endswith("/worksheet") else "other"
            if part not in pkg.parts:
                part = None
        sheets.append({"name": el.get("name") or "", "sheet_id": el.get("sheetId") or "0", "rid": rid, "part": part, "kind": kind})
    if not any(s["kind"] == "worksheet" and s["part"] for s in sheets):
        raise TemplateError("This workbook has no worksheets.")
    return Structure(wb_part, rels_part, sheets, date1904)


# ----------------------------------------------------------------------------- the sheet tokenizer

_ROW_RE = re.compile(r"<row(?=[\s/>])([^>]*?)(/>|>(.*?)</row>)", re.S)
_CELL_RE = re.compile(r"<c(?=[\s/>])([^>]*?)(/>|>(.*?)</c>)", re.S)
_ATTR_RE = re.compile(r"""([\w:.\-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_F_RE = re.compile(r"<f(?=[\s/>])([^>]*?)(/>|>)")
_V_RE = re.compile(r"<v(?=[\s/>])[^>]*?(?:/>|>.*?</v>)", re.S)
_DROP_VALUE_ATTRS = re.compile(r"""\s+(?:t|vm|cm)\s*=\s*(?:"[^"]*"|'[^']*')""")
_DROP_T = re.compile(r"""\s+t\s*=\s*(?:"[^"]*"|'[^']*')""")
_DROP_SPANS = re.compile(r"""\s+spans\s*=\s*(?:"[^"]*"|'[^']*')""")
_REF_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _attrs(text: str) -> dict[str, str]:
    return {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) for m in _ATTR_RE.finditer(text)}


def col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def col_letter(n: int) -> str:
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def cell_ref(row: int, col: int) -> str:
    return f"{col_letter(col)}{row}"


def _parse_ref(ref: str) -> tuple[int, int] | None:
    m = _REF_RE.match(ref.strip())
    return (int(m.group(2)), col_index(m.group(1))) if m else None


def _parse_range(ref: str) -> tuple[int, int, int, int] | None:
    a, _, b = ref.partition(":")
    first, last = _parse_ref(a), _parse_ref(b or a)
    if not first or not last:
        return None
    return min(first[0], last[0]), min(first[1], last[1]), max(first[0], last[0]), max(first[1], last[1])


def _sheet_data_span(text: str) -> tuple[int, int, bool]:
    """(start, end, is_empty_element) of the rows inside <sheetData>."""
    m = re.search(r"<sheetData\s*>", text)
    if m:
        end = text.find("</sheetData>", m.end())
        if end < 0:
            raise TemplateError("This workbook is damaged: a sheet's cell data is cut off.")
        if "<![CDATA[" in text[m.end():end] or "<!--" in text[m.end():end]:
            raise TemplateError("A sheet in this workbook is stored in a way Market Lens cannot edit safely. Open the "
                                "workbook in Excel, save it again and upload that copy.")
        return m.end(), end, False
    m = re.search(r"<sheetData\s*/>", text)
    if m:
        return m.start(), m.end(), True
    raise TemplateError("A sheet in this workbook is stored in a way Market Lens cannot edit safely. Open the workbook "
                        "in Excel, save it again and upload that copy.")


@dataclass
class Scan:
    """What the data sheet's XML holds, cell by cell (first MAX_ROWS rows)."""
    cells: dict[tuple[int, int], tuple[str | None, bool, bool]] = field(default_factory=dict)   # (style, formula, value)
    locked: dict[tuple[int, int], str] = field(default_factory=dict)                            # cell -> why it is kept
    rows: set[int] = field(default_factory=set)

    def has_formula(self, row: int, col: int) -> bool:
        c = self.cells.get((row, col))
        return bool(c and c[1])

    def keep_reason(self, row: int, col: int) -> str | None:
        if self.has_formula(row, col):
            return "formula"
        return self.locked.get((row, col))

    def style(self, row: int, col: int) -> str | None:
        c = self.cells.get((row, col))
        return c[0] if c else None


def scan_sheet(text: str) -> Scan:
    scan = Scan()
    start, end, empty = _sheet_data_span(text)
    if empty:
        return scan
    row_no = 0
    for rm in _ROW_RE.finditer(text, start, end):
        r = _attrs(rm.group(1)).get("r")
        row_no = int(r) if r and r.isdigit() else row_no + 1
        if row_no > MAX_ROWS:
            break
        scan.rows.add(row_no)
        col = 0
        for cm in _CELL_RE.finditer(rm.group(3) or ""):
            a = _attrs(cm.group(1))
            ref = _parse_ref(a["r"]) if a.get("r") else None
            col = ref[1] if ref else col + 1
            inner = cm.group(3) or ""
            fm = _F_RE.search(inner)
            scan.cells[(row_no, col)] = (a.get("s"), fm is not None, "<v" in inner or "<is" in inner)
            if fm is not None:
                fa = _attrs(fm.group(1))
                if fa.get("t") in ("array", "dataTable") and fa.get("ref"):
                    _lock(scan, fa["ref"], "array formula", skip_first=False)
    for mm in re.finditer(r"<mergeCell\s[^>]*?ref\s*=\s*\"([^\"]+)\"", text[end:]):
        _lock(scan, mm.group(1), "merged cell", skip_first=True)
    return scan


def _lock(scan: Scan, ref: str, why: str, skip_first: bool) -> None:
    rng = _parse_range(ref)
    if not rng:
        return
    r1, c1, r2, c2 = rng
    for r in range(r1, min(r2, MAX_ROWS) + 1):
        for c in range(c1, min(c2, MAX_COLS) + 1):
            if skip_first and (r, c) == (r1, c1):
                continue
            scan.locked.setdefault((r, c), why)


def _lock_table_headers(pkg: Package, sheet_part: str, scan: Scan) -> None:
    """The header row of an Excel table must stay text that matches the table's column names."""
    rels = pkg.parts.get(_rels_path(sheet_part))
    if rels is None:
        return
    for rel in _xml(rels, "a sheet's links"):
        if not rel.get("Type", "").endswith("/table") or rel.get("TargetMode") == "External":
            continue
        body = pkg.parts.get(_resolve(sheet_part, rel.get("Target", "")))
        if body is None:
            continue
        table = _xml(body, "a table")
        rng = _parse_range(table.get("ref", ""))
        if rng and table.get("headerRowCount", "1") != "0":
            _lock(scan, f"{cell_ref(rng[0], rng[1])}:{cell_ref(rng[0], rng[3])}", "table header", skip_first=False)


# ----------------------------------------------------------------------------- analysis

@dataclass
class Section:
    header_row: int
    cols: list[int]
    title: str | None
    kind: str                      # A | Q
    kind_source: str               # title | dates | chosen
    statement: str | None          # pl | bs | cf when the title says so
    header_modes: dict[int, str] = field(default_factory=dict)   # col -> date | text | keep
    text_sample: str | None = None
    rows: list[int] = field(default_factory=list)


@dataclass
class Row:
    row: int
    label: str
    label_col: int
    section: int | None            # index into Analysis.sections
    kind: str                      # item | meta
    suggested: str | None
    confidence: float
    target: str | None
    corrected: bool
    cells: int = 0                 # period cells (or the one value cell) that hold something today
    kept: int = 0                  # of the cells we would write, how many hold a formula (or are otherwise kept)
    total: int = 0


@dataclass
class Analysis:
    sheet: str | None
    sheet_part: str | None
    sheets: list[str]
    found_by: str                  # name | chosen | guess | none
    layout: str                    # screener | marketlens | custom
    sections: list[Section] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    scan: Scan = field(default_factory=Scan)
    date1904: bool = False

    @property
    def recognised(self) -> int:
        return sum(1 for r in self.rows if r.target)


def _grids(data: bytes, names: list[str]) -> dict[str, list[list]]:
    """Cell values (cached results for formulas) of the named sheets, read without loading charts or macros."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise TemplateError("Market Lens could not read this workbook. Open it in Excel, save it again as .xlsx and "
                            "upload that copy.") from exc
    out: dict[str, list[list]] = {}
    try:
        for name in names:
            if name not in wb.sheetnames:
                continue
            ws = wb[name]
            if not hasattr(ws, "iter_rows"):
                continue
            if hasattr(ws, "reset_dimensions"):
                ws.reset_dimensions()
            rows = [list(r) for r in ws.iter_rows(min_row=1, max_row=MAX_ROWS, max_col=MAX_COLS, values_only=True)]
            while rows and all(v is None for v in rows[-1]):
                rows.pop()
            out[name] = rows
    except TemplateError:
        raise
    except Exception as exc:
        raise TemplateError("Market Lens could not read a sheet of this workbook. Open it in Excel, save it again as "
                            ".xlsx and upload that copy.") from exc
    finally:
        wb.close()
    return out


def _is_text(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def _first_label(row: list) -> tuple[int, str] | None:
    """(1-based column, text) of the first non-empty cell, when it is text."""
    for i, v in enumerate(row):
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        return (i + 1, v.strip()) if isinstance(v, str) else None
    return None


def _title_kind(title: str | None) -> tuple[str | None, str | None]:
    """(period type, statement) a section title states, if any."""
    if not title:
        return None, None
    low = title.strip().lower()
    if low in SCREENER_SECTIONS:
        return SCREENER_SECTIONS[low][1], SCREENER_SECTIONS[low][0]
    stmt: str | None = "bs" if "balance" in low else ("cf" if "cash flow" in low or "cashflow" in low else (
        "pl" if "profit" in low or "p&l" in low or "income statement" in low else None))
    if re.search(r"quarter|qtr|\bq[1-4]\b", low):
        return "Q", stmt
    if re.search(r"annual|yearly|\byear\b|\bfy\b", low):
        return "A", stmt
    return None, stmt


def _match_row(label: str, in_section: bool) -> tuple[str | None, float]:
    n = _norm(label)
    if not in_section:
        return (META_LABELS[n], 1.0) if n in META_LABELS else (None, 0.0)
    if n in ROW_ALIASES:
        return ROW_ALIASES[n], 1.0
    item, conf = suggest_item(label)
    if item in LINE_ITEMS:
        return item, conf
    if n in META_ONLY:
        return META_LABELS[n], 1.0
    return None, 0.0


def _analyse_sheet(grid: list[list], scan: Scan, sheet_name: str, overrides: dict | None) -> Analysis:
    over_rows: dict = (overrides or {}).get("rows") or {}
    over_kinds: dict = (overrides or {}).get("kinds") or {}
    an = Analysis(sheet=sheet_name, sheet_part=None, sheets=[], found_by="name", layout="custom", scan=scan)
    if grid and grid[0] and isinstance(grid[0][0], str) and grid[0][0].strip() == DATA_MARKER:
        an.layout = "marketlens"
    current: Section | None = None
    last_title: tuple[int, str] | None = None
    totals_seen = 0
    for idx, values in enumerate(grid):
        r = idx + 1
        first = _first_label(values)
        if first is None:
            continue
        lcol, label = first
        low = _norm(label)
        # -- a header row of periods?
        parsed = {c: parse_period(values[c - 1]) for c in range(lcol + 1, len(values) + 1)
                  if isinstance(values[c - 1], str | date | datetime)}
        pcols = [c for c, (d, _) in parsed.items() if d is not None]
        is_header = len(pcols) >= 2 or (low in HEADER_LABELS and len(pcols) >= 1)
        if not is_header and low in HEADER_LABELS:
            # A header whose dates are all blank (for example a workbook filled for a company with no figures).
            run = _styled_run(scan, r, lcol + 1)
            if run:
                is_header, pcols = True, run
        if is_header:
            first_style = scan.style(r, pcols[0])
            c = pcols[0] - 1
            lead: list[int] = []
            while c > lcol and (r, c) in scan.cells and values[c - 1] is None and scan.style(r, c) == first_style \
                    and not scan.has_formula(r, c):
                lead.insert(0, c)
                c -= 1
            cols = lead + pcols
            title = last_title[1] if last_title and last_title[0] >= r - 3 else None
            dates = [parsed[c][0] for c in pcols if c in parsed and parsed[c][0] is not None]
            hints = [parsed[c][1] for c in pcols if c in parsed and parsed[c][0] is not None]
            tkind, stmt = _title_kind(title)
            chosen = over_kinds.get(str(r))
            if chosen in ("A", "Q"):
                kind, source = chosen, "chosen"
            elif tkind:
                kind, source = tkind, "title"
            else:
                kind, source = infer_period_type(dates, hints), "dates"   # type: ignore[arg-type]
            sample = next((values[c - 1] for c in pcols if isinstance(values[c - 1], str)), None)
            modes: dict[int, str] = {}
            default_mode = "text" if sample is not None and not any(
                isinstance(values[c - 1], date | datetime) for c in pcols) else "date"
            for c in cols:
                v = values[c - 1]
                if scan.keep_reason(r, c):
                    modes[c] = "keep"
                elif isinstance(v, date | datetime):
                    modes[c] = "date"
                elif isinstance(v, str) and v.strip():
                    modes[c] = "text"
                else:
                    modes[c] = default_mode
            current = Section(header_row=r, cols=cols, title=title, kind=kind, kind_source=source, statement=stmt,
                              header_modes=modes, text_sample=sample.strip() if isinstance(sample, str) else None)
            an.sections.append(current)
            if title and title.strip().lower() in SCREENER_SECTIONS and sheet_name.strip().lower() == "data sheet":
                an.layout = "screener"
            totals_seen = 0
            last_title = None
            continue
        # -- an ordinary labelled row
        in_section = current is not None and lcol < current.cols[0]
        key = str(r)
        corrected = key in over_rows
        if not in_section:
            last_title = (r, label)                            # may be the title of the block that follows
            suggested, conf = _match_row(label, False)
            target = suggested
            if corrected:
                chosen_target = over_rows[key]
                target = chosen_target if chosen_target is None or str(chosen_target).startswith("meta:") else None
            if suggested is None and not corrected:
                continue
            cols_here = [lcol + 1]
            kind = "meta"
            section_index = None
        else:
            assert current is not None
            suggested, conf = _match_row(label, True)
            if suggested is None and low == "total" and current.statement == "bs":
                totals_seen += 1                               # the first total closes the liabilities, the second the assets
                suggested, conf = ("total_liabilities" if totals_seen == 1 else "total_assets"), 1.0
            target = suggested
            if corrected:
                target = over_rows[key] if _valid_target(over_rows[key]) else None
            kind = "meta" if (target or suggested or "").startswith("meta:") else "item"
            cols_here = [lcol + 1] if kind == "meta" else current.cols
            section_index = len(an.sections) - 1
        filled = sum(1 for c in cols_here if (c <= len(values) and values[c - 1] is not None) or scan.has_formula(r, c))
        if in_section and target is None and not corrected and not filled:
            last_title = (r, label)                            # a title or a note inside a block, not a row of figures
            continue
        an.rows.append(Row(row=r, label=label, label_col=lcol, section=section_index, kind=kind, suggested=suggested,
                           confidence=conf, target=target, corrected=corrected, cells=filled, total=len(cols_here),
                           kept=sum(1 for c in cols_here if scan.keep_reason(r, c))))
        if in_section and current is not None:
            current.rows.append(r)
    _warnings(an)
    return an


def _styled_run(scan: Scan, row: int, start_col: int) -> list[int]:
    """Empty cells in one style right of a "Report Date" label: a header that holds no dates yet."""
    cols: list[int] = []
    style = scan.style(row, start_col)
    c = start_col
    while (row, c) in scan.cells and scan.style(row, c) == style and not scan.cells[(row, c)][2] and c <= MAX_COLS:
        cols.append(c)
        c += 1
    return cols if style is not None else []


def _warnings(an: Analysis) -> None:
    if not an.sections:
        an.warnings.append("No row of period dates was found on this sheet. A data sheet needs a row of dates (for "
                           "example a row that starts with 'Report Date') with the labelled rows of figures under it.")
        return
    stale = [r for r in an.rows if r.kind == "item" and r.target is None and r.cells]
    if stale:
        names = ", ".join(f"'{r.label}'" for r in stale[:6]) + (" and others" if len(stale) > 6 else "")
        an.warnings.append(f"{len(stale)} row{'s' if len(stale) != 1 else ''} with figures {'are' if len(stale) != 1 else 'is'} "
                           f"not recognised ({names}) and will keep whatever the template holds, for every company. "
                           "Point each at a line item, or choose 'Clear this row'.")
    fuzzy = [r for r in an.rows if r.target and not r.corrected and r.confidence < 1]
    if fuzzy:
        an.warnings.append("Check the rows matched by a similar name: " + ", ".join(
            f"'{r.label}' → {target_label(r.target)}" for r in fuzzy[:6]) + ".")
    for s in an.sections:
        if any(m == "keep" for m in s.header_modes.values()):
            an.warnings.append(f"Some dates in row {s.header_row} are formulas (or table headings) and are kept as they "
                               "are; the figures under them still follow the periods listed on the 'Market Lens info' sheet.")
    kept = [r for r in an.rows if r.target and r.total and r.kept == r.total]
    if kept:
        an.warnings.append(f"{len(kept)} recognised row{'s' if len(kept) != 1 else ''} hold formulas in every period cell "
                           "and will be kept as they are.")


def analyse(data: bytes, sheet: str | None = None, overrides: dict | None = None, pkg: Package | None = None) -> Analysis:
    """Find the data sheet and decide what each of its rows will receive."""
    pkg = pkg or read_package(data)
    st = structure(pkg)
    names = [s["name"] for s in st.worksheets() if s["name"].strip().lower() != INFO_SHEET.lower()]
    if not names:
        raise TemplateError("This workbook has no worksheets to fill.")

    def run(name: str) -> Analysis:
        ws = st.worksheet(name)
        assert ws is not None and ws["part"]
        scan = scan_sheet(_text(pkg.parts[ws["part"]], f"the sheet '{name}'"))
        _lock_table_headers(pkg, ws["part"], scan)
        an = _analyse_sheet(grids.get(name, []), scan, name, overrides)
        an.sheet_part, an.sheets, an.date1904 = ws["part"], names, st.date1904
        return an

    if sheet:
        if sheet not in names:
            raise TemplateError(f"This workbook has no sheet called '{sheet}'.")
        grids = _grids(data, [sheet])
        an = run(sheet)
        an.found_by = "chosen"
        return an
    by_name = {n.strip().lower(): n for n in reversed(names)}
    named = next((by_name[n] for n in DATA_SHEET_NAMES if n in by_name), None)
    if named:
        grids = _grids(data, [named])
        return run(named)
    grids = _grids(data, names[:40])
    best: Analysis | None = None
    for name in names[:40]:
        an = run(name)
        if an.sections and an.recognised and (best is None or an.recognised > best.recognised):
            best = an
    if best is not None:
        best.found_by = "guess"
        best.warnings.insert(0, f"No sheet is called 'Data Sheet', 'Data' or 'ML Data', so the sheet with the most "
                                f"recognised rows was picked: '{best.sheet}'. Choose another one if that is wrong.")
        return best
    return Analysis(sheet=None, sheet_part=None, sheets=names, found_by="none", layout="custom", date1904=st.date1904,
                    warnings=["No sheet in this workbook looks like a data sheet: a row of period dates with labelled "
                              "rows of figures under it. Choose the sheet yourself, or start from the 'Data' sheet of "
                              "a standard Market Lens export."])


def preview_dict(an: Analysis) -> dict:
    status = {None: "leave", CLEAR: "clear"}
    return {
        "sheet": an.sheet, "sheets": an.sheets, "sheet_found_by": an.found_by, "layout": an.layout,
        "usable": bool(an.sheet and an.sections and an.recognised),
        "sections": [{
            "index": i, "header_row": s.header_row, "title": s.title, "kind": s.kind, "kind_source": s.kind_source,
            "columns": len(s.cols), "first_cell": cell_ref(s.header_row, s.cols[0]), "last_cell": cell_ref(s.header_row, s.cols[-1]),
            "recognised": sum(1 for r in an.rows if r.section == i and r.target),
            "dates_kept": sum(1 for m in s.header_modes.values() if m == "keep"),
        } for i, s in enumerate(an.sections)],
        "rows": [{
            "row": r.row, "label": r.label, "section": r.section, "kind": r.kind, "suggested": r.suggested,
            "confidence": r.confidence, "target": r.target, "target_label": target_label(r.target), "corrected": r.corrected,
            "status": "kept" if r.target and r.total and r.kept == r.total else status.get(r.target, "fill"),
            "cells": r.total, "cells_kept": r.kept, "has_figures": r.cells > 0,
        } for r in an.rows],
        "recognised": an.recognised,
        "unrecognised": sum(1 for r in an.rows if r.target is None),
        "warnings": an.warnings, "targets": targets(),
    }


# ----------------------------------------------------------------------------- the company's figures

@dataclass
class CompanyData:
    isin: str
    name: str
    symbol: str
    nse_symbol: str | None
    bse_code: str | None
    basis: str
    basis_note: str | None
    lender: bool
    annual: dict[date, dict]
    quarterly: dict[date, dict]
    meta: dict[str, object]
    price_label: str | None
    provenance: list[tuple[str, str]]
    status: str
    actions: list[tuple[date, float]]
    exchange: str | None
    _prices: list[tuple[date, float]] | None = None

    def periods(self, kind: str, n: int) -> list[date]:
        return sorted(self.quarterly if kind == "Q" else self.annual)[-n:] if n > 0 else []

    def value(self, target: str, kind: str, d: date, layout: str = "custom") -> float | None:
        """One figure for one period, exactly as the company page resolves it. None when we do not have it."""
        items = (self.quarterly if kind == "Q" else self.annual).get(d)
        if target == "special:price":
            return self._price_at(d)
        if items is None:
            return None
        if target == "special:adjusted_shares":
            rep = ratios.num(items.get("shares_outstanding"))
            if not rep:
                return None
            return _finite(rep / _factor_after(self.actions, d) / 1e7)
        v = ratios.resolve(items, target)
        if v is None and self.lender and layout != "marketlens":
            # A lender has no "sales": in a general layout that row holds interest earned, as in the import.
            alt = {"revenue": "interest_earned", "interest": "interest_expended"}.get(target)
            v = ratios.resolve(items, alt) if alt else None
        if v is not None and layout == "screener" and target == "change_in_inventory":
            v = -v                                             # that layout shows an inventory build-up as positive
        return _finite(v)

    def _price_at(self, d: date) -> float | None:
        if self._prices is None:
            self._prices = []
            if self.exchange:
                self._prices = [(r[0], float(r[1])) for r in duck.cursor().execute(
                    "SELECT date, close FROM price_bars_adj WHERE isin = ? AND exchange = ? AND close IS NOT NULL ORDER BY date",
                    [self.isin, self.exchange]).fetchall()]
        i = bisect.bisect_right(self._prices, (d, math.inf)) - 1
        if i < 0 or (d - self._prices[i][0]).days > 10:
            return None                                        # no session within ten days of the period end
        return _finite(self._prices[i][1])


def _finite(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _factor_after(actions: list[tuple[date, float]], when: date) -> float:
    f = 1.0
    for ex_date, factor in actions:
        if ex_date > when and factor:
            f *= factor
    return f


_STATEMENT_TITLES = {("A", "pl"): "Annual profit and loss", ("Q", "pl"): "Quarterly profit and loss",
                     ("A", "bs"): "Balance sheet (annual)", ("Q", "bs"): "Balance sheet (interim)",
                     ("A", "cf"): "Cash flow (annual)", ("Q", "cf"): "Cash flow (interim)"}


def _provenance(isin: str, basis: str) -> list[tuple[str, str]]:
    rows = duck.rows("SELECT period_type, line_item, source, max(retrieved_at) AS retrieved FROM fundamentals_best "
                     "WHERE isin = ? AND basis = ? GROUP BY ALL", [isin, basis])
    found: dict[tuple[str, str], dict[str, datetime | None]] = {}
    for r in rows:
        key = (r["period_type"], LINE_ITEMS.get(r["line_item"], ("", "pl", ""))[1])
        seen = found.setdefault(key, {})
        when = r["retrieved"]
        if r["source"] not in seen or (when is not None and (seen[r["source"]] is None or when > seen[r["source"]])):  # type: ignore[operator]
            seen[r["source"]] = when
    out = []
    for key, title in _STATEMENT_TITLES.items():
        if key in found:
            out.append((title, "; ".join(
                f"{src} (retrieved {when.strftime('%d %b %Y')})" if when else f"{src} (retrieval date not recorded)"
                for src, when in sorted(found[key].items()))))
    return out


def company_data(isin: str, basis: str | None = None) -> CompanyData:
    """Everything a fill needs, through the same view the company page uses."""
    from . import company

    sec = duck.one("SELECT name, nse_symbol, bse_code, financial_kind, face_value FROM securities WHERE isin = ?", [isin])
    if sec is None:
        raise NotFound("No such company.")
    want = basis if basis in ("C", "S") else None
    cf = F.load_company(isin, want, prefer=company.preferred_basis())
    if cf is None:
        if F.load_company(isin) is None:
            raise TemplateError("No statements are loaded for this company yet, so there is nothing to fill the template "
                                "with. Refresh the company or import its statements first.")
        raise TemplateError(f"No {'consolidated' if want == 'C' else 'standalone'} statements are loaded for this company.")
    head = company.header(isin) or {}
    basis_note = None
    if want is None and cf.basis == "S" and "C" not in cf.bases_available:
        basis_note = "no consolidated statements are loaded, so standalone figures are used"
    shares = (head.get("shares") or {}).get("v")
    meta: dict[str, object] = {
        "meta:company_name": sec["name"] or isin, "meta:isin": isin, "meta:symbol": sec["nse_symbol"] or sec["bse_code"] or isin,
        "meta:basis": "Consolidated" if cf.basis == "C" else "Standalone",
        "meta:price": _finite((head.get("price") or {}).get("v")),
        "meta:market_cap": _finite((head.get("market_cap") or {}).get("v")),
        "meta:shares": _finite(shares / 1e7) if shares else None,
        "meta:face_value": _finite(sec["face_value"]),
    }
    actions = [(r["ex_date"], float(r["factor"])) for r in duck.rows(
        "SELECT ex_date, factor FROM adjustment_factors WHERE isin = ?", [isin]) if r["factor"]]
    return CompanyData(
        isin=isin, name=str(meta["meta:company_name"]), symbol=str(meta["meta:symbol"]), nse_symbol=sec["nse_symbol"],
        bse_code=sec["bse_code"], basis=cf.basis, basis_note=basis_note, lender=sec["financial_kind"] in ("bank", "nbfc"),
        annual=cf.annual, quarterly=cf.quarterly, meta=meta, price_label=head.get("as_of_label"),
        provenance=_provenance(isin, cf.basis), status=cf.status(), actions=actions, exchange=head.get("exchange"))


# ----------------------------------------------------------------------------- the edits

@dataclass
class Edit:
    kind: str                      # num | text | blank
    value: float | str | None = None
    new_style: str | None = None   # style for a cell that does not exist yet


def _serial(d: date, date1904: bool) -> float:
    return float((d - (date(1904, 1, 1) if date1904 else date(1899, 12, 30))).days)


def format_period_like(sample: str | None, d: date, kind: str) -> str:
    """A period label in the same style as the template's own header text."""
    low = (sample or "").strip().lower()
    fy = fiscal_year(d)
    m = re.fullmatch(r"q[1-4](\s*-?\s*)fy(\s*'?)(\d{2}|\d{4})", low)
    if m and kind == "Q":
        return f"Q{fiscal_quarter(d)}{m.group(1).upper()}FY{m.group(2)}{fy % 100:02d}" if len(m.group(3)) == 2 else \
            f"Q{fiscal_quarter(d)}{m.group(1)}FY{m.group(2)}{fy}"
    m = re.fullmatch(r"fy(\s*'?)(\d{2}|\d{4})", low)
    if m and kind == "A" and d.month == 3:
        return f"FY{m.group(1)}{fy % 100:02d}" if len(m.group(2)) == 2 else f"FY{m.group(1)}{fy}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", low):
        return d.isoformat()
    m = re.fullmatch(r"\d{2}([-/])\d{2}[-/]\d{4}", low)
    if m:
        return d.strftime(f"%d{m.group(1)}%m{m.group(1)}%Y")
    m = re.fullmatch(r"([a-z]{3})([a-z]*)([\s\-/']+)(\d{2}|\d{4})", low)
    if m:
        month = d.strftime("%B") if m.group(2) else d.strftime("%b")
        if (sample or "").strip()[:3].isupper():
            month = month.upper()
        year = f"{d.year % 100:02d}" if len(m.group(4)) == 2 else str(d.year)
        return f"{month}{m.group(3)}{year}"
    return d.strftime("%b %Y")


def plan_edits(an: Analysis, cd: CompanyData) -> tuple[dict[tuple[int, int], Edit], dict]:
    """Which cells change and to what. Formula cells and other kept cells are never in the plan."""
    edits: dict[tuple[int, int], Edit] = {}
    report: dict = {"sections": [], "filled": 0, "blank": 0, "kept": 0, "rows_filled": 0, "rows_left": 0}
    scan = an.scan

    def put(r: int, c: int, e: Edit) -> None:
        if scan.keep_reason(r, c):
            report["kept"] += 1
            return
        if e.kind == "blank":
            if (r, c) in scan.cells:
                edits[(r, c)] = e
            report["blank"] += 1
            return
        edits[(r, c)] = e
        report["filled"] += 1

    section_dates: list[list[date | None]] = []
    for s in an.sections:
        have = cd.periods(s.kind, len(s.cols))
        dates: list[date | None] = [None] * (len(s.cols) - len(have)) + list(have)
        section_dates.append(dates)
        for c, d in zip(s.cols, dates, strict=True):
            mode = s.header_modes.get(c, "date")
            if mode == "keep":
                report["kept"] += 1
            elif d is None:
                if (s.header_row, c) in scan.cells:
                    edits[(s.header_row, c)] = Edit("blank")
            elif mode == "text":
                edits[(s.header_row, c)] = Edit("text", format_period_like(s.text_sample, d, s.kind))
            else:
                edits[(s.header_row, c)] = Edit("num", _serial(d, an.date1904))
        report["sections"].append({"title": s.title or f"Row {s.header_row}", "header_row": s.header_row, "kind": s.kind,
                                   "columns": len(s.cols), "periods": [d.isoformat() for d in have]})
    for row in an.rows:
        if row.target is None:
            report["rows_left"] += 1
            continue
        if row.target.startswith("meta:"):
            c = row.label_col + 1
            v = cd.meta.get(row.target)
            if v is None:
                put(row.row, c, Edit("blank"))
            elif isinstance(v, str):
                put(row.row, c, Edit("text", v, scan.style(row.row, c)))
            else:
                put(row.row, c, Edit("num", float(v), scan.style(row.row, c)))   # type: ignore[arg-type]
            report["rows_filled"] += 1
            continue
        if row.section is None:
            continue
        s = an.sections[row.section]
        report["rows_filled"] += 1
        for c, d in zip(s.cols, section_dates[row.section], strict=True):
            v = None if d is None or row.target == CLEAR else cd.value(row.target, s.kind, d, an.layout)
            if v is None:
                put(row.row, c, Edit("blank"))
            else:
                put(row.row, c, Edit("num", v, _nearest_style(scan, row.row, c, s.cols)))
    return edits, report


def _nearest_style(scan: Scan, row: int, col: int, cols: list[int]) -> str | None:
    if (row, col) in scan.cells:
        return scan.cells[(row, col)][0]
    best = None
    for c in sorted(cols, key=lambda x: abs(x - col)):
        if (row, c) in scan.cells and scan.cells[(row, c)][0] is not None:
            best = scan.cells[(row, c)][0]
            break
    return best


def _num_text(v: float) -> str:
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return repr(float(v))


def _esc(text: str) -> str:
    return _BAD_XML.sub("", text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _esc_attr(text: str) -> str:
    return _esc(text).replace('"', "&quot;")


def _inline(text: str) -> str:
    keep = ' xml:space="preserve"' if text != text.strip() or "\n" in text else ""
    return f"<is><t{keep}>{_esc(text)}</t></is>"


def _cell_xml(attrs: str, ref: str, e: Edit, existed: bool) -> str:
    """One <c> element. `attrs` are the existing cell's attributes (its style index is kept)."""
    if existed:
        kept = _DROP_VALUE_ATTRS.sub("", attrs)
        if not re.search(r"\sr\s*=", kept):
            kept = f' r="{ref}"' + kept
    else:
        kept = f' r="{ref}"' + (f' s="{e.new_style}"' if e.new_style else "")
    if e.kind == "num":
        return f"<c{kept}><v>{_num_text(float(e.value))}</v></c>"       # type: ignore[arg-type]
    if e.kind == "text":
        return f'<c{kept} t="inlineStr">{_inline(str(e.value))}</c>'
    return f"<c{kept}/>"


def edit_sheet(text: str, edits: dict[tuple[int, int], Edit]) -> str:
    """Apply cell edits to a worksheet's XML. Everything that is not an edited cell is copied as it is."""
    start, end, empty = _sheet_data_span(text)
    if empty or not edits:
        return text
    by_row: dict[int, dict[int, Edit]] = {}
    for (r, c), e in edits.items():
        by_row.setdefault(r, {})[c] = e
    out: list[str] = []
    pos = start
    row_no = 0
    touched: list[tuple[int, int]] = []
    for rm in _ROW_RE.finditer(text, start, end):
        r_attr = _attrs(rm.group(1)).get("r")
        row_no = int(r_attr) if r_attr and r_attr.isdigit() else row_no + 1
        todo = by_row.get(row_no)
        if not todo:
            continue
        cells: dict[int, str] = {}
        col = 0
        inner = rm.group(3) or ""
        last = 0
        added = False
        for cm in _CELL_RE.finditer(inner):
            a = _attrs(cm.group(1))
            ref = _parse_ref(a["r"]) if a.get("r") else None
            col = ref[1] if ref else col + 1
            raw = cm.group(0)
            body = cm.group(3) or ""
            if col in todo and not _F_RE.search(body):
                raw = _cell_xml(cm.group(1), cell_ref(row_no, col), todo[col], True)
                touched.append((row_no, col))
            elif ref is None:
                raw = f'<c r="{cell_ref(row_no, col)}"' + raw[2:]       # make the position explicit before cells move
            cells[col] = raw
            last = cm.end()
        for c, e in todo.items():
            if c not in cells and e.kind != "blank":
                cells[c] = _cell_xml("", cell_ref(row_no, c), e, False)
                touched.append((row_no, c))
                added = True
        head = rm.group(1)
        if added:
            head = _DROP_SPANS.sub("", head)
        if r_attr is None:
            head = f' r="{row_no}"' + head
        out.append(text[pos:rm.start()])
        out.append(f"<row{head}>" + "".join(cells[c] for c in sorted(cells)) + inner[last:] + "</row>")
        pos = rm.end()
    out.append(text[pos:])
    result = text[:start] + "".join(out)
    return _grow_dimension(result, touched)


def _grow_dimension(text: str, touched: list[tuple[int, int]]) -> str:
    if not touched:
        return text
    m = re.search(r'<dimension\s+ref\s*=\s*"([^"]*)"\s*/>', text[:4000])
    rng = _parse_range(m.group(1)) if m else None
    if not m or not rng:
        return text
    r1 = min(rng[0], *(r for r, _ in touched))
    c1 = min(rng[1], *(c for _, c in touched))
    r2 = max(rng[2], *(r for r, _ in touched))
    c2 = max(rng[3], *(c for _, c in touched))
    if (r1, c1, r2, c2) == rng:
        return text
    return text[:m.start()] + f'<dimension ref="{cell_ref(r1, c1)}:{cell_ref(r2, c2)}"/>' + text[m.end():]


def strip_cached_values(text: str) -> str:
    """Remove the stored result of every formula cell, so no viewer shows the previous company's numbers."""
    try:
        start, end, empty = _sheet_data_span(text)
    except TemplateError:
        return text
    if empty or "<f" not in text[start:end]:
        return text

    def fix(m: re.Match) -> str:
        inner = m.group(3)
        if not inner or "<f" not in inner or not _F_RE.search(inner):
            return m.group(0)
        cleaned = _V_RE.sub("", inner)
        if cleaned == inner:
            return m.group(0)
        return f"<c{_DROP_T.sub('', m.group(1))}>{cleaned}</c>"

    return text[:start] + _CELL_RE.sub(fix, text[start:end]) + text[end:]


# ----------------------------------------------------------------------------- workbook-level edits

def _full_calc_on_load(text: str) -> str:
    m = re.search(r"<calcPr(?=[\s/>])([^>]*?)(/?)>", text)
    if m:
        attrs = re.sub(r"""\s+fullCalcOnLoad\s*=\s*(?:"[^"]*"|'[^']*')""", "", m.group(1))
        return text[:m.start()] + f'<calcPr{attrs} fullCalcOnLoad="1"{m.group(2)}>' + text[m.end():]
    for name in ("definedNames", "externalReferences", "functionGroups", "sheets"):
        close = text.find(f"</{name}>")
        if close >= 0:
            at = close + len(name) + 3
            return text[:at] + '<calcPr fullCalcOnLoad="1"/>' + text[at:]
        sm = re.search(rf"<{name}(?:\s[^>]*)?/>", text)
        if sm:
            return text[:sm.end()] + '<calcPr fullCalcOnLoad="1"/>' + text[sm.end():]
    raise TemplateError("This workbook is stored in a way Market Lens cannot edit safely. Open it in Excel, save it "
                        "again and upload that copy.")


def _info_sheet_xml(lines: list[tuple[str, str]]) -> str:
    rows = []
    for i, (k, v) in enumerate(lines, 1):
        cells = f'<c r="A{i}" t="inlineStr">{_inline(k)}</c>' if k else ""
        cells += f'<c r="B{i}" t="inlineStr">{_inline(v)}</c>' if v else ""
        rows.append(f'<row r="{i}">{cells}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<worksheet xmlns="{NS_MAIN}"><dimension ref="A1:B{max(1, len(lines))}"/>'
            '<cols><col min="1" max="1" width="30" customWidth="1"/><col min="2" max="2" width="110" customWidth="1"/></cols>'
            f'<sheetData>{"".join(rows)}</sheetData></worksheet>')


def _add_info_sheet(pkg: Package, st: Structure, new_parts: dict[str, bytes], added: list[str], xml: str) -> None:
    """Put the provenance sheet in: replace the one from an earlier export, or add it to the workbook."""
    old = next((s for s in st.sheets if s["name"].strip().lower() == INFO_SHEET.lower() and s["kind"] == "worksheet"
                and s["part"]), None)
    if old is not None:
        new_parts[old["part"]] = xml.encode("utf-8")
        return
    if any(s["name"].strip().lower() == INFO_SHEET.lower() for s in st.sheets):
        return                                                  # the name is taken by something that is not a worksheet
    wb = new_parts[st.workbook_part].decode("utf-8")
    rels = _text(pkg.parts[st.rels_part], "its list of sheets")
    types = _text(pkg.parts["[Content_Types].xml"], "its list of contents")
    n = 1
    part = "xl/worksheets/marketlens_info.xml"
    have = {name.lower() for name in pkg.parts}
    while part.lower() in have:
        n += 1
        part = f"xl/worksheets/marketlens_info{n}.xml"
    ids = set(re.findall(r"""\bId\s*=\s*["']([^"']+)["']""", rels))
    k = 1
    while f"rIdMarketLens{k}" in ids:
        k += 1
    rid = f"rIdMarketLens{k}"
    sheet_id = max([int(s["sheet_id"]) for s in st.sheets if s["sheet_id"].isdigit()] or [0]) + 1
    pm = re.search(r'xmlns:([\w.\-]+)\s*=\s*"' + re.escape(NS_REL) + '"', wb[:wb.find(">", wb.find("<workbook")) + 1])
    link = f'{pm.group(1)}:id="{rid}"' if pm else f'xmlns:r="{NS_REL}" r:id="{rid}"'
    close = wb.find("</sheets>")
    if close < 0 or "</Relationships>" not in rels or "</Types>" not in types:
        raise TemplateError("This workbook is stored in a way Market Lens cannot edit safely. Open it in Excel, save it "
                            "again and upload that copy.")
    wb = wb[:close] + f'<sheet name="{_esc_attr(INFO_SHEET)}" sheetId="{sheet_id}" {link}/>' + wb[close:]
    target = posixpath.relpath(part, posixpath.dirname(st.workbook_part))
    at = rels.rfind("</Relationships>")
    rels = rels[:at] + f'<Relationship Id="{rid}" Type="{SHEET_REL}" Target="{target}"/>' + rels[at:]
    at = types.rfind("</Types>")
    types = types[:at] + f'<Override PartName="/{part}" ContentType="{SHEET_CT}"/>' + types[at:]
    new_parts[st.workbook_part] = wb.encode("utf-8")
    new_parts[st.rels_part] = rels.encode("utf-8")
    new_parts["[Content_Types].xml"] = types.encode("utf-8")
    new_parts[part] = xml.encode("utf-8")
    added.append(part)


def _zip(pkg: Package, new_parts: dict[str, bytes], added: list[str]) -> bytes:
    now = datetime.now().timetuple()[:6]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for info in pkg.infos:
            changed = info.filename in new_parts
            try:
                zi = zipfile.ZipInfo(info.filename, date_time=now if changed else info.date_time)
            except ValueError:
                zi = zipfile.ZipInfo(info.filename)
            zi.compress_type = zipfile.ZIP_STORED if info.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED
            zi.external_attr = info.external_attr
            z.writestr(zi, new_parts[info.filename] if changed else pkg.parts[info.filename])
        for name in added:
            zi = zipfile.ZipInfo(name, date_time=now)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, new_parts[name])
    return buf.getvalue()


def _info_lines(an: Analysis, cd: CompanyData | None, report: dict, template_name: str | None) -> list[tuple[str, str]]:
    from .export import DISCLAIMER

    lines: list[tuple[str, str]] = [("Market Lens export", "This sheet is written by Market Lens on every export. "
                                     "It says what the figures are and where they came from.")]
    if cd is None:
        lines.append(("Company", "No company yet: this is the template as checked at upload."))
    else:
        lines += [("Company", cd.name), ("ISIN", cd.isin), ("NSE symbol", cd.nse_symbol or "not listed on NSE"),
                  ("BSE code", cd.bse_code or "not on BSE"),
                  ("Basis", ("Consolidated" if cd.basis == "C" else "Standalone") + (f" ({cd.basis_note})" if cd.basis_note else "")),
                  ("Figures", {"reported": "As reported", "imported": "Include figures imported from my own files",
                               "demo": "DEMONSTRATION DATA: not real figures"}.get(cd.status, cd.status))]
        for title, text in cd.provenance:
            lines.append((f"Source: {title}", text))
        if cd.meta.get("meta:price") is not None:
            lines.append(("Current price", cd.price_label or "latest close loaded"))
    if template_name:
        lines.append(("Template", template_name))
    lines.append(("Sheet filled", an.sheet or ""))
    for s in report.get("sections", []):
        periods = s["periods"]
        span = f"{periods[0]} to {periods[-1]}" if periods else "no periods available"
        blank = s["columns"] - len(periods)
        lines.append((f"Periods: {s['title']}", f"{'quarterly' if s['kind'] == 'Q' else 'annual'}, {len(periods)} of "
                      f"{s['columns']} columns filled ({span})" + (f"; the first {blank} left blank" if blank and periods else "")))
    lines += [
        ("Rows", f"{report.get('rows_filled', 0)} filled; {report.get('rows_left', 0)} not recognised and left as they were; "
                 f"{report.get('kept', 0)} cells kept because they hold a formula"),
        ("Units", "Rs crore; per-share figures in Rs; percentages as numbers; a row of equity share numbers is a plain "
                  "count; the 'number of shares' cell and 'adjusted equity shares' are in crore"),
        ("Missing figures", "Missing figures are blank, never zero."),
        ("Formulas", "Formulas are kept exactly as they were and recalculate when the workbook is opened in Excel."),
        ("Exported", datetime.now(config.IST).strftime("%d %b %Y %H:%M IST")),
        ("Note", DISCLAIMER),
    ]
    return lines


def fill(data: bytes, an: Analysis, cd: CompanyData | None, template_name: str | None = None,
         pkg: Package | None = None) -> tuple[bytes, dict]:
    """The template with its data sheet filled for one company. With no company it is a dry run: nothing is
    written to the data sheet, but every other step runs, which proves the workbook can be edited safely."""
    pkg = pkg or read_package(data)
    st = structure(pkg)
    if not an.sheet or not an.sheet_part:
        raise TemplateError("This template has no data sheet to fill.")
    edits: dict[tuple[int, int], Edit] = {}
    report: dict = {"sections": [], "filled": 0, "blank": 0, "kept": 0, "rows_filled": 0, "rows_left": 0}
    if cd is not None:
        edits, report = plan_edits(an, cd)
    new_parts: dict[str, bytes] = {}
    for ws in st.worksheets():
        part = ws["part"]
        if ws["name"].strip().lower() == INFO_SHEET.lower():
            continue
        text = _text(pkg.parts[part], f"the sheet '{ws['name']}'")
        changed = edit_sheet(text, edits) if part == an.sheet_part else text
        changed = strip_cached_values(changed)
        if changed != text:
            new_parts[part] = changed.encode("utf-8")
    new_parts[st.workbook_part] = _full_calc_on_load(_text(pkg.parts[st.workbook_part], "the workbook part")).encode("utf-8")
    added: list[str] = []
    _add_info_sheet(pkg, st, new_parts, added, _info_sheet_xml(_info_lines(an, cd, report, template_name)))
    return _zip(pkg, new_parts, added), report


def _check_editable(data: bytes, an: Analysis, pkg: Package) -> None:
    """Dry run at upload: the edited workbook must still open."""
    out, _ = fill(data, an, None, pkg=pkg)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(out), read_only=True)
        names = wb.sheetnames
        wb.close()
    except Exception as exc:
        raise TemplateError("Market Lens cannot edit this workbook safely. Open it in Excel, save it again as .xlsx "
                            "and upload that copy.") from exc
    if INFO_SHEET not in names and not any(n.strip().lower() == INFO_SHEET.lower() for n in names):
        raise TemplateError("Market Lens cannot edit this workbook safely. Open it in Excel, save it again as .xlsx "
                            "and upload that copy.")


# ----------------------------------------------------------------------------- stored templates

def templates_dir() -> Path:
    d = config.data_dir() / "documents" / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ext(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext == ".xls":
        raise TemplateError("Old .xls files are not supported. Save the workbook as .xlsx and upload that copy.")
    if ext not in MEDIA:
        raise TemplateError("A template must be an Excel workbook (.xlsx or .xlsm).")
    return ext


def _clean_overrides(overrides: dict | None) -> dict:
    rows: dict[str, str | None] = {}
    kinds: dict[str, str] = {}
    for k, v in ((overrides or {}).get("rows") or {}).items():
        if not str(k).isdigit():
            raise TemplateError("A correction names a row that is not a row number.")
        if not _valid_target(v):
            raise TemplateError(f"'{v}' is not something a row can be filled with.")
        rows[str(int(k))] = v
    for k, v in ((overrides or {}).get("kinds") or {}).items():
        if not str(k).isdigit() or v not in ("A", "Q"):
            raise TemplateError("A block of periods must be either annual (A) or quarterly (Q).")
        kinds[str(int(k))] = v
    return {"rows": rows, "kinds": kinds}


def preview(data: bytes, filename: str, sheet: str | None = None, overrides: dict | None = None) -> dict:
    """What a template would do, without storing anything."""
    _ext(filename)
    pkg = read_package(data)
    an = analyse(data, sheet or None, _clean_overrides(overrides), pkg)
    if an.sheet:
        _check_editable(data, an, pkg)
    return {"filename": filename, "size": len(data), **preview_dict(an)}


def _row(tid: int) -> dict:
    rows = sqlite.query("SELECT * FROM excel_templates WHERE id = ?", (tid,))
    if not rows:
        raise NotFound("No such template.")
    return rows[0]


def _public(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "filename": r["filename"], "sheet": r["sheet"], "is_default": bool(r["is_default"]),
            "size": r["size"], "created_at": r["created_at"], "updated_at": r["updated_at"],
            "file_missing": not (templates_dir() / r["stored"]).is_file(),
            "macros": r["stored"].endswith(".xlsm")}


def list_templates() -> list[dict]:
    rows = sqlite.query("SELECT * FROM excel_templates ORDER BY is_default DESC, lower(name), id")
    return [_public(r) for r in rows]


def _bytes(r: dict) -> bytes:
    if not STORED_RE.match(r["stored"]):
        raise NotFound("This template's file name is not valid.")
    path = templates_dir() / r["stored"]
    if not path.is_file():
        raise TemplateError("This template's file is missing from the app's documents folder. Delete the template and "
                            "upload the workbook again.")
    return path.read_bytes()


def _clean_name(name: str | None, fallback: str) -> str:
    text = re.sub(r"\s+", " ", _BAD_XML.sub("", name or "")).strip() or Path(fallback).stem or "Template"
    return text[:80]


def create(data: bytes, filename: str, name: str | None = None, sheet: str | None = None, overrides: dict | None = None,
           make_default: bool = False) -> dict:
    ext = _ext(filename)
    clean = _clean_overrides(overrides)
    pkg = read_package(data)
    an = analyse(data, sheet or None, clean, pkg)
    if not an.sheet:
        raise TemplateError(an.warnings[0])
    if not an.sections:
        raise TemplateError(f"The sheet '{an.sheet}' has no row of period dates, so there is nothing to fill. " + an.warnings[0])
    if not an.recognised:
        raise TemplateError(f"No row on the sheet '{an.sheet}' could be matched to a figure Market Lens holds. Label the "
                            "rows (for example 'Sales', 'Net profit', 'Borrowings') or point them at line items yourself.")
    _check_editable(data, an, pkg)
    existing = sqlite.query("SELECT count(*) AS n, coalesce(sum(size), 0) AS total FROM excel_templates")[0]
    if existing["n"] >= MAX_TEMPLATES:
        raise TemplateError(f"You already have {MAX_TEMPLATES} templates. Delete one you no longer use first.")
    if existing["total"] + len(data) > MAX_STORED_TOTAL:
        raise TemplateError("Your templates together would take more than 100 MB. Delete one you no longer use first.")
    stored = f"{uuid.uuid4().hex}{ext}"
    (templates_dir() / stored).write_bytes(data)
    now = sqlite.utcnow()
    first = existing["n"] == 0
    if make_default:
        sqlite.execute("UPDATE excel_templates SET is_default = 0")
    tid = sqlite.execute(
        "INSERT INTO excel_templates(name, filename, stored, sheet, overrides, is_default, size, sha256, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_clean_name(name, filename), Path(filename).name[:200], stored, an.sheet, json.dumps(clean),
         1 if (make_default or first) else 0, len(data), hashlib.sha256(data).hexdigest(), now, now))
    return detail(tid)


def detail(tid: int) -> dict:
    r = _row(tid)
    out = _public(r)
    try:
        data = _bytes(r)
        an = analyse(data, r["sheet"], json.loads(r["overrides"] or "{}"))
        out.update(preview_dict(an))
    except TemplateError as exc:
        out.update({"usable": False, "sections": [], "rows": [], "sheets": [], "recognised": 0, "unrecognised": 0,
                    "warnings": [str(exc)], "targets": targets(), "sheet_found_by": "chosen", "layout": "custom"})
    return out


def update(tid: int, name: str | None = None, sheet: str | None = None, rows: dict | None = None,
           kinds: dict | None = None) -> dict:
    """Rename, choose another data sheet, or correct what rows receive. In `rows`, a line-item key (or
    "clear") points a row at it, None leaves the row alone, and "auto" goes back to the automatic match."""
    r = _row(tid)
    saved = json.loads(r["overrides"] or "{}")
    new_sheet = sheet if sheet is not None else r["sheet"]
    if sheet is not None and sheet != r["sheet"]:
        saved = {"rows": {}, "kinds": {}}                       # row numbers belong to the sheet they were set on
    merged_rows = dict(saved.get("rows") or {})
    for k, v in (rows or {}).items():
        if v == "auto":
            merged_rows.pop(str(k), None)
        else:
            merged_rows[str(k)] = v
    merged_kinds = dict(saved.get("kinds") or {})
    for k, v in (kinds or {}).items():
        if v == "auto":
            merged_kinds.pop(str(k), None)
        else:
            merged_kinds[str(k)] = v
    clean = _clean_overrides({"rows": merged_rows, "kinds": merged_kinds})
    if sheet is not None or rows or kinds:
        an = analyse(_bytes(r), new_sheet, clean)
        listed = {str(x.row) for x in an.rows}
        unknown = [k for k in clean["rows"] if k not in listed]
        if unknown:
            raise TemplateError(f"Row {unknown[0]} of the sheet '{new_sheet}' has no label, so it cannot be pointed at anything.")
        for x in an.rows:
            chosen = clean["rows"].get(str(x.row))
            if x.section is None and chosen is not None and not str(chosen).startswith("meta:"):
                raise TemplateError(f"Row {x.row} is not under a row of period dates, so it can only receive a company "
                                    "detail such as the name or the current price.")
        headers = {str(x.header_row) for x in an.sections}
        if any(k not in headers for k in clean["kinds"]):
            raise TemplateError("A choice of annual or quarterly names a row that is not a row of period dates.")
        if not an.sections or not an.recognised:
            raise TemplateError("With these choices nothing on the sheet would be filled. Keep at least one recognised "
                                "row under a row of period dates.")
    new_name = _clean_name(name, r["filename"]) if name is not None else r["name"]
    sqlite.execute("UPDATE excel_templates SET name = ?, sheet = ?, overrides = ?, updated_at = ? WHERE id = ?",
                   (new_name, new_sheet, json.dumps(clean), sqlite.utcnow(), tid))
    return detail(tid)


def set_default(tid: int, on: bool = True) -> list[dict]:
    _row(tid)
    sqlite.execute("UPDATE excel_templates SET is_default = 0")
    if on:
        sqlite.execute("UPDATE excel_templates SET is_default = 1, updated_at = ? WHERE id = ?", (sqlite.utcnow(), tid))
    return list_templates()


def delete(tid: int) -> None:
    r = _row(tid)
    sqlite.execute("DELETE FROM excel_templates WHERE id = ?", (tid,))
    if STORED_RE.match(r["stored"]):
        (templates_dir() / r["stored"]).unlink(missing_ok=True)


def _safe_filename(name: str, ext: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9 ._&()\-]+", "_", Path(name).stem).strip(" ._") or "template"
    return f"{stem[:80]}{ext}"


def original(tid: int) -> tuple[bytes, str, str]:
    r = _row(tid)
    ext = Path(r["stored"]).suffix
    return _bytes(r), _safe_filename(r["filename"], ext), MEDIA[ext]


def export(tid: int, isin: str, basis: str | None = None) -> tuple[bytes, str, str]:
    """(bytes, file name, media type): the template filled for one company."""
    r = _row(tid)
    data = _bytes(r)
    pkg = read_package(data)
    an = analyse(data, r["sheet"], json.loads(r["overrides"] or "{}"), pkg)
    if not an.sections or not an.recognised:
        raise TemplateError("Nothing on this template's data sheet is recognised any more. Open it in Settings and "
                            "check its rows.")
    cd = company_data(isin, basis)
    out, _ = fill(data, an, cd, template_name=r["name"], pkg=pkg)
    ext = Path(r["stored"]).suffix
    return out, _safe_filename(f"{cd.symbol}_{r['name']}", ext), MEDIA[ext]


# ----------------------------------------------------------------------------- the "Data" sheet of the standard export

def data_sheet_cells(cd: CompanyData | None) -> list[dict]:
    """The fixed layout of the "Data" sheet as a list of blocks, with the figures when a company is given.

    Row 1 holds the marker; the company details follow, one per row (label in A, value in B); then each
    section: a title row, a "Report Date" row (dates in B onwards) and one row per line item."""
    blocks: list[dict] = [{"kind": "meta", "rows": [(DATA_META_LABELS[k], k, cd.meta.get(k) if cd else None) for k in DATA_META]}]
    for title, kind, n, statement in DATA_SECTIONS:
        have = cd.periods(kind, n) if cd else []
        dates: list[date | None] = [None] * (n - len(have)) + list(have)
        rows = []
        for key in data_rows(statement):
            rows.append((data_label(key), key, [cd.value(key, kind, d, "marketlens") if cd and d else None for d in dates]))
        blocks.append({"kind": "section", "title": title, "period_type": kind, "columns": n, "dates": dates, "rows": rows})
    return blocks

