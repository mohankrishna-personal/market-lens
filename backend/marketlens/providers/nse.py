"""NSE official archive files: URLs, download (cached) and parsing.

Parsers take bytes and return (good_rows, rejected_rows) so they can be tested offline
against the real files in fixtures/. Nothing here writes to a database.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config
from .base import BAR_COLUMNS, ProviderInfo
from .http import PoliteClient, client

INFO = ProviderInfo(
    key="nse_archives",
    name="NSE archives (bhavcopy, daily bundle, index files)",
    licence="official exchange archive",
    freshness="end-of-day",
    capabilities=["prices", "delivery", "market_cap", "corporate_actions", "indices", "security_master"],
)

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def _ep() -> dict:
    return config.endpoints()["nse"]


def url(key: str, day: date | None = None) -> str:
    template = _ep()[key]
    fields = {"archives": _ep()["archives"]}
    if day is not None:
        fields.update(
            ddmmyyyy=day.strftime("%d%m%Y"), ddmmyy=day.strftime("%d%m%y"),
            yyyymmdd=day.strftime("%Y%m%d"), yyyy=day.strftime("%Y"),
            MON=MONTHS[day.month - 1], dd=day.strftime("%d"),
        )
    return template.format(**fields)


def udiff_start() -> date:
    return date.fromisoformat(_ep()["udiff_start"])


def cache_path(kind: str, day: date | None, suffix: str) -> Path:
    base = config.raw_cache_dir() / "nse" / kind
    if day is None:
        return base / f"{kind}{suffix}"
    return base / str(day.year) / f"{kind}_{day.isoformat()}{suffix}"


# ----------------------------------------------------------------------------- helpers

def _num(series: pd.Series) -> pd.Series:
    cleaned = series.astype("string").str.replace(",", "", regex=False).str.strip()
    return pd.to_numeric(cleaned, errors="coerce")


def _read_csv(data: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(data), dtype="string", skipinitialspace=True, encoding="latin-1",
                     on_bad_lines="skip")
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]
    for col in df.columns:
        df[col] = df[col].str.strip()
    return df


def looks_like_html(data: bytes) -> bool:
    head = data[:200].lstrip().lower()
    return head.startswith(b"<!doctype") or head.startswith(b"<html")


def instrument_for(isin: str | None, series: str | None) -> str:
    if isin and isin.startswith("INF"):
        return "etf"
    if series in ("SM", "ST", "SZ"):
        return "sme"
    if series == "RR":
        return "reit"
    if series == "IV":
        return "invit"
    return "equity"


def is_listed_equity(isin, series) -> bool:
    """Ordinary shares, ETFs, REITs and InvITs. Rights entitlements (ISIN type 20), partly-paid
    shares (IN9...), warrants and debt that trade in equity series are left out."""
    if not isinstance(isin, str) or len(isin) != 12:
        return True                      # no ISIN in very old files: decided later by the security master
    if series in ("RR", "IV") or isin.startswith("INF"):
        return True
    return isin.startswith("INE") and isin[7:9] == "01"


def validate_bars(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split a normalised bar frame into valid rows and rejected rows (with a `reason`)."""
    reason = pd.Series("", index=df.index, dtype="object")

    def flag(mask: pd.Series, text: str) -> None:
        mask = mask.fillna(False) & (reason == "")
        reason.loc[mask] = text

    flag(df["isin"].isna() | (df["isin"].astype("string").str.len() != 12), "missing or malformed ISIN")
    for col in ("open", "high", "low", "close"):
        flag(df[col].isna(), f"{col} is not a number")
        flag(df[col] <= 0, f"{col} is not positive")
    flag(df["high"] < df["low"], "high is below low")
    tol = 0.011  # one paisa of rounding slack
    flag(df["high"] + tol < df[["open", "close"]].max(axis=1), "high is below open/close")
    flag(df["low"] - tol > df[["open", "close"]].min(axis=1), "low is above open/close")
    flag(df["volume"] < 0, "negative volume")
    good = df[reason == ""].copy()
    bad = df[reason != ""].copy()
    bad["reason"] = reason[reason != ""]
    return good, bad


