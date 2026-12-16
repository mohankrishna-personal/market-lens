"""Import my trades and holdings: broker tradebooks, contract notes, CAS statements, any CSV/XLSX.

Two steps, like the statements import: `preview` reads the file, detects its layout, proposes a column
mapping I can correct and shows every row it would take or refuse (with the reason); `commit` writes the
rows. Rows are keyed so that importing the same file twice, or two overlapping files, adds nothing twice.
Refused rows are kept with their reason (`portfolio_import_rejects`) for review.

Privacy: the parsed file is held in memory between the two steps (never written to the cache), and a CAS
or contract-note password is used once to open the file and never stored.

Layouts:
* Zerodha Console tradebook (CSV/XLSX): symbol, isin, trade_date, exchange, segment, series, trade_type,
  auction, quantity, price, trade_id, order_id, order_execution_time.
* Groww stock order history (XLSX/CSV): stock name, symbol, ISIN, type, quantity, value, exchange,
  exchange order id, execution date and time, order status.
* Upstox trade book (CSV/XLSX): date, company, amount, exchange, segment, scrip code, instrument type,
  trade num, trade time, side, quantity, price.
* Contract notes: the common SEBI layout (order no., trade no., security description, buy/sell, quantity,
  gross rate, brokerage per unit, net rate, net total) as a PDF, CSV or XLSX; the levies in the obligation
  summary (STT, stamp duty, exchange and SEBI charges, GST) are spread over the trades by value.
* CAS: CAMS / KFintech (mutual-fund transactions) and NSDL / CDSL (demat holdings) PDFs, read with the
  open-source `casparser` library.
* Anything else with a header row: columns are matched by name and the mapping can be corrected.
The broker layouts are matched by their column names, so a renamed or reordered column still works.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
import re
import threading
import time
import uuid
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal

import openpyxl

from ..calc import portfolio as P
from ..db import duck, sqlite

FIELDS = ["date", "time", "symbol", "isin", "name", "side", "quantity", "price", "amount", "charges", "stt", "brokerage",
          "brokerage_per_unit", "exchange", "segment", "series", "trade_id", "order_id", "status"]
FIELD_LABELS = {
    "date": "Trade date", "time": "Trade time", "symbol": "Symbol / scrip code", "isin": "ISIN", "name": "Company or scheme name",
    "side": "Buy or sell", "quantity": "Quantity", "price": "Price per share", "amount": "Trade value",
    "charges": "Total charges", "stt": "STT", "brokerage": "Brokerage", "brokerage_per_unit": "Brokerage per unit",
    "exchange": "Exchange", "segment": "Segment", "series": "Series", "trade_id": "Trade number",
    "order_id": "Order number", "status": "Order status",
}

# Normalised header -> field. Normalising lower-cases and keeps letters and digits only.
SYNONYMS: dict[str, list[str]] = {
    "date": ["trade_date", "trade date", "date", "order date", "transaction date", "execution date", "trade dt",
             "execution date and time", "order execution date", "txn date", "deal date"],
    "time": ["order_execution_time", "trade time", "order time", "execution time", "trade timestamp"],
    "symbol": ["symbol", "tradingsymbol", "trading symbol", "scrip", "scrip code", "script", "scrip symbol", "ticker",
               "nse symbol", "stock symbol", "instrument", "security code"],
    "isin": ["isin", "isin code", "isin no", "isin number"],
    "name": ["stock name", "company", "company name", "security name", "scrip name", "security", "name", "stock",
             "security contract description", "security description", "scheme", "scheme name", "description"],
    "side": ["trade_type", "trade type", "type", "side", "buy sell", "buysell", "transaction type", "action", "b s",
             "buy b sell s", "bs", "txn type", "order type"],
    "quantity": ["quantity", "qty", "shares", "units", "traded qty", "trade quantity", "no of shares", "quantity traded"],
    "price": ["price", "rate", "trade price", "avg price", "average price", "gross rate", "trade rate", "execution price",
              "gross rate trade price per unit rs", "gross rate trade price per unit", "trade price per unit", "market rate"],
    "amount": ["value", "amount", "trade value", "total", "consideration", "gross amount", "turnover", "net total",
               "net total before levies rs", "net total before levies", "total value"],
    "charges": ["charges", "total charges", "brokerage and charges", "taxes and charges", "other charges"],
    "stt": ["stt", "securities transaction tax", "stt ctt"],
    "brokerage": ["brokerage", "total brokerage"],
    "brokerage_per_unit": ["brokerage per unit", "brokerage per unit rs"],
    "exchange": ["exchange", "exch", "exchange name"],
    "segment": ["segment", "instrument type", "product", "market type"],
    "series": ["series"],
    "trade_id": ["trade_id", "trade id", "trade no", "trade number", "trade num", "exchange trade id", "trade ref"],
    "order_id": ["order_id", "order id", "order no", "order number", "exchange order id", "order ref"],
    "status": ["order status", "status"],
}

ISIN_RE = re.compile(r"\b(IN[EF][0-9A-Z]{9})\b")
DERIVATIVE_RE = re.compile(r"(FUT|OPT|\d{2}[A-Z]{3}\d*(CE|PE|FUT)$|CE$|PE$)")
NON_EQUITY_SEGMENTS = ("FO", "F&O", "NFO", "BFO", "FUT", "OPT", "CDS", "CURRENCY", "COMMODITY", "MCX", "NCDEX", "DERIV",
                       "FUTURE", "OPTION", "COM")
SYMBOL_SUFFIX = re.compile(r"[-.\s](EQ|BE|BZ|SM|ST|NS|BO|NSE|BSE)$")
OTHER_FUND_WORDS = ("GOLD", "SILVER", "LIQUID", "GILT", "BOND", "SDL", "G-SEC", "GSEC", "DEBT", "MONEY MARKET", "OVERNIGHT",
                    "TREASURY", "CPSE BOND", "BHARAT BOND", "1D RATE")

_PENDING: dict[str, dict] = {}
_LOCK = threading.Lock()
PENDING_TTL = 3600


def norm(h) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").lower()).strip()


_SYN_INDEX = {norm(s): f for f, syns in SYNONYMS.items() for s in syns}


# ============================================================================ reading files

def _cell(v):
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return v
    return v


def read_tables(data: bytes, filename: str) -> list[dict]:
    """Every sheet (or the CSV) as {name, rows: list[list]}. Cells keep their Excel types."""
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        out = []
        for ws in wb.worksheets:
            rows = [[_cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
            out.append({"name": ws.title, "rows": [r for r in rows if any(c not in (None, "") for c in r)]})
        return out
    if name.endswith(".xls"):
        raise ValueError("Old .xls files cannot be read. Open the file in Excel or Numbers and save it as .xlsx or .csv.")
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("The file's text encoding is not recognised.")
    sample = text[:4000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
    return [{"name": "CSV", "rows": rows}]


def find_header(rows: list[list]) -> tuple[int, dict[str, int]] | None:
    """The first row (within 40) that names at least three of our fields, including a quantity and a side or price."""
    best = None
    for i, r in enumerate(rows[:40]):
        found: dict[str, int] = {}
        for j, c in enumerate(r):
            f = _SYN_INDEX.get(norm(c))
            if f and f not in found:
                found[f] = j
        if len(found) >= 3 and "quantity" in found and ({"side", "price", "amount"} & set(found)):
            if best is None or len(found) > len(best[1]):
                best = (i, found)
            if len(found) >= 6:
                break
    return best


def detect_kind(headers: list[str]) -> str:
    h = {norm(x) for x in headers}
    if {"trade date", "trade type", "trade id"} <= h or {"trade_date", "trade_type"} <= {str(x).strip().lower() for x in headers}:
        return "zerodha"
    if "execution date and time" in h and ("order status" in h or "exchange order id" in h):
        return "groww"
    if "trade num" in h and "side" in h and ("scrip code" in h or "company" in h):
        return "upstox"
    if any("security contract description" in x or x.startswith("buy b sell s") or "net rate per unit" in x for x in h):
        return "contract_note"
    return "file"


KIND_LABELS = {"zerodha": "Zerodha tradebook", "groww": "Groww order history", "upstox": "Upstox trade book",
               "contract_note": "Contract note", "file": "Trades file", "cas": "CAS statement"}


# ============================================================================ values

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _day_first(values: list) -> bool:
    """For d/m/y-or-m/d/y text, decide the order from the column: Indian files are day first unless proven otherwise."""
    for v in values:
        m = re.match(r"^\s*(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", str(v or ""))
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12:
                return True
            if b > 12:
                return False
    return True


def parse_date(v, day_first: bool = True) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, int | float) and 20000 < float(v) < 80000:       # an Excel serial date
        return date(1899, 12, 30) + timedelta(days=int(v))
    s = str(v).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"^(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{2,4})", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        return _mk(y, b, a) if day_first else _mk(y, a, b)
    m = re.match(r"^(\d{1,2})[\-/ ]?([A-Za-z]{3})[A-Za-z]*[\-/ ,]*(\d{2,4})", s)
    if m and m.group(2).lower() in MONTHS:
        y = int(m.group(3))
        return _mk(y + 2000 if y < 100 else y, MONTHS[m.group(2).lower()], int(m.group(1)))
    m = re.match(r"^([A-Za-z]{3})[A-Za-z]*[\s\-]+(\d{1,2}),?\s+(\d{4})", s)
    if m and m.group(1).lower() in MONTHS:
        return _mk(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    return None


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_time(v) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.strftime("%H:%M:%S")
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?", str(v))
    if not m:
        return None
    h = int(m.group(1)) % 24
    if m.group(4):
        h = h % 12 + (12 if m.group(4).lower() == "pm" else 0)
    return f"{h:02d}:{m.group(2)}:{m.group(3) or '00'}"


def parse_side(v, qty: Decimal | None = None) -> str | None:
    s = norm(v)
    if s in ("b", "buy", "purchase", "bought", "buy b", "p", "long"):
        return "buy"
    if s in ("s", "sell", "sale", "sold", "sell s", "short"):
        return "sell"
    if s.startswith("buy") or s.startswith("purchase"):
        return "buy"
    if s.startswith("sell") or s.startswith("sale") or s.startswith("redemption"):
        return "sell"
    if not s and qty is not None:
        return "sell" if qty < 0 else "buy" if qty > 0 else None
    return None


# ============================================================================ securities

class Resolver:
    """Map a row's ISIN, symbol, scrip code or name to a current ISIN in the security master."""

    def __init__(self):
        self.cache: dict[tuple, tuple[str | None, str | None, str]] = {}
        self._names: dict[str, str] | None = None

    def names(self) -> dict[str, str]:
        if self._names is None:
            rows = duck.rows("SELECT isin, name FROM securities WHERE name IS NOT NULL")
            self._names = {}
            for r in rows:
                self._names.setdefault(self.clean_name(r["name"]), r["isin"])
        return self._names

    @staticmethod
    def clean_name(n: str) -> str:
        s = norm(n)
        s = re.sub(r"\b(limited|ltd|the|co|company|corporation|corp|inc|india|of|and)\b", " ", s)
        return re.sub(r"\s+", " ", s).strip()

    def __call__(self, isin: str | None, symbol: str | None, name: str | None) -> tuple[str | None, str | None, str]:
        """(isin, how it was found or why not, a confidence: exact | name | none)."""
        key = (isin, symbol, name)
        if key in self.cache:
            return self.cache[key]
        from ..services.company import resolve_id

        out: tuple[str | None, str | None, str] = (None, "Not found in the security master.", "none")
        cand_isin = (isin or "").strip().upper()
        if not cand_isin and name:
            m = ISIN_RE.search(name.upper())
            cand_isin = m.group(1) if m else ""
        if cand_isin and ISIN_RE.fullmatch(cand_isin):
            hit = resolve_id(cand_isin)
            if hit:
                out = (hit, "ISIN" if hit == cand_isin else f"ISIN {cand_isin} is now {hit}", "exact")
            elif cand_isin.startswith("INF"):
                out = (cand_isin, "Mutual-fund ISIN", "exact")
        if out[0] is None and symbol:
            s = str(symbol).strip().upper()
            if isinstance(symbol, float) and symbol.is_integer():
                s = str(int(symbol))
            s = SYMBOL_SUFFIX.sub("", s).strip()
            hit = resolve_id(s) if s else None
            if hit:
                out = (hit, "symbol", "exact")
        if out[0] is None and name:
            cleaned = self.clean_name(re.sub(r"[-/]\s*(IN[EF][0-9A-Z]{9}).*$", "", name))
            names = self.names()
            if cleaned in names:
                out = (names[cleaned], "company name", "exact")
            else:
                close = difflib.get_close_matches(cleaned, list(names), n=1, cutoff=0.93)
                if close:
                    out = (names[close[0]], f"closest company name ({close[0]}): check it", "name")
        self.cache[key] = out
        return out


