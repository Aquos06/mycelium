"""Views Hansen keeps: a pie, one period beside the one before, and `offer_view` (drawn, then kept only by a tap).
A kept view is a recipe: its numbers are the module's each time it is shown."""

from datetime import date
from zoneinfo import ZoneInfo

import pytest

from main.service import MainService
from main.thread import ThreadStore
from main.views import KEEP_THE_OLD, NONE_OF_THEM, NOT_NOW, REPLACE_IT, SAVE_IT, SavedView, view_id
from mycelium_sdk import InMemoryBus, InMemoryKV, Message, validate_manifest
from mycelium_sdk.blocks import BlockError, BlockSpec, Formatter, build, compared
from mycelium_sdk.views import Range, View, check, draw, resolve_args
from tests.unit.test_blocks import SPENDING
from tests.unit.test_main import TODAY, World, call, chat, say
from tests.unit.test_main_grow import tap

FMT = Formatter(currency="TWD", zone=ZoneInfo("Asia/Taipei"), today=date(2026, 11, 7))
BEFORE = {"ok": True, "total": 2000, "by_category": {"food": 1400, "coffee": 740, "gifts": 300}}

# ---- the SDK: a pie, a comparison ------------------------------------------------------------------------------


def test_a_pie_is_a_share_s_parts_under_another_name():
    pie = build(BlockSpec(kind="chart", chart="pie", path="by_category"), SPENDING, FMT)
    share = build(BlockSpec(kind="chart", chart="share", path="by_category"), SPENDING, FMT)
    assert pie.chart == "pie" and pie.points == share.points
    assert [p.x.s for p in pie.points] == ["food", "coffee", "transport", "other"]
    assert "food" in pie.text and "53%" in pie.text
    with pytest.raises(BlockError, match="a pie needs amounts of zero or more"):
        build(BlockSpec(kind="chart", chart="pie", path="m"), {"m": {"a": -1, "b": 2}}, FMT)


def test_a_comparison_lines_two_periods_up_by_name_with_how_far_each_moved():
    spec = BlockSpec(kind="chart", path="by_category", title="By category")
    block = compared(spec, SPENDING, BEFORE, FMT, ("This month", "Last month"), "spending.summary")
    assert (block.chart, [s.label for s in block.series]) == ("bar", ["This month", "Last month"])
    rows = {p.x.s: (p.y[0].s, p.y[1].s, p.change.s if p.change else None) for p in block.points}
    assert rows == {
        "food": ("1,820", "1,400", "+30%"),
        "coffee": ("740", "740", "0%"),
        "transport": ("520", "—", "new"),
        "other": ("340", "—", "new"),
        "gifts": ("—", "300", "-100%"),
    }
    assert [p.x.s for p in block.points][0] == "food"  # the largest now first
    assert "(+30%)" in block.text and "This month · Last month" in block.text


def test_a_comparison_keeps_money_as_money_and_takes_an_empty_period():
    now = {"rows": [{"category": "food", "amount": 300}, {"category": "tea", "amount": 50}]}
    spec = BlockSpec(kind="chart", path="rows", fields=["category", "amount"])
    block = compared(spec, now, {"rows": []}, FMT, ("This week", "Last week"))
    assert [(p.y[0].s, p.y[1].s, p.change.s) for p in block.points] == [("NT$300", "—", "new"), ("NT$50", "—", "new")]
    with pytest.raises(BlockError, match="nothing for either period"):
        compared(spec, {"rows": []}, {}, FMT, ("a", "b"), "spending.summary")


def test_days_are_not_compared_and_a_comparison_is_bars():
    by_day = BlockSpec(kind="chart", path="by_day")
    with pytest.raises(BlockError, match="not days"):
        compared(by_day, SPENDING, SPENDING, FMT, ("a", "b"))
    with pytest.raises(BlockError, match="a comparison is a bar chart"):
        compared(BlockSpec(kind="chart", chart="pie", path="by_category"), SPENDING, BEFORE, FMT, ("a", "b"))


@pytest.mark.parametrize(
    ("over", "start", "end"),
    [
        (Range.WEEK, "2026-10-26", "2026-11-01"),  # today is Saturday Nov 7: the week before, Monday to Sunday
        (Range.MONTH, "2026-10-01", "2026-10-31"),
        (Range.YEAR, "2025-01-01", "2025-12-31"),
    ],
)
def test_the_range_before_is_the_whole_of_it(over, start, end):
    args = {"from": "$range_start", "to": "$range_end", "n": 3}
    assert resolve_args(args, FMT.today, over, previous=True) == {"from": start, "to": end, "n": 3}
    assert resolve_args(args, FMT.today, Range.ALL, previous=True) == {"n": 3}