def _finish_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Keep equity-like series; one row per ISIN (highest-priority series wins)."""
    df = df[df["series"].isin(config.NSE_EQUITY_SERIES)].copy()
    rank = {s: i for i, s in enumerate(config.NSE_EQUITY_SERIES)}
    df["_rank"] = df["series"].map(rank)
    df = df.sort_values(["isin", "_rank"]).drop_duplicates(subset=["isin"], keep="first")
    for col in ("deliv_qty", "deliv_pct"):
        if col not in df.columns:
            df[col] = np.nan
    df["exchange"] = "NSE"
    return df[BAR_COLUMNS].reset_index(drop=True)


# ----------------------------------------------------------------------------- parsers

def parse_udiff(data: bytes, exchange: str = "NSE") -> pd.DataFrame:
    """CM-UDiFF bhavcopy (zip or plain csv). Returns a normalised, unvalidated bar frame."""
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            data = zf.read(zf.namelist()[0])
    raw = _read_csv(data)
    required = {"TradDt", "ISIN", "TckrSymb", "SctySrs", "OpnPric", "ClsPric"}
    if not required.issubset(raw.columns):
        raise ValueError(f"not a UDiFF bhavcopy: missing {sorted(required - set(raw.columns))}")
    df = pd.DataFrame({
        "isin": raw["ISIN"],
        "date": pd.to_datetime(raw["TradDt"], format="%Y-%m-%d", errors="coerce").dt.date,
        "symbol": raw["TckrSymb"],
        "series": raw["SctySrs"],
        "name": raw.get("FinInstrmNm"),
        "code": raw.get("FinInstrmId"),
        "open": _num(raw["OpnPric"]), "high": _num(raw["HghPric"]), "low": _num(raw["LwPric"]),
        "close": _num(raw["ClsPric"]), "last": _num(raw["LastPric"]),
        "prev_close": _num(raw["PrvsClsgPric"]),
        "volume": _num(raw["TtlTradgVol"]), "turnover": _num(raw["TtlTrfVal"]),
        "trades": _num(raw["TtlNbOfTxsExctd"]),
    })
    df["exchange"] = exchange
    df["deliv_qty"] = np.nan
    df["deliv_pct"] = np.nan
    return df


def parse_legacy_bhav(data: bytes) -> pd.DataFrame:
    """Pre-July-2024 NSE bhavcopy zip (cmDDMONYYYYbhav.csv)."""
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            data = zf.read(zf.namelist()[0])
    raw = _read_csv(data)
    required = {"SYMBOL", "SERIES", "OPEN", "CLOSE", "TIMESTAMP"}
    if not required.issubset(raw.columns):
        raise ValueError("not a legacy NSE bhavcopy")
    df = pd.DataFrame({
        "isin": raw["ISIN"] if "ISIN" in raw.columns else pd.Series(pd.NA, index=raw.index, dtype="string"),
        "date": pd.to_datetime(raw["TIMESTAMP"], format="%d-%b-%Y", errors="coerce").dt.date,
        "symbol": raw["SYMBOL"], "series": raw["SERIES"],
        "name": pd.Series(pd.NA, index=raw.index, dtype="string"),
        "code": pd.Series(pd.NA, index=raw.index, dtype="string"),
        "open": _num(raw["OPEN"]), "high": _num(raw["HIGH"]), "low": _num(raw["LOW"]),
        "close": _num(raw["CLOSE"]), "last": _num(raw["LAST"]), "prev_close": _num(raw["PREVCLOSE"]),
        "volume": _num(raw["TOTTRDQTY"]), "turnover": _num(raw["TOTTRDVAL"]),
        "trades": _num(raw["TOTALTRADES"]) if "TOTALTRADES" in raw.columns else np.nan,
    })
    df["exchange"] = "NSE"
    df["deliv_qty"] = np.nan
    df["deliv_pct"] = np.nan
    return df


def parse_bhav_full(data: bytes) -> pd.DataFrame:
    """sec_bhavdata_full: OHLCV plus delivery quantity and delivery %. No ISIN in this file."""
    raw = _read_csv(data)
    required = {"SYMBOL", "SERIES", "DATE1", "CLOSE_PRICE", "DELIV_QTY", "DELIV_PER"}
    if not required.issubset(raw.columns):
        raise ValueError("not a full bhavcopy with delivery")
    return pd.DataFrame({
        "date": pd.to_datetime(raw["DATE1"], format="%d-%b-%Y", errors="coerce").dt.date,
        "symbol": raw["SYMBOL"], "series": raw["SERIES"],
        "open": _num(raw["OPEN_PRICE"]), "high": _num(raw["HIGH_PRICE"]), "low": _num(raw["LOW_PRICE"]),
        "close": _num(raw["CLOSE_PRICE"]), "last": _num(raw["LAST_PRICE"]),
        "prev_close": _num(raw["PREV_CLOSE"]),
        "volume": _num(raw["TTL_TRD_QNTY"]),
        "turnover": _num(raw["TURNOVER_LACS"]) * 1e5,
        "trades": _num(raw["NO_OF_TRADES"]),
        "deliv_qty": _num(raw["DELIV_QTY"]),      # "-" becomes NaN: not published, not zero
        "deliv_pct": _num(raw["DELIV_PER"]),
    })


def merge_delivery(primary: pd.DataFrame, full: pd.DataFrame | None) -> pd.DataFrame:
    """Attach delivery columns from the full bhavcopy to the ISIN-bearing primary frame."""
    if full is None or full.empty:
        return primary
    d = full[["symbol", "series", "deliv_qty", "deliv_pct"]].drop_duplicates(["symbol", "series"])
    out = primary.drop(columns=["deliv_qty", "deliv_pct"]).merge(d, on=["symbol", "series"], how="left")
    return out


def normalise_nse_bars(primary: pd.DataFrame, full: pd.DataFrame | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Full pipeline for one NSE day: merge delivery, keep equity series, validate."""
    merged = merge_delivery(primary, full)
    kept = merged[merged["series"].isin(config.NSE_EQUITY_SERIES)]
    kept = kept[[is_listed_equity(i, s) for i, s in zip(kept["isin"], kept["series"], strict=True)]]
    good, bad = validate_bars(kept)
    names = good[["isin", "symbol", "series", "name"]].copy() if "name" in good.columns else None
    bars = _finish_bars(good)
    if names is not None:
        bars.attrs["names"] = names
    return bars, bad


