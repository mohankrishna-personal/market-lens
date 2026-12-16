"""Portfolio imports: broker tradebooks, a generic file with a corrected mapping, contract notes, CAS output, AMFI NAVs.

The broker files in fixtures/portfolio are made-up trades in each broker's published column layout (see its README).
Every import is run twice: the second run must add nothing.
"""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal as D

import pytest

SECURITIES = [
    ("INE002A01018", "RELIANCE", "500325", "Reliance Industries Ltd"),
    ("INE467B01029", "TCS", "532540", "Tata Consultancy Services Ltd"),
    ("INE040A01034", "HDFCBANK", "500180", "HDFC Bank Ltd"),
]


@pytest.fixture()
def world(fresh_db):
    from marketlens.db import duck
    from marketlens.services import portfolio

    duck.cursor().executemany("INSERT INTO securities (isin, nse_symbol, bse_code, name, instrument, status) VALUES (?, ?, ?, ?, 'equity', 'active')",
                              SECURITIES)
    return portfolio.create("Main")


def _preview(fixtures, name, **kw):
    from marketlens.ingest import portfolio_import as PI

    path = fixtures / "portfolio" / name
    return PI.preview(path.read_bytes(), name, **kw)


def test_zerodha_tradebook_twice(world, fixtures):
    from marketlens.db import sqlite
    from marketlens.ingest import portfolio_import as PI

    p = _preview(fixtures, "zerodha_tradebook_sample.csv")
    assert p["kind"] == "zerodha"
    assert p["mapping"]["date"] == "trade_date" and p["mapping"]["side"] == "trade_type" and p["mapping"]["trade_id"] == "trade_id"
    assert p["rows_total"] == 4 and p["by_kind"] == {"buy": 3, "sell": 1}
    reasons = sorted(r["reason"] for r in p["rejects"])
    assert any("futures or options" in r or "Segment" in r for r in reasons)
    assert any("not recognised" in r for r in reasons)
    first = PI.commit(p["token"], world["id"])
    assert (first["added"], first["duplicates"], first["rejected"]) == (4, 0, 2)
    again = PI.commit(_preview(fixtures, "zerodha_tradebook_sample.csv")["token"], world["id"])
    assert (again["added"], again["duplicates"]) == (0, 4)
    rows = sqlite.query("SELECT * FROM portfolio_txns WHERE portfolio_id = ? ORDER BY trade_date, id", (world["id"],))
    assert len(rows) == 4
    assert rows[0]["quantity"] == "10" and rows[0]["price"] == "2500" and rows[0]["source"] == "import:zerodha"
    assert sqlite.query("SELECT count(*) AS n FROM portfolio_import_rejects")[0]["n"] == 4      # kept for review, both runs


def test_upstox_symbol_and_bse_code(world, fixtures):
    p = _preview(fixtures, "upstox_tradebook_sample.csv")
    assert p["kind"] == "upstox" and p["rows_total"] == 2 and not p["rejects"]
    by = {r["isin"]: r for r in p["rows"]}
    assert by["INE002A01018"]["trade_date"] == "2024-01-15" and by["INE002A01018"]["kind"] == "buy"
    assert by["INE040A01034"]["kind"] == "sell" and by["INE040A01034"]["exchange"] == "BSE"     # BSE scrip code 500180


def test_generic_file_with_corrected_mapping(world, fixtures):
    from marketlens.ingest import portfolio_import as PI

    p = _preview(fixtures, "generic_trades_sample.csv")
    assert p["kind"] == "file" and p["header_row"] == 2
    assert p["mapping"] == {"date": "Txn Date", "name": "Stock", "side": "B/S", "quantity": "Qty", "price": "Rate", "brokerage": "Brokerage"}
    assert p["rows_total"] == 2 and len(p["rejects"]) == 1 and "not a date" in p["rejects"][0]["reason"]   # 31 Feb
    r = next(x for x in p["rows"] if x["isin"] == "INE002A01018")
    assert r["trade_date"] == "2024-04-03" and r["charges"] == "5"                                          # day first
    # Point "Stock" at the symbol instead: names are no longer symbols, so both rows are refused.
    q = PI.remap(p["token"], {**p["mapping"], "name": None, "symbol": "Stock"})
    assert q["rows_total"] == 0 and q["rejects_total"] == 3
    with pytest.raises(ValueError, match="quantity"):
        PI.remap(p["token"], {"date": "Txn Date", "name": "Stock"})


