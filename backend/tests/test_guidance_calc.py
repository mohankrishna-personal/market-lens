"""Reading guidance figures, periods and dates, and comparing two calls: every rule by hand, with sentences from real Laurus Labs calls."""
from __future__ import annotations

from datetime import date

import pytest

from marketlens.calc import guidance as G

OCT26, JUL26, APR26, JAN26 = date(2026, 11, 3), date(2026, 7, 30), date(2026, 5, 5), date(2026, 1, 28)


@pytest.mark.parametrize(("text", "low", "high", "unit", "bound"), [
    ("around INR3,000 crores", 3000, 3000, "INR_CR", None),
    ("Rs. 1,000 crores", 1000, 1000, "INR_CR", None),
    ("over 60% gross margin", 60, 60, "pct", "min"),
    ("60-plus percentage", 60, 60, "pct", "min"),
    ("25% to 26%", 25, 26, "pct", None),
    ("25-26%", 25, 26, "pct", None),
    ("2,500 plus or minus 200 crores", 2300, 2700, "INR_CR", None), ("INR2,500 crores, plus or minus INR200 crores", 2300, 2700, "INR_CR", None),
    ("up to 10%", 10, 10, "pct", "max"),
    ("1.1x", 1.1, 1.1, "x", None),
    ("$25 million", 25, 25, "USD_MN", None),
    ("400,000 liters", 400, 400, "KL", None),
    ("about 400 kilolitres", 400, 400, "KL", None),
    ("low to mid-teens", 11, 16, "pct", None), ("mid-teen", 14, 16, "pct", None), ("mid to high-teens", 14, 19, "pct", None), ("low-teens", 11, 13, "pct", None),
    ("high single-digit", 7, 9, "pct", None), ("double-digit growth", 10, 10, "pct", "min"), ("at low double-digits", 10, 13, "pct", None),
    ("75 to 100 basis points", 75, 100, "bps", None), ("about 150 basis points", 150, 150, "bps", None), ("to exceed 20%", 20, 20, "pct", "min"),
    ("at the upper end of our guidance range of 75 to 100 basis points", 87.5, 100, "bps", None),
    ("60% plus", 60, 60, "pct", "min"), ("50 lakhs", 0.5, 0.5, "INR_CR", None), ("over 2,000 cubic meters", 2000, 2000, "KL", "min"), ("INR500 million", 50, 50, "INR_CR", None),
])
def test_figures(text, low, high, unit, bound):
    f = G.figure(text)
    assert f is not None and (f.low, f.high, f.unit, f.bound) == (pytest.approx(low), pytest.approx(high), unit, bound)


def test_a_figure_without_a_unit_is_not_guessed():
    assert G.figure("around 3,000") is None and G.figure("2 million") is None and G.figure("strong growth") is None and G.figure("") is None


@pytest.mark.parametrize(("text", "call", "want"), [
    ("FY '27", OCT26, "FY27"), ("'27, '28", OCT26, "FY27-FY28"), ("FY '27 and '28", JUL26, "FY27-FY28"), ("by FY30", APR26, "FY30"),
    ("in the next 2 years", APR26, "FY27-FY28"),             # said just after the year ended: the two years just starting
    ("next 2 years", OCT26, "FY28-FY29"), ("next year", JAN26, "FY27"), ("this year", JAN26, "FY26"), ("next financial year", OCT26, "FY28"),
    ("next year", APR26, None),                              # in April it can mean either year: not guessed
    ("Q1 FY28", OCT26, None), ("Q4FY'25 versus Q4FY'26", JAN26, None), ("second half of this year", OCT26, None), ("by end of 2026", OCT26, None), ("end of this year", JUL26, None), ("", OCT26, None),
])
def test_periods(text, call, want):
    assert G.period(text, call) == want


