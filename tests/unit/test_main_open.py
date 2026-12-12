"""`open_module`: a module's page beside the chat in the web app. Main only names the module on its reply
(`Say.open`); the app opens the panel. And a block `show` made says whose data it is, so it can open that page too."""

import pytest

from main.blocks import TurnData
from main.service import MainService
from main.thread import ThreadStore
from main.tools import ToolContext, default_tools
from mycelium_sdk import InMemoryBus, InMemoryKV, Message
from tests.unit.test_blocks import SPENDING
from tests.unit.test_main import TODAY, World, call, chat, say
from tests.unit.test_main_show import ASK_SPENDING, FMT

# ---- the tool ------------------------------------------------------------------------------------------------


async def run_open(module: str, channel: str = "web", modules: dict | None = None, turn: TurnData | None = None):
    turn = turn or TurnData(formatter=FMT)
    running = {"spending": ["summary"], "water": ["today"]} if modules is None else modules
    ctx = ToolContext(bus=InMemoryBus(), turn=turn, channel=channel, modules=running)
    return await default_tools().call("open_module", {"module": module}, ctx), turn


async def test_a_running_module_is_named_on_the_turn():
    outcome, turn = await run_open("spending")
    assert outcome.ok and outcome.result["opened"] == "spending"
    assert outcome.result["shows"] == "what its requests answer"  # it declares no views
    assert turn.open == "spending"


@pytest.mark.parametrize("given", ["Spending", " spending ", "rpc.mod.spending", "spending.week", "spending.summary"])
async def test_the_name_is_taken_however_it_came(given):
    outcome, turn = await run_open(given)
    assert outcome.ok and turn.open == "spending"


async def test_a_module_that_is_not_running_is_not_opened():
    outcome, turn = await run_open("books")
    assert outcome.result == {
        "ok": False,
        "error": "no module 'books' is running (running: spending, water). Tell Hansen; do not retry it.",
    }
    assert turn.open == ""


async def test_only_the_web_app_has_a_page_to_open():
    outcome, turn = await run_open("spending", channel="telegram")
    assert outcome.ok is False and "only in the web app" in outcome.result["error"] and turn.open == ""


async def test_nothing_is_opened_on_a_guess():
    ctx = ToolContext(bus=InMemoryBus(), turn=TurnData(formatter=FMT), channel="web", modules=None)
    silent = await default_tools().call("open_module", {"module": "spending"}, ctx)
    assert silent.ok is False and "did not say which modules" in silent.result["error"] and ctx.turn.open == ""
    for empty in ("", ".week", "  "):
        outcome, turn = await run_open(empty)
        assert outcome.ok is False and outcome.args is None and turn.open == "", empty


async def test_the_last_one_asked_is_the_one_opened():
    turn = TurnData(formatter=FMT)
    await run_open("spending", turn=turn)
    await run_open("water", turn=turn)
    assert turn.open == "water"


# ---- through Main ----------------------------------------------------------------------------------------------


@pytest.fixture
async def world():
    bus = InMemoryBus()
    w = World(bus, [])
    w.modules = [
        {"name": "spending", "status": "running", "manifest": {"purpose": "Tracks spending.", "requests": ["summary"]}}
    ]
    await w.start()

    async def spending(msg: Message):
        await msg.respond(SPENDING)

    await bus.subscribe("rpc.mod.spending.summary", spending)
    w.svc = MainService(bus, ThreadStore(InMemoryKV(), max_turns=6), today=lambda: TODAY, currency="USD")
    await w.svc.start()
    return w


def web(text: str):
    return chat(text, channel="web", thread="web").data


async def test_the_reply_says_which_page_to_open(world):
    world.llm_script = [call("open_module", {"module": "spending"}), say("It's open on the right.")]
    await world.send("sense.chat", web("open my spending"))
    out = world.bus.events("out.say")[-1][1]
    assert out["open"] == "spending" and out["text"] == "It's open on the right." and out["blocks"] == []


async def test_a_reply_that_opened_nothing_says_so(world):
    world.llm_script = [say("Hi.")]
    await world.send("sense.chat", web("hello"))
    assert world.bus.events("out.say")[-1][1]["open"] == ""


async def test_each_turn_starts_with_nothing_open(world):
    world.llm_script = [call("open_module", {"module": "spending"}), say("Open.")]
    await world.send("sense.chat", web("open my spending"))
    world.llm_script = [say("You're welcome.")]
    await world.send("sense.chat", web("thanks"))
    assert world.bus.events("out.say")[-1][1]["open"] == ""


async def test_a_turn_that_fails_opens_nothing(world):
    world.llm_script = [call("open_module", {"module": "spending"}), {"ok": False, "error": "timed out"}]
    await world.send("sense.chat", web("open my spending"))
    out = world.bus.events("out.say")[-1][1]
    assert out["open"] == "" and "took too long" in out["text"]


async def test_no_words_twice_still_says_it_opened(world):
    opened = call("open_module", {"module": "spending"})
    world.llm_script = [opened, say(""), say("")]
    await world.send("sense.chat", web("open my spending"))
    out = world.bus.events("out.say")[-1][1]
    assert out["open"] == "spending" and out["text"] == "Opened spending beside the chat."


async def test_from_telegram_nothing_opens(world):
    world.llm_script = [call("open_module", {"module": "spending"}), say("I can't open pages here.")]
    await world.send("sense.chat", chat("open my spending").data)
    assert world.bus.events("out.say")[-1][1]["open"] == ""


async def test_a_block_says_whose_data_it_is(world):
    world.llm_script = [
        call("ask_module", ASK_SPENDING),
        call("show", {"kind": "stats", "source": "spending.summary"}, id="t2"),
        say("ok"),
    ]
    await world.send("sense.chat", web("spending numbers"))
    assert [b["module"] for b in world.bus.events("out.say")[-1][1]["blocks"]] == ["spending"]


async def test_a_card_after_opening_still_opens_the_page(world):
    world.llm_script = [
        call("open_module", {"module": "spending"}),
        call("ask", {"text": "Which week?", "choices": ["This one", "Last one"]}, id="t2"),
    ]
    await world.send("sense.chat", web("open my spending and show a week"))
    assert world.bus.events("out.ask")[-1][1]["open"] == "spending"


async def test_two_opened_and_no_words_names_the_one_that_opens(world):
    world.modules.append(
        {"name": "water", "status": "running", "manifest": {"purpose": "Logs water.", "requests": ["today"]}}
    )
    world.llm_script = [
        call("open_module", {"module": "spending"}),
        call("open_module", {"module": "water"}, id="t2"),
        say(""),
        say(""),
    ]
    await world.send("sense.chat", web("open spending, no, water"))
    out = world.bus.events("out.say")[-1][1]
    assert out["open"] == "water" and out["text"] == "Opened water beside the chat."