def parse_equity_list(data: bytes) -> pd.DataFrame:
    raw = _read_csv(data)
    return pd.DataFrame({
        "isin": raw["ISIN NUMBER"],
        "nse_symbol": raw["SYMBOL"],
        "name": raw["NAME OF COMPANY"],
        "series": raw["SERIES"],
        "listing_date": pd.to_datetime(raw["DATE OF LISTING"], format="%d-%b-%Y", errors="coerce").dt.date,
        "face_value": _num(raw["FACE VALUE"]),
    })


def parse_index_list(data: bytes) -> pd.DataFrame:
    raw = _read_csv(data)
    cols = {c.lower(): c for c in raw.columns}
    return pd.DataFrame({
        "company_name": raw[cols["company name"]],
        "industry": raw[cols["industry"]],
        "symbol": raw[cols["symbol"]],
        "isin": raw[cols["isin code"]],
    })


def parse_index_close(data: bytes) -> pd.DataFrame:
    raw = _read_csv(data)
    if "Index Name" not in raw.columns:
        raise ValueError("not an index close file")
    return pd.DataFrame({
        "index_name": raw["Index Name"],
        "date": pd.to_datetime(raw["Index Date"], format="%d-%m-%Y", errors="coerce").dt.date,
        "open": _num(raw["Open Index Value"]), "high": _num(raw["High Index Value"]),
        "low": _num(raw["Low Index Value"]), "close": _num(raw["Closing Index Value"]),
        "volume": _num(raw["Volume"]), "turnover_cr": _num(raw["Turnover (Rs. Cr.)"]),
        "pe": _num(raw["P/E"]), "pb": _num(raw["P/B"]), "div_yield": _num(raw["Div Yield"]),
    })


