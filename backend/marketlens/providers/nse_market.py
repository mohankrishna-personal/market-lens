"""NSE market reports for Market Pulse: participant-wise open interest, the F&O bhavcopy (option open
interest only), FII/DII cash, surveillance lists, large deals, IPOs, holidays, forward corporate actions,
insider-trading and takeover disclosures. Plus MoSPI's official IIP series.

Parsers take bytes or decoded JSON and return plain rows, so they are tested offline against the real
responses in fixtures/nse/market. Nothing here writes to a database. Use is polite and goes through the
shared client (about one request a second per host); a 403 is respected.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from urllib.parse import quote

import pandas as pd

from .. import config
from .base import ProviderInfo
from .http import PoliteClient, client
from .nse import MONTHS
from .nse_filings import parse_day, parse_ts, safe_link

INFO = ProviderInfo(
    key="nse_market",
    name="NSE market reports (participant OI, F&O bhavcopy, FII/DII, ASM/GSM, deals, IPOs, holidays)",
    licence="official exchange reports",
    freshness="end-of-day",
    capabilities=["flows", "derivatives_oi", "surveillance", "deals", "ipo", "holidays", "insider", "sast"],
)

MOSPI_INFO = ProviderInfo(
    key="mospi", name="MoSPI official statistics API (IIP)", licence="official statistics", freshness="monthly",
    capabilities=["macro"],
)


def _ep() -> dict:
    return config.endpoints()["nse"]["market"]


def url(key: str, day: date | None = None, **fields) -> str:
    template = _ep()[key]
    values = {"archives": config.endpoints()["nse"]["archives"], "api": config.endpoints()["nse"]["filings"]["api"]}
    if day is not None:
        values.update(ddmmyyyy=day.strftime("%d%m%Y"), yyyymmdd=day.strftime("%Y%m%d"), yyyy=day.strftime("%Y"),
                      MON=MONTHS[day.month - 1], dd=day.strftime("%d"))
    values.update({k: quote(str(v), safe="") for k, v in fields.items()})
    return template.format(**values)


def mospi_url(key: str, **fields) -> str:
    return config.endpoints()["mospi"][key].format(**{k: quote(str(v), safe="") for k, v in fields.items()})


def _num(text) -> float | None:
    if text is None:
        return None
    s = str(text).replace(",", "").strip()
    if s in ("", "-", "NA", "N.A.", "null", "None"):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _int(text) -> int | None:
    v = _num(text)
    return int(round(v)) if v is not None else None


def _text(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s if s and s not in ("-", "null", "None", "NA") else None


def row_id(*parts) -> str:
    return hashlib.sha1("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()[:20]


# ----------------------------------------------------------------------------- participant-wise open interest

PARTICIPANT_COLUMNS = {
    "future index long": "fut_idx_long", "future index short": "fut_idx_short",
    "future stock long": "fut_stk_long", "future stock short": "fut_stk_short",
    "option index call long": "opt_idx_call_long", "option index put long": "opt_idx_put_long",
    "option index call short": "opt_idx_call_short", "option index put short": "opt_idx_put_short",
    "option stock call long": "opt_stk_call_long", "option stock put long": "opt_stk_put_long",
    "option stock call short": "opt_stk_call_short", "option stock put short": "opt_stk_put_short",
    "total long contracts": "total_long", "total short contracts": "total_short",
}
PARTICIPANTS = ("Client", "DII", "FII", "Pro", "TOTAL")
_TITLE_DATE = re.compile(r"as on\s+([A-Za-z]{3})\s*(\d{1,2})\s*,\s*(\d{4})", re.I)


def parse_participant_oi(data: bytes) -> tuple[date | None, list[dict], list[str]]:
    """The fao_participant_oi file: a title line with the date, a header, then Client/DII/FII/Pro/TOTAL.

    Returns (as_of, rows, problems). A file whose participants do not add up to its TOTAL row is reported
    as a problem (the caller quarantines it) instead of being stored.
    """
    text = data.decode("latin-1")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    problems: list[str] = []
    as_of = None
    if lines:
        m = _TITLE_DATE.search(lines[0])
        if m:
            try:
                as_of = datetime.strptime(f"{m.group(1).title()} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
            except ValueError:
                as_of = None
    header_at = next((i for i, ln in enumerate(lines) if ln.lower().startswith("client type")), None)
    if header_at is None:
        return as_of, [], ["no header row"]
    reader = csv.reader(io.StringIO("\n".join(lines[header_at:])))
    header = [re.sub(r"\s+", " ", h).strip().lower() for h in next(reader)]
    keys = [PARTICIPANT_COLUMNS.get(h) for h in header]
    rows: list[dict] = []
    for rec in reader:
        if not rec or not rec[0].strip():
            continue
        who = rec[0].strip()
        if who.upper() == "TOTAL":
            who = "TOTAL"
        if who not in PARTICIPANTS:
            continue
        row: dict = {"participant": who}
        for k, v in zip(keys[1:], rec[1:], strict=False):
            if k:
                row[k] = _int(v)
        rows.append(row)
    if {r["participant"] for r in rows} != set(PARTICIPANTS):
        problems.append("participants missing: " + ", ".join(sorted(set(PARTICIPANTS) - {r["participant"] for r in rows})))
    else:
        total = next(r for r in rows if r["participant"] == "TOTAL")
        for col in PARTICIPANT_COLUMNS.values():
            parts = [r.get(col) for r in rows if r["participant"] != "TOTAL"]
            if None in parts or total.get(col) is None:
                problems.append(f"{col}: a value is not a number")
                continue
            gap = abs(sum(parts) - total[col])      # type: ignore[arg-type, operator]
            # NSE rounds each participant's contracts: the rows can miss the TOTAL by a contract or two.
            if gap > max(5, 0.001 * abs(total[col])):     # type: ignore[arg-type]
                problems.append(f"{col}: participants add up to {sum(parts)}, TOTAL says {total[col]}")  # type: ignore[arg-type]
    return as_of, rows, problems


# ----------------------------------------------------------------------------- F&O bhavcopy: option open interest

def _read_zip_csv(data: bytes) -> pd.DataFrame:
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            data = zf.read(zf.namelist()[0])
    df = pd.read_csv(io.BytesIO(data), dtype="string", skipinitialspace=True, encoding="latin-1", on_bad_lines="skip")
    df.columns = [str(c).strip() for c in df.columns]
    return df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]


def parse_fo_oi(data: bytes, day: date) -> pd.DataFrame:
    """Index-derivative open interest per underlying from one F&O bhavcopy (UDiFF or legacy format).

    Returns one row per underlying: call_oi and put_oi over all expiries, the same for the nearest expiry,
    and futures open interest. Rows dated other than `day` are dropped.
    """
    raw = _read_zip_csv(data)
    if {"FinInstrmTp", "TckrSymb", "OptnTp", "OpnIntrst"}.issubset(raw.columns):
        df = pd.DataFrame({
            "date": pd.to_datetime(raw["TradDt"], errors="coerce").dt.date,
            "kind": raw["FinInstrmTp"].str.strip().map({"IDO": "option", "IDF": "future"}),
            "underlying": raw["TckrSymb"].str.strip(),
            "expiry": pd.to_datetime(raw["XpryDt"], errors="coerce").dt.date,
            "opt": raw["OptnTp"].str.strip(),
            "oi": pd.to_numeric(raw["OpnIntrst"].str.replace(",", ""), errors="coerce"),
        })
        unit = "open interest (quantity), UDiFF F&O bhavcopy"
    elif {"INSTRUMENT", "SYMBOL", "OPTION_TYP", "OPEN_INT"}.issubset(raw.columns):
        df = pd.DataFrame({
            "date": pd.to_datetime(raw["TIMESTAMP"], format="%d-%b-%Y", errors="coerce").dt.date,
            "kind": raw["INSTRUMENT"].str.strip().map({"OPTIDX": "option", "FUTIDX": "future"}),
            "underlying": raw["SYMBOL"].str.strip(),
            "expiry": pd.to_datetime(raw["EXPIRY_DT"], format="%d-%b-%Y", errors="coerce").dt.date,
            "opt": raw["OPTION_TYP"].str.strip(),
            "oi": pd.to_numeric(raw["OPEN_INT"].str.replace(",", ""), errors="coerce"),
        })
        unit = "open interest (quantity), legacy F&O bhavcopy"
    else:
        raise ValueError("not an NSE F&O bhavcopy")
    df = df[df["kind"].notna() & df["oi"].notna() & (df["date"] == day)]
    out = []
    for und, g in df.groupby("underlying"):
        opts = g[g["kind"] == "option"]
        calls, puts = opts[opts["opt"] == "CE"], opts[opts["opt"] == "PE"]
        near = opts["expiry"].min() if not opts.empty else None
        out.append({
            "date": day, "underlying": und,
            "call_oi": float(calls["oi"].sum()) if not calls.empty else None,
            "put_oi": float(puts["oi"].sum()) if not puts.empty else None,
            "near_expiry": near,
            "near_call_oi": float(calls.loc[calls["expiry"] == near, "oi"].sum()) if near is not None and not calls.empty else None,
            "near_put_oi": float(puts.loc[puts["expiry"] == near, "oi"].sum()) if near is not None and not puts.empty else None,
            "fut_oi": float(g.loc[g["kind"] == "future", "oi"].sum()) if (g["kind"] == "future").any() else None,
            "unit": unit,
        })
    return pd.DataFrame(out)


# ----------------------------------------------------------------------------- JSON listings

def parse_fii_dii(payload, scope: str) -> list[dict]:
    """[{category: 'FII/FPI'|'DII', date: '15-Dec-2026', buyValue, sellValue, netValue}] in Rs crore."""
    rows = []
    for r in payload if isinstance(payload, list) else []:
        cat = (_text(r.get("category")) or "").upper()
        category = "FII" if cat.startswith("FII") or cat.startswith("FPI") else ("DII" if cat.startswith("DII") else None)
        day = parse_day(r.get("date"))
        if not category or not day:
            continue
        buy, sell, net = _num(r.get("buyValue")), _num(r.get("sellValue")), _num(r.get("netValue"))
        rows.append({"date": day, "category": category, "scope": scope, "buy_value": buy, "sell_value": sell, "net_value": net})
    return rows


def parse_asm(payload) -> tuple[date | None, list[dict]]:
    rows: list[dict] = []
    as_of = None
    for part, lst in (("longterm", "ASM-LT"), ("shortterm", "ASM-ST")):
        for r in ((payload or {}).get(part) or {}).get("data") or []:
            sym = _text(r.get("symbol"))
            if not sym:
                continue
            day = parse_day(r.get("asmTime"))
            as_of = max(as_of, day) if as_of and day else (day or as_of)
            rows.append({"list": lst, "symbol": sym, "isin": _text(r.get("isin")), "company": _text(r.get("companyName")),
                         "stage": _text(r.get("asmSurvIndicator")), "code": _text(r.get("survCode")),
                         "description": _text(r.get("survDesc"))})
    return as_of, rows


def parse_gsm(payload) -> tuple[date | None, list[dict]]:
    rows: list[dict] = []
    as_of = None
    for r in payload if isinstance(payload, list) else []:
        sym = _text(r.get("symbol"))
        if not sym:
            continue
        day = parse_day(r.get("gsmTime"))
        as_of = max(as_of, day) if as_of and day else (day or as_of)
        rows.append({"list": "GSM", "symbol": sym, "isin": _text(r.get("isin")), "company": _text(r.get("companyName")),
                     "stage": _text(r.get("gsmStage")), "code": _text(r.get("survCode")), "description": _text(r.get("survDesc"))})
    return as_of, rows


def parse_large_deals(payload) -> list[dict]:
    """Bulk, block and short-selling deals from the large-deals snapshot. Each row keeps its own date."""
    rows = []
    for key, kind in (("BULK_DEALS_DATA", "bulk"), ("BLOCK_DEALS_DATA", "block"), ("SHORT_DEALS_DATA", "short")):
        for r in (payload or {}).get(key) or []:
            day, sym = parse_day(r.get("date")), _text(r.get("symbol"))
            if not day or not sym:
                continue
            side = (_text(r.get("buySell")) or "").upper() or None
            qty, price = _int(r.get("qty")), _num(r.get("watp"))
            client_name, remarks = _text(r.get("clientName")), _text(r.get("remarks"))
            rows.append({"id": row_id(kind, day, sym, client_name, side, qty, price, remarks), "date": day, "kind": kind,
                         "symbol": sym, "security": _text(r.get("name")), "client": client_name, "side": side,
                         "quantity": qty, "price": price, "remarks": remarks})
    return rows


def parse_holidays(payload) -> list[dict]:
    rows = []
    for segment, items in (payload or {}).items():
        if not isinstance(items, list):
            continue
        for r in items:
            day = parse_day(r.get("tradingDate"))
            if day:
                rows.append({"segment": segment, "date": day, "description": _text(r.get("description"))})
    return rows


def _segment(r: dict) -> str | None:
    seg = (_text(r.get("segment")) or _text(r.get("series")) or "").upper()
    return "SME" if "SME" in seg else ("Mainboard" if seg else None)


def parse_ipos(payload, stage: str) -> list[dict]:
    """Current ('open') or forthcoming ('upcoming') issues."""
    rows = []
    for r in payload if isinstance(payload, list) else []:
        sym, opened = _text(r.get("symbol")), parse_day(r.get("issueStartDate"))
        if not sym or not opened:
            continue
        offered, bid = _num(r.get("noOfSharesOffered")), _num(r.get("noOfsharesBid"))
        times = _num(r.get("noOfTime"))
        if times is None and offered and bid is not None:
            times = bid / offered
        rows.append({"symbol": sym, "company": _text(r.get("companyName")), "stage": stage, "segment": _segment(r),
                     "issue_type": _text(r.get("issueType")), "price_band": _text(r.get("issuePrice")),
                     "issue_size": _num(r.get("issueSize")), "open_date": opened, "close_date": parse_day(r.get("issueEndDate")),
                     "listing_date": None, "subscribed_times": times if stage == "open" else None,
                     "security_type": _text(r.get("series"))})
    return rows


def parse_past_ipos(payload, since: date) -> list[dict]:
    """Closed issues whose bidding ended on or after `since` (the list goes back many years)."""
    rows = []
    for r in payload if isinstance(payload, list) else []:
        sym, opened, closed = _text(r.get("symbol")), parse_day(r.get("ipoStartDate")), parse_day(r.get("ipoEndDate"))
        if not sym or not opened or not closed or closed < since:
            continue
        sec = _text(r.get("securityType"))
        rows.append({"symbol": sym, "company": _text(r.get("company")), "stage": "closed",
                     "segment": "SME" if sec and "SME" in sec.upper() else "Mainboard",
                     "issue_type": _text(r.get("issueType")),
                     "price_band": _text(r.get("issuePrice")) or _text(r.get("priceRange")),
                     "issue_size": None, "open_date": opened, "close_date": closed, "listing_date": parse_day(r.get("listingDate")),
                     "subscribed_times": None, "security_type": sec})
    return rows


def parse_upcoming_actions(payload) -> list[dict]:
    rows = []
    for r in payload if isinstance(payload, list) else []:
        sym, ex = _text(r.get("symbol")), parse_day(r.get("exDate"))
        subject = _text(r.get("subject"))
        if not sym or not ex or not subject:
            continue
        rows.append({"symbol": sym, "isin": _text(r.get("isin")), "company": _text(r.get("comp")), "subject": subject,
                     "ex_date": ex, "record_date": parse_day(r.get("recDate"))})
    return rows


def parse_insider(payload) -> list[dict]:
    rows = []
    for r in (payload or {}).get("data") or []:
        sym, pid = _text(r.get("symbol")), _text(r.get("pid"))
        if not sym or not pid:
            continue
        kind = _text(r.get("tdpTransactionType")) or _text(r.get("acqMode"))
        qty = _num(r.get("secAcq"))
        rows.append({
            "id": f"nse:{pid}:{_text(r.get('did')) or ''}", "symbol": sym, "company": _text(r.get("company")),
            "person": _text(r.get("acqName")), "category": _text(r.get("personCategory")),
            "security_type": _text(r.get("secType")), "trade_type": kind, "mode": _text(r.get("acqMode")),
            "quantity": qty, "value": _num(r.get("secVal")),
            "before_pct": _num(r.get("befAcqSharesPer")), "after_pct": _num(r.get("afterAcqSharesPer")),
            "from_date": parse_day(r.get("acqfromDt")), "to_date": parse_day(r.get("acqtoDt")),
            "intimated_on": parse_day(r.get("intimDt")), "broadcast_at": parse_ts(r.get("date")),
            "link": safe_link(r.get("xbrl")),
        })
    return rows


def parse_sast(payload) -> list[dict]:
    rows = []
    for r in (payload or {}).get("data") or []:
        sym, app = _text(r.get("symbol")), _text(r.get("application_no"))
        if not sym or not app:
            continue
        sale = (_text(r.get("acqSaleType")) or "").lower().startswith("sale")
        rows.append({
            "id": f"nse:{app}", "symbol": sym, "company": _text(r.get("company")), "acquirer": _text(r.get("acquirerName")),
            "regulation": _text(r.get("regType")), "deal_type": "Sale" if sale else "Acquisition",
            "promoter": (_text(r.get("promoterType")) or "").upper() == "Y",
            "shares_after": _num(r.get("noOfShareAft")), "pct_after": _num(r.get("totAftShare")),
            "period": _text(r.get("acquirerDate")), "broadcast_at": parse_ts(r.get("timestamp")) or parse_ts(r.get("sysTime")),
            "link": safe_link(r.get("attachement")),
        })
    return rows


_MONTH_NAMES = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                              "september", "october", "november", "december"], start=1)}


def month_end(year: int, month: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def parse_mospi_iip(payload) -> list[dict]:
    """General IIP index and its year-on-year growth per month (MoSPI). Dated at the month's last day."""
    rows = []
    for r in (payload or {}).get("data") or []:
        if (_text(r.get("category")) or "").lower() != "general":
            continue
        month = _MONTH_NAMES.get((_text(r.get("month")) or "").lower())
        try:
            year = int(r.get("year"))
        except (TypeError, ValueError):
            continue
        if not month:
            continue
        rows.append({"date": month_end(year, month), "index": _num(r.get("index")), "growth": _num(r.get("growth_rate")),
                     "base_year": _text(r.get("base_year"))})
    return rows