RANGED = {"from": "$range_start", "to": "$range_end"}


def test_a_view_that_compares_needs_a_range_and_bars():
    requests = ["summary"]
    ok = View(kind="chart", request="summary", args=RANGED, path="by_category", compare=True)
    assert check("vs", ok, requests, {}) is None
    assert ok.compares and ok.over().title == "This month vs last month"
    assert not ok.over(Range.ALL).compares and ok.over(Range.ALL).title == "All time"
    assert "needs $range_start" in check("vs", ok.model_copy(update={"args": {}}), requests, {})
    assert "is a bar chart" in check("vs", ok.model_copy(update={"chart": "pie"}), requests, {})


async def test_draw_asks_twice_for_a_view_that_compares():
    asked = []

    async def ask(action, args):
        asked.append((action, args))
        return SPENDING if len(asked) == 1 else BEFORE

    view = View(kind="chart", request="summary", args=RANGED, path="by_category", compare=True, title="By category")
    block = await draw(view.over(), "spending", ask, FMT)
    assert asked == [
        ("summary", {"from": "2026-11-01", "to": "2026-11-07"}),
        ("summary", {"from": "2026-10-01", "to": "2026-10-31"}),
    ]
    assert block.title == "By category · this month vs last month"
    assert [s.label for s in block.series] == ["This month", "Last month"]
    plain = await draw(view.over(Range.ALL), "spending", ask, FMT)  # all time has no before: as without
    assert len(plain.series) == 1 and plain.points[0].change is None


def test_a_name_becomes_the_id_show_takes():
    assert view_id("Spending pie") == "spending_pie"
    assert view_id("  2026 — my Coffee!  ") == "my_coffee"
    assert view_id("圓餅圖") == ""


# ---- Main: offered, kept by a tap, shown by name ---------------------------------------------------------------

MANIFEST = {
    "name": "spending",
    "purpose": "Tracks spending, with totals by category.",
    "requests": {
        "summary": {
            "description": "Totals for a date range.",
            "params": {"from": "optional date", "to": "optional date"},
            "returns": {"total": "number", "by_category": "map"},
        },
        "add": {"description": "Store one expense.", "params": {"amount": "number"}},
    },
    "views": {"week": {"title": "This week", "request": "summary", "args": {"from": "$week_start"}, "show": "stats"}},
}
PIE = {
    "name": "Spending pie",
    "module": "spending",
    "request": "summary",
    "args": {"from": "$month_start"},
    "path": "by_category",
    "chart": "pie",
}


@pytest.fixture
async def kept():
    bus = InMemoryBus()
    w = World(bus, [])
    w.modules = [
        {"name": "spending", "status": "running", "manifest": validate_manifest(MANIFEST).model_dump(mode="json")}
    ]
    await w.start()
    w.asked = []

    async def summary(msg: Message):
        w.asked.append(msg.data)
        await msg.respond(SPENDING if len(w.asked) % 2 else BEFORE)

    await bus.subscribe("rpc.mod.spending.summary", summary)
    w.svc = MainService(bus, ThreadStore(InMemoryKV(), max_turns=6), today=lambda: TODAY)
    await w.svc.start()
    return w


async def offered(w: World, args: dict, text: str = "Here is the split.") -> dict:
    w.llm_script = [call("offer_view", args, text=text)]
    await w.send("sense.chat", chat("save a pie of my spending").data)
    return w.bus.events("out.ask")[-1][1]


async def test_a_view_is_drawn_and_offered_and_nothing_is_kept_yet(kept):
    card = await offered(kept, PIE)
    assert card["choices"] == [SAVE_IT, NOT_NOW]
    assert card["text"].startswith('Here is the split.\n\nKeep this as "Spending pie"?')
    (block,) = card["blocks"]
    assert (block["chart"], block["title"], block["module"]) == ("pie", "Spending pie", "spending")
    assert kept.asked == [{"from": TODAY.replace(day=1).isoformat()}]  # $month_start, worked out today
    assert await kept.svc.saved.all() == []
    assert len(kept.llm_requests) == 1  # the card ends the turn


