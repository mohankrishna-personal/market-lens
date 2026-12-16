"""Paths, constants and settings. Nothing here touches the network."""
from __future__ import annotations

import os
import tomllib
from datetime import time
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

APP_NAME = "Market Lens"
APP_VERSION = "1.0.0"

IST = ZoneInfo("Asia/Kolkata")
CURRENCY = "INR"
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
# Exchanges publish end-of-day files in the evening; the scheduled job runs at this time.
EOD_JOB_TIME = time(19, 0)
FISCAL_YEAR_START_MONTH = 4  # April-March; Q1 = Apr-Jun

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent.parent

# Equity-like series kept from NSE bhavcopies, in priority order when one ISIN
# trades in more than one series on a day. Debt, G-sec and block-window series are skipped.
NSE_EQUITY_SERIES = ["EQ", "BE", "BZ", "SM", "ST", "SZ", "RR", "IV", "E1"]

REQUESTS_PER_SECOND = float(os.environ.get("MARKETLENS_REQUESTS_PER_SECOND", "1"))
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def data_dir() -> Path:
    override = os.environ.get("MARKETLENS_DATA_DIR")
    base = Path(override) if override else Path.home() / "Library" / "Application Support" / APP_NAME
    return base


SUBDIRS = ["duckdb", "sqlite", "parquet", "documents", "logs", "backups", "cache/raw"]


def ensure_dirs() -> Path:
    base = data_dir()
    for sub in SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def duckdb_path() -> Path:
    return data_dir() / "duckdb" / "marketlens.duckdb"


def sqlite_path() -> Path:
    return data_dir() / "sqlite" / "app.sqlite"


def raw_cache_dir() -> Path:
    return data_dir() / "cache" / "raw"


@lru_cache(maxsize=1)
def endpoints() -> dict:
    with open(PACKAGE_DIR / "endpoints.toml", "rb") as fh:
        return tomllib.load(fh)
