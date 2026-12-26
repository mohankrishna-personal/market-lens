"""The formula catalogue: the single description of every number Market Lens calculates.

It feeds three things at once so they cannot drift apart: the UI tooltips, the screener
field list, and docs/FORMULAS.md (rendered by scripts/gen-formulas.sh).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Formula:
    id: str
    name: str
    meaning: str            # one plain-English sentence
    formula: str
    unit: str               # pct | x | INR_CR | INR | days | score | count | text
    category: str
    higher_is_better: bool | None = None
    notes: str = ""


FORMULAS: dict[str, Formula] = {}


def reg(id: str, name: str, meaning: str, formula: str, unit: str, category: str,
        hib: bool | None = None, notes: str = "") -> None:
    FORMULAS[id] = Formula(id, name, meaning, formula, unit, category, hib, notes)


# --------------------------------------------------------------------------- line items
# key -> (label, statement, unit). Monetary values are INR crore.
LINE_ITEMS: dict[str, tuple[str, str, str]] = {
    # Profit & loss
    "revenue": ("Sales", "pl", "INR_CR"),
    "raw_material_cost": ("Raw material cost", "pl", "INR_CR"),
    "purchases_stock_in_trade": ("Purchase of traded goods", "pl", "INR_CR"),
    "change_in_inventory": ("Change in inventory", "pl", "INR_CR"),
    "employee_cost": ("Employee cost", "pl", "INR_CR"),
    "power_fuel_cost": ("Power and fuel", "pl", "INR_CR"),
    "other_mfg_cost": ("Other manufacturing expenses", "pl", "INR_CR"),
    "selling_admin_cost": ("Selling and admin", "pl", "INR_CR"),
    "other_expenses": ("Other expenses", "pl", "INR_CR"),
    "total_expenses": ("Operating expenses", "pl", "INR_CR"),
    "operating_profit": ("Operating profit", "pl", "INR_CR"),
    "other_income": ("Other income", "pl", "INR_CR"),
    "ebitda": ("EBITDA", "pl", "INR_CR"),
    "depreciation": ("Depreciation", "pl", "INR_CR"),
    "ebit": ("EBIT", "pl", "INR_CR"),
    "operating_income": ("Operating income (after depreciation)", "pl", "INR_CR"),
    "interest": ("Interest", "pl", "INR_CR"),
    "exceptional_items": ("Exceptional items", "pl", "INR_CR"),
    "pbt": ("Profit before tax", "pl", "INR_CR"),
    "tax": ("Tax", "pl", "INR_CR"),
    "pat": ("Net profit", "pl", "INR_CR"),
    "pat_total": ("Profit for the period (before minority share)", "pl", "INR_CR"),
    "minority_pat": ("Minority share of profit", "pl", "INR_CR"),
    "associates_share": ("Share of associates and joint ventures", "pl", "INR_CR"),
    "eps_basic": ("EPS (basic, reported)", "pl", "INR"),
    "eps_diluted": ("EPS (diluted, reported)", "pl", "INR"),
    "dividend_amount": ("Dividend amount", "pl", "INR_CR"),
    # Banks / NBFCs
    "interest_earned": ("Interest earned", "pl", "INR_CR"),
    "interest_expended": ("Interest expended", "pl", "INR_CR"),
    "nii": ("Net interest income", "pl", "INR_CR"),
    "operating_expenses": ("Operating expenses", "pl", "INR_CR"),
    "provisions": ("Provisions and contingencies", "pl", "INR_CR"),
    "gnpa": ("Gross NPA", "bs", "INR_CR"),
    "nnpa": ("Net NPA", "bs", "INR_CR"),
    "gnpa_pct": ("Gross NPA %", "bs", "PCT"),
    "nnpa_pct": ("Net NPA %", "bs", "PCT"),
    "casa_pct": ("CASA ratio %", "bs", "PCT"),
    "car_pct": ("Capital adequacy %", "bs", "PCT"),
    "cet1_pct": ("CET1 capital ratio %", "bs", "PCT"),
    "deposits": ("Deposits", "bs", "INR_CR"),
    "advances": ("Advances", "bs", "INR_CR"),
    # Balance sheet
    "equity_capital": ("Equity share capital", "bs", "INR_CR"),
    "reserves": ("Reserves", "bs", "INR_CR"),
    "equity": ("Shareholders' funds", "bs", "INR_CR"),
    "minority_interest": ("Minority interest", "bs", "INR_CR"),
    "borrowings": ("Borrowings", "bs", "INR_CR"),
    "other_liabilities": ("Other liabilities", "bs", "INR_CR"),
    "payables": ("Trade payables", "bs", "INR_CR"),
    "current_liabilities": ("Current liabilities", "bs", "INR_CR"),
    "total_liabilities": ("Total liabilities", "bs", "INR_CR"),
    "net_block": ("Net block (fixed assets)", "bs", "INR_CR"),
    "cwip": ("Capital work in progress", "bs", "INR_CR"),
    "investments": ("Investments", "bs", "INR_CR"),
    "other_assets": ("Other assets", "bs", "INR_CR"),
    "receivables": ("Receivables", "bs", "INR_CR"),
    "inventory": ("Inventory", "bs", "INR_CR"),
    "cash": ("Cash and bank", "bs", "INR_CR"),
    "current_assets": ("Current assets", "bs", "INR_CR"),
    "total_assets": ("Total assets", "bs", "INR_CR"),
    "shares_outstanding": ("Number of equity shares", "bs", "COUNT"),
    "face_value": ("Face value", "bs", "INR"),
    # Cash flow
    "cfo": ("Cash from operating activity", "cf", "INR_CR"),
    "cfi": ("Cash from investing activity", "cf", "INR_CR"),
    "cff": ("Cash from financing activity", "cf", "INR_CR"),
    "net_cash_flow": ("Net cash flow", "cf", "INR_CR"),
    "capex": ("Capital expenditure", "cf", "INR_CR"),
    "dividends_paid": ("Dividends paid", "cf", "INR_CR"),
}

FLOW_STATEMENTS = {"pl", "cf"}       # summed for TTM
STOCK_STATEMENTS = {"bs"}            # latest value for TTM


def statement_of(line_item: str) -> str:
    return LINE_ITEMS[line_item][1] if line_item in LINE_ITEMS else "pl"


# Display layouts. (key, indent, kind) where kind: line | total | derived | pct
LAYOUT_GENERAL = {
    "pl": [
        ("revenue", 0, "total"),
        ("total_expenses", 0, "line"),
        ("raw_material_cost", 1, "line"), ("purchases_stock_in_trade", 1, "line"), ("change_in_inventory", 1, "line"),
        ("employee_cost", 1, "line"),
        ("power_fuel_cost", 1, "line"), ("other_mfg_cost", 1, "line"), ("selling_admin_cost", 1, "line"),
        ("other_expenses", 1, "line"),
        ("operating_profit", 0, "total"),
        ("opm", 0, "pct"),
        ("other_income", 0, "line"),
        ("interest", 0, "line"),
        ("depreciation", 0, "line"),
        ("pbt", 0, "total"),
        ("exceptional_items", 1, "line"),
        ("tax", 0, "line"),
        ("tax_rate", 0, "pct"),
        ("pat", 0, "total"),
        ("minority_pat", 1, "line"),
        ("eps", 0, "derived"),
        ("dividend_payout", 0, "pct"),
    ],
    "bs": [
        ("equity_capital", 0, "line"), ("reserves", 0, "line"), ("borrowings", 0, "line"),
        ("other_liabilities", 0, "line"), ("payables", 1, "line"),
        ("total_liabilities", 0, "total"),
        ("net_block", 0, "line"), ("cwip", 0, "line"), ("investments", 0, "line"),
        ("other_assets", 0, "line"),
        ("receivables", 1, "line"), ("inventory", 1, "line"), ("cash", 1, "line"),
        ("total_assets", 0, "total"),
    ],
    "cf": [
        ("cfo", 0, "line"), ("cfi", 0, "line"), ("cff", 0, "line"), ("net_cash_flow", 0, "total"),
        ("capex", 0, "line"), ("fcf", 0, "derived"),
    ],
}

LAYOUT_BANK = {
    "pl": [
        ("interest_earned", 0, "total"), ("interest_expended", 0, "line"), ("nii", 0, "total"),
        ("other_income", 0, "line"), ("operating_expenses", 0, "line"), ("employee_cost", 1, "line"),
        ("provisions", 0, "line"), ("pbt", 0, "total"), ("tax", 0, "line"), ("pat", 0, "total"),
        ("eps", 0, "derived"),
    ],
    "bs": [
        ("equity_capital", 0, "line"), ("reserves", 0, "line"), ("deposits", 0, "line"),
        ("borrowings", 0, "line"), ("other_liabilities", 0, "line"), ("total_liabilities", 0, "total"),
        ("advances", 0, "line"), ("investments", 0, "line"), ("cash", 0, "line"),
        ("net_block", 0, "line"), ("other_assets", 0, "line"), ("total_assets", 0, "total"),
        ("gnpa", 0, "line"), ("nnpa", 0, "line"), ("gnpa_pct", 0, "pct"), ("nnpa_pct", 0, "pct"),
        ("casa_pct", 0, "pct"), ("car_pct", 0, "pct"), ("cet1_pct", 0, "pct"),
    ],
    "cf": [
        ("cfo", 0, "line"), ("cfi", 0, "line"), ("cff", 0, "line"), ("net_cash_flow", 0, "total"),
    ],
}

DERIVED_ROW_LABELS = {
    "opm": "OPM %", "tax_rate": "Tax %", "eps": "EPS (Rs, adjusted)", "dividend_payout": "Dividend payout %",
    "fcf": "Free cash flow",
}

# --------------------------------------------------------------------------- formulas
# Size and valuation
reg("market_cap", "Market cap", "What the whole company is worth at the latest share price.",
    "Latest close x shares outstanding (as published by NSE; otherwise price x latest reported shares)", "INR_CR", "size")
reg("enterprise_value", "Enterprise value", "The price of the whole business including its debt, net of its cash.",
    "Market cap + borrowings + minority interest - cash and bank", "INR_CR", "size")
reg("pe", "P/E", "How many rupees you pay for one rupee of yearly profit.",
    "Market cap / net profit (TTM). Not shown when profit is zero or negative.", "x", "valuation", False)
reg("pb", "P/B", "Price compared with the accounting net worth per share.",
    "Market cap / shareholders' funds (latest)", "x", "valuation", False)
reg("ps", "Price/Sales", "Price compared with yearly sales.", "Market cap / sales (TTM)", "x", "valuation", False)
reg("ev_ebitda", "EV/EBITDA", "Enterprise value compared with operating cash profit before interest, tax and depreciation.",
    "Enterprise value / EBITDA (TTM). Not shown when EBITDA is zero or negative.", "x", "valuation", False)
reg("ev_sales", "EV/Sales", "Enterprise value compared with yearly sales.", "Enterprise value / sales (TTM)", "x", "valuation", False)
reg("p_cfo", "Price/CFO", "Price compared with cash generated from operations.",
    "Market cap / cash from operating activity (latest year)", "x", "valuation", False)
reg("p_fcf", "Price/FCF", "Price compared with free cash flow.",
    "Market cap / free cash flow (latest year). Not shown when free cash flow is zero or negative.", "x", "valuation", False)
reg("peg", "PEG", "P/E relative to profit growth; below 1 means growth is cheap relative to price.",
    "P/E / 3-year EPS CAGR in %. Not shown when growth is zero or negative.", "x", "valuation", False)
reg("earnings_yield", "Earnings yield", "Operating profit you get per rupee of enterprise value.",
    "EBIT (TTM) / enterprise value x 100", "pct", "valuation", True)
reg("dividend_yield", "Dividend yield", "Yearly dividend as a percentage of the share price.",
    "Dividend per share (latest year) / price x 100", "pct", "valuation", True)
reg("dividend_payout", "Dividend payout", "Share of profit paid out as dividends.",
    "Dividends / net profit x 100", "pct", "cash", None)

# Per share
reg("eps", "EPS", "Profit earned for each share.",
    "Net profit (TTM) / shares outstanding. Historical values are restated for later splits and bonuses.", "INR", "per_share", True)
reg("bvps", "Book value per share", "Accounting net worth for each share.",
    "Shareholders' funds / shares outstanding", "INR", "per_share", True)
reg("dps", "Dividend per share", "Dividend paid for each share.", "Dividend amount / shares outstanding", "INR", "per_share", True)
reg("sales_per_share", "Sales per share", "Yearly sales for each share.", "Sales (TTM) / shares outstanding", "INR", "per_share", True)

# Returns
reg("roe", "ROE", "Profit earned on shareholders' money.",
    "Net profit / average shareholders' funds x 100 (average of opening and closing)", "pct", "returns", True)
reg("roce", "ROCE", "Operating profit earned on all the long-term money in the business.",
    "EBIT / average capital employed x 100, where capital employed = shareholders' funds + minority interest + borrowings",
    "pct", "returns", True)
reg("roic", "ROIC", "After-tax operating profit earned on capital actually invested in operations.",
    "EBIT x (1 - tax rate) / average invested capital x 100, where invested capital = shareholders' funds + minority interest + borrowings - cash",
    "pct", "returns", True, "Tax rate = tax / PBT, limited to 0-50%; 25% is assumed (and flagged) when it cannot be measured.")
reg("roa", "ROA", "Profit earned on every rupee of assets.", "Net profit / average total assets x 100", "pct", "returns", True)

# Margins
reg("opm", "OPM", "Operating profit kept from each rupee of sales.", "Operating profit / sales x 100", "pct", "margins", True,
    "Operating profit = sales - operating expenses, before other income, interest and depreciation.")
reg("ebitda_margin", "EBITDA margin", "EBITDA as a share of sales.", "EBITDA / sales x 100", "pct", "margins", True,
    "EBITDA = operating profit + other income (= PBT + interest + depreciation, before exceptional items).")
reg("ebit_margin", "EBIT margin", "Profit before interest and tax as a share of sales.", "EBIT / sales x 100", "pct", "margins", True)
reg("npm", "Net profit margin", "Net profit kept from each rupee of sales.", "Net profit / sales x 100", "pct", "margins", True)
reg("tax_rate", "Effective tax rate", "Share of pre-tax profit paid as tax.", "Tax / profit before tax x 100", "pct", "margins", None)
reg("pat_ex_exceptional", "Net profit excl. exceptionals", "Net profit with one-off items removed.",
    "Net profit - exceptional items x (1 - tax rate)", "INR_CR", "margins", True)

# Efficiency
reg("asset_turnover", "Asset turnover", "Sales generated per rupee of assets.", "Sales / average total assets", "x", "efficiency", True)
reg("fixed_asset_turnover", "Fixed asset turnover", "Sales generated per rupee of fixed assets.", "Sales / average net block", "x", "efficiency", True)
reg("debtor_days", "Debtor days", "Days of sales waiting to be collected.", "Receivables / sales x 365", "days", "efficiency", False)
reg("inventory_days", "Inventory days", "Days of sales held as stock.", "Inventory / sales x 365", "days", "efficiency", False,
    "Sales is used as the base (cost of goods sold is not available for every source).")
reg("payable_days", "Creditor days", "Days of sales owed to suppliers.", "Trade payables / sales x 365", "days", "efficiency", None)
reg("cash_conversion_cycle", "Cash conversion cycle", "Days between paying suppliers and collecting from customers.",
    "Debtor days + inventory days - creditor days", "days", "efficiency", False)

# Leverage and liquidity
reg("debt_to_equity", "Debt to equity", "Borrowed money for each rupee of shareholders' money.",
    "Borrowings / shareholders' funds", "x", "leverage", False)
reg("net_debt", "Net debt", "Borrowings left after using all cash.", "Borrowings - cash and bank", "INR_CR", "leverage", False)
reg("net_debt_to_ebitda", "Net debt/EBITDA", "Years of EBITDA needed to repay net debt.", "(Borrowings - cash) / EBITDA (TTM)", "x", "leverage", False)
reg("interest_coverage", "Interest coverage", "How many times operating profit covers the interest bill.",
    "EBIT / interest", "x", "leverage", True)
reg("current_ratio", "Current ratio", "Short-term assets for each rupee of short-term dues.", "Current assets / current liabilities", "x", "liquidity", True)
reg("quick_ratio", "Quick ratio", "Like the current ratio, but ignoring stock that may be slow to sell.",
    "(Current assets - inventory) / current liabilities", "x", "liquidity", True)

# Cash
reg("fcf", "Free cash flow", "Cash left after running the business and paying for capital expenditure.",
    "Cash from operating activity - capital expenditure", "INR_CR", "cash", True)
reg("cfo_to_pat", "CFO/PAT", "How much of reported profit turned up as cash.",
    "Cash from operating activity / net profit. Not shown when profit is zero or negative.", "x", "cash", True)
reg("cfo_to_ebitda", "CFO/EBITDA", "Operating cash flow relative to EBITDA.", "Cash from operating activity / EBITDA", "x", "cash", True)
reg("fcf_margin", "FCF margin", "Free cash flow as a share of sales.", "Free cash flow / sales x 100", "pct", "cash", True)

# DuPont (5-stage)
reg("dupont_tax_burden", "Tax burden", "Share of pre-tax profit kept after tax.", "Net profit / profit before tax", "x", "dupont", True)
reg("dupont_interest_burden", "Interest burden", "Share of operating profit left after interest.", "Profit before tax / EBIT", "x", "dupont", True)
reg("dupont_ebit_margin", "EBIT margin (DuPont)", "Operating profit per rupee of sales.", "EBIT / sales", "x", "dupont", True)
reg("dupont_asset_turnover", "Asset turnover (DuPont)", "Sales per rupee of assets.", "Sales / average total assets", "x", "dupont", True)
reg("dupont_leverage", "Equity multiplier", "Assets carried for each rupee of shareholders' money.",
    "Average total assets / average shareholders' funds", "x", "dupont", None)
reg("dupont_roe", "ROE (DuPont)", "ROE rebuilt from its five drivers.",
    "Tax burden x interest burden x EBIT margin x asset turnover x equity multiplier x 100", "pct", "dupont", True)

# Growth
reg("growth_yoy", "YoY growth", "Change compared with the same period a year earlier.",
    "(This period - same period last year) / same period last year x 100. Not shown when the base is zero or negative.", "pct", "growth", True)
reg("growth_qoq", "QoQ growth", "Change compared with the previous quarter.",
    "(This quarter - previous quarter) / previous quarter x 100. Not shown when the base is zero or negative.", "pct", "growth", True)
reg("cagr", "CAGR", "The steady yearly growth rate that links the start and end values.",
    "(End / start)^(1 / years) - 1, x 100. Needs both values to be positive.", "pct", "growth", True)
reg("ttm", "TTM", "The latest twelve months.",
    "P&L and cash-flow items: sum of the last four quarters. Balance-sheet items: latest reported value.", "INR_CR", "growth", None)

# Banks and NBFCs
reg("nim", "Net interest margin", "Interest spread earned on the balance sheet.",
    "Net interest income / average total assets x 100", "pct", "bank", True,
    "Average total assets stands in for average interest-earning assets, which filings do not always give.")
reg("cost_to_income", "Cost to income", "Operating cost for each rupee of income.",
    "Operating expenses / (net interest income + other income) x 100", "pct", "bank", False)
reg("credit_cost", "Credit cost", "Provisions as a share of loans.", "Provisions / average advances x 100", "pct", "bank", False)
reg("p_abv", "P/ABV", "Price compared with book value after removing net bad loans.",
    "Market cap / (shareholders' funds - net NPA)", "x", "bank", False)
reg("gnpa_pct", "Gross NPA %", "Bad loans as a share of all loans, before provisions.", "As reported", "pct", "bank", False)
reg("nnpa_pct", "Net NPA %", "Bad loans as a share of all loans, after provisions.", "As reported", "pct", "bank", False)
reg("casa_pct", "CASA ratio", "Share of deposits in low-cost current and savings accounts.", "As reported", "pct", "bank", True)
reg("car_pct", "Capital adequacy", "Capital held against risk-weighted assets.", "As reported", "pct", "bank", True)

# Technicals
reg("sma", "Simple moving average", "Average closing price over the last N sessions.", "Sum of last N closes / N", "INR", "technical")
reg("ema", "Exponential moving average", "Moving average that weights recent prices more.",
    "EMA today = close x k + EMA yesterday x (1 - k), k = 2 / (N + 1); seeded with the first close", "INR", "technical")
reg("rsi", "RSI (14)", "Momentum gauge from 0 to 100; above 70 is often called overbought, below 30 oversold.",
    "100 - 100 / (1 + average gain / average loss), Wilder smoothing over 14 sessions; 100 when there are gains but no "
    "losses; not available when the price did not move at all (no gains and no losses)", "score", "technical")
reg("macd", "MACD (12, 26, 9)", "Trend gauge from the gap between a fast and a slow moving average.",
    "MACD = EMA12 - EMA26; signal = EMA9 of MACD; histogram = MACD - signal", "INR", "technical")
reg("bollinger", "Bollinger Bands (20, 2)", "A band two standard deviations either side of the 20-day average.",
    "SMA20 +/- 2 x standard deviation of the last 20 closes (population)", "INR", "technical")
reg("atr", "ATR (14)", "Average daily trading range, including gaps.",
    "Wilder average over 14 sessions of max(high - low, |high - previous close|, |low - previous close|)", "INR", "technical")
reg("adx", "ADX (14)", "Strength of a trend regardless of direction; above 25 is usually called trending.",
    "Wilder-smoothed average of DX = |+DI - -DI| / (+DI + -DI) x 100", "score", "technical")
reg("supertrend", "Supertrend (10, 3)", "A trailing line that flips between support and resistance.",
    "Bands = (high + low) / 2 +/- 3 x ATR10; the line follows the lower band in an uptrend and the upper band in a downtrend", "INR", "technical")
reg("vwap", "VWAP (rolling 20)", "Average price weighted by volume over the last 20 sessions.",
    "Sum(typical price x volume) / sum(volume) over 20 sessions, typical price = (high + low + close) / 3", "INR", "technical")
reg("return_period", "Return", "Price change over the period, adjusted for splits and bonuses.",
    "Close today / close N sessions ago - 1, x 100 (1W = 5, 1M = 21, 3M = 63, 6M = 126, 1Y = 252 sessions)", "pct", "technical", True)
reg("dist_52w_high", "Distance from 52-week high", "How far the price sits below its highest close of the last year.",
    "(Close / highest high of last 252 sessions - 1) x 100", "pct", "technical", True)
reg("rs_rank", "Relative strength rank", "Where the stock's one-year price performance ranks in the market, 1 (weakest) to 99 (strongest).",
    "Percentile rank across all stocks of 0.4 x 3M return + 0.2 x 6M return + 0.2 x 9M return + 0.2 x 12M return", "score", "technical", True,
    "Our own transparent formula; needs about a year of price history.")
reg("beta", "Beta vs Nifty 50", "How much the stock tends to move when the Nifty 50 moves 1%.",
    "Covariance(stock daily returns, Nifty 50 daily returns) / variance(Nifty 50 daily returns), last 252 sessions", "x", "technical")
reg("volatility", "Volatility (1Y)", "How much the price swings, annualised.",
    "Standard deviation of daily log returns over 252 sessions x sqrt(252) x 100", "pct", "technical", False)
reg("avg_traded_value", "Average traded value", "Average rupee value traded per day.", "Mean of daily turnover over the period", "INR_CR", "technical", True)
reg("delivery_pct", "Delivery %", "Share of traded shares that were actually delivered rather than squared off intraday.",
    "Delivered quantity / traded quantity x 100 (as published by NSE); period values are the average of daily figures", "pct", "technical")
reg("volume_ratio", "Volume vs 20-day average", "Today's volume compared with its recent average.", "Volume / average volume of the previous 20 sessions", "x", "technical")
# Technicals page (Phase 6): levels, gaps, crossovers, breakouts
reg("atr_pct", "ATR %", "The typical daily trading range as a percentage of the price.", "ATR(14) / close x 100", "pct", "technical")
reg("dist_ma", "Distance from a moving average", "How far the latest close sits above (+) or below (-) the average.",
    "(Close / simple moving average of the last N closes - 1) x 100", "pct", "technical")
reg("dist_52w_low", "Distance from 52-week low", "How far the price sits above its lowest low of the last year.",
    "(Close / lowest low of last 252 sessions - 1) x 100", "pct", "technical")
reg("tech_swing", "Swing high and swing low", "A local peak or trough in the price: the turning points that levels are built from.",
    "Swing high: a session's high is above every high of the 5 sessions before it and not below any high of the 5 sessions after it; "
    "swing low: the same with lows, mirrored", "INR", "technical", None,
    "A swing point is confirmed only 5 sessions later, so the latest 5 sessions never carry one. Flat prices have none.")
reg("tech_level", "Support and resistance level", "A price the stock has turned at more than once. Below the latest close it is called "
    "support, above it resistance.", "Average price of the swing highs and lows that lie within the tolerance of each other "
    "(at least 2 of them); touches = how many swing points form the level", "INR", "technical", None,
    "Our own transparent rule. Swing points before a data break are not used. A description of where the price has turned, not a forecast.")
reg("tech_level_tolerance", "Level tolerance", "How close two turning points must be to count as the same level; wider for more volatile stocks.",
    "0.5 x ATR % (ATR(14) / close x 100) of the latest session, applied as a percentage of the level's price", "pct", "technical")
reg("tech_level_distance", "Distance to a level", "How far a level is from the latest close.", "(Level price / latest close - 1) x 100",
    "pct", "technical")
reg("tech_gap", "Opening gap", "The stock opened above the whole of the previous session's range (gap-up) or below it (gap-down).",
    "Gap-up: open > previous high; gap-down: open < previous low. Size = (open / previous close - 1) x 100; "
    "beyond the range = (open / previous high or low - 1) x 100", "pct", "technical", None,
    "Listed when the size is at least 1% (adjustable). The first session after a break in trading of more than 7 days is marked. "
    "A day that is a data break is not a gap.")
reg("tech_gap_fill", "Gap filled", "Whether the price has since traded back through the gap.",
    "Gap-up: the first session (the gap day included) whose low <= the previous session's high; gap-down: whose high >= the previous "
    "session's low. Until then the gap is open, from that high or low to the nearest price traded since", "text", "technical")
reg("tech_ma_cross", "Moving-average crossover", "One average (or the price) moved from one side of a slower average to the other.",
    "Up: fast <= slow on the previous session and fast > slow on this one; down: the reverse. Pairs: SMA50 / SMA200 "
    "(golden cross up, death cross down), SMA20 / SMA50, and close / SMA200", "text", "technical", None,
    "Simple moving averages of the adjusted close. An average whose window contains a data break is marked.")
reg("tech_return_since", "Return since the event", "Price change from the close on the day of the event to the latest close.",
    "(Latest close / close on the event day - 1) x 100", "pct", "technical", None, "Price return; dividends are not included.")
reg("tech_breakout", "Breakout and breakdown", "A close beyond the range of the previous N sessions.",
    "Breakout: close > highest high of the previous N sessions; breakdown: close < lowest low of the previous N sessions "
    "(N = 20, 55 or 252). Only the first session of a run is listed. By = (close / that high or low - 1) x 100", "pct", "technical", None,
    "Needs N earlier sessions. A day that is a data break is not a breakout; a window that contains one is marked.")
reg("tech_breakout_held", "Breakout held", "Whether the price was still beyond the broken level some sessions later.",
    "Breakout: close 5 (or 10) sessions later > the level; breakdown: close 5 (or 10) sessions later < the level", "text", "technical",
    None, "Empty until that many sessions have passed.")
reg("group_index", "Sector or industry index", "One line for a whole group of companies, built from their own prices.",
    "Each day's index return = average of the members' adjusted daily returns (equal weight, rebalanced daily), or their average "
    "weighted by value at the previous close (adjusted close x today's share count) for market-cap weight; compounded from 100",
    "index", "technical", None,
    "Uses today's members throughout, so companies that failed or left are missing and past returns look better than they were. "
    "Dividends are not included. Needs at least 3 members with a price; days that are data breaks are left out.")
reg("group_return", "Sector return", "How much the total value of a sector's companies changed over the period.",
    "(Sum of market caps today / sum of the same companies' values at the start of the period - 1) x 100, where a company's starting "
    "value = market cap today / (1 + its return)", "pct", "technical", None,
    "The same as weighting each company's return by its value at the start. Uses today's companies and share counts; dividends are not "
    "included. Companies without a price at the start of the period, or with a demerger or similar unadjusted event during it, are left out.")
reg("group_stage", "Stage", "Where a sector or industry stands in its cycle: 1 Basing, 2 Advancing, 3 Topping, 4 Declining.",
    "Read at each week's last close. Slope = (150-session average / the same average 20 sessions earlier - 1) x 100. "
    "2: index above the average and slope > +1%; 4: index below the average and slope < -1%; otherwise 3 if the last clear stage "
    "was 2, and 1 if it was 4", "text", "technical", None,
    "Our own transparent version of the 30-week-average stage method; other tools use other rules and will differ. "
    "A description of the past, not a forecast. The current week can still change until its last session.")
reg("check_volume", "Higher volume", "Whether the stock has been trading more than it used to.",
    "Average volume of the last 10 sessions / average volume of the 50 sessions before them; passes above 1 (adjustable)", "x", "technical", None,
    "Volume can rise on falling prices too: read it with the other checks.")
reg("check_strength", "Relative strength vs an index", "Whether the stock did better than the index.",
    "(Close / close N sessions ago - index / index N sessions ago) x 100, N = 55, 123 or 252; passes above 0", "pct", "technical", None,
    "Not the same as RSI, or as the RS rank, which compares the stock with every other stock.")
reg("check_industry", "Hot industry", "Whether the stock's industry is leading.",
    "The industry's equal-weight index is in Stage 2 (advancing) and its 3-month return is above the Nifty 500's", "text", "technical", None,
    "Uses the narrower industry when it has at least 3 companies, otherwise the NSE sector. Only about 750 companies are classified.")
reg("tech_data_break", "Data break", "A price jump that comes from a corporate action the series is not adjusted for, not from trading.",
    "The adjusted close moves 25% or more in one session within 3 days of a corporate action (other than a dividend or a general "
    "meeting) or an ISIN change", "pct", "technical", None,
    "Typically a demerger or a rights issue. Such a day is never reported as a gap or a breakout.")


# Documents (Phase 6)
reg("concall_tone", "Concall tone score", "Whether the words used on an earnings call lean positive or negative. A word count, "
    "not a judgement of the results.",
    "(positive words - negative words) / (positive words + negative words), from -1 to +1; a positive word within three words after "
    "a negation (not, no, never...) counts as negative; uncertain words (may, might, uncertain...) are counted apart per 100 words",
    "score", "documents", None,
    "Our own short word lists, shown in calc/tone.py. Management's remarks and answers are scored when the speakers can be told "
    "apart, else the whole transcript (the moderator is left out). Not scored with too few tone words. Kept out of SUE, the PEAD "
    "Score and every backtest.")


# Ownership
reg("promoter_holding", "Promoter holding", "Share of the company held by its promoters and promoter group.",
    "Promoter and promoter-group shares / all shares x 100, as filed in the latest shareholding pattern", "pct", "ownership", None)
reg("fii_holding", "FII holding", "Share held by foreign institutional (portfolio) investors.",
    "Foreign institutional shares / all shares x 100, as filed", "pct", "ownership", None)
reg("dii_holding", "DII holding", "Share held by domestic institutions: mutual funds, insurers, banks, pension funds.",
    "Domestic institutional shares / all shares x 100, as filed", "pct", "ownership", None)
reg("public_holding", "Public holding", "Share held by everyone other than the promoters.",
    "Public shares / all shares x 100, as filed", "pct", "ownership", None)
reg("holding_change", "Change in holding", "How a holder group's stake moved since the previous quarter.",
    "Holding % this quarter - holding % previous quarter (percentage points)", "pct", "ownership", None)
reg("pledged_pct", "Pledged percentage", "Share of the promoters' own holding that is pledged or otherwise encumbered.",
    "Promoter shares pledged or encumbered / promoter shares x 100", "pct", "ownership", False,
    "From the exchange's pledge disclosure, else the shareholding pattern. Shares pledged in the depository by other holders are not counted.")
reg("cet1_pct", "CET1 ratio", "A bank's core equity capital against its risk-weighted assets.", "As reported", "pct", "bank", True)

# Standard models
reg("piotroski", "Piotroski F-score", "Nine pass/fail tests of profitability, balance-sheet strength and efficiency; 8 or 9 is strong.",
    "One point each for: profit > 0; operating cash flow > 0; ROA up; cash flow > profit; borrowings/assets not up; "
    "current ratio up; no new shares; margin up; asset turnover up", "score", "models", True,
    "ROA and turnover use opening assets. Gross margin is used when material costs are reported, else operating margin. "
    "Shown only when all nine tests can be evaluated. Not for financial companies.")
reg("altman_z", "Altman Z-score", "A bankruptcy-risk gauge: above 2.99 safe, 1.81 to 2.99 grey, below 1.81 distress.",
    "1.2 x working capital/assets + 1.4 x reserves/assets + 3.3 x EBIT/assets + 0.6 x market cap/total liabilities + 1.0 x sales/assets",
    "x", "models", True, "The original 1968 model for listed manufacturers; reserves stand in for retained earnings. Not for financial companies.")
reg("beneish_m", "Beneish M-score", "A screen for possible earnings manipulation; above -1.78 deserves a closer look.",
    "-4.84 + 0.920 DSRI + 0.528 GMI + 0.404 AQI + 0.892 SGI + 0.115 DEPI - 0.172 SGAI + 4.679 TATA - 0.327 LVGI", "x", "models", False,
    "SGAI uses employee plus other expenses (selling and admin costs are not reported separately); LVGI uses total liabilities / assets. "
    "Not for financial companies.")

# Scorecard (our own transparent model)
reg("scorecard_pillar", "Scorecard pillar", "How the company ranks among its peers on one theme, from 0 (worst) to 10 (best).",
    "Weighted average of the pillar's inputs' percentile ranks among peers / 10. Needs at least half of the inputs.", "score", "scores", True,
    "Peers: same industry and same type of business; the sector, then the whole market, when fewer than five peers have the figure. "
    "Weights are editable in Settings. Green from 7, amber from 4, red below.")
reg("composite_score", "Composite score", "One 0-100 number combining durability, valuation and momentum.",
    "Weighted mean of durability (profitability, financial health, growth), valuation, and momentum (performance, entry point, "
    "relative strength rank); default weights 40 / 30 / 30", "score", "scores", True,
    "A missing group is left out and the others re-weighted; at least two groups are needed.")
reg("rsi_fit", "RSI closeness to 60", "Scores an RSI near 60 (a steady uptrend that is not overheated) highest.",
    "max(0, 100 - |RSI - 60| x 2.5)", "score", "scores", True)
reg("pe_vs_own", "P/E to own median", "Today's P/E relative to what the company itself has usually traded at.",
    "P/E (TTM) / median of the P/E at each of the last five financial year-ends (needs at least three)", "x", "valuation", False)
reg("forensics_score", "Forensics score", "A 0-100 checklist score; each red flag that fires costs points.",
    "100 - sum of penalties (high 20, medium 10, low 5) over the checks that could be evaluated; needs at least four", "score", "scores", True,
    "Checks that cannot be run (data not loaded) are listed as unchecked and do not count for or against.")

# Valuation models
reg("dcf_fcff", "DCF (free cash flow to the firm)", "What the business's future cash flows are worth today, per share.",
    "Sum of [EBIT x (1 - tax) + depreciation - capex - change in working capital] / (1 + WACC)^t, plus a terminal value "
    "= final cash flow x (1 + g) / (WACC - g); less net debt and minority interest; divided by shares", "INR", "valuation_models", None,
    "Not used for banks, NBFCs and insurers. An estimate from the stated assumptions, never a target price.")
reg("dcf_fcfe", "DCF (free cash flow to equity)", "The value of cash flows left for shareholders after interest and reinvestment.",
    "Sum of [(EBIT - interest) x (1 - tax) + depreciation - capex - change in working capital + new borrowing] / (1 + cost of equity)^t, "
    "plus terminal value; divided by shares", "INR", "valuation_models", None)
reg("reverse_dcf", "Reverse DCF", "The sales growth the current share price already assumes.",
    "The first-stage growth rate at which the DCF value per share equals today's price (found by bisection)", "pct", "valuation_models", None)
reg("margin_of_safety", "Margin of safety", "How far the price sits below the estimated value.",
    "(Estimated value - price) / estimated value x 100; negative when the price is above the estimate", "pct", "valuation_models", True)
reg("graham_number", "Graham number", "Benjamin Graham's ceiling price for a defensive investor.",
    "sqrt(22.5 x EPS x book value per share); needs both to be positive", "INR", "valuation_models", None)
reg("eps_multiple", "EPS growth and exit multiple", "Grow earnings, apply an exit P/E, and discount back to today.",
    "EPS x (1 + growth)^years x exit P/E / (1 + discount rate)^years", "INR", "valuation_models", None)
reg("book_value_model", "Book value model", "Compound book value at the retained ROE, apply an exit P/B, add dividends.",
    "Present value of dividends + book value after n years x exit P/B / (1 + discount rate)^n, book growing at ROE x (1 - payout)",
    "INR", "valuation_models", None)
reg("ddm", "Dividend discount model", "The present value of all future dividends.",
    "Gordon growth: next dividend / (cost of equity - growth); two-stage: high-growth dividends discounted, then Gordon growth",
    "INR", "valuation_models", None)
reg("residual_income", "Residual income", "Book value plus the value of profits earned above the cost of equity (used for lenders).",
    "Book value + sum of book x (ROE - cost of equity) / (1 + cost of equity)^t + terminal value", "INR", "valuation_models", None)
reg("justified_pb", "P/B justified by ROE", "The price-to-book multiple a lender's ROE supports.",
    "(ROE - growth) / (cost of equity - growth)", "x", "valuation_models", None)
reg("valuation_band", "Valuation band", "Where today's multiple sits against its own history.",
    "Average and +/-1 and +/-2 standard deviations of the month-end multiple, each month using only results filed by then", "x",
    "valuation_models", None)


# --------------------------------------------------------------------------- PEAD research (Phase 3)
reg("pead_day0", "Day 0", "The first session in which a result could be traded.",
    "Filed before 09:00 IST on a session day: that session. 09:00-15:29: that session (its open came before the news, "
    "so an open entry moves to Day +1). 15:30 or later, or on a weekend/holiday: the next session", "text", "pead",
    notes="Event time is the earliest of the results-filing listing and a matched results announcement.")
reg("pead_sue", "SUE (standardised unexpected earnings)", "How unusual this quarter's EPS change from a year ago is, "
    "compared with the company's own recent EPS changes.",
    "(EPS this quarter - EPS same quarter last year) / standard deviation of the same YoY differences over the previous "
    "8 quarters (at least 4)", "x", "pead", True,
    notes="EPS is basic EPS put on one share base for splits and bonuses known at the event. Negative, sign-changing and "
          "near-zero year-ago EPS are flagged, not hidden.")
reg("pead_yoy_accel", "Revenue acceleration", "Whether sales growth sped up or slowed this quarter.",
    "Sales growth YoY this quarter - sales growth YoY last quarter (points)", "pct", "pead", True)
reg("pead_qoq_vs_season", "Growth vs season", "This quarter's QoQ growth against what the same quarter usually brings.",
    "QoQ growth - median QoQ growth of the same fiscal quarter in up to 3 earlier years (points)", "pct", "pead", True)
reg("pead_margin_bps", "Margin change", "How much the EBITDA margin moved, in basis points.",
    "(EBITDA / sales this quarter - EBITDA / sales a year earlier) x 10,000", "bps", "pead", True,
    notes="Lenders use pre-provision operating profit and have no margin.")
reg("pead_pat_ex", "PAT growth excluding exceptional items", "Profit growth with one-off items taken out.",
    "PAT - exceptional items x (1 - tax / PBT, kept within 0-50%) compared with the same quarter last year", "pct", "pead", True)
reg("pead_gap", "Gap at Day 0 open", "How far the stock opened from the last close before the result.",
    "Day 0 open / Day -1 close - 1 (adjusted prices)", "pct", "pead", None,
    notes="Not meaningful for results filed during market hours: that open came before the news.")
reg("pead_vol_ratio", "Day 0 volume ratio", "Day 0 volume against its usual level.",
    "Day 0 volume / average volume of the 20 sessions before Day 0", "x", "pead", True)
reg("pead_deliv_spike", "Delivery % spike", "Whether more of the Day 0 volume was taken into delivery than usual.",
    "Day 0 delivery % - average delivery % of the 20 sessions before Day 0 (points)", "pct", "pead", True)
reg("pead_close_in_range", "Close in day's range", "Where Day 0 closed between its low (0) and high (1).",
    "(Close - low) / (high - low) on Day 0", "x", "pead", True)
reg("pead_dist_high", "Distance from 52-week high", "How far below its one-year high the stock was before the result.",
    "Day -1 close / highest high of the previous 250 sessions - 1", "pct", "pead", True)
reg("pead_rs_pre", "Relative strength before the result", "The stock's 60-session return against the market's.",
    "Stock return over the 60 sessions to Day -1 - Nifty 500 return over the same sessions (points)", "pct", "pead", True)
reg("pead_ar", "Abnormal return (AR)", "The part of a day's move not explained by the market.",
    "Benchmark-adjusted: stock return - Nifty 500 (or sector index) return. Market model: stock return - (alpha + beta x "
    "Nifty 500 return), alpha and beta from OLS over Day -250 to Day -30 (at least 100 sessions)", "pct", "pead", True,
    notes="A session the stock did not trade counts as zero; its move lands on the next traded session.")
reg("pead_car", "Cumulative abnormal return (CAR)", "The abnormal return added up over a window of sessions.",
    "Sum of AR over the window, e.g. Day +2 to +20; missing if the stock stopped trading inside the window", "pct", "pead", True)
reg("pead_aar", "Average abnormal return (AAR) and CAR curve", "The average path of many results.",
    "AAR(t) = mean AR across events on day t; CAR(t) = mean of each event's cumulated AR; 95% band = CAR +/- 1.96 x "
    "sd / sqrt(n) across events", "pct", "pead", None,
    notes="Events on the same day move together, so the band is optimistic.")
reg("pead_stage", "PEAD stage", "Where the latest result sits in its drift.",
    "Day-0 trigger: Day 0 or +1. Active drift: 2-60 sessions after, abnormal return since Day 0 has the surprise's sign "
    "and price within 15% of its 20-day average. Extended: same but more than 15% away. Base: otherwise", "text", "pead")
reg("pead_score", "PEAD Score", "A 0-100 blend of surprise, growth, quality, reaction, liquidity, strength and the "
    "stock's own drift history (Market Lens's own model; weights editable).",
    "Weighted average of 0-100 components: percentiles of SUE, revenue acceleration, margin change, Day 0 abnormal "
    "return and volume ratio, traded value, relative strength and past +2..+20 drift, plus a quality score "
    "(small exceptional items; CFO / PAT). Missing components are left out and the rest re-weighted (needs half "
    "the weight)", "score", "pead", True,
    notes="Percentiles compare with every company's latest result in the last 130 sessions.")

# --------------------------------------------------------------------------- Market Pulse (Phase 4)
P4 = "pulse"
reg("mood_gauge", "Market Mood gauge", "A 0-100 reading of fear and greed in the market, from seven readings each judged against "
    "its own recent history.", "Mean of the available sub-scores (equal weights; at least 4 of 7). Zones: 0-25 Extreme Fear, "
    "25-50 Fear, 50-75 Greed, 75-100 Extreme Greed (a boundary belongs to the zone above)", "score", P4, None,
    "Our own model, not any platform's. A reading missing on a day is left out and the rest are re-weighted; the gauge says which.")
reg("mood_subscore", "Mood sub-score", "Where today's value of one reading sits within its own last 250 sessions.",
    "(count of the last 250 values below today's + half the count equal to it, today included) / 250 x 100; "
    "100 minus that for India VIX", "score", P4, None, "Needs a full 250-session window; until then the reading is left out.")
reg("mood_fii_futures_long", "FII net long % in index futures", "How much of foreign institutions' index-futures position is long.",
    "FII index futures long contracts / (long + short) x 100", "pct", P4, None, "NSE participant-wise open interest.")
reg("mood_vix", "India VIX", "The market's expected volatility over the next 30 days, from Nifty option prices.",
    "As published by NSE (inverted in the gauge: higher VIX = more fear)", "index", P4, None)
reg("mood_ema_spread", "Nifty 30/90-day EMA spread", "How far the short-term trend of the Nifty 50 is above or below its longer trend.",
    "(EMA30(close) / EMA90(close) - 1) x 100, EMA smoothing 2 / (n + 1)", "pct", P4, None)
reg("mood_breadth_50dma", "% of Nifty 500 above the 50-day average", "Share of Nifty 500 stocks closing above their own "
    "50-session simple average.", "count(close > SMA50) / count(stocks with 50 sessions) x 100", "pct", P4, None,
    "Uses today's Nifty 500 list for past dates (mild survivorship bias). Split/bonus adjusted closes.")
reg("mood_net_highs", "52-week highs minus lows", "Stocks making a new 52-week high minus those making a new 52-week low that day.",
    "count(high > highest high of the previous 251 sessions) - count(low < lowest low of the previous 251 sessions)", "count", P4,
    None, "NSE ordinary shares (EQ, BE, BZ) with at least 240 earlier sessions; adjusted prices.")
reg("mood_nifty_vs_gold", "Nifty vs gold, 20-session relative return", "Whether equities have beaten gold over the last month.",
    "compounded 20-session return of the Nifty 50 - the same for GOLDBEES, in percentage points", "pct", P4, None,
    "A daily move of 25% or more in either series is treated as a data break (GOLDBEES' 2019 unit split) and leaves that window out.")
reg("mood_pcr", "Nifty put-call ratio (open interest)", "Open interest in Nifty puts relative to Nifty calls, all expiries.",
    "sum of NIFTY put open interest / sum of NIFTY call open interest (F&O bhavcopy)", "x", P4, None,
    "Counted as greed when high: in India's writer-led options market, high put open interest mostly reflects put writing.")
reg("market_ad_ratio", "Advance/decline ratio", "Stocks that rose for every stock that fell.", "advances / declines "
    "(close vs the previous session's adjusted close)", "x", P4, None, "NSE ordinary shares (EQ, BE, BZ).")
reg("market_delivery_pct", "Market delivery %", "The share of the day's traded value that ended in delivery.",
    "sum(delivery quantity x close) / sum(traded quantity x close) x 100 over EQ-series shares", "pct", P4, None,
    "BE/BZ series are left out because their trades must be delivered.")
reg("fii_dii_net", "FII / DII net cash flow", "What foreign and domestic institutions bought minus what they sold in the cash market.",
    "buy value - sell value, Rs crore (NSE provisional report, NSE + BSE + MSEI)", "INR_CR", P4, None)
reg("mcap_buckets", "Large, mid and small caps", "SEBI's size classes.", "rank by market value: 1-100 large, 101-250 mid, "
    "251 and below small", "text", P4, None)
reg("tracker_correlation", "Tracker correlation", "How a stock's monthly returns have moved with a tracked series.",
    "Pearson correlation of month-end % changes (points for % series), last 36 months, at least 12", "x", P4, None,
    "Describes co-movement only; it is not presented as a cause.")


# --------------------------------------------------------------------------- backtests (Phase 3)
reg("bt_costs", "Transaction costs (delivery)", "What a round trip costs in India, all charges included.",
    "Brokerage (% capped per order) + STT 0.1% each side + stamp duty 0.015% on buys + NSE charge 0.00297% + SEBI fee "
    "Rs 10/crore + GST 18% on brokerage, exchange and SEBI fees + DP charge per sell + slippage on each fill",
    "INR", "backtest", False, notes="All rates are editable on the Backtests page.")
reg("bt_cagr", "CAGR", "The steady yearly growth rate that turns the starting capital into the ending value.",
    "(End value / start value)^(365.25 / days) - 1", "pct", "backtest", True)
reg("bt_max_dd", "Maximum drawdown", "The worst fall from a previous peak.",
    "min over t of (value_t / highest value up to t - 1)", "pct", "backtest", True)
reg("bt_sharpe", "Sharpe ratio", "Return earned per unit of total volatility, above the risk-free rate.",
    "mean(daily return - daily risk-free) / sd(daily return - daily risk-free) x sqrt(252)", "x", "backtest", True)
reg("bt_sortino", "Sortino ratio", "Like Sharpe, but only falls count as risk.",
    "mean(daily excess return) / sqrt(mean(min(0, daily excess return)^2)) x sqrt(252)", "x", "backtest", True)
reg("bt_turnover", "Turnover", "How many times a year the portfolio's value is traded.",
    "Value bought / average equity / years", "x", "backtest", None)
reg("bt_win_rate", "Win rate", "The share of trades that made money after costs.",
    "Trades with net return > 0 / all trades", "pct", "backtest", True)


# --------------------------------------------------------------------------- portfolio, tax and journal (Phase 5)
reg("pf_xirr", "XIRR", "The yearly return on your money, allowing for when each rupee went in and came out.",
    "Rate r with sum(flow / (1 + r)^(days since first flow / 365)) = 0; purchases (with charges) negative, sales "
    "(after charges), dividends and today's value positive", "pct", "portfolio", True,
    notes="Excel's XIRR convention. A holding whose purchase price is unknown is left out and named.")
reg("pf_twr", "Time-weighted CAGR", "How the portfolio's investments grew, ignoring when you added or took out money.",
    "Chain of daily (value + dividends - money added) / previous value; annualised as (product)^(365 / days) - 1, "
    "only for a year or more", "pct", "portfolio", True)
reg("pf_avg_cost", "Average cost", "What the shares you still hold cost you per share.",
    "Sum over open tax lots of (quantity x cost per share, charges included) / shares held; bonus shares cost nil",
    "INR", "portfolio", None)
reg("pf_unrealised", "Unrealised P&L", "Gain or loss on shares still held, at the latest close.",
    "Shares held x latest close (NAV for funds) - cost of the open lots", "INR", "portfolio", True)
reg("pf_realised", "Realised P&L", "Gain or loss on shares sold, after all charges.",
    "Sum over sales of (sale value - sale charges - cost of the lots sold, first in first out)", "INR", "portfolio", True)
reg("pf_dividend", "Dividends", "Dividends you recorded, or those implied by the exchange's records.",
    "Recorded amount; else shares held at the end of the day before the ex-date x dividend per share (gross)", "INR",
    "portfolio", True, notes="Estimates are marked: the amount credited is after TDS and may differ.")
reg("pf_contribution", "Contribution", "This holding's share of the portfolio's total profit.",
    "(Realised + unrealised + dividends of the holding) / the same for the whole portfolio x 100", "pct", "portfolio", None)
reg("pf_weight", "Weight", "This holding's share of the portfolio's value.", "Value / total value x 100", "pct", "portfolio", None)
reg("pf_benchmark", "Benchmark with the same money", "What the index would be worth if every purchase and sale had been made in it instead.",
    "Units += purchase amount / index close on that day (sales subtract); value = units x latest close", "INR", "portfolio", None,
    notes="Price index: its dividends are not included.")
reg("pf_pe", "Portfolio P/E", "The price you pay for each rupee of the holdings' earnings.",
    "Sum of holding values / sum of (holding value x TTM net profit / market cap)", "x", "portfolio", False,
    notes="Loss-makers count with their losses; not meaningful when combined earnings are negative.")
reg("pf_hhi", "Concentration (HHI)", "How concentrated the portfolio is: 1 means everything in one holding.",
    "Sum of squared weights (weights as fractions)", "x", "portfolio", False)
reg("pf_effective_n", "Effective number of holdings", "How many equal-sized holdings would be as diversified.",
    "1 / HHI", "x", "portfolio", True)
reg("pf_overlap", "Overlap", "How much of two portfolios is the same.", "Sum over common holdings of the smaller weight", "pct",
    "portfolio", None)
reg("pf_diversification", "Diversification score", "Our own 1-100 score of how spread out the portfolio is.",
    "100 x weighted average of: stocks = effective holdings / 20 (35%); sectors = effective sectors / 8 (30%); "
    "correlation = 1 - average pairwise correlation of daily returns / 0.6 (20%); size = effective size buckets / 2.5 (15%); "
    "each part capped at 1", "score", "portfolio", True, notes="A part that cannot be computed is left out and the weights rescale.")
reg("pf_size", "Size bucket", "Large, mid or small company by SEBI's rule.",
    "Rank by full market cap: 1-100 large, 101-250 mid, the rest small", "text", "portfolio", None)
reg("pf_style", "Style (value / blend / growth)", "Whether a company is priced and growing like a value or a growth stock.",
    "Growth score (average percentile of 3-year sales and profit growth) - value score (average percentile of earnings yield, "
    "book-to-price, sales-to-price); lowest third of its size group = value, highest = growth", "text", "portfolio", None)
reg("tax_stcg", "Short-term capital gain", "Gain on listed shares or equity funds held twelve months or less.",
    "Sale value - sale charges except STT - (purchase cost + purchase charges except STT), first in first out", "INR", "tax", None,
    notes="Same-day buys and sells are intraday (speculative business income) and shown apart.")
reg("tax_ltcg", "Long-term capital gain", "Gain on listed shares or equity funds held more than twelve months.",
    "As short-term, with the grandfathered cost for shares bought on or before 31 Jan 2018", "INR", "tax", None)
reg("tax_grandfather", "Grandfathered cost", "Cost used for shares bought on or before 31 Jan 2018 and sold long term.",
    "max(actual cost, min(highest price on 31 Jan 2018 x shares, sale value))", "INR", "tax", None)
reg("tax_setoff", "Set-off and exemption", "How a year's losses and the long-term exemption reduce the taxable gain.",
    "Losses net within their kind; short-term loss then against long-term gains; long-term loss only against long-term gains; "
    "then the yearly long-term exemption; all applied to the most highly taxed gains first", "INR", "tax", None,
    notes="Rates and the exemption are in Settings; check them against the latest Budget.")
reg("j_r_multiple", "R-multiple", "The result of a trade in units of the risk you planned to take.",
    "Long: (exit - entry) / (entry - stop); short: (entry - exit) / (stop - entry)", "x", "journal", True)
reg("j_win_rate", "Win rate", "The share of closed journal trades that made money.", "Trades with P&L > 0 / closed trades",
    "pct", "journal", True)
reg("j_avg_r", "Average R (expectancy)", "What an average trade earned, in units of risk.", "Mean R-multiple of closed trades with a stop",
    "x", "journal", True)
reg("j_profit_factor", "Profit factor", "Rupees won for each rupee lost.", "Sum of winning P&L / sum of losing P&L (absolute)",
    "x", "journal", True)
reg("mt_acceleration", "Earnings acceleration", "Whether year-on-year growth is speeding up quarter after quarter.",
    "Latest quarter's YoY growth - the previous quarter's YoY growth (percentage points); accelerating when each of the last "
    "three quarters grew faster than the one before and the latest is positive", "pct", "tracker", True)
reg("mt_institutional", "Institutional accumulation", "Whether funds and foreign investors raised their stake.",
    "Change in FII holding + change in DII holding over the latest quarter (percentage points)", "pct", "tracker", True)

def formula(id: str) -> Formula:
    return FORMULAS[id]


def as_dicts() -> list[dict]:
    return [f.__dict__ for f in FORMULAS.values()]


CATEGORY_TITLES = {
    "size": "Size", "valuation": "Valuation", "per_share": "Per share", "returns": "Return ratios",
    "margins": "Margins", "efficiency": "Efficiency", "leverage": "Leverage", "liquidity": "Liquidity",
    "cash": "Cash flow", "dupont": "DuPont analysis (5-stage)", "growth": "Growth and periods",
    "bank": "Banks and NBFCs", "technical": "Technicals", "ownership": "Ownership",
    "models": "Standard models", "scores": "Scorecard and forensics (Market Lens's own model)",
    "valuation_models": "Valuation Lab", "pead": "PEAD research (post-earnings drift)",
    "backtest": "Backtests", "pulse": "Market Pulse (Phase 4)", "portfolio": "Portfolio (Phase 5)",
    "tax": "Capital gains (India, Phase 5)", "journal": "Trade journal (Phase 5)", "tracker": "Master Tracker (Phase 5)",
}


def render_markdown() -> str:
    lines = [
        "# Formula catalogue", "",
        "Generated from `backend/marketlens/calc/catalogue.py` by `scripts/gen-formulas.sh`. Do not edit by hand.",
        "", "Conventions:", "",
        "- Monetary values are in INR crore unless stated. Missing inputs give \"—\", never 0.",
        "- TTM: P&L and cash-flow items are the sum of the last four quarters; balance-sheet items use the latest value.",
        "- Averages of opening and closing balances are used where a flow is compared with a balance.",
        "- Prices are adjusted for splits and bonuses; dividends are not reinvested (price return).",
        "",
    ]
    for cat, title in CATEGORY_TITLES.items():
        items = [f for f in FORMULAS.values() if f.category == cat]
        if not items:
            continue
        lines += [f"## {title}", "", "| Metric | Meaning | Formula | Unit |", "|---|---|---|---|"]
        for f in items:
            note = f" *{f.notes}*" if f.notes else ""
            lines.append(f"| **{f.name}** (`{f.id}`) | {f.meaning} | {f.formula}{note} | {f.unit} |")
        lines.append("")
    return "\n".join(lines)