async def test_a_tap_keeps_it_in_code_and_it_is_shown_by_name_from_then_on(kept):
    card = await offered(kept, PIE)
    rounds = len(kept.llm_requests)
    await kept.send("sense.feedback", tap(card["ref"], SAVE_IT))
    assert len(kept.llm_requests) == rounds  # no model in a tap
    said = kept.bus.events("out.say")[-1][1]["text"]
    assert said.startswith('Saved "Spending pie".')
    (view,) = await kept.svc.saved.all()
    assert (view.ref, view.name, view.view.chart) == ("spending.spending_pie", "Spending pie", "pie")

    await kept.send("sense.feedback", tap(card["ref"], SAVE_IT))  # a second tap is told, and nothing is kept twice
    assert "saved already" in kept.bus.events("out.say")[-1][1]["text"]
    assert len(await kept.svc.saved.all()) == 1

    kept.llm_script = [call("show", {"view": "spending.spending_pie"}), say("Food leads.")]
    await kept.send("sense.chat", chat("show my spending pie").data)
    system = kept.llm_requests[-1]["system"]
    assert "spending.week (This week, stats), spending.spending_pie (Spending pie, chart)" in system
    out = kept.bus.events("out.say")[-1][1]
    assert out["blocks"][0]["chart"] == "pie" and out["text"] == "Food leads."


async def test_not_now_keeps_nothing(kept):
    card = await offered(kept, PIE)
    await kept.send("sense.feedback", tap(card["ref"], NOT_NOW))
    assert kept.bus.events("out.say")[-1][1]["text"].startswith("OK, not saved.")
    assert await kept.svc.saved.all() == []
    await kept.send("sense.feedback", tap(card["ref"], SAVE_IT))  # the card was answered: a later yes keeps nothing
    assert await kept.svc.saved.all() == []


async def test_two_looks_are_drawn_and_the_one_tapped_is_kept(kept):
    card = await offered(kept, {**PIE, "also": ["bar", "pie"]})
    assert card["choices"] == ["Save the pie", "Save the bars", NONE_OF_THEM]
    assert [b["chart"] for b in card["blocks"]] == ["pie", "bar"]
    assert card["text"].endswith(
        'Which one should I keep as "Spending pie"? Then you can ask for it by name, and it stays under Views.'
    )
    await kept.send("sense.feedback", tap(card["ref"], "Save the bars"))
    (view,) = await kept.svc.saved.all()
    assert view.view.chart == "bar"


async def test_a_comparison_is_offered_with_both_periods(kept):
    card = await offered(
        kept,
        {
            "name": "month vs last",
            "module": "spending",
            "request": "spending.summary",
            "args": {"from": "$range_start", "to": "$range_end"},
            "path": "by_category",
            "compare": True,
            "title": "By category",
        },
    )
    (block,) = card["blocks"]
    assert block["title"] == "By category · this month vs last month"
    assert [s["label"] for s in block["series"]] == ["This month", "Last month"]
    assert block["points"][0]["change"]["s"] == "+30%"
    assert kept.asked[1] == {"from": "2026-09-01", "to": "2026-09-30"}  # the month before October 2026, whole


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"args": {"from": "2026-10-01"}}, "a day written out (from: 2026-10-01) would show the same days for ever"),
        ({"request": "add"}, "changes data; a view only reads"),
        ({"request": "totals"}, "no request 'totals'"),
        ({"args": {"since": "$today"}}, "summary takes no since"),
        ({"name": "week"}, "spending has a view week already"),
        ({"module": "ledger"}, "no module 'ledger' is running"),
        ({"path": "nowhere"}, "summary returns no 'nowhere'"),
        ({"chart": "stacked"}, "that view cannot be drawn: a stacked chart needs two to four number fields"),
        ({"compare": True}, "needs $range_start"),
    ],
)
async def test_a_view_that_cannot_be_kept_goes_back_to_the_planner(kept, change, said):
    kept.llm_script = [call("offer_view", {**PIE, **change}), say("I could not draw that.")]
    await kept.send("sense.chat", chat("save a pie").data)
    told = kept.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert said in told and '"ok": false' in told
    assert kept.bus.events("out.ask") == [] and kept.bus.events("out.say")[-1][1]["blocks"] == []


async def test_the_web_app_reads_and_deletes_kept_views_over_the_bus(kept):
    card = await offered(kept, PIE)
    await kept.send("sense.feedback", tap(card["ref"], SAVE_IT))
    listed = await kept.bus.request("rpc.main.views", {})
    assert [(v["module"], v["id"], v["view"]["chart"]) for v in listed["views"]] == [
        ("spending", "spending_pie", "pie")
    ]
    gone = await kept.bus.request("rpc.main.view.delete", {"module": "spending", "id": "spending_pie"})
    assert gone == {"ok": True, "deleted": "spending.spending_pie"}
    again = await kept.bus.request("rpc.main.view.delete", {"module": "spending", "id": "spending_pie"})
    assert again == {"ok": False, "error": "no kept view spending.spending_pie"}
    assert (await kept.bus.request("rpc.main.views", {}))["views"] == []


