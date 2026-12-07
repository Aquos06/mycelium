"""Nightly consolidation: a day of events -> write_day -> the summary, facts with provenance, new notes. Idempotent."""

import json
import shutil
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from memory.consolidate import (
    TOOL_NAME,
    WRITE_DAY,
    ConsolidationError,
    Consolidator,
    render_events,
)
from memory.events import JsonlEvents
from memory.index import InMemoryIndex
from memory.indexer import reindex
from memory.schemas import DayDigest
from memory.service import MemoryService
from memory.vault import Vault
from mycelium_sdk import InMemoryBus, Message
from mycelium_sdk.clock import next_daily

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
EVENTS = FIXTURES / "events" / "2026-10-14.jsonl"
DAY = date(2026, 10, 14)
TZ = "Asia/Taipei"

DIGEST = {
    "summary": (
        "Climbed with [[mei]] in the evening, then ramen at [[ramen-place-xinyi]]; she is moving to [[tainan]] "
        "in December. Afternoon on [[mycelium]] docs; the [[expenses]] module went live. 615 TWD spent."
    ),
    "facts": [
        # the fixture note already has this fact from the same event -> skipped
        {"note": "mei", "text": "dinner at [[ramen-place-xinyi]], she's moving to Tainan in Dec", "events": [48213]},
        {"note": "Hansen", "text": "climbed with [[mei]], then ramen in Xinyi", "events": [48209, 48213]},
        {
            "note": "tainan",
            "type": "place",
            "aliases": ["台南"],
            "text": "[[mei]] is moving here in December",
            "events": [48213],
        },
        {"note": "mycelium", "text": "docs switched to a layered architecture", "events": [99999]},  # unknown id
    ],
    "updates": [{"note": "ramen-place-xinyi", "summary": "Ramen shop near Xinyi Anhe; [[mei]]'s pick for dinner."}],
}


class FakeGateway:
    def __init__(self, bus: InMemoryBus):
        self.bus = bus
        self.replies: list[dict] = []
        self.requests: list[dict] = []

    async def start(self):
        await self.bus.subscribe("rpc.llm.complete", self._complete)

    async def _complete(self, msg: Message):
        self.requests.append(msg.data)
        await msg.respond(self.replies.pop(0))


def tool_reply(input, id="t1", cost=0.002):
    return {
        "ok": True,
        "text": "",
        "tool_calls": [{"id": id, "name": TOOL_NAME, "input": input}],
        "stop_reason": "tool_use",
        "model": "claude-haiku-5-5",
        "provider": "claude",
        "usage": {"input_tokens": 900, "output_tokens": 300},
        "cost_usd": cost,
    }


@pytest.fixture
async def world(tmp_path):
    shutil.copytree(FIXTURES / "vault", tmp_path / "vault")
    vault, index = Vault(tmp_path / "vault"), InMemoryIndex()
    await reindex(vault, index)
    bus = InMemoryBus()
    gw = FakeGateway(bus)
    await gw.start()
    c = Consolidator(bus, vault, index, JsonlEvents(EVENTS), tz=TZ)
    return SimpleNamespace(bus=bus, gw=gw, vault=vault, index=index, c=c)


# ---- prompt and schema ------------------------------------------------------------------------------


async def test_render_events_is_one_compact_line_each_and_capped():
    events = await JsonlEvents(EVENTS).for_day(DAY, TZ)
    text = render_events(events, max_chars=100_000)
    lines = text.splitlines()
    assert len(lines) == len(events) == 14  # requests, traces and the next local day are not material
    assert lines[0] == "#48201 07:52 sense.chat (telegram): coffee 85"
    assert any(line.startswith("#48203 07:52 brain.observe (expenses): coffee 85 TWD") for line in lines)
    capped = render_events(events, max_chars=200)
    assert capped.splitlines()[-1].startswith("...") and "omitted" in capped


