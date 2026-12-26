# Formula catalogue

Generated from `backend/marketlens/calc/catalogue.py` by `scripts/gen-formulas.sh`. Do not edit by hand.

Conventions:

- Monetary values are in INR crore unless stated. Missing inputs give "—", never 0.
- TTM: P&L and cash-flow items are the sum of the last four quarters; balance-sheet items use the latest value.
- Averages of opening and closing balances are used where a flow is compared with a balance.
- Prices are adjusted for splits and bonuses; dividends are not reinvested (price return).

## Size

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Market cap** (`market_cap`) | What the whole company is worth at the latest share price. | Latest close x shares outstanding (as published by NSE; otherwise price x latest reported shares) | INR_CR |
| **Enterprise value** (`enterprise_value`) | The price of the whole business including its debt, net of its cash. | Market cap + borrowings + minority interest - cash and bank | INR_CR |

## Valuation

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **P/E** (`pe`) | How many rupees you pay for one rupee of yearly profit. | Market cap / net profit (TTM). Not shown when profit is zero or negative. | x |
| **P/B** (`pb`) | Price compared with the accounting net worth per share. | Market cap / shareholders' funds (latest) | x |
| **Price/Sales** (`ps`) | Price compared with yearly sales. | Market cap / sales (TTM) | x |
| **EV/EBITDA** (`ev_ebitda`) | Enterprise value compared with operating cash profit before interest, tax and depreciation. | Enterprise value / EBITDA (TTM). Not shown when EBITDA is zero or negative. | x |
| **EV/Sales** (`ev_sales`) | Enterprise value compared with yearly sales. | Enterprise value / sales (TTM) | x |
| **Price/CFO** (`p_cfo`) | Price compared with cash generated from operations. | Market cap / cash from operating activity (latest year) | x |
| **Price/FCF** (`p_fcf`) | Price compared with free cash flow. | Market cap / free cash flow (latest year). Not shown when free cash flow is zero or negative. | x |
| **PEG** (`peg`) | P/E relative to profit growth; below 1 means growth is cheap relative to price. | P/E / 3-year EPS CAGR in %. Not shown when growth is zero or negative. | x |
| **Earnings yield** (`earnings_yield`) | Operating profit you get per rupee of enterprise value. | EBIT (TTM) / enterprise value x 100 | pct |
| **Dividend yield** (`dividend_yield`) | Yearly dividend as a percentage of the share price. | Dividend per share (latest year) / price x 100 | pct |
| **P/E to own median** (`pe_vs_own`) | Today's P/E relative to what the company itself has usually traded at. | P/E (TTM) / median of the P/E at each of the last five financial year-ends (needs at least three) | x |

## Per share

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **EPS** (`eps`) | Profit earned for each share. | Net profit (TTM) / shares outstanding. Historical values are restated for later splits and bonuses. | INR |
| **Book value per share** (`bvps`) | Accounting net worth for each share. | Shareholders' funds / shares outstanding | INR |
| **Dividend per share** (`dps`) | Dividend paid for each share. | Dividend amount / shares outstanding | INR |
| **Sales per share** (`sales_per_share`) | Yearly sales for each share. | Sales (TTM) / shares outstanding | INR |

## Return ratios

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **ROE** (`roe`) | Profit earned on shareholders' money. | Net profit / average shareholders' funds x 100 (average of opening and closing) | pct |
| **ROCE** (`roce`) | Operating profit earned on all the long-term money in the business. | EBIT / average capital employed x 100, where capital employed = shareholders' funds + minority interest + borrowings | pct |
| **ROIC** (`roic`) | After-tax operating profit earned on capital actually invested in operations. | EBIT x (1 - tax rate) / average invested capital x 100, where invested capital = shareholders' funds + minority interest + borrowings - cash *Tax rate = tax / PBT, limited to 0-50%; 25% is assumed (and flagged) when it cannot be measured.* | pct |
| **ROA** (`roa`) | Profit earned on every rupee of assets. | Net profit / average total assets x 100 | pct |

## Margins

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **OPM** (`opm`) | Operating profit kept from each rupee of sales. | Operating profit / sales x 100 *Operating profit = sales - operating expenses, before other income, interest and depreciation.* | pct |
| **EBITDA margin** (`ebitda_margin`) | EBITDA as a share of sales. | EBITDA / sales x 100 *EBITDA = operating profit + other income (= PBT + interest + depreciation, before exceptional items).* | pct |
| **EBIT margin** (`ebit_margin`) | Profit before interest and tax as a share of sales. | EBIT / sales x 100 | pct |
| **Net profit margin** (`npm`) | Net profit kept from each rupee of sales. | Net profit / sales x 100 | pct |
| **Effective tax rate** (`tax_rate`) | Share of pre-tax profit paid as tax. | Tax / profit before tax x 100 | pct |
| **Net profit excl. exceptionals** (`pat_ex_exceptional`) | Net profit with one-off items removed. | Net profit - exceptional items x (1 - tax rate) | INR_CR |