async def test_the_web_app_keeps_how_home_is_arranged_over_the_bus(kept):
    empty = {"ok": True, "sections": [], "hidden": [], "views": []}
    assert await kept.bus.request("rpc.main.layout", {}) == empty
    mine = {"sections": ["today", "hero"], "hidden": ["side"], "views": ["spending.spending_pie"]}
    assert await kept.bus.request("rpc.main.layout.set", mine) == {"ok": True, **mine}
    assert await kept.bus.request("rpc.main.layout", {}) == {"ok": True, **mine}
    # one list alone: the others stay as they are kept
    mine = {**mine, "hidden": []}
    assert await kept.bus.request("rpc.main.layout.set", {"hidden": []}) == {"ok": True, **mine}
    # held to a size and to names: what does not fit is refused, and what was kept stays
    for bad in ({"views": ["x"] * 101}, {"sections": [""]}, {"hidden": "today"}, {"views": ["v" * 121]}):
        refused = await kept.bus.request("rpc.main.layout.set", bad)
        assert refused["ok"] is False and "not an arrangement of Home" in refused["error"]
    assert await kept.bus.request("rpc.main.layout", {}) == {"ok": True, **mine}


async def test_a_kept_view_its_module_no_longer_fits_is_not_offered_to_the_planner(kept):
    card = await offered(kept, PIE)
    await kept.send("sense.feedback", tap(card["ref"], SAVE_IT))
    manifest = {**MANIFEST, "requests": {"totals": MANIFEST["requests"]["summary"]}, "views": {}}
    kept.modules[0]["manifest"] = validate_manifest(manifest).model_dump(mode="json")
    kept.llm_script = [say("ok")]
    await kept.send("sense.chat", chat("hi").data)
    assert "spending_pie" not in kept.llm_requests[-1]["system"]
    assert len(await kept.svc.saved.all()) == 1  # still kept: the Views page says why it cannot be shown


async def test_a_deleted_module_takes_its_kept_views_with_it(kept):
    card = await offered(kept, PIE)
    await kept.send("sense.feedback", tap(card["ref"], SAVE_IT))
    await kept.send("sys.module.removed", {"name": "spending"})
    assert await kept.svc.saved.all() == []


# ---- a page: what no block can draw --------------------------------------------------------------------------

HTML = "<!doctype html><html><body><div id='c'></div><script>c.textContent = Object.keys(DATA)</script></body></html>"
CALENDAR = {
    "name": "Spending calendar",
    "module": "spending",
    "request": "summary",
    "args": {"from": "$month_start"},
    "brief": "a calendar of the month with each day shaded by what was spent",
}


@pytest.fixture
async def paged(kept):
    kept.writer = []
    kept.page = HTML
    planner = kept._llm

    async def llm(msg: Message):
        if msg.data.get("slot") == "coder":
            kept.writer.append(msg.data)
            await msg.respond(
                {"ok": False, "error": "coder is down"} if kept.page is None else {**say(kept.page), "text": kept.page}
            )
            return
        await planner(msg)

    kept.bus._subs = [(p, h) for p, h in kept.bus._subs if p != "rpc.llm.complete"]  # the gateway, by slot
    await kept.bus.subscribe("rpc.llm.complete", llm)
    return kept


async def test_a_page_is_written_by_the_coder_for_the_module_s_data_and_offered(paged):
    paged.llm_script = [call("offer_page", CALENDAR, text="Here is your month.")]
    await paged.send("sense.chat", chat("a calendar of my spending").data)
    card = paged.bus.events("out.ask")[-1][1]
    assert card["choices"] == [SAVE_IT, NOT_NOW]
    (block,) = card["blocks"]
    assert (block["kind"], block["title"], block["module"], block["html"]) == (
        "page",
        "Spending calendar",
        "spending",
        HTML,
    )
    assert block["data"]["by_category"]["food"] == 1820 and "ok" not in block["data"]  # the module's reply, as it came
    (asked,) = paged.writer
    assert asked["slot"] == "coder" and "no network" in asked["system"]
    said = asked["messages"][0]["content"]
    assert "a calendar of the month" in said and '"food": 1820' in said and "spending.summary" in said
    assert len(paged.asked) == 1  # the module asked once: the page on screen is of the data the writer saw