# ----------------------------------------------------------------------------- fetching

class NseMarket:
    """Downloads the reports above. Archive files go through the raw cache; JSON listings are fetched
    fresh and a copy of each day's response is kept in the raw cache for audit."""

    def __init__(self, http: PoliteClient | None = None):
        self.http = http or client()

    def _cache(self, kind: str, name: str):
        return config.raw_cache_dir() / "nse" / "market" / kind / name

    def participant_oi(self, day: date, refresh: bool = False) -> bytes | None:
        path = self.http.fetch_cached(url("participant_oi", day), self._cache("participant_oi", f"{day.year}/{day.isoformat()}.csv"),
                                      refresh=refresh, remember_missing=True)
        return path.read_bytes() if path else None

    def fo_bhavcopy(self, day: date) -> bytes | None:
        """Not cached: about 1 MB a day of which only the option open interest is kept."""
        key = "fo_udiff" if day >= date.fromisoformat(config.endpoints()["nse"]["udiff_start"]) else "fo_legacy"
        body = self.http.get(url(key, day))
        if body is not None and body[:2] != b"PK":
            return None                  # an error page instead of a zip: treat as not published
        return body

    def _json(self, key: str, keep_as: str | None = None, **fields):
        body = self.http.get(url(key, **fields))
        if body is None:
            return None
        payload = json.loads(body)
        if keep_as:
            path = self._cache(key, keep_as)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        return payload

    def fii_dii(self, scope: str):
        today = datetime.now(config.IST).date().isoformat()
        return self._json("fii_dii_all" if scope == "all_exchanges" else "fii_dii_nse", keep_as=f"{today}.json")

    def asm(self):
        return self._json("asm", keep_as=f"{datetime.now(config.IST).date().isoformat()}.json")

    def gsm(self):
        return self._json("gsm", keep_as=f"{datetime.now(config.IST).date().isoformat()}.json")

    def large_deals(self):
        return self._json("large_deals", keep_as=f"{datetime.now(config.IST).date().isoformat()}.json")

    def holidays(self):
        return self._json("holidays", keep_as=f"{datetime.now(config.IST).year}.json")

    def ipos(self, which: str):
        return self._json({"open": "ipo_current", "upcoming": "ipo_upcoming", "closed": "ipo_past"}[which],
                          keep_as=f"{datetime.now(config.IST).date().isoformat()}.json" if which != "closed" else "latest.json")

    def upcoming_actions(self, start: date, end: date):
        return self._json("corporate_actions_upcoming", from_date=start.strftime("%d-%m-%Y"), to_date=end.strftime("%d-%m-%Y"))

    def insider(self, symbol: str, start: date, end: date):
        return self._json("insider_company", symbol=symbol, from_date=start.strftime("%d-%m-%Y"), to_date=end.strftime("%d-%m-%Y"))

    def sast(self, start: date, end: date):
        return self._json("sast", from_date=start.strftime("%d-%m-%Y"), to_date=end.strftime("%d-%m-%Y"))

    def mospi_iip(self, base_year: str, page: int = 1):
        body = self.http.get(mospi_url("iip_monthly", base_year=base_year, page=page))
        return json.loads(body) if body else None