@pytest.mark.parametrize(("text", "call", "want"), [
    ("mid-2027", OCT26, ("2027-05-01", "2027-08-28")), ("by end of 2026", OCT26, ("2026-10-01", "2026-12-28")),
    ("Q1 FY28", OCT26, ("2027-04-01", "2027-06-28")), ("March '27", APR26, ("2027-03-01", "2027-03-28")),
    ("by the end of this year", JUL26, ("2026-10-01", "2027-03-28")),       # calendar or financial year: both are allowed
    ("end of this calendar year", JAN26, ("2026-10-01", "2026-12-28")), ("second half of 2027 calendar year", JUL26, ("2027-07-01", "2027-12-28")),
    ("in this quarter", OCT26, ("2026-10-01", "2026-12-28")), ("early next year", JUL26, ("2027-01-01", "2027-04-28")),
    ("Q4 of this financial year", OCT26, ("2027-01-01", "2027-03-28")), ("quarter 1 next financial year", OCT26, ("2027-04-01", "2027-06-28")),
    ("next financial year", OCT26, ("2027-04-01", "2028-03-28")), ("'29 time frame", OCT26, ("2029-01-01", "2029-12-28")),
    ("in FY28", JAN26, ("2027-04-01", "2028-03-28")), ("soon", OCT26, None),
])
def test_dates(text, call, want):
    w = G.when(text, call)
    assert (w and tuple(d.isoformat() for d in w)) == want


def item(value="", period=None, window=None):
    f = G.figure(value)
    return {"figure": f.as_dict() if f else None, "period": period, "window": window}


def test_comparisons():
    c = lambda m, a, b: G.compare(m, a, b)["change"]                                 # noqa: E731
    assert c("capex", item("INR3,000 crores", "FY27-FY28"), item("around INR3,000 crores", "FY27-FY28")) == "maintained"
    assert c("capex", item("INR1,000 crores", "FY27"), item("INR1,500 crores", "FY27")) == "raised"
    assert c("ebitda_margin", item("28%", "FY27"), item("25%", "FY27")) == "lowered"
    # "Over 25%" does not take back 28%, and 1.1x does not raise "over 1.0x".
    assert c("ebitda_margin", item("28%", "FY27"), item("over 25%", "FY27")) is None
    assert c("asset_turnover", item("over 1.0x"), item("1.1x")) is None and c("asset_turnover", item("over 1.0x"), item("0.9x")) == "lowered"
    assert c("capacity", item("400 KL"), item("500 KL")) == "raised"
    assert c("capacity", {**item("550 KL"), "added": True}, item("500 KL")) is None       # "another 550 KL in Phase 2" is not the plant's size
    # One year against two is not a raise.
    other = G.compare("capex", item("INR1,000 crores", "FY27"), item("INR3,000 crores", "FY27-FY28"))
    assert other["change"] is None and "different periods" in other["why"]
    assert c("capex", item("INR1,000 crores"), item("INR1,500 crores")) is None      # nobody said which year
    assert c("gross_margin", item("around 60%", "FY27"), item("60-plus percentage")) == "maintained"    # a standing ratio
    assert c("revenue", item("INR100 crores", "FY27"), item("$100 million", "FY27")) is None
    assert c("capex", item("", "FY27"), item("INR1,500 crores", "FY27")) is None
    a, b = ["2026-10-01", "2026-12-28"], ["2026-10-01", "2027-03-28"]
    assert c("start_date", item(window=a), item(window=b)) == "maintained"           # the spans overlap
    assert c("start_date", item(window=a), item(window=["2027-04-01", "2027-06-28"])) == "later"
    assert c("start_date", item(window=["2027-04-01", "2027-06-28"]), item(window=a)) == "earlier"
    assert c("start_date", item(), item(window=a)) is None


def test_only_forward_looking_sentences_are_picked():
    said = ("Satyanarayana Chava: Total revenues were INR2,206 crores. We expect to spend around INR3,000 crores in the next 2 years. "
            "Can we expect 60% margins? It is a good team. We expect revenue growth to continue. So INR1,500 crores a year.")
    assert [s for s, _, _ in G.forward_looking(said)] == [
        "We expect to spend around INR3,000 crores in the next 2 years.", "We expect revenue growth to continue.", "So INR1,500 crores a year."]