async def test_a_kept_page_is_handed_fresh_data_each_time_and_never_written_again(paged):
    paged.llm_script = [call("offer_page", CALENDAR)]
    await paged.send("sense.chat", chat("a calendar of my spending").data)
    await paged.send("sense.feedback", tap(paged.bus.events("out.ask")[-1][1]["ref"], SAVE_IT))
    (view,) = await paged.svc.saved.all()
    assert (view.ref, view.look(), view.view.html) == ("spending.spending_calendar", "page", HTML)

    paged.llm_script = [call("show", {"view": "spending.spending_calendar"}), say("There it is.")]
    await paged.send("sense.chat", chat("show my spending calendar").data)
    block = paged.bus.events("out.say")[-1][1]["blocks"][0]
    assert block["kind"] == "page" and block["html"] == HTML
    assert block["data"] == {k: v for k, v in BEFORE.items() if k != "ok"}  # what the module answers now
    assert len(paged.writer) == 1  # written once, when it was offered


@pytest.mark.parametrize(
    ("page", "said"),
    [
        (None, "the model that writes pages did not answer"),
        ("I could not think of a page.", "answered without a page"),
        ("<div>" + "字" * 10_001 + "</div>", "came out too long"),
        ("<p></p><script>new RTCPeerConnection({})</script>", "uses something a page may not"),
        ("<div><iframe srcdoc='x'></iframe></div>", "uses something a page may not"),
        ("<p></p><script>document.createElement( 'iframe' )</script>", "uses something a page may not"),
    ],
)
async def test_a_page_that_was_not_written_goes_back_to_the_planner(paged, page, said):
    paged.page = page
    paged.llm_script = [call("offer_page", CALENDAR), say("That did not work.")]
    await paged.send("sense.chat", chat("a calendar").data)
    told = paged.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert said in told and paged.bus.events("out.ask") == []


async def test_the_chat_is_told_each_tool_call_as_it_starts_and_as_it_ends(paged):
    """stream.step: what Main is doing, live. A call that fails says so; `ask` and a turn nobody watches do not."""
    paged.llm_script = [
        call("offer_page", {**CALENDAR, "request": "add"}),  # refused: a view only reads
        call("offer_page", CALENDAR, text="Here is your month."),
    ]
    sent = chat("a calendar of my spending")
    await paged.send("sense.chat", sent.data)
    steps = [d for _, d in paged.bus.events("stream.step")]
    assert [(d["seq"], d["state"]) for d in steps] == [(1, "running"), (1, "failed"), (2, "running"), (2, "done")]
    assert {d["text"] for d in steps} == {"Writing a page of spending, then running it to check"}
    assert {d["tool"] for d in steps} == {"offer_page"} and {d["cause"] for d in steps} == {sent.data["id"]}


def test_a_step_says_what_and_to_whom_and_never_what_was_said():
    from main.steps import doing

    assert doing("ask_module", {"module": "training-plan", "action": "list", "args": {"note": "secret"}}) == (
        "Asking training-plan: list"
    )
    assert (
        doing("use_connector", {"connector": "strava", "tool": "list_activities"}) == "Asking strava: list_activities"
    )
    assert doing("remember", {"note": "mei", "fact": "Mei is moving to Osaka"}) == "Saving to memory"
    assert doing("recall", {"query": "what did Mei say"}) == "Looking in memory"
    assert doing("change_view", {"view": "spending.spending_pie", "change": "x"}) == "Changing spending.spending_pie"
    assert doing("ask", {"question": "Which one?"}) == "" and doing("stay_quiet", {}) == ""
    assert doing("a_new_tool", {}) == "Using a_new_tool"
    assert len(doing("ask_module", {"module": "m" * 200, "action": "a" * 200})) <= 80


MENDED = HTML.replace("id='c'", "id='c' class='mended'")


async def _looker(paged, verdicts):
    """services/pages on the bus: it answers each page with the next of `verdicts` (what is wrong now, what
    would be on an empty day)."""
    seen = []

    async def check(msg: Message):
        seen.append(msg.data)
        now, later = verdicts.pop(0) if verdicts else ([], [])
        await msg.respond({"ok": True, "problems": now, "later": later, "height": 300, "text": "x"})

    await paged.bus.subscribe("rpc.page.check", check)
    return seen


