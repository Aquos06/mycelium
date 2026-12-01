"""Which note a fact goes in: `remember` takes one note's name (or the path or link the pack shows), and tells a
call that leaves the note out, gives a sentence, or makes up a note for one day's entry (taxi-fare-nov3) where its
fact goes: money spent that no module takes in expense-log, another log in its own <kind>-log."""

import pytest
from pydantic import ValidationError

from main.tools.memory import RememberArgs
from memory.schemas import NAME_RE
from mycelium_sdk import NOTE_NAME, validation_message
from tests.unit.test_main import call, chat, say
from tests.unit.test_main_honest import make


def note(raw: dict) -> str:
    try:
        return RememberArgs.model_validate({"fact": "spent 240 on a taxi home", **raw}).note
    except ValidationError as e:
        return "refused: " + validation_message(e, "input")


@pytest.mark.parametrize(
    ("given", "slug"),
    [
        ("mei", "mei"),
        ("Mei", "mei"),
        ("people/mei.md", "mei"),
        ("[[mei]]", "mei"),
        ("[[people/jason|Jason]]", "jason"),
        ("小美", "小美"),
        ("expense-log", "expense-log"),
        ("trip-2026", "trip-2026"),  # a year is part of a lasting thing's name
        ("march-madness", "march-madness"),
    ],
)
def test_a_name_path_or_link_is_the_note(given, slug):
    assert note({"note": given}) == slug


@pytest.mark.parametrize(
    "given",
    [
        "2026-11-02 lunch at [[ramen-place-xinyi]] with [[people/jason]]",  # was jason]]
        "lunch with people/jason",  # was jason
        "ramen place xinyi",
        "people/",
    ],
)
def test_a_sentence_is_not_a_note(given):
    said = note({"note": given})
    assert said.startswith("refused: ") and "is not a note's name" in said and "goes in `fact`" in said


@pytest.mark.parametrize("given", ["taxi-fare-nov3", "breakfast-2026-11-03", "expense-breakfast-85-2026-11-03"])
def test_a_note_for_one_day_is_refused_with_where_it_goes(given):
    said = note({"note": given})
    assert "is one day's note" in said and "expense-log" in said and "<kind>-log" in said


@pytest.mark.parametrize("raw", [{}, {"note": ""}, {"note": "  "}])
def test_a_call_without_a_note_is_told_where_its_fact_goes(raw):
    said = note(raw)
    assert "note is missing" in said and "expense-log" in said and "hansen" in said


def test_main_checks_the_name_memory_files_by():
    assert NAME_RE is NOTE_NAME


async def test_a_made_up_note_is_refused_and_the_fact_goes_to_the_log():
    w = await make()
    w.llm_script = [
        call("remember", {"note": "taxi-fare-nov3", "fact": "taxi home cost 240"}),
        call("remember", {"note": "expense-log", "type": "thing", "fact": "taxi home cost 240"}, id="t2"),
        say("Saved."),
    ]
    await w.send("sense.chat", chat("taxi home was 240").data)

    assert [r["note"] for r in w.remembered] == ["expense-log"]
    refused = w.llm_requests[1]["messages"][-1]["content"][0]["content"]
    assert "is one day's note" in refused