def test_digest_schema_validates_slugs_and_text():
    d = DayDigest.model_validate(
        {"summary": " a day ", "facts": [{"note": " Mei ", "text": "went  home", "aliases": ["小美", "Mei"]}]}
    )
    assert d.summary == "a day" and d.facts[0].note == "mei" and d.facts[0].text == "went home"
    assert d.facts[0].aliases == ["小美", "mei"]
    with pytest.raises(ValidationError, match="slug"):
        DayDigest.model_validate({"summary": "x", "facts": [{"note": "../etc", "text": "y"}]})
    with pytest.raises(ValidationError, match="summary"):
        DayDigest.model_validate({"summary": "   "})
    schema = WRITE_DAY.spec().input_schema
    assert schema["required"] == ["summary"] and "title" not in json.dumps(schema)
    assert schema["properties"]["facts"]["items"]["properties"]["type"]["enum"][0] == "self"


# ---- the run ----------------------------------------------------------------------------------------


async def test_consolidation_writes_the_summary_facts_and_notes(world):
    world.gw.replies = [tool_reply(DIGEST)]
    mei_before = world.vault.read("people/mei.md").facts

    report = await world.c.run(DAY, cause="nightly-1")

    req = world.gw.requests[0]
    assert req["slot"] == "consolidate" and req["tool_choice"] == TOOL_NAME and req["tools"][0]["name"] == TOOL_NAME
    assert (
        req["cause"] == "nightly-1" and req["timeout"] == world.c.timeout and req.get("max_tokens") is None
    )  # the provider's own setting decides
    prompt = req["messages"][0]["content"]
    assert "Day: Wednesday 2026-10-14 (Asia/Taipei)" in prompt
    assert "- mei (person; aliases: mei, 小美): Friend from the climbing gym" in prompt
    assert "#48213 21:05 sense.chat (telegram): dinner 350" in prompt and "Events (14)" in prompt

    assert report.events == 14 and report.rounds == 1 and report.model == "claude-haiku-5-5"
    assert report.facts_added == 3 and report.facts_skipped == 1 and report.cost_usd == 0.002
    assert report.notes_created == ["tainan"] and report.notes_updated == [
        "hansen",
        "mycelium",
        "ramen-place-xinyi",
    ]  # mei: nothing new, left untouched

    # the day summary replaces the fixture's and is indexed with its links
    assert report.summary_path == "summaries/2026/10/14.md"
    assert (world.vault.root / "summaries/2026/10/14.md").read_text() == DIGEST["summary"] + "\n"
    s = await world.index.summary("day", "2026-10-14")
    assert s.text == DIGEST["summary"] and "tainan" in s.links

    # facts: provenance from the event named, `consolidation` when the id is unknown, no duplicates
    assert world.vault.read("people/mei.md").facts == mei_before
    hansen = world.vault.read("hansen.md")
    assert hansen.facts[0].day == DAY and hansen.facts[0].source == "ev:48209"
    assert hansen.facts[0].text == "climbed with [[mei]], then ramen in Xinyi"
    assert world.vault.read("projects/mycelium.md").facts[0].source == "consolidation"

    tainan = world.vault.read("places/tainan.md")
    assert tainan.type == "place" and tainan.aliases == ["台南"] and tainan.facts[0].source == "ev:48213"
    assert (await world.index.get("tainan")).path == "places/tainan.md"
    assert (await world.index.by_alias("台南"))[0].name == "tainan"

    assert world.vault.read("places/ramen-place-xinyi.md").summary == DIGEST["updates"][0]["summary"]

    trace = world.bus.events("trace.consolidate")[0][1]
    assert trace["ok"] and trace["cause"] == "nightly-1" and trace["hops"] == 1 and trace["source"] == "memory"
    assert trace["report"]["facts_added"] == 3 and trace["report"]["cost_usd"] == 0.002


async def test_rerunning_a_day_changes_nothing(world):
    world.gw.replies = [tool_reply(DIGEST), tool_reply(DIGEST)]
    first = await world.c.run(DAY)
    files_after_first = {p: world.vault.raw(p) for p in world.vault.paths()}
    second = await world.c.run(DAY)
    assert first.facts_added == 3 and second.facts_added == 0 and second.facts_skipped == 4
    assert second.notes_created == [] and {p: world.vault.raw(p) for p in world.vault.paths()} == files_after_first


