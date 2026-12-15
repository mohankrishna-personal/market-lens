"""Screener field registry: every column of `screener_snapshot`, with its names and meaning.

This is the whitelist the query compiler resolves names against. User text never reaches
SQL as an identifier: only `Field.key` values from this module do.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    key: str                      # column name in screener_snapshot
    name: str                     # canonical display name, also accepted in queries
    category: str
    unit: str = "x"               # pct | x | INR_CR | INR | days | score | count | text | flag
    description: str = ""
    formula_id: str | None = None
    aliases: tuple[str, ...] = ()
    kind: str = "number"          # number | text
    available: bool = True        # False: defined, but its data arrives in a later phase
    note: str = ""
    default_column: bool = False


FIELDS: dict[str, Field] = {}


def add(key: str, name: str, category: str, unit: str = "x", description: str = "", formula_id: str | None = None,
        aliases: tuple[str, ...] = (), **kw) -> None:
    FIELDS[key] = Field(key, name, category, unit, description, formula_id, tuple(aliases), **kw)


def lookbacks(base_key: str, base_name: str, category: str, unit: str, what: str, formula_id: str,
              years: tuple[int, ...], base_aliases: tuple[str, ...] = ()) -> None:
    """Register `<name> 3Years`-style fields with the spelling variants people type."""
    for n in years:
        names = [base_name, *base_aliases]
        aliases: list[str] = []
        for nm in names:
            aliases += [f"{nm} {n}Years", f"{nm} {n}Year", f"{nm} {n} Years", f"{nm} {n} Year", f"{nm} {n}Y",
                        f"{nm} {n}Yrs", f"{n}Y {nm}", f"{n} Year {nm}", f"Average {nm} {n}Years"]
        add(f"{base_key}_{n}y", f"{base_name} {n}Years", category, unit, what.format(n=n), formula_id,
            tuple(a for a in aliases if a != f"{base_name} {n}Years"))


# ---- identity (text)
add("symbol", "Symbol", "Company", "text", "NSE symbol (BSE symbol for BSE-only companies).", kind="text")
add("name", "Name", "Company", "text", "Company name.", kind="text", aliases=("Company",))
add("sector", "Sector", "Company", "text", "Sector from the classification source.", kind="text")
add("industry", "Industry", "Company", "text", "Industry used for peer comparison.", kind="text",
    aliases=("Sub industry", "Sub-industry"))
add("nse_industry", "NSE industry", "Company", "text", "Broad industry from NSE index lists.", kind="text")
add("is_financial", "Is financial", "Company", "flag", "1 for banks, NBFCs and insurers, else 0.")
add("is_sme", "Is SME", "Company", "flag", "1 for SME-platform listings, else 0.")

# ---- size and price
add("market_cap", "Market Cap", "Size", "INR_CR", "Market value of the company in Rs crore.", "market_cap",
    ("Market Capitalization", "Market Capitalisation", "Mcap", "MCap"), default_column=True)
add("enterprise_value", "Enterprise Value", "Size", "INR_CR", "Market cap plus debt minus cash, Rs crore.", "enterprise_value", ("EV",))
add("price", "Current Price", "Price", "INR", "Latest closing price.", None, ("Price", "CMP", "Close", "LTP"), default_column=True)
add("change_pct", "Change %", "Price", "pct", "Change from the previous close.", None, ("Day change", "Change"))

# ---- P&L level figures
add("sales", "Sales", "Profit and loss", "INR_CR", "Sales over the last twelve months (latest year if quarters are missing).", "ttm",
    ("Revenue", "Sales TTM", "Revenue TTM", "Net sales"))
add("operating_profit", "Operating profit", "Profit and loss", "INR_CR", "Operating profit over the last twelve months.", "ttm",
    ("Operating profit TTM",))
add("ebitda", "EBITDA", "Profit and loss", "INR_CR", "EBITDA over the last twelve months.", "ttm", ("EBITDA TTM",))
add("pat", "Profit after tax", "Profit and loss", "INR_CR", "Net profit over the last twelve months.", "ttm",
    ("Net profit", "PAT", "Profit after tax TTM", "Net profit TTM", "PAT TTM"))
add("eps", "EPS", "Profit and loss", "INR", "Earnings per share, last twelve months.", "eps", ("EPS TTM", "Earnings per share"))
for q_key, q_name, q_desc in (
    ("latest_quarter", "latest quarter", "in the latest reported quarter"),
    ("preceding_quarter", "preceding quarter", "in the quarter before the latest"),
    ("preceding_year_quarter", "preceding year quarter", "in the same quarter a year earlier"),
):
    add(f"sales_{q_key}", f"Sales {q_name}", "Quarterly", "INR_CR", f"Sales {q_desc}.", None, (f"Revenue {q_name}",))
    add(f"pat_{q_key}", f"Profit after tax {q_name}", "Quarterly", "INR_CR", f"Net profit {q_desc}.", None,
        (f"Net profit {q_name}", f"PAT {q_name}"))
    add(f"opm_{q_key}", f"OPM {q_name}", "Quarterly", "pct", f"Operating margin {q_desc}.", "opm")
for y_key, y_name, y_desc in (("last_year", "last year", "in the latest financial year"),
                              ("preceding_year", "preceding year", "in the financial year before the latest")):
    add(f"sales_{y_key}", f"Sales {y_name}", "Annual", "INR_CR", f"Sales {y_desc}.", None, (f"Revenue {y_name}",))
    add(f"pat_{y_key}", f"Profit after tax {y_name}", "Annual", "INR_CR", f"Net profit {y_desc}.", None,
        (f"Net profit {y_name}", f"PAT {y_name}"))

# ---- growth
add("sales_growth", "Sales growth", "Growth", "pct", "Sales growth over a year (TTM vs prior TTM, else latest year vs the year before).",
    "growth_yoy", ("Revenue growth", "Sales growth TTM"), default_column=True)
add("profit_growth", "Profit growth", "Growth", "pct", "Net profit growth over a year.", "growth_yoy",
    ("PAT growth", "Net profit growth", "Profit growth TTM"), default_column=True)
add("sales_growth_qtr_yoy", "Quarterly sales growth", "Growth", "pct", "Latest quarter's sales vs the same quarter last year.", "growth_yoy",
    ("YoY quarterly sales growth", "Sales growth latest quarter", "Quarterly sales growth YoY"))
add("profit_growth_qtr_yoy", "Quarterly profit growth", "Growth", "pct", "Latest quarter's net profit vs the same quarter last year.", "growth_yoy",
    ("YoY quarterly profit growth", "Profit growth latest quarter", "PAT growth latest quarter", "Quarterly profit growth YoY"))
add("sales_growth_qoq", "QoQ sales growth", "Growth", "pct", "Latest quarter's sales vs the previous quarter.", "growth_qoq", ("Sales growth QoQ",))
add("profit_growth_qoq", "QoQ profit growth", "Growth", "pct", "Latest quarter's net profit vs the previous quarter.", "growth_qoq", ("Profit growth QoQ",))
add("opm_change_qtr_yoy", "OPM change", "Growth", "pct", "Latest quarter's operating margin minus the same quarter last year, in percentage points.",
    None, ("Margin expansion", "OPM expansion"))
lookbacks("sales_growth", "Sales growth", "Growth", "pct", "Compound annual sales growth over {n} years.", "cagr", (3, 5, 7, 10), ("Revenue growth",))
lookbacks("profit_growth", "Profit growth", "Growth", "pct", "Compound annual net-profit growth over {n} years.", "cagr", (3, 5, 7, 10),
          ("PAT growth", "Net profit growth"))
lookbacks("eps_growth", "EPS growth", "Growth", "pct", "Compound annual EPS growth over {n} years.", "cagr", (3, 5, 7, 10))

# ---- margins and returns
add("opm", "OPM", "Margins", "pct", "Operating profit margin.", "opm", ("Operating margin", "Operating profit margin"))
add("ebitda_margin", "EBITDA margin", "Margins", "pct", "EBITDA as a share of sales.", "ebitda_margin")
add("npm", "NPM", "Margins", "pct", "Net profit margin.", "npm", ("Net profit margin", "Net margin", "PAT margin"))
lookbacks("opm", "OPM", "Margins", "pct", "Average operating margin over {n} years.", "opm", (3, 5, 10), ("Operating margin",))
add("roe", "ROE", "Returns", "pct", "Return on equity.", "roe", ("Return on equity",), default_column=True)
add("roce", "ROCE", "Returns", "pct", "Return on capital employed.", "roce", ("Return on capital employed",), default_column=True)
add("roic", "ROIC", "Returns", "pct", "Return on invested capital.", "roic", ("Return on invested capital",))
add("roa", "ROA", "Returns", "pct", "Return on assets.", "roa", ("Return on assets",))
lookbacks("roe", "ROE", "Returns", "pct", "Average ROE over {n} years.", "roe", (3, 5, 10), ("Return on equity",))
lookbacks("roce", "ROCE", "Returns", "pct", "Average ROCE over {n} years.", "roce", (3, 5, 10), ("Return on capital employed",))

# ---- leverage, liquidity, efficiency
add("debt", "Debt", "Leverage", "INR_CR", "Total borrowings, Rs crore.", None, ("Borrowings", "Total debt"))
add("cash", "Cash", "Leverage", "INR_CR", "Cash and bank balances, Rs crore.", None, ("Cash and bank", "Cash equivalents"))
add("debt_to_equity", "Debt to equity", "Leverage", "x", "Borrowings for each rupee of shareholders' funds.", "debt_to_equity",
    ("D/E", "Debt/Equity", "Debt equity ratio", "Debt to equity ratio"), default_column=True)
add("net_debt_to_ebitda", "Net debt to EBITDA", "Leverage", "x", "Years of EBITDA needed to repay net debt.", "net_debt_to_ebitda", ("Net debt/EBITDA",))
add("interest_coverage", "Interest coverage", "Leverage", "x", "EBIT divided by interest cost.", "interest_coverage",
    ("Interest coverage ratio", "Interest cover"))
add("current_ratio", "Current ratio", "Liquidity", "x", "Current assets over current liabilities.", "current_ratio")
add("quick_ratio", "Quick ratio", "Liquidity", "x", "Current assets excluding inventory over current liabilities.", "quick_ratio")
add("asset_turnover", "Asset turnover", "Efficiency", "x", "Sales per rupee of assets.", "asset_turnover", ("Asset turnover ratio",))
add("debtor_days", "Debtor days", "Efficiency", "days", "Days of sales waiting to be collected.", "debtor_days", ("Receivable days",))
add("inventory_days", "Inventory days", "Efficiency", "days", "Days of sales held as stock.", "inventory_days")
add("payable_days", "Creditor days", "Efficiency", "days", "Days of sales owed to suppliers.", "payable_days", ("Payable days", "Days payable"))
add("cash_conversion_cycle", "Cash conversion cycle", "Efficiency", "days", "Debtor days plus inventory days minus creditor days.",
    "cash_conversion_cycle", ("CCC",))

# ---- cash flow and dividends
add("cfo", "CFO", "Cash flow", "INR_CR", "Cash from operating activity, latest year.", None,
    ("Cash from operations", "Operating cash flow", "Cash from operating activity"))
add("fcf", "Free cash flow", "Cash flow", "INR_CR", "Operating cash flow minus capital expenditure, latest year.", "fcf", ("FCF",))
add("cfo_to_pat", "CFO to PAT", "Cash flow", "x", "Operating cash flow relative to net profit.", "cfo_to_pat", ("CFO/PAT",))
add("fcf_margin", "FCF margin", "Cash flow", "pct", "Free cash flow as a share of sales.", "fcf_margin")
add("dividend_yield", "Dividend yield", "Dividends", "pct", "Yearly dividend as a percentage of price.", "dividend_yield")
add("dividend_payout", "Dividend payout", "Dividends", "pct", "Share of profit paid as dividends.", "dividend_payout", ("Payout ratio", "Dividend payout ratio"))

# ---- valuation
add("pe", "P/E", "Valuation", "x", "Price to earnings.", "pe", ("PE", "Price to earning", "Price to earnings", "PE ratio", "P/E ratio"),
    default_column=True)
add("pb", "P/B", "Valuation", "x", "Price to book value.", "pb", ("PB", "Price to book value", "Price to book", "P/BV", "PBV"))
add("ps", "Price to sales", "Valuation", "x", "Market cap over sales.", "ps", ("P/S", "Price/Sales"))
add("peg", "PEG", "Valuation", "x", "P/E divided by 3-year EPS growth.", "peg", ("PEG ratio",))
add("ev_ebitda", "EV/EBITDA", "Valuation", "x", "Enterprise value over EBITDA.", "ev_ebitda", ("EV to EBITDA", "EVEBITDA"))
add("ev_sales", "EV/Sales", "Valuation", "x", "Enterprise value over sales.", "ev_sales", ("EV to sales",))
add("p_fcf", "P/FCF", "Valuation", "x", "Market cap over free cash flow.", "p_fcf", ("Price to free cash flow", "Price to FCF"))
add("p_cfo", "P/CFO", "Valuation", "x", "Market cap over operating cash flow.", "p_cfo", ("Price to cash flow", "Price to CFO"))
add("earnings_yield", "Earnings yield", "Valuation", "pct", "EBIT as a percentage of enterprise value.", "earnings_yield")
add("book_value", "Book value", "Valuation", "INR", "Book value per share.", "bvps", ("BVPS", "Book value per share"))

# ---- bank metrics
add("nim", "NIM", "Banks", "pct", "Net interest margin (banks and NBFCs).", "nim", ("Net interest margin",))
add("gnpa_pct", "Gross NPA %", "Banks", "pct", "Gross non-performing assets, % of advances (banks, from results filings).", "gnpa_pct",
    ("GNPA", "Gross NPA"))
add("nnpa_pct", "Net NPA %", "Banks", "pct", "Net non-performing assets, % of advances (banks, from results filings).", "nnpa_pct",
    ("NNPA", "Net NPA"))
add("cet1_pct", "CET1 ratio", "Banks", "pct", "Common equity tier 1 capital, % of risk-weighted assets (banks).", "cet1_pct", ("CET1",))

# ---- ownership (from shareholding-pattern filings)
add("promoter_holding", "Promoter holding", "Ownership", "pct", "Promoter and promoter-group shareholding, latest quarter.", "promoter_holding",
    ("Promoter holding %", "Promoters"))
add("promoter_change", "Change in promoter holding", "Ownership", "pct", "Promoter holding minus the previous quarter's, in percentage points.",
    "holding_change", ("Promoter holding change",))
add("fii_holding", "FII holding", "Ownership", "pct", "Foreign institutional (FPI) shareholding, latest quarter.", "fii_holding",
    ("FPI holding", "Foreign institutional holding"))
add("fii_change", "Change in FII holding", "Ownership", "pct", "FII holding minus the previous quarter's, in percentage points.", "holding_change",
    ("FII holding change",))
add("dii_holding", "DII holding", "Ownership", "pct", "Domestic institutional shareholding (mutual funds, insurers, banks), latest quarter.",
    "dii_holding", ("Domestic institutional holding",))
add("dii_change", "Change in DII holding", "Ownership", "pct", "DII holding minus the previous quarter's, in percentage points.", "holding_change",
    ("DII holding change",))
add("public_holding", "Public holding", "Ownership", "pct", "All non-promoter shareholding, latest quarter.", "public_holding")
add("pledged_pct", "Pledged percentage", "Ownership", "pct", "Promoter shares pledged or encumbered, % of promoter holding.", "pledged_pct",
    ("Pledge %", "Promoter pledge", "Pledged"))

# ---- scores and models
add("composite_score", "Composite score", "Scores", "score", "Market Lens composite of durability, valuation and momentum, 0 to 100.",
    "composite_score", ("Composite",))
add("score_performance", "Performance score", "Scores", "score", "Scorecard pillar, 0 to 10, against peers.", "scorecard_pillar")
add("score_growth", "Growth score", "Scores", "score", "Scorecard pillar, 0 to 10, against peers.", "scorecard_pillar")
add("score_profitability", "Profitability score", "Scores", "score", "Scorecard pillar, 0 to 10, against peers.", "scorecard_pillar")
add("score_valuation", "Valuation score", "Scores", "score", "Scorecard pillar, 0 to 10, against peers. Cheaper scores higher.", "scorecard_pillar")
add("score_health", "Financial health score", "Scores", "score", "Scorecard pillar, 0 to 10, against peers.", "scorecard_pillar",
    ("Health score",))
add("score_entry", "Entry point score", "Scores", "score", "Scorecard pillar, 0 to 10: valuation zone plus trend.", "scorecard_pillar",
    ("Entry score",))
add("piotroski", "Piotroski score", "Scores", "score", "Piotroski F-score, 0 to 9 (shown only when all nine tests can be evaluated).",
    "piotroski", ("F-score", "Piotroski"))
add("altman_z", "Altman Z", "Scores", "x", "Altman Z-score; below 1.81 is the distress zone. Not for financial companies.", "altman_z",
    ("Altman Z-score", "Z-score"))
add("beneish_m", "Beneish M", "Scores", "x", "Beneish M-score; above -1.78 the accounts deserve a closer look. Not for financial companies.",
    "beneish_m", ("Beneish M-score", "M-score"))
add("forensics_score", "Forensics score", "Scores", "score", "100 minus penalties for red flags that fired, over the checks that could be run.",
    "forensics_score")
add("red_flags", "Red flags", "Scores", "count", "Number of red-flag checks that fired.", "forensics_score", ("Red flag count",))
add("price_cagr_5y", "Price CAGR 5Years", "Technicals", "pct", "Compound annual price return over five years (splits and bonuses adjusted).",
    "cagr", ("5 year price CAGR", "Return 5years"))
add("pe_5y_median", "P/E 5Years median", "Valuation", "x", "Median of the P/E at each of the last five financial year-ends.", "pe_vs_own",
    ("Median PE 5Years", "Historical PE 5Years"))
add("pe_vs_own", "P/E to own median", "Valuation", "x", "Current P/E divided by its own five-year median; below 1 is cheaper than usual.",
    "pe_vs_own", ("PE vs own median",))

# ---- technicals
for n in (20, 50, 100, 200):
    add(f"dma_{n}", f"DMA {n}", "Technicals", "INR", f"{n}-day simple moving average of the adjusted close.", "sma",
        (f"{n} DMA", f"SMA {n}", f"{n} day moving average", f"{n}DMA", f"{n} SMA"))
add("rsi", "RSI", "Technicals", "score", "14-day RSI.", "rsi", ("RSI 14",))
add("macd", "MACD", "Technicals", "INR", "MACD line (12, 26).", "macd")
add("macd_signal", "MACD Signal", "Technicals", "INR", "9-day signal line of MACD.", "macd")
add("macd_hist", "MACD Histogram", "Technicals", "INR", "MACD minus its signal line.", "macd")
add("golden_cross", "Golden cross", "Technicals", "flag", "1 when the 50-day average crossed above the 200-day average in the last 20 sessions.", "sma")
add("rs_rank", "RS Rank", "Technicals", "score", "Relative strength rank, 1 to 99.", "rs_rank", ("Relative strength rank", "Relative strength", "RS rating"))
add("beta", "Beta", "Technicals", "x", "Beta against the Nifty 50 over a year.", "beta")
add("volatility", "Volatility", "Technicals", "pct", "Annualised volatility over a year.", "volatility")
for key, label, aliases in (("1w", "1week", ("1W return", "Return over 1week", "1 week return")),
                            ("1m", "1month", ("1M return", "Return over 1month", "1 month return")),
                            ("3m", "3months", ("3M return", "Return over 3months", "3 month return")),
                            ("6m", "6months", ("6M return", "Return over 6months", "6 month return")),
                            ("1y", "1year", ("1Y return", "Return over 1year", "1 year return"))):
    add(f"return_{key}", f"Return {label}", "Technicals", "pct", f"Price return over {label}.", "return_period", aliases)
add("high_52w", "52w High", "Technicals", "INR", "Highest price of the last 252 sessions.", None, ("52 week high", "High price 52 weeks"))
add("low_52w", "52w Low", "Technicals", "INR", "Lowest price of the last 252 sessions.", None, ("52 week low", "Low price 52 weeks"))
add("from_52w_high", "From 52w high", "Technicals", "pct", "Percent below the 52-week high (0 means at the high).", "dist_52w_high",
    ("Distance from 52w high", "Down from 52w high"))
add("volume", "Volume", "Technicals", "count", "Shares traded in the latest session.")
add("volume_ratio", "Volume ratio", "Technicals", "x", "Latest volume divided by its 20-day average.", "volume_ratio", ("Relative volume",))
add("traded_value_1m", "Traded value 1month", "Technicals", "INR_CR", "Average daily traded value over 21 sessions, Rs crore.", "avg_traded_value",
    ("Average traded value 1month", "Traded value"))
add("traded_value_1y", "Traded value 1year", "Technicals", "INR_CR", "Average daily traded value over 252 sessions, Rs crore.", "avg_traded_value",
    ("Average traded value 1year",))
add("delivery_pct", "Delivery %", "Technicals", "pct", "Delivery percentage in the latest session.", "delivery_pct", ("Delivery",))
add("delivery_1w", "Delivery % 1week", "Technicals", "pct", "Average delivery percentage over 5 sessions.", "delivery_pct", ("Delivery 1week",))
add("delivery_1m", "Delivery % 1month", "Technicals", "pct", "Average delivery percentage over 21 sessions.", "delivery_pct", ("Delivery 1month",))


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def alias_index(extra: dict[str, str] | None = None) -> dict[str, str]:
    """normalised name/alias -> field key (or 'custom:<name>' for custom ratios)."""
    index: dict[str, str] = {}
    for f in FIELDS.values():
        for label in (f.name, f.key, *f.aliases):
            index.setdefault(normalise(label), f.key)
    for name in (extra or {}):
        index[normalise(name)] = f"custom:{name}"
    return index


def numeric_columns() -> list[str]:
    return [f.key for f in FIELDS.values() if f.kind == "number"]


def as_dicts() -> list[dict]:
    return [{"key": f.key, "name": f.name, "category": f.category, "unit": f.unit, "description": f.description,
             "formula_id": f.formula_id, "aliases": list(f.aliases[:6]), "kind": f.kind, "available": f.available,
             "note": f.note, "default_column": f.default_column} for f in FIELDS.values()]


DEFAULT_COLUMNS = ["price", "market_cap", "pe", "roce", "roe", "sales_growth", "profit_growth", "debt_to_equity"]
