# Portfolio import test files

**Made-up trades, for tests only. These are not anyone's real trades.**

Each file follows the column layout of a broker's published export so the importer can be tested:

| File | Layout |
|---|---|
| `zerodha_tradebook_sample.csv` | Zerodha Console tradebook (includes an F&O row and an unknown security, which must be refused) |
| `upstox_tradebook_sample.csv` | Upstox trade book (an NSE symbol and a BSE scrip code) |
| `generic_trades_sample.csv` | Any file with a header row (date, stock name, B/S, quantity, rate) |

The Groww order history (XLSX), the contract note (PDF) and the CAS (casparser output) used in the tests are built inside
`backend/tests/test_portfolio_import.py`, in the same spirit. The importer has not yet been run on a real file from each
broker; the import preview shows every row before anything is saved.

`../amfi/` holds trimmed copies of AMFI's real NAV files (public data, downloaded 16 Dec 2026).