async def test_an_invalid_digest_goes_back_to_the_model_once(world):
    world.gw.replies = [tool_reply({"facts": [{"note": "mei", "text": "x"}]}, id="bad"), tool_reply(DIGEST, id="good")]
    report = await world.c.run(DAY)
    assert report.rounds == 2 and report.cost_usd == 0.004 and report.facts_added == 3
    retry = world.gw.requests[1]["messages"]
    assert retry[1]["content"][0] == {
        "type": "tool_use",
        "id": "bad",
        "name": TOOL_NAME,
        "input": {"facts": [{"note": "mei", "text": "x"}]},
    }
    assert retry[2]["content"][0]["type"] == "tool_result" and "summary" in retry[2]["content"][0]["content"]

    world.gw.replies = [tool_reply({}, id="b1"), tool_reply({}, id="b2")]
    with pytest.raises(ConsolidationError, match="no valid digest after 2 rounds"):
        await world.c.run(DAY)


async def test_gateway_failure_is_a_clean_error_and_traced(world):
    world.gw.replies = [{"ok": False, "error": "budget exceeded: $30.00 of $30.00 this month"}]
    with pytest.raises(ConsolidationError, match="budget exceeded"):
        await world.c.run(DAY, cause="n2")
    trace = world.bus.events("trace.consolidate")[0][1]
    assert trace["ok"] is False and trace["error"].startswith("budget exceeded") and trace["report"]["events"] == 14
    assert not (world.vault.root / "summaries/2026/10/14.md").read_text().startswith("Climbed with")  # untouched


async def test_a_day_without_events_is_skipped_without_a_model_call(world):
    report = await world.c.run(date(2026, 1, 1))
    assert report.skipped and report.reason == "no events" and world.gw.requests == []
    assert world.bus.events("trace.consolidate")[0][1]["report"]["skipped"] is True


async def test_rpc_consolidate_defaults_to_yesterday_and_needs_a_consolidator(world):
    svc = MemoryService(world.bus, world.vault, world.index, consolidator=world.c, today=lambda: date(2026, 10, 15))
    await svc.start()
    world.gw.replies = [tool_reply(DIGEST)]
    reply = await world.bus.request("rpc.memory.consolidate", {"id": "req-1"}, timeout=5)
    assert reply["ok"] and reply["day"] == "2026-10-14" and reply["facts_added"] == 3
    assert world.gw.requests[0]["cause"] == "req-1"

    reply = await world.bus.request("rpc.memory.consolidate", {"day": "not-a-day"}, timeout=5)
    assert not reply["ok"] and reply["error"].startswith("day:")

    bare = MemoryService(InMemoryBus(), world.vault, world.index)
    await bare.start()
    reply = await bare.bus.request("rpc.memory.consolidate", {}, timeout=5)
    assert not reply["ok"] and "not configured" in reply["error"]


# ---- schedule ---------------------------------------------------------------------------------------


def test_schedule_finds_the_next_local_run():
    zone = ZoneInfo(TZ)
    before = datetime(2026, 10, 23, 1, 0, tzinfo=zone)  # 01:00 local: today at 03:30
    assert next_daily(before, time(3, 30), zone) == datetime(2026, 10, 23, 3, 30, tzinfo=zone)
    after = datetime(2026, 10, 22, 20, 0, tzinfo=UTC)  # 04:00 local on the 23rd: tomorrow
    assert next_daily(after, time(3, 30), zone) == datetime(2026, 10, 24, 3, 30, tzinfo=zone)


def test_autolink_wraps_known_names_once_and_leaves_existing_links_alone():
    from memory.consolidate import autolink

    vocab = [
        ("mei", "mei"),
        ("小美", "mei"),
        ("menya xinyi", "ramen-place-xinyi"),
        ("ramen-place-xinyi", "ramen-place-xinyi"),
    ]
    text = "Dinner with 小美 at Menya Xinyi; 小美 is moving. Meiling came too."
    out = autolink(text, vocab)
    assert out == "Dinner with [[mei|小美]] at [[ramen-place-xinyi|Menya Xinyi]]; 小美 is moving. Meiling came too."
    assert autolink("Saw [[mei]] and 小美 again", vocab) == "Saw [[mei]] and 小美 again"  # already linked: left alone
    assert autolink("nothing known here", vocab) == "nothing known here"