def asset_of(isin: str, fund_type: str | None = None) -> str:
    """equity | equity_fund | other_fund, for the holding-period and tax rules. A fund outside the exchange's
    security master is classed by AMFI's scheme category when its NAVs are stored, else by the CAS's fund type."""
    if isin.startswith("INE"):
        return "equity"
    sec = duck.one("SELECT instrument, name FROM securities WHERE isin = ?", [isin])
    if sec and sec["instrument"] == "etf":
        nm = (sec["name"] or "").upper()
        return "other_fund" if any(w in nm for w in OTHER_FUND_WORDS) else "equity"
    if sec:
        return "equity"
    from ..services import mf_nav

    by_category = mf_nav.is_equity_category(*mf_nav.category_of(isin))
    if by_category is not None:
        return "equity_fund" if by_category else "other_fund"
    if fund_type:
        return "equity_fund" if str(fund_type).upper().startswith("EQUITY") else "other_fund"
    return "other_fund"


# ============================================================================ rows -> trades

def _mapping_from(header: list, found: dict[str, int]) -> dict[str, str]:
    return {f: str(header[j]) for f, j in found.items()}


def rows_to_trades(header: list, body: list[list], mapping: Mapping[str, str | None], kind: str, start_row: int = 1,
                   resolver: Resolver | None = None) -> tuple[list[dict], list[dict]]:
    """Apply a column mapping {field: column name}. Returns (accepted trades, refused rows with reasons)."""
    resolver = resolver or Resolver()
    idx = {str(h): j for j, h in enumerate(header)}
    col = {f: idx.get(c) for f, c in mapping.items() if c is not None and c in idx}
    if "quantity" not in col:
        raise ValueError("Choose the column that holds the quantity.")
    if "date" not in col:
        raise ValueError("Choose the column that holds the trade date.")
    if not ({"isin", "symbol", "name"} & set(col)):
        raise ValueError("Choose a column that identifies the security (ISIN, symbol or name).")
    date_col: int = col["date"]  # type: ignore[assignment]
    day_first = _day_first([r[date_col] for r in body if date_col < len(r)])
    trades: list[dict] = []
    rejects: list[dict] = []
    occurrences: Counter = Counter()

    def get(r, f):
        j = col.get(f)
        return r[j] if j is not None and j < len(r) else None

    for n, r in enumerate(body):
        raw = {str(header[j]): (r[j].isoformat() if isinstance(r[j], date | datetime) else r[j])
               for j in range(min(len(header), len(r))) if r[j] not in (None, "")}
        row_no = start_row + n + 1

        def refuse(reason: str, raw=raw, row_no=row_no) -> None:
            rejects.append({"row": row_no, "raw": raw, "reason": reason})

        status = norm(get(r, "status"))
        if status and status not in ("executed", "complete", "completed", "traded", "success", "filled"):
            refuse(f"Order status is '{get(r, 'status')}', not executed.")
            continue
        seg = str(get(r, "segment") or "").upper().strip()
        symbol = get(r, "symbol")
        sym_text = str(symbol or "").upper().strip()
        if seg and any(seg == s or seg.startswith(s) for s in NON_EQUITY_SEGMENTS):
            refuse(f"Segment '{get(r, 'segment')}': only cash-market shares, ETFs and mutual funds are tracked.")
            continue
        if sym_text and DERIVATIVE_RE.search(sym_text.replace(" ", "")) and not ISIN_RE.search(str(get(r, "isin") or "")):
            if re.search(r"\d", sym_text):
                refuse(f"'{symbol}' looks like a futures or options contract: only cash-market trades are tracked.")
                continue
        d = parse_date(get(r, "date"), day_first)
        if d is None:
            refuse(f"Trade date '{get(r, 'date')}' is not a date.")
            continue
        if d > date.today() + timedelta(days=1):
            refuse(f"Trade date {d.isoformat()} is in the future.")
            continue
        qty = P.dec(get(r, "quantity"))
        if qty is None or qty == 0:
            refuse(f"Quantity '{get(r, 'quantity')}' is missing or zero.")
            continue
        side = parse_side(get(r, "side"), qty) if "side" in col else ("sell" if qty < 0 else "buy")
        if side is None:
            refuse(f"'{get(r, 'side')}' is neither a buy nor a sell.")
            continue
        qty = abs(qty)
        price = P.dec(get(r, "price"))
        amount = P.dec(get(r, "amount"))
        if (price is None or price == 0) and amount is not None and amount != 0:
            price = abs(amount) / qty
        if price is None or price <= 0:
            refuse(f"Price '{get(r, 'price')}' is missing or not positive.")
            continue
        name = get(r, "name")
        isin_raw = get(r, "isin")
        isin, how, conf = resolver(str(isin_raw).strip() if isin_raw else None,
                                   symbol if symbol not in (None, "") else None, str(name) if name else None)
        if isin is None:
            refuse(f"Security not recognised ({isin_raw or symbol or name}).")
            continue
        charges = P.dec(get(r, "charges")) or Decimal(0)
        stt = P.dec(get(r, "stt")) or Decimal(0)
        brokerage = P.dec(get(r, "brokerage"))
        bpu = P.dec(get(r, "brokerage_per_unit"))
        if bpu is not None and brokerage is None:
            brokerage = abs(bpu) * qty
        if "charges" not in col:
            charges = (brokerage or Decimal(0)) + stt
        elif stt > charges:
            charges += stt
        trade_id = get(r, "trade_id")
        order_id = get(r, "order_id")
        exchange = str(get(r, "exchange") or "").strip().upper() or None
        t = parse_time(get(r, "time")) or (parse_time(get(r, "date")) if isinstance(get(r, "date"), str | datetime) else None)
        tid = str(int(trade_id) if isinstance(trade_id, float) and trade_id.is_integer() else trade_id).strip() if trade_id not in (None, "") else ""
        oid = str(int(order_id) if isinstance(order_id, float) and order_id.is_integer() else order_id).strip() if order_id not in (None, "") else ""
        if tid:
            key = f"t|{d.isoformat()}|{exchange or ''}|{tid}|{isin}|{side}"
        else:
            base = f"r|{d.isoformat()}|{isin}|{side}|{qty.normalize()}|{price.normalize()}|{oid}|{t or ''}"
            occurrences[base] += 1
            key = f"{base}|{occurrences[base]}"
        trades.append({
            "row": row_no, "isin": isin, "asset": asset_of(isin), "kind": side, "trade_date": d.isoformat(),
            "trade_time": t, "quantity": P.plain(qty), "price": P.plain(price),
            "charges": P.plain(abs(charges)), "stt": P.plain(abs(stt)), "exchange": exchange,
            "symbol_raw": str(symbol or name or isin_raw or "")[:80], "source_ref": tid or oid or None,
            "dedup_key": hashlib.sha1(key.encode()).hexdigest(), "matched_by": how, "confidence": conf,
        })
    return trades, rejects


