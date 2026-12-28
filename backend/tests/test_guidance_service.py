"""Concall guidance end to end on a small made-up company: who is quoted, what is kept, and how two calls are compared.
The transcripts are written for the test; the model is a script. No network."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from test_documents_ai import FakeLLM

ISIN = "INE0GUIDE001"
MGMT = "MANAGEMENT: DR. ASHA RAO - CHIEF EXECUTIVE OFFICER\nMR. VIKRAM SEN - CHIEF FINANCIAL OFFICER\nMODERATOR: MS. LEELA NAIR"


def pages(capex: str, plant: str) -> list[str]:
    return [
        f"Example Pharma Limited Earnings Conference Call\n{MGMT}",
        "Moderator: The first question is from the line of Rohan Mehta from Alpha Capital.\n"
        "Rohan Mehta: What is the capex outlook? In the AGM you spoke about INR9,000 crores for FY27.\n"
        f"Vikram Sen: {capex}\n"
        "Rohan Mehta: And I expect margins of 45% for FY27, is that fair to say for this year.\n"
        "Asha Rao: Total revenues were INR2,206 crores. We are comfortable in maintaining over 60% gross margin.\n"
        "Moderator: The next question is from the line of Rohan Mehta from Alpha Capital.",
        f"Asha Rao: {plant}\nPriya Das: We will reach INR50,000 crores in FY27.\nPriya Das: That will be 80% growth in FY27.\n"
        "Rohan Mehta: Thank you.",
    ]


@pytest.fixture()
def library(fresh_db):
    from marketlens.db import duck
    from marketlens.services import documents

    cur = duck.cursor()
    cur.execute("INSERT INTO securities (isin, nse_symbol, name, instrument) VALUES (?, 'EXPHARMA', 'Example Pharma Limited', 'equity')", [ISIN])
    ids = []
    for n, (end, filed, text) in enumerate([
        (date(2026, 6, 30), datetime(2026, 7, 28), pages("We expect to spend around INR1,000 crores in FY27.", "The Vizag plant will be operational by end of 2026.")),
        (date(2026, 9, 30), datetime(2026, 10, 30), pages("We now expect to spend around INR1,500 crores in FY27. So we are increasing our capex.", "The Vizag plant will be operational by mid-2027.")),
    ]):
        doc = f"doc{n}"
        cur.execute("INSERT INTO documents (id, sha256, filename, stored_name, bytes, isin, doc_type, period_end, period_type, title, pages, status, "
                    "source, published_at, added_at) VALUES (?, ?, 'a.pdf', 'a.pdf', 1, ?, 'concall_transcript', ?, 'Q', 't', 3, 'ready', 'test', ?, ?)",
                    [doc, doc, ISIN, end, filed, filed])
        documents._store_text(cur, doc, text, "concall_transcript")
        ids.append(doc)
    return ids


def label(user: str) -> dict:
    """What a model would answer for the sentences in this request, with two mistakes for the checks to catch."""
    items = []
    for block in user.split("id ")[1:]:
        number, sentence = int(block.split("\n", 1)[0]), block.split("Sentence: ")[1].split("\n")[0]
        row = {"id": number, "guidance": True, "about": "company", "period": "", "value": "", "measure": "other"}
        if "crores in FY27" in sentence:
            row |= {"measure": "capex", "value": sentence.split("spend ")[1].split(" in FY27")[0], "period": "FY27"}
        elif "gross margin" in sentence:
            items.append({**row, "measure": "gross_margin", "value": "over 65%"})                 # not what was said
            row |= {"measure": "gross_margin", "value": "over 60%"}
        elif "Vizag" in sentence:
            row |= {"measure": "start_date", "about": "Vizag plant", "value": sentence.split("operational ")[1].rstrip(".")}
        items.append(row)
    return {"items": items}


def test_only_named_management_is_read(library):
    from marketlens.services import guidance

    found = guidance.candidates("doc1")
    said = " ".join(c["sentence"] for c in found)
    assert "INR1,500 crores in FY27" in said and "over 60% gross margin" in said and "mid-2027" in said
    assert "9,000" not in said and "45%" not in said                 # the analyst's figures
    assert "50,000" not in said and "80%" not in said                # a speaker the cover page does not name
    assert "2,206" not in said                                       # a result, not guidance
    capex = next(c for c in found if "1,500" in c["sentence"])
    assert capex["page"] == 2 and capex["speaker"] == "Vikram Sen" and "capex outlook" in capex["question"]


def test_labels_are_checked_and_quarters_compared(library):
    from marketlens.providers import llm
    from marketlens.services import guidance

    llm.set_engine(FakeLLM([label] * 4))
    try:
        for d in library:
            out = guidance.extract(d)
            wrong = [i for i in out["items"] if i["measure"] == "gross_margin"]
            assert [i["value"] for i in wrong] == ["", "over 60%"]          # the 65% nobody said is gone; the quotation stays
    finally:
        llm.set_engine(None)
    t = guidance.table(ISIN)
    assert [c["period"] for c in t["columns"]] == ["Q1 FY27", "Q2 FY27"] and t["pending"] == 0
    rows = {(r["measure"], r["about"]): r["cells"] for r in t["rows"]}
    capex = rows[("capex", "Company")]
    assert capex[0]["change"] is None and (capex[1]["change"], capex[1]["against"], capex[1]["from"], capex[1]["to"]) == (
        "raised", "Q1 FY27", "around INR1,000 crores", "around INR1,500 crores")
    assert rows[("gross_margin", "Company")][1]["change"] == "maintained"
    assert rows[("start_date", "Vizag plant")][1]["change"] == "later"
    assert guidance.companies()[0]["symbol"] == "EXPHARMA" and guidance.companies()[0]["quarters"] == 2


def test_a_transcript_not_read_yet_is_pending_not_empty(library):
    from marketlens.services import documents, guidance

    t = guidance.table(ISIN)
    assert t["pending"] == 2 and t["rows"] == [] and t["columns"][0]["found"] is None
    assert documents.listing(ISIN)["documents"][0]["summaries"] == 0


def test_older_rules_are_read_again(library):
    from marketlens.db import duck
    from marketlens.services import guidance

    duck.cursor().execute("INSERT INTO document_summaries VALUES ('doc1', 'guidance', now(), 'x', 'y', ?)", [json.dumps({"version": 0})])
    assert guidance.stored("doc1") is None
    assert documents_summary_flag() == 0


def documents_summary_flag() -> int:
    """A guidance reading is not a call summary: the library must not say the call was summarised."""
    from marketlens.services import documents

    return max(d["summaries"] for d in documents.listing(ISIN)["documents"])


def test_routes(library):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app

    h = {"X-ML-Token": "t"}
    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as client:
        assert client.get("/api/guidance", headers=h).json() == {"companies": []}
        r = client.get("/api/guidance/EXPHARMA", headers=h)
        assert r.status_code == 200 and r.json()["pending"] == 2 and r.json()["job"] is None
        assert client.get("/api/guidance/NOSUCH", headers=h).status_code == 404
        assert client.get("/api/guidance/EXPHARMA").status_code == 401


def test_guidance_repeated_from_an_earlier_call_still_counts_and_a_plant_gets_its_date():
    from marketlens.services import guidance

    said = [{"id": 1, "page": 6, "speaker": "A", "question": "", "before": "See, we changed our guidance.", "after": "We may do more than that.",
             "sentence": "Last quarter, we said INR3,000 crores for FY '27 and '28 capex."},
            {"id": 2, "page": 4, "speaker": "A", "question": "", "before": "", "after": "",
             "sentence": "The Vizag plant, a little over 400 kiloliters, is expected to be operational towards the end of this year."},
            {"id": 3, "page": 5, "speaker": "A", "question": "", "before": "", "after": "", "sentence": "We will invest INR500 crores someday."}]
    labels = [{"id": 1, "guidance": False, "measure": "capex", "about": "company", "value": "INR3,000 crores", "period": "FY '27 and '28"},
              {"id": 2, "guidance": True, "measure": "capacity", "about": "Vizag", "value": "over 400 kiloliters", "period": "end of this year"},
              {"id": 3, "guidance": False, "measure": "capex", "about": "company", "value": "INR500 crores", "period": ""}]
    out = guidance.judge(said, labels, date(2026, 7, 30))
    got = {(i["measure"], i["period"], tuple(i["window"] or ())) for i in out["items"]}
    assert got == {("capex", "FY27-FY28", ()), ("capacity", None, ()), ("start_date", None, ("2026-10-01", "2027-03-28"))}
    assert out["items"][0]["after"] == "We may do more than that." and out["unread"] == 0


def test_finished_years_mere_possibilities_and_unmentioned_businesses_are_caught():
    from marketlens.services import guidance

    def one(sentence, **raw):
        c = {"id": 1, "page": 1, "speaker": "A", "question": "", "before": "", "after": "", "sentence": sentence}
        return guidance.check({"id": 1, "guidance": True, "about": "company", "value": "", "period": "", **raw}, c, date(2026, 5, 5))

    assert "already over" in one("We expect growth of 20% in FY '26.", measure="revenue_growth", value="20%", period="FY '26")[1]
    assert "possibility" in one("One program may give $50 million of revenue.", measure="revenue", value="$50 million")[1]
    item, _ = one("By end of this year, another 400,000 liters will come.", measure="capacity", value="400,000 liters", about="CDMO")
    assert item["about"] == "not named" and item["figure"]["low"] == 400
    yearly, _ = one("So around INR1,500 crores per year capital expenditure based on the current understanding.", measure="capex", value="INR1,500 crores",
                    period="last 6 years")
    assert yearly["figure"]["low"] == 1500 and yearly["period_said"] == ""
    slow, _ = one("Any major investment in new areas, it will take 4, 5 years.", measure="capex", value="4, 5 years")
    assert slow is None                                              # neither an amount nor a direction
    up, _ = one("Capex will go up over the next 4, 5 years.", measure="capex", value="4, 5 years")
    assert up["value"] == "" and up["figure"] is None
    assert one("And we expect this current capacity to manufacture 2 products.", measure="capacity", value="2 products")[0] is None
    that, _ = one("That INR200 crores, we are very confident that we'll generate revenue.", measure="revenue", value="INR200 crores")
    assert that["about"] == "not named"


def test_the_model_is_overruled_only_when_code_can_be_sure():
    from marketlens.services import guidance

    def one(sentence, question="", **raw):
        c = {"id": 1, "page": 1, "speaker": "A", "question": question, "before": "", "after": "", "sentence": sentence}
        return guidance.check({"id": 1, "guidance": False, "about": "company", "value": "", "period": "", **raw}, c, date(2026, 7, 30))[0]

    capex = one("Last quarter, we said INR3,000 crores for FY '27 and '28.", "The capex that you have guided. And for the second year, any revision?",
                measure="revenue", value="INR3,000 crores", period="FY '27 and '28")
    assert (capex["measure"], capex["period"]) == ("capex", "FY27-FY28")
    assert one("Effective tax rate will be around 25% to 26%.", measure="tax_rate", value="around 25% to 26%", period="") is None      # no year given
    assert one("EBITDA reported INR523 crores.", measure="ebitda_margin", value="INR523 crores", period="FY27") is None


def test_unnamed_plants_are_listed_but_never_lined_up(library):
    from marketlens.db import duck
    from marketlens.services import guidance

    for doc, words in (("doc0", "New capacity will come online by end of 2026."), ("doc1", "The facility will be ready by mid-2027.")):
        c = {"id": 1, "page": 1, "speaker": "A", "question": "", "before": "", "after": "", "sentence": words}
        raw = {"id": 1, "guidance": True, "measure": "start_date", "about": "facility", "value": words.split("by ")[1].rstrip("."), "period": ""}
        body = {"version": guidance.VERSION, "sentences": [c], "labels": [raw], "seconds": 1, "call_date": "2026-10-30"}
        duck.cursor().execute("INSERT INTO document_summaries VALUES (?, 'guidance', now(), 'x', 'y', ?)", [doc, json.dumps(body)])
    row = guidance.table(ISIN)["rows"][0]
    assert row["about"] == "Not named" and row["comparable"] is False and [c["change"] for c in row["cells"]] == [None, None]


def test_non_arv_is_not_arv_and_a_repeated_amount_keeps_its_business():
    from marketlens.services import guidance

    assert not guidance._alike(guidance._subject("non-ARV formulations", ""), guidance._subject("ARV", ""))
    assert guidance._alike(guidance._subject("Vizag fermentation facility", ""), guidance._subject("commercial fermentation", ""))
    said = [{"id": n, "page": n, "speaker": "A", "question": "", "before": "", "after": "", "sentence": t} for n, t in enumerate(
        ("We expect to invest INR250 crores in the gene therapy facility.", "As I mentioned, next three years will be about INR250 crores of capex."), 1)]
    labels = [{"id": 1, "guidance": True, "measure": "capex", "about": "gene therapy", "value": "INR250 crores", "period": ""},
              {"id": 2, "guidance": True, "measure": "capex", "about": "company", "value": "INR250 crores", "period": ""}]
    assert [i["about"] for i in guidance.judge(said, labels, date(2026, 7, 30))["items"]] == ["gene therapy", "gene therapy"]


def test_a_stated_change_is_used_only_when_the_figures_cannot_tell(library):
    from marketlens.db import duck
    from marketlens.services import guidance

    assert [(x["measure"], x["change"], x["page"]) for x in guidance.said_changes("doc1")] == [("capex", "raised", 2)]
    for doc, value, year in (("doc0", "INR1,000 crores", "FY27"), ("doc1", "INR3,000 crores", "FY27 and FY28")):
        c = {"id": 1, "page": 1, "speaker": "A", "question": "", "before": "", "after": "", "sentence": f"We expect capex of {value} for {year}."}
        raw = {"id": 1, "guidance": True, "measure": "capex", "about": "company", "value": value, "period": year}
        body = {"version": guidance.VERSION, "sentences": [c], "labels": [raw], "seconds": 1, "call_date": "2026-10-30"}
        duck.cursor().execute("INSERT INTO document_summaries VALUES (?, 'guidance', now(), 'x', 'y', ?)", [doc, json.dumps(body)])
    cell = guidance.table(ISIN)["rows"][0]["cells"][1]
    assert cell["change"] == "raised" and cell["why"] is None and "increasing our capex" in cell["said"]["sentence"]


def test_only_the_latest_calls_are_fetched_and_a_corrected_filing_wins():
    from marketlens.services import guidance

    filed = [datetime(2026, 11, 5), datetime(2026, 11, 3), datetime(2026, 7, 30), datetime(2026, 5, 5), datetime(2026, 1, 28)]
    got = guidance.latest_calls([{"published_at": d} for d in filed], 3)
    assert [i["published_at"] for i in got] == [filed[0], filed[2], filed[3]]


def test_a_sentence_cut_by_a_page_break_is_put_back_together():
    from marketlens.services import guidance

    turn = {"speaker": "A", "role": "management"}
    out = guidance._joined([{**turn, "page": 19, "text": "Thank you. As I said, low to", "continued": False},
                            {**turn, "page": 20, "text": "mid-teen growth in FY27. We will keep working.", "continued": True}])
    assert [(t["page"], t["text"]) for t in out] == [(19, "Thank you. As I said, low to mid-teen growth in FY27."), (20, "We will keep working.")]


def test_a_right_label_that_is_not_letter_for_letter_is_kept_in_the_sentences_words():
    from marketlens.services import guidance

    def one(sentence, question="", **raw):
        c = {"id": 1, "page": 1, "speaker": "A", "question": question, "before": "", "after": "", "sentence": sentence}
        return guidance.check({"id": 1, "guidance": True, "about": "company", "value": "", "period": "", **raw}, c, date(2026, 11, 6))[0]

    wide = one("Over a 3- to 5-year horizon, we would anticipate at least a 300 to 400 basis point improvement in our EBITDA margin.",
               measure="ebitda_margin", value="300 to 400 basis points", period="3- to 5-year horizon")
    assert (wide["figure"]["low"], wide["figure"]["high"], wide["figure"]["unit"], wide["horizon"]) == (300, 400, "bps", "long")
    end = one("EBITDA margin improvement for the year is now expected to be at the upper end of our guidance range of 75 to 100 basis points.",
              measure="ebitda_margin", value="75 to 100 basis points", period="")
    assert end["figure"]["end"] == "upper" and end["period"] == "FY27"
    # What a deal should earn, and growth asked about for one business, are not the company's.
    deal = one("For all in-licensing arrangements, we would be targeting stand-alone deals with at least a double-digit EBITDA margin profile.",
               measure="ebitda_margin", value="double-digit EBITDA margin")
    assert deal["about"] == "not named"
    india = one("For the full year, I think we should probably end up closer to low-teens growth overall.", "My first question is on the domestic growth.",
                measure="revenue_growth", value="low-teens growth overall", period="full year")
    assert india["about"] == "not named"
    whole = one("Yes, we expect to grow around 30-35% YoY.", "What growth do you expect for the company this year?", measure="revenue_growth", value="30-35%")
    assert whole["about"] == "company"


def test_two_years_are_always_searched_even_when_the_daily_feed_left_a_recent_notice(library, monkeypatch):
    """Kotak, Medanta and others were said to have no transcript: a notice from the feed had cut the search to a few days."""
    from marketlens.db import duck
    from marketlens.ingest import filings
    from marketlens.services import document_sources, guidance

    duck.cursor().execute("INSERT INTO announcements (id, isin, symbol, category, broadcast_at) VALUES ('n1', ?, 'EXPHARMA', 'concall', now())", [ISIN])
    asked = []
    monkeypatch.setattr(filings, "load_company_announcements", lambda isin, symbol, days=0, **_: asked.append(days) or 0)
    monkeypatch.setattr(document_sources, "available", lambda isin: {"items": []})
    monkeypatch.setattr(guidance, "extract", lambda *a, **k: {})
    guidance.build(ISIN)
    assert asked == [730]
