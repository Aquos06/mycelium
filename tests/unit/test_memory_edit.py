"""Putting memory right by hand (edit.py): a fact fixed or removed, a note's state and names, two notes merged, a
note deleted. Each changes the file, the index follows, nothing is destroyed, and the day's log gets a line."""

import shutil
from datetime import date
from pathlib import Path

import pytest

from memory.edit import relink
from memory.index import InMemoryIndex
from memory.service import MemoryService
from memory.vault import Vault
from mycelium_sdk import InMemoryBus

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "vault"
DINNER = "dinner at [[ramen-place-xinyi]], she's moving to Tainan in Dec"


@pytest.fixture
async def svc(tmp_path):
    shutil.copytree(FIXTURES, tmp_path / "vault")
    service = MemoryService(InMemoryBus(), Vault(tmp_path / "vault"), InMemoryIndex(), today=lambda: date(2026, 10, 21))
    await service.start()
    service.said = []

    async def heard(msg):
        service.said.append(msg.data)

    await service.bus.subscribe("sys.memory.edited", heard)
    return service


async def ask(svc, subject, **payload):
    return await svc.bus.request(f"rpc.memory.{subject}", payload)


def file(svc, path):
    return (svc.vault.root / path).read_text()


async def test_a_fact_is_fixed_in_the_file_and_becomes_hansens_words(svc):
    reply = await ask(
        svc,
        "fix",
        name="mei",
        day="2026-10-14",
        text=DINNER,
        new_text="dinner at [[ramen-place-xinyi]], moving to Tainan in January",
    )
    assert reply["ok"]
    assert reply["facts"][0] == {
        "day": "2026-10-14",
        "text": "dinner at [[ramen-place-xinyi]], moving to Tainan in January",
        "source": "hansen",
    }
    text = file(svc, "people/mei.md")
    assert "- 2026-10-14 dinner at [[ramen-place-xinyi]], moving to Tainan in January  (hansen)" in text
    assert "in Dec" not in text and "Project Hail Mary" in text
    assert [f.text for f in await svc.index.facts(name="mei")][0].endswith("in January")
    assert svc.said[0]["action"] == "fix" and svc.said[0]["note"] == "mei"
    assert 'is wrong, it is "dinner at [[ramen-place-xinyi]], moving to Tainan in January"' in svc.said[0]["text"]


async def test_a_facts_day_alone_can_move(svc):
    reply = await ask(svc, "fix", name="mei", day="2026-10-14", text=DINNER, new_day="2026-10-13")
    assert reply["ok"] and reply["facts"][0]["day"] == "2026-10-13" and reply["facts"][0]["text"] == DINNER
    assert "was on 2026-10-13, not 2026-10-14" in svc.said[0]["text"]


async def test_a_fix_that_names_no_fact_or_changes_nothing_is_refused(svc):
    before = file(svc, "people/mei.md")
    reply = await ask(svc, "fix", name="mei", day="2026-10-14", text="went bowling", new_text="went climbing")
    assert reply["ok"] is False and "mei has no fact on 2026-10-14" in reply["error"]
    assert (await ask(svc, "fix", name="mei", day="2026-10-14", text=DINNER, new_text=DINNER))["ok"] is False
    assert (await ask(svc, "fix", name="mei", day="2026-10-14", text=DINNER))["ok"] is False
    assert (await ask(svc, "fix", name="mei", day="2026-10-14", text=DINNER, new_text="  "))["ok"] is False
    assert (await ask(svc, "fix", name="nobody", day="2026-10-14", text="x", new_text="y"))[
        "error"
    ] == "no note named 'nobody'"
    assert file(svc, "people/mei.md") == before and svc.said == []


async def test_a_fact_is_removed(svc):
    reply = await ask(svc, "forget", name="mei", day="2026-10-14", text=DINNER)
    assert reply["ok"] and [f["day"] for f in reply["facts"]] == ["2026-09-02"]
    assert "ramen-place-xinyi" not in file(svc, "people/mei.md")
    assert reply["links"] == [{"name": "taipei", "path": None, "type": None}]  # the link went with the fact
    assert svc.said[0]["action"] == "forget" and "Do not keep it" in svc.said[0]["text"]