## Efficiency

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Asset turnover** (`asset_turnover`) | Sales generated per rupee of assets. | Sales / average total assets | x |
| **Fixed asset turnover** (`fixed_asset_turnover`) | Sales generated per rupee of fixed assets. | Sales / average net block | x |
| **Debtor days** (`debtor_days`) | Days of sales waiting to be collected. | Receivables / sales x 365 | days |
| **Inventory days** (`inventory_days`) | Days of sales held as stock. | Inventory / sales x 365 *Sales is used as the base (cost of goods sold is not available for every source).* | days |
| **Creditor days** (`payable_days`) | Days of sales owed to suppliers. | Trade payables / sales x 365 | days |
| **Cash conversion cycle** (`cash_conversion_cycle`) | Days between paying suppliers and collecting from customers. | Debtor days + inventory days - creditor days | days |

## Leverage

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Debt to equity** (`debt_to_equity`) | Borrowed money for each rupee of shareholders' money. | Borrowings / shareholders' funds | x |
| **Net debt** (`net_debt`) | Borrowings left after using all cash. | Borrowings - cash and bank | INR_CR |
| **Net debt/EBITDA** (`net_debt_to_ebitda`) | Years of EBITDA needed to repay net debt. | (Borrowings - cash) / EBITDA (TTM) | x |
| **Interest coverage** (`interest_coverage`) | How many times operating profit covers the interest bill. | EBIT / interest | x |

## Liquidity

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Current ratio** (`current_ratio`) | Short-term assets for each rupee of short-term dues. | Current assets / current liabilities | x |
| **Quick ratio** (`quick_ratio`) | Like the current ratio, but ignoring stock that may be slow to sell. | (Current assets - inventory) / current liabilities | x |

## Cash flow

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Dividend payout** (`dividend_payout`) | Share of profit paid out as dividends. | Dividends / net profit x 100 | pct |
| **Free cash flow** (`fcf`) | Cash left after running the business and paying for capital expenditure. | Cash from operating activity - capital expenditure | INR_CR |
| **CFO/PAT** (`cfo_to_pat`) | How much of reported profit turned up as cash. | Cash from operating activity / net profit. Not shown when profit is zero or negative. | x |
| **CFO/EBITDA** (`cfo_to_ebitda`) | Operating cash flow relative to EBITDA. | Cash from operating activity / EBITDA | x |
| **FCF margin** (`fcf_margin`) | Free cash flow as a share of sales. | Free cash flow / sales x 100 | pct |

## DuPont analysis (5-stage)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Tax burden** (`dupont_tax_burden`) | Share of pre-tax profit kept after tax. | Net profit / profit before tax | x |
| **Interest burden** (`dupont_interest_burden`) | Share of operating profit left after interest. | Profit before tax / EBIT | x |
| **EBIT margin (DuPont)** (`dupont_ebit_margin`) | Operating profit per rupee of sales. | EBIT / sales | x |
| **Asset turnover (DuPont)** (`dupont_asset_turnover`) | Sales per rupee of assets. | Sales / average total assets | x |
| **Equity multiplier** (`dupont_leverage`) | Assets carried for each rupee of shareholders' money. | Average total assets / average shareholders' funds | x |
| **ROE (DuPont)** (`dupont_roe`) | ROE rebuilt from its five drivers. | Tax burden x interest burden x EBIT margin x asset turnover x equity multiplier x 100 | pct |

## Growth and periods

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **YoY growth** (`growth_yoy`) | Change compared with the same period a year earlier. | (This period - same period last year) / same period last year x 100. Not shown when the base is zero or negative. | pct |
| **QoQ growth** (`growth_qoq`) | Change compared with the previous quarter. | (This quarter - previous quarter) / previous quarter x 100. Not shown when the base is zero or negative. | pct |
| **CAGR** (`cagr`) | The steady yearly growth rate that links the start and end values. | (End / start)^(1 / years) - 1, x 100. Needs both values to be positive. | pct |
| **TTM** (`ttm`) | The latest twelve months. | P&L and cash-flow items: sum of the last four quarters. Balance-sheet items: latest reported value. | INR_CR |

