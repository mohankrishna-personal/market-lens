"""Phase 6: document library and full-text search, and the AI assistant's guard rails.

The model is replaced by a scripted fake, so these tests check what OUR code does with whatever a
model says: a figure that is in no source is withheld, a claim with no source is set apart, a
quotation that is not on the page is dropped, a query the compiler rejects is never returned.
The PDFs are made here (made-up company text, labelled as such); nothing touches the network.
"""
from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd
import pytest

from marketlens.calc import tone as T
from marketlens.services import grounding as G

ISIN = "INE000A01011"


# ----------------------------------------------------------------------------- helpers

def make_pdf(pages: list[str]) -> bytes:
    """A small text PDF (Helvetica), one string per page, lines split on newlines."""
    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    add(b"<< /Type /Catalog /Pages 2 0 R >>")
    add(b"")                                                    # pages, filled below
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for text in pages:
        lines = []
        for ln in text.split("\n"):
            esc = ln.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            lines.append(f"({esc}) Tj T*")
        stream = ("BT /F1 10 Tf 12 TL 40 800 Td\n" + "\n".join(lines) + "\nET").encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R "
                        b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (content, font)))
    objs[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


TRANSCRIPT = [
    "Test Industries Limited\nQ2 FY27 Earnings Conference Call\nOctober 20, 2026\n"
    "MANAGEMENT: MR. ARUN MEHTA - CHIEF EXECUTIVE OFFICER - TEST INDUSTRIES LIMITED\n"
    "MS. KAVYA RAO - CHIEF FINANCIAL OFFICER - TEST INDUSTRIES LIMITED\n(Made-up text for automated tests)",
    "Moderator: Ladies and gentlemen, welcome to the Test Industries Limited Q2 FY27 earnings call.\n"
    "Arun Mehta: Thank you. Revenue for the quarter was Rs 1,250 crore, a growth of 18.4% over last year.\n"
    "EBITDA margin improved to 22.5% from 20.1%. Volumes grew 12% and we added 35 stores in the quarter.\n"
    "Arun Mehta: Demand in rural markets remained strong and we gained share in the premium segment.",
    "Kavya Rao: We expect capex of about Rs 400 crore next year for the new plant at Pune.\n"
    "We are confident of maintaining EBITDA margin above 22% for the full year.\n"
    "Moderator: The next question is from the line of Ravi Shah from Alpha Securities.\n"
    "Ravi Shah: What is the risk from raw material prices?\n"
    "Kavya Rao: Raw material prices are a concern and may put pressure on margins in the second half.",
]
REPORT = ["Test Industries Limited\nAnnual Report 2025-26\n(Made-up text for automated tests)",
          "Contingent liabilities: claims against the Company not acknowledged as debts were Rs 84 crore as at March 31, 2026.\n"
          "Related party transactions during the year were at arm's length."]


def seed_security(isin=ISIN, symbol="TEST", name="Test Industries Limited"):
    from marketlens.db import duck

    duck.cursor().execute("INSERT INTO securities (isin, nse_symbol, name, instrument, status) VALUES (?, ?, ?, 'equity', 'active')",
                          [isin, symbol, name])


class FakeLLM:
    """Returns scripted replies in order and records what it was asked."""
    name = "fake"
    location = "in a test"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def chat(self, system, user, schema=None, max_tokens=900, temperature=0.0):
        from marketlens.providers.llm import Reply

        self.calls.append({"system": system, "user": user, "schema": schema})
        reply = self.replies.pop(0) if self.replies else {}
        if callable(reply):
            reply = reply(user)
        return Reply(text=reply if isinstance(reply, str) else json.dumps(reply), model="fake-1", engine="fake", seconds=0.0)

    def status(self, start=False):
        return {"state": "ready", "ready": True}


@pytest.fixture()
def fake_llm():
    from marketlens.providers import llm

    def use(replies):
        fake = FakeLLM(replies)
        llm.set_engine(fake)
        return fake

    yield use
    llm.set_engine(None)


@pytest.fixture()
def library(fresh_db):
    from marketlens.services import documents as D

    seed_security()
    t = D.add(make_pdf(TRANSCRIPT), "TEST_Q2FY27_transcript.pdf")
    r = D.add(make_pdf(REPORT), "annual-report.pdf")
    return D, t, r


# ----------------------------------------------------------------------------- filing

def test_filing_is_recognised_and_explained(library):
    D, t, r = library
    assert t["doc_type"] == "concall_transcript" and t["isin"] == ISIN and t["period_label"] == "Q2 FY27"
    assert t["period_end"] == date(2026, 9, 30) and t["filed_by"] == "auto" and t["status"] == "ready" and t["pages"] == 3
    assert "Test Industries Limited" in t["filing_evidence"]["company"] and "transcript" in t["filing_evidence"]["type"]
    assert t["display_title"] == "Test Industries Limited: Concall transcript, Q2 FY27"
    assert r["doc_type"] == "annual_report" and r["period_end"] == date(2026, 3, 31) and r["period_label"] == "FY26"


@pytest.mark.parametrize("name, head, kind, expected", [
    ("x.pdf", "RIL Q1 FY2026 - 2027 Media & Analyst Call Transcript", "concall_transcript", (date(2026, 6, 30), "Q")),
    ("x.pdf", "Earnings call Q4FY26", "concall_transcript", (date(2026, 3, 31), "Q")),
    ("x.pdf", "results for the quarter and half year ended September 30, 2026", "results", (date(2026, 9, 30), "Q")),
    ("x.pdf", "for the year ended 31st March, 2025", "annual_report", (date(2025, 3, 31), "A")),
    ("AR_2023_2024.pdf", "Integrated Annual Report 2023-24", "annual_report", (date(2024, 3, 31), "A")),
    ("notes.pdf", "nothing that names a period", "other", (None, None)),
])
def test_period_guess(name, head, kind, expected):
    from marketlens.services.documents import guess_period

    assert guess_period(name, head, kind)[:2] == expected


def test_transcript_without_a_period_uses_the_publish_date_and_says_it_is_a_guess():
    from marketlens.services.documents import guess_period

    end, ptype, why = guess_period("call.pdf", "Earnings call transcript", "concall_transcript", datetime(2026, 10, 23, 22, 50))
    assert (end, ptype) == (date(2026, 9, 30), "Q") and "guess" in why


def test_the_same_file_twice_adds_nothing_and_user_edits_stick(library):
    D, t, _ = library
    again = D.add(make_pdf(TRANSCRIPT), "renamed.pdf")
    assert again["already"] is True and again["id"] == t["id"] and len(D.listing()["documents"]) == 2
    edited = D.update(t["id"], {"doc_type": "presentation", "period_end": "2026-06-30", "period_type": "Q"})
    assert edited["doc_type"] == "presentation" and edited["period_label"] == "Q1 FY27" and edited["filed_by"] == "user"
    with pytest.raises(D.DocumentError):
        D.update(t["id"], {"isin": "INE999999999"})


def test_bad_files_are_refused_or_labelled(fresh_db):
    from marketlens.services import documents as D

    with pytest.raises(D.DocumentError, match="not a PDF"):
        D.add(b"PK\x03\x04 this is a zip", "report.pdf")
    with pytest.raises(D.DocumentError, match="empty"):
        D.add(b"", "empty.pdf")
    scan = D.add(make_pdf(["", ""]), "scan.pdf")
    assert scan["status"] == "no_text" and "scan" in scan["note"] and scan["searchable"] is False
    assert D.search("anything")["hits"] == []                         # a scan is never guessed at


def test_passages_keep_numbers_whole_and_know_who_speaks(library):
    D, t, _ = library
    from marketlens.db import duck

    rows = duck.rows("SELECT page, text, speaker, role FROM document_chunks WHERE doc_id = ? ORDER BY page, seq", [t["id"]])
    assert any("Rs 1,250 crore" in r["text"] for r in rows)
    roles = {r["speaker"]: r["role"] for r in rows if r["speaker"]}
    assert roles.get("Arun Mehta") == "management" and roles.get("Kavya Rao") == "management"
    assert roles.get("Ravi Shah") == "analyst" and roles.get("Moderator") == "moderator"
    long_run = " ".join(f"item{i} 1,23,456.78" for i in range(400))
    for c in D.chunk_page(long_run):
        assert len(c["text"]) <= D.CHUNK_MAX and not c["text"].endswith(("1,", "1,23,", "1,23,456."))


# ----------------------------------------------------------------------------- search

@pytest.mark.parametrize("force_scan", [False, True])
def test_search_finds_the_page_and_highlights(library, force_scan, monkeypatch):
    D, t, r = library
    if force_scan:
        monkeypatch.setitem(D._fts_state, "loaded", False)
        monkeypatch.setitem(D._fts_state, "conn", __import__("marketlens.db.duck", fromlist=["x"]).connect())
    res = D.search("contingent liabilities")
    assert res["hits"] and res["hits"][0]["doc_id"] == r["id"] and res["hits"][0]["page"] == 2
    assert res["engine"]["kind"] == ("scan" if force_scan else res["engine"]["kind"])
    hit = res["hits"][0]
    marked = [hit["snippet"][a:b].lower() for a, b in hit["highlights"]]
    assert any(m.startswith("contingent") for m in marked) and any(m.startswith("liabilit") for m in marked)
    capex = D.search("capex plant", isin=ISIN, doc_type="concall_transcript")
    assert capex["hits"][0]["page"] == 3 and capex["hits"][0]["speaker"] == "Kavya Rao"
    assert D.search('"gained share in the premium segment"')["hits"][0]["page"] == 2
    assert D.search('"gained share in the luxury segment"')["hits"] == []
    assert D.search("capex", doc_id=r["id"])["hits"] == [] and D.search("   ")["hits"] == []


def test_delete_removes_file_text_and_hits(library):
    D, t, _ = library
    path, _doc = D.file_path(t["id"])
    assert path.exists() and D.page(t["id"], 2)["text"].startswith("Moderator")
    png = D.page_image(t["id"], 1)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 500
    assert D.delete(t["id"]) is True and not path.exists()
    assert D.search("capex plant")["hits"] == [] and D.get(t["id"]) is None


def test_annual_report_listing_parser(fixtures):
    from marketlens.providers.nse_filings import parse_annual_reports

    rows = parse_annual_reports(json.loads((fixtures / "nse" / "filings" / "annual_reports_reliance.json").read_text()))
    assert rows[0]["to_year"] == 2026 and rows[0]["period_end"] == date(2026, 3, 31) and rows[0]["url"].startswith("https://nsearchives.nseindia.")
    assert rows[0]["broadcast_at"] == datetime(2026, 5, 28, 13, 39, 47) and rows[0]["is_zip"] is False
    assert len({r["to_year"] for r in rows}) == len(rows) and any(r["is_zip"] for r in rows)
    assert parse_annual_reports({"data": [{"fromYr": "2025", "toYr": "2026", "fileName": "https://evil.example.com/a.pdf"}]}) == []


def test_only_real_transcripts_and_presentations_are_offered():
    from marketlens.services.document_sources import announcement_kind

    assert announcement_kind("concall", "Analysts/Institutional Investor Meet/Con. Call Updates", "X has informed the Exchange about Transcript") == "concall_transcript"
    assert announcement_kind("concall", "Analysts/Institutional Investor Meet/Con. Call Updates", "Schedule of earnings call on 17 Oct") is None
    assert announcement_kind("presentation", "Investor Presentation", "") == "presentation"
    assert announcement_kind("results", "Financial Results", "") is None


# ----------------------------------------------------------------------------- grounding: the rule itself

SOURCES = {"S1": "Revenue from operations of Rs.40,475 Crores, EBITDA 21,879 Crores. ARPU Rs.218.8, a 3.5% growth. Q2 FY2026 - 2027 results. 5G rollout.",
           "S2": "Year | Sales | OPM %\nFY25 | 9,80,136 | 16.88\nFY26 | 10,75,675 | 16.636"}


def check(text, cited, kind="fact", allow=""):
    return G.check_all([{"text": text, "sources": cited, "type": kind}], SOURCES, allow)[0]


def test_a_figure_in_the_cited_source_passes():
    c = check("Revenue was Rs 40,475 crore and ARPU Rs 218.8, up 3.5% [S1].", ["S1"])
    assert c.status == "ok" and c.sources == ["S1"]


def test_an_invented_figure_is_withheld():
    c = check("Revenue was Rs 41,000 crore.", ["S1"])
    assert c.status == "withheld" and c.missing == ["41,000"]
    assert check("OPM was 17.2% in FY26.", ["S2"]).status == "withheld"
    assert check("Net adds were 36 million on a base of 40,475.", ["S1"]).missing == ["36"]


def test_rounding_to_the_stated_precision_is_allowed_but_not_more():
    assert check("OPM was 16.6% in FY26.", ["S2"]).status == "ok"          # 16.636 -> 16.6
    assert check("OPM was 16.7% in FY26.", ["S2"]).status == "withheld"
    assert check("Sales were 10,75,675 in FY26.", ["S2"]).status == "ok"
    assert check("Sales were 1075675.00 in FY26.", ["S2"]).status == "ok"


def test_a_figure_from_an_uncited_source_gets_its_citation_added():
    c = check("OPM was 16.88% in FY25.", ["S1"])
    assert c.status == "ok" and c.added_sources == ["S2"] and "S2" in c.sources


def test_wrong_period_is_withheld_and_labels_are_not_numbers():
    assert check("Sales were 9,80,136 in FY24.", ["S2"]).missing == ["FY24"]
    assert check("The Q2 FY2026-27 results mention the 5G rollout.", ["S1"]).status == "ok"
    assert [n.raw for n in G.numbers("5G, Q2, FY27, S1, H1 and 9MFY26 are labels; 1.5x and 12% are not")] == ["1.5", "12"]


def test_claims_without_a_source_are_set_apart_and_weak_ones_flagged():
    assert check("The company is a market leader.", []).status == "unsourced"
    assert check("Management expects elephants to fly over Mumbai airports soon.", ["S1"]).status == "weak"
    assert check("Margins look stable.", ["S2"], "interpretation").status == "ok"


def test_numbers_i_typed_myself_are_not_inventions():
    assert check("No source shows ROCE above 25.", ["S2"], allow="which companies have ROCE above 25?").status == "ok"


def test_quotes_must_be_on_the_page():
    page = "So, We expect  capex of about Rs 39,000 Crores next year. Margins held."
    assert G.quote_found("we expect capex of about Rs 39,000 crores", page)
    assert G.quote_found("We expect capex ... Margins held", page)
    assert not G.quote_found("we expect capex to double next year", page)
    assert not G.quote_found("capex", page)                                   # too short to prove anything
    assert G.numbers_supported("capex of Rs 39,000 crore", page) == [] and G.numbers_supported("capex of Rs 45,000 crore", page) == ["45,000"]


# ----------------------------------------------------------------------------- tone

def test_tone_by_hand():
    text = ("Growth was strong and margins improved. " * 6) + ("Demand was weak. " * 3) + "We are not confident about exports. It may recover."
    t = T.tone_score(text)
    # positive: (growth, strong, improved) x 6 = 18; negative: weak x 3 + "not confident" = 4; (18 - 4) / 22
    assert (t["positive"], t["negative"], t["negated_positive"]) == (18, 4, 1)
    assert t["score"] == pytest.approx(14 / 22, abs=1e-3) and t["uncertain"] == 1
    assert T.tone_score("Revenue was Rs 100 crore.")["score"] is None and "too little" in T.tone_score("Fine.")["reason"]
    assert T.describe(0.64) == "clearly positive wording" and T.describe(None) == "not scored"


# ----------------------------------------------------------------------------- the assistant with a scripted model

def test_answer_keeps_grounded_statements_and_withholds_the_invented_one(library, fake_llm):
    from marketlens.services import assistant

    fake = fake_llm([lambda user: {
        "statements": [
            {"text": "Revenue for the quarter was Rs 1,250 crore, up 18.4%.", "sources": ["S1"], "type": "fact"},
            {"text": "EBITDA margin was 25.9%.", "sources": ["S1"], "type": "fact"},                     # not in any source
            {"text": "Net profit was Rs 310 crore.", "sources": [], "type": "fact"},                     # invented, uncited
            {"text": "The company is well run.", "sources": [], "type": "fact"},                         # no source at all
            {"text": "Pricing looks firm.", "sources": ["S1"], "type": "interpretation"}],
        "not_found": ["Net profit is not in the sources."]}])
    out = assistant.answer("What was revenue and EBITDA margin this quarter?", doc_id=library[1]["id"])
    assert out["kind"] == "answer" and out["sources"] and all(s["kind"] == "document" and s["page"] for s in out["sources"])
    texts = [s["text"] for s in out["statements"]]
    assert texts == ["Revenue for the quarter was Rs 1,250 crore, up 18.4%.", "Pricing looks firm."]
    assert [w["missing"] for w in out["withheld"]] == [["25.9"], ["310"]]
    assert [u["text"] for u in out["unsourced"]] == ["The company is well run."]
    assert out["not_found"] == ["Net profit is not in the sources."] and out["engine"]["model"] == "fake-1"
    shown = json.dumps([out["statements"], out["unsourced"], out["not_found"]])
    assert "25.9" not in shown and "310" not in shown                      # an invented figure never reaches the screen
    prompt = fake.calls[0]
    assert "[S1]" in prompt["user"] and "Never write a number" in prompt["system"] and prompt["schema"] is not None


def test_no_sources_means_no_model_call_and_an_honest_answer(fresh_db, fake_llm):
    from marketlens.services import assistant

    fake = fake_llm([])
    out = assistant.answer("What did management say about margins?")
    assert out["statements"] == [] and "No document" in out["not_found"][0] and fake.calls == []


def test_unreadable_model_output_shows_nothing(library, fake_llm):
    from marketlens.services import assistant

    fake_llm(["Sure! Revenue was Rs 9,999 crore."])
    out = assistant.answer("What was revenue?", doc_id=library[1]["id"])
    assert out["statements"] == [] and "could not be read" in out["notes"][0] and "9,999" not in json.dumps(out["statements"])


def test_company_names_are_matched_conservatively(library):
    from marketlens.services import assistant

    assert [c["symbol"] for c in assistant.find_companies("How did TEST do this quarter?")] == ["TEST"]
    assert [c["symbol"] for c in assistant.find_companies("What did Test Industries say about capex?")] == ["TEST"]
    assert assistant.find_companies("What is the outlook for industries in India?") == []
    assert assistant.classify("companies with ROCE above 20 and low debt", None, None, "auto") == "screen"
    assert assistant.classify("What did management say?", None, "abc", "auto") == "documents"


def test_plain_english_screen_is_compiled_checked_and_never_run(fresh_db, fake_llm, monkeypatch):
    from marketlens.screener import engine
    from marketlens.services import assistant, nl_screen

    monkeypatch.setattr(engine, "run", lambda *a, **k: pytest.fail("a translated query must not be run"))
    fake = fake_llm([{"query": "Return on capital > 20 AND Debt to equity < 0.5", "explanation": "x", "not_possible": []},
                     {"query": "ROCE > 20 AND Debt to equity < 0.5", "explanation": "High ROCE with low debt (0.5 is my assumption).",
                      "not_possible": ["management quality"]}])
    out = nl_screen.translate("companies with ROCE above 20 and low debt and good management")
    assert out["ok"] and out["query"] == "ROCE > 20 AND Debt to equity < 0.5" and out["attempts"] == 2
    assert out["assumptions"] == ["Debt to equity < 0.5"] and out["not_possible"] == ["management quality"]
    assert "rejected" in fake.calls[1]["user"] and set(out["fields_used"]) == {"roce", "debt_to_equity"}
    fake_llm([{"query": "ROCE > ROCE 3Years AND Free cash flow > 0", "explanation": "x", "not_possible": []}])
    assert nl_screen.translate("improving ROCE and positive free cash flow")["assumptions"] == []
    fake_llm([{"query": "DROP TABLE securities", "explanation": "", "not_possible": []}] * 3)
    bad = nl_screen.translate("delete everything")
    assert bad["ok"] is False and "query" not in bad
    fake_llm([{"query": "ROCE > 25", "explanation": "ROCE above 25%.", "not_possible": []}])
    via = assistant.answer("stocks with ROCE above 25")
    assert via["kind"] == "screen" and via["screen"]["query"] == "ROCE > 25" and "rows" not in via["screen"]


def test_concall_summary_keeps_only_items_whose_quote_and_figures_are_on_the_page(library, fake_llm):
    from marketlens.services import concall

    doc_id = library[1]["id"]
    fake_llm([{
        "metrics": [
            {"metric": "Revenue", "value": "Rs 1,250 crore", "period": "Q2 FY27", "page": 2, "quote": "Revenue for the quarter was Rs 1,250 crore"},
            {"metric": "Stores added", "value": "35 stores", "period": "the quarter", "page": 3, "quote": "we added 35 stores in the quarter"},   # wrong page: fixed
            {"metric": "Net profit", "value": "Rs 180 crore", "period": "Q2 FY27", "page": 2, "quote": "Revenue for the quarter was Rs 1,250 crore"},  # figure not on page
            {"metric": "ROCE", "value": "24%", "period": "Q2 FY27", "page": 2, "quote": "return on capital employed rose to 24% this quarter"}],        # quote invented
        "guidance": [{"topic": "capex", "statement": "Capex of about Rs 400 crore is expected next year for the Pune plant.", "page": 3,
                      "quote": "We expect capex of about Rs 400 crore next year"},
                     {"topic": "nonsense", "statement": "EBITDA margin should stay above 22% for the full year.", "page": 3,
                      "quote": "confident of maintaining EBITDA margin above 22% for the full year"}],
        "highlights": [{"text": "Rural demand stayed strong.", "page": 2, "quote": "Demand in rural markets remained strong"}],
        "risks": [{"text": "Raw material prices may pressure margins.", "page": 3, "quote": "Raw material prices are a concern and may put pressure on margins"}]}])
    seen = []
    view = concall.summarise(doc_id, lambda text, partial=None: seen.append(text))
    s = view["summary"]
    assert [(m["metric"], m["value"], m["page"]) for m in s["metrics"]] == [("Revenue", "Rs 1,250 crore", 2), ("Stores added", "35 stores", 2)]
    assert [g["topic"] for g in s["guidance"]] == ["capex", "other"] and s["guidance"][0]["page"] == 3
    assert s["dropped_count"] == 2 and {d["reason"] for d in s["dropped"]} == {
        "a figure (180) is not on the page it cites", "its quotation is not in the transcript"}
    assert "180" not in json.dumps([s["metrics"], s["guidance"]]) and len(s["highlights"]) == 1 and len(s["risks"]) == 1
    assert seen and "part 1 of 1" in seen[0]
    assert view["tone"]["scope"].startswith("the whole transcript") or view["tone"]["scope"].startswith("management")
    assert view["reported"] is None and view["previous_guidance"]["available"] is False      # no filed results seeded: says so, shows nothing
    assert concall.view(library[2]["id"])["can_summarise"] is False


def test_concall_reported_side_comes_from_filed_results(library, fake_llm):
    from marketlens.ingest import store
    from marketlens.services import concall

    rows = []
    for d, rev, pat in ((date(2025, 9, 30), 1056.0, 150.0), (date(2026, 6, 30), 1180.0, 170.0), (date(2026, 9, 30), 1250.0, 190.0)):
        for item, v in (("revenue", rev), ("total_expenses", rev * 0.775), ("pat", pat), ("pbt", pat / 0.75), ("tax", pat / 3)):
            rows.append({"isin": ISIN, "basis": "C", "period_type": "Q", "period_end": d, "line_item": item, "value": v, "unit": "INR_CR",
                         "months": 3, "source": "import:file", "source_ref": "test", "filed_at": None, "filed_at_basis": None, "status": "imported"})
    store.upsert_facts(pd.DataFrame(rows))
    rep = concall.reported(ISIN, date(2026, 9, 30))
    assert [c["period"] for c in rep["columns"]] == ["Q2 FY27", "Q1 FY27", "Q2 FY26"]
    sales = next(r for r in rep["rows"] if r["key"] == "revenue")
    assert sales["values"] == [1250.0, 1180.0, 1056.0] and sales["yoy_pct"] == pytest.approx(18.3712, abs=1e-3)
    assert rep["status"] == "imported" and rep["basis"] == "C"


# ----------------------------------------------------------------------------- API

def test_documents_and_ai_routes(fresh_db, fake_llm):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    seed_security()
    fake_llm([{"statements": [{"text": "Capex of about Rs 400 crore is expected next year.", "sources": ["S1"], "type": "fact"}], "not_found": []}])
    with TestClient(create_app("tok", schedule=False), base_url="http://127.0.0.1") as client:
        h = {"X-ML-Token": "tok"}
        assert client.get("/api/documents").status_code == 401
        up = client.post("/api/documents/upload", headers=h, files={"file": ("TEST_Q2FY27_transcript.pdf", make_pdf(TRANSCRIPT), "application/pdf")})
        assert up.status_code == 200 and up.json()["doc_type"] == "concall_transcript"
        doc_id = up.json()["id"]
        assert client.post("/api/documents/upload", headers=h, files={"file": ("x.pdf", b"not a pdf", "application/pdf")}).status_code == 400
        assert client.get("/api/documents", headers=h).json()["totals"]["documents"] == 1
        hits = client.get("/api/documents/search", headers=h, params={"q": "capex plant"}).json()["hits"]
        assert hits and hits[0]["page"] == 3
        assert client.get(f"/api/documents/{doc_id}/pages/3", headers=h).json()["pages"] == 3
        assert client.get(f"/api/documents/{doc_id}/pages/9", headers=h).status_code == 404
        assert client.get(f"/api/documents/{doc_id}/pages/1/image", headers=h).content[:4] == b"\x89PNG"
        assert client.get(f"/api/documents/{doc_id}/file", headers=h).content[:5] == b"%PDF-"
        assert client.patch(f"/api/documents/{doc_id}", headers=h, json={"title": "My note"}).json()["title"] == "My note"
        assert client.get(f"/api/company/{ISIN}/documents", headers=h).json()["library"][0]["id"] == doc_id
        job = client.post("/api/ai/ask", headers=h, json={"question": "What capex is planned?", "doc_id": doc_id}).json()
        for _ in range(100):
            state = client.get(f"/api/ai/jobs/{job['id']}", headers=h).json()
            if state["status"] != "running":
                break
            __import__("time").sleep(0.05)
        assert state["status"] == "done" and state["result"]["statements"][0]["sources"] == ["S1"]
        assert client.get("/api/ai/history", headers=h).json()["items"][0]["question"] == "What capex is planned?"
        assert client.get(f"/api/documents/{doc_id}/summary", headers=h).json()["summary"] is None
        assert client.delete(f"/api/documents/{doc_id}", headers=h).json() == {"deleted": True}
        assert client.get(f"/api/documents/{doc_id}", headers=h).status_code == 404


# ----------------------------------------------------------------------------- company notes (Phase 6: the Notes tab)

def test_company_notes_are_dated_reviewed_and_validated(fresh_db):
    from datetime import date, timedelta

    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    seed_security()
    past = (date.today() - timedelta(days=1)).isoformat()
    later = (date.today() + timedelta(days=30)).isoformat()
    with TestClient(create_app("tok", schedule=False), base_url="http://127.0.0.1") as client:
        h = {"X-ML-Token": "tok"}
        assert client.get("/api/company/TEST/notes").status_code == 401
        assert client.get("/api/company/NOPE/notes", headers=h).status_code == 404
        assert client.get("/api/company/TEST/notes", headers=h).json() == {"isin": ISIN, "notes": [], "due": 0}
        first = client.post("/api/company/TEST/notes", headers=h, json={"body": "  Thesis: capacity doubles by FY28.  ", "review_on": later}).json()
        assert first["notes"][0]["body"] == "Thesis: capacity doubles by FY28." and first["notes"][0]["due"] is False and first["due"] == 0
        nid = first["id"]
        assert client.post("/api/company/TEST/notes", headers=h, json={"body": "x", "review_on": "31/03/2027"}).status_code == 422
        assert client.post("/api/company/TEST/notes", headers=h, json={"body": "   "}).status_code == 422
        changed = client.put(f"/api/notes/{nid}", headers=h, json={"body": "Check the margin guidance.", "review_on": past}).json()
        assert changed["notes"][0]["due"] is True and changed["due"] == 1
        due = client.get("/api/notes/due", headers=h).json()["notes"]
        assert [(n["id"], n["symbol"]) for n in due] == [(nid, "TEST")]
        assert client.delete(f"/api/notes/{nid}", headers=h).json()["notes"] == []
        assert client.delete(f"/api/notes/{nid}", headers=h).status_code == 404


def test_pead_event_detail_carries_the_concall_tone_only_when_a_transcript_is_in_the_library(library):
    from datetime import date

    from marketlens.services import concall

    assert concall.tone_for_event(ISIN, date(2020, 3, 31)) is None
    doc = next(d for d in __import__("marketlens.services.documents", fromlist=["listing"]).listing()["documents"]
               if d["doc_type"] == "concall_transcript")
    tone = concall.tone_for_event(ISIN, date.fromisoformat(str(doc["period_end"])))
    assert tone is not None and tone["doc_id"] == doc["id"] and tone["formula_id"] == "concall_tone"


def test_a_summary_part_whose_reply_cannot_be_read_is_named_not_dropped_silently(library, fake_llm):
    from marketlens.services import concall

    doc_id = library[1]["id"]
    cut = '{"metrics": [{"metric": "Revenue", "value": "Rs 1,250 cr'                # cut short by the length limit
    fake = fake_llm([cut] * 5)
    s = concall.summarise(doc_id)["summary"]
    # Pages 1-3 fail, so page 1 and pages 2-3 are read apart; 2-3 fail again and are split; every page fails: each is named.
    assert s["unread_pages"] == ["1", "2", "3"] and s["metrics"] == [] and s["parts"] == 5 and len(fake.calls) == 5


def test_a_part_cut_short_is_read_again_in_halves(library, fake_llm):
    from marketlens.services import concall

    doc_id = library[1]["id"]
    good = {"metrics": [{"metric": "Revenue", "value": "Rs 1,250 crore", "period": "Q2 FY27", "page": 2,
                         "quote": "Revenue for the quarter was Rs 1,250 crore"}], "guidance": [], "highlights": [], "risks": []}
    fake = fake_llm(['{"metrics": [', {}, good])                                  # pages 1-3 cut short; then page 1; then pages 2-3
    s = concall.summarise(doc_id)["summary"]
    assert s["unread_pages"] == [] and [m["value"] for m in s["metrics"]] == ["Rs 1,250 crore"] and s["parts"] == 3
    assert "[page 1]" in fake.calls[1]["user"] and "[page 2]" not in fake.calls[1]["user"] and "[page 2]" in fake.calls[2]["user"]


def test_a_metric_without_a_figure_is_dropped(library, fake_llm):
    from marketlens.services import concall

    doc_id = library[1]["id"]
    fake_llm([{"metrics": [{"metric": "Order density", "value": "defined targets", "period": "this quarter", "page": 2,
                            "quote": "Revenue for the quarter was Rs 1,250 crore"}],
               "guidance": [], "highlights": [], "risks": []}])
    s = concall.summarise(doc_id)["summary"]
    assert s["metrics"] == [] and s["dropped"][0]["reason"] == "its value has no figure"