async def test_a_notes_state_and_names_are_rewritten(svc):
    reply = await ask(
        svc,
        "edit",
        name="mei",
        summary="Friend from the gym,\n now in [[tainan]].",
        aliases=["Mei", "小美", "美美", "mei"],
    )
    assert reply["ok"] and reply["summary"] == "Friend from the gym, now in [[tainan]]."
    assert reply["aliases"] == ["mei", "小美", "美美"]
    assert (await ask(svc, "lookup", name="美美"))["matches"][0]["name"] == "mei"
    reply = await ask(svc, "edit", name="mei", aliases=["mei"])
    assert reply["aliases"] == ["mei"] and (await ask(svc, "lookup", name="小美"))["matches"] == []
    assert "it is not called 小美, 美美" in svc.said[1]["text"]
    assert (await ask(svc, "edit", name="mei", aliases=["mei"]))["ok"] is False  # nothing to change
    assert (await ask(svc, "edit", name="mei"))["ok"] is False


async def test_two_notes_that_are_one_thing_are_merged_and_links_follow(svc):
    await ask(
        svc,
        "remember",
        note="xiaomei",
        type="person",
        aliases=["美"],
        summary="Climbs on Saturdays.",
        fact={"day": "2026-10-20", "text": "lent Hansen a book"},
    )
    await ask(svc, "remember", note="hansen", fact={"day": "2026-10-20", "text": "coffee with [[xiaomei|美]]"})
    reply = await ask(svc, "merge", name="xiaomei", into="mei")
    assert reply["ok"] and reply["name"] == "mei" and reply["moved"] == 1 and reply["relinked"] == 1
    assert reply["kept"].startswith(".trash/") and reply["kept"].endswith("-xiaomei.md")
    assert (svc.vault.root / reply["kept"]).is_file() and not (svc.vault.root / "people/xiaomei.md").exists()
    mei = await ask(svc, "note", name="mei")
    assert mei["aliases"] == ["mei", "小美", "xiaomei", "美"]
    assert mei["summary"] == "Friend from the climbing gym, lives in [[taipei]]. Climbs on Saturdays."
    assert [f["text"] for f in mei["facts"]][0] == "lent Hansen a book"
    assert "coffee with [[mei|美]]" in file(svc, "hansen.md")
    assert "hansen" in [r["name"] for r in mei["backlinks"]]
    assert (await ask(svc, "note", name="xiaomei"))["ok"] is False
    assert (await ask(svc, "lookup", name="xiaomei"))["matches"][0]["name"] == "mei"  # by its old name
    assert "xiaomei" not in [n["name"] for n in (await ask(svc, "notes"))["notes"]]
    assert svc.said[-1]["action"] == "merge" and "xiaomei into mei" in svc.said[-1]["text"]


async def test_a_merge_follows_the_links_in_summaries_too(svc):
    reply = await ask(svc, "merge", name="ramen-place-xinyi", into="mei")  # nonsense, but it shows the files touched
    assert reply["ok"] and reply["relinked"] >= 1
    assert "[[ramen-place-xinyi]]" not in file(svc, "summaries/2026/10/14.md")
    day = await ask(svc, "summary", period="day", key="2026-10-14")
    assert "ramen-place-xinyi" not in [r["name"] for r in day["links"]]


async def test_a_note_is_deleted_but_its_file_is_kept(svc):
    reply = await ask(svc, "delete", name="ramen-place-xinyi")
    assert reply["ok"] and reply["name"] == "ramen-place-xinyi"
    assert "Menya Xinyi" in file(svc, reply["kept"])
    assert (await ask(svc, "note", name="ramen-place-xinyi"))["ok"] is False
    assert (await ask(svc, "lookup", name="那家拉麵"))["matches"] == []
    mei = await ask(svc, "note", name="mei")  # the link to it stays as words, to nothing
    assert {"name": "ramen-place-xinyi", "path": None, "type": None} in mei["links"]
    assert (await ask(svc, "reindex"))["ok"] and (await ask(svc, "note", name="ramen-place-xinyi"))["ok"] is False


