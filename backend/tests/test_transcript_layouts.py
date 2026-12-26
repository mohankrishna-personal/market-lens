"""Who is speaking, in the transcript layouts met so far. The lines are cut from real NSE transcripts' formats, with made-up people."""
from __future__ import annotations

from marketlens.services import documents as D


def test_management_is_found_under_each_heading():
    dash = "MANAGEMENT PARTICIPANTS:\n- Mr. Asha Rao – Managing Director & CEO\n- Mr. Vikram Sen – Chief Financial Officer\n"
    assert D.management_names(["cover", dash]) == {"asha rao", "vikram sen"}
    below = "CORPORATE PARTICIPANTS:\nMr. Asha Rao\nChairman and Managing Director\nMr. Vikram Sen\nWhole-Time Director & CFO\nQ&A PARTICIPANTS:\n1 Rohan Mehta : Alpha Capital.\n"
    assert D.management_names(["cover", below]) == {"asha rao", "vikram sen"}           # the title below a name is not part of it
    assert D.analyst_names(["cover", below]) == {"rohan mehta"}
    usual = "MANAGEMENT: DR. ASHA RAO – EXECUTIVE CHAIRMAN\nMR. VIKRAM\nSEN – CFO\nMODERATOR: MS. LEELA NAIR"
    assert D.management_names([usual]) == {"asha rao", "vikram sen"}


def test_names_on_their_own_line_become_labels():
    head = "Example Limited\nQ1 Analyst Call\n"
    pages = ["cover", "CORPORATE PARTICIPANTS:\nMr. Asha Rao\nChief Executive\nQ&A PARTICIPANTS:\n1 Rohan Mehta : Alpha.\n",
             head + "Moderator\nGood day. Over to you.\nAsha Rao", head + "We expect to grow 30-35%.\nRohan Mehta\nThank you. And margins?",
             head + "Moderator\nNext question."]
    out = D.label_speakers(pages)
    assert "Moderator: Good day. Over to you." in out[2] and "Asha Rao" not in out[2]
    assert "Asha Rao: We expect to grow 30-35%." in out[3]                              # her name was at the foot of the page before
    assert "Rohan Mehta: Thank you. And margins?" in out[3]
    colon = ["Moderator: Good day.\nModerator: Next.", "Asha Rao: Hello."]
    assert D.label_speakers(colon) is colon                                              # the usual layout is left alone


def test_a_shared_surname_is_not_the_same_person():
    managers = {"satish mehta", "vikas thapar", "satyanarayana chava"}
    assert D.named_as("Satish Mehta", managers) and D.named_as("Vik Thapar", managers) and D.named_as("Dr. Satyanarayana Chava", managers)
    assert not D.named_as("Rohan Mehta", managers) and not D.named_as("Krishna Chava", managers)


def test_a_transcript_that_names_nobody():
    pages = ["MANAGEMENT: MR. VIKRAM SEN – CFO"] + ["Management: Yes, we are on track.\nRohan Mehta: Thank you.\nManagement: Sure."] * 2
    assert "Management" in D.speaker_labels(pages) and D.role_of("Management", {"vikram sen"}) == "management"