async def test_a_page_that_does_not_run_goes_back_to_its_writer_once_and_the_mended_one_is_offered(paged):
    seen = await _looker(paged, [(["its script threw: c is null"], ["with no rows it threw: x"]), ([], [])])
    pages = [HTML, MENDED]
    paged.llm_script = [call("offer_page", CALENDAR, text="Here is your month.")]
    original = paged.page

    async def writer(msg: Message):  # the first page, then the mended one
        paged.writer.append(msg.data)
        text = pages.pop(0)
        await msg.respond({**say(text), "text": text})

    paged.bus._subs = [(p, h) for p, h in paged.bus._subs if p != "rpc.llm.complete"]
    planner = paged._llm

    async def llm(msg: Message):
        await (writer(msg) if msg.data.get("slot") == "coder" else planner(msg))

    await paged.bus.subscribe("rpc.llm.complete", llm)
    await paged.send("sense.chat", chat("a calendar of my spending").data)
    card = paged.bus.events("out.ask")[-1][1]
    assert card["blocks"][0]["html"] == MENDED and original == HTML
    first, second = paged.writer
    told = second["messages"][0]["content"]
    assert "This page was run and it does not work" in told and "- its script threw: c is null" in told
    assert "- with no rows it threw: x" in told  # what would break later is mended in the same go
    assert HTML in told and CALENDAR["brief"] in told  # the page as it is, and what it was for
    assert [c["html"] for c in seen] == [HTML, MENDED] and seen[0]["data"] == card["blocks"][0]["data"]
    assert len(paged.asked) == 1  # the module was asked once, however often the page was written


async def test_a_page_that_still_does_not_run_is_not_offered(paged):
    await _looker(paged, [(["its script threw: c is null"], []), (["the page drew nothing with its data"], [])])
    paged.llm_script = [call("offer_page", CALENDAR), say("That did not work.")]
    await paged.send("sense.chat", chat("a calendar").data)
    told = paged.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert "does not work when it is run (the page drew nothing with its data)" in told
    assert len(paged.writer) == 2 and paged.bus.events("out.ask") == []


async def test_a_page_that_works_today_is_offered_though_its_empty_day_was_not_mended(paged):
    """Wrong only once the data is empty is worth one mend, never worth losing a page that works."""
    await _looker(paged, [([], ["with no rows its script threw: x"]), ([], ["with no rows its script threw: x"])])
    paged.llm_script = [call("offer_page", CALENDAR, text="Here.")]
    await paged.send("sense.chat", chat("a calendar").data)
    assert paged.bus.events("out.ask")[-1][1]["blocks"][0]["html"] == HTML and len(paged.writer) == 2


async def test_a_mend_that_breaks_a_working_page_is_dropped_for_the_page_that_worked(paged):
    await _looker(paged, [([], ["with no rows its script threw: x"]), (["its script threw: worse"], [])])
    paged.llm_script = [call("offer_page", CALENDAR, text="Here.")]
    await paged.send("sense.chat", chat("a calendar").data)
    assert paged.bus.events("out.ask")[-1][1]["blocks"][0]["html"] == HTML


async def test_a_checker_that_does_not_answer_in_time_is_not_taken_for_none(paged, monkeypatch):
    """A page that hangs the check is the likeliest reason: it is not offered as if it had passed."""
    import main.tools.page as page_tools

    monkeypatch.setattr(page_tools, "CHECK_TIMEOUT_S", 0.05)

    async def silent(msg: Message):
        pass

    await paged.bus.subscribe("rpc.page.check", silent)
    paged.llm_script = [call("offer_page", CALENDAR), say("That did not work.")]
    await paged.send("sense.chat", chat("a calendar").data)
    told = paged.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert "could not be run to its end in time" in told and paged.bus.events("out.ask") == []


async def test_with_nobody_to_look_a_page_goes_out_unseen_as_it_always_did(paged):
    paged.llm_script = [call("offer_page", CALENDAR, text="Here.")]  # no rpc.page.check on the bus
    await paged.send("sense.chat", chat("a calendar").data)
    assert paged.bus.events("out.ask")[-1][1]["blocks"][0]["html"] == HTML and len(paged.writer) == 1


async def test_a_page_is_held_to_the_same_checks_and_a_manifest_never_has_one(paged):
    paged.llm_script = [call("offer_page", {**CALENDAR, "request": "add"}), say("No.")]
    await paged.send("sense.chat", chat("a calendar").data)
    assert "changes data; a view only reads" in paged.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert paged.writer == []  # refused before anything is written
    with_page = {**MANIFEST, "views": {"mine": {"request": "summary", "show": "stats", "html": HTML}}}
    assert validate_manifest(with_page).views["mine"].html == HTML
    from mycelium_sdk.views import problem, views_of

    m = validate_manifest(with_page)
    assert "never a page of its own" in problem(m, "mine", m.views["mine"]) and views_of(m) == {}


def test_a_writer_s_reply_is_cut_down_to_its_document():
    from main.tools.page import document

    assert document(f"```html\n{HTML}\n```") == HTML
    assert document(f"Here is the page:\n\n{HTML}") == HTML
    assert document("<style>a{}</style><div>x</div>") == "<style>a{}</style><div>x</div>"
    assert document("sorry, no") == ""
    assert document(f"Here it is:\n```html\n{HTML}\n```\nHope it helps.") == HTML
    inner = "<main id='a'></main><script>a.innerHTML = '<div>x</div>'</script>"
    assert document(inner) == inner  # not from the <div> inside its script