## Banks and NBFCs

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Net interest margin** (`nim`) | Interest spread earned on the balance sheet. | Net interest income / average total assets x 100 *Average total assets stands in for average interest-earning assets, which filings do not always give.* | pct |
| **Cost to income** (`cost_to_income`) | Operating cost for each rupee of income. | Operating expenses / (net interest income + other income) x 100 | pct |
| **Credit cost** (`credit_cost`) | Provisions as a share of loans. | Provisions / average advances x 100 | pct |
| **P/ABV** (`p_abv`) | Price compared with book value after removing net bad loans. | Market cap / (shareholders' funds - net NPA) | x |
| **Gross NPA %** (`gnpa_pct`) | Bad loans as a share of all loans, before provisions. | As reported | pct |
| **Net NPA %** (`nnpa_pct`) | Bad loans as a share of all loans, after provisions. | As reported | pct |
| **CASA ratio** (`casa_pct`) | Share of deposits in low-cost current and savings accounts. | As reported | pct |
| **Capital adequacy** (`car_pct`) | Capital held against risk-weighted assets. | As reported | pct |
| **CET1 ratio** (`cet1_pct`) | A bank's core equity capital against its risk-weighted assets. | As reported | pct |

## Technicals

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Simple moving average** (`sma`) | Average closing price over the last N sessions. | Sum of last N closes / N | INR |
| **Exponential moving average** (`ema`) | Moving average that weights recent prices more. | EMA today = close x k + EMA yesterday x (1 - k), k = 2 / (N + 1); seeded with the first close | INR |
| **RSI (14)** (`rsi`) | Momentum gauge from 0 to 100; above 70 is often called overbought, below 30 oversold. | 100 - 100 / (1 + average gain / average loss), Wilder smoothing over 14 sessions; 100 when there are gains but no losses; not available when the price did not move at all (no gains and no losses) | score |
| **MACD (12, 26, 9)** (`macd`) | Trend gauge from the gap between a fast and a slow moving average. | MACD = EMA12 - EMA26; signal = EMA9 of MACD; histogram = MACD - signal | INR |
| **Bollinger Bands (20, 2)** (`bollinger`) | A band two standard deviations either side of the 20-day average. | SMA20 +/- 2 x standard deviation of the last 20 closes (population) | INR |
| **ATR (14)** (`atr`) | Average daily trading range, including gaps. | Wilder average over 14 sessions of max(high - low, |high - previous close|, |low - previous close|) | INR |
| **ADX (14)** (`adx`) | Strength of a trend regardless of direction; above 25 is usually called trending. | Wilder-smoothed average of DX = |+DI - -DI| / (+DI + -DI) x 100 | score |
| **Supertrend (10, 3)** (`supertrend`) | A trailing line that flips between support and resistance. | Bands = (high + low) / 2 +/- 3 x ATR10; the line follows the lower band in an uptrend and the upper band in a downtrend | INR |
| **VWAP (rolling 20)** (`vwap`) | Average price weighted by volume over the last 20 sessions. | Sum(typical price x volume) / sum(volume) over 20 sessions, typical price = (high + low + close) / 3 | INR |
| **Return** (`return_period`) | Price change over the period, adjusted for splits and bonuses. | Close today / close N sessions ago - 1, x 100 (1W = 5, 1M = 21, 3M = 63, 6M = 126, 1Y = 252 sessions) | pct |
| **Distance from 52-week high** (`dist_52w_high`) | How far the price sits below its highest close of the last year. | (Close / highest high of last 252 sessions - 1) x 100 | pct |
| **Relative strength rank** (`rs_rank`) | Where the stock's one-year price performance ranks in the market, 1 (weakest) to 99 (strongest). | Percentile rank across all stocks of 0.4 x 3M return + 0.2 x 6M return + 0.2 x 9M return + 0.2 x 12M return *Our own transparent formula; needs about a year of price history.* | score |
| **Beta vs Nifty 50** (`beta`) | How much the stock tends to move when the Nifty 50 moves 1%. | Covariance(stock daily returns, Nifty 50 daily returns) / variance(Nifty 50 daily returns), last 252 sessions | x |
| **Volatility (1Y)** (`volatility`) | How much the price swings, annualised. | Standard deviation of daily log returns over 252 sessions x sqrt(252) x 100 | pct |
| **Average traded value** (`avg_traded_value`) | Average rupee value traded per day. | Mean of daily turnover over the period | INR_CR |
| **Delivery %** (`delivery_pct`) | Share of traded shares that were actually delivered rather than squared off intraday. | Delivered quantity / traded quantity x 100 (as published by NSE); period values are the average of daily figures | pct |
| **Volume vs 20-day average** (`volume_ratio`) | Today's volume compared with its recent average. | Volume / average volume of the previous 20 sessions | x |
| **ATR %** (`atr_pct`) | The typical daily trading range as a percentage of the price. | ATR(14) / close x 100 | pct |
| **Distance from a moving average** (`dist_ma`) | How far the latest close sits above (+) or below (-) the average. | (Close / simple moving average of the last N closes - 1) x 100 | pct |
| **Distance from 52-week low** (`dist_52w_low`) | How far the price sits above its lowest low of the last year. | (Close / lowest low of last 252 sessions - 1) x 100 | pct |
| **Swing high and swing low** (`tech_swing`) | A local peak or trough in the price: the turning points that levels are built from. | Swing high: a session's high is above every high of the 5 sessions before it and not below any high of the 5 sessions after it; swing low: the same with lows, mirrored *A swing point is confirmed only 5 sessions later, so the latest 5 sessions never carry one. Flat prices have none.* | INR |
| **Support and resistance level** (`tech_level`) | A price the stock has turned at more than once. Below the latest close it is called support, above it resistance. | Average price of the swing highs and lows that lie within the tolerance of each other (at least 2 of them); touches = how many swing points form the level *Our own transparent rule. Swing points before a data break are not used. A description of where the price has turned, not a forecast.* | INR |
| **Level tolerance** (`tech_level_tolerance`) | How close two turning points must be to count as the same level; wider for more volatile stocks. | 0.5 x ATR % (ATR(14) / close x 100) of the latest session, applied as a percentage of the level's price | pct |
| **Distance to a level** (`tech_level_distance`) | How far a level is from the latest close. | (Level price / latest close - 1) x 100 | pct |
| **Opening gap** (`tech_gap`) | The stock opened above the whole of the previous session's range (gap-up) or below it (gap-down). | Gap-up: open > previous high; gap-down: open < previous low. Size = (open / previous close - 1) x 100; beyond the range = (open / previous high or low - 1) x 100 *Listed when the size is at least 1% (adjustable). The first session after a break in trading of more than 7 days is marked. A day that is a data break is not a gap.* | pct |
| **Gap filled** (`tech_gap_fill`) | Whether the price has since traded back through the gap. | Gap-up: the first session (the gap day included) whose low <= the previous session's high; gap-down: whose high >= the previous session's low. Until then the gap is open, from that high or low to the nearest price traded since | text |
| **Moving-average crossover** (`tech_ma_cross`) | One average (or the price) moved from one side of a slower average to the other. | Up: fast <= slow on the previous session and fast > slow on this one; down: the reverse. Pairs: SMA50 / SMA200 (golden cross up, death cross down), SMA20 / SMA50, and close / SMA200 *Simple moving averages of the adjusted close. An average whose window contains a data break is marked.* | text |
| **Return since the event** (`tech_return_since`) | Price change from the close on the day of the event to the latest close. | (Latest close / close on the event day - 1) x 100 *Price return; dividends are not included.* | pct |
| **Breakout and breakdown** (`tech_breakout`) | A close beyond the range of the previous N sessions. | Breakout: close > highest high of the previous N sessions; breakdown: close < lowest low of the previous N sessions (N = 20, 55 or 252). Only the first session of a run is listed. By = (close / that high or low - 1) x 100 *Needs N earlier sessions. A day that is a data break is not a breakout; a window that contains one is marked.* | pct |
| **Breakout held** (`tech_breakout_held`) | Whether the price was still beyond the broken level some sessions later. | Breakout: close 5 (or 10) sessions later > the level; breakdown: close 5 (or 10) sessions later < the level *Empty until that many sessions have passed.* | text |
| **Sector or industry index** (`group_index`) | One line for a whole group of companies, built from their own prices. | Each day's index return = average of the members' adjusted daily returns (equal weight, rebalanced daily), or their average weighted by value at the previous close (adjusted close x today's share count) for market-cap weight; compounded from 100 *Uses today's members throughout, so companies that failed or left are missing and past returns look better than they were. Dividends are not included. Needs at least 3 members with a price; days that are data breaks are left out.* | index |
| **Sector return** (`group_return`) | How much the total value of a sector's companies changed over the period. | (Sum of market caps today / sum of the same companies' values at the start of the period - 1) x 100, where a company's starting value = market cap today / (1 + its return) *The same as weighting each company's return by its value at the start. Uses today's companies and share counts; dividends are not included. Companies without a price at the start of the period, or with a demerger or similar unadjusted event during it, are left out.* | pct |
| **Stage** (`group_stage`) | Where a sector or industry stands in its cycle: 1 Basing, 2 Advancing, 3 Topping, 4 Declining. | Read at each week's last close. Slope = (150-session average / the same average 20 sessions earlier - 1) x 100. 2: index above the average and slope > +1%; 4: index below the average and slope < -1%; otherwise 3 if the last clear stage was 2, and 1 if it was 4 *Our own transparent version of the 30-week-average stage method; other tools use other rules and will differ. A description of the past, not a forecast. The current week can still change until its last session.* | text |
| **Higher volume** (`check_volume`) | Whether the stock has been trading more than it used to. | Average volume of the last 10 sessions / average volume of the 50 sessions before them; passes above 1 (adjustable) *Volume can rise on falling prices too: read it with the other checks.* | x |
| **Relative strength vs an index** (`check_strength`) | Whether the stock did better than the index. | (Close / close N sessions ago - index / index N sessions ago) x 100, N = 55, 123 or 252; passes above 0 *Not the same as RSI, or as the RS rank, which compares the stock with every other stock.* | pct |
| **Hot industry** (`check_industry`) | Whether the stock's industry is leading. | The industry's equal-weight index is in Stage 2 (advancing) and its 3-month return is above the Nifty 500's *Uses the narrower industry when it has at least 3 companies, otherwise the NSE sector. Only about 750 companies are classified.* | text |
| **Data break** (`tech_data_break`) | A price jump that comes from a corporate action the series is not adjusted for, not from trading. | The adjusted close moves 25% or more in one session within 3 days of a corporate action (other than a dividend or a general meeting) or an ISIN change *Typically a demerger or a rights issue. Such a day is never reported as a gap or a breakout.* | pct |

## Ownership

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Promoter holding** (`promoter_holding`) | Share of the company held by its promoters and promoter group. | Promoter and promoter-group shares / all shares x 100, as filed in the latest shareholding pattern | pct |
| **FII holding** (`fii_holding`) | Share held by foreign institutional (portfolio) investors. | Foreign institutional shares / all shares x 100, as filed | pct |
| **DII holding** (`dii_holding`) | Share held by domestic institutions: mutual funds, insurers, banks, pension funds. | Domestic institutional shares / all shares x 100, as filed | pct |
| **Public holding** (`public_holding`) | Share held by everyone other than the promoters. | Public shares / all shares x 100, as filed | pct |
| **Change in holding** (`holding_change`) | How a holder group's stake moved since the previous quarter. | Holding % this quarter - holding % previous quarter (percentage points) | pct |
| **Pledged percentage** (`pledged_pct`) | Share of the promoters' own holding that is pledged or otherwise encumbered. | Promoter shares pledged or encumbered / promoter shares x 100 *From the exchange's pledge disclosure, else the shareholding pattern. Shares pledged in the depository by other holders are not counted.* | pct |

## Standard models

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Piotroski F-score** (`piotroski`) | Nine pass/fail tests of profitability, balance-sheet strength and efficiency; 8 or 9 is strong. | One point each for: profit > 0; operating cash flow > 0; ROA up; cash flow > profit; borrowings/assets not up; current ratio up; no new shares; margin up; asset turnover up *ROA and turnover use opening assets. Gross margin is used when material costs are reported, else operating margin. Shown only when all nine tests can be evaluated. Not for financial companies.* | score |
| **Altman Z-score** (`altman_z`) | A bankruptcy-risk gauge: above 2.99 safe, 1.81 to 2.99 grey, below 1.81 distress. | 1.2 x working capital/assets + 1.4 x reserves/assets + 3.3 x EBIT/assets + 0.6 x market cap/total liabilities + 1.0 x sales/assets *The original 1968 model for listed manufacturers; reserves stand in for retained earnings. Not for financial companies.* | x |
| **Beneish M-score** (`beneish_m`) | A screen for possible earnings manipulation; above -1.78 deserves a closer look. | -4.84 + 0.920 DSRI + 0.528 GMI + 0.404 AQI + 0.892 SGI + 0.115 DEPI - 0.172 SGAI + 4.679 TATA - 0.327 LVGI *SGAI uses employee plus other expenses (selling and admin costs are not reported separately); LVGI uses total liabilities / assets. Not for financial companies.* | x |

## Scorecard and forensics (Market Lens's own model)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Scorecard pillar** (`scorecard_pillar`) | How the company ranks among its peers on one theme, from 0 (worst) to 10 (best). | Weighted average of the pillar's inputs' percentile ranks among peers / 10. Needs at least half of the inputs. *Peers: same industry and same type of business; the sector, then the whole market, when fewer than five peers have the figure. Weights are editable in Settings. Green from 7, amber from 4, red below.* | score |
| **Composite score** (`composite_score`) | One 0-100 number combining durability, valuation and momentum. | Weighted mean of durability (profitability, financial health, growth), valuation, and momentum (performance, entry point, relative strength rank); default weights 40 / 30 / 30 *A missing group is left out and the others re-weighted; at least two groups are needed.* | score |
| **RSI closeness to 60** (`rsi_fit`) | Scores an RSI near 60 (a steady uptrend that is not overheated) highest. | max(0, 100 - |RSI - 60| x 2.5) | score |
| **Forensics score** (`forensics_score`) | A 0-100 checklist score; each red flag that fires costs points. | 100 - sum of penalties (high 20, medium 10, low 5) over the checks that could be evaluated; needs at least four *Checks that cannot be run (data not loaded) are listed as unchecked and do not count for or against.* | score |

## Valuation Lab

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **DCF (free cash flow to the firm)** (`dcf_fcff`) | What the business's future cash flows are worth today, per share. | Sum of [EBIT x (1 - tax) + depreciation - capex - change in working capital] / (1 + WACC)^t, plus a terminal value = final cash flow x (1 + g) / (WACC - g); less net debt and minority interest; divided by shares *Not used for banks, NBFCs and insurers. An estimate from the stated assumptions, never a target price.* | INR |
| **DCF (free cash flow to equity)** (`dcf_fcfe`) | The value of cash flows left for shareholders after interest and reinvestment. | Sum of [(EBIT - interest) x (1 - tax) + depreciation - capex - change in working capital + new borrowing] / (1 + cost of equity)^t, plus terminal value; divided by shares | INR |
| **Reverse DCF** (`reverse_dcf`) | The sales growth the current share price already assumes. | The first-stage growth rate at which the DCF value per share equals today's price (found by bisection) | pct |
| **Margin of safety** (`margin_of_safety`) | How far the price sits below the estimated value. | (Estimated value - price) / estimated value x 100; negative when the price is above the estimate | pct |
| **Graham number** (`graham_number`) | Benjamin Graham's ceiling price for a defensive investor. | sqrt(22.5 x EPS x book value per share); needs both to be positive | INR |
| **EPS growth and exit multiple** (`eps_multiple`) | Grow earnings, apply an exit P/E, and discount back to today. | EPS x (1 + growth)^years x exit P/E / (1 + discount rate)^years | INR |
| **Book value model** (`book_value_model`) | Compound book value at the retained ROE, apply an exit P/B, add dividends. | Present value of dividends + book value after n years x exit P/B / (1 + discount rate)^n, book growing at ROE x (1 - payout) | INR |
| **Dividend discount model** (`ddm`) | The present value of all future dividends. | Gordon growth: next dividend / (cost of equity - growth); two-stage: high-growth dividends discounted, then Gordon growth | INR |
| **Residual income** (`residual_income`) | Book value plus the value of profits earned above the cost of equity (used for lenders). | Book value + sum of book x (ROE - cost of equity) / (1 + cost of equity)^t + terminal value | INR |
| **P/B justified by ROE** (`justified_pb`) | The price-to-book multiple a lender's ROE supports. | (ROE - growth) / (cost of equity - growth) | x |
| **Valuation band** (`valuation_band`) | Where today's multiple sits against its own history. | Average and +/-1 and +/-2 standard deviations of the month-end multiple, each month using only results filed by then | x |

## PEAD research (post-earnings drift)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Day 0** (`pead_day0`) | The first session in which a result could be traded. | Filed before 09:00 IST on a session day: that session. 09:00-15:29: that session (its open came before the news, so an open entry moves to Day +1). 15:30 or later, or on a weekend/holiday: the next session *Event time is the earliest of the results-filing listing and a matched results announcement.* | text |
| **SUE (standardised unexpected earnings)** (`pead_sue`) | How unusual this quarter's EPS change from a year ago is, compared with the company's own recent EPS changes. | (EPS this quarter - EPS same quarter last year) / standard deviation of the same YoY differences over the previous 8 quarters (at least 4) *EPS is basic EPS put on one share base for splits and bonuses known at the event. Negative, sign-changing and near-zero year-ago EPS are flagged, not hidden.* | x |
| **Revenue acceleration** (`pead_yoy_accel`) | Whether sales growth sped up or slowed this quarter. | Sales growth YoY this quarter - sales growth YoY last quarter (points) | pct |
| **Growth vs season** (`pead_qoq_vs_season`) | This quarter's QoQ growth against what the same quarter usually brings. | QoQ growth - median QoQ growth of the same fiscal quarter in up to 3 earlier years (points) | pct |
| **Margin change** (`pead_margin_bps`) | How much the EBITDA margin moved, in basis points. | (EBITDA / sales this quarter - EBITDA / sales a year earlier) x 10,000 *Lenders use pre-provision operating profit and have no margin.* | bps |
| **PAT growth excluding exceptional items** (`pead_pat_ex`) | Profit growth with one-off items taken out. | PAT - exceptional items x (1 - tax / PBT, kept within 0-50%) compared with the same quarter last year | pct |
| **Gap at Day 0 open** (`pead_gap`) | How far the stock opened from the last close before the result. | Day 0 open / Day -1 close - 1 (adjusted prices) *Not meaningful for results filed during market hours: that open came before the news.* | pct |
| **Day 0 volume ratio** (`pead_vol_ratio`) | Day 0 volume against its usual level. | Day 0 volume / average volume of the 20 sessions before Day 0 | x |
| **Delivery % spike** (`pead_deliv_spike`) | Whether more of the Day 0 volume was taken into delivery than usual. | Day 0 delivery % - average delivery % of the 20 sessions before Day 0 (points) | pct |
| **Close in day's range** (`pead_close_in_range`) | Where Day 0 closed between its low (0) and high (1). | (Close - low) / (high - low) on Day 0 | x |
| **Distance from 52-week high** (`pead_dist_high`) | How far below its one-year high the stock was before the result. | Day -1 close / highest high of the previous 250 sessions - 1 | pct |
| **Relative strength before the result** (`pead_rs_pre`) | The stock's 60-session return against the market's. | Stock return over the 60 sessions to Day -1 - Nifty 500 return over the same sessions (points) | pct |
| **Abnormal return (AR)** (`pead_ar`) | The part of a day's move not explained by the market. | Benchmark-adjusted: stock return - Nifty 500 (or sector index) return. Market model: stock return - (alpha + beta x Nifty 500 return), alpha and beta from OLS over Day -250 to Day -30 (at least 100 sessions) *A session the stock did not trade counts as zero; its move lands on the next traded session.* | pct |
| **Cumulative abnormal return (CAR)** (`pead_car`) | The abnormal return added up over a window of sessions. | Sum of AR over the window, e.g. Day +2 to +20; missing if the stock stopped trading inside the window | pct |
| **Average abnormal return (AAR) and CAR curve** (`pead_aar`) | The average path of many results. | AAR(t) = mean AR across events on day t; CAR(t) = mean of each event's cumulated AR; 95% band = CAR +/- 1.96 x sd / sqrt(n) across events *Events on the same day move together, so the band is optimistic.* | pct |
| **PEAD stage** (`pead_stage`) | Where the latest result sits in its drift. | Day-0 trigger: Day 0 or +1. Active drift: 2-60 sessions after, abnormal return since Day 0 has the surprise's sign and price within 15% of its 20-day average. Extended: same but more than 15% away. Base: otherwise | text |
| **PEAD Score** (`pead_score`) | A 0-100 blend of surprise, growth, quality, reaction, liquidity, strength and the stock's own drift history (Market Lens's own model; weights editable). | Weighted average of 0-100 components: percentiles of SUE, revenue acceleration, margin change, Day 0 abnormal return and volume ratio, traded value, relative strength and past +2..+20 drift, plus a quality score (small exceptional items; CFO / PAT). Missing components are left out and the rest re-weighted (needs half the weight) *Percentiles compare with every company's latest result in the last 130 sessions.* | score |

