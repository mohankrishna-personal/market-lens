"""Wrong tags found by reading all 147 figures of the first 30 companies, 28 Dec 2026. Each case is the sentence management said, as filed.
What matters is what the figure is OF, whose it is, when it is for, and whether it is a target at all."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from marketlens.calc import guidance as G

NOV26, AUG26, MAY26, JAN26 = date(2026, 11, 6), date(2026, 8, 12), date(2026, 5, 11), date(2026, 1, 30)


def read(sentence, measure, value, call=NOV26, question="", before="", about="company", period=""):
    from marketlens.services import guidance

    c = {"id": 1, "page": 1, "speaker": "A", "question": question, "before": before, "after": "", "sentence": sentence}
    item, why = guidance.check({"id": 1, "guidance": True, "measure": measure, "about": about, "value": value, "period": period}, c, call)
    return item or {"dropped": why}


@pytest.mark.parametrize(("sentence", "value"), [
    ("On revenue, our total revenue growth of 34% reflects strong operational momentum across both our standalone business as well as our subsidiaries.", "34%"),
    ("I am pleased to share that we have delivered on our targeted AUM growth, recording a 20% year-on-year increase in line with the guided range of 18% to 20%.", "20%"),
    ("We reported a total travel revenue of INR 67,025 million for the year, which is an increase of 4%, and this largely reflects the geopolitical impact in our "
     "overseas subsidiaries, which I will speak about in the subsequent paragraphs.", "4%"),
    ("So we've been growing at 20%, 30% year-on-year.", "20%, 30%"),
    ("So, like I said, this quarter as well, we did a 10% LFL growth.", "10%"),
    ("I would have ideally wanted to expect that grow of flights at 40%.", "40%"),
])
def test_results_and_might_have_beens_are_not_guidance(sentence, value):
    assert "dropped" in read(sentence, "revenue_growth", value)


def test_a_target_that_carries_the_past_rate_forward_is_kept():
    s = "We expect the revenues also to grow at a steady level as we have been growing in the last 5 years at around 15% to 16%."
    assert read(s, "revenue_growth", "around 15% to 16%")["measure"] == "revenue_growth"


@pytest.mark.parametrize(("sentence", "value", "labelled", "question", "want"), [
    ("Based on the trends observed in October, we expect PRASK to grow by more than 25 percent year-on-year.", "more than 25 percent", "profit_growth", "", "other"),
    ("In terms of unit passenger revenue or PRASK for Q2FY27, with the current balanced demand-supply equation, we are expecting growth of more than 25% "
     "compared to the same period last year.", "more than 25%", "profit_growth", "", "other"),
    ("There will be some element annually of price increase, which actually for us, may be ranging in the range of 4%-5%.", "4%-5%", "revenue_growth", "", "other"),
    ("With a 30% increase in Saya dates our business is well positioned for renewed growth.", "30%", "revenue_growth", "", "other"),
    ("There will be almost a 20% - 30% improvement from these levels, going up to 40% levels of the revenue.", "20% - 30%", "profit_growth",
     "Do we see working capital going down to 30% of sales?", "other"),
    ("The growth could come down once we have attained maybe a 14%, 15% market share globally.", "14%, 15%", "revenue_growth", "", "other"),
    ("We'll say direct distribution is 5% to 10% of the outlets.", "5% to 10%", "revenue_growth", "What are the growth levers?", "other"),
    ("The guidance for us is mid-single-digit growth.", "mid-single-digit growth", "profit_growth", "Why the conservatism in terms of the mid-single volume growth guidance?", "volume"),
    ("We are on track to meet our FY '26 guidance of 18%-20% AUM growth.", "18%-20% AUM growth", "profit_growth", "", "aum_growth"),
    ("We had given a guidance of EBITDA growth of around 15% to 20%.", "around 15% to 20%", "profit_growth", "", "ebitda_growth"),
    ("We remain with the same guidance of a decent single-digit growth for the year and EBITDA margin should improve.", "single-digit", "revenue_growth", "", "revenue_growth"),
    ("Our order book is so healthy that we will have a nice, healthy double-digit growth.", "double-digit growth", "profit_growth", "", "revenue_growth"),
    ("If the prices remain at current levels, then anywhere between 20% and 25% would be the revenue growth.", "20% and 25%", "revenue_growth", "", "revenue_growth"),
    ("So, the guidance of 40% to 45% growth for this year is all organic.", "40% to 45%", "revenue_growth", "In terms of revenue CAGR, is it 40%?", "revenue_growth"),
])
def test_growth_of_what(sentence, value, labelled, question, want):
    assert G.growth_kind(labelled, sentence, value, question) == want


def test_ebitda_growth_is_not_a_margin():
    asked = "So will it be fair to assume that that 15%, 20% Y-o-Y EBITDA growth guidance that we had remains intact?"
    got = read("The guidance gets revised for this year at approximately 25% or so.", "ebitda_margin", "approximately 25%", JAN26, asked, period="this year")
    assert (got["measure"], got["figure"]["low"]) == ("ebitda_growth", 25)
    assert G.margin_kind("ebitda_margin", "We are giving a guidance that EBITDA also will grow in line with the volume growth, which is around sort of 15%.", "") == "ebitda_growth"
    assert G.margin_kind("ebitda_margin", "For FY27 we are looking for EBITDA of 18%.", "") == "ebitda_margin"
    # A currency growth rate given just after a question on gross margin.
    assert G.margin_kind("gross_margin", "My constant currency growth rate would be about 10.79%.", "Is there upside to the gross margin?") is None


def test_one_businesss_figure_does_not_become_the_companys():
    asked = "With respect to the coal ash business, how do we see the growth going forward? And how is that shaping up?"
    assert read("We'll have 20% to 25% of the revenue growth in the years to come.", "revenue_growth", "20% to 25%", question=asked)["about"] == "not named"
    assert read("The short-haul is continuing to grow at about a double-digit pace, we expect.", "revenue_growth", "double-digit", about="business")["about"] == "not named"
    assert read("Excluding Motor Finance, AUM growth is expected to be in the range of 22% to 25%, while on a merged basis it is expected to be 18% to 20%.",
                "revenue_growth", "22% to 25%")["about"] == "not named"
    merged = read("Excluding Motor Finance, AUM growth is expected to be in the range of 22% to 25%, while on a merged basis it is expected to be 18% to 20%.",
                  "revenue_growth", "18% to 20%")
    assert (merged["about"], merged["measure"], merged["basis"]) == ("company", "aum_growth", "C")
    whole = read("Yes, we expect to grow around 30-35%.", "revenue_growth", "30-35%", question="What is the outlook for the overall business?")
    assert whole["about"] == "company"


def test_part_of_the_revenue_is_not_the_revenue():
    s = "Services revenue of INR2,650 crores-INR2,750 crores, total revenue of INR2,750 crores-INR2,850 crores, and EBITDA margin of 27% is our guidance."
    assert read(s, "revenue", "INR2,650 crores-INR2,750 crores")["about"] == "not named" and read(s, "revenue", "INR2,750 crores-INR2,850 crores")["about"] == "company"
    for part, value in (("Our total revenue from this will be INR1,000 crores over 10 years.", "INR1,000 crores"),
                        ("That will present an opportunity of INR3,000 crores revenue size for those banks.", "INR3,000 crores"),
                        ("We should be running over the entire year about roughly INR120 crores top line on this business.", "INR120 crores")):
        assert read(part, "revenue", value)["about"] == "not named"
    jv = read("The swing of the JV loss versus what the profit would be, would be at least INR40 crores for this year.", "profit_growth", "at least INR40 crores")
    assert jv["about"] == "not named" and jv["measure"] == "net_profit"
    mark = read("We will be profitable once we reach that INR10,000 crores mark, and we remain committed.", "net_profit", "INR10,000 crores")
    assert mark.get("measure") != "net_profit"


def test_figures_out_of_line_with_the_filed_results():
    big = lambda v: G.figure(v).as_dict()                                            # noqa: E731
    travel = {"sales": 7952.0, "opm": 4.8, "sales_growth": 3.0, "is_financial": False}
    assert "4.8%" in G.out_of_scale("ebitda_margin", big("32% to 37%"), "near", travel)
    paints = {"sales": 194234.0, "opm": 14.3, "sales_growth": 22.1, "is_financial": False}
    assert G.out_of_scale("revenue", big("INR8,500 crores"), "next", paints) and G.out_of_scale("revenue_growth", big("over 50%"), "near", paints)
    small = {"sales": 1908.0, "opm": 8.5, "sales_growth": 46.0, "is_financial": False}
    for measure, value in (("revenue_growth", "40% to 45%"), ("ebitda_margin", "14% to 15%"), ("revenue", "INR2,800 crores")):
        assert G.out_of_scale(measure, big(value), "near", small) is None            # ambitious, not impossible
    assert G.out_of_scale("ebitda_margin", big("60%"), "near", {"opm": 5.0, "is_financial": True}) is None
    assert G.out_of_scale("revenue", big("INR100 crores"), "near", {}) is None        # nothing filed: nothing to check against


def test_a_spoken_pair_is_a_range_and_a_rise_in_margin_is_not_a_level():
    f = G.figure("around 20%, 25%")
    assert (f.low, f.high) == (20, 25) and G.show(f.as_dict(), "around 20%, 25%") == "20-25%"
    up = read("Our guidance is to improve EBITDA margin from here by at least 1.5% or more.", "ebitda_margin", "at least 1.5%")
    assert (up["figure"]["low"], up["figure"]["unit"]) == (150, "bps")
    level = read("We expect EBITDA margin to improve to 5%.", "ebitda_margin", "5%")
    assert (level["figure"]["low"], level["figure"]["unit"]) == (5, "pct")


def test_later_years_and_single_quarters_are_told_from_this_year():
    h = lambda s, said="": G.horizon(said, s, NOV26)                                 # noqa: E731
    assert h("After that, there will be a steady growth of 10% for next couple of years.") == "long" and h("20% growth in the years to come.") == "long"
    assert h("PRASK for Q2FY27 should grow.") == "quarter" and h("We will grow by high teens for both the third and fourth quarter.") == "quarter"
    # The sentence's own year wins over one in the question.
    got = read("As far as the year is concerned, we expect incomes will grow at about 25%.", "profit_growth", "about 25%", question="Can FY '28 guidance be reached early?", period="FY '28")
    assert (got["period"], got["measure"]) == ("FY27", "revenue_growth")


def test_stand_alone_and_consolidated():
    s = "We are projecting our stand-alone FY27 growth to be around 25% to 30% with our consolidated growth for FY27 to be around 40%."
    assert G.basis_of(s, "25% to 30%") == "S" and G.basis_of(s, "around 40%") == "C" and G.consolidated_twin(s, "around 25% to 30%") == "around 40%"
    a = {"figure": G.figure("15% to 18%").as_dict(), "horizon": "near", "period": None}
    assert G.compare_rate("ebitda_margin", a, {**a, "basis": "S"})["change"] == "maintained"
    other = {"figure": G.figure("25%").as_dict(), "horizon": "near", "period": None, "basis": "S"}
    assert G.compare_rate("ebitda_margin", a, other)["change"] is None


def test_moves_found_wrong():
    m = lambda a, b: G.move(G.figure(a).as_dict(), G.figure(b).as_dict())[0]         # noqa: E731
    assert m("double-digit", "12%") == "maintained" and m("over INR4,000 crores", "INR4,500 crores") == "raised"


def test_reaffirming_beats_a_difference_from_an_older_call():
    assert G.REAFFIRMED.search("On the outlook, we are reaffirming our FY27 guidance.") and G.REAFFIRMED.search("The guidance for the entire year FY27 remains to be high single digits.")
    assert not G.REAFFIRMED.search("We've given a guidance of 23% to 25% and we want to remain in that range.")
    assert not G.REAFFIRMED.search("Our focus, as we have previously also reiterated, has been to look at operating cash flow.")


def test_a_call_is_filed_under_the_quarter_before_it(fresh_db):
    from marketlens.db import duck
    from marketlens.services import documents

    letter = "Transcript of the earnings call for Q2 of FY 2025 (unaudited)\n"
    cover = "Example Ceramics Limited\nQ2 FY26 Earnings Conference Call\nNovember 07, 2025"
    assert documents.guess_period("call.pdf", letter + cover, "concall_transcript", datetime(2025, 11, 10))[0] == date(2025, 9, 30)
    assert documents.guess_period("call.pdf", letter, "concall_transcript", datetime(2025, 11, 10))[0] == date(2025, 9, 30)       # nothing fits: the quarter before
    assert documents.guess_period("call.pdf", letter, "concall_transcript")[0] == date(2024, 9, 30)                                # no filing date to go by
    cur = duck.cursor()
    for doc, by in (("auto1", "auto"), ("mine1", "user")):
        cur.execute("INSERT INTO documents (id, sha256, filename, stored_name, bytes, doc_type, period_end, period_type, title, pages, status, source, filed_by, published_at, added_at) "
                    "VALUES (?, ?, 'call.pdf', 'a.pdf', 1, 'concall_transcript', DATE '2024-09-30', 'Q', 't', 1, 'ready', 'test', ?, TIMESTAMP '2025-11-10', now())", [doc, doc, by])
        cur.execute("INSERT INTO document_pages VALUES (?, 1, ?)", [doc, letter + cover])
    assert [(x["id"], x["to"]) for x in documents.correct_periods()] == [("auto1", date(2025, 9, 30))]      # what I set by hand is left alone
    assert documents.correct_periods() == []


def test_genuine_guidance_the_first_version_of_these_rules_lost():
    s = "The overall top-line target that we gave for the current year was INR5,000 crores on top line and INR850 crores on bottom line."
    assert read(s, "revenue", "INR5,000 crores")["measure"] == "revenue" and read(s, "net_profit", "INR850 crores", period="current year").get("measure") == "net_profit"
    kept = read("Our guidance was 40% on a consolidated basis, and we are not moving away from that guidance as yet.", "revenue_growth", "40%", AUG26, question="Is the growth guidance intact?")
    assert (kept["measure"], kept["basis"]) == ("revenue_growth", "C")
    up = read("But overall, we are guiding for a 2%, 2.5% margin increase this year.", "ebitda_margin", "2%, 2.5%")
    assert (up["figure"]["low"], up["figure"]["high"], up["figure"]["unit"]) == (200, 250, "bps")
    follows = read("This should further improve to 25% to 26% range for the FY 2027.", "ebitda_margin", "25% to 26%", JAN26, before="The overall EBITDA margin expanded by 100 basis points to 24.5%.")
    assert (follows["measure"], follows["period"]) == ("ebitda_margin", "FY27")
    both = "Probably we are giving a guidance of both volume at around 15% and even EBITDA at around 15%."
    assert G.growth_kind("profit_growth", both, "around 15%", "What growth do you expect?") == "ebitda_growth"
    aum = "Over the next 3 years, we expect AUM to grow at 23% to 25%, cost to income to come down to 33% to 34%."
    assert G.growth_kind("profit_growth", aum, "23% to 25%", "What about the credit cost?") == "aum_growth"
    assert read("I think for the full year, we do expect the GCs to remain around that 60% point.", "gross_margin", "around that 60%")["about"] == "company"


def test_a_filed_year_that_contradicts_its_own_quarter_is_not_used(fresh_db):
    from marketlens.db import duck
    from marketlens.services import guidance

    duck.cursor().execute("CREATE OR REPLACE TABLE screener_snapshot AS SELECT * FROM (VALUES ('A', 414.1, 1271.8, 18.0, 20.0, false), ('B', 4800.0, 1271.8, 18.0, 20.0, false)) "
                          "t(isin, sales, sales_latest_quarter, opm, sales_growth, is_financial)")
    assert list(guidance.filed_size(["A", "B"])) == ["B"]