async def test_hansens_own_note_and_a_modules_note_stay(svc):
    reply = await ask(svc, "delete", name="hansen")
    assert reply["ok"] is False and "Hansen's own note" in reply["error"]
    reply = await ask(svc, "delete", name="expenses")
    assert reply["ok"] is False and "delete the module instead" in reply["error"]
    assert (await ask(svc, "merge", name="hansen", into="mei"))["ok"] is False
    assert (await ask(svc, "merge", name="mei", into="expenses"))["ok"] is False
    assert (await ask(svc, "merge", name="mei", into="mei"))["ok"] is False
    assert (await ask(svc, "merge", name="mei", into="nobody"))["error"] == "no note named 'nobody'"
    assert (svc.vault.root / "hansen.md").is_file() and (svc.vault.root / "people/mei.md").is_file() and svc.said == []


def test_relink_keeps_the_label_and_leaves_other_links():
    text = "with [[xiaomei]], [[people/xiaomei|美]] and [[xiaomei#moving]] at [[xiaomei-cafe]]"
    assert relink(text, "xiaomei", "mei") == "with [[mei]], [[mei|美]] and [[mei#moving]] at [[xiaomei-cafe]]"


async def test_an_edit_leaves_the_rest_of_a_hand_written_file_alone(svc):
    path = svc.vault.root / "people/mei.md"
    path.write_text(
        "---\ntype: person\ntags: [friend]\naliases:\n  - Mei\n  - 小美\n---\n"
        "Friend from the climbing gym.\n\n"
        f"- 2026-10-14 {DINNER}  (ev:48213)\n- 2026-09-02 a book  (ev:41077)\n\n## Gifts\n\nlikes tea, not coffee\n"
    )
    await ask(svc, "reindex")
    assert (await ask(svc, "fix", name="mei", day="2026-10-14", text=DINNER, new_text="dinner, moving in January"))[
        "ok"
    ]
    assert (await ask(svc, "forget", name="mei", day="2026-09-02", text="a book"))["ok"]
    reply = await ask(
        svc, "edit", name="mei", summary="Friend from the gym, in Tainan.", aliases=["mei", "小美", "美美"]
    )
    assert reply["ok"] and reply["aliases"] == ["mei", "小美", "美美"]
    assert path.read_text() == (
        "---\ntype: person\ntags: [friend]\naliases: [mei, 小美, 美美]\n---\n"
        "Friend from the gym, in Tainan.\n\n"
        "- 2026-10-14 dinner, moving in January  (hansen)\n\n## Gifts\n\nlikes tea, not coffee\n"
    )


async def test_a_name_another_note_answers_to_is_refused(svc):
    reply = await ask(svc, "edit", name="mei", aliases=["mei", "小美", "那家拉麵"])
    assert reply["ok"] is False and "already a name of the note ramen-place-xinyi" in reply["error"]
    reply = await ask(svc, "edit", name="mei", aliases=["mei", "hansen"])
    assert reply["ok"] is False and "already a name of the note hansen" in reply["error"]
    assert (await ask(svc, "note", name="mei"))["aliases"] == ["mei", "小美"] and svc.said == []


async def test_a_fix_that_would_copy_another_fact_is_refused(svc):
    await ask(svc, "remember", note="mei", fact={"day": "2026-10-14", "text": "went climbing"})
    reply = await ask(svc, "fix", name="mei", day="2026-10-14", text="went climbing", new_text=DINNER)
    assert reply["ok"] is False and "already has that fact" in reply["error"]


async def test_a_merge_gets_past_a_file_under_summaries_that_is_not_one(svc):
    (svc.vault.root / "summaries/notes.md").write_text("to ask [[ramen-place-xinyi]] about\n")
    reply = await ask(svc, "merge", name="ramen-place-xinyi", into="mei")
    assert reply["ok"] and (svc.vault.root / "summaries/notes.md").read_text() == "to ask [[mei]] about\n"
    assert "[[ramen-place-xinyi]]" not in file(svc, "summaries/2026/10/14.md")
    assert svc.said[-1]["action"] == "merge"


async def test_an_edit_waits_for_whoever_is_writing_notes(svc):
    import asyncio

    async with svc.vault.lock:
        pending = asyncio.ensure_future(ask(svc, "forget", name="mei", day="2026-10-14", text=DINNER))
        await asyncio.sleep(0.05)
        assert not pending.done() and "moving to Tainan" in file(svc, "people/mei.md")
    assert (await pending)["ok"]