def test_a_result_already_achieved_is_told_from_a_target():
    assert G.already_done("The total reactor volume has now reached over 9,000 kiloliters, and we will continue to expand further.", "over 9,000 kiloliters")
    assert G.already_done("Our net debt stood at Rs. 2,092 crore and we will continue to invest.", "Rs. 2,092 crore")
    assert G.already_done("EBITDA for 9 months stand at Rs. 1303 crore with a margin of 26.1% is well within our earlier guided range.", "26.1%")
    assert G.already_done("On the capex front, a key focus going forward, we invested close to INR335 crores for the quarter and INR1,070 crores for the "
                          "full year.", "INR1,070 crores")
    assert not G.already_done("One is we were able to maintain 60-plus percentage of gross margin.", "60-plus percentage")
    assert not G.already_done("We expect to spend around INR3,000 crores in the next 2 years.", "around INR3,000 crores")


def test_a_figure_management_would_not_commit_to_is_never_compared():
    assert G.NOT_COMMITTED.search("I'm not saying that we will reach a 1.4x, but we will inch towards it.")
    assert G.NOT_COMMITTED.search("We are not committing that will achieve a ROCE of 25% in the next 12 months")
    assert not G.NOT_COMMITTED.search("We expect to maintain gross margins of around 60%.")
    assert G.NOT_COMMITTED.search("And the ROCE because of heavy capex this year, maybe going to 23% will take some time.")
    both = "We are not anticipating 1.4 at this moment but we are targeting 1.1 over a period of time."
    assert G.held_back(both, "1.4") and not G.held_back(both, "1.1")
    held = {**item("1.4x"), "not_committed": True}
    assert G.compare("asset_turnover", item("1.1x"), held)["change"] is None


def test_a_heading_needs_its_own_words():
    cost = "So in the cost of manufacturing of raw material cost of peptide, it will vary between 10% to 20%."
    assert G.growth_kind("revenue_growth", cost, "10% to 20%", "What is the growth outlook?") == "other"
    assert G.growth_kind("revenue_growth", "We expect revenue to grow 15%.", "15%", "") == "revenue_growth"
    assert not G.fits("start_date", "So unless we invest right now for our growth in FY '30 onwards.")
    assert G.fits("capex", "It will be closer to INR1,000 crores.", "And sir, overall CAPEX?") and not G.fits("capex", "It will be INR1,000 crores.")


def test_two_margins_in_one_sentence_are_both_read():
    assert G.margins("We were comfortable in maintaining over 60% gross margin and over 30% EBITDA.") == {"gross_margin": "over 60%", "ebitda_margin": "over 30%"}
    assert G.margins("One is we were able to maintain 60-plus percentage of gross margin and 30-plus percentage of EBITDA.") == {
        "gross_margin": "60-plus percentage", "ebitda_margin": "30-plus percentage"}
    assert G.margins("We expect to maintain gross margins of around 60% for the coming quarter.") == {"gross_margin": "around 60%"}
    assert G.margins("Capex will be INR3,000 crores.") == {}


def test_dates_for_different_steps_are_not_compared():
    a, b = ["2026-10-01", "2026-12-28"], ["2027-04-01", "2027-06-28"]
    ready = {**item(window=a), "milestone": G.milestone("The plant will be operational by the end of 2026.")}
    supply = {**item(window=b), "milestone": G.milestone("Actual commercial supplies may start in Q1 FY28.")}
    assert G.compare("start_date", ready, supply)["change"] is None
    assert G.compare("start_date", ready, {**supply, "milestone": "ready"})["change"] == "later"


def test_a_misfiled_amount_goes_where_its_words_say_or_nowhere():
    assert G.refile("INR_CR", "First question is regarding the capex that you have guided.") == "capex"
    assert G.refile("INR_CR", "What are the capex and the debt outlook?") is None and G.refile("pct", "capex") is None


def test_a_change_management_states_outright():
    real = ("Although we said INR1,000 crores earlier, now depending on the prospects what we need capacity and what projects in front of us, "
            "we are increasing our capex spend there.")
    assert G.said_change(real) == ("capex", "raised")
    assert G.said_change("We are lowering our guidance.", "What about EBITDA?") == ("ebitda_margin", "lowered")
    assert G.said_change("We are raising our guidance.") is None                               # of what?
    assert G.said_change("We increased capex by 20% last year.") is None                       # a result
    assert G.said_change("Last month, we also announced increase in joint investments in Krka Pharma.") is None
    assert G.said_change("We're also making progress against our GHG reduction targets.") is None