def test_groww_order_history_xlsx(world):
    import openpyxl

    from marketlens.ingest import portfolio_import as PI

    wb = openpyxl.Workbook()
    ws = wb.active
    for row in [["Order history"], ["Name", "Test user"], [],
                ["Stock name", "Symbol", "ISIN", "Type", "Quantity", "Value", "Exchange", "Exchange Order Id",
                 "Execution date and time", "Order status"],
                ["RELIANCE INDUSTRIES LTD", "RELIANCE", "INE002A01018", "BUY", 2, 5000, "NSE", "1300000001", "15-01-2024 10:15 AM", "Executed"],
                ["TATA CONSULTANCY SERV LT", "TCS", "INE467B01029", "SELL", 1, 4100.5, "NSE", "1300000002", "16-01-2024 02:05 PM", "Executed"],
                ["HDFC BANK LTD", "HDFCBANK", "INE040A01034", "BUY", 3, 4500, "NSE", "1300000003", "16-01-2024 02:06 PM", "Cancelled"]]:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    p = PI.preview(buf.getvalue(), "Order_History.xlsx")
    assert p["kind"] == "groww" and p["rows_total"] == 2
    rel = next(r for r in p["rows"] if r["isin"] == "INE002A01018")
    assert rel["price"] == "2500" and rel["trade_time"] == "10:15:00"          # price = value / quantity
    tcs = next(r for r in p["rows"] if r["isin"] == "INE467B01029")
    assert tcs["trade_time"] == "14:05:00" and tcs["kind"] == "sell"
    assert "not executed" in p["rejects"][0]["reason"]


CONTRACT_NOTE = [
    "CONTRACT NOTE CUM TAX INVOICE",
    "Trade Date: 15/01/2024",
    "Order No. Order Time Trade No. Trade Time Security/Contract Description Buy(B)/ Sell(S) Quantity Gross Rate/ Trade Price "
    "Per Unit (Rs) Brokerage per Unit (Rs) Net Rate per Unit (Rs) Net Total (Before Levies) (Rs)",
    "1100000011112222 10:15:22 55501001 10:15:23 RELIANCE INDUSTRIES LTD - INE002A01018 B 10 2500.0000 0.0000 2500.0000 (25000.00)",
    "1100000011113333 11:00:00 55502001 11:00:01 TATA CONSULTANCY SERV LT - INE467B01029 S 4 4000.0000 0.0000 4000.0000 16000.00",
    "Securities Transaction Tax (Rs.) 25.00 16.00 41.00",
    "Stamp Duty 3.75",
    "Exchange Transaction Charges 1.22",
    "SEBI Turnover Fees 0.04",
    "IGST 0.23",
]


def test_contract_note_levies_spread_by_value(world):
    from marketlens.ingest import portfolio_import as PI

    trades, rejects, levies = PI.contract_note_from_lines(CONTRACT_NOTE)
    assert not rejects and len(trades) == 2
    rel, tcs = trades
    assert (rel["kind"], rel["quantity"], rel["price"], rel["trade_date"]) == ("buy", "10", "2500", "2024-01-15")
    # STT 41.00 and other levies 5.24 (3.75 + 1.22 + 0.04 + 0.23) shared 25,000 : 16,000.
    assert rel["stt"] == "25.00" and tcs["stt"] == "16.00"
    assert rel["charges"] == "28.20" and tcs["charges"] == "18.04"
    assert D(rel["charges"]) + D(tcs["charges"]) == D("46.24")