async def test_prompt_lists_what_the_day_already_has_so_the_model_does_not_repeat_it(world):
    world.gw.replies = [tool_reply({"summary": "quiet day"})]
    await world.c.run(DAY)
    prompt = world.gw.requests[0]["messages"][0]["content"]
    assert "Already recorded for this day (do not repeat):" in prompt
    assert "- mei: dinner at [[ramen-place-xinyi]], she's moving to Tainan in Dec (ev:48213)" in prompt
    assert "- hansen: switched the project docs to a layered architecture (ev:48204)" in prompt


async def test_prompt_shows_hansens_edits_by_hand_whole_and_those_made_after_the_day(world, tmp_path):
    """An edit is outside the events' budget (one cut off would be written back), and one made after midnight, in
    the next day's log, still reaches the run for the day the fact was said."""
    line = json.loads(EVENTS.read_text().splitlines()[0])

    def edited(id, ts, text):
        return json.dumps(
            {**line, "id": id, "ts": ts, "subject": "sys.memory.edited", "source": "memory", "is_request": False}
            | {"payload": {"note": "mei", "action": "forget", "text": text}}
        )

    log = tmp_path / "events.jsonl"
    log.write_text(
        EVENTS.read_text().rstrip("\n")
        + "\n"
        + edited(60001, "2026-10-14T22:10:00+08:00", 'Hansen removed from memory, note mei: "likes durian".')
        + "\n"
        + edited(60002, "2026-10-15T00:40:00+08:00", 'Hansen removed from memory, note mei: "is moving to Tainan".')
        + "\n"
    )
    c = Consolidator(world.bus, world.vault, world.index, JsonlEvents(log), tz=TZ, max_event_chars=300)
    world.gw.replies = [tool_reply({"summary": "quiet day"})]
    await c.run(DAY)
    prompt = world.gw.requests[0]["messages"][0]["content"]
    assert "more events omitted" in prompt
    edits = prompt.split("Corrections Hansen made by hand:\n")[1].split("\n\nEvents (")[0]
    assert edits.splitlines() == [
        '- 2026-10-14 22:10 Hansen removed from memory, note mei: "likes durian".',
        '- 2026-10-15 00:40 Hansen removed from memory, note mei: "is moving to Tainan".',
    ]
    assert "sys.memory.edited" not in prompt.split("\n\nEvents (")[1]


# ---- the review fixes ---------------------------------------------------------------------------------


async def test_dedupe_sees_through_links_and_the_same_event_may_yield_two_facts(world):
    digest = {
        "summary": "A quiet day.",
        "facts": [
            {"note": "hansen", "text": "had dinner with Mei", "events": []},  # stored as [[mei]]
            {"note": "hansen", "text": "booked the climbing slot", "events": [48209]},
            {"note": "hansen", "text": "chalk bag is in the hallway closet", "events": [48209]},  # same event, new fact
        ],
    }
    world.gw.replies = [tool_reply(digest), tool_reply(digest)]
    first = await world.c.run(DAY)
    assert first.facts_added == 3
    assert world.vault.read("hansen.md").facts[2].text == "had dinner with [[mei]]"  # a name match links plainly
    second = await world.c.run(DAY)
    assert second.facts_added == 0 and second.facts_skipped == 3 and second.notes_updated == []


async def test_notes_created_in_the_same_run_are_linked_in_the_summary(world):
    digest = {
        "summary": "She is moving to 台南 in December; dinner with Mei first.",
        "facts": [
            {
                "note": "tainan",
                "type": "place",
                "aliases": ["台南"],
                "text": "[[mei]] is moving here",
                "events": [48213],
            }
        ],
    }
    world.gw.replies = [tool_reply(digest)]
    report = await world.c.run(DAY)
    assert report.notes_created == ["tainan"]
    text = (world.vault.root / "summaries/2026/10/14.md").read_text()
    assert "[[tainan|台南]]" in text and "[[mei]]" in text  # the alias keeps its label, the name links plainly