# ============================================================================ contract-note PDF

TRADE_LINE = re.compile(
    r"(?P<order>\d{6,})\s+(?P<otime>\d{1,2}:\d{2}(?::\d{2})?)\s+(?P<trade>\d{4,})\s+(?P<ttime>\d{1,2}:\d{2}(?::\d{2})?)\s+"
    r"(?P<desc>.+?)\s+(?P<side>B|S|BUY|SELL|Buy|Sell)\s+(?P<qty>-?[\d,]+(?:\.\d+)?)\s+(?P<rate>[\d,]+\.\d+)\s+"
    r"(?P<nums>(?:\(?-?[\d,]+\.\d+\)?\s*)+)$")
TRADE_DATE = re.compile(r"Trade\s*Date\s*[:\-]?\s*([0-9]{1,2}[\-/ .][A-Za-z0-9]{2,9}[\-/ .][0-9]{2,4})", re.I)
LEVIES = {
    "stt": re.compile(r"^(Securities\s+Transaction\s+Tax|STT)\b", re.I),
    "stamp": re.compile(r"^Stamp\s+Duty", re.I),
    "exchange": re.compile(r"^Exchange\s+Transaction\s+Charges|^Transaction\s+Charges", re.I),
    "clearing": re.compile(r"^Clearing\s+Charges", re.I),
    "sebi": re.compile(r"^SEBI\s+(Turnover\s+)?Fees?", re.I),
    "gst": re.compile(r"^(CGST|SGST|IGST|UTGST|GST)\b", re.I),
    "brokerage": re.compile(r"^(Taxable\s+value\s+of\s+supply|Brokerage)", re.I),
}
NUMBER = re.compile(r"\(?-?[\d,]+\.\d+\)?")