def _pdf(lines: list[str]) -> bytes:
    """A minimal one-page PDF with one line of Helvetica text per line (built here; no real note is stored)."""
    esc = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in lines]
    stream = "BT /F1 7 Tf 20 800 Td 9 TL " + " ".join(f"({t}) Tj T*" for t in esc) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1200 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def test_contract_note_pdf_end_to_end(world):
    from marketlens.ingest import portfolio_import as PI

    p = PI.preview(_pdf(CONTRACT_NOTE), "note.pdf", kind="contract_note")
    assert p["kind"] == "contract_note" and p["rows_total"] == 2 and p["levies"]["stt"] == "41.00"
    res = PI.commit(p["token"], world["id"])
    assert res["added"] == 2
    again = PI.commit(PI.preview(_pdf(CONTRACT_NOTE), "note.pdf", kind="contract_note")["token"], world["id"])
    assert again["added"] == 0 and again["duplicates"] == 2


def test_cas_camskfin_mapping(world):
    from marketlens.ingest import portfolio_import as PI

    cas = {"file_type": "CAMS", "cas_type": "DETAILED", "statement_period": {"from": "01-Jan-2017", "to": "31-Dec-2019"},
           "folios": [{"folio": "123/45", "amc": "Axis", "schemes": [
               {"scheme": "Axis ELSS Tax Saver Fund - Direct Growth", "isin": "INF846K01EW2", "type": "EQUITY", "transactions": [
                   {"date": "2017-06-01", "type": "PURCHASE_SIP", "units": "100.000", "nav": "50.00", "amount": "5000.00", "description": "SIP"},
                   {"date": "2017-06-01", "type": "STAMP_DUTY_TAX", "units": None, "nav": None, "amount": "0.25", "description": "Stamp"},
                   {"date": "2019-03-01", "type": "REDEMPTION", "units": "-40.000", "nav": "80.00", "amount": "-3200.00", "description": "Red"},
                   {"date": "2019-03-01", "type": "STT_TAX", "units": None, "nav": None, "amount": "0.03", "description": "STT"},
                   {"date": "2019-04-01", "type": "DIVIDEND_PAYOUT", "units": None, "nav": None, "amount": "100.00", "description": "IDCW"},
                   {"date": "2019-05-01", "type": "MISC", "units": "1", "nav": None, "amount": None, "description": "Address change"}]},
               {"scheme": "Mystery Fund", "isin": None, "type": "DEBT", "transactions": []}]}]}
    trades, rejects, summary = PI.cas_to_trades(cas)
    assert summary["file_type"] == "CAMS"
    kinds = [(t["kind"], t["quantity"], t["price"], t["charges"], t["stt"], t["asset"]) for t in trades]
    assert kinds == [("buy", "100", "50", "0.25", "0", "equity_fund"), ("sell", "40", "80", "0.03", "0.03", "equity_fund"),
                     ("dividend", "1", "100.00", "0", "0", "equity_fund")]
    assert len(rejects) == 2 and {r["reason"][:10] for r in rejects} == {"'MISC' lin", "The scheme"}
    keys = {t["dedup_key"] for t in trades}
    assert keys == {t["dedup_key"] for t in PI.cas_to_trades(cas)[0]}          # same statement, same keys


def test_cas_demat_holdings_are_opening_balances(world):
    from marketlens.ingest import portfolio_import as PI

    cas = {"file_type": "NSDL", "statement_period": {"from": "01-Nov-2026", "to": "30-Nov-2026"},
           "accounts": [{"dp_id": "IN300", "client_id": "123", "equities": [
               {"isin": "INE002A01018", "name": "RELIANCE INDUSTRIES LTD", "num_shares": "20", "price": "1300", "value": "26000"}],
               "mutual_funds": [], "bonds": [{"isin": "INE123B07AB1", "name": "Some bond", "num_bonds": "1", "value": "1000"}]}]}
    trades, rejects, summary = PI.cas_to_trades(cas)
    assert [(t["kind"], t["isin"], t["quantity"], t["price"], t["trade_date"]) for t in trades] == \
        [("opening", "INE002A01018", "20", None, "2026-11-30")]
    assert "cost unknown" in summary["note"] and rejects[0]["reason"].startswith("Bonds")