async def test_a_failed_run_keeps_the_rounds_and_cost_it_paid_for(world):
    world.gw.replies = [tool_reply({}, id="b1", cost=0.003), tool_reply({}, id="b2", cost=0.003)]
    with pytest.raises(ConsolidationError, match="no valid digest after 2 rounds"):
        await world.c.run(DAY, cause="n3")
    trace = world.bus.events("trace.consolidate")[0][1]
    assert trace["ok"] is False and trace["report"]["rounds"] == 2 and trace["report"]["cost_usd"] == 0.006
    assert trace["report"]["model"] == "claude-haiku-5-5" and trace["report"]["events"] == 14


async def test_a_failure_after_the_model_call_is_traced_too(world, monkeypatch):
    world.gw.replies = [tool_reply(DIGEST)]

    def boom(note):
        raise OSError("vault is read-only")

    monkeypatch.setattr(world.vault, "write", boom)
    with pytest.raises(ConsolidationError, match="OSError: vault is read-only"):
        await world.c.run(DAY)
    trace = world.bus.events("trace.consolidate")[0][1]
    assert trace["ok"] is False and "OSError" in trace["error"] and trace["report"]["rounds"] == 1


async def test_max_tokens_is_the_providers_unless_the_job_sets_it(world):
    world.gw.replies = [tool_reply(DIGEST)]
    world.c.max_tokens = 8192
    await world.c.run(DAY)
    assert world.gw.requests[0]["max_tokens"] == 8192


async def test_catch_up_consolidates_recent_days_without_a_summary_oldest_first():
    from memory.schedule import catch_up

    ran: list[date] = []
    summaries = {date(2026, 10, 22), date(2026, 10, 20)}

    async def run(day):
        if day == date(2026, 10, 19):
            raise RuntimeError("model down")  # logged, the others still run
        ran.append(day)

    async def has_summary(day):
        return day in summaries

    done = await catch_up(run, has_summary, today=date(2026, 10, 24), days=5)
    assert ran == [date(2026, 10, 21), date(2026, 10, 23)] and done == ran


# ---- rollups (M4) -------------------------------------------------------------------------------------


def period_reply(summary, id="p1", cost=0.001):
    return {
        "ok": True,
        "text": "",
        "tool_calls": [{"id": id, "name": "write_period", "input": {"summary": summary}}],
        "stop_reason": "tool_use",
        "model": "claude-haiku-5-5",
        "provider": "claude",
        "usage": {"input_tokens": 400, "output_tokens": 120},
        "cost_usd": cost,
    }


async def test_rollup_writes_the_week_from_its_day_summaries(world):
    world.gw.replies = [
        period_reply("Climbing twice; dinner with Mei at Menya Xinyi; Mei is moving to Tainan in December.")
    ]
    report = await world.c.rollup("week", "2026-W42", cause="w1")
    req = world.gw.requests[0]
    assert (
        req["slot"] == "consolidate"
        and req["tool_choice"] == "write_period"
        and req["tools"][0]["name"] == "write_period"
    )
    prompt = req["messages"][0]["content"]
    assert "Period: week 2026-W42 (2026-10-12 to 2026-10-18)." in prompt
    assert "- 2026-10-14 (Wednesday): Climbing in the evening, then dinner with [[mei]]" in prompt
    assert "write the week summary" in req["system"].lower() or "week summary" in req["system"]
    assert report.sources == 1 and report.rounds == 1 and report.summary_path == "summaries/2026/W42.md"
    text = (world.vault.root / "summaries/2026/W42.md").read_text()
    assert "[[mei]]" in text and "[[ramen-place-xinyi|Menya Xinyi]]" in text  # auto-linked like the days
    assert "mei" in (await world.index.summary("week", "2026-W42")).links
    trace = world.bus.events("trace.rollup")[0][1]
    assert (
        trace["ok"]
        and trace["cause"] == "w1"
        and trace["report"]["period"] == "week"
        and trace["report"]["key"] == "2026-W42"
    )