def test_a_share_of_sales_is_recognised():
    assert G.is_share_of_sales("By FY30, we expect CDMO revenues in general will be 50% of our overall sales.")
    assert not G.is_share_of_sales("90% of project spend is towards manufacturing.")


def test_growth_in_words_is_guidance_and_a_multi_year_aim_is_told_apart():
    picked = [s for s, _, _ in G.forward_looking("We remain on track to grow in mid-teens for the year. The team is strong. Profit grew 20%.")]
    assert picked == ["We remain on track to grow in mid-teens for the year."]
    assert G.horizon("", "Over a 3- to 5-year horizon, we would anticipate at least a 300 to 400 basis point improvement.", OCT26) == "long"
    assert G.horizon("FY27", "We guide about 11.5-12% for FY27.", OCT26) == "near" and G.horizon("FY30", "About 12-13% by FY30.", OCT26) == "long"
    assert G.horizon("FY27 and FY28", "INR3,000 crores for FY27 and FY28.", OCT26) == "long"
    assert G.stated_year("In FY27, we project low to mid-teen revenue growth.") == "FY27" and G.stated_year("We expect good growth.") == ""


def test_raising_an_outlook_in_so_many_words():
    said = "The foundation gives us confidence that the momentum will continue and to raise our full year FY '27 revenue growth outlook."
    assert G.said_change(said) == ("revenue", "raised")


def test_results_dressed_as_targets():
    assert G.already_done("We delivered 20.4% year-on-year revenue growth, translating into 48% growth in PAT.", "20.4%")
    assert G.already_done("We crossed a milestone, achieving a growth of 16.6% year-on-year, exceeding the guidance that we had given to you.", "16.6%")
    again = "We grew about 40% last year in terms of revenue, and we will be looking for 40% growth for the next two years."
    assert not G.already_done(again, "40%")
    assert not G.already_done("We still are confident of achieving 35% to 40% year-on-year growth in terms of revenue.", "35% to 40%")


def test_which_margin():
    k = G.margin_kind
    assert k("gross_margin", "We guide about 11.5-12% for FY27.", "My question is regarding margin, 11% in margin you have been reported.") == "margin"
    assert k("gross_margin", "We expect the base margins to improve by 150 basis points.", "EBITDA margin is around 19%.") == "ebitda_margin"
    assert k("ebitda_margin", "We expect gross margins of 60%.", "What about EBITDA?") == "gross_margin"
    assert k("ebitda_margin", "Over 60% gross margin and over 30% EBITDA.", "") == "ebitda_margin"
    assert k("ebitda_margin", "It will be about 10% to 20%.", "What does it cost?") is None
    # The question began with margins but ended with the mix of business.
    assert k("pat_margin", "Number two is 9-11% is what we will be turning for.", "It has a better margin. " + "And where will this segment be in our revenue mix? " * 4) is None


def test_growth_of_what():
    g = lambda s, v, q: G.growth_kind("revenue_growth", s, v, q)                     # noqa: E731
    assert g("Annually, we continue with our guidance of 35-40% growth.", "35-40%", "Is that guidance the same?") == "revenue_growth"
    assert g("We'll be looking to grow at 40% year-on-year, and even more so in terms of PAT.", "40% year-on-year", "") == "revenue_growth"
    assert g("We expect PAT to grow 25%.", "25%", "") == "profit_growth" and g("About 25%.", "25%", "How will profit grow?") == "profit_growth"


def test_this_year_and_the_next_are_told_apart():
    assert G.horizon("FY28", "Yes, we expect to grow around 30-35% YoY.", OCT26) == "next" and G.horizon("FY27", "", OCT26) == "near"
    assert [s for s, _, _ in G.forward_looking("The revenue growth is 32% so far against the 35-40% for the year, and H2 is where the rest comes in.")]


def test_progress_against_a_target_is_not_the_target():
    assert G.against_target("The revenue growth is 32% so far against the 35-40% for the year, and H2 is where the rest comes in.") == "35-40%"
    assert G.against_target("We expect 35-40% growth.") == ""
    assert G.already_done("You will see that around we have already at 40%, 42% as far as the aggregates are concerned.", "40%")