def test_amfi_nav_files_both_layouts(fresh_db, fixtures):
    from marketlens.db import duck
    from marketlens.services import mf_nav

    old = mf_nav.parse_nav_text((fixtures / "amfi" / "nav_2018-01-31_sample.txt").read_text())
    new = mf_nav.parse_nav_text((fixtures / "amfi" / "navall_sample.txt").read_text())
    o = {r["isin"]: r for r in old}
    n = {r["isin"]: r for r in new}
    assert o["INF846K01EW2"]["nav"] == D("44.8938") and o["INF846K01EW2"]["date"] == date(2018, 1, 31)
    assert n["INF846K01EW2"]["nav"] == D("119.9049") and n["INF846K01EW2"]["date"] == date(2026, 12, 15)
    assert "INF209KA13Z9" in n and n["INF209KA13Z9"]["nav"] == n["INF209KA12Z1"]["nav"]    # reinvestment ISIN shares the NAV
    assert n["INF846K01EW2"]["category"] == "Equity Schemes - ELSS- Tax Saver Fund"
    assert mf_nav.is_equity_category(n["INF846K01EW2"]["category"]) is True
    assert mf_nav.is_equity_category(n["INF209KA12Z1"]["category"]) is False                       # banking & PSU debt
    assert mf_nav.is_equity_category(n["INF789F01XA0"]["category"], n["INF789F01XA0"]["scheme_name"]) is True  # Nifty 50 index
    assert mf_nav.is_equity_category("Other Scheme - Index Funds", "Some Nifty SDL Index Fund") is False
    assert mf_nav.is_equity_category("Overseas Fund of Funds - Fund of Funds investing overseas", "X") is False
    keep = {"INF846K01EW2"}
    assert mf_nav.store(new, keep) == {"inserted": 1, "revised": 0}
    assert mf_nav.store(new, keep) == {"inserted": 0, "revised": 0}
    changed = [dict(r, nav=D("120.0000")) for r in new if r["isin"] in keep]
    assert mf_nav.store(changed, keep) == {"inserted": 0, "revised": 1}
    assert duck.scalar("SELECT count(*) FROM market_revisions WHERE dataset = 'mf_nav'") == 1
    from marketlens.ingest.portfolio_import import asset_of

    assert asset_of("INF846K01EW2") == "equity_fund"          # classed by the stored AMFI category
    assert asset_of("INF209KA12Z1") == "other_fund"           # not stored: no category known


def test_parse_helpers():
    from marketlens.ingest import portfolio_import as PI

    assert PI.parse_date("2024-03-05") == date(2024, 3, 5)
    assert PI.parse_date("05/03/2024") == date(2024, 3, 5)
    assert PI.parse_date("05/03/2024", day_first=False) == date(2024, 5, 3)
    assert PI.parse_date("5-Mar-24") == date(2024, 3, 5)
    assert PI.parse_date("Mar 5, 2024") == date(2024, 3, 5)
    assert PI.parse_date(45356) == date(2024, 3, 5)                 # Excel serial
    assert PI.parse_date("31/02/2024") is None
    assert PI._day_first(["03/13/2024", "01/02/2024"]) is False
    assert PI.parse_side("B") == "buy" and PI.parse_side("SELL") == "sell" and PI.parse_side("Redemption") == "sell"
    assert PI.parse_side("", D(-5)) == "sell" and PI.parse_side("x") is None
    assert PI.parse_time("02:05 PM") == "14:05:00" and PI.parse_time("2024-01-15T10:15:23") == "10:15:23"