async def test_rollup_without_day_summaries_is_skipped_without_a_model_call(world):
    report = await world.c.rollup("month", "2026-01")
    assert report.skipped and report.reason == "no day summaries" and world.gw.requests == []
    assert world.bus.events("trace.rollup")[0][1]["report"]["skipped"] is True


async def test_a_sunday_closes_its_week_and_a_month_end_closes_the_month(world):
    # Sunday 2026-10-18 has no events in the fixture and the fixture already has W42: a replayed eventless day
    # must not pay for the week again
    report = await world.c.run(date(2026, 10, 18))
    assert report.skipped and [(r.period, r.key, r.reason) for r in report.rollups] == [
        ("week", "2026-W42", "already written")
    ]
    assert world.gw.requests == []

    # without the week on disk the same Sunday writes it
    (world.vault.root / "summaries/2026/W42.md").unlink()
    world.index.summaries.pop(("week", "2026-W42"))
    world.gw.replies = [period_reply("The week.")]
    report = await world.c.run(date(2026, 10, 18))
    assert [(r.period, r.key) for r in report.rollups] == [("week", "2026-W42")] and report.rollups[0].sources == 1
    assert (await world.index.summary("week", "2026-W42")).text == "The week."

    # Saturday 2026-10-31 is the last day of October: the month from the days that have summaries
    world.gw.replies = [period_reply("The month.")]
    report = await world.c.run(date(2026, 10, 31))
    assert [(r.period, r.key) for r in report.rollups] == [("month", "2026-10")] and report.rollups[0].sources == 1
    assert (world.vault.root / "summaries/2026/10.md").read_text() == "The month.\n"
    trace = world.bus.events("trace.consolidate")[-1][1]
    assert trace["report"]["rollups"][0]["summary_path"] == "summaries/2026/10.md"

    await world.c.run(date(2026, 10, 20))  # a Tuesday with no events: no rollup
    assert len(world.bus.events("trace.rollup")) == 3


async def test_a_failed_rollup_is_kept_on_the_days_report_and_retried_at_start(world):
    (world.vault.root / "summaries/2026/W42.md").unlink()
    world.index.summaries.pop(("week", "2026-W42"))
    world.gw.replies = [{"ok": False, "error": "vllm: ConnectError: All connection attempts failed"}]
    report = await world.c.run(date(2026, 10, 18))  # the day is fine (skipped), the week failed
    assert report.skipped and report.rollups[0].error.startswith("vllm: ConnectError")
    assert world.bus.events("trace.rollup")[0][1]["ok"] is False
    assert world.bus.events("trace.consolidate")[0][1]["ok"] is True
    # what the start-up catch-up would retry: the Sunday is within the window and its week has no summary
    assert await world.c.rollups.missing(date(2026, 10, 24), days=7) == [("week", "2026-W42")]
    world.gw.replies = [period_reply("W42 after all.")]
    await world.c.rollup("week", "2026-W42")
    assert await world.c.rollups.missing(date(2026, 10, 24), days=7) == []


async def test_rpc_rollup_validates_the_key(world):
    svc = MemoryService(world.bus, world.vault, world.index, consolidator=world.c, today=lambda: date(2026, 10, 24))
    await svc.start()
    world.gw.replies = [period_reply("W42.")]
    reply = await world.bus.request("rpc.memory.rollup", {"period": "week", "key": "2026-W42"}, timeout=5)
    assert reply["ok"] and reply["summary_path"] == "summaries/2026/W42.md" and reply["sources"] == 1
    reply = await world.bus.request("rpc.memory.rollup", {"period": "week", "key": "2026-10"}, timeout=5)
    assert not reply["ok"] and "not a week key" in reply["error"]
    reply = await world.bus.request("rpc.memory.rollup", {"period": "week", "key": "2025-W53"}, timeout=5)
    assert not reply["ok"] and "Invalid week" in reply["error"]  # 2025 has 52 ISO weeks
    world.gw.replies = [period_reply("w42 lower-case.")]
    reply = await world.bus.request("rpc.memory.rollup", {"period": "week", "key": "2026-w42"}, timeout=5)
    assert reply["ok"] and reply["key"] == "2026-W42"
