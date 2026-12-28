"""The many-company guidance grid: which statement fills a cell, how it is shown, and what each change is called.
Companies and sentences are written for the test; the wording follows real calls. No network, no model."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from marketlens.calc import guidance as G

CALLS = [(date(2025, 12, 31), datetime(2026, 2, 10)), (date(2026, 3, 31), datetime(2026, 5, 11)), (date(2026, 6, 30), datetime(2026, 8, 12)),
         (date(2026, 9, 30), datetime(2026, 11, 6))]


@pytest.fixture()
def put(fresh_db):
    from marketlens.db import duck

    def add(isin: str, name: str, call: int, *said: tuple[str, str, str, str, str]) -> None:
        """said: (measure, about, value, period, sentence)"""
        cur = duck.cursor()
        if not duck.scalar("SELECT count(*) FROM securities WHERE isin = ?", [isin]):
            cur.execute("INSERT INTO securities (isin, nse_symbol, name, industry, instrument) VALUES (?, ?, ?, 'Pharma', 'equity')", [isin, name.split()[0].upper(), name])
        end, filed = CALLS[call]
        doc = f"{isin}-{call}"
        cur.execute("INSERT INTO documents (id, sha256, filename, stored_name, bytes, isin, doc_type, period_end, period_type, title, pages, status, source, "
                    "published_at, added_at) VALUES (?, ?, 'a.pdf', 'a.pdf', 1, ?, 'concall_transcript', ?, 'Q', 't', 3, 'ready', 'test', ?, ?)",
                    [doc, doc, isin, end, filed, filed])
        sentences = [{"id": n, "page": n, "speaker": "Asha Rao", "question": "", "before": "", "after": "", "sentence": s[4]} for n, s in enumerate(said, 1)]
        labels = [{"id": n, "guidance": True, "measure": s[0], "about": s[1], "value": s[2], "period": s[3]} for n, s in enumerate(said, 1)]
        body = {"version": 1, "sentences": sentences, "labels": labels, "seconds": 1, "call_date": filed.date().isoformat()}
        cur.execute("INSERT INTO document_summaries VALUES (?, 'guidance', ?, 'x', 'y', ?)", [doc, filed, json.dumps(body)])
    return add


def growth(value: str, period: str, text: str) -> tuple[str, str, str, str, str]:
    return ("revenue_growth", "company", value, period, text)


def tags(row: list) -> list:
    return [c and (c["text"], c["change"]) for c in row]


def test_words_ranges_and_floors_are_followed_from_call_to_call(put):
    from marketlens.services import guidance_grid as X

    a = "INE0GRID0001"
    put(a, "Alpha Pharma Limited", 0, growth("mid-teens", "for the year", "We remain on track to grow revenue in mid-teens for the year."))
    put(a, "Alpha Pharma Limited", 1, growth("low to mid-teen", "FY27", "In FY27, we project low to mid-teen revenue growth."),
        ("ebitda_margin", "company", "75 to 100 basis points", "FY27", "We expect EBITDA margin expansion of 75 to 100 basis points in FY27."))
    put(a, "Alpha Pharma Limited", 2, ("gross_margin", "company", "around the 59%", "'27", "We expect gross margin in '27 will probably be around the 59%."),
        ("revenue_growth", "industry", "8% to 9%", "", "We expect industry growth to be around 8% to 9%."))
    put(a, "Alpha Pharma Limited", 3, growth("exceed 20%", "FY27", "We now expect FY27 revenue growth to exceed 20% compared to mid-teens mentioned earlier."),
        ("ebitda_margin", "company", "upper end of our guidance range of 75 to 100 basis points", "the year",
         "EBITDA margin improvement for the year is expected to be at the upper end of our guidance range of 75 to 100 basis points."))
    g = X.grid()
    assert [q["period"] for q in g["quarters"]] == ["Q3 FY26", "Q4 FY26", "Q1 FY27", "Q2 FY27"]
    rows = g["companies"][0]["rows"]
    # The first call read has nothing before it, so it carries no tag. The industry's 8-9% never fills the company's cell.
    assert tags(rows["sales"]) == [("mid-teens", None), ("low to mid-teen", "maintained"), None, (">20%", "raised")]
    assert rows["sales"][1]["rolled"] is True and rows["sales"][1]["against"] == "Q3 FY26"          # FY26 then, FY27 now
    assert tags(rows["margin"]) == [None, ("+75-100 bps", "new"), ("~59%", "new"), ("+75-100 bps", "raised")]
    assert rows["margin"][3]["against"] == "Q4 FY26" and "upper end" in rows["margin"][3]["why"]     # gross margin in between is not the same thing
    assert [c and c["suffix"] for c in rows["margin"]] == [None, "EBITDA", "gross", "EBITDA, upper end"]
    assert rows["profit"] == [None] * 4


def test_the_clearest_statement_fills_the_cell_and_the_rest_are_counted(put):
    from marketlens.services import guidance_grid as X

    put("INE0GRID0002", "Beta Limited", 2, growth("35-40%", "FY27", "Annually, we continue with our guidance of 35-40% revenue growth in FY27."))
    put("INE0GRID0002", "Beta Limited", 3, growth("35-40%", "FY27", "Growth is behind the 35-40% we are targeting for FY27."),
        growth("30-35%", "FY27", "Yes, we expect revenue to grow around 30-35% in FY27."),
        ("ebitda_margin", "company", "12-13%", "FY30", "We guide EBITDA of about 12-13% by FY30."),
        ("ebitda_margin", "company", "11.5-12%", "FY27", "We guide EBITDA of about 11.5-12% for FY27."))
    rows = X.grid()["companies"][0]["rows"]
    assert tags(rows["sales"]) == [("35-40%", None), ("30-35%", "lowered")] and [o["text"] for o in rows["sales"][1]["others"]] == ["35-40%"]
    assert rows["margin"][1]["text"] == "11.5-12%" and [o["text"] for o in rows["margin"][1]["others"]] == ["12-13%"]    # this year before FY30


def test_next_years_slower_growth_does_not_lower_this_years(put):
    """From a real call: "30-35%" answered a question about FY28, while "35-40% for the year" still stood."""
    from marketlens.services import guidance_grid as X

    put("INE0GRID0006", "Zeta Limited", 2, growth("35-40%", "", "Annually, we continue with our guidance of 35-40% growth."))
    put("INE0GRID0006", "Zeta Limited", 3, growth("30-35%", "FY28", "Yes, for FY28 we expect to grow around 30-35% YoY."),
        growth("35-40%", "for the year", "The revenue growth is 32% so far against the 35-40% for the year, and H2 is where the rest comes in."))
    cell = X.grid()["companies"][0]["rows"]["sales"][1]
    assert (cell["text"], cell["change"], cell["year"]) == ("35-40%", "maintained", "FY27")
    assert [(o["text"], o["year"], o["horizon"]) for o in cell["others"]] == [("30-35%", "FY28", "next")]


def test_what_was_next_year_in_january_is_this_year_in_may(put):
    from marketlens.services import guidance_grid as X

    put("INE0GRID0007", "Eta Limited", 0, growth("20%", "FY27", "We expect 20% revenue growth in FY27."))
    put("INE0GRID0007", "Eta Limited", 1, growth("25%", "FY27", "We expect 25% revenue growth in FY27."))
    assert tags(X.grid()["companies"][0]["rows"]["sales"]) == [("20%", None), ("25%", "raised")]


def test_a_margin_of_no_stated_kind_is_compared_as_ebitda_and_says_so(put):
    from marketlens.services import guidance_grid as X

    put("INE0GRID0005", "Epsilon Limited", 2, ("ebitda_margin", "company", "around 10% to 10.5%", "FY27", "We would maintain an EBITDA of around 10% to 10.5% in FY27."),
        ("revenue", "company", "INR40 crores", "", "The stuck receivables will be about INR40 crores."))
    put("INE0GRID0005", "Epsilon Limited", 3, ("gross_margin", "company", "11.5-12%", "FY27", "We guide to a margin of about 11.5-12% for FY27."))
    rows = X.grid()["companies"][0]["rows"]
    assert tags(rows["margin"]) == [("10-10.5%", None), ("11.5-12%", "raised")]
    assert rows["margin"][1]["suffix"] == "margin" and "taken here as EBITDA" in rows["margin"][1]["why"]
    assert rows["sales"] == [None, None]                                         # an amount nobody called revenue


def test_unread_calls_are_not_mistaken_for_silence(put):
    from marketlens.db import duck
    from marketlens.services import guidance_grid as X

    put("INE0GRID0003", "Gamma Limited", 2, growth("20%", "FY27", "We expect 20% revenue growth in FY27."))
    put("INE0GRID0003", "Gamma Limited", 3)
    duck.cursor().execute("DELETE FROM document_summaries WHERE doc_id = 'INE0GRID0003-3'")
    c = X.grid()["companies"][0]
    assert (c["read"], c["unread"]) == (1, 1) and [x["read"] for x in c["calls"]] == [True, False] and c["rows"]["sales"][1] is None


def test_moves():
    m = lambda a, b: G.move(G.figure(a).as_dict(), G.figure(b).as_dict())[0]         # noqa: E731
    assert m("25-30%", "over 40%") == "raised" and m("10-10.5%", "10.5-11%") == "raised" and m("35-40%", "30-35%") == "lowered"
    assert m("40-45%", ">= 40%") == "maintained" and m("at least 40%", "55-60%") == "raised"
    assert m("25-30%", "25-27%") == "lowered" and m("25-30%", "26-29%") == "maintained"
    assert m("mid-teens", "low to mid-teens") == "maintained" and m("low to mid-teens", "to exceed 20%") == "raised" and m("high teens", "low teens") == "lowered"
    assert m("28%", "over 25%") is None


def test_shown_short():
    s = lambda v: G.show(G.figure(v).as_dict(), v)                                   # noqa: E731
    assert [s(v) for v in ("35- 40%", "exceed 20%", "at least 40%", "around 59%", "75 to 100 basis points", "INR3,000 crores", "Low to mid-teens", "11.5-12%")] == [
        "35-40%", ">20%", "≥40%", "~59%", "+75-100 bps", "₹3,000 cr", "low to mid-teens", "11.5-12%"]


def test_shortlist_lists_and_queue(put, monkeypatch):
    from fastapi.testclient import TestClient

    from marketlens.app import create_app
    from marketlens.services import guidance, guidance_grid

    put("INE0GRID0004", "Delta Limited", 3, growth("20%", "FY27", "We expect 20% revenue growth in FY27."))
    h = {"X-ML-Token": "t"}
    with TestClient(create_app("t", None, None, schedule=False), base_url="http://127.0.0.1") as client:
        assert client.put("/api/guidance/shortlist/DELTA", headers=h).json() == {"shortlist": ["INE0GRID0004"]}
        g = client.get("/api/guidance/grid?list=shortlist", headers=h).json()
        assert [c["symbol"] for c in g["companies"]] == ["DELTA"] and g["companies"][0]["starred"] is True
        assert client.delete("/api/guidance/shortlist/DELTA", headers=h).json() == {"shortlist": []}
        assert client.get("/api/guidance/grid?list=shortlist", headers=h).json()["companies"] == []
        assert client.get("/api/guidance/grid?list=nonsense", headers=h).status_code == 404
        assert client.get("/api/guidance/grid").status_code == 401
        assert client.post("/api/guidance/queue", headers=h, json={"source": "shortlist"}).status_code == 400
        # A company that fails is reported and does not end the run; stopping keeps what is done.
        seen = []

        def build(isin, quarters, progress, stopped):
            seen.append(isin)
            if isin == "INE0GRID0004":
                raise guidance.documents.DocumentError("no transcript")
            guidance_grid.stop()
            return {"columns": [{"read": True}], "notes": []}

        monkeypatch.setattr(guidance, "build", build)
        guidance_grid._stop.clear()
        out = guidance_grid.read_many(["INE0GRID0004", "X", "Y"], 5)
        guidance_grid._stop.clear()
        monkeypatch.setattr(guidance, "build", lambda *_: {"columns": [], "notes": ["No concall transcript was found."]})
        guidance_grid.read_many(["INE0GRID0009"], 5)
        assert list(guidance_grid.sqlite.get_setting(guidance_grid.NONE_FOUND)) == ["INE0GRID0009"]          # not offered again as unread
        assert seen == ["INE0GRID0004", "X"] and out["stopped"] is True and out["failed"][0]["reason"] == "no transcript" and out["done"][0]["calls"] == 1