# Index names changed over the years (for example "CNX Nifty" became "Nifty 50").
INDEX_ALIASES = {
    "cnx nifty": "Nifty 50", "s&p cnx nifty": "Nifty 50", "cnx nifty junior": "Nifty Next 50",
    "cnx 100": "Nifty 100", "cnx 200": "Nifty 200", "cnx 500": "Nifty 500", "s&p cnx 500": "Nifty 500",
    "cnx midcap": "NIFTY Midcap 100", "nifty free float midcap 100": "NIFTY Midcap 100",
    "nifty midcap 100": "NIFTY Midcap 100",
    "cnx smallcap": "NIFTY Smallcap 100", "nifty free float smallcap 100": "NIFTY Smallcap 100",
    "nifty smallcap 100": "NIFTY Smallcap 100",
    "bank nifty": "Nifty Bank", "cnx bank": "Nifty Bank", "cnx it": "Nifty IT", "cnx auto": "Nifty Auto",
    "cnx pharma": "Nifty Pharma", "cnx fmcg": "Nifty FMCG", "cnx metal": "Nifty Metal",
    "cnx realty": "Nifty Realty", "cnx energy": "Nifty Energy", "cnx media": "Nifty Media",
    "cnx psu bank": "Nifty PSU Bank", "cnx finance": "Nifty Financial Services",
    "cnx infra": "Nifty Infrastructure", "cnx mnc": "Nifty MNC", "cnx pse": "Nifty PSE",
    "cnx commodities": "Nifty Commodities", "cnx consumption": "Nifty India Consumption",
    "cnx service": "Nifty Services Sector", "india vix": "India VIX",
}


def canonical_index_name(name: str) -> str:
    return INDEX_ALIASES.get(name.strip().lower(), name.strip())


def _parse_any_date(series: pd.Series) -> pd.Series:
    """Bundle files used DD/MM/YYYY in older years and YYYY-MM-DD more recently."""
    s = series.astype("string").str.strip()
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    dmy = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    return iso.fillna(dmy).dt.date


def parse_pr_bundle(data: bytes) -> dict[str, pd.DataFrame]:
    """Daily PR zip. Returns any of: 'mcap', 'corporate_actions', 'board_meetings'."""
    out: dict[str, pd.DataFrame] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = {n.lower(): n for n in zf.namelist()}
        for lower, original in names.items():
            base = lower.rsplit("/", 1)[-1]
            if base.startswith("mcap") and base.endswith(".csv"):
                raw = _read_csv(zf.read(original))
                cols = {re.sub(r"[^a-z]", "", c.lower()): c for c in raw.columns}
                out["mcap"] = pd.DataFrame({
                    "date": pd.to_datetime(raw[cols["tradedate"]], format="%d %b %Y", errors="coerce").dt.date,
                    "symbol": raw[cols["symbol"]], "series": raw[cols["series"]],
                    "face_value": _num(raw[cols["facevaluers"]]),
                    "shares": _num(raw[cols["issuesize"]]),
                    "close": _num(raw[cols["closepricepaidupvaluers"]]),
                    "market_cap": _num(raw[cols["marketcaprs"]]),
                })
            elif re.fullmatch(r"bc\d{6,8}\.csv", base):
                raw = _read_csv(zf.read(original))
                if {"SYMBOL", "SERIES", "PURPOSE"}.issubset(raw.columns):
                    out["corporate_actions"] = pd.DataFrame({
                        "series": raw["SERIES"], "symbol": raw["SYMBOL"], "security": raw["SECURITY"],
                        "record_date": _parse_any_date(raw["RECORD_DT"]),
                        "ex_date": _parse_any_date(raw["EX_DT"]),
                        "purpose_raw": raw["PURPOSE"].str.replace(r"\s+", " ", regex=True).str.strip(),
                    })
            elif re.fullmatch(r"bm\d{6,8}\.txt", base):
                out["board_meetings"] = parse_board_meetings(zf.read(original))
    return out


