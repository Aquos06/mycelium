"""`correct`: Hansen tells Main a fact in memory is wrong, or to forget one, and Main fixes or removes that line the
way the Memory page does (rpc.memory.fix / forget). A fact is rewritten only from its own words."""

import pytest

from main.tools import ToolContext, default_tools
from mycelium_sdk import InMemoryBus

DINNER = "dinner at [[ramen-place-xinyi]], she's moving to Tainan in Dec"
BOOK = 'recommended the book "Project Hail Mary"'
FACTS = [{"day": "2026-10-14", "text": DINNER}, {"day": "2026-09-02", "text": BOOK}]


class Memory:
    """rpc.memory.note / fix / forget for the notes it has (mei); what was asked is kept."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.notes: dict[str, list[dict]] = {"mei": FACTS}

    async def attach(self, bus: InMemoryBus) -> None:
        for subject in ("rpc.memory.note", "rpc.memory.fix", "rpc.memory.forget"):
            await bus.subscribe(subject, self._answer)

    async def _answer(self, msg) -> None:
        action = msg.subject.rsplit(".", 1)[-1]
        name = msg.data.get("name")
        if name not in self.notes:
            await msg.respond({"ok": False, "error": f"no note named {name!r}"})
            return
        if action != "note":
            self.sent.append((action, dict(msg.data)))
        await msg.respond({"ok": True, "name": name, "path": f"people/{name}.md", "facts": self.notes[name]})


@pytest.fixture
async def world():
    bus, memory = InMemoryBus(), Memory()
    await memory.attach(bus)
    ctx = ToolContext(bus=bus)
    ctx.heard.named = {"mei": "people"}
    return memory, ctx


async def correct(ctx, **args):
    return (await default_tools().call("correct", args, ctx)).result


async def test_a_fact_copied_from_the_note_is_rewritten_in_place(world):
    memory, ctx = world
    right = "dinner at [[ramen-place-xinyi]], she's moving to Tainan in January"
    got = await correct(ctx, note="people/mei.md", wrong=f"- 2026-10-14 {DINNER}", right=right)

    assert got["ok"] and got["was"] == f"2026-10-14 {DINNER}" and got["now"] == f"2026-10-14 {right}"
    assert memory.sent == [("fix", {"name": "mei", "day": "2026-10-14", "text": DINNER, "new_text": right})]
    assert [(s.note, s.fact) for s in ctx.saved] == [("mei", right)]  # a `remember` of it now would be a repeat


async def test_a_fact_said_roughly_is_shown_before_it_is_rewritten(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong="moving to Tainan in Dec", right="is moving to Tainan in January")

    assert not got["ok"] and got["fact"] == f"2026-10-14 {DINNER}" and "copied" in got["error"]
    assert memory.sent == []


async def test_a_fact_said_roughly_is_shown_before_it_is_removed(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong="recommended Project Hail Mary", remove=True)
    assert not got["ok"] and got["fact"] == f"2026-09-02 {BOOK}" and memory.sent == []

    got = await correct(ctx, note="mei", wrong=f"2026-09-02 {BOOK}", remove=True)
    assert got["ok"] and got["removed"] and got["was"] == f"2026-09-02 {BOOK}"
    assert memory.sent == [("forget", {"name": "mei", "day": "2026-09-02", "text": BOOK})]
    assert ctx.saved == []


async def test_a_fact_memory_does_not_have_is_not_the_nearest_one(world):
    """'recommended the martian' shares 'recommended' with the Hail Mary line and nothing else that counts."""
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong="recommended the martian", remove=True)
    assert not got["ok"] and "facts" in got and memory.sent == []


async def test_the_same_words_on_two_days_is_the_one_on_the_day_given(world):
    memory, ctx = world
    memory.notes["expense-log"] = [
        {"day": "2026-12-05", "text": "112 dinner"},
        {"day": "2026-11-28", "text": "112 dinner"},
    ]
    ctx.heard.named = {"expense-log": "things"}

    got = await correct(ctx, note="expense-log", wrong="- 2026-11-28 112 dinner", remove=True)
    assert got["ok"] and memory.sent == [("forget", {"name": "expense-log", "day": "2026-11-28", "text": "112 dinner"})]

    which = await correct(ctx, note="expense-log", wrong="112 dinner", remove=True)
    assert not which["ok"] and len(which["facts"]) == 2 and len(memory.sent) == 1


async def test_a_fact_that_starts_with_a_dash_is_found_and_kept_whole(world):
    memory, ctx = world
    memory.notes["weight-log"] = [{"day": "2026-12-01", "text": "-2 kg since last week"}]
    ctx.heard.named = {"weight-log": "things"}
    got = await correct(ctx, note="weight-log", wrong="-2 kg since last week", right="-3 kg since last week")
    assert got["ok"] and memory.sent[0][1]["new_text"] == "-3 kg since last week"


async def test_a_change_of_capitals_is_a_change(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong=BOOK, right='Recommended the book "Project Hail Mary"')
    assert got["ok"] and memory.sent[0][1]["new_text"].startswith("Recommended")


async def test_a_fact_under_the_wrong_day_is_moved(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong="the dinner at the ramen place", new_day="2026-10-15")

    assert got["ok"] and got["now"] == f"2026-10-15 {DINNER}"
    assert memory.sent == [("fix", {"name": "mei", "day": "2026-10-14", "text": DINNER, "new_day": "2026-10-15"})]


async def test_what_no_fact_says_changes_nothing_and_lists_the_facts(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong="got a job at a design studio", remove=True)

    assert not got["ok"] and got["facts"] == [f"2026-10-14 {DINNER}", f"2026-09-02 {BOOK}"]
    assert "`remember`" in got["error"] and memory.sent == []


async def test_a_note_memory_does_not_have_is_said_so(world):
    memory, ctx = world
    ctx.heard.named = {"lin": "people"}
    got = await correct(ctx, note="lin", wrong="interviewed in Taichung", remove=True)
    assert not got["ok"] and "no note named 'lin'" in got["error"]


async def test_a_she_that_could_be_two_people_is_not_corrected(world):
    memory, ctx = world
    ctx.heard.named, ctx.heard.opened = {}, {"mei": "people", "lin": "people"}
    got = await correct(ctx, note="mei", wrong=DINNER, right="moving in January")

    assert not got["ok"] and got["error"].startswith("not changed") and "`ask`" in got["error"]
    assert memory.sent == []


async def test_a_call_that_says_no_change_or_two_is_refused(world):
    memory, ctx = world
    nothing = await correct(ctx, note="mei", wrong=DINNER)
    both = await correct(ctx, note="mei", wrong=DINNER, right="x", remove=True)
    assert "remove: true" in nothing["error"] and "remove takes the fact out" in both["error"]
    assert memory.sent == []


async def test_a_line_that_comes_back_with_another_date_is_moved_to_that_day(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong=f"2026-10-14 {DINNER}", right=f"2026-10-15 {DINNER}")

    assert got["ok"] and got["now"] == f"2026-10-15 {DINNER}"
    assert memory.sent == [("fix", {"name": "mei", "day": "2026-10-14", "text": DINNER, "new_day": "2026-10-15"})]


async def test_a_right_that_says_the_same_changes_nothing(world):
    memory, ctx = world
    got = await correct(ctx, note="mei", wrong=DINNER, right=f"2026-10-14 {DINNER}")
    assert not got["ok"] and "already says" in got["error"] and memory.sent == []


async def test_a_fact_that_is_in_another_opened_note_is_pointed_to(world):
    memory, ctx = world
    ctx.heard.named, ctx.heard.opened = {"jason": "people"}, {"jason": "people", "mei": "people"}
    memory.notes["jason"] = [{"day": "2026-10-30", "text": "lunch at [[ramen-place-xinyi]]"}]
    got = await correct(ctx, note="jason", wrong=BOOK, remove=True)
    assert not got["ok"] and "is in the note mei, not jason" in got["error"] and memory.sent == []


async def test_words_that_fit_two_facts_change_neither_and_name_both(world):
    memory, ctx = world
    ctx.heard.named, ctx.heard.opened = {}, {"expense-log": "things", "ramen-place-xinyi": "places"}
    ctx.heard.said = "the dinner was actually 600"
    memory.notes["expense-log"] = [{"day": "2026-10-28", "text": "spent 112 on dinner and 25 on drinks"}]
    memory.notes["ramen-place-xinyi"] = [{"day": "2026-10-14", "text": "dinner with [[mei]], 350 TWD"}]
    args = {"note": "expense-log", "wrong": "spent 112 on dinner and 25 on drinks"}
    got = await correct(ctx, **args, right="spent 600 on dinner and 25 on drinks")
    assert not got["ok"] and "fits more than one fact" in got["error"] and memory.sent == []
    assert got["could_be"] == [
        "expense-log: 2026-10-28 spent 112 on dinner and 25 on drinks",
        "ramen-place-xinyi: 2026-10-14 dinner with [[mei]], 350 TWD",
    ]
    # said so that only one fits (the drinks), or picked from the card (the whole line): it is changed
    ctx.heard.said = "the dinner with drinks was actually 600"
    assert (await correct(ctx, **args, right="spent 600 on dinner and 25 on drinks"))["ok"]


async def test_an_answer_that_shares_no_word_with_the_fact_is_not_held_back(world):
    memory, ctx = world
    ctx.heard.opened = {"mei": "people"}
    ctx.heard.said = "the second one, it was wrong"
    memory.notes["mei"] = [*FACTS, {"day": "2026-10-20", "text": "dinner at her place"}]
    assert (await correct(ctx, note="mei", wrong=DINNER, remove=True))["ok"]


@pytest.mark.parametrize(
    "said",
    ["mei moved to tainan last week", "I switched my climbing days to tuesdays and fridays", "小美上週搬到台南了"],
)
async def test_news_is_not_a_correction(world, said):
    memory, ctx = world
    ctx.heard.said = said
    got = await correct(ctx, note="mei", wrong=DINNER, right="moved to Tainan")
    assert not got["ok"] and "`remember`" in got["error"] and memory.sent == []


@pytest.mark.parametrize(
    ("said", "said_before"),
    [
        ("no wait, mei is moving in january, not december", ""),
        ("the flight is at 08:10 actually, you have 07:10", ""),
        ("That isn’t right, it’s January", ""),
        ("she hasn't recommended that one", ""),
        ("不對，小美是一月搬去台南，不是十二月", ""),
        ("Mei", "she's moving in january, not december"),  # the answer to an ask
    ],
)
async def test_a_message_that_says_memory_is_wrong_is_rewritten(world, said, said_before):
    memory, ctx = world
    ctx.heard.said, ctx.heard.said_before = said, said_before
    got = await correct(ctx, note="mei", wrong=BOOK, right='recommended the book "The Martian"')
    assert got["ok"] and len(memory.sent) == 1


async def test_what_main_said_before_does_not_make_news_a_correction(world):
    memory, ctx = world
    ctx.heard.said, ctx.heard.before = "mei moved to tainan last week", "You have no reminders today."
    got = await correct(ctx, note="mei", wrong=DINNER, right="moved to Tainan")
    assert not got["ok"] and "news" in got["error"] and memory.sent == []


async def test_a_day_moved_or_a_fact_taken_out_is_never_news(world):
    memory, ctx = world
    ctx.heard.said = "that dinner with mei was on the 15th"
    moved = await correct(ctx, note="mei", wrong=DINNER, new_day="2026-10-15")
    assert moved["ok"] and memory.sent[0][1]["new_day"] == "2026-10-15"


def test_hansens_message_before_counts_only_for_an_answer_or_a_few_words():
    from main.service import _said_before
    from main.thread import Thread, Turn
    from mycelium_sdk import Role

    def thread(*turns):
        return Thread(
            channel="web", thread="t", turns=[Turn(role=r, text=x, ts="2026-11-03T06:00:00Z") for r, x in turns]
        )

    asked = thread((Role.USER, "she's moving in january, not december"), (Role.ASSISTANT, "Who do you mean?"))
    told = thread((Role.USER, "no, not that one"), (Role.ASSISTANT, "You have no reminders today."))
    assert _said_before(asked, "the one from the climbing gym, obviously") == "she's moving in january, not december"
    assert _said_before(told, "fix it") == "no, not that one"
    assert _said_before(told, "mei moved to tainan last week") == ""


def test_a_removal_does_not_back_a_claim_of_a_save():
    from main.service import _kept_something
    from main.tools import ToolOutcome

    removed = ToolOutcome(name="correct", result={"ok": True, "removed": True})
    fixed = ToolOutcome(name="correct", result={"ok": True, "now": "2026-10-14 x"})
    assert not _kept_something(removed) and _kept_something(fixed)