async def test_a_page_cut_off_by_the_token_limit_is_not_offered(paged):
    planner = paged.bus._subs[-1][1]

    async def llm(msg: Message):
        if msg.data.get("slot") == "coder":
            await msg.respond({**say(""), "text": "<div><script>var a = [", "stop_reason": "max_tokens"})
            return
        await planner(msg)

    paged.bus._subs[-1] = ("rpc.llm.complete", llm)
    paged.llm_script = [call("offer_page", CALENDAR), say("It did not work.")]
    await paged.send("sense.chat", chat("a calendar").data)
    assert "cut off before it was finished" in paged.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert paged.bus.events("out.ask") == []


async def test_a_thirteenth_page_is_not_kept_by_a_tap_on_an_old_card(paged):
    from main.tools.page import MAX_PAGES

    paged.llm_script = [call("offer_page", CALENDAR)]
    await paged.send("sense.chat", chat("a calendar").data)
    for i in range(MAX_PAGES):
        view = View(kind="details", request="summary", title=f"Page {i}", html=HTML)
        await paged.svc.saved.save(SavedView(id=f"page_{i}", name=f"Page {i}", module="spending", view=view))
    await paged.send("sense.feedback", tap(paged.bus.events("out.ask")[-1][1]["ref"], SAVE_IT))
    assert "12 pages are kept already" in paged.bus.events("out.say")[-1][1]["text"]
    assert len(await paged.svc.saved.all()) == MAX_PAGES


def test_a_page_is_measured_as_the_bus_carries_it():
    from mycelium_sdk.blocks import MAX_HTML, carried

    wide = "<p>" + "字" * 12_000 + "</p>"  # 12,007 characters, six times that on the bus
    assert len(wide) < MAX_HTML < carried(wide)
    assert "too long" in check("v", View(kind="details", request="summary", html=wide), ["summary"], {})


async def test_no_more_pages_are_written_once_twelve_are_kept(paged):
    import json

    from main.tools.page import MAX_PAGES
    from mycelium_sdk.blocks import MAX_HTML

    longest = "<div>" + "x" * (MAX_HTML - 13) + "</div>"  # every page as long as a page may be
    for i in range(MAX_PAGES):
        view = View(kind="details", request="summary", title=f"Page {i}", html=longest)
        await paged.svc.saved.save(SavedView(id=f"page_{i}", name=f"Page {i}", module="spending", view=view))
    paged.llm_script = [call("offer_page", CALENDAR), say("There is no room.")]
    await paged.send("sense.chat", chat("a calendar").data)
    assert "12 pages are kept already" in paged.llm_requests[-1]["messages"][-1]["content"][0]["content"]
    assert paged.writer == []
    reply = await paged.bus.request("rpc.main.views", {})
    assert len(json.dumps(reply)) < 900_000  # the web app is sent them all at once: under what the bus carries


# ---- a kept view, changed: drawn again and offered in the old one's place ----------------------------------------


async def kept_pie(w: World) -> SavedView:
    card = await offered(w, PIE)
    await w.send("sense.feedback", tap(card["ref"], SAVE_IT))
    (view,) = await w.svc.saved.all()
    return view


async def changed(w: World, args: dict, text: str = "Here it is as bars.") -> dict:
    asks = len(w.bus.events("out.ask"))
    w.llm_script = [call("change_view", args, text=text), say("That did not work.")]
    await w.send("sense.chat", chat("make my spending pie a bar chart").data)
    cards = w.bus.events("out.ask")
    return cards[-1][1] if len(cards) > asks else {}


async def test_a_kept_view_is_drawn_again_with_what_changed_and_the_old_one_stays_until_a_tap(kept):
    pie = await kept_pie(kept)
    card = await changed(kept, {"view": "spending.spending_pie", "change": "make it bars", "chart": "bar"})
    assert card["choices"] == [REPLACE_IT, KEEP_THE_OLD]
    assert (
        card["text"]
        == 'Here it is as bars.\n\nReplace "Spending pie" with this? The one you have now stays until you do.'
    )
    (block,) = card["blocks"]
    assert (block["chart"], block["title"], block["module"]) == ("bar", "Spending pie", "spending")
    assert (await kept.svc.saved.get("spending", "spending_pie")).view.chart == "pie"  # nothing changed yet

    rounds = len(kept.llm_requests)
    await kept.send("sense.feedback", tap(card["ref"], REPLACE_IT))
    assert len(kept.llm_requests) == rounds  # no model in a tap
    assert kept.bus.events("out.say")[-1][1]["text"].startswith('Changed "Spending pie".')
    (now,) = await kept.svc.saved.all()
    assert (now.view.chart, now.view.path, now.view.args) == ("bar", "by_category", {"from": "$month_start"})
    assert (now.id, now.name, now.created) == (pie.id, pie.name, pie.created)  # the same view, in its place

    await kept.send("sense.feedback", tap(card["ref"], REPLACE_IT))  # a second tap is told
    assert "changed already" in kept.bus.events("out.say")[-1][1]["text"]


