"""Yahoo Finance through the yfinance library: a FALLBACK source, clearly labelled.

Used for (a) fundamentals until official XBRL ingestion covers a company, and (b) a finer
sector/industry classification. Yahoo is an unofficial aggregator: it gives about five
annual periods and five to six quarters, does not state consolidated vs standalone (treated
as consolidated and labelled so), and gives no filing timestamps.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from .. import config
from ..calc.periods import estimated_filing_date, fiscal_quarter, fiscal_year
from .base import FACT_COLUMNS, ProviderInfo

log = logging.getLogger("marketlens.yahoo")

INFO = ProviderInfo(
    key="yahoo",
    name="Yahoo Finance (via yfinance)",
    licence="unofficial aggregator; fallback only",
    freshness="delayed",
    capabilities=["fundamentals", "classification", "index_history"],
)

# Yahoo row label -> (canonical line item, transform)
# (Yahoo row label, canonical line item, transform). First label found for an item wins.
INCOME_MAP = [
    ("Total Revenue", "revenue", "cr"),
    ("Operating Revenue", "revenue", "cr"),
    ("Operating Income", "operating_income", "cr"),
    ("Normalized EBITDA", "ebitda", "cr"),
    ("EBITDA", "ebitda", "cr"),
    ("Reconciled Depreciation", "depreciation", "cr"),
    ("Interest Expense", "interest", "cr"),
    ("Pretax Income", "pbt", "cr"),
    ("Tax Provision", "tax", "cr"),
    ("Net Income", "pat", "cr"),
    ("Total Unusual Items", "exceptional_items", "cr"),
    ("Basic EPS", "eps_basic", "raw"),
    ("Diluted EPS", "eps_diluted", "raw"),
]
BANK_INCOME_MAP = [
    ("Interest Income", "interest_earned", "cr"),
    ("Interest Expense", "interest_expended", "cr"),
    ("Net Interest Income", "nii", "cr"),
    ("Total Revenue", "revenue", "cr"),
    ("Operating Revenue", "revenue", "cr"),
    ("Selling General And Administration", "operating_expenses", "cr"),
    ("Salaries And Wages", "employee_cost", "cr"),
    ("Pretax Income", "pbt", "cr"),
    ("Tax Provision", "tax", "cr"),
    ("Net Income", "pat", "cr"),
    ("Basic EPS", "eps_basic", "raw"),
    ("Diluted EPS", "eps_diluted", "raw"),
]
BALANCE_MAP = [
    ("Stockholders Equity", "equity", "cr"),
    ("Common Stock", "equity_capital", "cr"),
    ("Minority Interest", "minority_interest", "cr"),
    ("Total Debt", "borrowings", "cr"),
    ("Total Assets", "total_assets", "cr"),
    ("Cash And Cash Equivalents", "cash", "cr"),
    ("Accounts Receivable", "receivables", "cr"),
    ("Inventory", "inventory", "cr"),
    ("Accounts Payable", "payables", "cr"),
    ("Current Assets", "current_assets", "cr"),
    ("Current Liabilities", "current_liabilities", "cr"),
    ("Net PPE", "net_block", "cr"),
    ("Construction In Progress", "cwip", "cr"),
    ("Ordinary Shares Number", "shares_outstanding", "raw"),
]
CASHFLOW_MAP = [
    ("Operating Cash Flow", "cfo", "cr"),
    ("Investing Cash Flow", "cfi", "cr"),
    ("Financing Cash Flow", "cff", "cr"),
    ("Changes In Cash", "net_cash_flow", "cr"),
    ("Capital Expenditure", "capex", "cr_abs"),
    ("Cash Dividends Paid", "dividends_paid", "cr_abs"),
]
UNITS = {"eps_basic": "INR", "eps_diluted": "INR", "shares_outstanding": "COUNT"}


def cache_file(symbol: str) -> Path:
    safe = symbol.replace("/", "_").replace("&", "_and_")
    return config.raw_cache_dir() / "yahoo" / "fundamentals" / f"{safe}.json"


def _frame_to_dict(df) -> dict:
    if df is None or getattr(df, "empty", True):
        return {}
    out: dict[str, dict[str, float]] = {}
    for col in df.columns:
        try:
            key = pd.Timestamp(col).date().isoformat()
        except (ValueError, TypeError):
            continue
        values = {}
        for row, val in df[col].items():
            if val is not None and not pd.isna(val):
                values[str(row)] = float(val)
        if values:
            out[key] = values
    return out


def fetch_raw(symbol: str, suffix: str = ".NS") -> dict:
    """Download statements + profile for one ticker and return a JSON-safe dict."""
    import yfinance as yf

    ticker = yf.Ticker(symbol + suffix)
    raw: dict = {"symbol": symbol, "ticker": symbol + suffix,
                 "retrieved_at": datetime.now(UTC).replace(microsecond=0).isoformat()}
    for key, attr in (("income_a", "income_stmt"), ("income_q", "quarterly_income_stmt"),
                      ("balance_a", "balance_sheet"), ("balance_q", "quarterly_balance_sheet"),
                      ("cash_a", "cashflow"), ("cash_q", "quarterly_cashflow")):
        raw[key] = _frame_to_dict(getattr(ticker, attr))
    info = ticker.info or {}
    raw["info"] = {k: info.get(k) for k in ("longName", "sector", "industry", "financialCurrency", "currency",
                                           "sharesOutstanding", "longBusinessSummary", "website", "quoteType")}
    return raw


def fetch_to_cache(symbol: str, max_age_days: float = 30, suffix: str = ".NS",
                   max_age_seconds: float | None = None) -> tuple[Path | None, bool]:
    """(path, fetched_now). Reuses a recent cache file instead of calling Yahoo again.

    `max_age_seconds` is for an on-demand refresh of one company: anything older than
    that is fetched again (a short floor keeps repeated clicks from hammering Yahoo)."""
    path = cache_file(symbol)
    limit = max_age_seconds if max_age_seconds is not None else max_age_days * 86400
    if path.exists() and (time.time() - path.stat().st_mtime) < limit:
        return path, False
    raw = fetch_raw(symbol, suffix)
    if not any(raw.get(k) for k in ("income_a", "income_q", "balance_a")):
        return None, True
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw))
    return path, True


def parse_raw(raw: dict, isin: str, is_lender: bool = False) -> tuple[pd.DataFrame, dict, str | None]:
    """Cached Yahoo payload -> (facts frame, profile dict, rejection reason)."""
    info = raw.get("info") or {}
    currency = info.get("financialCurrency") or "INR"
    profile = {"sector": info.get("sector"), "industry": info.get("industry"),
               "summary": info.get("longBusinessSummary"), "website": info.get("website")}
    if currency != "INR":
        return pd.DataFrame(columns=FACT_COLUMNS), profile, f"statements are in {currency}, not INR (not converted)"
    rows: list[dict] = []
    ref_base = f"yfinance:{raw.get('ticker')}"

    def emit(block: str, period_type: str, mapping: list, statement: str) -> None:
        for period, values in (raw.get(block) or {}).items():
            try:
                period_end = date.fromisoformat(period)
            except ValueError:
                continue
            seen: set[str] = set()
            for label, item, how in mapping:
                if label not in values or item in seen:
                    continue
                seen.add(item)
                v = values[label]
                if how == "cr":
                    v = v / 1e7
                elif how == "cr_abs":
                    v = abs(v) / 1e7
                rows.append({
                    "isin": isin, "basis": "C", "period_type": period_type, "period_end": period_end,
                    "line_item": item, "value": v, "unit": UNITS.get(item, "INR_CR"),
                    "months": 12 if period_type == "A" else 3, "source": "yahoo",
                    "source_ref": f"{ref_base}:{statement}", "filed_at": estimated_filing_date(period_type, period_end),
                    "filed_at_basis": "estimated_lag", "status": "reported",
                    "fiscal_year": fiscal_year(period_end), "fiscal_quarter": fiscal_quarter(period_end) if period_type == "Q" else None,
                })

    income = BANK_INCOME_MAP if is_lender else INCOME_MAP
    for block, ptype, mapping, statement in (
            ("income_a", "A", income, "income"), ("income_q", "Q", income, "income"),
            ("balance_a", "A", BALANCE_MAP, "balance"), ("balance_q", "Q", BALANCE_MAP, "balance"),
            ("cash_a", "A", CASHFLOW_MAP, "cashflow"), ("cash_q", "Q", CASHFLOW_MAP, "cashflow")):
        emit(block, ptype, mapping, statement)
    facts = pd.DataFrame(rows)
    if facts.empty:
        return pd.DataFrame(columns=FACT_COLUMNS), profile, "Yahoo returned no statements"
    return facts, profile, None


class YahooFundamentals:
    info = INFO

    def statements(self, isin: str, symbol: str) -> pd.DataFrame:
        path, _ = fetch_to_cache(symbol)
        if path is None:
            return pd.DataFrame(columns=FACT_COLUMNS)
        facts, _, _ = parse_raw(json.loads(path.read_text()), isin)
        return facts
