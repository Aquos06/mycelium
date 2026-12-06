"""Browsing memory over the bus, for the web app's Memory page: every note in a list, one note whole with its links
both ways, the summaries of a period, and one summary (a day's with the facts of that day). Read only."""

import shutil
from datetime import date
from pathlib import Path

import pytest

from memory.index import InMemoryIndex
from memory.service import MemoryService
from memory.vault import Vault
from mycelium_sdk import InMemoryBus

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "vault"


@pytest.fixture
async def svc(tmp_path):
    shutil.copytree(FIXTURES, tmp_path / "vault")
    service = MemoryService(InMemoryBus(), Vault(tmp_path / "vault"), InMemoryIndex(), today=lambda: date(2026, 10, 21))
    await service.start()
    return service


async def ask(svc, subject, **payload):
    return await svc.bus.request(f"rpc.memory.{subject}", payload)


async def test_every_note_most_recently_touched_first(svc):
    reply = await ask(svc, "notes")
    assert reply["ok"]
    names = [n["name"] for n in reply["notes"]]
    # the 2026-10-14 notes by name, then the one with no facts
    assert names == ["expenses", "hansen", "mei", "ramen-place-xinyi", "mycelium"]
    mei = reply["notes"][2]
    assert mei == {
        "name": "mei",
        "path": "people/mei.md",
        "type": "person",
        "aliases": ["mei", "小美"],
        "summary": "Friend from the climbing gym, lives in [[taipei]].",
        "facts": 2,
        "last_day": "2026-10-14",
    }


async def test_notes_of_one_kind(svc):
    reply = await ask(svc, "notes", type="place")
    assert [n["name"] for n in reply["notes"]] == ["ramen-place-xinyi"]
    assert (await ask(svc, "notes", type="nonsense"))["ok"] is False


async def test_one_note_whole_with_its_links_both_ways(svc):
    reply = await ask(svc, "note", name="Mei")
    assert reply["ok"] and reply["path"] == "people/mei.md" and reply["type"] == "person"
    assert [f["day"] for f in reply["facts"]] == ["2026-10-14", "2026-09-02"]  # newest first
    assert reply["facts"][0]["source"] == "ev:48213"
    assert reply["links"] == [
        {"name": "taipei", "path": None, "type": None},  # named, but there is no note for it yet
        {"name": "ramen-place-xinyi", "path": "places/ramen-place-xinyi.md", "type": "place"},
    ]
    assert reply["backlinks"] == [{"name": "ramen-place-xinyi", "path": "places/ramen-place-xinyi.md", "type": "place"}]


async def test_a_note_that_is_not_there_or_a_name_that_could_leave_the_vault(svc):
    reply = await ask(svc, "note", name="nobody")
    assert reply == {"ok": False, "error": "no note named 'nobody'"}
    reply = await ask(svc, "note", name="../hansen")
    assert reply["ok"] is False and "bad note name" in reply["error"]


async def test_summaries_of_a_period_newest_first(svc):
    days = await ask(svc, "summaries")
    assert days["ok"] and days["period"] == "day" and days["total"] == 1
    assert days["summaries"][0]["key"] == "2026-10-14" and days["summaries"][0]["path"] == "summaries/2026/10/14.md"
    assert days["summaries"][0]["preview"].startswith("Climbing in the evening, then dinner with [[mei]]")
    weeks = await ask(svc, "summaries", period="week")
    assert [s["key"] for s in weeks["summaries"]] == ["2026-W42"]
    assert (await ask(svc, "summaries", period="month"))["summaries"] == []
    assert (await ask(svc, "summaries", period="year"))["ok"] is False


async def test_a_day_with_what_each_note_got_that_day(svc):
    reply = await ask(svc, "summary", period="day", key="2026-10-14")
    assert reply["ok"] and reply["text"].startswith("Climbing in the evening")
    assert {r["name"]: r["path"] for r in reply["links"]} == {
        "mei": "people/mei.md",
        "ramen-place-xinyi": "places/ramen-place-xinyi.md",
        "mycelium": "projects/mycelium.md",
        "expenses": "modules/expenses.md",
    }
    assert [(f["note"], f["path"]) for f in reply["facts"]] == [
        ("expenses", "modules/expenses.md"),
        ("hansen", "hansen.md"),
        ("mei", "people/mei.md"),
        ("ramen-place-xinyi", "places/ramen-place-xinyi.md"),
    ]


async def test_a_week_and_a_summary_that_is_not_there(svc):
    week = await ask(svc, "summary", period="week", key="2026-w42")
    assert week["ok"] and week["key"] == "2026-W42" and week["facts"] == []
    assert (await ask(svc, "summary", period="day", key="2026-10-15")) == {
        "ok": False,
        "error": "no day summary for 2026-10-15",
    }
    assert (await ask(svc, "summary", period="day", key="last tuesday"))["ok"] is False