async def test_keeping_the_old_one_changes_nothing_and_only_what_was_sent_changes(kept):
    await kept_pie(kept)
    card = await changed(
        kept, {"view": "spending.Spending pie", "change": "call it Where it goes", "title": "Where it goes"}
    )
    assert (card["blocks"][0]["title"], card["blocks"][0]["chart"]) == ("Where it goes", "pie")
    await kept.send("sense.feedback", tap(card["ref"], KEEP_THE_OLD))
    assert kept.bus.events("out.say")[-1][1]["text"] == 'OK, "Spending pie" stays as it was.'
    assert (await kept.svc.saved.get("spending", "spending_pie")).view.title == "Spending pie"
    await kept.send("sense.feedback", tap(card["ref"], REPLACE_IT))  # answered already: a later yes changes nothing
    assert (await kept.svc.saved.get("spending", "spending_pie")).view.title == "Spending pie"


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"view": "spending.week", "change": "make it a chart", "kind": "chart"}, "own view, not one Hansen kept"),
        ({"view": "spending.nope", "change": "bars", "chart": "bar"}, "spending has no kept view"),
        ({"view": "gym.plan", "change": "bars", "chart": "bar"}, "is running (running: spending)"),
        ({"view": "spending.spending_pie", "change": "leave it"}, "that changes nothing"),
        ({"view": "spending.spending_pie", "change": "pie again", "chart": "pie"}, "that changes nothing"),
        (
            {"view": "spending.spending_pie", "change": "since March", "args": {"from": "2026-03-01"}},
            "a day written out",
        ),
        ({"view": "spending.spending_pie", "change": "use add", "request": "add"}, "add"),
        ({"view": "spending.spending_pie", "change": "other data", "path": "nowhere"}, "summary returns no"),
    ],
)
async def test_a_change_that_cannot_be_made_goes_back_to_the_planner(kept, args, said):
    await kept_pie(kept)
    assert await changed(kept, args) == {}  # no card
    result = kept.llm_requests[-1]["messages"][-1]["content"]
    assert said in str(result)
    assert (await kept.svc.saved.get("spending", "spending_pie")).view.chart == "pie"


async def test_a_view_deleted_before_the_tap_is_not_brought_back(kept):
    await kept_pie(kept)
    card = await changed(kept, {"view": "spending.spending_pie", "change": "bars", "chart": "bar"})
    await kept.svc.saved.delete("spending", "spending_pie")
    await kept.send("sense.feedback", tap(card["ref"], REPLACE_IT))
    assert "was deleted meanwhile" in kept.bus.events("out.say")[-1][1]["text"]
    assert await kept.svc.saved.all() == []


async def test_a_kept_page_is_changed_by_its_writer_from_the_page_it_has(paged):
    paged.llm_script = [call("offer_page", CALENDAR)]
    await paged.send("sense.chat", chat("a calendar of my spending").data)
    await paged.send("sense.feedback", tap(paged.bus.events("out.ask")[-1][1]["ref"], SAVE_IT))
    monday = HTML.replace("id='c'", "id='c' data-starts='monday'")
    paged.page = monday

    card = await changed(paged, {"view": "spending.spending_calendar", "change": "start the week on Monday"})
    assert card["choices"] == [REPLACE_IT, KEEP_THE_OLD]
    assert card["blocks"][0]["html"] == monday
    said = paged.writer[-1]["messages"][0]["content"]
    assert said.startswith("Change this page: start the week on Monday") and HTML in said  # it starts from the old one
    assert (await paged.svc.saved.get("spending", "spending_calendar")).view.html == HTML
    await paged.send("sense.feedback", tap(card["ref"], REPLACE_IT))
    (page,) = await paged.svc.saved.all()
    assert (page.view.html, page.look()) == (monday, "page")

    paged.page = None  # the writer is down: nothing is offered, the page stays
    assert await changed(paged, {"view": "spending.spending_calendar", "change": "bigger numbers"}) == {}
    assert (await paged.svc.saved.get("spending", "spending_calendar")).view.html == monday