def pdf_lines(data: bytes, password: str | None) -> list[str]:
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(data, password=password or None)
    except pdfium.PdfiumError as exc:
        msg = str(exc).lower()
        if "password" in msg:
            raise ValueError("This PDF is password-protected. Type its password (it is used once and not kept).") from exc
        raise ValueError(f"This PDF could not be opened: {exc}") from exc
    lines: list[str] = []
    try:
        for page in doc:
            tp = page.get_textpage()
            text = tp.get_text_range()
            lines += [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    finally:
        doc.close()
    return [ln for ln in lines if ln]


def contract_note_from_lines(lines: list[str], resolver: Resolver | None = None) -> tuple[list[dict], list[dict], dict]:
    """Trades and levies from the text of a contract note in the common SEBI layout."""
    resolver = resolver or Resolver()
    trade_day = None
    for ln in lines:
        m = TRADE_DATE.search(ln)
        if m:
            trade_day = parse_date(m.group(1))
            if trade_day:
                break
    raw_trades = []
    for ln in lines:
        m = TRADE_LINE.search(ln)
        if m:
            raw_trades.append(m)
    levies: dict[str, Decimal] = {k: Decimal(0) for k in LEVIES}
    for ln in lines:
        for k, rx in LEVIES.items():
            if rx.search(ln):
                nums = NUMBER.findall(ln)
                if nums:
                    v = P.dec(nums[-1])
                    if v is not None:
                        levies[k] += abs(v)
                break
    if trade_day is None:
        return [], [{"row": None, "raw": {}, "reason": "No trade date found in the contract note."}], levies
    header = ["order", "trade", "time", "description", "side", "quantity", "rate", "brokerage per unit"]
    body = []
    for m in raw_trades:
        nums = NUMBER.findall(m.group("nums"))
        bpu = nums[0] if len(nums) >= 3 else None
        body.append([m.group("order"), m.group("trade"), m.group("ttime"), m.group("desc"), m.group("side"),
                     m.group("qty"), m.group("rate"), bpu])
    if not body:
        return [], [{"row": None, "raw": {}, "reason": "No trade lines in the common contract-note layout were found."}], levies
    mapping = {"order_id": "order", "trade_id": "trade", "time": "time", "name": "description", "side": "side",
               "quantity": "quantity", "price": "rate", "brokerage_per_unit": "brokerage per unit"}
    for row in body:
        row.insert(0, trade_day.isoformat())
    header = ["date", *header]
    mapping["date"] = "date"
    trades, rejects = rows_to_trades(header, body, mapping, "contract_note", start_row=0, resolver=resolver)
    spread_levies(trades, levies)
    return trades, rejects, {k: str(v) for k, v in levies.items()}


def spread_levies(trades: list[dict], levies: dict[str, Decimal]) -> None:
    """Spread the note's statutory levies over its trades in proportion to their value (STT kept apart)."""
    if not trades:
        return
    values = [(P.dec(t["price"]) or Decimal(0)) * (P.dec(t["quantity"]) or Decimal(0)) for t in trades]
    total = sum(values, Decimal(0))
    if total <= 0:
        return
    per_unit_brokerage = sum((P.dec(t["charges"]) or Decimal(0) for t in trades), Decimal(0))
    other = levies["stamp"] + levies["exchange"] + levies["clearing"] + levies["sebi"] + levies["gst"]
    if per_unit_brokerage == 0:
        other += levies["brokerage"]
    for t, v in zip(trades, values, strict=False):
        share = v / total
        stt = levies["stt"] * share
        extra = other * share
        t["stt"] = str(P.money(stt))
        t["charges"] = str(P.money((P.dec(t["charges"]) or Decimal(0)) + extra + stt))


# ============================================================================ CAS

CAS_BUY = {"PURCHASE", "PURCHASE_SIP", "SWITCH_IN", "SWITCH_IN_MERGER", "DIVIDEND_REINVEST", "GIFT_IN", "TRANSMISSION_IN"}
CAS_SELL = {"REDEMPTION", "SWITCH_OUT", "SWITCH_OUT_MERGER", "GIFT_OUT", "TRANSMISSION_OUT"}


def read_cas(data: bytes, password: str | None) -> dict:
    import casparser

    if not password:
        raise ValueError("A CAS PDF is password-protected (usually your PAN in capitals). Type it to open the file; "
                         "it is used once and not kept.")
    try:
        out = casparser.read_cas_pdf(io.BytesIO(data), password, output="json")
    except Exception as exc:  # casparser raises its own error types; show the message plainly
        msg = str(exc)
        if "password" in msg.lower() or "incorrect" in msg.lower():
            raise ValueError("The password did not open this CAS.") from exc
        raise ValueError(f"This CAS could not be read: {msg}") from exc
    return json.loads(out) if isinstance(out, str) else out


def cas_to_trades(cas: dict, resolver: Resolver | None = None) -> tuple[list[dict], list[dict], dict]:
    """casparser's output (CAMS/KFintech or NSDL/CDSL) -> our trades. Returns (trades, refused, summary)."""
    resolver = resolver or Resolver()
    trades: list[dict] = []
    rejects: list[dict] = []
    occ: Counter = Counter()
    file_type = cas.get("file_type")
    period = cas.get("statement_period") or {}
    summary = {"file_type": file_type, "period": period, "cas_type": cas.get("cas_type")}

    def add(isin, asset, kind, d, qty, price, name, ref, charges="0", stt="0"):
        base = f"cas|{ref}|{isin}|{d}|{kind}|{qty}|{price}"
        occ[base] += 1
        trades.append({"row": None, "isin": isin, "asset": asset, "kind": kind, "trade_date": d, "trade_time": None,
                       "quantity": qty, "price": price, "charges": charges, "stt": stt, "exchange": None,
                       "symbol_raw": (name or isin)[:80], "source_ref": ref,
                       "dedup_key": hashlib.sha1(f"{base}|{occ[base]}".encode()).hexdigest(), "matched_by": "CAS", "confidence": "exact"})

    if "folios" in cas:      # CAMS / KFintech
        for folio in cas.get("folios") or []:
            for sch in folio.get("schemes") or []:
                isin = (sch.get("isin") or "").strip().upper()
                name = sch.get("scheme")
                if not ISIN_RE.fullmatch(isin):
                    rejects.append({"row": None, "raw": {"scheme": name, "folio": folio.get("folio")},
                                    "reason": "The scheme has no ISIN in the statement: add it by hand."})
                    continue
                asset = asset_of(isin, sch.get("type") or "")
                txns = sch.get("transactions") or []
                ref = f"{folio.get('folio')}"
                extra: dict[tuple[str, str], dict[str, Decimal]] = {}
                for tx in txns:
                    ttype = tx.get("type")
                    d = str(tx.get("date"))[:10]
                    if ttype == "STAMP_DUTY_TAX":
                        extra.setdefault((d, "buy"), {"charges": Decimal(0), "stt": Decimal(0)})["charges"] += abs(P.dec(tx.get("amount")) or Decimal(0))
                    elif ttype == "STT_TAX":
                        e = extra.setdefault((d, "sell"), {"charges": Decimal(0), "stt": Decimal(0)})
                        v = abs(P.dec(tx.get("amount")) or Decimal(0))
                        e["charges"] += v
                        e["stt"] += v
                for tx in txns:
                    ttype = tx.get("type")
                    d = str(tx.get("date"))[:10]
                    units = P.dec(tx.get("units"))
                    amount = P.dec(tx.get("amount"))
                    nav = P.dec(tx.get("nav"))
                    if ttype in ("STAMP_DUTY_TAX", "STT_TAX"):
                        continue
                    if ttype == "TDS_TAX":
                        continue          # tax withheld from a payout: not a trade
                    if ttype == "DIVIDEND_PAYOUT":
                        if amount:
                            add(isin, asset, "dividend", d, "1", str(abs(amount)), name, ref)
                        continue
                    if ttype == "BONUS" and units:
                        add(isin, asset, "bonus", d, str(abs(units)), "0", name, ref)
                        continue
                    if ttype in CAS_BUY or ttype in CAS_SELL:
                        if not units or units == 0:
                            rejects.append({"row": None, "raw": tx | {"scheme": name}, "reason": "No units on this line."})
                            continue
                        kind = "buy" if ttype in CAS_BUY else "sell"
                        price = nav if nav and nav > 0 else (abs(amount) / abs(units) if amount else None)
                        if price is None:
                            rejects.append({"row": None, "raw": tx | {"scheme": name}, "reason": "No NAV or amount on this line."})
                            continue
                        e = extra.pop((d, kind), {"charges": Decimal(0), "stt": Decimal(0)})
                        add(isin, asset, kind, d, P.plain(abs(units)), P.plain(price), name, ref,
                            str(e["charges"]), str(e["stt"]))
                        continue
                    rejects.append({"row": None, "raw": {k: v for k, v in tx.items() if v is not None} | {"scheme": name},
                                    "reason": f"'{ttype}' lines ({tx.get('description')}) are not taken in automatically."})
                if not txns:
                    close = P.dec(sch.get("close"))
                    val = sch.get("valuation") or {}
                    cost = P.dec(val.get("cost"))
                    if close and close > 0:
                        add(isin, asset, "opening", str(val.get("date") or period.get("to"))[:10], P.plain(close),
                            P.plain(cost / close) if cost else None, name, ref)
    else:                     # NSDL / CDSL demat
        as_of = parse_date(period.get("to")) or date.today()
        for acct in cas.get("accounts") or []:
            ref = f"{acct.get('dp_id') or ''}{acct.get('client_id') or ''}"
            for eq in acct.get("equities") or []:
                isin = (eq.get("isin") or "").upper()
                qty = P.dec(eq.get("num_shares"))
                if not qty or qty <= 0:
                    continue
                hit, how, _ = resolver(isin, eq.get("symbol"), eq.get("name"))
                if hit is None:
                    rejects.append({"row": None, "raw": eq, "reason": "Security not recognised."})
                    continue
                add(hit, asset_of(hit), "opening", as_of.isoformat(), P.plain(qty), None, eq.get("name"), ref)
            for mf in acct.get("mutual_funds") or []:
                isin = (mf.get("isin") or "").upper()
                qty = P.dec(mf.get("balance"))
                if not qty or qty <= 0 or not ISIN_RE.fullmatch(isin):
                    continue
                avg = P.dec(mf.get("avg_cost"))
                add(isin, asset_of(isin, mf.get("type") or ""), "opening", as_of.isoformat(), P.plain(qty),
                    P.plain(avg) if avg else None, mf.get("name"), ref)
            for b in acct.get("bonds") or []:
                rejects.append({"row": None, "raw": b, "reason": "Bonds are not tracked in portfolios."})
        summary["note"] = ("A demat CAS lists holdings, not trades: each holding comes in as an opening balance on the "
                           "statement date with its cost unknown. Enter the purchase price on the Transactions tab to see gains.")
    return trades, rejects, summary


# ============================================================================ preview and commit

def _store(payload: dict) -> str:
    token = uuid.uuid4().hex
    now = time.time()
    with _LOCK:
        for k in [k for k, v in _PENDING.items() if now - v["at"] > PENDING_TTL]:
            _PENDING.pop(k, None)
        _PENDING[token] = payload | {"at": now}
    return token


def _get(token: str) -> dict:
    with _LOCK:
        p = _PENDING.get(token)
    if p is None or time.time() - p["at"] > PENDING_TTL:
        raise ValueError("This import has expired. Choose the file again.")
    return p


def _view(trades: list[dict], rejects: list[dict]) -> dict:
    isins = sorted({t["isin"] for t in trades})
    names = {r["isin"]: r for r in duck.rows(
        "SELECT isin, nse_symbol, bse_code, name FROM securities WHERE isin IN (SELECT unnest(?))", [isins])} if isins else {}
    rows = []
    for t in trades:
        s = names.get(t["isin"], {})
        rows.append(t | {"symbol": s.get("nse_symbol") or s.get("bse_code") or t["symbol_raw"], "name": s.get("name") or t["symbol_raw"]})
    by_kind = Counter(t["kind"] for t in trades)
    dates = sorted(t["trade_date"] for t in trades)
    return {"rows": rows[:500], "rows_total": len(rows), "rejects": rejects[:500], "rejects_total": len(rejects),
            "by_kind": dict(by_kind), "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None,
            "securities": len(isins), "name_matches": sum(1 for t in trades if t.get("confidence") == "name")}


def preview(data: bytes, filename: str, password: str | None = None, kind: str | None = None) -> dict:
    """Read a file and show what would be imported. `kind` = 'cas' or 'contract_note' forces that reader."""
    sha = hashlib.sha256(data).hexdigest()
    lower = filename.lower()
    is_pdf = data[:5] == b"%PDF-" or lower.endswith(".pdf")
    resolver = Resolver()
    if is_pdf:
        if kind == "contract_note":
            trades, rejects, levies = contract_note_from_lines(pdf_lines(data, password), resolver)
            token = _store({"kind": "contract_note", "trades": trades, "rejects": rejects, "filename": filename, "sha": sha,
                            "mapping": None, "levies": levies})
            return {"token": token, "kind": "contract_note", "kind_label": KIND_LABELS["contract_note"], "filename": filename,
                    "levies": levies, "mapping": None, **_view(trades, rejects)}
        cas = read_cas(data, password)
        trades, rejects, summary = cas_to_trades(cas, resolver)
        token = _store({"kind": "cas", "trades": trades, "rejects": rejects, "filename": filename, "sha": sha,
                        "mapping": None, "summary": summary})
        return {"token": token, "kind": "cas", "kind_label": KIND_LABELS["cas"], "filename": filename, "cas": summary,
                "mapping": None, **_view(trades, rejects)}
    tables = read_tables(data, filename)
    for t in tables:
        found = find_header(t["rows"])
        if found:
            hi, cols = found
            header = [str(c) if c is not None else f"Column {j + 1}" for j, c in enumerate(t["rows"][hi])]
            body = t["rows"][hi + 1:]
            detected = detect_kind(header)
            mapping = _mapping_from(header, cols)
            if "price" in mapping and "amount" in mapping and detected == "groww":
                mapping.pop("price")         # Groww's "value" is the trade value: price comes from value / quantity
            trades, rejects = rows_to_trades(header, body, mapping, detected, start_row=hi + 1, resolver=resolver)
            token = _store({"kind": detected, "header": header, "body": body, "start": hi + 1, "filename": filename,
                            "sha": sha, "mapping": mapping, "trades": trades, "rejects": rejects})
            return {"token": token, "kind": detected, "kind_label": KIND_LABELS[detected], "filename": filename,
                    "sheet": t["name"], "header_row": hi + 1, "columns": header, "mapping": mapping,
                    "fields": [{"key": f, "label": FIELD_LABELS[f]} for f in FIELDS], **_view(trades, rejects)}
    raise ValueError("No header row with a quantity and a buy/sell or price column was found. The file needs one row of "
                     "column names (for example Date, Symbol, Buy/Sell, Quantity, Price).")


def remap(token: str, mapping: dict[str, str | None]) -> dict:
    p = _get(token)
    if "header" not in p:
        raise ValueError("This file's layout is fixed; there is no column mapping to change.")
    clean = {f: c for f, c in mapping.items() if f in FIELDS and c}
    trades, rejects = rows_to_trades(p["header"], p["body"], clean, p["kind"], start_row=p["start"])
    with _LOCK:
        p.update(mapping=clean, trades=trades, rejects=rejects, at=time.time())
    return {"token": token, "kind": p["kind"], "kind_label": KIND_LABELS[p["kind"]], "filename": p["filename"],
            "columns": p["header"], "mapping": clean, "fields": [{"key": f, "label": FIELD_LABELS[f]} for f in FIELDS],
            **_view(trades, rejects)}


def commit(token: str, portfolio_id: int, broker: str | None = None) -> dict:
    p = _get(token)
    if not sqlite.query("SELECT 1 FROM portfolios WHERE id = ?", (portfolio_id,)):
        raise ValueError("No such portfolio.")
    kind = p["kind"]
    source = f"import:{kind}"
    now = sqlite.utcnow()
    c = sqlite.conn()
    cur = c.execute(
        "INSERT INTO portfolio_imports (portfolio_id, kind, filename, file_sha256, rows_total, mapping, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (portfolio_id, kind, p["filename"], p["sha"], len(p["trades"]) + len(p["rejects"]),
         json.dumps(p.get("mapping")) if p.get("mapping") else None, json.dumps(p.get("summary") or p.get("levies") or {}), now))
    import_id = cur.lastrowid
    added = dup = 0
    for t in p["trades"]:
        cur = c.execute(
            "INSERT OR IGNORE INTO portfolio_txns (portfolio_id, isin, asset, kind, trade_date, trade_time, quantity, price, "
            "charges, stt, exchange, broker, symbol_raw, source, source_ref, import_id, dedup_key, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (portfolio_id, t["isin"], t["asset"], t["kind"], t["trade_date"], t["trade_time"], t["quantity"], t["price"],
             t["charges"], t["stt"], t["exchange"], broker or KIND_LABELS.get(kind), t["symbol_raw"], source, t["source_ref"],
             import_id, t["dedup_key"], now, now))
        if cur.rowcount:
            added += 1
        else:
            dup += 1
    for r in p["rejects"]:
        c.execute("INSERT INTO portfolio_import_rejects (import_id, row_no, raw, reason) VALUES (?, ?, ?, ?)",
                  (import_id, r.get("row"), json.dumps(r.get("raw"), default=str), r["reason"]))
    c.execute("UPDATE portfolio_imports SET rows_added = ?, rows_duplicate = ?, rows_rejected = ? WHERE id = ?",
              (added, dup, len(p["rejects"]), import_id))
    c.execute("UPDATE portfolios SET updated_at = ? WHERE id = ?", (now, portfolio_id))
    c.commit()
    with _LOCK:
        _PENDING.pop(token, None)
    return {"import_id": import_id, "added": added, "duplicates": dup, "rejected": len(p["rejects"]), "kind": kind}
