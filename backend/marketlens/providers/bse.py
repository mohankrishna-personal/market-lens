"""BSE official bhavcopy (CM-UDiFF): prices for BSE-only companies and ISIN <-> scrip code."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from .. import config
from .base import BAR_COLUMNS, ProviderInfo
from .http import PoliteClient, client
from .nse import parse_udiff, validate_bars

INFO = ProviderInfo(
    key="bse_archives",
    name="BSE bhavcopy (CM-UDiFF)",
    licence="official exchange archive",
    freshness="end-of-day",
    capabilities=["prices", "security_master"],
)


def url(day: date) -> str:
    return config.endpoints()["bse"]["bhav_udiff"].format(yyyymmdd=day.strftime("%Y%m%d"))


def cache_path(day: date) -> Path:
    return config.raw_cache_dir() / "bse" / "udiff" / str(day.year) / f"udiff_{day.isoformat()}.csv"


def is_equity_isin(isin: str | None) -> bool:
    """INE....01... is an equity share; INF is a fund/ETF unit. Debt and G-secs are skipped."""
    if not isinstance(isin, str) or len(isin) != 12:
        return False
    return (isin.startswith("INE") and isin[7:9] == "01") or isin.startswith("INF")


def normalise_bse_bars(data: bytes) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = parse_udiff(data, exchange="BSE")
    df = df[df["isin"].map(is_equity_isin)].copy()
    good, bad = validate_bars(df)
    good = good.sort_values(["isin", "volume"], ascending=[True, False]).drop_duplicates("isin")
    meta = good[["isin", "symbol", "series", "name", "code"]].copy()
    bars = good[BAR_COLUMNS].reset_index(drop=True)
    bars.attrs["meta"] = meta
    return bars, bad


class BseArchive:
    info = INFO

    def __init__(self, http: PoliteClient | None = None):
        self.http = http or client()

    def bhav_path(self, day: date, refresh: bool = False) -> Path | None:
        return self.http.fetch_cached(url(day), cache_path(day), refresh, (date.today() - day).days > 5)

    def daily_bars(self, day: date) -> pd.DataFrame | None:
        path = self.bhav_path(day)
        if path is None:
            return None
        bars, _ = normalise_bse_bars(path.read_bytes())
        return bars