## Backtests

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Transaction costs (delivery)** (`bt_costs`) | What a round trip costs in India, all charges included. | Brokerage (% capped per order) + STT 0.1% each side + stamp duty 0.015% on buys + NSE charge 0.00297% + SEBI fee Rs 10/crore + GST 18% on brokerage, exchange and SEBI fees + DP charge per sell + slippage on each fill *All rates are editable on the Backtests page.* | INR |
| **CAGR** (`bt_cagr`) | The steady yearly growth rate that turns the starting capital into the ending value. | (End value / start value)^(365.25 / days) - 1 | pct |
| **Maximum drawdown** (`bt_max_dd`) | The worst fall from a previous peak. | min over t of (value_t / highest value up to t - 1) | pct |
| **Sharpe ratio** (`bt_sharpe`) | Return earned per unit of total volatility, above the risk-free rate. | mean(daily return - daily risk-free) / sd(daily return - daily risk-free) x sqrt(252) | x |
| **Sortino ratio** (`bt_sortino`) | Like Sharpe, but only falls count as risk. | mean(daily excess return) / sqrt(mean(min(0, daily excess return)^2)) x sqrt(252) | x |
| **Turnover** (`bt_turnover`) | How many times a year the portfolio's value is traded. | Value bought / average equity / years | x |
| **Win rate** (`bt_win_rate`) | The share of trades that made money after costs. | Trades with net return > 0 / all trades | pct |

