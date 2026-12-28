# Fixtures

Real files downloaded from the official exchange archives, kept unmodified so the ingestion
tests run against what the exchanges actually publish.

| File | Source |
|---|---|
| `nse/udiff_2026-12-09.zip`, `nse/udiff_2026-12-10.zip` | NSE CM-UDiFF bhavcopy (with ISIN) |
| `nse/full_2026-12-09.csv`, `nse/full_2026-12-10.csv` | NSE full bhavcopy with delivery |
| `nse/pr_2026-12-09.zip`, `nse/pr_2026-12-10.zip` | NSE daily bundle (market cap, corporate actions, board meetings) |
| `nse/indices_2026-12-09.csv`, `nse/indices_2026-12-10.csv` | NSE index closes |
| `nse/legacy_2015-01-01.zip` | NSE pre-2024 bhavcopy format |
| `nse/equity_list.csv`, `nse/indexlist_nifty_50.csv` | NSE equity list and Nifty 50 constituents |
| `bse/udiff_2026-12-10.csv` | BSE CM-UDiFF bhavcopy |

10 December 2026 is useful because two face-value splits went ex that day (KAPSTON, SPAL),
which changes their ISINs: the tests check that history is linked across the change.

`imports/` holds import samples. `demo/` is reserved for the clearly labelled demonstration
dataset; nothing in it is ever loaded into the real tables.

## Phase 2: real filings (downloaded 15 December 2026 from NSE)

`nse/xbrl/` holds XBRL instance files exactly as published on the NSE archive host:

| File | What it is |
|---|---|
| `INDAS_104634_...xml`, `INDAS_104633_...xml` | Reliance Industries, year to March 2024, consolidated and standalone (general Ind-AS format with balance sheet, cash flow and segments) |
| `INDAS_43586_..._WEB.xml` | Reliance, year to March 2019 (older taxonomy; references contexts it does not define) |
| `INTEGRATED_FILING_INDAS_1750537_...xml` | Reliance, quarter to September 2026 (the "integrated filing" format used from 2025; half-year balance sheet) |
| `BANKING_104623_...xml`, `BANKING_117524_...xml`, `BANKING_117525_...xml` | HDFC Bank: year to March 2024 standalone (with NPA and capital ratios), December 2024 quarter standalone and consolidated |
| `NBFC_INDAS_104721_...xml`, `NBFC_INDAS_118072_...xml` | Bajaj Finance: year to March 2024 and December 2024 quarter (NBFC format) |
| `SHP_1742991_...xml` | Reliance shareholding pattern, 30 September 2026 |
| `INTEGRATED_FILING_NBFC_INDAS_1697562_...xml`, `INTEGRATED_FILING_INDAS_1602469_...xml`, `INTEGRATED_FILING_INDAS_1662399_...xml` | Authum (June 2026), Tech Mahindra (December 2025) and Adani Ports (year to March 2026), consolidated: comprehensive income filed on the line for the owners' share of profit (decision 106) |
| `INDAS_106264_...xml` | Zydus Lifesciences, year to March 2024, consolidated: the owners' and the minority's lines are swapped (decision 106) |
| `INDAS_84207_...xml` | Asian Paints, year to March 2022, consolidated: the owners' share is right and the total profit is wrong (decision 106) |

`nse/filings/` holds JSON responses of the NSE filings feeds, unmodified except where the name says
`first80` / `first60` (the first records of a longer list): results listings (quarterly, annual,
integrated), the shareholding listing, a pledge disclosure, announcements, credit ratings, and one
pre-XBRL annual result from the results viewer (`detail_a2015.json`).

## Corporate actions: real cases for the price-adjustment rules (decision 59)

`nse/corporate_actions/` holds excerpts of real NSE data, copied unmodified from the files loaded on
16 December 2026:

| File | What it is |
|---|---|
| `nse_bc_rows.csv` | Rows of NSE's daily corporate-action file (`Bc*.csv` in the PR bundle), with the file's date in front: HAL's split listed for 29 then 28 Sep 2023, Britannia's and TVS Motor's bonus debentures / preference shares, Tide Water Oil's combined bonus + split next to the separate rows, Kritika Wires and Inox Wind ex-dates that moved, the HDFC Gold ETF split postponed from 2020 to 2021, City Union Bank's two bonus texts, Kaushalya Infrastructure's consolidation during a suspension, Asian Hotels (East)'s bonus on the day of a demerger |
| `nse_closes.csv` | Unadjusted NSE closes around those dates (from the bhavcopies) |
| `nse_mcap_face_values.csv` | Shriram Finance's face value from NSE's daily market-cap file, Dec 2024 to Jan 2025 (its 1:5 split never appears in the Bc file) |

## nse/market (Phase 4)

Real NSE responses saved on 15-16 Dec 2026 for the Market Pulse parsers: participant-wise open interest
(2026 and a 2023 file in the older header style), FII/DII cash, ASM and GSM lists, the large-deals snapshot,
the holiday calendar, IPO listings (the past-issues list cut to its first 60 entries), forward corporate
actions, one company's insider trades (RELIANCE) and SAST disclosures. The two F&O bhavcopies keep the real
header and only the real NIFTY and BANKNIFTY rows plus 40 RELIANCE rows (the full files are about 1 MB each);
no value was changed.

## Yahoo Finance samples (retrieved December 2026, cut down)

`yahoo/INDOMIM.json`, `yahoo/NFL.json`, `yahoo/ABREL.json`: Yahoo's own answers with only the statement lines the
tests use; the values are unchanged. Indo-MIM's yearly figures are a tenth of the real size at the source, NFL's yearly
sales leave out the fertiliser subsidy, and Aditya Birla Real Estate's fall in sales is genuine.
