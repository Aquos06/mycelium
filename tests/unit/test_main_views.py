"""Views Hansen keeps: a pie, one period beside the one before, and `offer_view` (drawn, then kept only by a tap).
A kept view is a recipe: its numbers are the module's each time it is shown."""

from datetime import date
from zoneinfo import ZoneInfo

import pytest

from main.service import MainService
from main.thread import ThreadStore
from main.views import NONE_OF_THEM, NOT_NOW, SAVE_IT, view_id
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