_BM_LINE = re.compile(r"^(?P<name>.*?)\s+(?P<symbol>[A-Z0-9&\-_]+)\s*:\s*(?P<date>\d{1,2}-[A-Za-z]{3}-\d{4})\s*:\s*(?P<purpose>.*)$")


def parse_board_meetings(data: bytes) -> pd.DataFrame:
    rows = []
    for line in data.decode("latin-1", errors="replace").splitlines()[1:]:
        m = _BM_LINE.match(line.strip())
        if not m:
            continue
        try:
            when = datetime.strptime(m["date"].title(), "%d-%b-%Y").date()
        except ValueError:
            continue
        rows.append({"symbol": m["symbol"], "company_name": m["name"].strip(), "meeting_date": when,
                     "purpose": m["purpose"].strip()[:500]})
    return pd.DataFrame(rows, columns=["symbol", "company_name", "meeting_date", "purpose"])


# ----------------------------------------------------------------------------- fetchers

class NseArchive:
    """PriceProvider + CorporateEventsProvider over the official NSE archive files."""

    info = INFO

    def __init__(self, http: PoliteClient | None = None):
        self.http = http or client()

    @staticmethod
    def _settled(day: date) -> bool:
        """Older than a few days: a missing file will not appear later, so remember the 404."""
        return (date.today() - day).days > 5

    def primary_bhav_path(self, day: date, refresh: bool = False) -> Path | None:
        if day >= udiff_start():
            return self.http.fetch_cached(url("bhav_udiff", day), cache_path("udiff", day, ".zip"), refresh,
                                          self._settled(day))
        return self.http.fetch_cached(url("bhav_legacy", day), cache_path("legacy", day, ".zip"), refresh,
                                      self._settled(day))

    def full_bhav_path(self, day: date, refresh: bool = False) -> Path | None:
        return self.http.fetch_cached(url("bhav_full", day), cache_path("full", day, ".csv"), refresh,
                                      self._settled(day))

    def pr_bundle_path(self, day: date, refresh: bool = False) -> Path | None:
        return self.http.fetch_cached(url("pr_bundle", day), cache_path("pr", day, ".zip"), refresh,
                                      self._settled(day))

    def index_close_path(self, day: date, refresh: bool = False) -> Path | None:
        return self.http.fetch_cached(url("index_close", day), cache_path("indices", day, ".csv"), refresh,
                                      self._settled(day))

    def daily_bars(self, day: date) -> pd.DataFrame | None:
        path = self.primary_bhav_path(day)
        if path is None:
            return None
        data = path.read_bytes()
        primary = parse_udiff(data) if day >= udiff_start() else parse_legacy_bhav(data)
        full_path = self.full_bhav_path(day)
        full = parse_bhav_full(full_path.read_bytes()) if full_path else None
        bars, _ = normalise_nse_bars(primary, full)
        return bars

    def corporate_actions(self, day: date) -> pd.DataFrame | None:
        path = self.pr_bundle_path(day)
        if path is None:
            return None
        return parse_pr_bundle(path.read_bytes()).get("corporate_actions")

    def equity_list(self, refresh: bool = True) -> pd.DataFrame:
        path = self.http.fetch_cached(url("equity_list"), cache_path("equity_list", None, ".csv"), refresh)
        if path is None:
            raise FileNotFoundError("NSE equity list not found")
        return parse_equity_list(path.read_bytes())

    def index_list(self, index_name: str, refresh: bool = True) -> pd.DataFrame | None:
        template = _ep()["index_lists"][index_name]
        safe = re.sub(r"[^a-z0-9]+", "_", index_name.lower())
        path = self.http.fetch_cached(
            template.format(archives=_ep()["archives"]), cache_path(f"indexlist_{safe}", None, ".csv"), refresh
        )
        if path is None:
            return None
        data = path.read_bytes()
        if looks_like_html(data):
            return None
        return parse_index_list(data)