## Market Pulse (Phase 4)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Market Mood gauge** (`mood_gauge`) | A 0-100 reading of fear and greed in the market, from seven readings each judged against its own recent history. | Mean of the available sub-scores (equal weights; at least 4 of 7). Zones: 0-25 Extreme Fear, 25-50 Fear, 50-75 Greed, 75-100 Extreme Greed (a boundary belongs to the zone above) *Our own model, not any platform's. A reading missing on a day is left out and the rest are re-weighted; the gauge says which.* | score |
| **Mood sub-score** (`mood_subscore`) | Where today's value of one reading sits within its own last 250 sessions. | (count of the last 250 values below today's + half the count equal to it, today included) / 250 x 100; 100 minus that for India VIX *Needs a full 250-session window; until then the reading is left out.* | score |
| **FII net long % in index futures** (`mood_fii_futures_long`) | How much of foreign institutions' index-futures position is long. | FII index futures long contracts / (long + short) x 100 *NSE participant-wise open interest.* | pct |
| **India VIX** (`mood_vix`) | The market's expected volatility over the next 30 days, from Nifty option prices. | As published by NSE (inverted in the gauge: higher VIX = more fear) | index |
| **Nifty 30/90-day EMA spread** (`mood_ema_spread`) | How far the short-term trend of the Nifty 50 is above or below its longer trend. | (EMA30(close) / EMA90(close) - 1) x 100, EMA smoothing 2 / (n + 1) | pct |
| **% of Nifty 500 above the 50-day average** (`mood_breadth_50dma`) | Share of Nifty 500 stocks closing above their own 50-session simple average. | count(close > SMA50) / count(stocks with 50 sessions) x 100 *Uses today's Nifty 500 list for past dates (mild survivorship bias). Split/bonus adjusted closes.* | pct |
| **52-week highs minus lows** (`mood_net_highs`) | Stocks making a new 52-week high minus those making a new 52-week low that day. | count(high > highest high of the previous 251 sessions) - count(low < lowest low of the previous 251 sessions) *NSE ordinary shares (EQ, BE, BZ) with at least 240 earlier sessions; adjusted prices.* | count |
| **Nifty vs gold, 20-session relative return** (`mood_nifty_vs_gold`) | Whether equities have beaten gold over the last month. | compounded 20-session return of the Nifty 50 - the same for GOLDBEES, in percentage points *A daily move of 25% or more in either series is treated as a data break (GOLDBEES' 2019 unit split) and leaves that window out.* | pct |
| **Nifty put-call ratio (open interest)** (`mood_pcr`) | Open interest in Nifty puts relative to Nifty calls, all expiries. | sum of NIFTY put open interest / sum of NIFTY call open interest (F&O bhavcopy) *Counted as greed when high: in India's writer-led options market, high put open interest mostly reflects put writing.* | x |
| **Advance/decline ratio** (`market_ad_ratio`) | Stocks that rose for every stock that fell. | advances / declines (close vs the previous session's adjusted close) *NSE ordinary shares (EQ, BE, BZ).* | x |
| **Market delivery %** (`market_delivery_pct`) | The share of the day's traded value that ended in delivery. | sum(delivery quantity x close) / sum(traded quantity x close) x 100 over EQ-series shares *BE/BZ series are left out because their trades must be delivered.* | pct |
| **FII / DII net cash flow** (`fii_dii_net`) | What foreign and domestic institutions bought minus what they sold in the cash market. | buy value - sell value, Rs crore (NSE provisional report, NSE + BSE + MSEI) | INR_CR |
| **Large, mid and small caps** (`mcap_buckets`) | SEBI's size classes. | rank by market value: 1-100 large, 101-250 mid, 251 and below small | text |
| **Tracker correlation** (`tracker_correlation`) | How a stock's monthly returns have moved with a tracked series. | Pearson correlation of month-end % changes (points for % series), last 36 months, at least 12 *Describes co-movement only; it is not presented as a cause.* | x |

## Portfolio (Phase 5)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **XIRR** (`pf_xirr`) | The yearly return on your money, allowing for when each rupee went in and came out. | Rate r with sum(flow / (1 + r)^(days since first flow / 365)) = 0; purchases (with charges) negative, sales (after charges), dividends and today's value positive *Excel's XIRR convention. A holding whose purchase price is unknown is left out and named.* | pct |
| **Time-weighted CAGR** (`pf_twr`) | How the portfolio's investments grew, ignoring when you added or took out money. | Chain of daily (value + dividends - money added) / previous value; annualised as (product)^(365 / days) - 1, only for a year or more | pct |
| **Average cost** (`pf_avg_cost`) | What the shares you still hold cost you per share. | Sum over open tax lots of (quantity x cost per share, charges included) / shares held; bonus shares cost nil | INR |
| **Unrealised P&L** (`pf_unrealised`) | Gain or loss on shares still held, at the latest close. | Shares held x latest close (NAV for funds) - cost of the open lots | INR |
| **Realised P&L** (`pf_realised`) | Gain or loss on shares sold, after all charges. | Sum over sales of (sale value - sale charges - cost of the lots sold, first in first out) | INR |
| **Dividends** (`pf_dividend`) | Dividends you recorded, or those implied by the exchange's records. | Recorded amount; else shares held at the end of the day before the ex-date x dividend per share (gross) *Estimates are marked: the amount credited is after TDS and may differ.* | INR |
| **Contribution** (`pf_contribution`) | This holding's share of the portfolio's total profit. | (Realised + unrealised + dividends of the holding) / the same for the whole portfolio x 100 | pct |
| **Weight** (`pf_weight`) | This holding's share of the portfolio's value. | Value / total value x 100 | pct |
| **Benchmark with the same money** (`pf_benchmark`) | What the index would be worth if every purchase and sale had been made in it instead. | Units += purchase amount / index close on that day (sales subtract); value = units x latest close *Price index: its dividends are not included.* | INR |
| **Portfolio P/E** (`pf_pe`) | The price you pay for each rupee of the holdings' earnings. | Sum of holding values / sum of (holding value x TTM net profit / market cap) *Loss-makers count with their losses; not meaningful when combined earnings are negative.* | x |
| **Concentration (HHI)** (`pf_hhi`) | How concentrated the portfolio is: 1 means everything in one holding. | Sum of squared weights (weights as fractions) | x |
| **Effective number of holdings** (`pf_effective_n`) | How many equal-sized holdings would be as diversified. | 1 / HHI | x |
| **Overlap** (`pf_overlap`) | How much of two portfolios is the same. | Sum over common holdings of the smaller weight | pct |
| **Diversification score** (`pf_diversification`) | Our own 1-100 score of how spread out the portfolio is. | 100 x weighted average of: stocks = effective holdings / 20 (35%); sectors = effective sectors / 8 (30%); correlation = 1 - average pairwise correlation of daily returns / 0.6 (20%); size = effective size buckets / 2.5 (15%); each part capped at 1 *A part that cannot be computed is left out and the weights rescale.* | score |
| **Size bucket** (`pf_size`) | Large, mid or small company by SEBI's rule. | Rank by full market cap: 1-100 large, 101-250 mid, the rest small | text |
| **Style (value / blend / growth)** (`pf_style`) | Whether a company is priced and growing like a value or a growth stock. | Growth score (average percentile of 3-year sales and profit growth) - value score (average percentile of earnings yield, book-to-price, sales-to-price); lowest third of its size group = value, highest = growth | text |

## Capital gains (India, Phase 5)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Short-term capital gain** (`tax_stcg`) | Gain on listed shares or equity funds held twelve months or less. | Sale value - sale charges except STT - (purchase cost + purchase charges except STT), first in first out *Same-day buys and sells are intraday (speculative business income) and shown apart.* | INR |
| **Long-term capital gain** (`tax_ltcg`) | Gain on listed shares or equity funds held more than twelve months. | As short-term, with the grandfathered cost for shares bought on or before 31 Jan 2018 | INR |
| **Grandfathered cost** (`tax_grandfather`) | Cost used for shares bought on or before 31 Jan 2018 and sold long term. | max(actual cost, min(highest price on 31 Jan 2018 x shares, sale value)) | INR |
| **Set-off and exemption** (`tax_setoff`) | How a year's losses and the long-term exemption reduce the taxable gain. | Losses net within their kind; short-term loss then against long-term gains; long-term loss only against long-term gains; then the yearly long-term exemption; all applied to the most highly taxed gains first *Rates and the exemption are in Settings; check them against the latest Budget.* | INR |

## Trade journal (Phase 5)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **R-multiple** (`j_r_multiple`) | The result of a trade in units of the risk you planned to take. | Long: (exit - entry) / (entry - stop); short: (entry - exit) / (stop - entry) | x |
| **Win rate** (`j_win_rate`) | The share of closed journal trades that made money. | Trades with P&L > 0 / closed trades | pct |
| **Average R (expectancy)** (`j_avg_r`) | What an average trade earned, in units of risk. | Mean R-multiple of closed trades with a stop | x |
| **Profit factor** (`j_profit_factor`) | Rupees won for each rupee lost. | Sum of winning P&L / sum of losing P&L (absolute) | x |

## Master Tracker (Phase 5)

| Metric | Meaning | Formula | Unit |
|---|---|---|---|
| **Earnings acceleration** (`mt_acceleration`) | Whether year-on-year growth is speeding up quarter after quarter. | Latest quarter's YoY growth - the previous quarter's YoY growth (percentage points); accelerating when each of the last three quarters grew faster than the one before and the latest is positive | pct |
| **Institutional accumulation** (`mt_institutional`) | Whether funds and foreign investors raised their stake. | Change in FII holding + change in DII holding over the latest quarter (percentage points) | pct |
